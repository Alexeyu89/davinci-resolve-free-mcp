-- Timeline listing, creation, settings, tracks, markers, export/import.

--@timelines_list
function sw_list_timelines()
  local p = sw_project()
  local count = sw_timeline_count(p)
  local cur = sw_try(function() return p:GetCurrentTimeline() end)
  local cur_name = cur and sw_try(function() return cur:GetName() end) or nil
  local list = {}
  for i = 1, count do
    local tl = p:GetTimelineByIndex(i)
    if tl then
      local rec = { index = i }
      rec.name = sw_try(function() return tl:GetName() end)
      rec.uid = sw_try(function() return tl:GetUniqueId() end)
      rec.start_frame = sw_try(function() return tl:GetStartFrame() end)
      rec.end_frame = sw_try(function() return tl:GetEndFrame() end)
      rec.start_timecode = sw_try(function() return tl:GetStartTimecode() end)
      rec.video_tracks = tonumber(sw_try(function() return tl:GetTrackCount('video') end)) or 0
      rec.audio_tracks = tonumber(sw_try(function() return tl:GetTrackCount('audio') end)) or 0
      rec.subtitle_tracks = tonumber(sw_try(function() return tl:GetTrackCount('subtitle') end)) or 0
      rec.current = (rec.name ~= nil and rec.name == cur_name) or false
      list[#list + 1] = rec
    end
  end
  return sw_json({ project = sw_try(function() return p:GetName() end), count = #list, timelines = list })
end

--@timelines_create
function sw_create_timeline(name, timecode)
  local p = sw_project()
  local mp = sw_mp(p)
  local tname = name
  if tname == nil or tostring(tname) == '' then
    local okd, d = pcall(os.date, '%H%M%S')
    tname = 'Timeline ' .. (okd and d or tostring(os.time()))
  end
  tname = tostring(tname)
  local tc = timecode
  if tc ~= nil and tostring(tc) == '' then tc = nil end
  local ok, tl
  if tc then
    ok, tl = pcall(function() return mp:CreateEmptyTimeline(tname, tostring(tc)) end)
  else
    ok, tl = pcall(function() return mp:CreateEmptyTimeline(tname) end)
  end
  if not ok then sw_fail(tostring(tl)) end
  if not tl then
    sw_fail('CreateEmptyTimeline failed (name "' .. tname .. '" may already exist or contain invalid characters)')
  end
  pcall(function() p:GetProjectManager():SetCurrentTimeline(tl) end)
  if tc == nil then pcall(function() tl:SetStartTimecode('00:00:00:00') end) end
  sw_wait(0.25)
  local rec = {}
  rec.ok = true
  rec.name = sw_try(function() return tl:GetName() end)
  rec.uid = sw_try(function() return tl:GetUniqueId() end)
  rec.start_frame = sw_try(function() return tl:GetStartFrame() end)
  rec.end_frame = sw_try(function() return tl:GetEndFrame() end)
  rec.start_timecode = sw_try(function() return tl:GetStartTimecode() end)
  rec.video_tracks = tonumber(sw_try(function() return tl:GetTrackCount('video') end)) or 0
  rec.audio_tracks = tonumber(sw_try(function() return tl:GetTrackCount('audio') end)) or 0
  return sw_json(rec)
end

--@timelines_manage
function sw_duplicate_timeline(name, timeline)
  if not name or tostring(name) == '' then sw_fail('New timeline name is required') end
  local p = sw_project()
  local tl = sw_get_timeline_obj(timeline, p)
  local ok, res = pcall(function() return tl:DuplicateTimeline(tostring(name)) end)
  if not ok then sw_fail(tostring(res)) end
  if not res then sw_fail('DuplicateTimeline failed (name may already exist)') end
  sw_wait(0.25)
  return sw_json({ ok = true, source = sw_try(function() return tl:GetName() end), timeline = sw_ser_timeline(res, { include_items = false }) })
end

function sw_delete_timelines(timelines)
  if type(timelines) ~= 'table' or #timelines == 0 then sw_fail('timelines must be a non-empty list of names or indices') end
  local p = sw_project()
  local mp = sw_mp(p)
  local objs = {}
  local names = {}
  for _, spec in ipairs(timelines) do
    local tl = sw_get_timeline_obj(spec, p)
    objs[#objs + 1] = tl
    names[#names + 1] = sw_try(function() return tl:GetName() end)
  end
  local ok, res = pcall(function() return mp:DeleteTimelines(objs) end)
  if not ok then sw_fail(tostring(res)) end
  sw_wait(0.25)
  return sw_json({ ok = (res and true or false), deleted = names, remaining = sw_timeline_count(p) })
end

function sw_set_current_timeline(timeline)
  local p = sw_project()
  local tl = sw_get_timeline_obj(timeline, p)
  local ok, res = pcall(function() return p:GetProjectManager():SetCurrentTimeline(tl) end)
  if not ok then sw_fail(tostring(res)) end
  sw_wait(0.2)
  return sw_json({
    ok = (res and true or false),
    current_timeline = sw_try(function() local c = p:GetCurrentTimeline(); return c and c:GetName() or nil end),
  })
end

function sw_rename_timeline(new_name, timeline)
  if not new_name or tostring(new_name) == '' then sw_fail('new_name is required') end
  local p = sw_project()
  local tl = sw_get_timeline_obj(timeline, p)
  local old = sw_try(function() return tl:GetName() end)
  local ok, res = pcall(function() return tl:SetName(tostring(new_name)) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), old_name = old, new_name = new_name })
end

--@timelines_get
function sw_get_timeline(timeline, include_items)
  local p = sw_project()
  local tl = sw_get_timeline_obj(timeline, p)
  local inc = true
  if include_items == false or include_items == 0 or include_items == '0' then inc = false end
  local info = sw_ser_timeline(tl, { include_items = inc, include_markers = true, include_settings = false })
  local cur = sw_try(function() return p:GetCurrentTimeline() end)
  info.current = (cur ~= nil and sw_try(function() return cur:GetName() end) == info.name) or false
  info.project = sw_try(function() return p:GetName() end)
  return sw_json(info)
end

function sw_get_timeline_settings(timeline)
  local tl = sw_get_timeline_obj(timeline)
  local s = sw_try(function() return tl:GetSettings() end)
  if type(s) ~= 'table' then sw_fail('Timeline:GetSettings() is not available') end
  local out = {}
  local n = 0
  for k, v in pairs(s) do
    if type(k) == 'string' and k:sub(1, 2) ~= '__' then out[k] = v; n = n + 1 end
  end
  return sw_json({ timeline = sw_try(function() return tl:GetName() end), count = n, settings = out })
end

function sw_set_timeline_settings(settings, timeline)
  if type(settings) ~= 'table' then sw_fail('settings must be an object of key/value pairs') end
  local tl = sw_get_timeline_obj(timeline)
  local norm = sw_normalize_settings(settings)
  local ok, res = pcall(function() return tl:SetSettings(norm) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({
    ok = (res and true or false),
    timeline = sw_try(function() return tl:GetName() end),
    note = (res and nil) or 'Timeline:SetSettings returned false (timeline settings other than useCustomSettings require useCustomSettings=1 first)',
  })
end

function sw_set_timeline_start_timecode(timecode, timeline)
  if not timecode or tostring(timecode) == '' then sw_fail('timecode is required') end
  local tl = sw_get_timeline_obj(timeline)
  local ok, res = pcall(function() return tl:SetStartTimecode(tostring(timecode)) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), start_timecode = sw_try(function() return tl:GetStartTimecode() end) })
end

--@timelines_tracks
function sw_add_track(kind, count, subtype, timeline)
  local p = sw_project()
  local tl = sw_get_timeline_obj(timeline, p)
  local k = string.lower(tostring(kind or 'video'))
  if k == 'v' then k = 'video' elseif k == 'a' then k = 'audio' elseif k == 's' then k = 'subtitle' end
  if k ~= 'video' and k ~= 'audio' and k ~= 'subtitle' then sw_fail('kind must be video, audio or subtitle') end
  local n = tonumber(count) or 1
  local added = 0
  local sub = subtype
  if sub ~= nil and tostring(sub) == '' then sub = nil end
  for _ = 1, n do
    local ok, res
    if sub then
      ok, res = pcall(function() return tl:AddTrack(k, tostring(sub)) end)
    else
      ok, res = pcall(function() return tl:AddTrack(k) end)
    end
    if ok and res then added = added + 1 end
  end
  return sw_json({
    ok = (added == n),
    added = added,
    requested = n,
    kind = k,
    video_tracks = tonumber(sw_try(function() return tl:GetTrackCount('video') end)) or 0,
    audio_tracks = tonumber(sw_try(function() return tl:GetTrackCount('audio') end)) or 0,
    subtitle_tracks = tonumber(sw_try(function() return tl:GetTrackCount('subtitle') end)) or 0,
  })
end

function sw_delete_track(kind, index, timeline)
  local tl = sw_get_timeline_obj(timeline)
  local k = string.lower(tostring(kind or ''))
  if k == 'v' then k = 'video' elseif k == 'a' then k = 'audio' elseif k == 's' then k = 'subtitle' end
  if k ~= 'video' and k ~= 'audio' and k ~= 'subtitle' then sw_fail('kind must be video, audio or subtitle') end
  local idx = tonumber(index)
  if not idx then sw_fail('track index is required (1-based)') end
  local ok, res = pcall(function() return tl:DeleteTrack(k, idx) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({
    ok = (res and true or false),
    video_tracks = tonumber(sw_try(function() return tl:GetTrackCount('video') end)) or 0,
    audio_tracks = tonumber(sw_try(function() return tl:GetTrackCount('audio') end)) or 0,
  })
end

function sw_set_track(kind, index, name, enabled, locked, timeline)
  local tl = sw_get_timeline_obj(timeline)
  local k = string.lower(tostring(kind or ''))
  if k == 'v' then k = 'video' elseif k == 'a' then k = 'audio' elseif k == 's' then k = 'subtitle' end
  if k ~= 'video' and k ~= 'audio' and k ~= 'subtitle' then sw_fail('kind must be video, audio or subtitle') end
  local idx = tonumber(index)
  if not idx then sw_fail('track index is required (1-based)') end
  local out = { ok = true }
  if name ~= nil then
    local o, r = pcall(function() return tl:SetTrackName(k, idx, tostring(name)) end)
    out.name_set = (o and r) and true or false
    if not out.name_set then out.ok = false end
  end
  if enabled ~= nil then
    local val = (enabled == true or enabled == 1 or enabled == '1')
    local o, r = pcall(function() return tl:SetTrackEnable(k, idx, val) end)
    out.enabled_set = (o and r) and true or false
    if not out.enabled_set then out.ok = false end
  end
  if locked ~= nil then
    local val = (locked == true or locked == 1 or locked == '1')
    local o, r = pcall(function() return tl:SetTrackLock(k, idx, val) end)
    out.locked_set = (o and r) and true or false
    if not out.locked_set then out.ok = false end
  end
  out.name = sw_try(function() return tl:GetTrackName(k, idx) end)
  out.enabled = sw_try(function() return tl:GetIsTrackEnabled(k, idx) end)
  out.locked = sw_try(function() return tl:GetIsTrackLocked(k, idx) end)
  return sw_json(out)
end

--@timelines_markers
function sw_get_markers(timeline)
  local tl = sw_get_timeline_obj(timeline)
  local base = tonumber(sw_try(function() return tl:GetStartFrame() end)) or 0
  local markers = sw_markers_array(tl)
  for _, m in ipairs(markers) do
    m.frame = m.frame - base
    m.absolute_frame = m.frame + base
  end
  return sw_json({ timeline = sw_try(function() return tl:GetName() end), count = #markers, markers = markers })
end

function sw_add_marker(frame, name, note, color, duration, custom_data, timeline)
  local tl = sw_get_timeline_obj(timeline)
  local base = tonumber(sw_try(function() return tl:GetStartFrame() end)) or 0
  local f = tonumber(frame)
  if f == nil then sw_fail('frame (0-based offset from timeline start) is required') end
  local dur = math.max(1, tonumber(duration) or 1)
  local cd = (custom_data ~= nil and tostring(custom_data) ~= '') and tostring(custom_data) or nil
  local ok, res
  if cd then
    ok, res = pcall(function() return tl:AddMarker(base + f, color or 'Blue', name or '', note or '', dur, cd) end)
  else
    ok, res = pcall(function() return tl:AddMarker(base + f, color or 'Blue', name or '', note or '', dur) end)
  end
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), frame = f, absolute_frame = base + f, name = name or '', color = color or 'Blue' })
end

function sw_delete_markers(frame, color, custom_data, timeline)
  local tl = sw_get_timeline_obj(timeline)
  local base = tonumber(sw_try(function() return tl:GetStartFrame() end)) or 0
  local ok, res, what
  if frame ~= nil then
    local f = tonumber(frame)
    if not f then sw_fail('frame must be a number') end
    what = 'frame'
    ok, res = pcall(function() return tl:DeleteMarkerAtFrame(base + f) end)
  elseif custom_data ~= nil and tostring(custom_data) ~= '' then
    what = 'custom_data'
    ok, res = pcall(function() return tl:DeleteMarkerByCustomData(tostring(custom_data)) end)
  elseif color ~= nil and tostring(color) ~= '' then
    what = 'color'
    ok, res = pcall(function() return tl:DeleteMarkersByColor(tostring(color)) end)
  else
    sw_fail('Specify frame, color (use "All" for every marker) or custom_data')
  end
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), by = what })
end

