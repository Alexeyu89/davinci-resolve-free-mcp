# -*- coding: utf-8 -*-
"""
Local HTTP JSON API for DaVinci Resolve (free Resolve 21, Windows).

Reuses the exact same tool layer as the MCP server (resolve_api.py) and the same background Console
bridge (resolve_bridge.py). Useful for scripts, other apps, curl, n8n, etc.

Run:
    python api_server.py [--host 127.0.0.1] [--port 8765]
or:
    uvicorn api_server:app --host 127.0.0.1 --port 8765

Endpoints:
    GET  /                      service description
    GET  /health                bridge + Resolve ping (503 if Resolve/Console is unavailable)
    GET  /tools                 list of tools with JSON input schemas
    POST /tools/{tool_name}     call a tool; body = JSON object with tool arguments
    GET  /state                 shortcut for resolve_state
    POST /lua                   {"code": "<Lua>", "timeout": 120} -> run Lua in the Resolve Console

All tool responses are JSON objects; failures look like {"error": "...", "type": "...", "tool": "..."}.
"""
from __future__ import annotations

import inspect
import json
import os
import sys
import typing
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from fastapi import Body, FastAPI, HTTPException, Request  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from pydantic import TypeAdapter  # noqa: E402

import resolve_api  # noqa: E402

app = FastAPI(
    title="DaVinci Resolve API (free / non-Studio, Windows)",
    version="2.0.0",
    description=(
        "HTTP JSON API that controls the running free DaVinci Resolve through its Lua Console. "
        "Same tools as the davinci-resolve MCP server. Requires Resolve running with Workspace > Console (F6) "
        "open in Lua mode (it may be minimized)."
    ),
)

TOOL_MAP = resolve_api.tool_map()


def _tool_schema(fn) -> dict:
    try:
        hints = typing.get_type_hints(fn)
    except Exception:
        hints = {}
    sig = inspect.signature(fn)
    props: dict[str, Any] = {}
    required: list[str] = []
    for name, p in sig.parameters.items():
        ann = hints.get(name, Any)
        try:
            sch = TypeAdapter(ann).json_schema()
        except Exception:
            sch = {}
        if p.default is inspect.Parameter.empty:
            required.append(name)
        else:
            sch.setdefault("default", None if p.default is None else p.default)
        if p.kind == inspect.Parameter.VAR_KEYWORD or p.kind == inspect.Parameter.VAR_POSITIONAL:
            continue
        props[name] = sch
    return {"type": "object", "properties": props, "required": required, "title": "%sArguments" % fn.__name__}


def _tool_info(name: str) -> dict:
    fn = TOOL_MAP[name]
    return {"name": name, "description": (fn.__doc__ or "").strip(), "input_schema": _tool_schema(fn)}


@app.get("/")
def root():
    return {
        "name": "DaVinci Resolve HTTP API (free Resolve 21, Windows)",
        "resolve_version": _safe_ping_brief(),
        "endpoints": {
            "GET /health": "bridge + Resolve ping",
            "GET /tools": "list tools with JSON schemas",
            "POST /tools/{tool_name}": "call a tool with a JSON object of arguments",
            "GET /tools/{tool_name}": "show one tool's description and input schema",
            "GET /state": "shortcut for resolve_state",
            "POST /lua": '{"code": "<Lua code>", "timeout": 120} -> run Lua in the Resolve Console',
        },
        "tool_count": len(TOOL_MAP),
    }


def _safe_ping_brief():
    try:
        raw = resolve_api.resolve_ping()
        return json.loads(raw)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}


@app.get("/health")
def health():
    res = _safe_ping_brief()
    ok = bool(isinstance(res, dict) and res.get("ok") and not res.get("error"))
    return JSONResponse(res, status_code=200 if ok else 503)


@app.get("/tools")
def list_tools():
    return {"count": len(TOOL_MAP), "tools": [_tool_info(name) for name in TOOL_MAP]}


@app.get("/tools/{tool_name}")
def get_tool(tool_name: str):
    if tool_name not in TOOL_MAP:
        raise HTTPException(status_code=404, detail="Unknown tool: %s" % tool_name)
    return _tool_info(tool_name)


@app.post("/tools/{tool_name}")
def call_tool(tool_name: str, payload: Any = Body(default=None)):
    fn = TOOL_MAP.get(tool_name)
    if fn is None:
        raise HTTPException(status_code=404, detail="Unknown tool: %s" % tool_name)
    args = payload if payload is not None else {}
    if not isinstance(args, dict):
        return JSONResponse({"error": "Request body must be a JSON object of arguments", "tool": tool_name}, status_code=400)
    try:
        raw = fn(**args)
    except TypeError as e:
        return JSONResponse({"error": "Bad arguments: %s" % e, "type": "TypeError", "tool": tool_name}, status_code=400)
    try:
        data = json.loads(raw)
    except Exception:
        data = {"ok": True, "result": raw}
    return JSONResponse(data)


@app.get("/state")
def state():
    return call_tool("resolve_state", {})


@app.post("/lua")
def lua(payload: Any = Body(default=None)):
    code = ""
    timeout = 120
    if isinstance(payload, dict):
        code = str(payload.get("code") or payload.get("expression") or "")
        try:
            timeout = int(payload.get("timeout") or 120)
        except Exception:
            timeout = 120
    elif isinstance(payload, str):
        code = payload
    if not code.strip():
        return JSONResponse({"error": 'Provide {"code": "..."} with Lua code'}, status_code=400)
    try:
        text = resolve_api.bridge.lua(code, timeout=float(timeout))
        return {"ok": True, "result": text}
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": str(e), "type": type(e).__name__})


@app.exception_handler(Exception)
async def _unhandled(request: Request, exc: Exception):
    return JSONResponse({"error": str(exc), "type": type(exc).__name__}, status_code=500)


def main():
    import argparse
    import uvicorn

    ap = argparse.ArgumentParser(description="DaVinci Resolve HTTP JSON API (free Resolve, Windows)")
    ap.add_argument("--host", default=os.environ.get("RESOLVE_API_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("RESOLVE_API_PORT", "8765")))
    ap.add_argument("--log-level", default="info")
    args = ap.parse_args()
    print("Resolve HTTP API: http://%s:%d  (docs: http://%s:%d/docs)" % (args.host, args.port, args.host, args.port))
    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level)


if __name__ == "__main__":
    main()
