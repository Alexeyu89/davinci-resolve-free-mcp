# -*- coding: utf-8 -*-
"""
DaVinci Resolve bridge (free Resolve 21, Windows) -- zero-touch for focus / cursor / input.

Free DaVinci Resolve has no external scripting API (that is a Studio feature), but its built-in
Lua Console (Workspace > Console, F6) exposes the full internal scripting API. This bridge drives
that Console through Windows UI Automation without EVER activating its window or changing the
foreground window:

  * Input : IUIAutomation ValuePattern on the Console input Edit (text is verified by reading it
            back), then PostMessage(WM_KEYDOWN/WM_KEYUP Enter). The Console window keeps
            WS_EX_NOACTIVATE, so setting text does NOT change the foreground window, the cursor is
            not moved, no keyboard/mouse input is synthesized and the clipboard is not used.
  * Output: reads the Console output Edit via IUIAutomation ValuePattern (GetValue); Lua reports
            results by raising an error "RESOLVE_MCP_OUT|<id>|<ok>|<hex-json>", which appears in the
            Console output. `error(msg, 0)` keeps it one line, hex keeps binary/newlines out.
  * Project switching (CreateProject / LoadProject / CloseProject) runs in the SAME background,
            non-activating way -- verified on Resolve 21.2.2.9 free (even with a fullscreen game in
            the foreground the active window never changes). The `background` parameter is kept
            for backwards compatibility only and is ignored.
  * Stealth: by default the Console window is made fully transparent (WS_EX_LAYERED, alpha 0) and
            moved off the virtual screen (-30000,-30000) while staying technically open, so the user
            never sees it. The bridge itself never opens the Console; if it is closed the tool
            raises an error asking to press F6 once (opt-in F6 auto-open is skipped while a
            fullscreen window is in front or the user typed/clicked in the last 1.5 s).
  * Cross-process mutex ("Local\\ResolveMCP_ConsoleBridge") serializes Console access between
    several bridge processes (MCP server, HTTP API, CLI) on the same desktop session.

The Lua library lives in ./lua/*.lua (split into `--@section` chunks), is loaded once per Resolve
session through `loadstring`, and cached in the global SW_LIB_VERSION. After a Resolve restart the
bridge detects the missing library / stale Console handle and reloads automatically.

Requires: Resolve open with Workspace > Console (F6) open in Lua mode (it may be minimized; the
first tool call hides it).
"""
from __future__ import annotations

import contextlib
import ctypes
import hashlib
import json
import math
import os
import re
import sys
import threading
import time
import uuid
from ctypes import wintypes

try:
    from pywinauto import Desktop, keyboard  # noqa: F401
    _PYWINAUTO_IMPORT_ERROR = None
except Exception as _e:  # pragma: no cover
    Desktop = None
    keyboard = None
    _PYWINAUTO_IMPORT_ERROR = _e

HERE = os.path.dirname(os.path.abspath(__file__))
LUA_DIR = os.path.join(HERE, "lua")
LIB_FORMAT = "resolve-mcp-rpc-v2"
OUTPUT_TAG = "RESOLVE_MCP_OUT"
MUTEX_NAME = "Local\\ResolveMCP_ConsoleBridge"

# If the Console window is closed, background tools do NOT open it themselves (that would focus the
# Resolve main window and send F6). They raise a clear error asking to open Workspace > Console once.
# Set RESOLVE_MCP_AUTO_OPEN_CONSOLE=1 to restore the old auto-open behavior.
AUTO_OPEN_CONSOLE = os.environ.get("RESOLVE_MCP_AUTO_OPEN_CONSOLE", "").strip().lower() in ("1", "true", "yes", "on")

# Stealth mode (ON by default): the Console window is moved off the virtual screen and made fully
# transparent (WS_EX_LAYERED, alpha 0) while staying technically open/restored. UI Automation,
# PostMessage and foreground activation for project switching keep working, but the user never sees
# the Console -- not even during project create/load. Disable with RESOLVE_MCP_STEALTH=0.
STEALTH = os.environ.get("RESOLVE_MCP_STEALTH", "1").strip().lower() not in ("0", "false", "no", "off")
HIDDEN_POS = -30000
STATE_FILE = os.path.join(HERE, "console_state.json")

WS_EX_LAYERED = 0x00080000
LWA_ALPHA = 0x00000002
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

MAX_DIRECT_CODE = 2600       # max Lua code chars sent as a single Console line
MAX_CHUNK = 8000             # max chars per grouped library chunk (a single section may exceed it)
MAX_SOURCE_CHUNK = 2400      # max chars per string chunk when streaming long Lua source

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
VK_RETURN = 0x0D
SW_RESTORE = 9
SW_MINIMIZE = 6
WAIT_OBJECT_0 = 0x00000000
WAIT_ABANDONED = 0x00000080
INFINITE = 0xFFFFFFFF

user32.GetWindowLongPtrW.restype = ctypes.c_void_p
user32.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
user32.SetWindowLongPtrW.restype = ctypes.c_void_p
user32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
user32.PostMessageW.argtypes = [ctypes.c_void_p, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.GetForegroundWindow.restype = ctypes.c_void_p
user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.IsWindow.argtypes = [ctypes.c_void_p]
user32.IsWindow.restype = wintypes.BOOL
user32.IsIconic.argtypes = [ctypes.c_void_p]
user32.IsIconic.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.GetWindowTextW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.AttachThreadInput.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [ctypes.c_void_p]
user32.BringWindowToTop.restype = wintypes.BOOL
user32.SetActiveWindow.argtypes = [ctypes.c_void_p]
user32.SetActiveWindow.restype = ctypes.c_void_p
user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_void_p]
user32.keybd_event.restype = None
VK_MENU = 0x12
KEYEVENTF_KEYUP = 0x0002


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.UINT),
        ("flags", wintypes.UINT),
        ("showCmd", wintypes.UINT),
        ("ptMinPosition", wintypes.POINT),
        ("ptMaxPosition", wintypes.POINT),
        ("rcNormalPosition", wintypes.RECT),
    ]


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


