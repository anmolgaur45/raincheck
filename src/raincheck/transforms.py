from pyspark.sql import Column, DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import (
    ArrayType,
    DoubleType,
    StringType,
    StructField,
    StructType,
    TimestampType,
)
from pyspark.sql.window import Window

from raincheck import config
from raincheck.openmeteo import AIR_QUALITY_HOURLY, ARCHIVE_HOURLY, FORECAST_HOURLY

# Open-Meteo returns local wall time when timezone is passed, so these parse as
# IST already and the day part boundaries need no conversion.
TIME_FORMAT = "yyyy-MM-dd'T'HH:mm"


def hourly_schema(fields: list[str]) -> StructType:
    return StructType(
        [
            StructField(
                "hourly",
                StructType(
                    [StructField("time", ArrayType(StringType()))]
                    + [StructField(f, ArrayType(DoubleType())) for f in fields]
                ),
            )
        ]
    )


def day_part_column(ts: Column) -> Column:
    """Null outside 05:00-21:00 IST, which is how those hours get dropped."""
    hour = F.hour(ts)
    expr = F.lit(None).cast(StringType())
    for name, start, end in reversed(config.DAY_PARTS):
        expr = F.when((hour >= start) & (hour < end), F.lit(name)).otherwise(expr)
    return expr


def explode_hourly(bronze: DataFrame, source: str, fields: list[str]) -> DataFrame:
    """One row per destination per timestamp out of the parallel hourly arrays."""
    zipped = (
        bronze.filter(F.col("source") == source)
        .withColumn("h", F.from_json("payload", hourly_schema(fields)).getField("hourly"))
        .withColumn(
            "z",
            F.arrays_zip(
                F.col("h.time").alias("time"),
                *[F.col(f"h.{f}").alias(f) for f in fields],
            ),
        )
        .withColumn("e", F.explode("z"))
    )
    out = zipped.select(
        F.col("destination_slug"),
        F.col("fetched_at"),
        F.to_timestamp(F.col("e.time"), TIME_FORMAT).alias("valid_ts"),
        *[F.col(f"e.{f}").alias(f) for f in fields],
    )
    return out.withColumn("day_part", day_part_column(F.col("valid_ts"))).filter(
        F.col("day_part").isNotNull()
    )


def latest_per(df: DataFrame, keys: list[str]) -> DataFrame:
    """Drop replays of the same hour, keeping the most recent fetch.

    Bronze is append only, so running ingestion twice lands the same hour more
    than once. For archive and air quality that is a duplicate, not history.
    """
    window = Window.partitionBy(*[F.col(k) for k in keys]).orderBy(F.col("fetched_at").desc())
    return df.withColumn("_rn", F.row_number().over(window)).filter(F.col("_rn") == 1).drop("_rn")


def _merge(spark: SparkSession, df: DataFrame, table: str, keys: list[str]) -> None:
    if not spark.catalog.tableExists(table):
        df.write.saveAsTable(table)
        return
    df.createOrReplaceTempView("_merge_src")
    condition = " and ".join(f"t.{k} <=> s.{k}" for k in keys)
    spark.sql(f"merge into {table} t using _merge_src s on {condition} when not matched then insert *")


def build_silver_forecast(spark: SparkSession) -> int:
    bronze = spark.table(config.BRONZE_API_RESPONSES)
    df = explode_hourly(bronze, "forecast", FORECAST_HOURLY).withColumnRenamed(
        "fetched_at", "forecast_run_ts"
    )
    _merge(
        spark,
        df,
        config.SILVER_FORECAST_HOURLY,
        ["destination_slug", "forecast_run_ts", "valid_ts"],
    )
    return spark.table(config.SILVER_FORECAST_HOURLY).count()


def build_silver_air_quality(spark: SparkSession) -> int:
    bronze = spark.table(config.BRONZE_API_RESPONSES)
    df = latest_per(
        explode_hourly(bronze, "air_quality", AIR_QUALITY_HOURLY),
        ["destination_slug", "valid_ts"],
    )
    df.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(
        config.SILVER_AIR_QUALITY_HOURLY
    )
    return df.count()


def build_silver_archive(spark: SparkSession) -> int:
    bronze = spark.table(config.BRONZE_API_RESPONSES)
    df = latest_per(
        explode_hourly(bronze, "archive", ARCHIVE_HOURLY),
        ["destination_slug", "valid_ts"],
    )
    df.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(
        config.SILVER_ARCHIVE_HOURLY
    )
    return df.count()


