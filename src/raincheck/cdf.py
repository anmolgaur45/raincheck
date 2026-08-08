import psycopg
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from raincheck import config, lakebase

AGENT_ACTIVITY_DAILY_SQL = f"""
select date(created_at) as activity_date,
       tool_name,
       trigger,
       count(*) as calls,
       sum(case when is_write then 1 else 0 end) as writes,
       sum(case when outcome <> 'ok' then 1 else 0 end) as errors,
       cast(percentile_approx(latency_ms, 0.5) as bigint) as p50_latency_ms
from {config.LB_AGENT_ACTIONS_HISTORY}
where _pg_change_type = 'insert'
group by 1, 2, 3
"""

# The trigger lives on agent_actions and the change lives on itinerary_items, and
# the tool decorator commits the write before it logs, so the two land in
# different Postgres transactions and _pg_xid cannot join them. tool_args carries
# the item_id, and the itinerary history carries that item's trip, which is what
# ties a move back to the reason it happened.
ITINERARY_CHURN_SQL = f"""
with actions as (
    select trigger,
           tool_name,
           get_json_object(tool_args, '$.item_id') as item_id,
           get_json_object(tool_args, '$.trip_id') as trip_id
    from {config.LB_AGENT_ACTIONS_HISTORY}
    where _pg_change_type = 'insert' and is_write and outcome = 'ok'
),
items as (
    select distinct item_id, trip_id from {config.LB_ITINERARY_ITEMS_HISTORY}
),
resolved as (
    select coalesce(cast(a.trip_id as bigint), i.trip_id) as trip_id,
           a.tool_name,
           a.trigger
    from actions a
    left join items i on i.item_id = cast(a.item_id as bigint)
)
select trip_id,
       sum(case when tool_name = 'move_itinerary_item' then 1 else 0 end) as moves,
       sum(case when tool_name = 'remove_itinerary_item' then 1 else 0 end) as drops,
       sum(case when tool_name = 'add_itinerary_item' then 1 else 0 end) as adds,
       sum(case when tool_name = 'move_itinerary_item' and trigger = 'conflict_scan'
                then 1 else 0 end) as moves_from_conflict_scan
from resolved
where trip_id is not null
group by trip_id
"""

AGENT_ACTIVITY_DAILY_DDL = """
create table raincheck.gold_agent_activity_daily (
    activity_date date not null,
    tool_name text not null,
    trigger text not null,
    calls bigint not null,
    writes bigint not null,
    errors bigint not null,
    p50_latency_ms bigint,
    primary key (activity_date, tool_name, trigger)
)
"""

ITINERARY_CHURN_DDL = """
create table raincheck.gold_itinerary_churn (
    trip_id bigint primary key,
    moves bigint not null,
    drops bigint not null,
    adds bigint not null,
    moves_from_conflict_scan bigint not null,
    conflict_scan_share double precision
)
"""


def build_agent_activity_daily(spark: SparkSession) -> int:
    frame = spark.sql(AGENT_ACTIVITY_DAILY_SQL)
    frame.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(
        config.GOLD_AGENT_ACTIVITY_DAILY
    )
    return frame.count()


def build_itinerary_churn(spark: SparkSession) -> int:
    frame = spark.sql(ITINERARY_CHURN_SQL).withColumn(
        "conflict_scan_share",
        F.when(F.col("moves") > 0, F.col("moves_from_conflict_scan") / F.col("moves")),
    )
    frame.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(
        config.GOLD_ITINERARY_CHURN
    )
    return frame.count()


def push_to_lakebase(spark: SparkSession, conn: psycopg.Connection) -> dict[str, int]:
    """Copy the two rollups into Postgres so the app can read them without Spark."""
    targets = [
        ("raincheck.gold_agent_activity_daily", AGENT_ACTIVITY_DAILY_DDL,
         ["activity_date", "tool_name", "trigger", "calls", "writes", "errors", "p50_latency_ms"],
         config.GOLD_AGENT_ACTIVITY_DAILY),
        ("raincheck.gold_itinerary_churn", ITINERARY_CHURN_DDL,
         ["trip_id", "moves", "drops", "adds", "moves_from_conflict_scan", "conflict_scan_share"],
         config.GOLD_ITINERARY_CHURN),
    ]
    counts = {}
    for table, ddl, columns, source in targets:
        lakebase.execute(conn, f"drop table if exists {table}")
        lakebase.execute(conn, ddl)
        statement = f"copy {table} ({', '.join(columns)}) from stdin"
        with conn.cursor() as cur, cur.copy(statement) as copy:
            for row in spark.table(source).select(*columns).toLocalIterator():
                copy.write_row(tuple(row))
        counts[table] = lakebase.query(conn, f"select count(*) as n from {table}")[0]["n"]
    return counts
