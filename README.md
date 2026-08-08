# raincheck

A trip planner for twenty Indian destinations that refuses to let you schedule a
trek in the middle of a monsoon afternoon.

The interesting part is not the weather data. It is that an agent reads the
conditions, finds the items on your itinerary that will not work, moves them, and
tells you which number made it do that. Every change it makes is written to
Postgres, captured by change data feed, and rolled back up into Delta so you can
ask how much of the planning the agent did on its own initiative.

Built on Databricks Free Edition over about a day.

## What it actually does

Seed a trip to Munnar in mid-July, put a high altitude trek in an afternoon slot,
and ask the agent to review it. It calls `check_conflicts` before answering,
without being told to. It finds the trek scoring 44.1 out of 100, checks the
other slots on days the trip already covers, moves the trek to early morning
where the same activity scores 83.1, and says why:

> Afternoon rainfall probability is 88%. The condition data used here come from
> five year climate averages, not from a live forecast.

That second sentence matters. July 2027 is past any forecast horizon, so the
scores behind that decision come from five years of hourly history rather than a
prediction, and the agent is required to say so rather than let you assume.

## Architecture

```mermaid
flowchart TB
    subgraph sources ["External sources"]
        OM[Open-Meteo<br/>forecast, air quality, archive]
        WIKI[Wikipedia and Wikivoyage<br/>action API]
    end

    subgraph delta ["Unity Catalog: workspace.raincheck"]
        BRONZE[bronze_api_responses<br/>raw JSON, 143 rows]
        SILVER[silver_forecast_hourly<br/>silver_air_quality_hourly<br/>silver_archive_hourly<br/>591,936 rows]
        NORMALS[gold_climate_normals<br/>960 rows]
        SCORES[gold_condition_scores<br/>148,000 rows]
        CHUNKS[text_chunks<br/>1,239 chunks, 1024-dim]
        ROLLUP[gold_agent_activity_daily<br/>gold_itinerary_churn]
    end

    INDEX[[Vector Search<br/>Delta Sync index]]

    subgraph pg ["Lakebase Postgres: schema raincheck"]
        REF[users, destinations<br/>activities, trips]
        OWNED[itinerary_items, packing_items<br/>trip_notes, agent_actions]
        COPY[gold_condition_scores<br/>gold_climate_normals]
    end

    subgraph cdfout ["raincheck_ops.raincheck_cdf, S3 backed"]
        HIST[lb_itinerary_items_history<br/>lb_agent_actions_history<br/>lb_packing_items_history]
    end

    AGENT{{Agent<br/>10 tools, 8 iteration loop}}
    APP[Streamlit app<br/>chat, trip, conditions, activity]

    OM --> BRONZE --> SILVER
    SILVER --> NORMALS
    SILVER --> SCORES
    NORMALS --> SCORES
    WIKI --> CHUNKS --> INDEX

    SCORES --> COPY
    NORMALS --> COPY

    AGENT -- reads --> COPY
    AGENT -- reads --> REF
    AGENT -- reads and writes --> OWNED
    AGENT -- semantic search --> INDEX

    OWNED -- change data feed --> HIST --> ROLLUP --> COPY
    APP --> AGENT
    APP -- reads --> pg
```

Two things about that diagram are worth calling out.

The agent reads from Postgres, never from Delta. The app and the agent share one
low latency store, and nothing in the request path touches Spark. Which is why
the app runs on a container with no Spark installed at all.

The loop at the bottom is the point of the whole change data feed requirement.
The agent writes to Postgres, Postgres publishes those writes to Delta, Delta
rolls them up, and the rollup goes back to Postgres for the app to read. The
analytics are built from the database's own write ahead log rather than from
anything the application chose to report about itself.

## The pipeline

Ingestion is one call per destination for the 16 day forecast, one for the 7 day
air quality forecast, and one per year for five years of hourly archive. Call it
140 requests, landing 143 rows in bronze. Bronze stores the response body
unparsed with the request URL next to it, so a parsing bug is fixable without
going back to the API.

The 143 against 140 is deliberate. I ran a single destination slice before the
full load, and bronze appends, so Munnar's three payloads are in there twice.
Not damage, but the reason the silver layer deduplicates rather than assuming its
input is clean.

Silver explodes the parallel hourly arrays into one row per destination per
timestamp. Archive and air quality drop replayed hours, keeping the latest fetch,
because a repeated hour there is a duplicate. Forecast keeps every run under its
own `forecast_run_ts`, because a repeated hour there is drift and drift is worth
seeing. Hours outside 05:00 to 21:00 IST are dropped everywhere, which is why
584,320 archive rows rather than the 876,000 you get if you keep the night.

Gold is where it becomes useful. `gold_climate_normals` groups five years of
archive by destination, month and day part, and computes a `wet_hour_fraction`
alongside the temperature and wind averages. `gold_condition_scores` joins
forecast to air quality, aggregates to day part, joins to the activity list, and
scores every combination.

