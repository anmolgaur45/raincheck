import psycopg
from pyspark.sql import SparkSession

from raincheck import config, lakebase
from raincheck.activity_seed import ACTIVITIES
from raincheck.destinations import DESTINATIONS

DEMO_USER = "Anmol Gaur"

# Munnar in July sits in the normals path, so the agent has to say it is working
# from climate history rather than a forecast. The afternoon trek is the conflict
# the demo turns on: 44.1 against 83.1 for the same trek at early morning.
#
# Jaisalmer sits inside the live forecast because its dust only exists there.
# Climate normals carry no air quality at all, so this trip stops producing a
# conflict once the forecast window rolls past it.
DEMO_TRIPS = [
    {
        "destination_slug": "munnar",
        "title": "Munnar monsoon week",
        "start_date": "2027-07-14",
        "end_date": "2027-07-18",
        "items": [
            ("Meesapulimala trek", "2027-07-14", "afternoon"),
            ("KDHP Tea Museum", "2027-07-14", "evening"),
            ("Eravikulam National Park", "2027-07-15", "morning"),
            ("Mattupetty Dam boating", "2027-07-15", "afternoon"),
            ("Kolukkumalai sunrise jeep", "2027-07-16", "afternoon"),
            ("Eravikulam National Park", "2027-07-17", "morning"),
        ],
    },
    {
        "destination_slug": "jaisalmer",
        "title": "Jaisalmer desert run",
        "start_date": "2026-08-05",
        "end_date": "2026-08-08",
        "items": [
            ("Jaisalmer Fort", "2026-08-05", "morning"),
            ("Bada Bagh cenotaphs", "2026-08-05", "evening"),
            ("Patwon ki Haveli", "2026-08-06", "morning"),
            ("Sam sand dunes camel safari", "2026-08-06", "evening"),
            ("Gadisar Lake", "2026-08-07", "early_morning"),
        ],
    },
]


CONDITION_SCORE_COLUMNS = [
    "destination_slug", "scheduled_date", "day_part", "activity_name", "source", "aqi_known",
    "max_precipitation_probability", "sum_precipitation", "mean_apparent_temperature",
    "max_us_aqi", "mean_uv_index", "max_wind_speed",
    "penalty_rain", "penalty_heat", "penalty_cold", "penalty_aqi",
    "penalty_uv", "penalty_wind", "penalty_timing",
    "score", "dominant_penalty", "dominant_penalty_value", "dominant_metric", "dominant_metric_label",
]

CLIMATE_NORMAL_COLUMNS = [
    "destination_slug", "month", "day_part",
    "mean_apparent_temperature", "p90_apparent_temperature", "wet_hour_fraction",
    "mean_precipitation", "mean_wind_speed", "hours_observed",
]

CONDITION_SCORES_DDL = """
create table raincheck.gold_condition_scores (
    destination_slug text not null,
    scheduled_date date not null,
    day_part text not null,
    activity_name text not null,
    source text not null,
    aqi_known boolean not null,
    max_precipitation_probability double precision,
    sum_precipitation double precision,
    mean_apparent_temperature double precision,
    max_us_aqi double precision,
    mean_uv_index double precision,
    max_wind_speed double precision,
    penalty_rain double precision,
    penalty_heat double precision,
    penalty_cold double precision,
    penalty_aqi double precision,
    penalty_uv double precision,
    penalty_wind double precision,
    penalty_timing double precision,
    score double precision not null,
    dominant_penalty text,
    dominant_penalty_value double precision,
    dominant_metric double precision,
    dominant_metric_label text,
    primary key (destination_slug, scheduled_date, day_part, activity_name)
)
"""

CLIMATE_NORMALS_DDL = """
create table raincheck.gold_climate_normals (
    destination_slug text not null,
    month integer not null,
    day_part text not null,
    mean_apparent_temperature double precision,
    p90_apparent_temperature double precision,
    wet_hour_fraction double precision,
    mean_precipitation double precision,
    mean_wind_speed double precision,
    hours_observed bigint,
    primary key (destination_slug, month, day_part)
)
"""


