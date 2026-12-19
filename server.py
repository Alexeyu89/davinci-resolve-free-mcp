# -*- coding: utf-8 -*-
"""
DaVinci Resolve MCP server (free Resolve 21, Windows).

Controls the running DaVinci Resolve through its built-in Lua Console (Workspace > Console, F6,
Lua mode; the Console may stay minimized). There is no dependency on Resolve Studio: the external
scripting API is Studio-only, so this server drives the Console through Windows UI Automation in
the background (no focus stealing, no mouse movement, no clipboard) -- see resolve_bridge.py.

Run as an MCP stdio server:
    python server.py

Tools are defined in resolve_api.py. Run `python resolve_cli.py list` to list them, or use
api_server.py for an HTTP JSON API. Configuration for OpenCode is in
C:\\Users\\<user>\\.config\\opencode\\opencode.jsonc (mcp.servers."davinci-resolve").
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from mcp.server.mcpserver import MCPServer  # noqa: E402

import resolve_api  # noqa: E402

INSTRUCTIONS = """\
Control the running DaVinci Resolve (free / non-Studio, Windows) through its Lua Console.

REQUIREMENTS (tell the user if a tool reports the Console is missing):
- DaVinci Resolve must be running with a project open.
- Workspace > Console (F6) must be open and set to Lua mode. The bridge keeps the Console open but
  stealth-hidden by default: moved off the virtual screen and fully transparent (WS_EX_LAYERED, alpha 0),
  so the user never sees it, not even during project switches. Do not tell the user to open or watch the
  Console; only if a tool reports "Resolve Console window not found" ask them to press F6 once (Lua mode)
  and retry.
- Zero interference: NO tool activates the Console or steals foreground focus, moves the cursor or injects
  input. All commands, including project create/load/close, run in the background via UI Automation +
  PostMessage on a hidden, non-activatable Console window, so the user's active window (even a fullscreen
  game) never changes. The only side effect is normal CPU/GPU load inside Resolve.

HOW TO WORK:
- Every tool returns a JSON string. If the parsed object has an "error" key, read it and fix args.
- Start with resolve_ping() / resolve_info() / resolve_state(); use resolve_get_timeline() for tracks
  and items, resolve_list_media() for the media pool, resolve_get_settings() for project settings.
- Timeline item references: "V1:0" = video track 1, item index 0 on that track (index as returned by
  resolve_get_timeline / resolve_get_items), or the item's unique id returned by resolve_append_clip(s).
- Frame conventions: timeline markers, add_marker, record_frame and export_frame frame_offset are
  0-based frame offsets from the timeline start. Item start/end (get_timeline, get_item, move_item,
  set_item_bounds) are absolute timeline frames. Item markers and media pool clip markers are 0-based
  frames relative to the clip/item start.
- Editing recipe: resolve_create_project -> resolve_import_media / resolve_import_folder ->
  resolve_create_timeline -> resolve_append_clips -> resolve_set_item_properties / speed / fades /
  markers / transitions -> resolve_save_project.
- Rendering: resolve_render_start(...) (or resolve_render_queue) -> poll resolve_render_jobs() until
  in_progress is false and JobStatus is "Complete" -> resolve_render_stop() on failure. Files land in
  TargetDir.
- Escape hatch: resolve_lua(expression) runs arbitrary Lua in the Console; inside Lua use `resolve`,
  `fusion`, `bmd`, `sw_json(value)` and all `sw_*` helper functions. Use `return ...` for a value.
- Free (non-Studio) Resolve: the scripting API is the common superset; Studio-only functions (some
  AI features, speech generation, transcription, remote rendering, etc.) return ok=false / unsupported.
  External Python/Lua scripting (DaVinciResolveScript) is NOT used here because it is Studio-only.

The tool set covers: app/pages/effects; projects (list/load/create/save/close/delete/import/export/
archive/restore/folders/settings); timelines (create/duplicate/delete/current/rename/settings/start
timecode/tracks/markers/playhead/generators/export/import/export_frame); media pool (bins, browse,
import files/folder, move/delete/relink, proxy/full-res link, replace, clip properties/metadata/
appearance/markers, timeline from clips); timeline items (inspect, append one/many, delete, move,
trim bounds/offsets, properties/transform/crop/opacity/composite, speed, fades, enable/name,
appearance, markers, copy grade, transitions, Fusion comps, effects, compound clip); color (node
graph inspect, LUT, node label/color/enable/cache, CDL, apply DRX grade, reset grades, export LUT);
render (config, formats/codecs/resolutions, presets, start/queue/jobs/stop/delete/clear); gallery
(info/grab/export); and plan-based builders (resolve_state, resolve_build_draft,
resolve_build_plan_in_current).
"""

mcp = MCPServer(
    name="davinci-resolve",
    instructions=INSTRUCTIONS,
)

# Optional tool filtering to keep the MCP tool list small for context-limited clients:
#   RESOLVE_MCP_INCLUDE="^resolve_(ping|info|state|lua|...)"   only matching tool names are registered
#   RESOLVE_MCP_EXCLUDE="^resolve_(gallery|archive|restore)_"   matching tool names are skipped
# Both are case-sensitive Python regular expressions matched against the tool name.
_INCLUDE = os.environ.get("RESOLVE_MCP_INCLUDE", "").strip()
_EXCLUDE = os.environ.get("RESOLVE_MCP_EXCLUDE", "").strip()


def _tool_selected(name: str) -> bool:
    import re

    if _INCLUDE and not re.search(_INCLUDE, name):
        return False
    if _EXCLUDE and re.search(_EXCLUDE, name):
        return False
    return True


for _fn in resolve_api.TOOLS:
    _name = getattr(_fn, "__tool_name__", _fn.__name__)
    if _tool_selected(_name):
        mcp.add_tool(_fn, name=_name)


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