## Scoring

A score starts at 100 and takes deductions. Each penalty is a separate column on
the output table, alongside the total:

    penalty_rain     precipitation probability multiplied by 0.35,
                     plus 15 more when the day part total exceeds 5mm
    penalty_heat     degrees above 32C, times 2.5, scaled by exertion / 3
    penalty_cold     degrees below 10C, times 1.5
    penalty_aqi      US AQI above 100, times 0.25, or 0.4 when exertion is 4 or more
    penalty_uv       flat 10 when the UV index is above 8
    penalty_wind     flat 15 when wind exceeds 40 km/h
    penalty_timing   flat 10 when the slot does not match the activity's best time

Indoor activities take the AQI penalty at 0.1 weight and nothing else. Below 45
is a conflict. Above 60 is an acceptable slot to move something into.

The table also carries `dominant_penalty`, `dominant_metric` and
`dominant_metric_label`, which is the part people skip. A score of 44.1 cannot
produce the sentence "afternoon rainfall probability is 88%". The breakdown has
to be computed where the numbers are, not reconstructed later from a total.

The weights are hand tuned, not fitted. There is no labelled dataset of
enjoyable and miserable afternoons to fit against. I tuned them until Munnar in
July and Delhi in January both produced conflicts while ordinary days did not,
then checked the distribution across all twenty destinations to make sure the
scoring was discriminating rather than just pessimistic.

The check caught a real problem. The rain coefficient started at 0.6, which
made 52% of every row in the table a conflict, three destinations conflicted 100%
of the time, and Udaipur never conflicted at all. During an Indian monsoon the
probability sits at 100% for days, so at 0.6 a wet afternoon and a wet early
morning were both hopeless and the agent had nowhere to move anything. Dropping
it to 0.35 leaves a wet afternoon failing while a drier morning stays reachable.
That is the difference between an agent that moves your trek and one that
cancels it.

## The unstructured side

Destination text comes from both Wikipedia and Wikivoyage through the MediaWiki
action API. Wikivoyage is the better source here because it is organised around
what you would actually do in a place.

The chunker splits on section headings and keeps the path, so a chunk knows it
came from `Get in > By car` or `Understand > Climate`. Boilerplate sections are
dropped by title prefix, sections under 200 characters merge forward into the
next one, and anything over 1200 characters splits on paragraph boundaries with
150 characters of overlap. Wiki markup is stripped with a balanced scanner rather
than a regex, because templates and tables nest and a regex cannot count.

Three bugs in that only appeared once I ran all forty pages instead of one. A
trailing two character chunk reading "i.". Chunks at 1347 characters against a
1200 cap, because the overlap prefix was added after the size check. And a
section path reading `History ==<!--This entire subsection is fully referenced-->`,
because I was stripping HTML comments after splitting on headings instead of
before. The result is 1,239 chunks with a median around 766 characters, no
boilerplate, and no malformed paths.

Embeddings go into the same Delta table, and the index is a Delta Sync index over
it. Direct Vector Access is not offered on Free Edition, so this is the only
option, and it needs change data feed enabled on the source table before it will
even be created.

## The agent

Ten tools. Five read, five write. There is no framework, just a loop that calls
the chat endpoint, executes whatever tools come back, feeds the results in, and
stops after 8 rounds.

Every tool goes through one decorator that opens an MLflow span, times the call,
and writes a row to `agent_actions` with the tool name, arguments, latency and
outcome. Failures are logged too. A tool that errored is exactly the thing you
want on an operations dashboard.

Writes require a `reason`. Not as documentation, as an argument the model has to
fill in before the write happens. The system prompt tells it to name the number
and the variable, so the reason strings that end up in the database read like
"afternoon rainfall probability is 88%" rather than "bad weather".

The `trigger` column is the one I would defend hardest in review. It records
whether a tool call came from a direct user request or from the agent acting on a
problem it found by itself, and it is set at write time rather than inferred
later. Once `check_conflicts` returns a non-empty result, everything the agent
does for the rest of that turn is attributed to the scan. That single column is
what lets the activity tab say that 100% of itinerary moves came from the agent
noticing something rather than from being asked.

## Change data feed

Lakebase publishes every insert, update and delete on the agent's tables into
Delta tables in Unity Catalog, batched roughly every 15 seconds. An update
arrives as two rows, a preimage and a postimage.

It only works because `schema.sql` sets `replica identity full` on the three
tables the agent writes. Without it Postgres logs the primary key and nothing
else for an update, the preimage comes through empty, and a move becomes
indistinguishable from an insert. The whole churn metric depends on a one line
setting that is invisible when it is right.

Joining a move back to its trigger took some thought. The trigger lives on
`agent_actions` and the move lives on `itinerary_items`, and the tool decorator
commits the write before it logs the action, so the two land in different
Postgres transactions and `_pg_xid` cannot join them. The link is `tool_args`,
which carries the `item_id`, resolved against the itinerary history for the trip.
Using the history rather than the live table also means a deleted item still
resolves, since the change feed keeps the row after Postgres drops it.

