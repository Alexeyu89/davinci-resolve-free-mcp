-- Timeline item operations: inspect, append, move, trim, properties, markers, transitions, Fusion comps, effects.

--@items_helpers
function sw_bool(v, default)
  if v == nil then return default end
  if v == true or v == 1 or v == '1' or v == 'true' then return true end
  if v == false or v == 0 or v == '0' or v == 'false' then return false end
  return default
end

function sw_kind(kind)
  local k = string.lower(tostring(kind or ''))
  if k == 'v' then k = 'video' elseif k == 'a' then k = 'audio' elseif k == 's' then k = 'subtitle' end
  if k ~= 'video' and k ~= 'audio' and k ~= 'subtitle' then
    sw_fail('kind must be video, audio or subtitle (or V/A/S)')
  end
  return k
end

--@items_get
function sw_get_items(track_type, track_index, timeline)
  local tl = sw_get_timeline_obj(timeline)
  if track_type ~= nil and track_index ~= nil then
    local tt = sw_kind(track_type)
    local ti = tonumber(track_index)
    if not ti then sw_fail('track_index must be a number (1-based)') end
    local out = {}
    for i, it in ipairs(sw_timeline_items(tl, tt, ti)) do
      local r = sw_ser_item_brief(it)
      r.index = i - 1
      r.track = sw_track_label(tt, ti)
      out[#out + 1] = r
    end
    return sw_json({ timeline = sw_try(function() return tl:GetName() end), track = sw_track_label(tt, ti), type = tt, index = ti, count = #out, items = out })
  end
  local tracks = {}
  for _, tt in ipairs({ 'video', 'audio', 'subtitle' }) do
    local cnt = tonumber(sw_try(function() return tl:GetTrackCount(tt) end)) or 0
    for i = 1, cnt do
      local out = {}
      for idx, it in ipairs(sw_timeline_items(tl, tt, i)) do
        local r = sw_ser_item_brief(it)
        r.index = idx - 1
        r.track = sw_track_label(tt, i)
        out[#out + 1] = r
      end
      tracks[#tracks + 1] = { track = sw_track_label(tt, i), type = tt, index = i, count = #out, items = out }
    end
  end
  return sw_json({ timeline = sw_try(function() return tl:GetName() end), tracks = tracks })
end

function sw_get_item(item_ref, timeline)
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  return sw_json({ timeline = sw_try(function() return tl:GetName() end), item = sw_ser_item_full(it), timeline_start_frame = tonumber(sw_try(function() return tl:GetStartFrame() end)) or 0 })
end

--@items_append
function sw_append_batch(clips, timeline)
  local p = sw_project()
  if timeline ~= nil and tostring(timeline) ~= '' then
    local tl0 = sw_get_timeline_obj(timeline, p)
    pcall(function() p:GetProjectManager():SetCurrentTimeline(tl0) end)
    sw_wait(0.1)
  end
  local tl = sw_current_timeline(p)
  local mp = sw_mp(p)
  local base = tonumber(sw_try(function() return tl:GetStartFrame() end)) or 0
  local idx = sw_build_index(p)
  local results, errors = {}, {}
  for i, s in ipairs(clips or {}) do
    local ok, res = pcall(function()
      if type(s) ~= 'table' then sw_fail('each clip spec must be an object') end
      local q = s.clip or s.query or s.media
      if q == nil or tostring(q) == '' then sw_fail('clip is required') end
      local rec = sw_find_clip_rec(q, p, idx)
      local track = s.track or 'V1'
      local tt, ti = sw_parse_track(track)
      local mt = s.media_type
      if mt == nil then mt = (tt == 'video') and 1 or 2 end
      local info = { mediaPoolItem = rec.clip, trackIndex = ti, mediaType = tonumber(mt) }
      if (s.start_frame ~= nil) ~= (s.end_frame ~= nil) then
        sw_fail('start_frame and end_frame define a source sub-range (end exclusive) and must be provided together')
      end
      if s.start_frame ~= nil then info.startFrame = tonumber(s.start_frame) end
      if s.end_frame ~= nil then info.endFrame = tonumber(s.end_frame) end
      if s.record_frame ~= nil then info.recordFrame = base + tonumber(s.record_frame) end
      local okc, cres = pcall(function() return mp:AppendToTimeline({ info }) end)
      if not okc then sw_fail(tostring(cres)) end
      if type(cres) ~= 'table' or cres[1] == nil then sw_fail('AppendToTimeline returned no item') end
      local it = cres[1]
      local brec = sw_ser_item_brief(it)
      brec.index = i - 1
      brec.track = sw_track_label(tt, ti)
      brec.clip_query = tostring(q)
      return brec
    end)
    if ok then
      results[#results + 1] = res
    else
      errors[#errors + 1] = {
        index = i - 1,
        clip = type(s) == 'table' and tostring(s.clip or s.query or s.media or '') or tostring(s),
        error = tostring(res),
      }
    end
  end
  return {
    ok = (#errors == 0),
    appended = #results,
    requested = #(clips or {}),
    items = results,
    errors = errors,
    timeline = sw_try(function() return tl:GetName() end),
  }
end

function sw_append_clips(clips, timeline)
  if type(clips) ~= 'table' or #clips == 0 then sw_fail('clips must be a non-empty list of clip specs') end
  return sw_json(sw_append_batch(clips, timeline))
end

function sw_append_clip(clip, track, record_frame, start_frame, end_frame, media_type, timeline)
  if clip == nil or tostring(clip) == '' then sw_fail('clip is required') end
  local spec = {
    clip = clip, track = track or 'V1', record_frame = record_frame,
    start_frame = start_frame, end_frame = end_frame, media_type = media_type,
  }
  local res = sw_append_batch({ spec }, timeline)
  res.track = track or 'V1'
  res.record_frame = record_frame
  return sw_json(res)
end

--@items_delete
function sw_delete_items(items, ripple, timeline)
  if type(items) ~= 'table' or #items == 0 then sw_fail('items must be a non-empty list of item references (e.g. "V1:0" or unique id)') end
  local tl = sw_get_timeline_obj(timeline)
  local objs, errors = {}, {}
  for i, ref in ipairs(items) do
    local ok, it = pcall(sw_item_from_ref, ref, tl)
    if ok and it then objs[#objs + 1] = it
    else errors[#errors + 1] = { index = i - 1, ref = tostring(ref), error = tostring(it) } end
  end
  if #objs == 0 then sw_fail('No valid items found to delete: ' .. (errors[1] and errors[1].error or '')) end
  local do_ripple = sw_bool(ripple, true)
  local ok, res = pcall(function() return tl:DeleteClips(objs, do_ripple) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), deleted = #objs, ripple = do_ripple, errors = errors })
end

--@items_edit
function sw_move_item(item_ref, track, start_frame, move_linked, timeline)
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local pos = {}
  if track ~= nil and tostring(track) ~= '' then
    local _, ti = sw_parse_track(track)
    pos.trackIndex = ti
  end
  if start_frame ~= nil then
    local sf = tonumber(start_frame)
    if not sf then sw_fail('start_frame must be a number (absolute timeline frame)') end
    pos.startFrame = sf
  end
  if next(pos) == nil then sw_fail('Provide start_frame and/or track ("V2", "A1", ...)') end
  local ml = sw_bool(move_linked, true)
  local ok, res = pcall(function() return tl:MoveItems({ it }, pos, ml) end)
  if not ok then sw_fail(tostring(res)) end
  if not res then sw_fail('MoveItems failed (target overlaps another item or position is invalid)') end
  sw_wait(0.12)
  return sw_json({ ok = true, item = sw_ser_item_brief(it) })
end

function sw_set_item_bounds(item_ref, start_frame, end_frame, update_linked, timeline)
  if start_frame == nil and end_frame == nil then sw_fail('Provide start_frame and/or end_frame (absolute timeline frames)') end
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local ul = sw_bool(update_linked, true)
  local out = { ok = true }
  if start_frame ~= nil then
    local sf = tonumber(start_frame)
    if not sf then sw_fail('start_frame must be a number') end
    local o, r = pcall(function() return it:SetStart(sf, false, ul) end)
    if not o then sw_fail(tostring(r)) end
    out.start_ok = (r and true or false)
    if not out.start_ok then out.ok = false end
  end
  if end_frame ~= nil then
    local ef = tonumber(end_frame)
    if not ef then sw_fail('end_frame must be a number') end
    local o, r = pcall(function() return it:SetEnd(ef, false, ul) end)
    if not o then sw_fail(tostring(r)) end
    out.end_ok = (r and true or false)
    if not out.end_ok then out.ok = false end
  end
  sw_wait(0.1)
  out.item = sw_ser_item_brief(it)
  return sw_json(out)
end

function sw_set_item_offsets(item_ref, left_offset, right_offset, update_linked, timeline)
  if left_offset == nil and right_offset == nil then sw_fail('Provide left_offset (frames cut from the media head) and/or right_offset (frames cut from the media tail)') end
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local ul = sw_bool(update_linked, true)
  local out = { ok = true }
  if left_offset ~= nil then
    local f = tonumber(left_offset)
    if not f then sw_fail('left_offset must be a number') end
    local o, r = pcall(function() return it:SetLeftOffset(f, false, ul) end)
    if not o then sw_fail(tostring(r)) end
    out.left_ok = (r and true or false)
    if not out.left_ok then out.ok = false end
  end
  if right_offset ~= nil then
    local f = tonumber(right_offset)
    if not f then sw_fail('right_offset must be a number') end
    local o, r = pcall(function() return it:SetRightOffset(f, false, ul) end)
    if not o then sw_fail(tostring(r)) end
    out.right_ok = (r and true or false)
    if not out.right_ok then out.ok = false end
  end
  sw_wait(0.1)
  out.item = sw_ser_item_brief(it)
  return sw_json(out)
end

function sw_set_item_properties(item_ref, properties, timeline)
  if type(properties) ~= 'table' then sw_fail('properties must be an object of TimelineItemProperties keys') end
  if next(properties) == nil then sw_fail('properties is empty') end
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local ok, res = pcall(function() return it:SetProperties(properties) end)
  if not ok then sw_fail(tostring(res)) end
  sw_wait(0.08)
  return sw_json({ ok = (res and true or false), item = sw_ser_item_brief(it) })
end

function sw_set_item_speed(item_ref, percentage, pitch_correction, ripple_timeline, stretch_keyframes, timeline)
  if percentage == nil then sw_fail('percentage is required (e.g. 100 normal, 200 double speed, 50 half speed)') end
  local pct = tonumber(percentage)
  if pct == nil then sw_fail('percentage must be a number') end
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local opts = { Percentage = pct }
  if pitch_correction ~= nil then opts.PitchCorrection = sw_bool(pitch_correction, false) end
  if ripple_timeline ~= nil then opts.RippleTimeline = sw_bool(ripple_timeline, false) end
  if stretch_keyframes ~= nil then opts.StretchKeyframesToFit = sw_bool(stretch_keyframes, false) end
  local ok, res = pcall(function() return it:SetSpeed(opts) end)
  if not ok then sw_fail(tostring(res)) end
  sw_wait(0.1)
  return sw_json({ ok = (res and true or false), speed = sw_try(function() return it:GetSpeed() end), item = sw_ser_item_brief(it) })
end

function sw_set_item_fades(item_ref, fade_in, fade_out, timeline)
  if fade_in == nil and fade_out == nil then sw_fail('Provide fade_in and/or fade_out (frames)') end
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local opts = {}
  if fade_in ~= nil then opts.FadeIn = tonumber(fade_in) end
  if fade_out ~= nil then opts.FadeOut = tonumber(fade_out) end
  if next(opts) == nil then sw_fail('fade_in/fade_out must be numbers') end
  local ok, res = pcall(function() return it:SetFades(opts) end)
  if not ok then sw_fail(tostring(res)) end
  sw_wait(0.08)
  return sw_json({ ok = (res and true or false), fades = sw_try(function() return it:GetFades() end) })
end

function sw_set_item_enabled(item_ref, enabled, timeline)
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local val = sw_bool(enabled, true)
  local ok, res = pcall(function() return it:SetClipEnabled(val) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), enabled = sw_try(function() return it:GetClipEnabled() end) })
end

function sw_set_item_name(item_ref, name, timeline)
  if name == nil then sw_fail('name is required') end
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local ok, res = pcall(function() return it:SetName(tostring(name)) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), name = sw_try(function() return it:GetName() end) })
end

--@items_appearance
function sw_item_appearance(item_ref, color, add_flag, clear_flags, timeline)
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local out = { ok = true }
  if color ~= nil then
    local o, r
    if tostring(color) == '' then o, r = pcall(function() return it:ClearClipColor() end)
    else o, r = pcall(function() return it:SetClipColor(tostring(color)) end) end
    out.color_ok = (o and r) and true or false
    if not out.color_ok then out.ok = false end
  end
  if add_flag ~= nil and tostring(add_flag) ~= '' then
    local o, r = pcall(function() return it:AddFlag(tostring(add_flag)) end)
    out.flag_added = (o and r) and true or false
    if not out.flag_added then out.ok = false end
  end
  if clear_flags ~= nil and tostring(clear_flags) ~= '' then
    local o, r = pcall(function() return it:ClearFlags(tostring(clear_flags)) end)
    out.flags_cleared = (o and r) and true or false
    if not out.flags_cleared then out.ok = false end
  end
  out.color = sw_try(function() return it:GetClipColor() end) or ''
  out.flags = sw_try(function() return it:GetFlagList() end) or {}
  return sw_json(out)
end

--@items_markers
function sw_get_item_markers(item_ref, timeline)
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local markers = sw_markers_array(it)
  return sw_json({ item = sw_try(function() return it:GetName() end), count = #markers, markers = markers, note = 'marker frames are clip-relative (0 = first frame of the clip)' })
end

function sw_add_item_marker(item_ref, frame, name, note, color, duration, custom_data, timeline)
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local f = tonumber(frame)
  if f == nil then sw_fail('frame is required (clip-relative, 0 = first frame of the clip)') end
  local dur = math.max(1, tonumber(duration) or 1)
  local cd = (custom_data ~= nil and tostring(custom_data) ~= '') and tostring(custom_data) or nil
  local ok, res
  if cd then
    ok, res = pcall(function() return it:AddMarker(f, color or 'Blue', name or '', note or '', dur, cd) end)
  else
    ok, res = pcall(function() return it:AddMarker(f, color or 'Blue', name or '', note or '', dur) end)
  end
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), frame = f, item = sw_try(function() return it:GetName() end) })
end

function sw_delete_item_markers(item_ref, frame, color, custom_data, timeline)
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local ok, res, what
  if frame ~= nil then
    local f = tonumber(frame)
    if not f then sw_fail('frame must be a number (clip-relative)') end
    what = 'frame'
    ok, res = pcall(function() return it:DeleteMarkerAtFrame(f) end)
  elseif custom_data ~= nil and tostring(custom_data) ~= '' then
    what = 'custom_data'
    ok, res = pcall(function() return it:DeleteMarkerByCustomData(tostring(custom_data)) end)
  elseif color ~= nil and tostring(color) ~= '' then
    what = 'color'
    ok, res = pcall(function() return it:DeleteMarkersByColor(tostring(color)) end)
  else
    sw_fail('Specify frame, color (use "All" for every marker) or custom_data')
  end
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), by = what, item = sw_try(function() return it:GetName() end) })
end

--@items_grades
function sw_copy_grade(source_item, target_items, timeline)
  if type(target_items) ~= 'table' or #target_items == 0 then sw_fail('target_items must be a non-empty list of item references') end
  local tl = sw_get_timeline_obj(timeline)
  local src = sw_item_from_ref(source_item, tl)
  local targets, errors = {}, {}
  for i, ref in ipairs(target_items) do
    local ok, it = pcall(sw_item_from_ref, ref, tl)
    if ok and it then targets[#targets + 1] = it
    else errors[#errors + 1] = { index = i - 1, ref = tostring(ref), error = tostring(it) } end
  end
  if #targets == 0 then sw_fail('No valid target items') end
  local ok, res = pcall(function() return src:CopyGrades(targets) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), copied_to = #targets, errors = errors })
end

--@items_transitions
function sw_add_transition(item_ref, transition_type, category, position, alignment, duration, timeline)
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  if not transition_type or tostring(transition_type) == '' then sw_fail('transition_type is required, e.g. "Cross Dissolve"') end
  local opts = {
    type = tostring(transition_type),
    category = tostring(category or 'simple'),
    position = tostring(position or 'end'),
    alignment = tostring(alignment or 'center'),
  }
  if duration ~= nil then opts.duration = tonumber(duration) end
  local ok, res = pcall(function() return it:AddTransition(opts) end)
  if not ok then sw_fail(tostring(res)) end
  if not res then sw_fail('AddTransition failed (unknown transition type/category, or it cannot be attached at that edge; try position "start" or "end")') end
  sw_wait(0.1)
  return sw_json({ ok = true, transition = sw_ser_item_brief(res) })
end

--@items_fusion
function sw_add_fusion_comp(item_ref, timeline)
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local ok, comp = pcall(function() return it:AddFusionComp() end)
  if not ok then sw_fail(tostring(comp)) end
  if not comp then sw_fail('AddFusionComp returned nil') end
  sw_wait(0.12)
  return sw_json({
    ok = true,
    item = sw_try(function() return it:GetName() end),
    fusion_comp_count = sw_try(function() return it:GetFusionCompCount() end),
    fusion_comp_names = sw_try(function() return it:GetFusionCompNameList() end),
  })
end

function sw_import_fusion_comp(item_ref, file_path, timeline)
  if not file_path or tostring(file_path) == '' then sw_fail('file_path is required') end
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local ok, comp = pcall(function() return it:ImportFusionComp(tostring(file_path)) end)
  if not ok then sw_fail(tostring(comp)) end
  if not comp then sw_fail('ImportFusionComp returned nil') end
  sw_wait(0.12)
  return sw_json({
    ok = true,
    fusion_comp_count = sw_try(function() return it:GetFusionCompCount() end),
    fusion_comp_names = sw_try(function() return it:GetFusionCompNameList() end),
  })
end

function sw_export_fusion_comp(item_ref, file_path, comp_index, timeline)
  if not file_path or tostring(file_path) == '' then sw_fail('file_path is required') end
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local ci = tonumber(comp_index) or 1
  local ok, res = pcall(function() return it:ExportFusionComp(tostring(file_path), ci) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), file_path = file_path, comp_index = ci })
end

function sw_delete_fusion_comp(item_ref, comp_name, timeline)
  if not comp_name or tostring(comp_name) == '' then sw_fail('comp_name is required (see fusion_comp_names in resolve_get_item)') end
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local before = tonumber(sw_try(function() return it:GetFusionCompCount() end)) or 0
  local names = sw_try(function() return it:GetFusionCompNameList() end) or {}
  if before <= 1 then
    sw_fail('Resolve does not allow deleting the only Fusion composition of an item (count=' .. tostring(before) .. ')')
  end
  -- Resolve cannot delete the composition that is currently loaded/active, so load another one first.
  local other = nil
  for _, nm in ipairs(names) do
    if nm ~= comp_name then other = nm; break end
  end
  if other then
    pcall(function() return it:LoadFusionCompByName(other) end)
    sw_wait(0.2)
  end
  local ok, res = pcall(function() return it:DeleteFusionCompByName(tostring(comp_name)) end)
  if not ok then sw_fail(tostring(res)) end
  sw_wait(0.1)
  local cnt = tonumber(sw_try(function() return it:GetFusionCompCount() end)) or 0
  local after_names = sw_try(function() return it:GetFusionCompNameList() end) or {}
  if not res then
    sw_fail('DeleteFusionCompByName returned false for "' .. tostring(comp_name) .. '" (remaining: ' .. table.concat(after_names, ', ') .. ')')
  end
  return sw_json({ ok = true, fusion_comp_count = cnt, fusion_comp_names = after_names })
end

--@items_effects
function sw_add_item_effect(item_ref, category, effect_id, timeline)
  if not category or tostring(category) == '' then sw_fail('category is required (fusion, ofx or audio)') end
  if not effect_id or tostring(effect_id) == '' then sw_fail('effect_id is required (see resolve_get_effects)') end
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local ok, eff = pcall(function() return it:AddEffect(tostring(category), tostring(effect_id)) end)
  if not ok then sw_fail(tostring(eff)) end
  if not eff then sw_fail('AddEffect returned nil (unknown effect or not applicable to this item)') end
  sw_wait(0.08)
  return sw_json({ ok = true, effect = sw_ser_effect(eff) })
end

--@items_compound
function sw_create_compound_clip(items, name, timeline)
  if type(items) ~= 'table' or #items == 0 then sw_fail('items must be a non-empty list of item references') end
  local tl = sw_get_timeline_obj(timeline)
  local objs = {}
  for _, ref in ipairs(items) do objs[#objs + 1] = sw_item_from_ref(ref, tl) end
  local opts = nil
  if name ~= nil and tostring(name) ~= '' then opts = { name = tostring(name) } end
  local ok, res
  if opts then
    ok, res = pcall(function() return tl:CreateCompoundClip(objs, opts) end)
  else
    ok, res = pcall(function() return tl:CreateCompoundClip(objs) end)
  end
  if not ok then sw_fail(tostring(res)) end
  if not res then sw_fail('CreateCompoundClip returned nil') end
  sw_wait(0.15)
  return sw_json({ ok = true, item = sw_ser_item_brief(res) })
end
