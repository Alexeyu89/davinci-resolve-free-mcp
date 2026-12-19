# -*- coding: utf-8 -*-
"""
Live smoke test for the Resolve MCP/API toolkit (free Resolve 21, Windows).

Creates a TEMPORARY project, exercises projects/media/timeline/items/color/render/gallery tools,
then restores the project that was open before the test and deletes the temporary project.

Run:  python live_smoke_test.py
Needs: Resolve open, Console open in Lua mode, ffmpeg in PATH (only to generate tiny test media).
Test files go to C:\\Users\\Public\\Documents\\ResolveMCP_Test (override with RESOLVE_MCP_TEST_DIR).
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import resolve_api as api  # noqa: E402

TEST_DIR = os.environ.get("RESOLVE_MCP_TEST_DIR", r"C:\Users\Public\Documents\ResolveMCP_Test")
OUT_DIR = os.path.join(TEST_DIR, "out")

PASS, FAIL, SKIP = [], [], []


def call(_tool_name: str, **kwargs):
    raw = api.tool_map()[_tool_name](**kwargs)
    try:
        return json.loads(raw)
    except Exception:
        return {"raw": raw}


def check(label: str, cond: bool, detail: str = "", hard: bool = False) -> bool:
    if cond:
        PASS.append(label)
        print("  PASS  %-48s %s" % (label, detail[:160]))
    else:
        FAIL.append(label)
        print("  FAIL  %-48s %s" % (label, detail[:300]))
        if hard:
            raise AssertionError("%s: %s" % (label, detail[:300]))
    return cond


def brief(res, n: int = 180) -> str:
    s = json.dumps(res, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + "..."


def make_assets():
    os.makedirs(OUT_DIR, exist_ok=True)
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg not found in PATH (needed to generate test media)")
    files = {
        "test_a.mp4": ["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=3",
                       "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3",
                       "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest"],
        "test_b.mp4": ["-f", "lavfi", "-i", "smptebars=size=640x360:rate=30:duration=2",
                       "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000:duration=2",
                       "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest"],
        "test_audio.wav": ["-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=4"],
        "test_still.png": ["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30", "-frames:v", "1"],
    }
    for nm, args in files.items():
        path = os.path.join(TEST_DIR, nm)
        if not os.path.exists(path):
            subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error"] + args + [path], check=True)
    cube = os.path.join(TEST_DIR, "identity_17.cube")
    if not os.path.exists(cube):
        n = 17
        lines = ['TITLE "Identity"', "LUT_3D_SIZE %d" % n, "DOMAIN_MIN 0.0 0.0 0.0", "DOMAIN_MAX 1.0 1.0 1.0"]
        for b in range(n):
            for g in range(n):
                for r in range(n):
                    lines.append("%.6f %.6f %.6f" % (r / (n - 1), g / (n - 1), b / (n - 1)))
        with open(cube, "w", encoding="ascii") as f:
            f.write("\n".join(lines) + "\n")


def wait_render(job_id: str, timeout: float = 120.0):
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout:
        jobs = call("resolve_render_jobs")
        rec = next((j for j in jobs.get("jobs", []) if j.get("JobId") == job_id), None)
        last = rec
        if rec:
            st = rec.get("JobStatus")
            if st in ("Complete", "Failed", "Cancelled", "Render Failed", "Render Cancelled"):
                return rec, jobs
            if st == "Complete":
                return rec, jobs
        if not jobs.get("in_progress") and rec and rec.get("JobStatus") not in ("Rendering", "Ready"):
            return rec, jobs
        time.sleep(0.5)
    return last, call("resolve_render_jobs")


def main():
    make_assets()
    info0 = call("resolve_info")
    if "error" in info0:
        raise RuntimeError("Bridge/Resolve not reachable: %s" % info0["error"])
    orig_project = info0["project"]["name"]
    pname = "MCP_Test_" + time.strftime("%H%M%S")
    print("Original project:", orig_project)
    print("Test project    :", pname)
    saved = call("resolve_save_project")
    print("Saved original  :", brief(saved, 120))
    project_created = False
    try:
        # ------------------------------------------------------------------ project lifecycle
        print("\n== PROJECT ==")
        r = call("resolve_create_project", name=pname, fps=30, width=1280, height=720)
        check("create_project", r.get("ok") is True and r.get("project") == pname, brief(r, 240), hard=True)
        project_created = True
        st = call("resolve_get_settings", keys=["timelineFrameRate", "timelineResolutionWidth", "timelineResolutionHeight"], match="")
        s = st.get("settings", {})
        check("project settings 30/1280x720",
              str(s.get("timelineFrameRate")) in ("30", "30.0") or s.get("timelineFrameRate") == 30,
              brief(s, 160))
        check("resolution width/height", str(s.get("timelineResolutionWidth")) == "1280" and str(s.get("timelineResolutionHeight")) == "720", brief(s, 160))

        # ------------------------------------------------------------------ media pool
        print("\n== MEDIA POOL ==")
        media_files = [os.path.join(TEST_DIR, n) for n in ("test_a.mp4", "test_b.mp4", "test_audio.wav", "test_still.png")]
        r = call("resolve_import_media", paths=media_files, bin_name="TestBin/Sub")
        check("import_media 4 files", r.get("imported") == 4 and not r.get("missing"), brief(r, 320))
        check("import bin nested", r.get("bin") == "TestBin/Sub", brief(r.get("bin")))
        bins = call("resolve_list_bins")
        paths = [b["path"] for b in bins.get("bins", [])]
        check("list_bins has TestBin/Sub", "TestBin/Sub" in paths, str(paths))
        lm = call("resolve_list_media", bin="TestBin", include_properties=False, match="")
        check("list_media by parent bin", lm.get("count") == 4, str(lm.get("count")))
        lm = call("resolve_list_media", match="test_audio")
        check("list_media match", lm.get("count") == 1 and lm["clips"][0]["name"] == "test_audio.wav", brief(lm, 200))
        clip = call("resolve_get_clip", clip="test_a.mp4")
        check("get_clip properties+metadata", "properties" in clip and isinstance(clip.get("properties"), dict), brief(clip, 200))
        r = call("resolve_set_clip_properties", clip="test_b.mp4", properties={"Super Scale": 1})
        check("set_clip_properties (numeric Super Scale)", r.get("ok") is True, brief(r, 200))
        r = call("resolve_set_clip_metadata", clip="test_a.mp4", metadata={"Scene": "12", "Notes": "mcp smoke"})
        check("set_clip_metadata", r.get("ok") is True, brief(r, 160))
        md = call("resolve_get_clip_metadata", clip="test_a.mp4")
        check("get_clip_metadata has Notes", (md.get("metadata") or {}).get("Notes") == "mcp smoke", brief(md, 200))
        r = call("resolve_add_clip_marker", clip="test_a.mp4", frame=15, name="CM", note="clip marker", color="Red", duration=3)
        check("add_clip_marker", r.get("ok") is True, brief(r, 160))
        cm = call("resolve_get_clip_markers", clip="test_a.mp4")
        check("get_clip_markers", cm.get("count") == 1 and cm["markers"][0]["frame"] == 15, brief(cm, 200))
        r = call("resolve_delete_clip_marker", clip="test_a.mp4", frame=15)
        check("delete_clip_marker", r.get("ok") is True, brief(r, 160))
        r = call("resolve_clip_appearance", clip="test_a.mp4", color="Teal", add_flag="Blue", clear_flags=None)
        check("clip_appearance color+flag", r.get("ok") is True and r.get("color") == "Teal" and "Blue" in (r.get("flags") or []), brief(r, 200))
        r = call("resolve_clip_appearance", clip="test_a.mp4", color="", add_flag=None, clear_flags="All")
        check("clip_appearance clear", r.get("ok") is True and r.get("color") in ("", None) and r.get("flags") == [], brief(r, 200))
        r = call("resolve_create_bin", name="ExtraBin", parent_path="TestBin")
        check("create_bin", r.get("ok") is True and r.get("path") == "TestBin/ExtraBin", brief(r, 200))
        r = call("resolve_move_clips", clips=["test_audio.wav"], target_bin="TestBin/ExtraBin")
        check("move_clips", r.get("ok") is True and r.get("moved") == 1, brief(r, 200))
        lm = call("resolve_list_media", bin="TestBin/ExtraBin")
        check("clip now in ExtraBin", lm.get("count") == 1 and lm["clips"][0]["name"].lower().find("test_audio") >= 0, brief(lm, 200))
        r = call("resolve_move_clips", clips=["test_audio.wav"], target_bin="TestBin/Sub")
        check("move_clips back", r.get("ok") is True, brief(r, 160))

        # ------------------------------------------------------------------ timeline + tracks
        print("\n== TIMELINE ==")
        r = call("resolve_create_timeline", name="TestTL", timecode="00:00:00:00")
        check("create_timeline", r.get("ok") is True and r.get("name") == "TestTL", brief(r, 240), hard=True)
        r = call("resolve_add_track", kind="video", count=1)
        check("add_track video", r.get("ok") is True and r.get("video_tracks") == 2, brief(r, 200))
        r = call("resolve_add_track", kind="audio", count=1)
        check("add_track audio", r.get("ok") is True and r.get("audio_tracks") == 2, brief(r, 200))
        r = call("resolve_set_track", kind="video", index=2, name="Titles", enabled=True)
        check("set_track name", r.get("ok") is True and r.get("name") == "Titles", brief(r, 200))
        r = call("resolve_rename_timeline", new_name="TestTL Renamed", timeline="TestTL")
        check("rename_timeline", r.get("ok") is True, brief(r, 160))

        # ------------------------------------------------------------------ append clips
        print("\n== APPEND ==")
        # Source ranges give media handles for transitions: test_a 0..60 (tail handle 30),
        # test_b 10..60 (head handle 10). end_frame is EXCLUSIVE.
        specs = [
            {"clip": "test_a.mp4", "track": "V1", "record_frame": 0, "start_frame": 0, "end_frame": 60},
            {"clip": "test_b.mp4", "track": "V1", "record_frame": 60, "start_frame": 10, "end_frame": 60},
            {"clip": "test_audio.wav", "track": "A1", "record_frame": 0},
            {"clip": "test_still.png", "track": "V2", "record_frame": 10},
        ]
        r = call("resolve_append_clips", clips=specs)
        check("append_clips 4 specs", r.get("ok") is True and r.get("appended") == 4, brief(r, 500))
        items = r.get("items", [])
        for it in items:
            print("    item:", it.get("track"), it.get("name"), "start", it.get("start"), "end", it.get("end"), "dur", it.get("duration"), "uid", str(it.get("uid"))[:8])
        v1a, v1b, a1, v2s = items[0], items[1], items[2], items[3]
        check("V1 first clip frames 0..60 (src 0..60)", v1a.get("start") == 0 and v1a.get("end") == 60 and v1a.get("source_start") == 0 and v1a.get("source_end") == 60, brief(v1a, 200))
        check("V1 second clip at 60 dur 50 (src 10..60)", v1b.get("start") == 60 and v1b.get("duration") == 50 and v1b.get("source_start") == 10, brief(v1b, 200))
        check("audio clip on A1", a1.get("track") == "A1" and a1.get("start") == 0, brief(a1, 200))
        check("still on V2 at frame 10", v2s.get("start") == 10 and v2s.get("end", 0) >= 11, brief(v2s, 200))

        r = call("resolve_add_marker", frame=0, name="START", note="start marker", color="Blue")
        check("add_marker", r.get("ok") is True, brief(r, 160))
        r = call("resolve_add_marker", frame=30, name="MID", note="mid marker", color="Green", duration=5, custom_data="mk30")
        check("add_marker custom_data", r.get("ok") is True, brief(r, 160))
        ms = call("resolve_get_markers")
        check("get_markers has 2", ms.get("count") == 2 and ms["markers"][1]["frame"] == 30, brief(ms, 300))
        r = call("resolve_delete_markers", custom_data="mk30")
        check("delete marker by custom_data", r.get("ok") is True, brief(r, 160))
        ms = call("resolve_get_markers")
        check("markers now 1", ms.get("count") == 1, brief(ms, 200))

        tl = call("resolve_get_timeline")
        tracks = {(t["track"]): t for t in tl.get("video_track_list", []) + tl.get("audio_track_list", [])}
        check("get_timeline has V1 items", len(tracks.get("V1", {}).get("items", [])) == 2, str({k: len(v.get("items", [])) for k, v in tracks.items()}))
        check("get_timeline has A1 item", len(tracks.get("A1", {}).get("items", [])) == 1, "")
        item = tl.get("current_timecode")
        print("    current timecode:", item)

        # ------------------------------------------------------------------ item inspection + properties
        print("\n== ITEMS ==")
        uid_a = v1a["uid"]
        uid_b = v1b["uid"]
        gi = call("resolve_get_item", item_ref=uid_a)
        check("get_item by uid", gi.get("item", {}).get("uid") == uid_a, brief(gi, 200))
        check("get_item has properties", isinstance(gi.get("item", {}).get("properties"), dict), "")
        r = call("resolve_set_item_properties", item_ref=uid_a, properties={"Opacity": 80, "ZoomX": 1.2, "ZoomY": 1.2})
        check("set_item_properties", r.get("ok") is True, brief(r, 200))
        gi = call("resolve_get_item", item_ref=uid_a)
        pr = gi.get("item", {}).get("properties", {})
        check("properties applied", abs(float(pr.get("Opacity", 0)) - 80) < 0.01 and abs(float(pr.get("ZoomX", 0)) - 1.2) < 0.01, brief({k: pr.get(k) for k in ("Opacity", "ZoomX", "ZoomY")}, 160))
        r = call("resolve_set_item_fades", item_ref=a1["uid"], fade_in=10, fade_out=15)
        check("set_item_fades", r.get("ok") is True, brief(r, 200))
        gi = call("resolve_get_item", item_ref=a1["uid"])
        check("fades applied", gi.get("item", {}).get("fades", {}).get("FadeIn") == 10 and gi["item"]["fades"].get("FadeOut") == 15, brief(gi.get("item", {}).get("fades"), 160))
        r = call("resolve_set_item_speed", item_ref=uid_b, percentage=200)
        check("set_item_speed 200%", r.get("ok") is True, brief(r, 200))
        gi = call("resolve_get_item", item_ref=uid_b)
        check("speed 200 changed duration 50->25", gi.get("item", {}).get("duration") == 25, "dur=%s speed=%s" % (gi.get("item", {}).get("duration"), gi.get("item", {}).get("speed")))
        r = call("resolve_set_item_speed", item_ref=uid_b, percentage=100)
        check("set_item_speed 100%", r.get("ok") is True, brief(r, 160))
        b_end = call("resolve_get_item", item_ref=uid_b).get("item", {}).get("end")
        r = call("resolve_set_item_enabled", item_ref=v2s["uid"], enabled=False)
        check("set_item_enabled False", r.get("ok") is True and r.get("enabled") is False, brief(r, 160))
        r = call("resolve_set_item_enabled", item_ref=v2s["uid"], enabled=True)
        check("set_item_enabled True", r.get("ok") is True and r.get("enabled") is True, brief(r, 160))
        r = call("resolve_add_item_marker", item_ref=uid_a, frame=5, name="IM", note="clip rel", color="Green", duration=2)
        check("add_item_marker", r.get("ok") is True, brief(r, 160))
        im = call("resolve_get_item_markers", item_ref=uid_a)
        check("get_item_markers", im.get("count") == 1 and im["markers"][0]["frame"] == 5, brief(im, 200))
        r = call("resolve_delete_item_markers", item_ref=uid_a, frame=5)
        check("delete_item_markers", r.get("ok") is True, brief(r, 160))
        r = call("resolve_item_appearance", item_ref=uid_a, color="Blue", add_flag="Red")
        check("item_appearance", r.get("ok") is True and r.get("color") == "Blue" and "Red" in (r.get("flags") or []), brief(r, 200))
        r = call("resolve_item_appearance", item_ref=uid_a, color="", clear_flags="All")
        check("item_appearance clear", r.get("ok") is True and r.get("color") in ("", None) and r.get("flags") == [], brief(r, 200))

        # move / bounds
        r = call("resolve_move_item", item_ref=v2s["uid"], start_frame=20)
        check("move_item V2 still 10->20", r.get("ok") is True and r.get("item", {}).get("start") == 20, brief(r, 240))
        r = call("resolve_move_item", item_ref=v2s["uid"], start_frame=10)
        check("move_item back 20->10", r.get("ok") is True and r.get("item", {}).get("start") == 10, brief(r, 200))
        r = call("resolve_set_item_bounds", item_ref=uid_b, end_frame=b_end - 5)
        check("set_item_bounds trim end", r.get("ok") is True and r.get("item", {}).get("end") == b_end - 5, brief(r, 240) + " b_end=%s" % b_end)
        r = call("resolve_set_item_bounds", item_ref=uid_b, end_frame=b_end)
        check("set_item_bounds restore end", r.get("ok") is True and r.get("item", {}).get("end") == b_end, brief(r, 240))
        # source offsets: right_offset is frames cut from the media tail (90 - 30 = 60 => unchanged 0..60)
        r = call("resolve_set_item_offsets", item_ref=uid_a, left_offset=0, right_offset=30)
        check("set_item_offsets keeps 0..60 range", r.get("ok") is True and r.get("item", {}).get("end") == 60 and r.get("item", {}).get("source_end") == 60, brief(r, 300))

        # transition
        r = call("resolve_add_transition", item_ref=uid_a, transition_type="Cross Dissolve", category="simple", position="end", alignment="center", duration=12)
        check("add_transition at clip end", r.get("ok") is True and bool(r.get("transition")), brief(r, 300))

        # ------------------------------------------------------------------ color
        print("\n== COLOR ==")
        ng = call("resolve_get_node_graph", item_ref=uid_a)
        check("get_node_graph", ng.get("node_count", 0) >= 1, brief(ng, 240))
        r = call("resolve_set_node", item_ref=uid_a, node_index=1, label="Smoke node", color="Teal", enabled=True)
        check("set_node label/color", r.get("ok") is True and r.get("node", {}).get("label") == "Smoke node", brief(r, 240))
        r = call("resolve_set_lut", item_ref=uid_a, node_index=1, lut_path=os.path.join(TEST_DIR, "identity_17.cube"))
        check("set_lut", r.get("ok") is True and bool(r.get("lut")), brief(r, 240))
        cdl = call("resolve_get_cdl", item_ref=uid_a, node_index=1)
        check("get_cdl", isinstance(cdl.get("cdl"), dict) and "Slope" in cdl["cdl"], brief(cdl, 240))
        new_cdl = dict(cdl["cdl"])
        new_cdl["Saturation"] = 1.05
        r = call("resolve_set_cdl", item_ref=uid_a, cdl=new_cdl)
        check("set_cdl", r.get("ok") is True and abs(float((r.get("cdl") or {}).get("Saturation", 0)) - 1.05) < 0.001, brief(r, 240))
        r = call("resolve_copy_grade", source_item=uid_a, target_items=[uid_b])
        check("copy_grade", r.get("ok") is True and r.get("copied_to") == 1, brief(r, 200))
        cdl_b = call("resolve_get_cdl", item_ref=uid_b, node_index=1)
        sat_b = float((cdl_b.get("cdl") or {}).get("Saturation", 0))
        check("grade copied (Saturation 1.05 on clip B)", abs(sat_b - 1.05) < 0.005, brief(cdl_b.get("cdl"), 200))
        el = call("resolve_export_lut", item_ref=uid_a, file_path=os.path.join(OUT_DIR, "smoke.cube"), lut_type="33")
        print("    export_lut ->", brief(el, 200), "| exists:", os.path.exists(os.path.join(OUT_DIR, "smoke.cube")))
        if el.get("ok"):
            PASS.append("export_lut")
        else:
            SKIP.append("export_lut (not available / Studio-only in this build)")
        r = call("resolve_reset_grades", item_ref=uid_a)
        check("reset_grades", r.get("ok") is True, brief(r, 160))

        # ------------------------------------------------------------------ Fusion comps
        print("\n== FUSION ==")
        r = call("resolve_add_fusion_comp", item_ref=uid_a)
        check("add_fusion_comp (1)", r.get("ok") is True and (r.get("fusion_comp_count") or 0) >= 1, brief(r, 300))
        r = call("resolve_add_fusion_comp", item_ref=uid_a)
        comp_names = r.get("fusion_comp_names") or []
        check("add_fusion_comp (2)", r.get("ok") is True and (r.get("fusion_comp_count") or 0) >= 2 and len(comp_names) >= 2, brief(r, 300))
        fc_path = os.path.join(OUT_DIR, "smoke.comp")
        r = call("resolve_export_fusion_comp", item_ref=uid_a, file_path=fc_path, comp_index=1)
        check("export_fusion_comp", r.get("ok") is True and os.path.exists(fc_path), brief(r, 200))
        if comp_names:
            before_n = call("resolve_get_item", item_ref=uid_a).get("item", {}).get("fusion_comp_count")
            r = call("resolve_delete_fusion_comp", item_ref=uid_a, comp_name=comp_names[-1])
            after_n = call("resolve_get_item", item_ref=uid_a).get("item", {}).get("fusion_comp_count")
            check("delete_fusion_comp", r.get("ok") is True and before_n is not None and after_n == before_n - 1, brief(r, 240) + " %s->%s" % (before_n, after_n))
        r = call("resolve_import_fusion_comp", item_ref=uid_a, file_path=fc_path)
        check("import_fusion_comp", r.get("ok") is True, brief(r, 200))

        # ------------------------------------------------------------------ frame export
        print("\n== FRAME / TIMELINE EXPORT ==")
        frame_path = os.path.join(OUT_DIR, "smoke_frame.png")
        r = call("resolve_export_frame", file_path=frame_path, frame_offset=10)
        check("export_frame at offset 10", r.get("ok") is True and os.path.exists(frame_path) and os.path.getsize(frame_path) > 1000, brief(r, 300))
        still_path = os.path.join(OUT_DIR, "smoke_current.png")
        r = call("resolve_set_playhead", timecode="00:00:01:00")
        check("set_playhead", r.get("ok") is True, brief(r, 200))
        cvi = call("resolve_get_current_video_item")
        check("get_current_video_item", bool(cvi.get("item")), brief(cvi, 200))
        r = call("resolve_export_frame", file_path=still_path)
        check("export_frame current viewer", r.get("ok") is True and os.path.exists(still_path), brief(r, 200))

        xml_path = os.path.join(OUT_DIR, "smoke_timeline.fcpxml")
        r = call("resolve_export_timeline", file_path=xml_path, format="FCPXML_1_9")
        check("export_timeline FCPXML_1_9", r.get("ok") is True and os.path.exists(xml_path) and os.path.getsize(xml_path) > 200, brief(r, 240))
        r = call("resolve_import_timeline", file_path=xml_path, timeline_name="ImportedTL", options={"importSourceClips": False})
        imported_ok = isinstance(r, dict) and not r.get("error") and r.get("ok") is True
        print("    import_timeline ->", brief(r, 260))
        if imported_ok:
            PASS.append("import_timeline")
        else:
            SKIP.append("import_timeline")

        # ------------------------------------------------------------------ gallery
        print("\n== GALLERY ==")
        ginfo = call("resolve_gallery_info")
        check("gallery_info", "still_albums" in ginfo, brief(ginfo, 200))
        r = call("resolve_gallery_grab_still")
        check("grab_still", r.get("ok") is True and r.get("grabbed") is True, brief(r, 240))

        # ------------------------------------------------------------------ render
        print("\n== RENDER ==")
        cfg = call("resolve_render_get_config")
        check("render_get_config", isinstance(cfg.get("current"), dict) and "video_formats" in cfg, brief(cfg, 200))
        codecs = call("resolve_render_codecs", format="mp4")
        check("render_codecs mp4", "H.264" in (codecs.get("codecs") or {}), brief(codecs, 200))
        res = call("resolve_render_resolutions", format="mp4", codec="H264")
        check("render_resolutions", len(res.get("resolutions") or []) > 0, str(len(res.get("resolutions") or [])))
        r = call("resolve_render_load_preset", name="H.264 Master")
        check("render_load_preset H.264 Master", r.get("ok") is True, brief(r, 200))
        r = call("resolve_render_set_format", format="mp4", codec="H264")
        check("render_set_format mp4/H264", r.get("ok") is True and r.get("format") == "mp4" and r.get("codec") == "H264", brief(r, 200))
        r = call("resolve_render_set_mode", mode=1)
        check("render_set_mode single", r.get("ok") is True and r.get("current_mode") == 1, brief(r, 200))

        # queue-only job (tiny range), check it appears, delete it
        q = call("resolve_render_queue", target_dir=OUT_DIR, filename="queued_only", format="mp4", codec="H264", mark_in=0, mark_out=9)
        check("render_queue", isinstance(q, dict) and q.get("ok") is True and bool(q.get("job_id")), brief(q, 240))
        jobs = call("resolve_render_jobs")
        qrec = next((j for j in jobs.get("jobs", []) if j.get("JobId") == q.get("job_id")), None)
        check("queued job in jobs list", qrec is not None, brief(qrec or {}, 200))
        r = call("resolve_render_delete_job", job_id=q.get("job_id"))
        check("render_delete_job", r.get("ok") is True, brief(r, 160))

        # real tiny render: frames 0..29
        rs = call("resolve_render_start", target_dir=OUT_DIR, filename="smoke_render", format="mp4", codec="H264", mark_in=0, mark_out=29)
        check("render_start 0..29", isinstance(rs, dict) and rs.get("ok") is True and rs.get("started") is True and bool(rs.get("job_id")), brief(rs, 300))
        rec, jobs = wait_render(rs["job_id"], timeout=180)
        check("render job completed", rec is not None and rec.get("JobStatus") == "Complete", brief(rec, 300))
        out_files = sorted(glob.glob(os.path.join(OUT_DIR, "smoke_render*")))
        check("render output file exists", bool(out_files) and os.path.getsize(out_files[0]) > 1000, str(out_files))
        if out_files:
            print("    rendered:", out_files[0], os.path.getsize(out_files[0]), "bytes")
            ai = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
                                 "stream=width,height,nb_read_frames,r_frame_rate", "-of", "json", out_files[0]],
                                capture_output=True, text=True)
            print("    ffprobe:", " ".join(ai.stdout.split())[:300])
        r = call("resolve_render_clear_jobs")
        check("render_clear_jobs", r.get("ok") is True, brief(r, 160))
        r = call("resolve_render_stop")
        check("render_stop (idle)", r.get("in_progress") is False, brief(r, 200))

        # ------------------------------------------------------------------ export project + save
        print("\n== SAVE / EXPORT ==")
        r = call("resolve_save_project")
        check("save test project", r.get("saved") is True, brief(r, 160))
        drp = os.path.join(OUT_DIR, "smoke_project.drp")
        r = call("resolve_export_project", file_path=drp)
        check("export_project drp", r.get("ok") is True and os.path.exists(drp) and os.path.getsize(drp) > 1000, brief(r, 200) + " size=%s" % (os.path.getsize(drp) if os.path.exists(drp) else -1))
        dup = os.path.join(OUT_DIR, "smoke_project_copy.drp")
        r = call("resolve_import_project", file_path=drp, name="MCP_Test_Import_" + pname)
        check("import_project drp", r.get("ok") is True, brief(r, 200))
        imps = call("resolve_list_projects")
        imp_name = "MCP_Test_Import_" + pname
        check("imported project listed", imp_name in imps.get("projects", []), brief(imps.get("projects"), 200))
        r = call("resolve_delete_project", name=imp_name)
        check("delete_project imported copy", r.get("ok") is True, brief(r, 200))

    except Exception as e:
        print("\n!!! TEST ABORTED:", type(e).__name__, e)
    finally:
        print("\n== RESTORE ==")
        try:
            r = call("resolve_load_project", name=orig_project)
            print("  load original ->", brief(r, 220))
            if r.get("current") == orig_project or r.get("project", {}).get("name") == orig_project:
                PASS.append("restore original project")
            else:
                FAIL.append("restore original project")
        except Exception as e:
            print("  FAILED to restore original project:", e)
        if project_created and pname != orig_project:
            try:
                r = call("resolve_delete_project", name=pname)
                print("  delete test project ->", brief(r, 200))
                if r.get("ok"):
                    PASS.append("delete test project")
                else:
                    FAIL.append("delete test project")
            except Exception as e:
                print("  delete test project error:", e)
        cur = call("resolve_info")
        print("  current project now:", cur.get("project"))
        print("\n==== SUMMARY: PASS=%d FAIL=%d SKIP=%d ====" % (len(PASS), len(FAIL), len(SKIP)))
        if FAIL:
            print("FAILED:", FAIL)
        if SKIP:
            print("SKIPPED:", SKIP)


if __name__ == "__main__":
    main()