--@timelines_playhead
function sw_set_playhead(timecode, timeline)
  if not timecode or tostring(timecode) == '' then sw_fail('timecode is required, e.g. "00:00:10:00"') end
  local tl = sw_get_timeline_obj(timeline)
  local ok, res = pcall(function() return tl:SetCurrentTimecode(tostring(timecode)) end)
  if not ok then sw_fail(tostring(res)) end
  sw_wait(0.08)
  return sw_json({ ok = (res and true or false), timecode = tostring(timecode), current = sw_try(function() return tl:GetCurrentTimecode() end) })
end

function sw_get_current_video_item(timeline)
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_try(function() return tl:GetCurrentVideoItem() end)
  if not it then return sw_json({ item = nil }) end
  return sw_json({ item = sw_ser_item_brief(it), timeline = sw_try(function() return tl:GetName() end) })
end

--@timelines_insert
function sw_insert_generator(kind, name, timeline)
  local tl = sw_get_timeline_obj(timeline)
  local k = string.lower(tostring(kind or ''))
  local nm = name and tostring(name) or ''
  local ok, it
  if k == 'generator' then
    if nm == '' then sw_fail('name is required for generator') end
    ok, it = pcall(function() return tl:InsertGeneratorIntoTimeline(nm) end)
  elseif k == 'fusion_generator' then
    if nm == '' then sw_fail('name is required for fusion_generator') end
    ok, it = pcall(function() return tl:InsertFusionGeneratorIntoTimeline(nm) end)
  elseif k == 'fusion_composition' then
    ok, it = pcall(function() return tl:InsertFusionCompositionIntoTimeline() end)
  elseif k == 'ofx_generator' then
    if nm == '' then sw_fail('name is required for ofx_generator') end
    ok, it = pcall(function() return tl:InsertOFXGeneratorIntoTimeline(nm) end)
  elseif k == 'title' then
    if nm == '' then sw_fail('name is required for title') end
    ok, it = pcall(function() return tl:InsertTitleIntoTimeline(nm) end)
  elseif k == 'fusion_title' then
    if nm == '' then sw_fail('name is required for fusion_title') end
    ok, it = pcall(function() return tl:InsertFusionTitleIntoTimeline(nm) end)
  else
    sw_fail('kind must be one of: generator, fusion_generator, fusion_composition, ofx_generator, title, fusion_title')
  end
  if not ok then sw_fail(tostring(it)) end
  if not it then sw_fail('Insert failed: generator/title "' .. nm .. '" was not found or cannot be inserted at the playhead') end
  sw_wait(0.15)
  return sw_json({ ok = true, kind = k, item = sw_ser_item_brief(it) })