def push_gold_tables(spark: SparkSession, conn: psycopg.Connection) -> dict[str, int]:
    """Copy the gold tables into Postgres so the agent and app read one store.

    plan.md has these arrive as managed synced tables. This workspace rejects
    every synced table creation with an empty-catalog error from the Lakebase
    API, so they are pushed directly instead. They are still rebuilt wholesale
    and still read-only to the app, and schema.sql still does not declare them.
    """
    counts = {}
    targets = [
        ("raincheck.gold_condition_scores", CONDITION_SCORES_DDL,
         CONDITION_SCORE_COLUMNS, config.GOLD_CONDITION_SCORES),
        ("raincheck.gold_climate_normals", CLIMATE_NORMALS_DDL,
         CLIMATE_NORMAL_COLUMNS, config.GOLD_CLIMATE_NORMALS),
    ]
    for table, ddl, columns, source in targets:
        lakebase.execute(conn, f"drop table if exists {table}")
        lakebase.execute(conn, ddl)
        statement = f"copy {table} ({', '.join(columns)}) from stdin"
        with conn.cursor() as cur, cur.copy(statement) as copy:
            for row in spark.table(source).select(*columns).toLocalIterator():
                copy.write_row(tuple(row))
        counts[table] = lakebase.query(conn, f"select count(*) as n from {table}")[0]["n"]
    lakebase.execute(
        conn,
        "create index if not exists gold_condition_scores_lookup_idx"
        " on raincheck.gold_condition_scores (destination_slug, scheduled_date, day_part)",
    )
    return counts


def seed_user(conn: psycopg.Connection) -> int:
    existing = lakebase.query(conn, "select user_id from users where name = %s", (DEMO_USER,))
    if existing:
        return existing[0]["user_id"]
    rows = lakebase.query(
        conn, "insert into users (name) values (%s) returning user_id", (DEMO_USER,)
    )
    return rows[0]["user_id"]


def seed_destinations(conn: psycopg.Connection) -> int:
    return lakebase.execute_many(
        conn,
        """
        insert into destinations (slug, name, state, region, latitude, longitude, elevation_m, wiki_title)
        values (%s, %s, %s, %s, %s, %s, %s, %s)
        on conflict (slug) do update set
            name = excluded.name, state = excluded.state, region = excluded.region,
            latitude = excluded.latitude, longitude = excluded.longitude,
            elevation_m = excluded.elevation_m, wiki_title = excluded.wiki_title
        """,
        [
            (
                d["slug"], d["name"], d["state"], d["region"],
                d["latitude"], d["longitude"], d["elevation_m"], d["wiki_title"],
            )
            for d in DESTINATIONS
        ],
    )


def seed_activities(conn: psycopg.Connection) -> int:
    return lakebase.execute_many(
        conn,
        """
        insert into activities (destination_slug, name, kind, is_outdoor,
                                typical_duration_hours, exertion, best_time_of_day, description)
        values (%s, %s, %s, %s, %s, %s, %s, %s)
        on conflict (destination_slug, name) do update set
            kind = excluded.kind, is_outdoor = excluded.is_outdoor,
            typical_duration_hours = excluded.typical_duration_hours,
            exertion = excluded.exertion, best_time_of_day = excluded.best_time_of_day,
            description = excluded.description
        """,
        [
            (
                a["destination_slug"], a["name"], a["kind"], a["is_outdoor"],
                a["typical_duration_hours"], a["exertion"], a["best_time_of_day"], a["description"],
            )
            for a in ACTIVITIES
        ],
    )


def seed_trips(conn: psycopg.Connection, user_id: int) -> list[tuple[int, str, int]]:
    """Insert any demo trip that is not already there, with its itinerary."""
    created = []
    for trip in DEMO_TRIPS:
        existing = lakebase.query(
            conn,
            "select trip_id from trips where user_id = %s and destination_slug = %s and start_date = %s",
            (user_id, trip["destination_slug"], trip["start_date"]),
        )
        if existing:
            created.append((existing[0]["trip_id"], trip["title"], 0))
            continue

        trip_id = lakebase.query(
            conn,
            """
            insert into trips (user_id, destination_slug, title, start_date, end_date)
            values (%s, %s, %s, %s, %s) returning trip_id
            """,
            (
                user_id, trip["destination_slug"], trip["title"],
                trip["start_date"], trip["end_date"],
            ),
        )[0]["trip_id"]

        activity_ids = {
            row["name"]: row["activity_id"]
            for row in lakebase.query(
                conn,
                "select activity_id, name from activities where destination_slug = %s",
                (trip["destination_slug"],),
            )
        }
        # reason stays null on seeded rows. It is what the agent writes to explain
        # a change, so filling it here would make the seed look like agent work.
        inserted = lakebase.execute_many(
            conn,
            """
            insert into itinerary_items (trip_id, activity_id, scheduled_date, day_part)
            values (%s, %s, %s, %s)
            """,
            [
                (trip_id, activity_ids[name], scheduled_date, day_part)
                for name, scheduled_date, day_part in trip["items"]
            ],
        )
        created.append((trip_id, trip["title"], inserted))
    return created