def build_climate_normals(spark: SparkSession) -> int:
    archive = spark.table(config.SILVER_ARCHIVE_HOURLY)
    normals = (
        archive.groupBy(
            "destination_slug",
            F.month("valid_ts").alias("month"),
            "day_part",
        )
        .agg(
            F.avg("apparent_temperature").alias("mean_apparent_temperature"),
            F.percentile_approx("apparent_temperature", 0.9).alias("p90_apparent_temperature"),
            F.avg(F.when(F.col("precipitation") > 0.2, 1.0).otherwise(0.0)).alias(
                "wet_hour_fraction"
            ),
            F.avg("precipitation").alias("mean_precipitation"),
            F.avg("wind_speed_10m").alias("mean_wind_speed"),
            F.count(F.lit(1)).alias("hours_observed"),
        )
    )
    normals.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(
        config.GOLD_CLIMATE_NORMALS
    )
    return normals.count()


def day_part_conditions(spark: SparkSession) -> DataFrame:
    """Forecast joined to air quality, aggregated to one row per day part.

    Only the newest forecast run per destination is used. Silver keeps every run
    so drift stays visible, but scoring against all of them would multiply rows
    on every ingestion.
    """
    forecast = spark.table(config.SILVER_FORECAST_HOURLY)
    latest = forecast.groupBy("destination_slug").agg(
        F.max("forecast_run_ts").alias("forecast_run_ts")
    )
    current = forecast.join(latest, ["destination_slug", "forecast_run_ts"])

    # Air quality only runs 7 days against the forecast's 16, so this is a left
    # join and us_aqi is null beyond the horizon.
    air = spark.table(config.SILVER_AIR_QUALITY_HOURLY).select(
        "destination_slug", "valid_ts", "us_aqi"
    )
    joined = current.join(air, ["destination_slug", "valid_ts"], "left")

    return (
        joined.groupBy(
            "destination_slug",
            F.to_date("valid_ts").alias("scheduled_date"),
            "day_part",
        )
        .agg(
            F.max("precipitation_probability").alias("max_precipitation_probability"),
            F.sum("precipitation").alias("sum_precipitation"),
            F.avg("apparent_temperature").alias("mean_apparent_temperature"),
            F.max("us_aqi").alias("max_us_aqi"),
            F.avg("uv_index").alias("mean_uv_index"),
            F.max("wind_speed_10m").alias("max_wind_speed"),
            F.max("forecast_run_ts").alias("forecast_run_ts"),
        )
        .withColumn("source", F.lit("forecast"))
        # Air quality runs 7 days against the forecast's 16. A null beyond that
        # is missing data, not clean air, and the penalty coalesces it to zero.
        # Carry the distinction so the agent cannot claim air it never saw.
        .withColumn("aqi_known", F.col("max_us_aqi").isNotNull())
    )


def _day_part_hours() -> Column:
    expr = F.lit(None).cast(DoubleType())
    for name, start, end in config.DAY_PARTS:
        expr = F.when(F.col("day_part") == name, F.lit(float(end - start))).otherwise(expr)
    return expr


def normals_conditions(spark: SparkSession, horizon_days: int = 365) -> DataFrame:
    """Climate normals shaped like forecast conditions, for dates past the horizon.

    The forecast reaches 16 days and trips get planned further out than that, so
    beyond that point the same penalties are applied to five year monthly normals
    instead. wet_hour_fraction stands in for precipitation probability: both
    answer how likely rain is in this slot, one from a model and one from history.

    Air quality and UV have no equivalent here because the archive API returns
    weather only, so both stay null and their penalties fall to zero.
    """
    forecast_end = (
        spark.table(config.SILVER_FORECAST_HOURLY)
        .agg(F.max(F.to_date("valid_ts")).alias("d"))
        .collect()[0]["d"]
    )
    dates = spark.sql(
        "select explode(sequence("
        f"date_add(to_date('{forecast_end}'), 1), "
        f"date_add(current_date(), {horizon_days}), "
        "interval 1 day)) as scheduled_date"
    )
    normals = spark.table(config.GOLD_CLIMATE_NORMALS)

    return (
        dates.join(normals, F.month(F.col("scheduled_date")) == F.col("month"))
        .select(
            "destination_slug",
            "scheduled_date",
            "day_part",
            (F.col("wet_hour_fraction") * 100.0).alias("max_precipitation_probability"),
            (F.col("mean_precipitation") * _day_part_hours()).alias("sum_precipitation"),
            F.col("mean_apparent_temperature"),
            F.lit(None).cast(DoubleType()).alias("max_us_aqi"),
            F.lit(None).cast(DoubleType()).alias("mean_uv_index"),
            F.col("mean_wind_speed").alias("max_wind_speed"),
            F.lit(None).cast(TimestampType()).alias("forecast_run_ts"),
            F.lit("normals").alias("source"),
            F.lit(False).alias("aqi_known"),
        )
    )
