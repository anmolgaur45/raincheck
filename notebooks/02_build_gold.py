# Databricks notebook source
# MAGIC %md
# MAGIC # Silver and gold
# MAGIC
# MAGIC Silver explodes the bronze payloads. Archive and air quality drop replayed
# MAGIC hours; forecast keeps every run so drift stays visible.

# COMMAND ----------

import os
import sys

# Notebook runs from notebooks/, the modules live in src/.
sys.path.insert(0, os.path.abspath(os.path.join(os.getcwd(), "..", "src")))

from raincheck import config, scoring, transforms

# COMMAND ----------

# MAGIC %md ## Silver

# COMMAND ----------

print(f"{transforms.build_silver_forecast(spark)} rows in {config.SILVER_FORECAST_HOURLY}")

# COMMAND ----------

print(f"{transforms.build_silver_air_quality(spark)} rows in {config.SILVER_AIR_QUALITY_HOURLY}")

# COMMAND ----------

print(f"{transforms.build_silver_archive(spark)} rows in {config.SILVER_ARCHIVE_HOURLY}")

# COMMAND ----------

# MAGIC %md ## Gold

# COMMAND ----------

print(f"{transforms.build_climate_normals(spark)} rows in {config.GOLD_CLIMATE_NORMALS}")

# COMMAND ----------

print(f"{scoring.build_condition_scores(spark)} rows in {config.GOLD_CONDITION_SCORES}")

# COMMAND ----------

# MAGIC %md ## Does the scoring discriminate
# MAGIC
# MAGIC Weights are hand tuned. If everything scores badly, or nothing does, they
# MAGIC are wrong and the agent's repairs stop meaning anything.

# COMMAND ----------

display(
    spark.sql(f"""
        select source, aqi_known, dominant_penalty, count(*) as rows,
               round(avg(score), 1) as mean_score,
               sum(case when score < {config.CONFLICT_THRESHOLD} then 1 else 0 end) as conflicts
        from {config.GOLD_CONDITION_SCORES}
        group by source, aqi_known, dominant_penalty
        order by rows desc
    """)
)

# COMMAND ----------

display(
    spark.sql(f"""
        select destination_slug, activity_name, scheduled_date, day_part,
               round(score, 1) as score, dominant_penalty,
               round(dominant_metric, 1) as dominant_metric, dominant_metric_label
        from {config.GOLD_CONDITION_SCORES}
        where destination_slug in ('munnar', 'delhi')
          and score < {config.CONFLICT_THRESHOLD}
        order by score
        limit 20
    """)
)
