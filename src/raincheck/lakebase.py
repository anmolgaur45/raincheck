import psycopg
from databricks.sdk import WorkspaceClient
from psycopg.rows import dict_row

from raincheck import config

ENDPOINT = (
    f"projects/{config.LAKEBASE_INSTANCE}"
    f"/branches/{config.LAKEBASE_BRANCH}"
    f"/endpoints/{config.LAKEBASE_ENDPOINT}"
)


def connect() -> psycopg.Connection:
    """Open a Postgres connection using a freshly minted OAuth token as password.

    Lakebase credentials expire within the hour, so one is generated per call and
    never cached or written to disk. The host is resolved from the endpoint each
    time rather than hardcoded, which also keeps it out of the repo.
    """
    client = WorkspaceClient()
    endpoint = client.postgres.get_endpoint(ENDPOINT)
    credential = client.postgres.generate_database_credential(endpoint=ENDPOINT)
    return psycopg.connect(
        host=endpoint.status.hosts.host,
        dbname=config.LAKEBASE_DB,
        user=client.current_user.me().user_name,
        password=credential.token,
        sslmode="require",
        options=f"-c search_path={config.LAKEBASE_SCHEMA}",
    )


def query(conn: psycopg.Connection, sql: str, params: tuple | None = None) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def execute(conn: psycopg.Connection, sql: str, params: tuple | None = None) -> int:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.rowcount


def execute_many(conn: psycopg.Connection, sql: str, rows: list[tuple]) -> int:
    with conn.cursor() as cur:
        cur.executemany(sql, rows)
        return cur.rowcount
