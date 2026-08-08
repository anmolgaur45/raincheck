import functools
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable

import mlflow
import psycopg

from raincheck import config, indexing, lakebase


@dataclass
class Context:
    """One chat session. session_id threads through every action it logs."""

    conn: psycopg.Connection
    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    trigger: str = "user"


@dataclass
class Tool:
    name: str
    call: Callable
    schema: dict
    is_write: bool


REGISTRY: dict[str, Tool] = {}


def _log_action(
    ctx: Context,
    name: str,
    args: dict,
    is_write: bool,
    outcome: str,
    reason: str | None,
    latency_ms: int,
) -> None:
    lakebase.execute(
        ctx.conn,
        """
        insert into agent_actions
            (session_id, tool_name, tool_args, is_write, trigger, outcome, reason, latency_ms)
        values (%s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (ctx.session_id, name, json.dumps(args, default=str), is_write, ctx.trigger,
         outcome, reason, latency_ms),
    )
    ctx.conn.commit()


def tool(schema: dict, is_write: bool = False):
    """Register a tool and wrap it in a span, a timer and an agent_actions row.

    Every call is logged whether it succeeds or not, because a tool that failed
    is exactly the thing the activity tab needs to show.
    """

    def decorate(fn):
        name = fn.__name__

        @functools.wraps(fn)
        def call(ctx: Context, **kwargs):
            started = time.perf_counter()
            outcome = "error"
            with mlflow.start_span(name=name) as span:
                span.set_inputs(kwargs)
                try:
                    result = fn(ctx, **kwargs)
                    outcome = "ok"
                    span.set_outputs(result)
                    ctx.conn.commit()
                    return result
                except Exception as exc:
                    ctx.conn.rollback()
                    outcome = f"error:{type(exc).__name__}"
                    raise
                finally:
                    _log_action(
                        ctx, name, kwargs, is_write, outcome, kwargs.get("reason"),
                        int((time.perf_counter() - started) * 1000),
                    )

        REGISTRY[name] = Tool(name, call, schema, is_write)
        return call

    return decorate


def tool_schemas() -> list[dict]:
    return [{"type": "function", "function": t.schema} for t in REGISTRY.values()]


def _object(properties: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": properties, "required": required}


@tool(
    schema={
        "name": "get_itinerary",
        "description": "Every scheduled item on a trip, with its activity and day part.",
        "parameters": _object({"trip_id": {"type": "integer"}}, ["trip_id"]),
    }
)
def get_itinerary(ctx: Context, trip_id: int) -> list[dict]:
    return lakebase.query(
        ctx.conn,
        """
        select i.item_id, a.activity_id, a.name as activity_name, a.is_outdoor, a.exertion,
               a.best_time_of_day, i.scheduled_date, i.day_part,
               i.moved_from_date, i.moved_from_day_part, i.reason
        from itinerary_items i
        join activities a on a.activity_id = i.activity_id
        where i.trip_id = %s
        order by i.scheduled_date, i.day_part
        """,
        (trip_id,),
    )


@tool(
    schema={
        "name": "check_conflicts",
        "description": (
            "Itinerary items whose condition score is below the conflict threshold, "
            "each with the dominant penalty and the number behind it."
        ),
        "parameters": _object({"trip_id": {"type": "integer"}}, ["trip_id"]),
    }
)
def check_conflicts(ctx: Context, trip_id: int) -> list[dict]:
    return lakebase.query(
        ctx.conn,
        """
        select i.item_id, a.name as activity_name, i.scheduled_date, i.day_part,
               round(s.score::numeric, 1) as score, s.dominant_penalty,
               round(s.dominant_metric::numeric, 0) as dominant_metric,
               s.dominant_metric_label, s.source, s.aqi_known
        from itinerary_items i
        join trips t on t.trip_id = i.trip_id
        join activities a on a.activity_id = i.activity_id
        join gold_condition_scores s
          on s.destination_slug = t.destination_slug
         and s.activity_name = a.name
         and s.scheduled_date = i.scheduled_date
         and s.day_part = i.day_part
        where i.trip_id = %s and s.score < %s
        order by s.score
        """,
        (trip_id, config.CONFLICT_THRESHOLD),
    )


@tool(
    schema={
        "name": "get_conditions",
        "description": (
            "Day part condition scores for a destination over a date range. The "
            "source field says whether these came from the forecast or from five "
            "year climate normals."
        ),
        "parameters": _object(
            {
                "destination_slug": {"type": "string"},
                "start_date": {"type": "string", "description": "YYYY-MM-DD"},
                "end_date": {"type": "string", "description": "YYYY-MM-DD"},
            },
            ["destination_slug", "start_date", "end_date"],
        ),
    }
)
def get_conditions(ctx: Context, destination_slug: str, start_date: str, end_date: str) -> list[dict]:
    return lakebase.query(
        ctx.conn,
        """
        select scheduled_date, day_part, activity_name,
               round(score::numeric, 1) as score, dominant_penalty,
               round(dominant_metric::numeric, 0) as dominant_metric,
               dominant_metric_label, source, aqi_known
        from gold_condition_scores
        where destination_slug = %s and scheduled_date between %s and %s
        order by scheduled_date, day_part, score
        """,
        (destination_slug, start_date, end_date),
    )


@tool(
    schema={
        "name": "search_activities",
        "description": "Semantic search over destination text, joined back to bookable activities.",
        "parameters": _object(
            {
                "query": {"type": "string"},
                "destination_slug": {"type": "string"},
                "limit": {"type": "integer"},
            },
            ["query"],
        ),
    }
)
def search_activities(
    ctx: Context, query: str, destination_slug: str | None = None, limit: int = 5
) -> list[dict]:
    hits = indexing.search(query, destination_slug=destination_slug, limit=limit)
    slugs = sorted({hit["destination_slug"] for hit in hits})
    if not slugs:
        return []
    activities = lakebase.query(
        ctx.conn,
        """
        select activity_id, destination_slug, name, kind, is_outdoor, exertion, best_time_of_day
        from activities where destination_slug = any(%s)
        """,
        (slugs,),
    )
    return [{"passage": hit["body"], "section_path": hit["section_path"],
             "destination_slug": hit["destination_slug"]} for hit in hits] + activities


@tool(
    schema={
        "name": "get_destination_brief",
        "description": "Passages about a destination from Wikipedia and Wikivoyage, with section paths.",
        "parameters": _object(
            {"destination_slug": {"type": "string"}, "question": {"type": "string"}},
            ["destination_slug", "question"],
        ),
    }
)
def get_destination_brief(ctx: Context, destination_slug: str, question: str) -> list[dict]:
    return [
        {"page_title": hit["page_title"], "section_path": hit["section_path"], "passage": hit["body"]}
        for hit in indexing.search(question, destination_slug=destination_slug, limit=5)
    ]


@tool(
    schema={
        "name": "add_itinerary_item",
        "description": "Schedule an activity on a trip. Requires a reason the traveller will read.",
        "parameters": _object(
            {
                "trip_id": {"type": "integer"},
                "activity_id": {"type": "integer"},
                "scheduled_date": {"type": "string", "description": "YYYY-MM-DD"},
                "day_part": {"type": "string", "enum": [name for name, _, _ in config.DAY_PARTS]},
                "reason": {"type": "string"},
            },
            ["trip_id", "activity_id", "scheduled_date", "day_part", "reason"],
        ),
    },
    is_write=True,
)
def add_itinerary_item(
    ctx: Context, trip_id: int, activity_id: int, scheduled_date: str, day_part: str, reason: str
) -> dict:
    rows = lakebase.query(
        ctx.conn,
        """
        insert into itinerary_items (trip_id, activity_id, scheduled_date, day_part, reason)
        values (%s, %s, %s, %s, %s) returning item_id
        """,
        (trip_id, activity_id, scheduled_date, day_part, reason),
    )
    return {"item_id": rows[0]["item_id"]}


@tool(
    schema={
        "name": "move_itinerary_item",
        "description": (
            "Move an item to a different date or day part. Records where it came "
            "from. Requires a reason naming the condition that caused the move."
        ),
        "parameters": _object(
            {
                "item_id": {"type": "integer"},
                "new_date": {"type": "string", "description": "YYYY-MM-DD"},
                "new_day_part": {"type": "string", "enum": [name for name, _, _ in config.DAY_PARTS]},
                "reason": {"type": "string"},
            },
            ["item_id", "new_date", "new_day_part", "reason"],
        ),
    },
    is_write=True,
)
def move_itinerary_item(
    ctx: Context, item_id: int, new_date: str, new_day_part: str, reason: str
) -> dict:
    # moved_from_* is set from the row's current values in the same statement, so
    # the trip tab can show what the slot used to be.
    rows = lakebase.query(
        ctx.conn,
        """
        update itinerary_items
           set moved_from_date = scheduled_date,
               moved_from_day_part = day_part,
               scheduled_date = %s,
               day_part = %s,
               reason = %s,
               updated_at = now()
         where item_id = %s
        returning item_id, moved_from_date, moved_from_day_part, scheduled_date, day_part
        """,
        (new_date, new_day_part, reason, item_id),
    )
    if not rows:
        raise LookupError(f"no itinerary item {item_id}")
    return rows[0]


@tool(
    schema={
        "name": "remove_itinerary_item",
        "description": "Drop an item from the itinerary. Requires a reason.",
        "parameters": _object(
            {"item_id": {"type": "integer"}, "reason": {"type": "string"}},
            ["item_id", "reason"],
        ),
    },
    is_write=True,
)
def remove_itinerary_item(ctx: Context, item_id: int, reason: str) -> dict:
    removed = lakebase.execute(ctx.conn, "delete from itinerary_items where item_id = %s", (item_id,))
    if not removed:
        raise LookupError(f"no itinerary item {item_id}")
    return {"item_id": item_id, "removed": True}


@tool(
    schema={
        "name": "save_packing_item",
        "description": "Add something to the packing list, with the reason it is needed.",
        "parameters": _object(
            {
                "trip_id": {"type": "integer"},
                "item": {"type": "string"},
                "category": {"type": "string"},
                "reason": {"type": "string"},
            },
            ["trip_id", "item", "category", "reason"],
        ),
    },
    is_write=True,
)
def save_packing_item(ctx: Context, trip_id: int, item: str, category: str, reason: str) -> dict:
    rows = lakebase.query(
        ctx.conn,
        """
        insert into packing_items (trip_id, item, category, reason)
        values (%s, %s, %s, %s) returning packing_id
        """,
        (trip_id, item, category, reason),
    )
    return {"packing_id": rows[0]["packing_id"]}


@tool(
    schema={
        "name": "save_trip_note",
        "description": "Save a note against the trip.",
        "parameters": _object(
            {"trip_id": {"type": "integer"}, "body": {"type": "string"}},
            ["trip_id", "body"],
        ),
    },
    is_write=True,
)
def save_trip_note(ctx: Context, trip_id: int, body: str) -> dict:
    rows = lakebase.query(
        ctx.conn,
        "insert into trip_notes (trip_id, body) values (%s, %s) returning note_id",
        (trip_id, body),
    )
    return {"note_id": rows[0]["note_id"]}