user32.GetLastInputInfo.argtypes = [ctypes.POINTER(LASTINPUTINFO)]
user32.GetLastInputInfo.restype = wintypes.BOOL
user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.SetWindowPos.restype = wintypes.BOOL
user32.SetLayeredWindowAttributes.argtypes = [ctypes.c_void_p, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD]
user32.SetLayeredWindowAttributes.restype = wintypes.BOOL
user32.GetLayeredWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.COLORREF), ctypes.POINTER(wintypes.BYTE), ctypes.POINTER(wintypes.DWORD)]
user32.GetLayeredWindowAttributes.restype = wintypes.BOOL
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetWindowPlacement.argtypes = [ctypes.c_void_p, ctypes.POINTER(WINDOWPLACEMENT)]
user32.GetWindowPlacement.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
user32.IsWindowVisible.restype = wintypes.BOOL

kernel32.GetCurrentThreadId.restype = wintypes.DWORD
kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetTickCount.restype = wintypes.DWORD
kernel32.GetTickCount.argtypes = []

kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD
kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
kernel32.ReleaseMutex.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

COMPILE_ERROR_RE = re.compile(
    r"unexpected symbol near|expected near|near '<eof>'|unfinished string|"
    r"malformed number|invalid escape sequence|hexadecimal digit expected|"
    r"unexpected symbol|syntax error",
    re.IGNORECASE,
)


class BridgeError(RuntimeError):
    """Any error from the Console bridge or from Lua code executed in Resolve."""


class ConsoleNotFoundError(BridgeError):
    """The Resolve Console window could not be found."""


class CommandTimeoutError(BridgeError):
    """Resolve Console did not answer in time."""


class CompileError(BridgeError):
    """Lua source failed to compile."""


def lua_quote(s: str) -> str:
    """Quote a Python string as a Lua 5.1 string literal (UTF-8 chars kept as-is)."""
    s = str(s)
    out = ['"']
    for ch in s:
        o = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif o < 32 or o == 127:
            out.append("\\%03d" % o)
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def to_lua(obj) -> str:
    """Convert Python objects to a Lua 5.1 table/primitive expression."""
    if obj is None:
        return "nil"
    if obj is True:
        return "true"
    if obj is False:
        return "false"
    if isinstance(obj, (int, float)):
        if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)):
            return "nil"
        return repr(obj)
    if isinstance(obj, str):
        return lua_quote(obj)
    if isinstance(obj, (list, tuple)):
        return "{" + ",".join(to_lua(x) for x in obj) + "}"
    if isinstance(obj, dict):
        parts = []
        for k, v in obj.items():
            key = k if isinstance(k, (int, float)) else lua_quote(str(k))
            parts.append("[%s]=%s" % (key, to_lua(v)))
        return "{" + ",".join(parts) + "}"
    raise TypeError("Unsupported type for to_lua: %r" % type(obj))


def lua_string(s: str) -> str:
    return lua_quote(s)


# ----------------------------------------------------------------------------- Lua library loading
def _read_lib_sections(lua_dir: str = LUA_DIR):
    """Read lua/*.lua and split them into `--@section` chunks. Returns [(label, source), ...]."""
    if not os.path.isdir(lua_dir):
        raise BridgeError("Lua library directory not found: %s" % lua_dir)
    files = sorted(f for f in os.listdir(lua_dir) if f.endswith(".lua"))
    if not files:
        raise BridgeError("No Lua library files (*.lua) found in %s" % lua_dir)
    sections = []
    for fn in files:
        with open(os.path.join(lua_dir, fn), "r", encoding="utf-8") as f:
            txt = f.read()
        label = fn
        cur = []

        def flush():
            if cur:
                src = "\n".join(cur).strip()
                if src:
                    sections.append((label, src))
                cur.clear()

        for line in txt.splitlines():
            if line.startswith("--@"):
                flush()
                label = "%s:%s" % (fn, line[3:].strip())
            else:
                cur.append(line)
        flush()
    return sections


def _build_lib_chunks(sections, max_chars: int = MAX_CHUNK):
    """Group whole sections into loadable chunks. A single section is never split across chunks
    (splitting Lua code generically is unsafe); an oversized section becomes its own chunk."""
    chunks = []
    cur_parts, cur_labels, cur_len = [], [], 0
    for label, src in sections:
        add = len(src) + 1
        if cur_parts and cur_len + add > max_chars:
            chunks.append((cur_labels[:], "\n".join(cur_parts)))
            cur_parts, cur_labels, cur_len = [], [], 0
        cur_parts.append(src)
        cur_labels.append(label)
        cur_len += add
    if cur_parts:
        chunks.append((cur_labels[:], "\n".join(cur_parts)))
    return chunks


_LIB_CACHE = {"mtime": None, "sections": None, "version": None, "chunks": None}


def get_library_bundle(lua_dir: str = LUA_DIR):
    """Returns (version, chunks). Cached by directory mtime/content hash."""
    files = sorted(f for f in os.listdir(lua_dir) if f.endswith(".lua"))
    digest = hashlib.md5()
    stamp = []
    for fn in files:
        p = os.path.join(lua_dir, fn)
        st = os.stat(p)
        stamp.append((fn, st.st_mtime_ns, st.st_size))
        with open(p, "rb") as f:
            digest.update(f.read())
    if _LIB_CACHE["mtime"] == stamp and _LIB_CACHE["chunks"] is not None:
        return _LIB_CACHE["version"], _LIB_CACHE["chunks"]
    sections = _read_lib_sections(lua_dir)
    version = hashlib.md5((LIB_FORMAT + "|" + "|".join(lbl + "\x1e" + src for lbl, src in sections)).encode("utf-8")).hexdigest()[:16]
    chunks = _build_lib_chunks(sections)
    _LIB_CACHE.update({"mtime": stamp, "sections": sections, "version": version, "chunks": chunks})
    return version, chunks


