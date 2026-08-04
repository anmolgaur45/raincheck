CATALOG = "workspace"
SCHEMA = "raincheck"

# TODO both must match what the lakebase cdf sync is pointed at in the ui.
CDF_CATALOG = "workspace"
CDF_SCHEMA = "raincheck_cdf"

CHAT_ENDPOINT = "databricks-gpt-oss-120b"
EMBED_ENDPOINT = "databricks-gte-large-en"

# TODO fill in once the lakebase project exists.
LAKEBASE_INSTANCE = ""
LAKEBASE_DB = "databricks_postgres"

BRONZE_API_RESPONSES = f"{CATALOG}.{SCHEMA}.bronze_api_responses"
SILVER_FORECAST_HOURLY = f"{CATALOG}.{SCHEMA}.silver_forecast_hourly"
SILVER_AIR_QUALITY_HOURLY = f"{CATALOG}.{SCHEMA}.silver_air_quality_hourly"
SILVER_ARCHIVE_HOURLY = f"{CATALOG}.{SCHEMA}.silver_archive_hourly"
REF_DESTINATIONS = f"{CATALOG}.{SCHEMA}.ref_destinations"
REF_ACTIVITIES = f"{CATALOG}.{SCHEMA}.ref_activities"
GOLD_CLIMATE_NORMALS = f"{CATALOG}.{SCHEMA}.gold_climate_normals"
GOLD_CONDITION_SCORES = f"{CATALOG}.{SCHEMA}.gold_condition_scores"
TEXT_CHUNKS = f"{CATALOG}.{SCHEMA}.text_chunks"
GOLD_AGENT_ACTIVITY_DAILY = f"{CATALOG}.{SCHEMA}.gold_agent_activity_daily"
GOLD_ITINERARY_CHURN = f"{CATALOG}.{SCHEMA}.gold_itinerary_churn"

LB_AGENT_ACTIONS_HISTORY = f"{CDF_CATALOG}.{CDF_SCHEMA}.lb_agent_actions_history"
LB_ITINERARY_ITEMS_HISTORY = f"{CDF_CATALOG}.{CDF_SCHEMA}.lb_itinerary_items_history"

INDEX_NAME = f"{CATALOG}.{SCHEMA}.text_chunks_index"

TIMEZONE = "Asia/Kolkata"

# Half open, [start_hour, end_hour). Anything outside 05:00-21:00 IST is dropped.
DAY_PARTS = [
    ("early_morning", 5, 8),
    ("morning", 8, 12),
    ("afternoon", 12, 17),
    ("evening", 17, 21),
]

CONFLICT_THRESHOLD = 45
ACCEPTABLE_THRESHOLD = 60
