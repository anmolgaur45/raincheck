import json

import mlflow
from databricks.sdk import WorkspaceClient

from raincheck import config, tools
from raincheck.tools import Context

MAX_ITERATIONS = 8

SYSTEM_PROMPT = f"""You plan trips to Indian destinations and keep the plan honest about
weather and air quality.

Before answering any request to plan, review, or change a trip, call
check_conflicts first. Do not wait to be asked.

Condition scores run from 0 to 100. Two numbers matter and they are different:
an item is in conflict when its score is below {config.CONFLICT_THRESHOLD}, and
a slot is acceptable when its score is above {config.ACCEPTABLE_THRESHOLD}. Use
them correctly when you explain yourself. Do not describe a conflict as being
below the acceptable threshold.

When a conflict exists, move the item rather than only reporting it. Pick the
nearest slot on a date the trip already covers with a condition score above
{config.ACCEPTABLE_THRESHOLD}. Prefer the same activity in a better slot over
substituting a different activity. If no slot on any covered date clears
{config.ACCEPTABLE_THRESHOLD}, drop the item and say so.

State the condition that caused every change: the number and the variable, not
"bad weather". "Afternoon rainfall probability is 78%" is useful. "Conditions
are unfavourable" is not.

Every condition row carries a source field. "forecast" means the live 16 day
forecast. "normals" means five year monthly climate averages for that month and
day part, which is what exists beyond the forecast horizon.

If any row you relied on has source "normals", your answer must say the
conditions come from five year climate averages and not from a forecast. This is
required, not optional. Never call a normals number a forecast.

Air quality only runs seven days ahead. When aqi_known is false there is no air
quality data for that slot, which is not the same as clean air. Never claim air
quality is good on a row where aqi_known is false.

Every write takes a reason. Write the reason for the user, not for the log."""


def _reply_text(content) -> str:
    """Flatten the assistant content into plain text.

    gpt-oss returns a list of blocks rather than a string, and its reasoning
    blocks are working notes, not the answer, so they are dropped.
    """
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts = []
    for block in content:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict) and block.get("type") == "text":
            parts.append(block.get("text", ""))
    return "\n".join(part for part in parts if part).strip()


def _chat(messages: list[dict], schemas: list[dict]) -> dict:
    client = WorkspaceClient()
    return client.api_client.do(
        "POST",
        f"/serving-endpoints/{config.CHAT_ENDPOINT}/invocations",
        body={"messages": messages, "tools": schemas, "max_tokens": 1500},
    )


def run(ctx: Context, user_message: str, history: list[dict] | None = None) -> dict:
    """One turn of the tool loop. Child spans come from the tool decorator."""
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages.extend(history or [])
    messages.append({"role": "user", "content": user_message})

    # Anything the agent does after finding a conflict is attributed to the scan
    # rather than to the user, which is the distinction the activity tab reports.
    ctx.trigger = "user"
    performed = []

    with mlflow.start_span(name="agent_turn") as span:
        span.set_inputs({"message": user_message, "session_id": ctx.session_id})
        for _ in range(MAX_ITERATIONS):
            message = _chat(messages, tools.tool_schemas())["choices"][0]["message"]
            messages.append(message)
            requested = message.get("tool_calls") or []

            reply = _reply_text(message.get("content"))
            if not requested and reply:
                span.set_outputs({"reply": reply, "tool_calls": len(performed)})
                return {"reply": reply, "tool_calls": performed, "messages": messages}
            if not requested:
                # Reasoning only, no answer and nothing to call. Give it another
                # round rather than handing the user an empty turn.
                continue

            for call in requested:
                name = call["function"]["name"]
                arguments = json.loads(call["function"]["arguments"] or "{}")
                result = None
                try:
                    result = tools.REGISTRY[name].call(ctx, **arguments)
                    content = json.dumps(result, default=str)
                except Exception as exc:
                    content = json.dumps({"error": f"{type(exc).__name__}: {exc}"})
                performed.append({"name": name, "arguments": arguments, "result": result})
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": content})
                if name == "check_conflicts" and result:
                    ctx.trigger = "conflict_scan"

        span.set_outputs({"reply": None, "tool_calls": len(performed), "exhausted": True})
        return {
            "reply": f"Stopped after {MAX_ITERATIONS} tool rounds without a final answer.",
            "tool_calls": performed,
            "messages": messages,
        }
