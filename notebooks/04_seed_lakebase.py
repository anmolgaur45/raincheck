# Databricks notebook source
# MAGIC %md
# MAGIC # Seed Lakebase
# MAGIC
# MAGIC One user, the reference data, two demo trips, and the gold tables the agent
# MAGIC reads. Everything here is idempotent: rerunning it upserts rather than
# MAGIC duplicating, so the change feed does not fill with churn.

# COMMAND ----------

import os
import sys

# Notebook runs from notebooks/, the modules live in src/.
sys.path.insert(0, os.path.abspath(os.path.join(os.getcwd(), "..", "src")))

from raincheck import lakebase, seed

# COMMAND ----------

conn = lakebase.connect()

# COMMAND ----------

# MAGIC %md ## Reference data

# COMMAND ----------

user_id = seed.seed_user(conn)
print(f"user_id {user_id}")
print(f"{seed.seed_destinations(conn)} destinations")
print(f"{seed.seed_activities(conn)} activities")
conn.commit()

# COMMAND ----------

# MAGIC %md ## Demo trips
# MAGIC
# MAGIC Munnar sits in July 2027, past the forecast horizon, so the agent has to
# MAGIC work from climate normals and say so. Jaisalmer sits inside the live
# MAGIC forecast because its dust conflict only exists there.

# COMMAND ----------

for trip_id, title, items in seed.seed_trips(conn, user_id):
    print(f"trip {trip_id} {title}: {items} items inserted")
conn.commit()

# COMMAND ----------

# MAGIC %md ## Gold tables
# MAGIC
# MAGIC plan.md has these arrive as managed synced tables. Every synced table
# MAGIC creation on this workspace fails with an empty-catalog error from the
# MAGIC Lakebase API, so they are copied in directly. Still rebuilt wholesale,
# MAGIC still read-only to the app, still absent from schema.sql.

# COMMAND ----------

print(seed.push_gold_tables(spark, conn))
conn.commit()

# COMMAND ----------

# MAGIC %md ## Is the demo conflict actually there

# COMMAND ----------

for row in lakebase.query(
    conn,
    """
    select day_part, round(score::numeric, 1) as score, dominant_penalty,
           round(dominant_metric::numeric, 0) as metric, dominant_metric_label, source
    from raincheck.gold_condition_scores
    where destination_slug = 'munnar' and activity_name = 'Meesapulimala trek'
      and scheduled_date = '2027-07-14'
    order by day_part
    """,
):
    print(row)

# COMMAND ----------

conn.close()
