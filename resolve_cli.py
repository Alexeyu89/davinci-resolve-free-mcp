# -*- coding: utf-8 -*-
"""
Command line client for the DaVinci Resolve toolkit (free Resolve 21, Windows).

Examples:
    python resolve_cli.py ping
    python resolve_cli.py info
    python resolve_cli.py state
    python resolve_cli.py list                       # list all tool names
    python resolve_cli.py list resolve_render        # filter by substring
    python resolve_cli.py call resolve_list_media bin=TestBin
    python resolve_cli.py call resolve_get_settings --json '{"match": "timeline"}'
    python resolve_cli.py call resolve_get_timeline --json '{"include_items": false}'
    python resolve_cli.py lua "return resolve:GetVersionString()"
    python resolve_cli.py lua "return sw_json({n=2})"
    python resolve_cli.py describe resolve_append_clips

Exit code is 0 for success, 1 when the result contains an "error" key or an exception occurs.
Requires: Resolve running with the Console window (F6) open in Lua mode.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import resolve_api  # noqa: E402


def _parse_value(v: str) -> Any:
    """Parse a key=value CLI argument: try JSON, otherwise keep as string."""
    low = v.lower()
    if low in ("true", "false", "null"):
        return json.loads(low)
    try:
        return json.loads(v)
    except Exception:
        return v


def _print(obj: Any) -> None:
    if isinstance(obj, str):
        try:
            obj = json.loads(obj)
        except Exception:
            print(obj)
            return
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="DaVinci Resolve (free) CLI over the Lua Console bridge")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("ping", help="check Resolve connection")
    sub.add_parser("info", help="Resolve + current project info")
    sub.add_parser("state", help="current project/timeline/items summary")

    p_list = sub.add_parser("list", help="list tools (optionally filtered by substring/regex)")
    p_list.add_argument("filter", nargs="?", default="")

    p_call = sub.add_parser("call", help="call a tool: call <tool> [key=value ...] [--json '{...}'] [--args-file file]")
    p_call.add_argument("tool")
    p_call.add_argument("kv", nargs="*", help="arguments as key=value (values parsed as JSON when possible)")
    p_call.add_argument("--json", dest="json_args", default=None, help="JSON object with arguments")
    p_call.add_argument("--args-file", dest="args_file", default=None, help="path to a JSON file with arguments")

    p_lua = sub.add_parser("lua", help="run Lua code in the Resolve Console")
    p_lua.add_argument("code", help="Lua expression or statements (use 'return ...' for a value)")
    p_lua.add_argument("--timeout", type=float, default=120.0)

    p_desc = sub.add_parser("describe", help="show a tool's docstring")
    p_desc.add_argument("tool")

    sub.add_parser("console-show", help="show the Resolve Console window on-screen (undo stealth hiding) and focus it")
    sub.add_parser("console-hide", help="move the Resolve Console off-screen and make it invisible (stealth mode)")

    args = ap.parse_args(argv)
    tools = resolve_api.tool_map()

    try:
        if args.cmd == "ping":
            _print(resolve_api.resolve_ping())
        elif args.cmd == "info":
            _print(resolve_api.resolve_info())
        elif args.cmd == "state":
            _print(resolve_api.resolve_state())
        elif args.cmd == "list":
            names = [n for n in resolve_api.tool_names() if not args.filter or args.filter.lower() in n.lower()]
            print("\n".join(names))
            print("-- %d tool(s)" % len(names), file=sys.stderr)
        elif args.cmd == "describe":
            fn = tools.get(args.tool)
            if not fn:
                print("Unknown tool: %s" % args.tool, file=sys.stderr)
                return 1
            print("%s\n\n%s" % (args.tool, (fn.__doc__ or "").strip()))
        elif args.cmd == "call":
            if args.tool not in tools:
                print("Unknown tool: %s (use `list`)" % args.tool, file=sys.stderr)
                return 1
            kwargs: dict[str, Any] = {}
            if args.args_file:
                with open(args.args_file, "r", encoding="utf-8") as f:
                    kwargs.update(json.load(f))
            if args.json_args:
                kwargs.update(json.loads(args.json_args))
            for item in args.kv:
                if "=" not in item:
                    print("Arguments must be key=value, got: %s" % item, file=sys.stderr)
                    return 1
                k, v = item.split("=", 1)
                kwargs[k] = _parse_value(v)
            raw = tools[args.tool](**kwargs)
            _print(raw)
            try:
                data = json.loads(raw)
                return 1 if isinstance(data, dict) and data.get("error") else 0
            except Exception:
                return 0
        elif args.cmd == "lua":
            text = resolve_api.bridge.lua(args.code, timeout=args.timeout)
            print(text)
        elif args.cmd == "console-show":
            _print(resolve_api.bridge.console_show())
        elif args.cmd == "console-hide":
            _print(resolve_api.bridge.console_hide())
        return 0
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": str(e), "type": type(e).__name__}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
