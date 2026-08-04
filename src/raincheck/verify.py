import time

import requests
from databricks.sdk import WorkspaceClient

# Wikimedia rejects requests without a descriptive User-Agent.
USER_AGENT = "raincheck/0.1 (databricks bootcamp capstone; github.com/anmolgaur45/raincheck)"

# Madikeri, small responses on purpose. Each host is a separate egress target on
# Free Edition and they do not all have to pass together.
PROBE_URLS = {
    "api.open-meteo.com": (
        "https://api.open-meteo.com/v1/forecast"
        "?latitude=12.42&longitude=75.74&hourly=temperature_2m&forecast_days=1"
        "&timezone=Asia%2FKolkata"
    ),
    "archive-api.open-meteo.com": (
        "https://archive-api.open-meteo.com/v1/archive"
        "?latitude=12.42&longitude=75.74&start_date=2024-01-01&end_date=2024-01-02"
        "&hourly=temperature_2m&timezone=Asia%2FKolkata"
    ),
    "air-quality-api.open-meteo.com": (
        "https://air-quality-api.open-meteo.com/v1/air-quality"
        "?latitude=12.42&longitude=75.74&hourly=pm2_5,us_aqi&forecast_days=1"
        "&timezone=Asia%2FKolkata"
    ),
    "en.wikipedia.org": (
        "https://en.wikipedia.org/w/api.php"
        "?action=parse&page=Munnar&prop=wikitext&format=json&formatversion=2"
    ),
    "en.wikivoyage.org": (
        "https://en.wikivoyage.org/w/api.php"
        "?action=parse&page=Munnar&prop=wikitext&format=json&formatversion=2"
    ),
}

TOOL_PROBE_BODY = {
    "messages": [{"role": "user", "content": "Call the ping tool."}],
    "tools": [
        {
            "type": "function",
            "function": {
                "name": "ping",
                "description": "Return pong.",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ],
    "max_tokens": 64,
}


def report(label: str, ok: bool, detail: str) -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {label}: {detail}")


def check_hosts(timeout: int = 25) -> list[tuple[str, bool, str]]:
    """Reachability of every outbound host the build depends on, one row each."""
    results = []
    for name, url in PROBE_URLS.items():
        # A blocked host must not hide the status of the ones after it.
        try:
            results.append((name, True, _probe(url, timeout)))
        except Exception as exc:
            results.append((name, False, f"{type(exc).__name__}: {str(exc)[:200]}"))
    return results


def _probe(url: str, timeout: int) -> str:
    started = time.perf_counter()
    resp = requests.get(url, timeout=timeout, headers={"User-Agent": USER_AGENT})
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    resp.raise_for_status()
    keys = sorted(resp.json())[:4]
    return f"{resp.status_code} in {elapsed_ms} ms, {len(resp.content)} bytes, keys {keys}"


def check_tracing() -> tuple[bool, str]:
    import mlflow

    @mlflow.trace
    def day_part_of(hour: int) -> str:
        return "morning" if 8 <= hour < 12 else "afternoon"

    day_part_of(9)
    trace_id = mlflow.get_last_active_trace_id()
    if trace_id is None:
        return False, "decorated call produced no trace id"
    # Traces are exported on a background queue, so reading one back straight
    # after the call reports a false failure unless the queue is drained first.
    mlflow.flush_trace_async_logging()
    trace = mlflow.get_trace(trace_id)
    if trace is None:
        return False, f"trace id {trace_id} was not retrievable from the tracking store"
    return True, f"{trace_id}, {len(trace.data.spans)} span(s)"


def list_serving_endpoints() -> list[tuple[str, str, str]]:
    w = WorkspaceClient()
    rows = []
    for ep in w.serving_endpoints.list():
        ready = ep.state.ready.value if ep.state and ep.state.ready else "unknown"
        rows.append((ep.name, ep.task or "", ready))
    return sorted(rows)


def probe_tool_calling(endpoint_name: str) -> tuple[bool, str]:
    """Send a one-tool chat request. A rejection here is the answer, not a bug."""
    w = WorkspaceClient()
    try:
        resp = w.api_client.do(
            "POST", f"/serving-endpoints/{endpoint_name}/invocations", body=TOOL_PROBE_BODY
        )
    except Exception as exc:
        return False, f"{type(exc).__name__}: {str(exc)[:200]}"
    message = resp["choices"][0]["message"]
    calls = message.get("tool_calls") or []
    if calls:
        return True, f"called {calls[0]['function']['name']}"
    return True, "accepted the tools argument but answered without calling one"
