-- Legacy-compatible aggregate helpers: sw_state (compact state summary) and sw_build_plan (JSON plan builder).

--@legacy_state
function sw_state()
  local p = sw_project()
  local out = {}
  out.project = sw_try(function() return p:GetName() end)
  local st = sw_try(function() return p:GetSettings() end) or {}
  out.fps = tonumber(st.timelineFrameRate) or st.timelineFrameRate
  out.width = st.timelineResolutionWidth
  out.height = st.timelineResolutionHeight
  local count = sw_timeline_count(p)
  out.timeline_count = count
  out.timelines = {}
  for i = 1, count do
    local tl = p:GetTimelineByIndex(i)
    if tl then
      out.timelines[#out.timelines + 1] = {
        index = i,
        name = sw_try(function() return tl:GetName() end),
        start = sw_try(function() return tl:GetStartFrame() end),
        end_frame = sw_try(function() return tl:GetEndFrame() end),
      }
    end
  end
  local cur = sw_try(function() return p:GetCurrentTimeline() end)
  if cur then
    local ct = {
      name = sw_try(function() return cur:GetName() end),
      start_frame = sw_try(function() return cur:GetStartFrame() end),
      end_frame = sw_try(function() return cur:GetEndFrame() end),
      start_timecode = sw_try(function() return cur:GetStartTimecode() end),
      current_timecode = sw_try(function() return cur:GetCurrentTimecode() end),
      video_tracks = tonumber(sw_try(function() return cur:GetTrackCount('video') end)) or 0,
      audio_tracks = tonumber(sw_try(function() return cur:GetTrackCount('audio') end)) or 0,
      subtitle_tracks = tonumber(sw_try(function() return cur:GetTrackCount('subtitle') end)) or 0,
    }
    for _, tt in ipairs({ 'video', 'audio' }) do
      local arr = {}
      for i = 1, (ct[tt .. '_tracks'] or 0) do
        local list = {}
        for _, it in ipairs(sw_timeline_items(cur, tt, i)) do
          local b = sw_ser_item_brief(it)
          list[#list + 1] = {
            name = b.name, start = b.start, end_frame = b['end'], duration = b.duration,
            source_start = b.source_start, source_end = b.source_end, uid = b.uid,
            color = b.color, flags = b.flags, type = b.type, enabled = b.enabled,
          }
        end
        arr[#arr + 1] = { index = i, items = list }
      end
      ct[tt .. '_items'] = arr
    end
    ct.markers = sw_markers_array(cur)
    out.current_timeline = ct
  end
  return sw_json(out)
end

--@legacy_build_plan
function sw_build_plan(plan, mode, tname)
  if type(plan) ~= 'table' then sw_fail('plan must be a table') end
  local r = sw_resolve()
  local pm = sw_pm()
  local out = {}
  local project = nil
  local pname = nil
  mode = tostring(mode or 'new')
  if mode == 'new' then
    local okd, stamp = pcall(os.date, '%m%d-%H%M%S')
    pname = (plan.project_name or 'ResolveAutoEdit') .. '_' .. (okd and stamp or tostring(os.time()))
    project = pm:CreateProject(pname)
    if not project then sw_fail('CreateProject failed for ' .. tostring(pname)) end
    sw_wait(1.0)
    local fps = tostring(plan.fps or 60)
    local settings = {
      timelineFrameRate = fps,
      timelinePlaybackFrameRate = fps,
      timelineResolutionWidth = tostring(plan.width or 1920),
      timelineResolutionHeight = tostring(plan.height or 1080),
      timelineDropFrameTimecode = '0',
    }
    local oks, ress = pcall(function() return project:SetSettings(settings) end)
    if not (oks and ress) then
      for k, v in pairs(settings) do pcall(function() return project:SetSetting(k, v) end) end
    end
    sw_wait(0.5)
  else
    project = pm:GetCurrentProject()
    if not project then sw_fail('No current project') end
    pname = project:GetName()
  end
  local mp = project:GetMediaPool()
  local root = mp:GetRootFolder()

  for _, b in ipairs(plan.bins or {}) do
    local bname = b.name or 'Bin'
    local folder = nil
    local subs = sw_try(function() return root:GetSubFolderList() end) or {}
    for _, sf in ipairs(subs) do
      local nm = sw_try(function() return sf:GetName() end)
      if nm and string.lower(nm) == string.lower(bname) then folder = sf; break end
    end
    if not folder then
      for attempt = 1, 3 do
        local ok, res = pcall(function() return mp:AddSubFolder(root, bname) end)
        if ok and res then folder = res; break end
        sw_wait(0.3)
      end
    end
    if folder then pcall(function() mp:SetCurrentFolder(folder) end) end
    sw_wait(0.15)
    local valid, infos = {}, {}
    for _, path in ipairs(b.files or {}) do
      local exists = true
      if bmd ~= nil and bmd.fileexists ~= nil then
        local okf, f = pcall(bmd.fileexists, path)
        if okf then exists = f and true or false end
      end
      if exists then valid[#valid + 1] = path; infos[#infos + 1] = { FilePath = path }
      else out[#out + 1] = 'MISSING FILE: ' .. tostring(path) end
    end
    local imported = {}
    if #infos > 0 then
      for attempt = 1, 4 do
        local ok, res = pcall(function() return mp:ImportMedia(infos) end)
        if ok and type(res) == 'table' and #res > 0 then
          for _, it in ipairs(res) do imported[#imported + 1] = it end
          break
        end
        sw_wait(0.4)
      end
      if #imported < #valid then
        local have = {}
        for _, it in ipairs(imported) do
          local fp = sw_try(function() return it:GetClipProperty('File Path') end)
          if fp then have[sw_norm(fp)] = true end
        end
        local todos = {}
        for _, path in ipairs(valid) do
          if not have[sw_norm(path)] then todos[#todos + 1] = path end
        end
        if #todos > 0 then
          local extra = sw_storage_import_paths(todos)
          for _, it in ipairs(extra) do imported[#imported + 1] = it end
        end
      end
    end
    out[#out + 1] = 'bin ' .. tostring(bname) .. ': valid=' .. #valid .. ' imported=' .. #imported
  end

  local idx = sw_build_index(project)
  out[#out + 1] = 'media mapped=' .. #idx.clip_list

  local tlname = tname or plan.timeline_name or 'Draft'
  if mode ~= 'new' then
    local okd, stamp = pcall(os.date, '%H%M%S')
    tlname = tlname .. ' ' .. (okd and stamp or tostring(os.time()))
  end
  local okt, timeline = pcall(function() return mp:CreateEmptyTimeline(tlname) end)
  if not okt or not timeline then sw_fail('CreateEmptyTimeline failed: ' .. tostring(timeline)) end
  pcall(function() pm:SetCurrentTimeline(timeline) end)
  pcall(function() timeline:SetStartTimecode('00:00:00:00') end)
  sw_wait(0.3)
  local base = tonumber(sw_try(function() return timeline:GetStartFrame() end)) or 0
  out[#out + 1] = 'timeline=' .. tostring(tlname) .. ' base_frame=' .. tostring(base)

  local vt = tonumber(plan.video_tracks) or 1
  local at = tonumber(plan.audio_tracks) or 1
  local cur_v = tonumber(sw_try(function() return timeline:GetTrackCount('video') end)) or 1
  local cur_a = tonumber(sw_try(function() return timeline:GetTrackCount('audio') end)) or 1
  while cur_v < vt do
    local ok, res = pcall(function() return timeline:AddTrack('video') end)
    out[#out + 1] = 'AddTrack video -> ' .. tostring(ok and res)
    cur_v = cur_v + 1
  end
  while cur_a < at do
    local ok, res = pcall(function() return timeline:AddTrack('audio') end)
    out[#out + 1] = 'AddTrack audio -> ' .. tostring(ok and res)
    cur_a = cur_a + 1
  end

  local appended = 0
  for i, c in ipairs(plan.clips or {}) do
    local item = nil
    local key = sw_norm(c.file or '')
    local r0 = idx.clips['P:' .. key]
    if r0 then item = r0.clip end
    if not item then
      local okf, rf = pcall(sw_find_clip_rec, c.file, project, idx)
      if okf then item = rf.clip end
    end
    if not item then
      out[#out + 1] = 'clip ' .. i .. ' SKIP no media for ' .. tostring(c.file)
    else
      local tr = string.upper(tostring(c.track or 'V1'))
      local tidx = tonumber(string.sub(tr, 2)) or 1
      local mt = tonumber(c.media_type) or ((string.sub(tr, 1, 1) == 'V') and 1 or 2)
      local info = {
        mediaPoolItem = item,
        startFrame = tonumber(c.start_frame) or 0,
        recordFrame = base + (tonumber(c.record_frame) or 0),
        trackIndex = tidx,
        mediaType = mt,
      }
      if c.end_frame ~= nil then info.endFrame = tonumber(c.end_frame) end
      local ok, res = pcall(function() return mp:AppendToTimeline({ info }) end)
      local good = ok and type(res) == 'table' and res[1] ~= nil
      if good then appended = appended + 1 end
      out[#out + 1] = string.format('clip %02d %-3s rec=%s -> %s (%s)', i, tr, tostring(c.record_frame), good and 'OK' or 'FAIL', tostring(c.label or ''))
      if not good then out[#out + 1] = '  err: ' .. tostring(res) end
    end
  end
  for _, m in ipairs(plan.markers or {}) do
    local frame = base + (tonumber(m.frame) or 0)
    local ok, res = pcall(function() return timeline:AddMarker(frame, m.color or 'Blue', m.name or '', m.note or '', math.max(1, tonumber(m.duration) or 1)) end)
    out[#out + 1] = 'marker @' .. tostring(m.frame) .. ' ' .. tostring(m.name or '') .. ' -> ' .. tostring(ok and res)
  end
  pcall(function() pm:SetCurrentTimeline(timeline) end)
  pcall(function() r:OpenPage('edit') end)
  pcall(function() pm:SaveProject() end)
  sw_wait(0.2)
  local end_frame = sw_try(function() return timeline:GetEndFrame() end)
  return sw_json({
    ok = true,
    project = pname,
    timeline = tlname,
    timeline_name = tlname,
    base_frame = base,
    end_frame = end_frame,
    appended = appended,
    media_total = #idx.clip_list,
    log = out,
  })
end
