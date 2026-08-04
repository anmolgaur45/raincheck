# Databricks notebook source
# MAGIC %md
# MAGIC # Reference data and bronze ingestion
# MAGIC
# MAGIC Run the one destination slice first and check the row before the full load.
# MAGIC The full load is 140 API calls and 20 destinations of hourly archive data.

# COMMAND ----------

import os
import sys

# Notebook runs from notebooks/, the modules live in src/.
sys.path.insert(0, os.path.abspath(os.path.join(os.getcwd(), "..", "src")))

from raincheck import config, ingest
from raincheck.destinations import BY_SLUG, DESTINATIONS

# COMMAND ----------

spark.sql(f"create schema if not exists {config.CATALOG}.{config.SCHEMA}")

# COMMAND ----------

# MAGIC %md ## Reference tables

# COMMAND ----------

print(f"{ingest.write_ref_destinations(spark)} rows into {config.REF_DESTINATIONS}")

# COMMAND ----------

print(f"{ingest.write_ref_activities(spark)} rows into {config.REF_ACTIVITIES}")

# COMMAND ----------

# MAGIC %md ## One destination first

# COMMAND ----------

slice_rows = ingest.fetch_bronze_rows([BY_SLUG["munnar"]], archive_years=(2025,))
for slug, source, url, fetched_at, payload in slice_rows:
    print(f"{slug:<10} {source:<12} {len(payload):>9} bytes  {url[:80]}")

# COMMAND ----------

print(f"{ingest.write_bronze(spark, slice_rows)} rows into {config.BRONZE_API_RESPONSES}")

# COMMAND ----------

# MAGIC %md ## Full load
# MAGIC
# MAGIC Only run this once the slice above looks right. Bronze appends, so running
# MAGIC it twice doubles the payloads rather than replacing them.

# COMMAND ----------

rows = ingest.fetch_bronze_rows(DESTINATIONS)
print(f"{ingest.write_bronze(spark, rows)} rows into {config.BRONZE_API_RESPONSES}")

# COMMAND ----------

display(
    spark.table(config.BRONZE_API_RESPONSES)
    .groupBy("source")
    .agg({"payload": "count"})
    .withColumnRenamed("count(payload)", "rows")
)
