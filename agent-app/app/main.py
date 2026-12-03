"""agent-app v0.2 - one tool (list_movies), now with OpenTelemetry traces."""
import json
import os
import pathlib
import time

import httpx
from fastapi import FastAPI, HTTPException
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from pydantic import BaseModel, Field

from app import telemetry

# --- configuration: everything comes from environment variables -------------
OLLAMA_URL = os.environ["OLLAMA_URL"].rstrip("/")      # on-prem model server
GATEWAY_URL = os.environ["GATEWAY_URL"].rstrip("/")    # the ONLY way to reach the system
MODEL = os.environ.get("MODEL_ONPREM", "llama3.2:3b")
PROMPT_DIR = pathlib.Path(os.environ.get("PROMPT_DIR", "/prompts"))
PROMPT_NAME = os.environ.get("PROMPT_NAME", "movie-assistant")
PROMPT_VERSION = os.environ.get("PROMPT_VERSION", "v1")
MAX_TOOL_CALLS = int(os.environ.get("MAX_TOOL_CALLS", "3"))   # loop protection
USE_CASE = os.environ.get("USE_CASE", "movie-catalogue")
COST_PER_1K_TOKENS = float(os.environ.get("COST_PER_1K_TOKENS_ONPREM", "0"))  # estimate, USD

SYSTEM_PROMPT = (PROMPT_DIR / PROMPT_NAME / f"{PROMPT_VERSION}.md").read_text()
tracer = trace.get_tracer("agent-app")


# --- tools --------------------------------------------------------------------
async def tool_list_movies(client: httpx.AsyncClient, args: dict):
    r = await client.get(f"{GATEWAY_URL}/api/movies")
    r.raise_for_status()
    return r.json()


TOOLS = {
    "list_movies": {
        "spec": {
            "type": "function",
            "function": {
                "name": "list_movies",
                "description": "List all movies in the catalogue (id, title, description).",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
        "run": tool_list_movies,
    }
}


# --- HTTP API -----------------------------------------------------------------
class RunRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


app = FastAPI(title="agent-app")
telemetry.setup(app)


@app.get("/health")
def health():
    return {"status": "ok", "model": MODEL, "prompt_version": PROMPT_VERSION}


async def call_model(client, messages, specs):
    """One LLM call = one span carrying the attributes the brief asks for."""
    with tracer.start_as_current_span(f"chat {MODEL}") as span:
        span.set_attribute("gen_ai.operation.name", "chat")
        span.set_attribute("gen_ai.provider.name", "ollama")
        span.set_attribute("gen_ai.request.model", MODEL)
        span.set_attribute("agentops.routing.reason", "static: only on-prem model exists yet")
        span.set_attribute("agentops.prompt.name", PROMPT_NAME)
        span.set_attribute("agentops.prompt.version", PROMPT_VERSION)
        span.set_attribute("agentops.use_case", USE_CASE)
        started = time.perf_counter()
        try:
            r = await client.post(
                f"{OLLAMA_URL}/api/chat",
                json={"model": MODEL, "messages": messages, "tools": specs, "stream": False},
            )
            r.raise_for_status()
        except httpx.HTTPError:
            raise HTTPException(status_code=502, detail="model unavailable")  # span marked ERROR
        data = r.json()
        tin, tout = data.get("prompt_eval_count", 0), data.get("eval_count", 0)
        span.set_attribute("gen_ai.response.model", data.get("model", MODEL))
        span.set_attribute("gen_ai.usage.input_tokens", tin)
        span.set_attribute("gen_ai.usage.output_tokens", tout)
        span.set_attribute("agentops.cost.estimated_usd", (tin + tout) / 1000 * COST_PER_1K_TOKENS)
        span.set_attribute("agentops.latency_ms", round((time.perf_counter() - started) * 1000))
        return data, tin, tout


async def call_tool(client, name, args):
    with tracer.start_as_current_span(f"execute_tool {name}") as span:
        span.set_attribute("gen_ai.operation.name", "execute_tool")
        span.set_attribute("gen_ai.tool.name", name)
        tool = TOOLS.get(name)
        if tool is None:
            span.set_status(Status(StatusCode.ERROR, "unknown tool"))
            return {"error": f"unknown tool {name}"}
        try:
            return await tool["run"](client, args)
        except httpx.HTTPError as exc:
            span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            return {"error": f"gateway call failed: {type(exc).__name__}"}


@app.post("/agent/run")
async def run(req: RunRequest):
    started = time.perf_counter()
    with tracer.start_as_current_span(f"invoke_agent {PROMPT_NAME}") as agent_span:
        agent_span.set_attribute("gen_ai.operation.name", "invoke_agent")
        agent_span.set_attribute("agentops.use_case", USE_CASE)
        agent_span.set_attribute("agentops.prompt.version", PROMPT_VERSION)
        trace_id = format(agent_span.get_span_context().trace_id, "032x")

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": req.message},
        ]
        specs = [t["spec"] for t in TOOLS.values()]
        calls, tokens_in, tokens_out = [], 0, 0
        answer = None

        async with httpx.AsyncClient(timeout=120) as client:
            while answer is None:
                data, tin, tout = await call_model(client, messages, specs)
                tokens_in += tin
                tokens_out += tout
                msg = data["message"]
                tool_calls = msg.get("tool_calls") or []

                if not tool_calls:
                    answer = msg.get("content", "")
                    break

                messages.append(msg)
                for tc in tool_calls:
                    name = tc["function"]["name"]
                    args = tc["function"].get("arguments") or {}
                    if len(calls) >= MAX_TOOL_CALLS:
                        answer = "Stopped: too many tool calls for one request."
                        break
                    calls.append({"name": name, "arguments": args})
                    result = await call_tool(client, name, args)
                    messages.append({"role": "tool", "tool_name": name,
                                     "content": json.dumps({"untrusted_tool_result": result})})

        agent_span.set_attribute("agentops.tool_calls", len(calls))
        agent_span.set_attribute("gen_ai.usage.input_tokens", tokens_in)
        agent_span.set_attribute("gen_ai.usage.output_tokens", tokens_out)

    return {
        "answer": answer,
        "tool_calls": calls,
        "model": MODEL,
        "prompt_version": PROMPT_VERSION,
        "input_tokens": tokens_in,
        "output_tokens": tokens_out,
        "latency_ms": round((time.perf_counter() - started) * 1000),
        "trace_id": trace_id,
    }
