# Databricks notebook source
# MAGIC %md
# MAGIC # CDF analytics
# MAGIC
# MAGIC Reads the Lakebase change feed out of Unity Catalog and rolls it up. Changes
# MAGIC flush roughly every 15 seconds, so give it a moment after exercising the
# MAGIC agent before expecting new rows.

# COMMAND ----------

import os
import sys

# Notebook runs from notebooks/, the modules live in src/.
sys.path.insert(0, os.path.abspath(os.path.join(os.getcwd(), "..", "src")))

from raincheck import cdf, config, lakebase

# COMMAND ----------

# MAGIC %md ## What the change feed holds

# COMMAND ----------

display(
    spark.sql(f"""
        select '{config.LB_AGENT_ACTIONS_HISTORY}' as table, _pg_change_type, count(*) as rows
        from {config.LB_AGENT_ACTIONS_HISTORY} group by 2
        union all
        select '{config.LB_ITINERARY_ITEMS_HISTORY}', _pg_change_type, count(*)
        from {config.LB_ITINERARY_ITEMS_HISTORY} group by 2
    """)
)

# COMMAND ----------

# MAGIC %md
# MAGIC An update arrives as a preimage and a postimage pair. That is what
# MAGIC `replica identity full` buys: without it the preimage is empty and a move
# MAGIC is indistinguishable from an insert.

# COMMAND ----------

display(
    spark.sql(f"""
        select _pg_change_type, item_id, scheduled_date, day_part, moved_from_day_part, reason
        from {config.LB_ITINERARY_ITEMS_HISTORY}
        where _pg_change_type like 'update%'
        order by item_id, _pg_lsn
        limit 10
    """)
)

# COMMAND ----------

# MAGIC %md ## Rollups

# COMMAND ----------

print(f"{cdf.build_agent_activity_daily(spark)} rows in {config.GOLD_AGENT_ACTIVITY_DAILY}")
print(f"{cdf.build_itinerary_churn(spark)} rows in {config.GOLD_ITINERARY_CHURN}")

# COMMAND ----------

display(spark.table(config.GOLD_AGENT_ACTIVITY_DAILY).orderBy("tool_name", "trigger"))

# COMMAND ----------

display(spark.table(config.GOLD_ITINERARY_CHURN))

# COMMAND ----------

# MAGIC %md ## Into Postgres for the app
# MAGIC
# MAGIC The app runtime has no Spark, so the rollups are copied across the same way
# MAGIC the condition scores are.

# COMMAND ----------

conn = lakebase.connect()
print(cdf.push_to_lakebase(spark, conn))
conn.commit()
conn.close()
