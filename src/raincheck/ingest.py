from datetime import datetime, timezone

from pyspark.sql import SparkSession
from pyspark.sql.types import (
    BooleanType,
    DoubleType,
    IntegerType,
    StringType,
    StructField,
    StructType,
    TimestampType,
)

from raincheck import config
from raincheck.activity_seed import ACTIVITIES
from raincheck.destinations import DESTINATIONS
from raincheck.openmeteo import fetch_air_quality, fetch_archive, fetch_forecast

SOURCES = ("forecast", "air_quality", "archive")
ARCHIVE_YEARS = (2021, 2022, 2023, 2024, 2025)

BRONZE_SCHEMA = StructType(
    [
        StructField("destination_slug", StringType(), False),
        StructField("source", StringType(), False),
        StructField("request_url", StringType(), False),
        StructField("fetched_at", TimestampType(), False),
        StructField("payload", StringType(), False),
    ]
)

REF_DESTINATIONS_SCHEMA = StructType(
    [
        StructField("slug", StringType(), False),
        StructField("name", StringType(), False),
        StructField("state", StringType(), False),
        StructField("region", StringType(), False),
        StructField("latitude", DoubleType(), False),
        StructField("longitude", DoubleType(), False),
        StructField("elevation_m", IntegerType(), True),
        StructField("wiki_title", StringType(), False),
    ]
)


REF_ACTIVITIES_SCHEMA = StructType(
    [
        StructField("destination_slug", StringType(), False),
        StructField("name", StringType(), False),
        StructField("kind", StringType(), False),
        StructField("is_outdoor", BooleanType(), False),
        StructField("typical_duration_hours", DoubleType(), False),
        StructField("exertion", IntegerType(), False),
        StructField("best_time_of_day", StringType(), False),
        StructField("description", StringType(), False),
    ]
)


def fetch_bronze_rows(
    destinations: list[dict],
    sources: tuple[str, ...] = SOURCES,
    archive_years: tuple[int, ...] = ARCHIVE_YEARS,
) -> list[tuple]:
    """Every API response for the given destinations, unparsed, as bronze rows."""
    rows = []
    for dest in destinations:
        lat, lon = dest["latitude"], dest["longitude"]
        if "forecast" in sources:
            rows.append(_row(dest["slug"], "forecast", fetch_forecast(lat, lon)))
        if "air_quality" in sources:
            rows.append(_row(dest["slug"], "air_quality", fetch_air_quality(lat, lon)))
        if "archive" in sources:
            for year in archive_years:
                resp = fetch_archive(lat, lon, f"{year}-01-01", f"{year}-12-31")
                rows.append(_row(dest["slug"], "archive", resp))
    return rows


def _row(slug: str, source: str, resp) -> tuple:
    return (slug, source, resp.request_url, datetime.now(timezone.utc), resp.body)


def write_bronze(spark: SparkSession, rows: list[tuple]) -> int:
    spark.createDataFrame(rows, BRONZE_SCHEMA).write.mode("append").saveAsTable(
        config.BRONZE_API_RESPONSES
    )
    return len(rows)


def write_ref_destinations(spark: SparkSession) -> int:
    spark.createDataFrame(DESTINATIONS, REF_DESTINATIONS_SCHEMA).write.mode(
        "overwrite"
    ).option("overwriteSchema", "true").saveAsTable(config.REF_DESTINATIONS)
    return len(DESTINATIONS)


def write_ref_activities(spark: SparkSession) -> int:
    spark.createDataFrame(ACTIVITIES, REF_ACTIVITIES_SCHEMA).write.mode(
        "overwrite"
    ).option("overwriteSchema", "true").saveAsTable(config.REF_ACTIVITIES)
    return len(ACTIVITIES)
