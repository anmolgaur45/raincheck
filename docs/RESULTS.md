# Results

Row counts and evidence, captured 8 August 2026. Everything here was read from
the live tables rather than estimated.

## Delta, workspace.raincheck

    bronze_api_responses          143   raw API responses, unparsed
    silver_forecast_hourly      5,376   16 day forecast, every run kept
    silver_air_quality_hourly   2,240   7 day forecast, deduplicated
    silver_archive_hourly     584,320   5 years hourly, 05:00-21:00 IST only
    ref_destinations               20
    ref_activities                100
    gold_climate_normals          960   20 destinations x 12 months x 4 day parts
    gold_condition_scores     148,000   6,400 forecast plus 141,600 normals
    text_chunks                 1,239   1024 dimensional embeddings
    gold_agent_activity_daily       8
    gold_itinerary_churn            1

Bronze holds 143 rows against 140 distinct request URLs. Munnar appears twice
because a single destination slice was run before the full load, which is why
silver deduplicates archive and air quality on (destination_slug, valid_ts).

## Change data feed, raincheck_ops.raincheck_cdf

    lb_agent_actions_history       28   inserts only, the table is append only
    lb_itinerary_items_history     47   11 insert, 18 update_preimage, 18 update_postimage
    lb_packing_items_history        4

The preimage and postimage pairs only carry prior values because `schema.sql`
sets `replica identity full` on those tables. This catalog sits on an S3 bucket
rather than Databricks default storage, because Lakebase CDF refuses a default
storage destination.

## Lakebase Postgres, schema raincheck

Eight tables declared in `schema.sql`: users, destinations, activities, trips,
itinerary_items, packing_items, trip_notes, agent_actions.

Two more copied in from Delta and read only to the app: gold_condition_scores
and gold_climate_normals. They are deliberately absent from `schema.sql` because
the application does not own them.

## The headline number

    trip_id  moves  drops  adds  moves_from_conflict_scan  conflict_scan_share
    1        8      0      0     8                         1.0

Every itinerary move on the Munnar trip came from the agent finding a conflict
by itself rather than from a user asking for a change.

## Screenshots

`app-chat-repair.png`
The agent asked to review the Munnar trip. It calls check_conflicts before
answering, finds two activities scoring 44.1, moves both to early morning where
they score 83.1, and names the cause as afternoon rainfall probability of 88%.
The tool calls are listed under the reply with their reason strings. It states
that the numbers come from five year climate averages rather than a forecast,
and it calls check_conflicts a second time to confirm its own work.

`app-trip.png`
The itinerary after the repair. Both moved items show the slot they came from
and the reason recorded against the move.

`app-conditions.png`
Condition scores per activity per day part across the Munnar trip, with a
caption saying the source is normals.

`app-conditions-jaisalmer.png`
The same view for Jaisalmer, where the dominant penalty is air quality rather
than rain. This one is time limited: air quality only forecasts 7 days and
climate normals carry no air quality at all, so this conflict stops existing
once the forecast window moves past 8 August 2026.

`app-activity.png`
The change feed rollup. Tool call counts, writes, errors and p50 latency split
by tool and trigger, above the sentence about the conflict scan share.

`mlflow-trace.png`
One agent turn opened to its span tree: `agent_turn` as the parent with
check_conflicts, get_itinerary, get_conditions and two move_itinerary_item
calls beneath it. Child spans come from the decorator every tool passes through.

`uc-cdf-history.png`
`lb_agent_actions_history` in Unity Catalog showing `_pg_change_type`, `_pg_lsn`,
`_pg_xid` and `_timestamp` alongside the Postgres columns. The three history
tables are visible in the catalog tree.

`uc-catalog-tables.png`
The full catalog tree: twelve tables in workspace.raincheck including the vector
index, and the three change feed tables in raincheck_ops.raincheck_cdf.

`uc-text-chunks.png`
The `text_chunks` table backing the Delta Sync index.

## Sample exports

    gold_condition_scores_sample.csv        180 rows, both demo trips
    agent_actions_sample.csv                 22 rows
    gold_agent_activity_daily.csv             8 rows
    gold_itinerary_churn.csv                  1 row
    lb_itinerary_items_history_sample.csv    35 rows

The condition scores export carries every penalty column, not only the total, so
the arithmetic behind a score can be checked rather than taken on trust.

The itinerary history export is the change feed itself, with `_pg_change_type`,
`_pg_lsn` and `_pg_xid` per row. A move appears as a preimage and a postimage
pair, and the preimage carries the day part the item was moved out of. That is
the same evidence as `uc-cdf-history.png` in a form that can be read rather than
looked at.

## Not captured

`lakebase-tables.png`. The Lakebase console is a separate application reached
through the app switcher, and driving it reliably was not worth the time. The
same information appears in `schema.sql` and in the Postgres row counts above.

Populated rows in the Unity Catalog sample data viewer. That view needs a running
SQL warehouse, and starting one for a screenshot was not a good use of the Free
Edition compute budget. `lb_itinerary_items_history_sample.csv` carries the same
rows.