def _hex_decode(s: str) -> str:
    try:
        return bytes.fromhex(s).decode("utf-8", errors="replace")
    except Exception:
        return ""


def _window_text(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    try:
        user32.GetWindowTextW(hwnd, buf, 256)
        return buf.value
    except Exception:
        return ""


def _force_foreground(hwnd) -> bool:
    """Best-effort restore of the foreground window to `hwnd` (used after an active-mode project switch).
    Tries AttachThreadInput to the current foreground thread first, then a synthetic Alt tap, because plain
    SetForegroundWindow is refused by Windows when the caller did not receive the last input event."""
    if not hwnd:
        return False
    try:
        if user32.GetForegroundWindow() == hwnd:
            return True
        fg = user32.GetForegroundWindow()
        cur_tid = kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        tgt_tid = user32.GetWindowThreadProcessId(hwnd, None)
        attached = []
        if fg_tid and fg_tid != cur_tid:
            if user32.AttachThreadInput(fg_tid, cur_tid, True):
                attached.append(fg_tid)
        if tgt_tid and tgt_tid != cur_tid and tgt_tid not in attached:
            if user32.AttachThreadInput(tgt_tid, cur_tid, True):
                attached.append(tgt_tid)
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            user32.SetActiveWindow(hwnd)
        finally:
            for tid in attached:
                user32.AttachThreadInput(tid, cur_tid, False)
        if user32.GetForegroundWindow() == hwnd:
            return True
        # Fallback: a synthetic Alt tap unlocks SetForegroundWindow for this process.
        user32.keybd_event(VK_MENU, 0, 0, 0)
        user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.02)
        user32.SetForegroundWindow(hwnd)
        return user32.GetForegroundWindow() == hwnd
    except Exception:
        return False


