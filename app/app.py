import os
import sys

import pandas as pd
import streamlit as st

# The app is deployed from the repo root so it can import the same modules the
# notebooks use, rather than keeping a second copy of the logic.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from raincheck import agent, config, lakebase, tools

st.set_page_config(page_title="raincheck", layout="wide")

DAY_PART_ORDER = {name: index for index, (name, _, _) in enumerate(config.DAY_PARTS)}


def connection():
    """One Lakebase connection per session, reopened when its token expires."""
    conn = st.session_state.get("conn")
    if conn is not None and not conn.closed:
        try:
            lakebase.query(conn, "select 1")
            return conn
        except Exception:
            conn.close()
    conn = lakebase.connect()
    st.session_state.conn = conn
    st.session_state.ctx = tools.Context(conn=conn)
    return conn


conn = connection()
ctx = st.session_state.ctx

user = lakebase.query(conn, "select user_id, name from users order by user_id limit 1")[0]
trips = lakebase.query(
    conn,
    """
    select t.trip_id, t.title, t.destination_slug, t.start_date, t.end_date, d.name as destination
    from trips t join destinations d on d.slug = t.destination_slug
    where t.user_id = %s order by t.trip_id
    """,
    (user["user_id"],),
)

with st.sidebar:
    st.header("raincheck")
    st.caption(f"signed in as {user['name']}")
    labels = {t["trip_id"]: f"{t['title']} ({t['destination']})" for t in trips}
    trip_id = st.selectbox("Trip", list(labels), format_func=lambda i: labels[i])
    trip = next(t for t in trips if t["trip_id"] == trip_id)
    st.caption(f"{trip['start_date']} to {trip['end_date']}")
    st.caption(f"session {ctx.session_id[:8]}")

chat_tab, trip_tab, conditions_tab, activity_tab = st.tabs(
    ["Chat", "Trip", "Conditions", "Activity"]
)


with chat_tab:
    st.subheader("Ask the agent")
    st.caption(
        "It calls check_conflicts before answering anything about planning or "
        "changing a trip, without being asked."
    )

    for entry in st.session_state.get("chat", []):
        with st.chat_message(entry["role"]):
            st.markdown(entry["content"])
            for call in entry.get("tool_calls", []):
                reason = call["arguments"].get("reason")
                label = f"`{call['name']}`" + (f" — {reason}" if reason else "")
                st.markdown(f"<small>{label}</small>", unsafe_allow_html=True)

    prompt = st.chat_input("Review my trip, or ask what to pack")
    if prompt:
        st.session_state.setdefault("chat", []).append({"role": "user", "content": prompt})
        with st.spinner("thinking"):
            result = agent.run(ctx, f"{prompt}\n\n(trip_id is {trip_id})")
        st.session_state.chat.append(
            {"role": "assistant", "content": result["reply"], "tool_calls": result["tool_calls"]}
        )
        st.rerun()


with trip_tab:
    st.subheader(trip["title"])
    # Queried directly rather than through the tool, because rendering a page is
    # not an agent action and should not land in agent_actions.
    items = lakebase.query(
        conn,
        """
        select a.name as activity_name, i.scheduled_date, i.day_part,
               i.moved_from_date, i.moved_from_day_part, i.reason
        from itinerary_items i
        join activities a on a.activity_id = i.activity_id
        where i.trip_id = %s
        order by i.scheduled_date, i.day_part
        """,
        (trip_id,),
    )
    if not items:
        st.info("Nothing scheduled yet.")
    for day in sorted({item["scheduled_date"] for item in items}):
        st.markdown(f"**{day:%A %d %B %Y}**")
        for item in sorted(
            (i for i in items if i["scheduled_date"] == day),
            key=lambda i: DAY_PART_ORDER.get(i["day_part"], 9),
        ):
            slot = item["day_part"].replace("_", " ")
            line = f"- {slot} — {item['activity_name']}"
            if item["moved_from_day_part"]:
                line += (
                    f"  \n  moved from {item['moved_from_day_part'].replace('_', ' ')}"
                    f" on {item['moved_from_date']:%d %b}"
                )
            st.markdown(line)
            if item["reason"]:
                st.caption(item["reason"])


with conditions_tab:
    st.subheader("Condition scores by day part")
    scores = lakebase.query(
        conn,
        """
        select scheduled_date, day_part, activity_name, round(score::numeric, 1) as score,
               dominant_penalty, dominant_metric_label, source, aqi_known
        from gold_condition_scores
        where destination_slug = %s and scheduled_date between %s and %s
        order by scheduled_date, day_part, score
        """,
        (trip["destination_slug"], trip["start_date"], trip["end_date"]),
    )
    if not scores:
        st.info("No scores cover these dates.")
    else:
        frame = pd.DataFrame(scores)
        sources = sorted(frame["source"].unique())
        st.caption(
            f"source: {', '.join(sources)}"
            + ("  ·  normals are five year climate averages, not a forecast" if "normals" in sources else "")
        )
        if not frame["aqi_known"].any():
            st.caption("no air quality data covers these dates")
        st.dataframe(
            frame.pivot_table(
                index="activity_name", columns=["scheduled_date", "day_part"],
                values="score", aggfunc="first",
            ),
            use_container_width=True,
        )
        conflicts = frame[frame["score"] < config.CONFLICT_THRESHOLD]
        if not conflicts.empty:
            st.markdown(f"**Below the conflict threshold of {config.CONFLICT_THRESHOLD}**")
            st.dataframe(
                conflicts[["scheduled_date", "day_part", "activity_name", "score", "dominant_metric_label"]],
                use_container_width=True, hide_index=True,
            )


with activity_tab:
    st.subheader("Agent activity")
    st.caption(
        "Built from the Lakebase change data feed: every insert and update on the "
        "agent's tables is captured in Unity Catalog and rolled up in Delta."
    )

    churn = lakebase.query(
        conn, "select * from gold_itinerary_churn where trip_id = %s", (trip_id,)
    )
    daily = lakebase.query(
        conn,
        """
        select activity_date, tool_name, trigger, calls, writes, errors, p50_latency_ms
        from gold_agent_activity_daily order by activity_date desc, calls desc
        """,
    )

    if not daily:
        st.info("No rollup yet. Run notebooks/05_cdf_analytics.py after using the agent.")
    else:
        frame = pd.DataFrame(daily)
        left, middle, right = st.columns(3)
        left.metric("Tool calls", int(frame["calls"].sum()))
        middle.metric("Writes", int(frame["writes"].sum()))
        right.metric("Errors", int(frame["errors"].sum()))

        if churn and churn[0]["moves"]:
            row = churn[0]
            st.markdown(
                f"**{row['conflict_scan_share']:.0%} of itinerary moves on this trip came "
                f"from the agent finding a problem**, not from being asked "
                f"({row['moves_from_conflict_scan']} of {row['moves']})."
            )

        st.markdown("**By tool and trigger**")
        st.dataframe(frame, use_container_width=True, hide_index=True)
