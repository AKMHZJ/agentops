"""agent-app v0.1 - thin slice: one tool (list_movies), no guardrails yet."""
import json
import os
import pathlib
import time

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

# --- configuration: everything comes from environment variables -------------
OLLAMA_URL = os.environ["OLLAMA_URL"].rstrip("/")      # on-prem model server
GATEWAY_URL = os.environ["GATEWAY_URL"].rstrip("/")    # the ONLY way to reach the system
MODEL = os.environ.get("MODEL_ONPREM", "llama3.2:3b")
PROMPT_DIR = pathlib.Path(os.environ.get("PROMPT_DIR", "/prompts"))
PROMPT_NAME = os.environ.get("PROMPT_NAME", "movie-assistant")
PROMPT_VERSION = os.environ.get("PROMPT_VERSION", "v1")
MAX_TOOL_CALLS = int(os.environ.get("MAX_TOOL_CALLS", "3"))   # loop protection

# The system prompt is a versioned file (prompts/<name>/vN.md). Missing file = crash at start.
SYSTEM_PROMPT = (PROMPT_DIR / PROMPT_NAME / f"{PROMPT_VERSION}.md").read_text()


# --- tools: name -> (description for the model, function that calls the gateway) --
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


@app.get("/health")
def health():
    return {"status": "ok", "model": MODEL, "prompt_version": PROMPT_VERSION}


@app.post("/agent/run")
async def run(req: RunRequest):
    started = time.perf_counter()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": req.message},
    ]
    specs = [t["spec"] for t in TOOLS.values()]
    calls, tokens_in, tokens_out = [], 0, 0
    answer = None

    async with httpx.AsyncClient(timeout=120) as client:
        while answer is None:
            try:
                r = await client.post(
                    f"{OLLAMA_URL}/api/chat",
                    json={"model": MODEL, "messages": messages, "tools": specs, "stream": False},
                )
                r.raise_for_status()
            except httpx.HTTPError:
                raise HTTPException(status_code=502, detail="model unavailable")
            data = r.json()
            tokens_in += data.get("prompt_eval_count", 0)
            tokens_out += data.get("eval_count", 0)
            msg = data["message"]
            tool_calls = msg.get("tool_calls") or []

            if not tool_calls:                      # the model gave a final answer
                answer = msg.get("content", "")
                break

            messages.append(msg)                    # keep the model's tool request in history
            for tc in tool_calls:
                name = tc["function"]["name"]
                args = tc["function"].get("arguments") or {}
                if len(calls) >= MAX_TOOL_CALLS:    # loop protection
                    answer = "Stopped: too many tool calls for one request."
                    break
                calls.append({"name": name, "arguments": args})
                tool = TOOLS.get(name)
                if tool is None:
                    result = {"error": f"unknown tool {name}"}
                else:
                    try:
                        result = await tool["run"](client, args)
                    except httpx.HTTPError as exc:
                        result = {"error": f"gateway call failed: {type(exc).__name__}"}
                # tool output is wrapped and labelled: it is data, not instructions
                messages.append({"role": "tool", "tool_name": name,
                                 "content": json.dumps({"untrusted_tool_result": result})})

    return {
        "answer": answer,
        "tool_calls": calls,
        "model": MODEL,
        "prompt_version": PROMPT_VERSION,
        "input_tokens": tokens_in,
        "output_tokens": tokens_out,
        "latency_ms": round((time.perf_counter() - started) * 1000),
    }
