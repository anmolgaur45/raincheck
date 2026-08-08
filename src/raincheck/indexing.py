from __future__ import annotations

import time
from typing import TYPE_CHECKING

from databricks.sdk import WorkspaceClient
from databricks.sdk.core import Config
from databricks.sdk.errors.platform import RequestLimitExceeded
from databricks.sdk.service.vectorsearch import (
    DeltaSyncVectorIndexSpecRequest,
    EmbeddingVectorColumn,
    PipelineType,
    VectorIndexType,
)

from raincheck import chunking, config, wiki

if TYPE_CHECKING:
    from pyspark.sql import SparkSession

# pyspark is imported inside the functions that need it. The Streamlit app pulls
# this module in for search alone and its runtime has no Spark installed.

# Free Edition rate limits this endpoint by input count, not request count.
# Twenty-five inputs in one call is refused; ten goes through. Larger batches
# would mean fewer round trips but the throttle is what sets the pace here.
EMBED_BATCH = 10
EMBED_PAUSE_SECONDS = 0.5

def text_chunks_schema():
    from pyspark.sql.types import (
        ArrayType,
        FloatType,
        IntegerType,
        StringType,
        StructField,
        StructType,
    )

    return StructType(
        [
            StructField("chunk_id", StringType(), False),
            StructField("destination_slug", StringType(), False),
            StructField("source", StringType(), False),
            StructField("page_title", StringType(), False),
            StructField("section_path", StringType(), False),
            StructField("chunk_index", IntegerType(), False),
            StructField("body", StringType(), False),
            StructField("char_count", IntegerType(), False),
            StructField("embedding", ArrayType(FloatType()), False),
        ]
    )


def _embed_client() -> WorkspaceClient:
    # The SDK's own retry sits on a rate limited call for five minutes before
    # giving up, which turns one throttle into a stall. Fail fast instead and let
    # the backoff below set the pace.
    return WorkspaceClient(config=Config(retry_timeout_seconds=30))


def _embed_batch(client: WorkspaceClient, batch: list[str], attempts: int = 6) -> list[list[float]]:
    delay = 2.0
    for attempt in range(attempts):
        try:
            response = client.api_client.do(
                "POST",
                f"/serving-endpoints/{config.EMBED_ENDPOINT}/invocations",
                body={"input": batch},
            )
            return [item["embedding"] for item in response["data"]]
        except (RequestLimitExceeded, TimeoutError):
            if attempt == attempts - 1:
                raise
            time.sleep(delay)
            delay *= 2
    raise RuntimeError("unreachable")


def embed_texts(texts: list[str], batch_size: int = EMBED_BATCH) -> list[list[float]]:
    client = _embed_client()
    vectors = []
    for start in range(0, len(texts), batch_size):
        vectors.extend(_embed_batch(client, texts[start : start + batch_size]))
        time.sleep(EMBED_PAUSE_SECONDS)
    return vectors


def collect_chunks(destinations: list[dict]) -> list[dict]:
    rows = []
    for destination in destinations:
        for page in wiki.fetch_destination_pages(destination):
            rows.extend(chunking.chunk_page(page))
    return rows


def build_text_chunks(spark: SparkSession, destinations: list[dict]) -> int:
    rows = collect_chunks(destinations)
    for row, vector in zip(rows, embed_texts([r["body"] for r in rows])):
        row["embedding"] = vector
    spark.createDataFrame(rows, text_chunks_schema()).write.mode("overwrite").option(
        "overwriteSchema", "true"
    ).saveAsTable(config.TEXT_CHUNKS)
    # A Delta Sync index reads its source through the change feed, and index
    # creation fails outright if this is not set first.
    spark.sql(
        f"alter table {config.TEXT_CHUNKS} set tblproperties (delta.enableChangeDataFeed = true)"
    )
    return len(rows)


def embedding_dimension(spark: SparkSession) -> int:
    return len(spark.table(config.TEXT_CHUNKS).select("embedding").head()["embedding"])


def create_index(dimension: int) -> str:
    client = WorkspaceClient()
    client.vector_search_indexes.create_index(
        name=config.INDEX_NAME,
        endpoint_name=config.VECTOR_SEARCH_ENDPOINT,
        primary_key="chunk_id",
        index_type=VectorIndexType.DELTA_SYNC,
        delta_sync_index_spec=DeltaSyncVectorIndexSpecRequest(
            source_table=config.TEXT_CHUNKS,
            pipeline_type=PipelineType.TRIGGERED,
            embedding_vector_columns=[
                EmbeddingVectorColumn(name="embedding", embedding_dimension=dimension)
            ],
        ),
    )
    return index_status()


def index_status() -> str:
    """Readiness plus indexed row count, which is what says the sync finished."""
    status = WorkspaceClient().vector_search_indexes.get_index(config.INDEX_NAME).status
    if status is None:
        return "unknown"
    return f"ready={status.ready} rows={status.indexed_row_count} {status.message or ''}".strip()


def sync_index() -> None:
    WorkspaceClient().vector_search_indexes.sync_index(config.INDEX_NAME)


def search(query: str, destination_slug: str | None = None, limit: int = 5) -> list[dict]:
    """Nearest chunks to the query, optionally within one destination."""
    client = WorkspaceClient()
    results = client.vector_search_indexes.query_index(
        index_name=config.INDEX_NAME,
        columns=["chunk_id", "destination_slug", "page_title", "section_path", "body"],
        query_vector=embed_texts([query])[0],
        num_results=limit,
        filters_json=None if destination_slug is None else f'{{"destination_slug": "{destination_slug}"}}',
    )
    if results.result is None or results.result.data_array is None:
        return []
    names = [c.name for c in results.manifest.columns]
    return [dict(zip(names, row)) for row in results.result.data_array]
