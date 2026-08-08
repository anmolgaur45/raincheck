# Databricks notebook source
# MAGIC %md
# MAGIC # Text chunks and the vector index
# MAGIC
# MAGIC Wikipedia and Wikivoyage wikitext, split on section headings rather than a
# MAGIC fixed window, embedded, and exposed as a Delta Sync index.

# COMMAND ----------

import os
import sys

# Notebook runs from notebooks/, the modules live in src/.
sys.path.insert(0, os.path.abspath(os.path.join(os.getcwd(), "..", "src")))

from raincheck import config, indexing
from raincheck.destinations import DESTINATIONS

# COMMAND ----------

# MAGIC %md ## Fetch, chunk and embed
# MAGIC
# MAGIC The embedding endpoint is rate limited on Free Edition, so this paces
# MAGIC itself and takes a few minutes.

# COMMAND ----------

print(f"{indexing.build_text_chunks(spark, DESTINATIONS)} chunks into {config.TEXT_CHUNKS}")

# COMMAND ----------

display(
    spark.sql(f"""
        select source, count(*) as chunks,
               count(distinct destination_slug) as destinations,
               round(avg(char_count)) as avg_chars,
               min(char_count) as min_chars, max(char_count) as max_chars
        from {config.TEXT_CHUNKS}
        group by source
    """)
)

# COMMAND ----------

# MAGIC %md ## Delta Sync index
# MAGIC
# MAGIC Direct Vector Access is not available on Free Edition, so a Delta Sync
# MAGIC index over the table is the only option. It reads the source through the
# MAGIC change feed, which build_text_chunks turns on.

# COMMAND ----------

dimension = indexing.embedding_dimension(spark)
print(f"embedding dimension {dimension}")
print(f"index {config.INDEX_NAME} created, state {indexing.create_index(dimension)}")

# COMMAND ----------

print(indexing.index_status())

# COMMAND ----------

# MAGIC %md ## Does it retrieve anything useful

# COMMAND ----------

for hit in indexing.search("where can I see tea plantations", destination_slug="munnar"):
    print(f"[{hit['section_path']}] {hit['body'][:160]}")