end

--@timelines_export
function sw_const_by_name(name, fallback)
  local r = sw_resolve()
  local ok, v = pcall(function() return r[name] end)
  if ok and v ~= nil then return v end
  return fallback
end

function sw_export_timeline(file_path, export_format, subtype, timeline)
  if not file_path or tostring(file_path) == '' then sw_fail('file_path is required') end
  local tl = sw_get_timeline_obj(timeline)
  local fmt_name = string.upper(tostring(export_format or 'FCPXML_1_9'))
  fmt_name = fmt_name:gsub('%-', '_'):gsub('%.', '_')
  local types = {
    AAF = 'EXPORT_AAF', DRT = 'EXPORT_DRT', EDL = 'EXPORT_EDL',
    FCP_7_XML = 'EXPORT_FCP_7_XML', XML = 'EXPORT_FCP_7_XML', FCPXML = 'EXPORT_FCPXML_1_10',
    FCPXML_1_8 = 'EXPORT_FCPXML_1_8', FCPXML_1_9 = 'EXPORT_FCPXML_1_9', FCPXML_1_10 = 'EXPORT_FCPXML_1_10',
    HDR_10_PROFILE_A = 'EXPORT_HDR_10_PROFILE_A', HDR_10_PROFILE_B = 'EXPORT_HDR_10_PROFILE_B',
    TEXT_CSV = 'EXPORT_TEXT_CSV', CSV = 'EXPORT_TEXT_CSV', TEXT_TAB = 'EXPORT_TEXT_TAB', TAB = 'EXPORT_TEXT_TAB',
    DOLBY_VISION_VER_2_9 = 'EXPORT_DOLBY_VISION_VER_2_9', DOLBY_VISION_VER_4_0 = 'EXPORT_DOLBY_VISION_VER_4_0',
    DOLBY_VISION_VER_5_1 = 'EXPORT_DOLBY_VISION_VER_5_1', OTIO = 'EXPORT_OTIO',
    ALE = 'EXPORT_ALE', ALE_CDL = 'EXPORT_ALE_CDL',
  }
  local cname = types[fmt_name]
  if not cname then sw_fail('Unknown export format: ' .. tostring(export_format)) end
  local type_const = sw_const_by_name(cname)
  if type_const == nil then sw_fail('Resolve constant ' .. cname .. ' is not available in this Resolve version') end
  local sub_const = 0
  if subtype ~= nil and tostring(subtype) ~= '' then
    local sn = string.upper(tostring(subtype)):gsub('%-', '_'):gsub('%.', '_')
    local subs = { NONE = 'EXPORT_NONE', AAF_NEW = 'EXPORT_AAF_NEW', AAF_EXISTING = 'EXPORT_AAF_EXISTING', CDL = 'EXPORT_CDL', SDL = 'EXPORT_SDL', MISSING_CLIPS = 'EXPORT_MISSING_CLIPS' }
    local sname = subs[sn]
    if not sname then sw_fail('Unknown export subtype: ' .. tostring(subtype)) end
    local sc = sw_const_by_name(sname)
    if sc == nil then sw_fail('Resolve constant ' .. sname .. ' is not available') end
    sub_const = sc
  elseif cname == 'EXPORT_AAF' then
    sub_const = sw_const_by_name('EXPORT_AAF_NEW', 0)
  end
  local ok, res = pcall(function() return tl:Export(tostring(file_path), type_const, sub_const) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), file_path = file_path, format = fmt_name, timeline = sw_try(function() return tl:GetName() end) })
end

--@timelines_import
function sw_import_timeline(file_path, timeline_name, options)
  if not file_path or tostring(file_path) == '' then sw_fail('file_path is required') end
  local p = sw_project()
  local mp = sw_mp(p)
  local opts = {}
  if type(options) == 'table' then
    for k, v in pairs(options) do opts[k] = v end
  end
  if timeline_name ~= nil and tostring(timeline_name) ~= '' then opts.timelineName = tostring(timeline_name) end
  local ok, tl
  if next(opts) ~= nil then
    ok, tl = pcall(function() return mp:ImportTimelineFromFile(tostring(file_path), opts) end)
  else
    ok, tl = pcall(function() return mp:ImportTimelineFromFile(tostring(file_path)) end)
  end
  if not ok then sw_fail(tostring(tl)) end
  if not tl then sw_fail('ImportTimelineFromFile failed for: ' .. tostring(file_path)) end
  sw_wait(0.3)
  return sw_json({ ok = true, file_path = file_path, timeline = sw_ser_timeline(tl, { include_items = false, include_markers = false }) })
end