# ----------------------------------------------------------------------------- Bridge
class ResolveBridge:
    def __init__(self, lua_dir: str = LUA_DIR):
        self.lua_dir = lua_dir
        self._proc_lock = threading.RLock()     # serializes bootstrap + one call within this process
        self._transport_lock = threading.Lock()  # protects send/wait critical section
        self.console_handle = None
        self.console_rect = None
        self._edit_in = None
        self._edit_out = None
        self.lib_loaded = None
        self._lib_version, self._chunks = get_library_bundle(lua_dir)

    # ---------------- console discovery / activation ----------------
    def _require_pywinauto(self):
        if Desktop is None:
            raise BridgeError(
                "pywinauto is not installed for this Python (%s). Install it with: python -m pip install pywinauto pillow mcp"
                % _PYWINAUTO_IMPORT_ERROR
            )

    def _valid_console_handle(self, h):
        if not h:
            return False
        try:
            if not user32.IsWindow(h):
                return False
            if _window_text(h) != "Resolve":
                return False
            return True
        except Exception:
            return False

    def find_console(self, refresh=True):
        self._require_pywinauto()
        if not refresh and self._valid_console_handle(self.console_handle):
            try:
                w = Desktop(backend="win32").window(handle=self.console_handle)
                if w.is_visible():
                    r = w.rectangle()
                    self.console_rect = (r.left, r.top, r.right, r.bottom)
                    return self.console_handle
            except Exception:
                pass
        best = None
        try:
            for w in Desktop(backend="win32").windows():
                try:
                    if not w.is_visible():
                        continue
                    if w.window_text() != "Resolve":
                        continue
                    cls = w.class_name() or ""
                    if "Qt" not in cls:
                        continue
                    r = w.rectangle()
                    width, height = r.right - r.left, r.bottom - r.top
                    if user32.IsIconic(w.handle) or (420 < width < 1400 and 250 < height < 1000):
                        rect = (r.left, r.top, r.right, r.bottom)
                        if user32.IsIconic(w.handle) and self.console_rect:
                            rect = self.console_rect
                        best = (w.handle, rect)
                        break
                except Exception:
                    continue
        except Exception:
            pass
        if best:
            if best[0] != self.console_handle:
                self._edit_in = None
                self._edit_out = None
                self.lib_loaded = None
            self.console_handle, self.console_rect = best
            return best[0]
        self.console_handle = None
        self._edit_in = None
        self._edit_out = None
        return None

    def open_console_if_needed(self, allow_auto_open=None):
        if allow_auto_open is None:
            allow_auto_open = AUTO_OPEN_CONSOLE
        if self._valid_console_handle(self.console_handle):
            # Validate it is still our Resolve Console window (visible or iconic).
            try:
                w = Desktop(backend="win32").window(handle=self.console_handle)
                if w.is_visible():
                    r = w.rectangle()
                    self.console_rect = (r.left, r.top, r.right, r.bottom)
                    self._stealth_apply(self.console_handle)
                    return self.console_handle
            except Exception:
                pass
        if self.find_console(refresh=True):
            self._stealth_apply(self.console_handle)
            return self.console_handle
        if not allow_auto_open:
            raise ConsoleNotFoundError(
                "Resolve Console window not found. Open DaVinci Resolve, press F6 (Workspace > Console) once, "
                "make sure the Console is in Lua mode and leave it open (you can minimize it). The bridge does not "
                "open the Console automatically so it never steals focus; set RESOLVE_MCP_AUTO_OPEN_CONSOLE=1 if you "
                "want it to press F6 itself (it will still skip that while a fullscreen app is in front or you are "
                "actively using the computer)."
            )
        if self._user_is_busy():
            # Opt-in auto-open is also zero-interference: never take focus from a fullscreen game/video or an
            # actively used desktop just to press F6.
            raise ConsoleNotFoundError(
                "Resolve Console window not found. Automatic F6 was skipped because a fullscreen window is in the "
                "foreground or you used the keyboard/mouse in the last 1.5 s (no focus stealing). Press F6 in "
                "Resolve once (Lua mode) and retry."
            )
        # Opt-in: try to open the Console with F6 (this briefly focuses the Resolve main window).
        try:
            main = None
            for w in Desktop(backend="win32").windows():
                try:
                    if w.is_visible() and (w.window_text() or "").startswith("DaVinci Resolve"):
                        main = w
                        break
                except Exception:
                    continue
            if main:
                main.set_focus()
                time.sleep(0.25)
                keyboard.send_keys("{F6}")
                time.sleep(0.9)
        except Exception:
            pass
        if self.find_console(refresh=True):
            self._stealth_apply(self.console_handle)
            return self.console_handle
        raise ConsoleNotFoundError(
            "Resolve Console window not found. Open DaVinci Resolve, then Workspace > Console (F6) "
            "and keep the Console in Lua mode (you can minimize it)."
        )

    def _ensure_noactivate(self, h, on=True):
        try:
            ex = user32.GetWindowLongPtrW(h, GWL_EXSTYLE) or 0
            new = (ex | WS_EX_NOACTIVATE) if on else (ex & ~WS_EX_NOACTIVATE)
            if new != ex:
                user32.SetWindowLongPtrW(h, GWL_EXSTYLE, new)
        except Exception:
            pass

    # ---------------- stealth mode (invisible Console) ----------------
    def _win_rect(self, h):
        r = wintypes.RECT()
        try:
            if user32.GetWindowRect(h, ctypes.byref(r)):
                return (r.left, r.top, r.right, r.bottom)
        except Exception:
            pass
        return None

    def _virtual_screen(self):
        vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
        vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
        if vw <= 0 or vh <= 0:
            vx, vy, vw, vh = 0, 0, 1920, 1080
        return vx, vy, vx + vw, vy + vh

    def _is_offscreen(self, rect):
        if not rect:
            return False
        vl, vt, vr, vb = self._virtual_screen()
        return rect[2] <= vl or rect[0] >= vr or rect[3] <= vt or rect[1] >= vb

    def _layered_alpha(self, h):
        try:
            ex = user32.GetWindowLongPtrW(h, GWL_EXSTYLE) or 0
            if not (ex & WS_EX_LAYERED):
                return None
            cr = wintypes.COLORREF(0)
            al = wintypes.BYTE(0)
            fl = wintypes.DWORD(0)
            if user32.GetLayeredWindowAttributes(h, ctypes.byref(cr), ctypes.byref(al), ctypes.byref(fl)):
                return int(al.value)
        except Exception:
            pass
        return None

    def _make_layered(self, h, alpha):
        try:
            ex = user32.GetWindowLongPtrW(h, GWL_EXSTYLE) or 0
            if not (ex & WS_EX_LAYERED):
                user32.SetWindowLongPtrW(h, GWL_EXSTYLE, ex | WS_EX_LAYERED)
            user32.SetLayeredWindowAttributes(h, 0, int(alpha) & 0xFF, LWA_ALPHA)
        except Exception:
            pass

    def _normal_rect(self, h):
        try:
            if user32.IsIconic(h):
                wp = WINDOWPLACEMENT()
                wp.length = ctypes.sizeof(WINDOWPLACEMENT)
                if user32.GetWindowPlacement(h, ctypes.byref(wp)):
                    r = wp.rcNormalPosition
                    return (r.left, r.top, r.right, r.bottom)
        except Exception:
            pass
        return self._win_rect(h)

    def _find_main_window(self):
        if Desktop is None:
            return None
        try:
            for w in Desktop(backend="win32").windows():
                try:
                    if w.is_visible() and (w.window_text() or "").startswith("DaVinci Resolve"):
                        return w.handle
                except Exception:
                    continue
        except Exception:
            pass
        return None

    def _user_is_busy(self):
        """True when a fullscreen window (game / video) is in the foreground or the user gave input
        within the last 1.5 s. Used only to decide whether the *opt-in* F6 auto-open may take focus."""
        try:
            fg = user32.GetForegroundWindow()
            rect = self._win_rect(fg) if fg else None
            if rect:
                vl, vt, vr, vb = self._virtual_screen()
                area = max(0, rect[2] - rect[0]) * max(0, rect[3] - rect[1])
                screen = max(1, (vr - vl) * (vb - vt))
                if area >= screen * 0.9:
                    return True
            li = LASTINPUTINFO()
            li.cbSize = ctypes.sizeof(LASTINPUTINFO)
            if user32.GetLastInputInfo(ctypes.byref(li)):
                idle_ms = (kernel32.GetTickCount() - li.dwTime) & 0xFFFFFFFF
                if idle_ms < 1500:
                    return True
        except Exception:
            pass
        return False

    def _load_saved_rect(self):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
            r = d.get("normal_rect")
            if isinstance(r, list) and len(r) == 4 and all(isinstance(x, (int, float)) for x in r):
                rect = tuple(int(x) for x in r)
                if not self._is_offscreen(rect):
                    return rect
        except Exception:
            pass
        return None

    def _save_rect_if_needed(self, rect):
        """Remember the Console's original on-screen position (first time only) so console_show can restore it."""
        if not rect or self._is_offscreen(rect):
            return
        if self._load_saved_rect() is not None:
            return
        try:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                json.dump({"normal_rect": [int(x) for x in rect]}, f)
        except Exception:
            pass

    def _is_stealth_hidden(self, h, rect=None):
        if not self._valid_console_handle(h):
            return False
        try:
            if user32.IsIconic(h):
                return False
            rect = rect or self._win_rect(h)
            return self._is_offscreen(rect) and self._layered_alpha(h) == 0
        except Exception:
            return False

    def _stealth_hide(self, h, prev_fg=None):
        """Make the Console invisible to the user without closing/minimizing it: fully transparent
        (WS_EX_LAYERED, alpha 0) and parked outside the virtual screen. It stays a normal restored,
        non-activatable window, so UI Automation + PostMessage keep working without any focus change.
        Only used on first attach (or console_hide); normal tool calls never call this once hidden."""
        if not h or not user32.IsWindow(h):
            return
        iconic = bool(user32.IsIconic(h))
        if not iconic:
            rect = self._win_rect(h)
            if self._is_stealth_hidden(h, rect):
                return
            self._save_rect_if_needed(rect)
            fg_before = user32.GetForegroundWindow()
            self._make_layered(h, 0)
            if not self._is_offscreen(rect):
                user32.SetWindowPos(h, None, HIDDEN_POS, HIDDEN_POS, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
            if fg_before == h:
                # The Console had focus (e.g. the user just opened it with F6): hand focus to Resolve's main window.
                main = self._find_main_window()
                if main:
                    _force_foreground(main)
            return
        # Iconic: make it transparent BEFORE restoring, restore, park off-screen, then give focus back.
        self._save_rect_if_needed(self._normal_rect(h))
        fg = prev_fg if prev_fg is not None else user32.GetForegroundWindow()
        self._make_layered(h, 0)
        user32.ShowWindow(h, SW_RESTORE)
        time.sleep(0.3)
        user32.SetWindowPos(h, None, HIDDEN_POS, HIDDEN_POS, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
        time.sleep(0.12)
        if fg and fg != h and user32.IsWindow(fg):
            _force_foreground(fg)
        elif user32.GetForegroundWindow() == h:
            main = self._find_main_window()
            if main:
                _force_foreground(main)

    def _stealth_apply(self, h):
        if not STEALTH:
            return
        try:
            if not self._is_stealth_hidden(h):
                self._stealth_hide(h)
        except Exception:
            pass

    def _stealth_show(self, h):
        """Bring a stealth-hidden (or normally open) Console back on-screen, opaque and focused."""
        if not h or not user32.IsWindow(h):
            raise ConsoleNotFoundError("Resolve Console window not found")
        was_iconic = bool(user32.IsIconic(h))
        rect = self._normal_rect(h) if was_iconic else self._win_rect(h)
        ex = user32.GetWindowLongPtrW(h, GWL_EXSTYLE) or 0
        if ex & WS_EX_LAYERED:
            user32.SetLayeredWindowAttributes(h, 0, 255, LWA_ALPHA)
            user32.SetWindowLongPtrW(h, GWL_EXSTYLE, ex & ~WS_EX_LAYERED)
        need_move = was_iconic or self._is_offscreen(rect)
        if need_move:
            w = (rect[2] - rect[0]) if rect else 656
            ht = (rect[3] - rect[1]) if rect else 523
            target = self._load_saved_rect()
            if target is not None:
                x, y = target[0], target[1]
            else:
                sw = user32.GetSystemMetrics(0) or 1920
                sh = user32.GetSystemMetrics(1) or 1080
                x = max(20, (sw - w) // 2)
                y = max(20, (sh - ht) // 3)
            if was_iconic:
                user32.ShowWindow(h, SW_RESTORE)
                time.sleep(0.25)
            user32.SetWindowPos(h, None, int(x), int(y), 0, 0, SWP_NOSIZE | SWP_NOZORDER)
            time.sleep(0.1)
        elif was_iconic:
            user32.ShowWindow(h, SW_RESTORE)
            time.sleep(0.2)
        return {"ok": True, "visible": True, "rect": list(self._win_rect(h) or []), "handle": int(h)}

    def console_show(self):
        """Show the Resolve Console on-screen (undo stealth hiding) and focus it."""
        h = self.find_console(refresh=True)
        if not h:
            raise ConsoleNotFoundError("Resolve Console window not found")
        res = self._stealth_show(h)
        self._ensure_noactivate(h, False)
        _force_foreground(h)
        return res

    def console_hide(self):
        """Move the Resolve Console off-screen and make it transparent (stealth hidden)."""
        h = self.find_console(refresh=True)
        if not h:
            raise ConsoleNotFoundError("Resolve Console window not found")
        self._ensure_noactivate(h, True)
        self._stealth_hide(h)
        return {"ok": True, "hidden": True, "iconic": bool(user32.IsIconic(h)), "rect": list(self._win_rect(h) or []), "handle": int(h)}

    # ---------------- UIA console widgets ----------------
    def _get_edits(self, force=False):
        h = self.console_handle
        if self._edit_in is not None and self._edit_out is not None and not force:
            return self._edit_in, self._edit_out
        w = Desktop(backend="uia").window(handle=h)
        edits = [d for d in w.descendants() if d.element_info.control_type == "Edit"]

        def hgt(d):
            try:
                r = d.rectangle()
                return r.bottom - r.top
            except Exception:
                return 0

        edits = sorted(edits, key=hgt)
        if len(edits) < 2:
            raise BridgeError("Resolve Console Edit controls not found (is the Console open in Lua mode?)")
        self._edit_in = edits[0]
        self._edit_out = edits[-1]
        return self._edit_in, self._edit_out

    def _read_output(self):
        try:
            return self._edit_out.get_value() or ""
        except Exception:
            try:
                if not self._valid_console_handle(self.console_handle):
                    self.find_console(refresh=True)
                self._get_edits(force=True)
                return self._edit_out.get_value() or ""
            except Exception:
                return ""

    def _set_input(self, text):
        """Set the Console input text via UIA ValuePattern only (no keyboard injection, no focus) and verify
        by reading it back. Retries with freshly acquired UIA elements if verification fails."""
        last_err = None
        for attempt in range(5):
            try:
                inp, out = self._get_edits(force=(attempt > 0))
                inp.iface_value.SetValue(text)
                time.sleep(0.02)
                got = inp.get_value() or ""
                if got == text:
                    return
                last_err = "input verification mismatch (got %d chars, expected %d)" % (len(got), len(text))
                self._edit_in = None
                self._edit_out = None
            except Exception as e:
                last_err = str(e)
                self._edit_in = None
                self._edit_out = None
                if not self._valid_console_handle(self.console_handle):
                    if not self.find_console(refresh=True):
                        break
            time.sleep(0.06)
        raise BridgeError("Cannot set Resolve Console input text via UI Automation: %s" % last_err)

    def _clear_input(self):
        try:
            inp, _ = self._get_edits()
            inp.iface_value.SetValue("")
        except Exception:
            self._edit_in = None
            self._edit_out = None

    def _send_line(self, text, background=True):
        """Send one Console line. ALWAYS background / non-activating: the Console window is marked
        WS_EX_NOACTIVATE and driven purely through UI Automation + PostMessage, so it never takes
        focus, the cursor is not moved and no keyboard/mouse input is synthesized. `background` is
        kept only for backwards compatibility and is ignored: project switching works the same way
        without activating the Console (verified on Resolve 21.2.2.9 free)."""
        self.open_console_if_needed()
        h = self.console_handle
        self._ensure_noactivate(h, True)
        self._set_input(text)
        time.sleep(0.015)
        user32.PostMessageW(h, WM_KEYDOWN, VK_RETURN, 0)
        time.sleep(0.012)
        user32.PostMessageW(h, WM_KEYUP, VK_RETURN, 0)

    def _wait_marker(self, cid, timeout):
        pat = re.compile(OUTPUT_TAG + r"\|" + re.escape(cid) + r"\|([01])\|([0-9a-fA-F]*)")
        t0 = time.time()
        while time.time() - t0 < timeout:
            txt = self._read_output()
            m = pat.search(txt)
            if m:
                ok = m.group(1) == "1"
                payload = _hex_decode(m.group(2))
                return ok, payload, txt
            time.sleep(0.04)
        return None, None, self._read_output()

    # ---------------- cross-process console mutex ----------------
    @contextlib.contextmanager
    def _transport_guard(self):
        if not self._transport_lock.acquire(timeout=180):
            raise BridgeError("Timed out waiting for the bridge transport lock")
        mutex = None
        acquired = False
        try:
            mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
            if mutex:
                r = kernel32.WaitForSingleObject(mutex, 180000)
                if r in (WAIT_OBJECT_0, WAIT_ABANDONED):
                    acquired = True
                else:
                    raise BridgeError("Another process is using the Resolve Console bridge (mutex timeout)")
            yield
        finally:
            if mutex:
                if acquired:
                    try:
                        kernel32.ReleaseMutex(mutex)
                    except Exception:
                        pass
                try:
                    kernel32.CloseHandle(mutex)
                except Exception:
                    pass
            self._transport_lock.release()

    # ---------------- low-level exec ----------------
    def _exec(self, body: str, timeout: float = 20.0, background: bool = True):
        """Execute Lua statements (body) in the Resolve Console; returns (ok, payload_text).
        Zero-interference: never activates the Console window, never changes the foreground window,
        never moves the cursor or injects input. `background` is accepted for compatibility only."""
        self._require_pywinauto()
        cid = uuid.uuid4().hex[:12]
        # The body is compiled INSIDE the wrapper with loadstring, so syntax errors are reported
        # through the normal marker channel instead of silently producing no marker.
        wrapper = (
            "local __id='%s'; local __chunk=%s; "
            "local __fn,__ce=loadstring(__chunk,'resolve'); "
            "local ok,res; "
            "if not __fn then ok=false; res='COMPILE_ERR: '..tostring(__ce) else ok,res=pcall(__fn) end; "
            "local function __h(s) return (tostring(s):gsub('.', function(c) return string.format('%%02x', string.byte(c)) end)) end; "
            "error('%s|'..__id..'|'..(ok and '1' or '0')..'|'..__h(res),0)"
        ) % (cid, lua_quote(body), OUTPUT_TAG)
        with self._transport_guard():
            tail = ""
            for attempt in range(2):
                self._send_line(wrapper)
                ok, payload, txt = self._wait_marker(cid, timeout)
                if ok is not None:
                    return ok, payload
                tail = (txt or "")[-2000:]
                # If our text is still sitting in the input, Enter was lost: clear and retry once.
                stuck = False
                try:
                    if self._edit_in is not None:
                        stuck = ((self._edit_in.get_value() or "").strip() == wrapper.strip())
                except Exception:
                    stuck = False
                if stuck and attempt == 0:
                    self._clear_input()
                    time.sleep(0.06)
                    continue
                raise CommandTimeoutError(
                    "No %s response from Resolve Console within %.1fs (the command may still be running "
                    "in Resolve, or Resolve is busy/modal). Console output tail:\n%s"
                    % (OUTPUT_TAG, timeout, tail)
                )
            raise CommandTimeoutError("No response from Resolve Console after retry. Output tail:\n" + tail)

    # ---------------- library bootstrap ----------------
    def _lib_probe(self):
        try:
            ok, payload = self._exec("return tostring(SW_LIB_VERSION or '')", timeout=8.0)
            return payload.strip() if ok else ""
        except Exception:
            return ""

    def bootstrap(self, force=False, background=True):
        """Ensure the Lua helper library is loaded in the current Resolve Console session."""
        with self._proc_lock:
            if self.lib_loaded == self._lib_version and not force:
                return
            if not force:
                # One cheap round-trip; if the library of this exact version is already in the
                # global Lua state (e.g. another bridge process loaded it, or this process just
                # started), we are done.
                if self._lib_probe() == self._lib_version:
                    self.lib_loaded = self._lib_version
                    return
            for idx, (labels, chunk) in enumerate(self._chunks):
                ok, payload = self._exec(chunk, timeout=25.0, background=background)
                if not ok:
                    raise BridgeError(
                        "Failed to load Lua library chunk %d/%d (%s):\n%s"
                        % (idx + 1, len(self._chunks), ", ".join(labels), payload[-800:])
                    )
            ok, payload = self._exec(
                "SW_LIB_VERSION = %s; return SW_LIB_VERSION" % lua_quote(self._lib_version),
                timeout=10.0,
                background=background,
            )
            if not ok or payload.strip() != self._lib_version:
                raise BridgeError("Failed to finalize Lua library bootstrap: %s" % payload)
            self.lib_loaded = self._lib_version

    # ---------------- public call API ----------------
    def _looks_like_missing_lib(self, payload: str) -> bool:
        return "attempt to call global 'sw_" in payload or "attempt to call a nil value" in payload and "sw_" in payload

    def call_fn(self, name: str, *args, timeout: float = 20.0, parse_json: bool = True, background: bool = True):
        """Call a Lua helper `sw_*` with Python arguments; JSON-decode its string result."""
        with self._proc_lock:
            self.bootstrap(background=background)
            body = "return %s(%s)" % (name, ",".join(to_lua(a) for a in args))
            try:
                ok, payload = self._exec(body, timeout=timeout, background=background)
            except ConsoleNotFoundError:
                raise
            if not ok and self._looks_like_missing_lib(payload):
                self.bootstrap(force=True, background=background)
                ok, payload = self._exec(body, timeout=timeout, background=background)
            if not ok:
                raise BridgeError(payload or ("Lua call failed: %s" % name))
            if not parse_json:
                return payload
            try:
                return json.loads(payload)
            except Exception:
                return payload

    def _exec_large_source(self, source: str, timeout: float = 120.0, background: bool = True):
        """Execute a Lua source (statements, may contain `return`) longer than the direct limit by
        streaming it into the global __SW_SRC buffer and compiling with loadstring."""
        chunks = [source[i:i + MAX_SOURCE_CHUNK] for i in range(0, len(source), MAX_SOURCE_CHUNK)]
        with self._proc_lock:
            for i, chunk in enumerate(chunks):
                ok, payload = self._exec(
                    "__SW_SRC = __SW_SRC or {}; __SW_SRC[#__SW_SRC + 1] = " + lua_quote(chunk),
                    timeout=20.0,
                    background=background,
                )
                if not ok:
                    self._exec("__SW_SRC = nil", timeout=5.0, background=background)
                    raise BridgeError("Failed to stream Lua source chunk %d/%d: %s" % (i + 1, len(chunks), payload))
            final = (
                "local __src = table.concat(__SW_SRC or {}); __SW_SRC = nil; "
                "local __f, __e = loadstring(__src, 'resolve_source'); "
                "if not __f then error('COMPILE: ' .. tostring(__e), 0) end; "
                "return __f()"
            )
            return self._exec(final, timeout=timeout, background=background)

    def call(self, function_call: str, timeout: float = 20.0, parse_json: bool = True, background: bool = True):
        """Legacy generic call: `function_call` is a Lua expression (e.g. 'sw_ping()')."""
        with self._proc_lock:
            self.bootstrap(background=background)
            body = "return %s" % function_call
            if len(body) > 4000:
                ok, payload = self._exec_large_source(body, timeout=timeout, background=background)
            else:
                ok, payload = self._exec(body, timeout=timeout, background=background)
            if not ok and self._looks_like_missing_lib(payload):
                self.bootstrap(force=True, background=background)
                if len(body) > 4000:
                    ok, payload = self._exec_large_source(body, timeout=timeout, background=background)
                else:
                    ok, payload = self._exec(body, timeout=timeout, background=background)
            if not ok:
                raise BridgeError(payload or "Lua call failed")
            if not parse_json:
                return payload
            try:
                return json.loads(payload)
            except Exception:
                return payload

    def lua(self, code: str, timeout: float = 60.0, background: bool = True) -> str:
        """Run arbitrary Lua in the Console (expression or statements). Returns the result as text
        (Lua `tostring`; use `return ...` to produce a value; `sw_json` is available for JSON)."""
        if not code or not code.strip():
            raise BridgeError("Lua code is empty")
        code = code.strip()
        with self._proc_lock:
            self.bootstrap(background=background)
            if len(code) <= MAX_DIRECT_CODE:
                ok, payload = self._exec("return (" + code + "\n)", timeout=timeout, background=background)
                if ok:
                    return payload
                if payload.startswith("COMPILE_ERR:"):
                    # The code is statements (or a `return ...` chunk) rather than one expression.
                    ok2, payload2 = self._exec(code, timeout=timeout, background=background)
                    if ok2:
                        return payload2
                    if payload2.startswith("COMPILE_ERR:"):
                        raise CompileError(payload2 or "Lua compile error")
                    raise BridgeError(payload2 or "Lua error")
                raise BridgeError(payload or "Lua error")
            # Long code: stream into a buffer, then compile as an expression first, else as statements.
            chunks = [code[i:i + MAX_SOURCE_CHUNK] for i in range(0, len(code), MAX_SOURCE_CHUNK)]
            for i, chunk in enumerate(chunks):
                ok, payload = self._exec(
                    "__SW_SRC = __SW_SRC or {}; __SW_SRC[#__SW_SRC + 1] = " + lua_quote(chunk),
                    timeout=20.0,
                    background=background,
                )
                if not ok:
                    try:
                        self._exec("__SW_SRC = nil", timeout=5.0, background=background)
                    except Exception:
                        pass
                    raise BridgeError("Failed to stream Lua code chunk %d/%d: %s" % (i + 1, len(chunks), payload))
            final = (
                "local __code = table.concat(__SW_SRC or {}); __SW_SRC = nil; "
                "local __f = loadstring('return (' .. __code .. '\\n)', 'resolve_lua_expr'); "
                "if not __f then __f, __err = loadstring(__code, 'resolve_lua'); end; "
                "if not __f then error('COMPILE: ' .. tostring(__err), 0) end; "
                "return __f()"
            )
            ok, payload = self._exec(final, timeout=timeout, background=background)
            if not ok:
                if "COMPILE:" in (payload or ""):
                    raise CompileError(payload)
                raise BridgeError(payload or "Lua error")
            return payload

    # ---------------- legacy convenience methods (kept for backwards compatibility) ----------------
    def ping(self):
        return self.call_fn("sw_ping", timeout=15)

    def state(self):
        return self.call_fn("sw_state", timeout=40)

    def list_projects(self):
        return self.call_fn("sw_list_projects", timeout=25)

    def load_project(self, name, background=False):
        return self.call_fn("sw_load_project", name, timeout=120, background=background)

    def create_project(self, name, fps=60, width=1920, height=1080, media_path=None, background=False):
        return self.call_fn("sw_create_project", name, fps, width, height, media_path, timeout=120, background=background)

    def save_project(self):
        return self.call_fn("sw_save_project", timeout=60)

    def open_page(self, page):
        return self.call_fn("sw_open_page", page)

    def set_setting(self, key, value):
        return self.call_fn("sw_set_setting", key, value)

    def list_media(self):
        return self.call_fn("sw_list_media", "", False, "", timeout=40)

    def import_media(self, paths, bin_name=""):
        paths = list(paths or [])
        if not paths:
            return {"ok": False, "requested": 0, "imported": 0, "names": [], "items": [], "missing": [], "bin": bin_name or ""}
        merged = {"ok": True, "requested": 0, "imported": 0, "names": [], "items": [], "missing": [], "missing_paths": [], "bin": bin_name or "", "errors": []}
        batch = []
        batch_len = 0
        batches = []
        for pth in paths:
            add = len(str(pth)) + 24
            if batch and (batch_len + add > 2200 or len(batch) >= 25):
                batches.append(batch)
                batch, batch_len = [], 0
            batch.append(str(pth))
            batch_len += add
        if batch:
            batches.append(batch)
        for b in batches:
            r = self.call_fn("sw_import_media", b, bin_name, timeout=90)
            if not isinstance(r, dict):
                raise BridgeError("Unexpected import result: %r" % (r,))
            merged["requested"] += int(r.get("requested") or 0)
            merged["imported"] += int(r.get("imported") or 0)
            merged["names"].extend(r.get("names") or [])
            merged["items"].extend(r.get("items") or [])
            merged["missing"].extend(r.get("missing") or [])
            merged["bin"] = r.get("bin", merged["bin"])
            merged["ok"] = merged["ok"] and bool(r.get("ok", True))
        return merged

    def append_clip(self, query, track="V1", record_frame=None, start_frame=None, end_frame=None, media_type=None, timeline=None):
        return self.call_fn("sw_append_clip", query, track, record_frame, start_frame, end_frame, media_type, timeline, timeout=40)

    def add_track(self, kind="video", count=1, subtype=None, timeline=None):
        return self.call_fn("sw_add_track", kind, count, subtype, timeline)

    def add_marker(self, frame, name="", note="", color="Blue", duration=1, custom_data=None, timeline=None):
        return self.call_fn("sw_add_marker", frame, name, note, color, max(1, int(duration or 1)), custom_data, timeline)

    def set_playhead(self, timecode, timeline=None):
        return self.call_fn("sw_set_playhead", timecode, timeline)

    def build_plan(self, plan, mode="current", timeline_name=None, background=False, timeout=600.0):
        source = "return sw_build_plan(%s, %s, %s)" % (to_lua(plan), to_lua(mode), to_lua(timeline_name))
        with self._proc_lock:
            self.bootstrap(background=background)
            if len(source) > 3000:
                ok, payload = self._exec_large_source(source, timeout=timeout, background=background)
            else:
                ok, payload = self._exec(source, timeout=timeout, background=background)
            if not ok and self._looks_like_missing_lib(payload):
                self.bootstrap(force=True, background=background)
                ok, payload = self._exec_large_source(source, timeout=timeout, background=background)
            if not ok:
                raise BridgeError(payload or "sw_build_plan failed")
            try:
                return json.loads(payload)
            except Exception:
                return payload

    def render_start(self, target_dir=None, filename=None, fmt=None, codec=None, mark_in=None, mark_out=None):
        return self.call_fn("sw_render_start", target_dir, filename, fmt, codec, mark_in, mark_out, None, timeout=90)

    def render_jobs(self):
        return self.call_fn("sw_render_jobs")

    def render_stop(self):
        return self.call_fn("sw_render_stop", timeout=30)

    def screenshot(self, path):
        from PIL import ImageGrab
        if not self.find_console(refresh=True):
            raise BridgeError("Resolve Console not found")
        l, t, r, b = self.console_rect
        ImageGrab.grab(bbox=(l, t, r, b)).save(path)
        return path


# ---------------- simple CLI for testing ----------------
if __name__ == "__main__":
    b = ResolveBridge()
    cmd = sys.argv[1] if len(sys.argv) > 1 else "ping"
    try:
        if cmd == "ping":
            print(json.dumps(b.ping(), ensure_ascii=False, indent=2))
        elif cmd == "bootstrap":
            b.bootstrap()
            print("bootstrap ok, lib version", b._lib_version)
        elif cmd == "state":
            print(json.dumps(b.state(), ensure_ascii=False, indent=2))
        elif cmd == "projects":
            print(json.dumps(b.list_projects(), ensure_ascii=False, indent=2))
        elif cmd == "media":
            print(json.dumps(b.list_media(), ensure_ascii=False, indent=2))
        elif cmd == "lua":
            print(b.lua(sys.argv[2] if len(sys.argv) > 2 else "return resolve:GetVersionString()"))
        else:
            print("usage: resolve_bridge.py [ping|bootstrap|state|projects|media|lua <code>]")
    except Exception as e:
        print("ERROR:", e)
        sys.exit(1)
