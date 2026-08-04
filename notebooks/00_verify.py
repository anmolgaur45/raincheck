# Databricks notebook source
# MAGIC %md
# MAGIC # Phase 0 verification
# MAGIC
# MAGIC Every check runs and reports on its own. Nothing here stops at the first
# MAGIC failure, because a blocked host in one cell says nothing about the next one.
# MAGIC
# MAGIC Run this on serverless from a Databricks Git folder. The Lakebase project,
# MAGIC `schema.sql`, CDF and the AI Search endpoint are done in the UI, not here.

# COMMAND ----------

import os
import sys

# Notebook runs from notebooks/, the modules live in src/.
sys.path.insert(0, os.path.abspath(os.path.join(os.getcwd(), "..", "src")))

from raincheck import verify

failures = []

# COMMAND ----------

# MAGIC %md ## Outbound hosts

# COMMAND ----------

for name, ok, detail in verify.check_hosts():
    verify.report(name, ok, detail)
    if not ok:
        failures.append(name)

# COMMAND ----------

# MAGIC %md ## MLflow tracing

# COMMAND ----------

ok, detail = verify.check_tracing()
verify.report("mlflow.trace", ok, detail)
if not ok:
    failures.append("mlflow.trace")

# COMMAND ----------

# MAGIC %md ## Serving endpoints

# COMMAND ----------

endpoints = verify.list_serving_endpoints()
for endpoint_name, task, ready in endpoints:
    print(f"{endpoint_name:<44} {task:<22} {ready}")

chat_endpoints = [n for n, task, ready in endpoints if task == "llm/v1/chat" and ready == "READY"]
embedding_endpoints = [n for n, task, _ in endpoints if task == "llm/v1/embeddings"]

print()
print(f"chat endpoints: {chat_endpoints}")
print(f"embedding endpoints: {embedding_endpoints}")

if not embedding_endpoints:
    failures.append("embedding endpoint")

# COMMAND ----------

# MAGIC %md ## Tool calling
# MAGIC
# MAGIC One small request per ready chat endpoint. The agent in phase 5 needs at
# MAGIC least one name in the pass list.

# COMMAND ----------

tool_capable = []
for endpoint_name in chat_endpoints:
    ok, detail = verify.probe_tool_calling(endpoint_name)
    verify.report(endpoint_name, ok, detail)
    if ok:
        tool_capable.append(endpoint_name)

if not tool_capable:
    failures.append("tool calling")

# COMMAND ----------

# MAGIC %md ## Summary

# COMMAND ----------

print(f"tool calling endpoints: {tool_capable}")
print(f"embedding endpoints:    {embedding_endpoints}")
print()
if failures:
    print(f"FAILED: {failures}")
else:
    print("all checks passed")
