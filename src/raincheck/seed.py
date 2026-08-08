import psycopg

from raincheck import lakebase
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
