# -*- coding: utf-8 -*-
"""
Shared tool layer for DaVinci Resolve (free Resolve 21, Windows).

Every `resolve_*` function below is a tool: it accepts typed JSON-friendly arguments, calls the Lua
library in the Resolve Console through `resolve_bridge`, and returns JSON-serializable data. The
same functions are registered by:
  * server.py      -- MCP stdio server (mcp.server.mcpserver.MCPServer)
  * api_server.py  -- local HTTP JSON API (FastAPI)
  * resolve_cli.py -- command line client

Errors are turned into {"error": "...", "type": "...", "tool": "..."} by the @_tool wrapper.
"""
from __future__ import annotations

import functools
import json
import os
import shutil
import time
from typing import Any

from resolve_bridge import ResolveBridge

HERE = os.path.dirname(os.path.abspath(__file__))
EDIT_PROJECT = os.path.join(os.path.dirname(HERE), "edit_project")
DEFAULT_PLAN = os.path.join(EDIT_PROJECT, "edit_plan.json")

bridge = ResolveBridge()
TOOLS: list = []


def _tool(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            res = fn(*args, **kwargs)
            if isinstance(res, str):
                try:
                    json.loads(res)
                    return res
                except Exception:
                    return json.dumps({"ok": True, "result": res}, ensure_ascii=False)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:  # noqa: BLE001
            return json.dumps({"error": str(e), "type": type(e).__name__, "tool": fn.__name__}, ensure_ascii=False)

    wrapper.__tool_name__ = fn.__name__
    TOOLS.append(wrapper)
    return wrapper


def _call(lua_fn: str, *args, timeout: float = 30.0, background: bool = True):
    return bridge.call_fn(lua_fn, *args, timeout=timeout, parse_json=True, background=background)


def _ensure_parent(path: str) -> None:
    try:
        d = os.path.dirname(os.path.abspath(path))
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
    except Exception:
        pass


def _existing_dir(path: str) -> bool:
    try:
        return bool(path) and os.path.isdir(path)
    except Exception:
        return False


RESOLVE_LUT_ROOT = os.environ.get("RESOLVE_LUT_ROOT", r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\LUT")
LUT_SUBFOLDER = "ResolveMCP"


def _prepare_lut_path(lut_path: str):
    """Return (path_for_Resolve, info).

    Resolve's Graph:SetLUT only accepts LUT files located in a Resolve LUT folder (relative path or
    absolute path inside it). External LUT files are copied to <LUT root>\\ResolveMCP\\ so that any
    file path given to resolve_set_lut works. Returns a path relative to the LUT root."""
    raw = os.path.expanduser(str(lut_path or ""))
    if not raw:
        raise ValueError("lut_path is required")
    info: dict[str, Any] = {}
    root = os.path.abspath(RESOLVE_LUT_ROOT)
    if os.path.isabs(raw):
        src = os.path.abspath(raw)
        if not os.path.isfile(src):
            raise FileNotFoundError("LUT file not found: %s" % src)
        try:
            common = os.path.commonpath([os.path.normcase(src), os.path.normcase(root)])
        except Exception:
            common = ""
        if os.path.normcase(common) == os.path.normcase(root):
            rel = os.path.relpath(src, root).replace("\\", "/")
            info["installed"] = False
            info["lut_ref"] = rel
            return rel, info
        dest_dir = os.path.join(root, LUT_SUBFOLDER)
        os.makedirs(dest_dir, exist_ok=True)
        dest = os.path.join(dest_dir, os.path.basename(src))
        need = True
        if os.path.isfile(dest) and os.path.getsize(dest) == os.path.getsize(src):
            with open(src, "rb") as f1, open(dest, "rb") as f2:
                need = f1.read() != f2.read()
        if need:
            shutil.copyfile(src, dest)
        rel = LUT_SUBFOLDER + "/" + os.path.basename(src)
        info["installed"] = True
        info["installed_to"] = dest
        info["lut_ref"] = rel
        return rel, info
    rel = raw.replace("\\", "/")
    if os.path.isfile(os.path.join(root, raw)):
        info["installed"] = False
        info["lut_ref"] = rel
        return rel, info
    if os.path.isfile(raw):
        return _prepare_lut_path(os.path.abspath(raw))
    info["installed"] = False
    info["lut_ref"] = rel
    return rel, info


MEDIA_EXTS = {
    ".mp4", ".mov", ".mxf", ".mkv", ".avi", ".webm", ".m4v", ".mts", ".m2ts", ".3gp", ".ts", ".mpg", ".mpeg", ".wmv",
    ".wav", ".mp3", ".aac", ".flac", ".m4a", ".aif", ".aiff", ".ogg", ".opus", ".wma",
    ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr", ".dpx", ".bmp", ".tga", ".webp", ".gif", ".heic",
    ".r3d", ".braw", ".ari", ".dng", ".cr2", ".cr3", ".nef", ".arw",
}


# ============================================================================= SYSTEM / APPLICATION
@_tool
def resolve_ping() -> Any:
    """Check the bridge connection to DaVinci Resolve. Returns Resolve version, product name and whether it is Studio."""
    return _call("sw_ping", timeout=15)


@_tool
def resolve_info() -> Any:
    """Get Resolve app info: version, Studio flag, current page, keyframe mode, current project, rendering flag."""
    return _call("sw_info", timeout=20)


@_tool
def resolve_open_page(page: str) -> Any:
    """Switch the visible Resolve page. page: media, photo, cut, edit, fusion, color, fairlight or deliver."""
    return _call("sw_open_page", page, timeout=20)


@_tool
def resolve_set_keyframe_mode(mode: int) -> Any:
    """Set keyframe mode: 0 = All, 1 = Color, 2 = Sizing (resolve.KEYFRAME_MODE_* constants)."""
    return _call("sw_set_keyframe_mode", mode)


@_tool
def resolve_get_effects(media_type: str = "video", match: str = "") -> Any:
    """List available effects (titles, generators, transitions, OFX, audio effects). media_type: video, photo or audio;
    match filters by case-insensitive substring of the display name or effect id."""
    return _call("sw_get_effects", media_type, match, timeout=40)


@_tool
def resolve_lua(expression: str, timeout: int = 120) -> Any:
    """Escape hatch: run arbitrary Lua in the Resolve Console (Lua mode) and return the result as text.
    Accepts an expression (e.g. 'resolve:GetVersionString()') or statements (use `return ...` to produce a value,
    e.g. 'local p=resolve:GetProjectManager():GetCurrentProject() return p:GetName()'). Long scripts are streamed
    to Resolve automatically. Inside Lua you have `resolve`, `fusion`, `bmd`, `sw_json(value)`, and all `sw_*` helpers."""
    text = bridge.lua(expression, timeout=float(timeout))
    return {"ok": True, "result": text}


# ============================================================================= PROJECTS
@_tool
def resolve_list_projects() -> Any:
    """List projects and project folders in the current project-library folder, plus the currently open project."""
    return _call("sw_list_projects", timeout=25)


@_tool
def resolve_load_project(name: str) -> Any:
    """Open an existing project by name. Runs fully in the background: no focus change, no cursor movement, safe while the user is in another app or a fullscreen game."""
    return _call("sw_load_project", name, timeout=120, background=False)


@_tool
def resolve_create_project(name: str, fps: int = 60, width: int = 1920, height: int = 1080, media_path: str = "") -> Any:
    """Create and open a new project with the given timeline frame rate and resolution (optionally media storage path)."""
    return _call("sw_create_project", name, fps, width, height, (media_path or None), timeout=120, background=False)


@_tool
def resolve_save_project() -> Any:
    """Save the current project to the project library."""
    return _call("sw_save_project", timeout=60)


@_tool
def resolve_close_project(save: bool = True) -> Any:
    """Close the currently open project (saves it first unless save=False)."""
    return _call("sw_close_project", save, timeout=60, background=False)


@_tool
def resolve_delete_project(name: str) -> Any:
    """Delete a project from the current library folder by name. The project must not be open."""
    return _call("sw_delete_project", name, timeout=40)


@_tool
def resolve_import_project(file_path: str, name: str = "") -> Any:
    """Import a project export (.drp) into the project library (optionally renaming it)."""
    return _call("sw_import_project", file_path, (name or None), timeout=120)


@_tool
def resolve_export_project(file_path: str, name: str = "", with_stills_luts: bool = True) -> Any:
    """Export a project (.drp) to file_path. name defaults to the currently open project."""
    _ensure_parent(file_path)
    return _call("sw_export_project", file_path, (name or None), with_stills_luts, timeout=180)


@_tool
def resolve_archive_project(file_path: str, name: str = "", src_media: bool = True, render_cache: bool = True,
                            proxy_media: bool = False) -> Any:
    """Archive a project and optionally its source media / render cache / proxy media to a .dra file (long operation)."""
    _ensure_parent(file_path)
    return _call("sw_archive_project", file_path, (name or None), src_media, render_cache, proxy_media, timeout=1800)


@_tool
def resolve_restore_project(file_path: str, name: str = "") -> Any:
    """Restore a project archive (.dra) into the project library (optionally under a new name)."""
    return _call("sw_restore_project", file_path, (name or None), timeout=1800)


@_tool
def resolve_open_folder(folder: str = "") -> Any:
    """Open a project-library folder. folder='' goes to the root, '..' to the parent folder, otherwise the folder name."""
    return _call("sw_open_folder", folder, timeout=30)


@_tool
def resolve_create_folder(name: str) -> Any:
    """Create a folder in the current project-library folder."""
    return _call("sw_create_folder", name, timeout=30)


@_tool
def resolve_get_settings(keys: list[str] | None = None, match: str = "") -> Any:
    """Get project settings. Optionally pass a list of exact keys and/or a case-insensitive substring match."""
    return _call("sw_get_settings", keys, match, timeout=30)


@_tool
def resolve_set_settings(settings: dict[str, Any]) -> Any:
    """Set multiple project settings at once (dict of setting name -> value). E.g. {'timelineFrameRate': '30'}."""
    return _call("sw_set_settings", settings, timeout=60)


@_tool
def resolve_set_setting(key: str, value: str) -> Any:
    """Set one project setting, e.g. key='timelineFrameRate', value='60'."""
    return _call("sw_set_setting", key, value, timeout=40)


# ============================================================================= TIMELINES
@_tool
def resolve_list_timelines() -> Any:
    """List timelines of the current project with index, name, unique id, frame range, start timecode, track counts."""
    return _call("sw_list_timelines", timeout=30)


@_tool
def resolve_create_timeline(name: str = "", timecode: str = "00:00:00:00") -> Any:
    """Create a new empty timeline in the current project, make it current and set its start timecode."""
    return _call("sw_create_timeline", (name or None), (timecode or None), timeout=40)


@_tool
def resolve_duplicate_timeline(name: str, timeline: str | int | None = None) -> Any:
    """Duplicate a timeline (default: current) under a new name. timeline: name or 1-based index."""
    return _call("sw_duplicate_timeline", name, timeline, timeout=40)


@_tool
def resolve_delete_timelines(timelines: list[str | int]) -> Any:
    """Delete timelines by name or 1-based index from the current project."""
    return _call("sw_delete_timelines", timelines, timeout=60)


@_tool
def resolve_set_current_timeline(timeline: str | int) -> Any:
    """Make a timeline current by name or 1-based index."""
    return _call("sw_set_current_timeline", timeline, timeout=30)


@_tool
def resolve_rename_timeline(new_name: str, timeline: str | int | None = None) -> Any:
    """Rename a timeline (default: current)."""
    return _call("sw_rename_timeline", new_name, timeline, timeout=30)


@_tool
def resolve_get_timeline(timeline: str | int | None = None, include_items: bool = True) -> Any:
    """Get a timeline in detail (default: current): settings summary, tracks with items and their unique ids,
    markers, and frame/timecode ranges. Item references like 'V1:0' mean track V1, item index 0 on that track."""
    return _call("sw_get_timeline", timeline, include_items, timeout=60)


@_tool
def resolve_get_timeline_settings(timeline: str | int | None = None) -> Any:
    """Get all settings of a timeline (default: current). If useCustomSettings='0' these are project settings."""
    return _call("sw_get_timeline_settings", timeline, timeout=30)


@_tool
def resolve_set_timeline_settings(settings: dict[str, Any], timeline: str | int | None = None) -> Any:
    """Set timeline settings (default: current). Set {'useCustomSettings': '1'} first to enable custom timeline settings.
    Common keys: timelineResolutionWidth, timelineResolutionHeight, timelineFrameRate, useCustomSettings."""
    return _call("sw_set_timeline_settings", settings, timeline, timeout=40)


@_tool
def resolve_set_timeline_start_timecode(timecode: str, timeline: str | int | None = None) -> Any:
    """Set the start timecode of a timeline (default: current), e.g. '01:00:00:00'."""
    return _call("sw_set_timeline_start_timecode", timecode, timeline, timeout=30)


@_tool
def resolve_add_track(kind: str = "video", count: int = 1, subtype: str = "", timeline: str | int | None = None) -> Any:
    """Add tracks to a timeline (default: current). kind: video, audio or subtitle (or V/A/S). subtype is optional,
    e.g. 'stereo'/'mono' for audio."""
    return _call("sw_add_track", kind, count, (subtype or None), timeline, timeout=30)


@_tool
def resolve_delete_track(kind: str, index: int, timeline: str | int | None = None) -> Any:
    """Delete a track by kind (video/audio/subtitle) and 1-based index."""
    return _call("sw_delete_track", kind, index, timeline, timeout=30)


@_tool
def resolve_set_track(kind: str, index: int, name: str | None = None, enabled: bool | None = None,
                      locked: bool | None = None, timeline: str | int | None = None) -> Any:
    """Update a track: name, enabled and/or locked (any subset). kind: video, audio or subtitle; index is 1-based."""
    return _call("sw_set_track", kind, index, name, enabled, locked, timeline, timeout=30)


@_tool
def resolve_get_markers(timeline: str | int | None = None) -> Any:
    """Get all timeline markers (frame = 0-based offset from timeline start, plus name/note/color/duration/custom_data)."""
    return _call("sw_get_markers", timeline, timeout=30)


@_tool
def resolve_add_marker(frame: int, name: str = "", note: str = "", color: str = "Blue", duration: int = 1,
                       custom_data: str = "", timeline: str | int | None = None) -> Any:
    """Add a marker to the timeline (default: current). frame is a 0-based frame offset from the timeline start.
    color: Blue, Cyan, Green, Yellow, Red, Pink, Purple, Fuchsia, Rose, Lavender, Sky, Mint, Lemon, Sand, Cocoa, Cream."""
    return _call("sw_add_marker", frame, name, note, color, duration, (custom_data or None), timeline, timeout=30)


@_tool
def resolve_delete_markers(frame: int | None = None, color: str = "", custom_data: str = "",
                           timeline: str | int | None = None) -> Any:
    """Delete timeline markers: by frame (offset from timeline start), by custom_data, or by color ('All' = every marker)."""
    return _call("sw_delete_markers", frame, (color or None), (custom_data or None), timeline, timeout=30)


@_tool
def resolve_set_playhead(timecode: str, timeline: str | int | None = None) -> Any:
    """Move the timeline playhead to a timecode, e.g. '00:00:10:00'."""
    return _call("sw_set_playhead", timecode, timeline, timeout=30)


@_tool
def resolve_get_current_video_item(timeline: str | int | None = None) -> Any:
    """Get the video timeline item under the playhead on the current timeline."""
    return _call("sw_get_current_video_item", timeline, timeout=30)


@_tool
def resolve_insert_generator(kind: str = "fusion_composition", name: str = "", timeline: str | int | None = None) -> Any:
    """Insert a generator/title/Fusion comp at the playhead on the current timeline. kind: generator, fusion_generator,
    fusion_composition (no name needed), ofx_generator, title, fusion_title. name is the generator/title name."""
    return _call("sw_insert_generator", kind, name, timeline, timeout=40)


@_tool
def resolve_export_timeline(file_path: str, format: str = "FCPXML_1_9", subtype: str = "",
                            timeline: str | int | None = None) -> Any:
    """Export a timeline to a file. format: FCPXML_1_8/1_9, FCP_7_XML, AAF, EDL, DRT, OTIO, TEXT_CSV/TEXT_TAB,
    HDR_10_PROFILE_A/B, DOLBY_VISION_VER_*, ALE, ALE_CDL. subtype (AAF/EDL): AAF_NEW, AAF_EXISTING, NONE, CDL, SDL,
    MISSING_CLIPS. file_path is the output file path (use a matching extension, e.g. .fcpxml, .xml, .aaf, .edl, .otio,
    .csv). Note: FCPXML_1_10 export writes a 0-byte file on Resolve 21.2.2 -- use FCPXML_1_9 (default) instead."""
    _ensure_parent(file_path)
    res = _call("sw_export_timeline", file_path, format, (subtype or None), timeline, timeout=120)
    if isinstance(res, dict) and res.get("ok"):
        size = os.path.getsize(file_path) if os.path.exists(file_path) else -1
        res["file_size"] = size
        if size <= 0:
            res["ok"] = False
            res["error"] = (
                "Resolve reported success but wrote %d bytes to %s. Known issue: FCPXML_1_10 export writes an "
                "empty file on Resolve 21.2.2; use FCPXML_1_9, FCP_7_XML, EDL, AAF, OTIO or CSV." % (size, file_path)
            )
    return res


@_tool
def resolve_import_timeline(file_path: str, timeline_name: str = "", options: dict[str, Any] | None = None) -> Any:
    """Import a timeline from an AAF/EDL/XML/FCPXML/DRT/ADL/OTIO file into the current project.
    options: e.g. {'importSourceClips': True, 'setProjectSettings': False, 'sourceClipsPath': '...'}."""
    return _call("sw_import_timeline", file_path, (timeline_name or None), options, timeout=300)


@_tool
def resolve_export_frame(file_path: str, frame_offset: int | None = None, max_dimension: int = 0, quality: int = 100,
                         timeline: str | int | None = None) -> Any:
    """Export a still image. With frame_offset (0-based from timeline start) exports that timeline frame;
    without it exports the current viewer frame (Project:ExportCurrentFrameAsStill). Format comes from file_path extension
    (png/jpg/exr/dpx/tif...). max_dimension caps the longer edge in pixels; quality is JPEG 1-100."""
    _ensure_parent(file_path)
    return _call("sw_export_frame", file_path, frame_offset, max_dimension, quality, timeline, timeout=60)


# ============================================================================= MEDIA POOL
@_tool
def resolve_list_media(bin: str = "", include_properties: bool = False, match: str = "") -> Any:
    """List media pool clips: name, bin, file path, uid, duration, fps/type/resolution, color, flags.
    bin limits to a bin path (includes sub-bins); match filters by case-insensitive name/path substring;
    include_properties=True adds every clip property dict and metadata."""
    return _call("sw_list_media", bin, include_properties, match, timeout=45)


@_tool
def resolve_list_bins() -> Any:
    """List all media pool bins (paths, clip counts, subfolder counts, unique ids)."""
    return _call("sw_list_bins", timeout=30)


@_tool
def resolve_browse_folder(folder_path: str = "") -> Any:
    """Browse the filesystem through Resolve's Media Storage. Empty folder_path lists mounted volumes;
    otherwise lists subfolders and files of that absolute folder path."""
    return _call("sw_browse_folder", folder_path, timeout=30)


@_tool
def resolve_import_media(paths: list[str], bin_name: str = "") -> Any:
    """Import media files (absolute paths) into the media pool, optionally into the bin bin_name (created if missing,
    nested 'A/B' allowed). Long lists are sent in batches automatically."""
    return bridge.import_media(paths, bin_name)


@_tool
def resolve_import_folder(folder_path: str, bin_name: str = "", recursive: bool = False, match: str = "") -> Any:
    """Import all media files from a filesystem folder into the media pool (optionally into bin_name).
    recursive=True descends into subfolders. match filters filenames by case-insensitive substring."""
    folder_path = os.path.abspath(os.path.expanduser(folder_path))
    if not os.path.isdir(folder_path):
        raise FileNotFoundError("Folder not found: %s" % folder_path)
    files: list[str] = []
    needle = (match or "").lower()
    if recursive:
        for root, _dirs, names in os.walk(folder_path):
            for nm in sorted(names):
                if os.path.splitext(nm)[1].lower() in MEDIA_EXTS and (not needle or needle in nm.lower()):
                    files.append(os.path.join(root, nm))
    else:
        for nm in sorted(os.listdir(folder_path)):
            full = os.path.join(folder_path, nm)
            if os.path.isfile(full) and os.path.splitext(nm)[1].lower() in MEDIA_EXTS and (not needle or needle in nm.lower()):
                files.append(full)
    if not files:
        return {"ok": False, "error": "No media files found in folder", "folder": folder_path, "extensions": sorted(MEDIA_EXTS)}
    res = bridge.import_media(files, bin_name)
    res["folder"] = folder_path
    res["scanned"] = len(files)
    return res


@_tool
def resolve_create_bin(name: str, parent_path: str = "") -> Any:
    """Create a media pool bin (idempotent: returns created=False if a bin with that name already exists under parent)."""
    return _call("sw_create_bin", name, parent_path, timeout=30)


@_tool
def resolve_delete_bin(path: str) -> Any:
    """Delete a media pool bin by path (e.g. '01_CARDS/old'). Cannot delete the root bin. Deletes its contents too."""
    return _call("sw_delete_bin", path, timeout=30)


@_tool
def resolve_move_clips(clips: list[str], target_bin: str) -> Any:
    """Move media pool clips (queries: filename, path or unique id) into an existing bin (path relative to root)."""
    return _call("sw_move_clips", clips, target_bin, timeout=45)


@_tool
def resolve_delete_clips(clips: list[str]) -> Any:
    """Delete media pool clips by queries (filename, file path or unique id). Clips used on timelines are removed from them too."""
    return _call("sw_delete_clips", clips, timeout=45)


@_tool
def resolve_relink_clips(clips: list[str], folder_path: str) -> Any:
    """Relink media pool clips to media files located in folder_path."""
    return _call("sw_relink_clips", clips, folder_path, timeout=60)


@_tool
def resolve_link_proxy(clip: str, proxy_path: str) -> Any:
    """Link a proxy media file to a media pool clip."""
    return _call("sw_link_proxy", clip, proxy_path, timeout=40)


@_tool
def resolve_link_full_resolution(clip: str, full_path: str) -> Any:
    """Link a full-resolution media file to a media pool clip (that currently uses proxy media)."""
    return _call("sw_link_full_res", clip, full_path, timeout=40)


@_tool
def resolve_unlink_proxy(clip: str) -> Any:
    """Unlink proxy media from a media pool clip."""
    return _call("sw_unlink_proxy", clip, timeout=30)


@_tool
def resolve_replace_clip(clip: str, new_path: str, preserve_subclip: bool = False) -> Any:
    """Replace the underlying media file of a media pool clip with new_path (optionally preserving subclip extents)."""
    return _call("sw_replace_clip", clip, new_path, preserve_subclip, timeout=60)


@_tool
def resolve_get_clip(clip: str, include_properties: bool = True, include_metadata: bool = True,
                     include_markers: bool = True) -> Any:
    """Get one media pool clip in detail (by filename, path or unique id): clip properties, metadata, markers, flags."""
    return _call("sw_get_clip", clip, include_properties, include_metadata, include_markers, timeout=40)


@_tool
def resolve_set_clip_properties(clip: str, properties: dict[str, Any]) -> Any:
    """Set clip properties (Clip Attributes). Values keep their JSON types because Resolve is picky:
    numbers for some keys (e.g. {'Super Scale': 1}, meaning 1=off, 2=2x, 3=3x, 4=4x) and strings for others
    (e.g. {'FPS': '30'}, {'Input Color Space': 'Rec.709'}). Check per-key results in `results`."""
    return _call("sw_set_clip_properties", clip, properties, timeout=40)


@_tool
def resolve_get_clip_metadata(clip: str, metadata_type: str = "") -> Any:
    """Get metadata of a media pool clip (all metadata, or one field when metadata_type is given)."""
    return _call("sw_get_clip_metadata", clip, (metadata_type or None), timeout=30)


@_tool
def resolve_set_clip_metadata(clip: str, metadata: dict[str, Any]) -> Any:
    """Set metadata fields on a media pool clip (e.g. {'Scene': '12', 'Take': '2', 'Notes': '...'})."""
    return _call("sw_set_clip_metadata", clip, metadata, timeout=30)


@_tool
def resolve_clip_appearance(clip: str, color: str | None = None, add_flag: str | None = None,
                            clear_flags: str | None = None) -> Any:
    """Change clip color/flags of a media pool clip. color='' clears color; add_flag e.g. 'Red';
    clear_flags: a color name or 'All'."""
    return _call("sw_clip_appearance", clip, color, add_flag, clear_flags, timeout=30)


@_tool
def resolve_get_clip_markers(clip: str) -> Any:
    """Get markers of a media pool clip (frames are 0-based from clip start)."""
    return _call("sw_get_clip_markers", clip, timeout=30)


@_tool
def resolve_add_clip_marker(clip: str, frame: int, name: str = "", note: str = "", color: str = "Blue", duration: int = 1,
                            custom_data: str = "") -> Any:
    """Add a marker to a media pool clip (frame is 0-based from the clip start)."""
    return _call("sw_add_clip_marker", clip, frame, name, note, color, duration, (custom_data or None), timeout=30)


@_tool
def resolve_delete_clip_marker(clip: str, frame: int | None = None, color: str = "", custom_data: str = "") -> Any:
    """Delete markers of a media pool clip by frame, custom_data, or color ('All' = every marker)."""
    return _call("sw_delete_clip_marker", clip, frame, (color or None), (custom_data or None), timeout=30)


@_tool
def resolve_create_timeline_from_clips(name: str, clips: list[str]) -> Any:
    """Create a new timeline named name containing the given media pool clips in order (queries: name/path/unique id)."""
    return _call("sw_create_timeline_from_clips", name, clips, timeout=60)


# ============================================================================= TIMELINE ITEMS (EDITING)
@_tool
def resolve_get_items(track_type: str | None = None, track_index: int | None = None,
                      timeline: str | int | None = None) -> Any:
    """Get timeline items. With track_type ('video'/'audio'/'subtitle') and 1-based track_index returns items of that track;
    otherwise returns all tracks with their items."""
    return _call("sw_get_items", track_type, track_index, timeline, timeout=45)


@_tool
def resolve_get_item(item_ref: str | dict[str, Any], timeline: str | int | None = None) -> Any:
    """Get one timeline item in full detail: position/source frames, clip color/flags, all properties (transform, crop,
    opacity, composite...), speed, fades, markers, effects, Fusion comps, CDL. item_ref: 'V1:0' (track + 0-based item
    index), unique id (from append/get_timeline), or {'trackType','trackIndex','itemIndex'}."""
    return _call("sw_get_item", item_ref, timeline, timeout=40)


@_tool
def resolve_append_clip(clip: str, track: str = "V1", record_frame: int | None = None, start_frame: int | None = None,
                        end_frame: int | None = None, media_type: int | None = None,
                        timeline: str | int | None = None) -> Any:
    """Append a media pool clip (query: filename, path or unique id) to a timeline track (default current timeline).
    track: 'V1','V2',...,'A1',...; record_frame: timeline position in frames from timeline start (omit to append at end);
    start_frame + end_frame: source sub-range in frames, BOTH required together, end is exclusive (duration =
    end_frame - start_frame; leftover source frames become transition handles); media_type: 1=video only, 2=audio only
    (default from track). Returns appended item records with unique ids."""
    return _call("sw_append_clip", clip, track, record_frame, start_frame, end_frame, media_type, timeline, timeout=60)


@_tool
def resolve_append_clips(clips: list[dict[str, Any]], timeline: str | int | None = None) -> Any:
    """Append several clips in one call. Each spec: {'clip': query, 'track': 'V1', 'record_frame': int (optional),
    'start_frame': int, 'end_frame': int (optional pair; end exclusive, both required together),
    'media_type': 1|2 (optional)}. Returns per-clip items (with unique ids) and per-clip errors; one bad clip does not
    stop the others. Stills ignore start/end and take the project still duration -- trim with resolve_set_item_bounds."""
    return _call("sw_append_clips", clips, timeline, timeout=180)


@_tool
def resolve_delete_items(items: list[str | dict[str, Any]], ripple: bool = True,
                         timeline: str | int | None = None) -> Any:
    """Delete timeline items (list of item refs such as 'V1:0' or unique ids). ripple=True closes the gap."""
    return _call("sw_delete_items", items, ripple, timeline, timeout=60)


@_tool
def resolve_move_item(item_ref: str | dict[str, Any], start_frame: int | None = None, track: str | None = None,
                      move_linked: bool = True, timeline: str | int | None = None) -> Any:
    """Move a timeline item to an absolute timeline start_frame and/or another track ('V2','A1',...).
    move_linked=True moves linked audio/video items as well. Fails if the item cannot reach the destination."""
    return _call("sw_move_item", item_ref, track, start_frame, move_linked, timeline, timeout=40)


@_tool
def resolve_set_item_bounds(item_ref: str | dict[str, Any], start_frame: int | None = None, end_frame: int | None = None,
                            update_linked: bool = True, timeline: str | int | None = None) -> Any:
    """Trim or extend a timeline item by setting its start and/or end to absolute timeline frames (end exclusive,
    as in GetEnd). Extending over neighbours overwrites them."""
    return _call("sw_set_item_bounds", item_ref, start_frame, end_frame, update_linked, timeline, timeout=40)


@_tool
def resolve_set_item_offsets(item_ref: str | dict[str, Any], left_offset: int | None = None,
                             right_offset: int | None = None, update_linked: bool = True,
                             timeline: str | int | None = None) -> Any:
    """Set the clip's media offsets inside its source file (Resolve TimelineItem:SetLeftOffset/SetRightOffset).
    left_offset = source frame at the clip start (frames cut from the media head); right_offset = frames cut from
    the media tail (source_end = media_duration - right_offset). Setting an offset to 0 extends that edge to the full
    source (which can overlap/extend over neighbours); increasing it trims the clip. Read current values from
    resolve_get_item's left_offset / right_offset / source_start / source_end."""
    return _call("sw_set_item_offsets", item_ref, left_offset, right_offset, update_linked, timeline, timeout=40)


@_tool
def resolve_set_item_properties(item_ref: str | dict[str, Any], properties: dict[str, Any],
                                timeline: str | int | None = None) -> Any:
    """Set timeline item properties (all-or-nothing). Keys: TransformEnabled, Pan, Tilt, ZoomX, ZoomY, ZoomGang,
    RotationAngle, AnchorPointX/Y, Pitch, Yaw, FlipX/Y, CroppingEnabled, CropLeft/Right/Top/Bottom, CropSoftness,
    CropRetain, DynamicZoomEnabled, CompositeEnabled, CompositeMode (int), Opacity (0-100), RetimeAndScalingEnabled,
    RetimeProcess, MotionEstimation, Scaling, ResizeFilter, AudioVolumeEnabled, AudioVolume (dB), AudioPanEnabled,
    AudioPan, AudioFade... See Resolve scripting README TimelineItemProperties."""
    return _call("sw_set_item_properties", item_ref, properties, timeline, timeout=40)


@_tool
def resolve_set_item_speed(item_ref: str | dict[str, Any], percentage: float, pitch_correction: bool | None = None,
                           ripple_timeline: bool | None = None, stretch_keyframes: bool | None = None,
                           timeline: str | int | None = None) -> Any:
    """Change clip speed. percentage: 100 = normal, 200 = 2x, 50 = 0.5x, 0 = freeze frame. Optional pitch correction,
    ripple timeline and stretch keyframes to fit."""
    return _call("sw_set_item_speed", item_ref, percentage, pitch_correction, ripple_timeline, stretch_keyframes, timeline, timeout=40)


@_tool
def resolve_set_item_fades(item_ref: str | dict[str, Any], fade_in: int | None = None, fade_out: int | None = None,
                           timeline: str | int | None = None) -> Any:
    """Set fade in / fade out durations in frames for a video or audio timeline item."""
    return _call("sw_set_item_fades", item_ref, fade_in, fade_out, timeline, timeout=30)


@_tool
def resolve_set_item_enabled(item_ref: str | dict[str, Any], enabled: bool = True,
                             timeline: str | int | None = None) -> Any:
    """Enable or disable a timeline item (like the clip on/off toggle)."""
    return _call("sw_set_item_enabled", item_ref, enabled, timeline, timeout=30)


@_tool
def resolve_set_item_name(item_ref: str | dict[str, Any], name: str, timeline: str | int | None = None) -> Any:
    """Rename a timeline item (generators, titles, Fusion comps, compound clips...)."""
    return _call("sw_set_item_name", item_ref, name, timeline, timeout=30)


@_tool
def resolve_item_appearance(item_ref: str | dict[str, Any], color: str | None = None, add_flag: str | None = None,
                            clear_flags: str | None = None, timeline: str | int | None = None) -> Any:
    """Change clip color/flags on a timeline item. color='' clears color; add_flag e.g. 'Red'; clear_flags color or 'All'."""
    return _call("sw_item_appearance", item_ref, color, add_flag, clear_flags, timeline, timeout=30)


@_tool
def resolve_get_item_markers(item_ref: str | dict[str, Any], timeline: str | int | None = None) -> Any:
    """Get markers of a timeline item (frames are clip-relative, 0 = first frame of the item)."""
    return _call("sw_get_item_markers", item_ref, timeline, timeout=30)


@_tool
def resolve_add_item_marker(item_ref: str | dict[str, Any], frame: int, name: str = "", note: str = "",
                            color: str = "Blue", duration: int = 1, custom_data: str = "",
                            timeline: str | int | None = None) -> Any:
    """Add a marker to a timeline item (frame is clip-relative, 0 = first frame of the item)."""
    return _call("sw_add_item_marker", item_ref, frame, name, note, color, duration, (custom_data or None), timeline, timeout=30)


@_tool
def resolve_delete_item_markers(item_ref: str | dict[str, Any], frame: int | None = None, color: str = "",
                                custom_data: str = "", timeline: str | int | None = None) -> Any:
    """Delete timeline item markers by clip-relative frame, custom_data, or color ('All' = every marker)."""
    return _call("sw_delete_item_markers", item_ref, frame, (color or None), (custom_data or None), timeline, timeout=30)


@_tool
def resolve_copy_grade(source_item: str | dict[str, Any], target_items: list[str | dict[str, Any]],
                       timeline: str | int | None = None) -> Any:
    """Copy the color grade of source_item onto all target timeline items (all grades/layers)."""
    return _call("sw_copy_grade", source_item, target_items, timeline, timeout=60)


@_tool
def resolve_add_transition(item_ref: str | dict[str, Any], transition_type: str = "Cross Dissolve",
                           category: str = "simple", position: str = "end", alignment: str = "center",
                           duration: int | None = None, timeline: str | int | None = None) -> Any:
    """Add a transition to the start or end edge of a timeline item. transition_type e.g. 'Cross Dissolve';
    category: simple, fusion, ofx or audio; position: start or end; alignment: left, center or right;
    duration in frames (omit for automatic). The item needs media handles at that edge (trim the clip with
    start_frame/end_frame when appending, or leave it untrimmed only on the side where handles exist) -- Resolve
    returns no transition if there is no spare media to overlap, in which case this tool returns an error."""
    return _call("sw_add_transition", item_ref, transition_type, category, position, alignment, duration, timeline, timeout=40)


@_tool
def resolve_add_fusion_comp(item_ref: str | dict[str, Any], timeline: str | int | None = None) -> Any:
    """Add a new Fusion composition to a timeline item. Returns the item's Fusion comp names/count."""
    return _call("sw_add_fusion_comp", item_ref, timeline, timeout=45)


@_tool
def resolve_import_fusion_comp(item_ref: str | dict[str, Any], file_path: str,
                               timeline: str | int | None = None) -> Any:
    """Import a Fusion composition file (.comp) into a timeline item as a new composition."""
    return _call("sw_import_fusion_comp", item_ref, file_path, timeline, timeout=60)


@_tool
def resolve_export_fusion_comp(item_ref: str | dict[str, Any], file_path: str, comp_index: int = 1,
                               timeline: str | int | None = None) -> Any:
    """Export a Fusion composition of a timeline item by 1-based comp_index to a .comp file."""
    _ensure_parent(file_path)
    return _call("sw_export_fusion_comp", item_ref, file_path, comp_index, timeline, timeout=60)


@_tool
def resolve_delete_fusion_comp(item_ref: str | dict[str, Any], comp_name: str,
                               timeline: str | int | None = None) -> Any:
    """Delete a Fusion composition by name from a timeline item. Loads it first, then deletes (Resolve keeps at least
    one composition on an item; deleting the only remaining one is rejected)."""
    return _call("sw_delete_fusion_comp", item_ref, comp_name, timeline, timeout=30)


@_tool
def resolve_add_item_effect(item_ref: str | dict[str, Any], category: str, effect_id: str,
                            timeline: str | int | None = None) -> Any:
    """Apply an effect to a timeline item. category: fusion, ofx or audio; effect_id from resolve_get_effects."""
    return _call("sw_add_item_effect", item_ref, category, effect_id, timeline, timeout=40)


@_tool
def resolve_create_compound_clip(items: list[str | dict[str, Any]], name: str = "",
                                 timeline: str | int | None = None) -> Any:
    """Create a compound clip from a list of timeline item references (optionally named). Returns the new item."""
    return _call("sw_create_compound_clip", items, (name or None), timeline, timeout=60)


# ============================================================================= COLOR / NODE GRAPH
@_tool
def resolve_get_node_graph(item_ref: str | dict[str, Any] | None = None, layer: int | None = None,
                           timeline: str | int | None = None) -> Any:
    """Inspect a Color-page node graph: for a clip (item_ref) or the timeline itself (item_ref=None).
    Returns nodes (1-based index) with label, LUT path, color, enabled, cache_mode and used tools."""
    return _call("sw_get_node_graph", item_ref, layer, timeline, timeout=40)


@_tool
def resolve_set_lut(item_ref: str | dict[str, Any], node_index: int, lut_path: str, layer: int | None = None,
                    timeline: str | int | None = None) -> Any:
    """Set a LUT file on a clip's color node (1-based node_index as shown by resolve_get_node_graph).
    lut_path may be any .cube/.3dl/.look file: if it is outside Resolve's LUT folder it is copied to
    ProgramData\\Blackmagic Design\\DaVinci Resolve\\Support\\LUT\\ResolveMCP and picked up via RefreshLUTList
    (Resolve only accepts LUTs located inside its LUT folders)."""
    lut_ref, info = _prepare_lut_path(lut_path)
    res = _call("sw_set_lut", item_ref, node_index, lut_ref, layer, timeline, timeout=40)
    if isinstance(res, dict):
        res.update(info)
        res["requested_lut"] = lut_path
        if not res.get("ok") and "error" not in res:
            res["error"] = res.get("note") or ("SetLUT failed for node %s (is node_index in range?)" % node_index)
    return res


@_tool
def resolve_set_node(item_ref: str | dict[str, Any], node_index: int, label: str | None = None,
                     color: str | None = None, enabled: bool | None = None, cache_mode: int | None = None,
                     layer: int | None = None, timeline: str | int | None = None) -> Any:
    """Update a color node: label, color, enabled (bypass) and/or cache_mode (0 auto, 1 disabled, 2 enabled). 1-based index."""
    return _call("sw_set_node", item_ref, node_index, label, color, enabled, cache_mode, layer, timeline, timeout=40)


@_tool
def resolve_get_cdl(item_ref: str | dict[str, Any], node_index: int = 1,
                    timeline: str | int | None = None) -> Any:
    """Get the ASC CDL of a clip's color node (NodeIndex, Slope, Offset, Power, Saturation)."""
    return _call("sw_get_cdl", item_ref, node_index, timeline, timeout=30)


@_tool
def resolve_set_cdl(item_ref: str | dict[str, Any], cdl: dict[str, Any],
                    timeline: str | int | None = None) -> Any:
    """Set ASC CDL on a clip's color node. cdl: {'NodeIndex': 1, 'Slope': '1.0 1.0 1.0', 'Offset': '0 0 0',
    'Power': '1 1 1', 'Saturation': 1.0} (lists of 3 numbers are accepted for Slope/Offset/Power)."""
    return _call("sw_set_cdl", item_ref, cdl, timeline, timeout=30)


@_tool
def resolve_apply_grade_drx(item_ref: str | dict[str, Any], file_path: str, grade_mode: int = 0,
                            all_layers: bool = False, layer: int | None = None,
                            timeline: str | int | None = None) -> Any:
    """Apply a .drx still export (grade) to a clip's node graph. grade_mode: 0 no keyframes, 1 source timecode aligned,
    2 start frames aligned. Replaces the existing grade."""
    return _call("sw_apply_grade_drx", item_ref, file_path, grade_mode, all_layers, layer, timeline, timeout=60)


@_tool
def resolve_reset_grades(item_ref: str | dict[str, Any], layer: int | None = None,
                         timeline: str | int | None = None) -> Any:
    """Reset all grades (and node labels) on a clip's node graph."""
    return _call("sw_reset_grades", item_ref, layer, timeline, timeout=40)


@_tool
def resolve_export_lut(item_ref: str | dict[str, Any], file_path: str, lut_type: str = "33",
                       timeline: str | int | None = None) -> Any:
    """Export the clip's grade as a LUT. lut_type: '17', '33', '65' (cube size) or 'panasonic' (.vlt)."""
    _ensure_parent(file_path)
    return _call("sw_export_item_lut", item_ref, file_path, lut_type, None, timeline, timeout=60)


# ============================================================================= RENDER (DELIVER)
@_tool
def resolve_render_get_config() -> Any:
    """Get the Deliver-page configuration: current format/codec/mode, available video/audio formats, codecs and
    resolutions for the current format, render presets, quick-export presets, project fps/resolution, rendering flag."""
    return _call("sw_render_get_config", timeout=40)


@_tool
def resolve_render_set_format(format: str, codec: str = "") -> Any:
    """Select render format and codec, e.g. format='mp4', codec='H264'; format='mov', codec='ProRes422HQ';
    format can be a file extension ('mp4','mov') or a format name ('QuickTime','MP4'). codec accepts display names too."""
    return _call("sw_render_set_format", format, (codec or None), timeout=30)


@_tool
def resolve_render_set_mode(mode: int | str) -> Any:
    """Set render mode: 0 / 'individual' = Individual clips, 1 / 'single' = Single clip."""
    return _call("sw_render_set_mode", mode, timeout=30)


@_tool
def resolve_render_codecs(format: str) -> Any:
    """List available render codecs for a format (e.g. format='mp4' or 'mov'): display name -> codec id."""
    return _call("sw_render_codecs", format, timeout=30)


@_tool
def resolve_render_resolutions(format: str | None = None, codec: str | None = None) -> Any:
    """List render resolutions available for a format/codec (defaults to current selection)."""
    return _call("sw_render_resolutions", format, codec, timeout=30)


@_tool
def resolve_render_load_preset(name: str) -> Any:
    """Load a saved render preset by name (see presets list in resolve_render_get_config), e.g. 'H.264 Master'."""
    return _call("sw_render_load_preset", name, timeout=30)


@_tool
def resolve_render_save_preset(name: str) -> Any:
    """Save the current Deliver settings as a new render preset with the given name."""
    return _call("sw_render_save_preset", name, timeout=30)


def _clean_render_extra(settings: dict[str, Any] | None) -> dict[str, Any] | None:
    if not settings:
        return None
    out = {}
    for k, v in settings.items():
        if isinstance(v, bool):
            out[str(k)] = v
        elif isinstance(v, (int, float, str)):
            out[str(k)] = v
    return out or None


@_tool
def resolve_render_start(target_dir: str, filename: str = "export", format: str = "mp4", codec: str = "H264",
                         mark_in: int | None = None, mark_out: int | None = None,
                         settings: dict[str, Any] | None = None) -> Any:
    """Queue a render job for the CURRENT timeline and start rendering it. target_dir is created if missing;
    filename is the output name without extension; format/codec e.g. 'mp4'/'H264', 'mov'/'ProRes422HQ';
    mark_in/mark_out render only that inclusive timeline-frame range (both required together);
    settings: extra RenderSettings overrides, e.g. {'VideoQuality': 18000, 'ExportAudio': False, 'EncodingProfile': 'High',
    'ExportAlpha': True, 'ColorSpaceTag': 'Rec.709'}. Poll resolve_render_jobs() for progress."""
    target_dir = os.path.abspath(os.path.expanduser(target_dir))
    os.makedirs(target_dir, exist_ok=True)
    return _call("sw_render_start", target_dir, filename, format, codec, mark_in, mark_out,
                 _clean_render_extra(settings), timeout=120)


@_tool
def resolve_render_queue(target_dir: str, filename: str = "export", format: str = "mp4", codec: str = "H264",
                         mark_in: int | None = None, mark_out: int | None = None,
                         settings: dict[str, Any] | None = None) -> Any:
    """Add a render job to the Deliver queue WITHOUT starting it (same options as resolve_render_start)."""
    target_dir = os.path.abspath(os.path.expanduser(target_dir))
    os.makedirs(target_dir, exist_ok=True)
    return _call("sw_render_queue", target_dir, filename, format, codec, mark_in, mark_out,
                 _clean_render_extra(settings), timeout=120)


@_tool
def resolve_render_jobs() -> Any:
    """List render jobs in the queue (JobId, name, timeline, target dir, format, etc.) merged with their live status
    (JobStatus, CompletionPercentage, TimeTakenToRenderInMs, EstimatedTimeRemainingInMs, Error) and rendering flag."""
    return _call("sw_render_jobs", timeout=40)


@_tool
def resolve_render_stop() -> Any:
    """Stop the current render process."""
    return _call("sw_render_stop", timeout=40)


@_tool
def resolve_render_delete_job(job_id: str) -> Any:
    """Delete one render job from the queue by its JobId."""
    return _call("sw_render_delete_job", job_id, timeout=30)


@_tool
def resolve_render_clear_jobs() -> Any:
    """Delete ALL render jobs from the Deliver queue."""
    return _call("sw_render_clear_jobs", timeout=30)


# ============================================================================= GALLERY
@_tool
def resolve_gallery_info() -> Any:
    """List gallery still albums and power grade albums (index, name, still count) and the current still album."""
    return _call("sw_gallery_info", timeout=30)


@_tool
def resolve_gallery_grab_still(timeline: str | int | None = None) -> Any:
    """Grab a still from the clip under the playhead on the timeline (default: current) into the current gallery album.
    Briefly switches Resolve to the Color page (GrabStill needs it) and restores the previous page afterwards."""
    return _call("sw_gallery_grab_still", timeline, timeout=40)


@_tool
def resolve_gallery_export_album(album_index: int = 0, folder_path: str = "", prefix: str = "still",
                                 format: str = "png", power_grade: bool = False) -> Any:
    """Export all stills of a gallery album (0-based album_index from resolve_gallery_info) to folder_path as images."""
    if not folder_path:
        raise ValueError("folder_path is required")
    folder_path = os.path.abspath(os.path.expanduser(folder_path))
    os.makedirs(folder_path, exist_ok=True)
    return _call("sw_gallery_export_album", album_index, power_grade, folder_path, prefix, format, timeout=120)


# ============================================================================= PLAN-BASED BUILDERS / STATE
@_tool
def resolve_state() -> Any:
    """Get current project, settings, timelines list, tracks and all clips of the current timeline (compact summary)."""
    return _call("sw_state", timeout=60)


@_tool
def resolve_build_draft(plan_path: str = DEFAULT_PLAN, timeline_name: str | None = None) -> Any:
    """Build a full draft as a NEW project from a JSON edit plan (default: ../edit_project/edit_plan.json
    relative to this folder). Plan format: {project_name, fps, width, height, timeline_name, video_tracks,
    audio_tracks, bins:[{name, files:[path...]}], clips:[{file, track, record_frame, start_frame?, end_frame?,
    media_type?, label?}], markers:[{frame, name, note?, color?, duration?}]}. Creates a timestamped project,
    then assembles the timeline inside it."""
    with open(plan_path, "r", encoding="utf-8") as f:
        plan = json.load(f)
    base = plan.get("project_name") or "ResolveAutoEdit"
    pname = base + "_" + time.strftime("%m%d-%H%M%S")
    created = bridge.create_project(
        pname,
        int(plan.get("fps") or 60),
        int(plan.get("width") or 1920),
        int(plan.get("height") or 1080),
    )
    res = bridge.build_plan(plan, mode="current", timeline_name=timeline_name)
    if isinstance(res, dict):
        res["created"] = created
    return res


@_tool
def resolve_build_plan_in_current(plan_path: str = DEFAULT_PLAN, timeline_name: str | None = None) -> Any:
    """Build a new timeline inside the CURRENT project from a JSON edit plan (default: ../edit_project/edit_plan.json).
    See resolve_build_draft for the plan format; a timestamp suffix is appended to the timeline name."""
    with open(plan_path, "r", encoding="utf-8") as f:
        plan = json.load(f)
    return bridge.build_plan(plan, mode="current", timeline_name=timeline_name)


def tool_map() -> dict[str, Any]:
    return {getattr(fn, "__tool_name__", fn.__name__): fn for fn in TOOLS}


def tool_names() -> list[str]:
    return [getattr(fn, "__tool_name__", fn.__name__) for fn in TOOLS]
