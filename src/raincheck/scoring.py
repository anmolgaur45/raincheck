from pyspark.sql import Column, DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import DoubleType, StringType

from raincheck import config
from raincheck.transforms import day_part_conditions, normals_conditions

# Hand tuned rather than fitted. The target was that Delhi in January and Munnar
# in July both produce conflicts while ordinary days do not, which is what makes
# the agent's repairs look like judgement instead of noise.
WEIGHTS = {
    # 0.6 was the first cut and it made 52% of all rows conflicts: an Indian
    # monsoon sits at 100% probability for days, so every outdoor slot failed and
    # no slot anywhere cleared the acceptable threshold. 0.35 keeps a wet
    # afternoon below the conflict line while leaving a drier early morning
    # reachable, which is the difference between the agent moving an item and
    # giving up on it.
    "rain_per_pct": 0.35,
    "rain_heavy_mm": 5.0,
    "rain_heavy_extra": 15.0,
    "heat_threshold_c": 32.0,
    "heat_per_deg": 2.5,
    "heat_exertion_divisor": 3.0,
    "cold_threshold_c": 10.0,
    "cold_per_deg": 1.5,
    "aqi_threshold": 100.0,
    "aqi_per_unit": 0.25,
    "aqi_per_unit_high_exertion": 0.4,
    "aqi_per_unit_indoor": 0.1,
    "aqi_high_exertion_at": 4,
    "uv_threshold": 8.0,
    "uv_penalty": 10.0,
    "wind_threshold_kmh": 40.0,
    "wind_penalty": 15.0,
    "timing_penalty": 10.0,
}

PENALTY_COLUMNS = [
    "penalty_rain",
    "penalty_heat",
    "penalty_cold",
    "penalty_aqi",
    "penalty_uv",
    "penalty_wind",
    "penalty_timing",
]

# Ordered, so a tie resolves to the penalty listed first. Each entry is the
# penalty column, the metric behind it, and how that metric reads in a sentence.
DOMINANT_SPECS = [
    ("rain", "penalty_rain", "max_precipitation_probability", "rainfall probability"),
    ("heat", "penalty_heat", "mean_apparent_temperature", "apparent temperature"),
    ("cold", "penalty_cold", "mean_apparent_temperature", "apparent temperature"),
    ("aqi", "penalty_aqi", "max_us_aqi", "air quality index"),
    ("uv", "penalty_uv", "mean_uv_index", "uv index"),
    ("wind", "penalty_wind", "max_wind_speed", "wind speed"),
]


def _zero() -> Column:
    return F.lit(0.0)


def add_penalties(df: DataFrame) -> DataFrame:
    outdoor = F.col("is_outdoor")
    apparent = F.col("mean_apparent_temperature")

    rain = F.coalesce(F.col("max_precipitation_probability"), _zero()) * WEIGHTS["rain_per_pct"] + F.when(
        F.coalesce(F.col("sum_precipitation"), _zero()) > WEIGHTS["rain_heavy_mm"],
        WEIGHTS["rain_heavy_extra"],
    ).otherwise(0.0)

    heat = (
        F.greatest(_zero(), apparent - WEIGHTS["heat_threshold_c"])
        * WEIGHTS["heat_per_deg"]
        * (F.col("exertion") / WEIGHTS["heat_exertion_divisor"])
    )

    cold = F.greatest(_zero(), F.lit(WEIGHTS["cold_threshold_c"]) - apparent) * WEIGHTS["cold_per_deg"]

    # Indoor activities still take an air quality hit, at a much lower weight.
    # Everything else stops at the door.
    aqi_weight = (
        F.when(~outdoor, WEIGHTS["aqi_per_unit_indoor"])
        .when(F.col("exertion") >= WEIGHTS["aqi_high_exertion_at"], WEIGHTS["aqi_per_unit_high_exertion"])
        .otherwise(WEIGHTS["aqi_per_unit"])
    )
    aqi = (
        F.greatest(_zero(), F.coalesce(F.col("max_us_aqi"), _zero()) - WEIGHTS["aqi_threshold"])
        * aqi_weight
    )

    uv = F.when(F.col("mean_uv_index") > WEIGHTS["uv_threshold"], WEIGHTS["uv_penalty"]).otherwise(0.0)
    wind = F.when(F.col("max_wind_speed") > WEIGHTS["wind_threshold_kmh"], WEIGHTS["wind_penalty"]).otherwise(0.0)
    timing = F.when(
        (F.col("best_time_of_day") != "any") & (F.col("best_time_of_day") != F.col("day_part")),
        WEIGHTS["timing_penalty"],
    ).otherwise(0.0)

    scored = (
        df.withColumn("penalty_rain", F.when(outdoor, rain).otherwise(_zero()))
        .withColumn("penalty_heat", F.when(outdoor, heat).otherwise(_zero()))
        .withColumn("penalty_cold", F.when(outdoor, cold).otherwise(_zero()))
        .withColumn("penalty_aqi", aqi)
        .withColumn("penalty_uv", F.when(outdoor, uv).otherwise(_zero()))
        .withColumn("penalty_wind", F.when(outdoor, wind).otherwise(_zero()))
        .withColumn("penalty_timing", timing)
    )

    total = sum((F.col(c) for c in PENALTY_COLUMNS), F.lit(0.0))
    return scored.withColumn(
        "score", F.greatest(_zero(), F.least(F.lit(100.0), F.lit(100.0) - total))
    )


def add_dominant(df: DataFrame) -> DataFrame:
    """Name the largest penalty and the number behind it.

    check_conflicts turns dominant_metric and dominant_metric_label into its
    reason strings, and a bare score cannot produce "afternoon rainfall
    probability is 78%", so the breakdown is computed here rather than
    reconstructed later.
    """
    readable_day_part = F.regexp_replace(F.col("day_part"), "_", " ")
    largest = F.greatest(*[F.col(c) for c in PENALTY_COLUMNS])

    name = F.lit("none")
    metric = F.lit(None).cast(DoubleType())
    label = F.lit(None).cast(StringType())

    timing_hit = (F.col("penalty_timing") == largest) & (largest > 0)
    name = F.when(timing_hit, F.lit("timing")).otherwise(name)
    label = F.when(
        timing_hit,
        F.concat(F.lit("best done in the "), F.regexp_replace(F.col("best_time_of_day"), "_", " ")),
    ).otherwise(label)

    for key, penalty_col, metric_col, phrase in reversed(DOMINANT_SPECS):
        hit = (F.col(penalty_col) == largest) & (largest > 0)
        name = F.when(hit, F.lit(key)).otherwise(name)
        metric = F.when(hit, F.col(metric_col)).otherwise(metric)
        label = F.when(hit, F.concat(readable_day_part, F.lit(" " + phrase))).otherwise(label)

    return (
        df.withColumn("dominant_penalty", name)
        .withColumn("dominant_penalty_value", largest)
        .withColumn("dominant_metric", metric)
        .withColumn("dominant_metric_label", label)
    )


def build_condition_scores(spark: SparkSession) -> int:
    conditions = day_part_conditions(spark).unionByName(normals_conditions(spark))
    activities = spark.table(config.REF_ACTIVITIES).select(
        "destination_slug",
        F.col("name").alias("activity_name"),
        "kind",
        "is_outdoor",
        "exertion",
        "best_time_of_day",
    )
    scored = add_dominant(add_penalties(conditions.join(activities, "destination_slug")))
    scored.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(
        config.GOLD_CONDITION_SCORES
    )
    return scored.count()
