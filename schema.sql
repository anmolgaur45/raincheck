-- Lakebase Postgres, app-owned tables only.
--
-- gold_condition_scores and gold_climate_normals arrive through the reverse ETL
-- sync and are read-only here, so they are deliberately absent.
--
-- Every name is schema qualified rather than relying on search_path, because an
-- editor that runs statements in separate sessions would silently create these
-- in public instead.

create schema if not exists raincheck;

create table if not exists raincheck.users (
    user_id     bigint generated always as identity primary key,
    name        text not null,
    created_at  timestamptz not null default now()
);

create table if not exists raincheck.destinations (
    slug         text primary key,
    name         text not null,
    state        text not null,
    region       text not null,
    latitude     double precision not null,
    longitude    double precision not null,
    elevation_m  integer,
    wiki_title   text not null
);

-- (destination_slug, name) is unique because it is the only join key back to
-- ref_activities in Delta. There is no shared surrogate id across the two stores.
create table if not exists raincheck.activities (
    activity_id             bigint generated always as identity primary key,
    destination_slug        text not null references raincheck.destinations (slug),
    name                    text not null,
    kind                    text not null,
    is_outdoor              boolean not null,
    typical_duration_hours  double precision not null,
    exertion                integer not null check (exertion between 1 and 5),
    best_time_of_day        text not null,
    description             text not null,
    unique (destination_slug, name)
);

create table if not exists raincheck.trips (
    trip_id           bigint generated always as identity primary key,
    user_id           bigint not null references raincheck.users (user_id),
    destination_slug  text not null references raincheck.destinations (slug),
    title             text not null,
    start_date        date not null,
    end_date          date not null,
    created_at        timestamptz not null default now(),
    check (end_date >= start_date)
);

create table if not exists raincheck.itinerary_items (
    item_id              bigint generated always as identity primary key,
    trip_id              bigint not null references raincheck.trips (trip_id),
    activity_id          bigint not null references raincheck.activities (activity_id),
    scheduled_date       date not null,
    day_part             text not null,
    moved_from_date      date,
    moved_from_day_part  text,
    reason               text,
    created_at           timestamptz not null default now(),
    updated_at           timestamptz not null default now()
);

create table if not exists raincheck.packing_items (
    packing_id  bigint generated always as identity primary key,
    trip_id     bigint not null references raincheck.trips (trip_id),
    item        text not null,
    category    text not null,
    reason      text not null,
    created_at  timestamptz not null default now()
);

create table if not exists raincheck.trip_notes (
    note_id     bigint generated always as identity primary key,
    trip_id     bigint not null references raincheck.trips (trip_id),
    body        text not null,
    created_at  timestamptz not null default now()
);

-- trigger separates work the agent started after finding a problem from work it
-- was asked for. The share of moves where it is conflict_scan is the headline
-- number on the activity tab, so it is constrained rather than trusted.
create table if not exists raincheck.agent_actions (
    action_id   bigint generated always as identity primary key,
    session_id  uuid not null,
    tool_name   text not null,
    tool_args   jsonb,
    is_write    boolean not null,
    trigger     text not null check (trigger in ('conflict_scan', 'user')),
    outcome     text not null,
    reason      text,
    latency_ms  integer not null,
    created_at  timestamptz not null default now()
);

create index if not exists itinerary_items_trip_idx on raincheck.itinerary_items (trip_id);
create index if not exists packing_items_trip_idx on raincheck.packing_items (trip_id);
create index if not exists trip_notes_trip_idx on raincheck.trip_notes (trip_id);
create index if not exists agent_actions_created_idx on raincheck.agent_actions (created_at);
create index if not exists activities_destination_idx on raincheck.activities (destination_slug);

-- Without this the CDF carries updates with no prior values, which makes a move
-- indistinguishable from an insert in gold_itinerary_churn.
alter table raincheck.itinerary_items replica identity full;
alter table raincheck.packing_items replica identity full;
alter table raincheck.agent_actions replica identity full;