## What is where

    src/raincheck/config.py        every table name, endpoint and threshold
    src/raincheck/destinations.py  20 destinations, coordinates resolved once
    src/raincheck/activity_seed.py 100 activities, five per destination
    src/raincheck/openmeteo.py     API client, retry on 429 and 5xx only
    src/raincheck/transforms.py    silver, climate normals, day part aggregation
    src/raincheck/scoring.py       penalty weights and the dominant penalty
    src/raincheck/wiki.py          Wikipedia and Wikivoyage fetchers
    src/raincheck/chunking.py      section aware chunker
    src/raincheck/indexing.py      embeddings and the Delta Sync index
    src/raincheck/lakebase.py      Postgres connection, fresh token per session
    src/raincheck/seed.py          reference data, demo trips, gold copy
    src/raincheck/tools.py         tool registry, span and action logging
    src/raincheck/agent.py         the loop and the system prompt
    src/raincheck/cdf.py           change feed rollups
    notebooks/                     orchestration only, no logic
    app/app.py                     Streamlit, four tabs
    schema.sql                     Postgres DDL for app owned tables

`config.py` holds every table name in the project. Nothing else contains a table
name as a string literal. That sounds fussy until you rename a catalog.

Notebooks import and call. If a cell grows past a few lines the body belongs in a
module, because a notebook cell is not reviewable and not testable.

## Things Free Edition made harder

Worth writing down, because most of the build time went here rather than into the
code.

Lakebase change data feed refuses any destination catalog on Databricks managed
default storage, and default storage is the only kind Free Edition will create.
The CLI rejects an explicit storage root with "Please use the UI to create a
catalog with Default Storage". Free Edition will, however, let you register your
own storage credential. So the CDF destination catalog sits on an S3 bucket in my
own AWS account, reached through an IAM role that only Databricks can assume and
that can touch exactly one bucket. Without that the 10 mark requirement is not
satisfiable at all.

The embedding endpoint is rate limited by input count rather than request count.
A batch of 25 is refused, a batch of 10 goes through. The SDK's default retry
sits on a throttled call for five minutes before giving up, which turns one
throttle into a stall, so the client fails fast and paces itself instead.

Managed synced tables never worked. Every attempt returned the same empty catalog
error from the Lakebase API regardless of naming, pipeline storage, or
registering a Lakebase catalog in Unity Catalog first. The gold tables are copied
into Postgres with `COPY` instead. They are still rebuilt wholesale and still
read only to the app, and they are still absent from `schema.sql`, because
`schema.sql` describes what the application owns and the application does not own
those.

The first vector index sat in "pending endpoint provisioning" for about 25
minutes with no backing pipeline, then finished on its own.

## Limitations

No authentication. One seeded user, picked at startup.

The scoring weights are hand tuned rather than fitted, which is defensible for a
demo and would not survive contact with a real product.

The forecast reaches 16 days. Past that everything comes from monthly climate
normals, which smooth away exactly the extremes you would want to plan around.
Jaisalmer's summer heat averages out to a score around 80 in the normals even
though the afternoons there are genuinely dangerous.

Air quality only forecasts 7 days against the weather's 16. Rows past that carry
`aqi_known = false`, and the agent is instructed never to call missing data clean
air. This one nearly shipped as a bug. Coalescing a null AQI to zero made the
back half of every forecast look pristine, and a Jaisalmer dust event appeared to
clear on the ninth when in truth the data just stopped.

The change feed rollups are a snapshot. The activity tab shows whatever
`05_cdf_analytics.py` last computed, not a live view.

MLflow traces are local to the workspace, so they are evidenced by screenshot
rather than by anything in this repository.

## Running it

Notebooks in order. `00_verify.py` checks outbound network access, tracing and
the serving endpoints, and reports on all of them independently rather than
stopping at the first failure. Then ingest, gold, index, seed, analytics.

The app deploys from the repository root rather than from `app/`, because it
imports the same modules the notebooks use and Databricks Apps needs `app.yaml`
and `requirements.txt` at the root of whatever it deploys. Duplicating the
modules into `app/` would have kept the layout tidier and left two copies of the
logic to drift apart.

Before deploying, the app's service principal needs grants of its own. It runs as
itself, not as you, and inherits nothing. It needs SELECT on the Unity Catalog
schemas, CAN USE on the vector search endpoint, and a Postgres role with
privileges on the `raincheck` schema. Foundation model endpoints have no settable
per-principal ACL, so those cannot be granted and simply work.

## What I would do next

Fit the scoring weights against something real. Even a hundred labelled
afternoons would beat my judgement.

Make the activity tab live instead of a snapshot, which mostly means running the
rollup on a schedule.

Store per-hour air quality history so climate normals can carry an AQI component.
Delhi in January is the obvious use case and it currently has no data path,
because the archive API returns weather only.
