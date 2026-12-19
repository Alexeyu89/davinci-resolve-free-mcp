-- Core helpers: JSON encoding, Resolve object lookup, serializers and lookup indexes.
-- Executed inside the DaVinci Resolve Console (Lua 5.1) by resolve_bridge.py.

--@core_json
function sw_json(v)
  local function esc(s)
    s = s:gsub('\\', '\\\\'):gsub('"', '\\"'):gsub('\n', '\\n'):gsub('\r', '\\r'):gsub('\t', '\\t')
    s = s:gsub('[%z\1-\31]', function(c) return string.format('\\u%04x', string.byte(c)) end)
    return '"' .. s .. '"'
  end
  local function enc(val, depth)
    if depth > 40 then return 'null' end
    local t = type(val)
    if val == nil then return 'null' end
    if t == 'boolean' then return val and 'true' or 'false' end
    if t == 'number' then
      if val ~= val or val == math.huge or val == -math.huge then return 'null' end
      if val == math.floor(val) and math.abs(val) < 1e15 then return string.format('%d', val) end
      return tostring(val)
    end
    if t == 'string' then return esc(val) end
    if t == 'table' then
      local keys, n, maxn = {}, 0, 0
      for k in pairs(val) do
        if not (type(k) == 'string' and k:sub(1, 2) == '__') then
          n = n + 1
          if type(k) == 'number' and k >= 1 and k == math.floor(k) and k > maxn then maxn = k end
          keys[#keys + 1] = k
        end
      end
      if n == 0 then return '[]' end
      local isarr = (maxn == n)
      if isarr then
        for _, k in ipairs(keys) do
          if type(k) ~= 'number' or k < 1 or k > n or k ~= math.floor(k) then isarr = false; break end
        end
      end
      local out = {}
      if isarr then
        for i = 1, n do out[i] = enc(val[i], depth + 1) end
        return '[' .. table.concat(out, ',') .. ']'
      end
      local pairs_sorted = {}
      for _, k in ipairs(keys) do
        local ks = tostring(k)
        pairs_sorted[#pairs_sorted + 1] = { ks, val[k] }
      end
      table.sort(pairs_sorted, function(a, b) return a[1] < b[1] end)
      for i, kv in ipairs(pairs_sorted) do out[i] = esc(kv[1]) .. ':' .. enc(kv[2], depth + 1) end
      return '{' .. table.concat(out, ',') .. '}'
    end
    return esc(tostring(val))
  end
  return enc(v, 0)
end

function sw_fail(msg)
  error(tostring(msg), 0)
end

--@core_objects
function sw_resolve()
  local r = resolve
  if r == nil and bmd ~= nil and bmd.scriptapp ~= nil then
    local ok, x = pcall(bmd.scriptapp, 'Resolve')
    if ok then r = x end
  end
  if r == nil then sw_fail('Resolve object not available (run inside DaVinci Resolve Console, Lua mode)') end
  return r
end

function sw_wait(sec)
  if bmd ~= nil and bmd.wait ~= nil then pcall(bmd.wait, tonumber(sec) or 0) end
end

function sw_try(fn, ...)
  local ok, a, b, c = pcall(fn, ...)
  if ok then return a, b, c end
  return nil
end

function sw_pm()
  local pm = sw_resolve():GetProjectManager()
  if not pm then sw_fail('ProjectManager is not available') end
  return pm
end

function sw_project()
  local p = sw_pm():GetCurrentProject()
  if not p then sw_fail('No project is currently open') end
  return p
end

function sw_mp(p)
  p = p or sw_project()
  local mp = p:GetMediaPool()
  if not mp then sw_fail('MediaPool is not available') end
  return mp
end

function sw_storage()
  local ms = sw_resolve():GetMediaStorage()
  if not ms then sw_fail('MediaStorage is not available') end
  return ms
end

function sw_norm(s)
  return (string.lower(tostring(s or '')):gsub('\\', '/'))
end

function sw_parse_track(track)
  local s = string.upper(tostring(track or 'V1'))
  local c, n = s:match('^([VAS])(%d+)$')
  if not c then
    sw_fail('Invalid track "' .. tostring(track) .. '" (use V1, V2, A1, A2, S1 ...)')
  end
  local tt = (c == 'V' and 'video') or (c == 'A' and 'audio') or 'subtitle'
  return tt, tonumber(n)
end

function sw_track_label(tt, idx)
  local p = (tt == 'video' and 'V') or (tt == 'audio' and 'A') or 'S'
  return p .. tostring(idx)
end

--@core_timelines
function sw_timeline_count(p)
  p = p or sw_project()
  return tonumber(sw_try(function() return p:GetTimelineCount() end)) or 0
end

function sw_get_timeline_obj(spec, p)
  p = p or sw_project()
  if spec == nil or spec == '' then
    local tl = p:GetCurrentTimeline()
    if not tl then sw_fail('No current timeline in project "' .. tostring(p:GetName()) .. '"') end
    return tl
  end
  local count = sw_timeline_count(p)
  if type(spec) == 'number' then
    local tl = p:GetTimelineByIndex(spec)
    if not tl then sw_fail('Timeline index not found: ' .. tostring(spec)) end
    return tl
  end
  local target = tostring(spec)
  local target_l = string.lower(target)
  local ci = nil
  for i = 1, count do
    local tl = p:GetTimelineByIndex(i)
    if tl then
      local nm = sw_try(function() return tl:GetName() end) or ''
      if nm == target then return tl end
      if ci == nil and string.lower(nm) == target_l then ci = tl end
    end
  end
  if ci then return ci end
  sw_fail('Timeline not found: ' .. target)
end

function sw_current_timeline(p)
  return sw_get_timeline_obj(nil, p or sw_project())
end

function sw_timeline_items(tl, tt, track_index)
  local ok, arr = pcall(function() return tl:GetItemListInTrack(tt, track_index) end)
  if ok and type(arr) == 'table' then return arr end
  return {}
end

--@core_index
-- Builds an index of all folders and clips in the current project's media pool.
function sw_build_index(p)
  p = p or sw_project()
  local mp = sw_mp(p)
  local root = mp:GetRootFolder()
  local idx = { root = root, clips = {}, folders = {}, clip_list = {}, folder_list = { { path = '', name = '', folder = root } } }
  idx.folders[''] = root
  local function walk(folder, binpath)
    local oks, subs = pcall(function() return folder:GetSubFolderList() end)
    if not oks or type(subs) ~= 'table' then return end
    for _, sf in ipairs(subs) do
      local nm = ''
      pcall(function() nm = sf:GetName() end)
      local pth = (binpath == '' and '' or (binpath .. '/')) .. nm
      idx.folders[sw_norm(pth)] = sf
      idx.folder_list[#idx.folder_list + 1] = { path = pth, name = nm, folder = sf }
      walk(sf, pth)
    end
  end
  walk(root, '')
  -- Two passes: walks folders once, then clips per folder (keeps bin path association).
  for _, frec in ipairs(idx.folder_list) do
    local okc, clips = pcall(function() return frec.folder:GetClipList() end)
    if okc and type(clips) == 'table' then
      for _, c in ipairs(clips) do
        local name = sw_try(function() return c:GetName() end) or ''
        local path = sw_try(function() return c:GetClipProperty('File Path') end) or ''
        local uid = sw_try(function() return c:GetUniqueId() end) or ''
        local rec = { clip = c, path = path, name = name, uid = uid, bin = frec.path }
        idx.clip_list[#idx.clip_list + 1] = rec
        local np = sw_norm(path)
        if np ~= '' and not idx.clips['P:' .. np] then idx.clips['P:' .. np] = rec end
        local nn = string.lower(name)
        if nn ~= '' and not idx.clips['N:' .. nn] then idx.clips['N:' .. nn] = rec end
        if uid ~= '' then idx.clips['U:' .. string.lower(uid)] = rec end
      end
    end
  end
  return idx
end

function sw_index_get(p, cache)
  if cache and cache.clips and cache.root then return cache end
  local idx = sw_build_index(p)
  if cache then
    cache.clips = idx.clips
    cache.folders = idx.folders
    cache.clip_list = idx.clip_list
    cache.folder_list = idx.folder_list
    cache.root = idx.root
    return cache
  end
  return idx
end

function sw_find_clip_rec(query, p, cache)
  if query == nil or tostring(query) == '' then sw_fail('Clip query is empty') end
  local idx = sw_index_get(p or sw_project(), cache)
  local q = tostring(query)
  local qn = sw_norm(q)
  local ql = string.lower(q)
  local rec = idx.clips['P:' .. qn] or idx.clips['N:' .. ql] or idx.clips['U:' .. ql]
  if rec then return rec end
  local partial = nil
  for _, r in ipairs(idx.clip_list) do
    local np = sw_norm(r.path)
    if (np ~= '' and string.find(np, qn, 1, true)) or string.find(string.lower(r.name), ql, 1, true) then
      partial = r
      break
    end
  end
  if partial then return partial end
  sw_fail('Media pool clip not found: ' .. q)
end

function sw_find_clip(query, p, cache)
  return sw_find_clip_rec(query, p, cache).clip
end

function sw_find_folder(path, p, cache)
  local idx = sw_index_get(p or sw_project(), cache)
  local key = tostring(path or '')
  if key == '' or key == '/' then return idx.root, '' end
  local clean = key:gsub('^/+', ''):gsub('/+$', '')
  local f = idx.folders[sw_norm(clean)]
  if f then return f, clean end
  -- also allow unique id lookup
  for _, frec in ipairs(idx.folder_list) do
    local uid = sw_try(function() return frec.folder:GetUniqueId() end)
    if uid and string.lower(uid) == string.lower(clean) then return frec.folder, frec.path end
  end
  sw_fail('Media pool bin not found: ' .. key)
end

--@core_markers
function sw_markers_array(obj)
  local out = {}
  local ok, m = pcall(function() return obj:GetMarkers() end)
  if not ok or type(m) ~= 'table' then return out end
  local frames = {}
  for k, v in pairs(m) do
    if type(k) == 'number' and type(v) == 'table' then frames[#frames + 1] = k end
  end
  table.sort(frames)
  for _, f in ipairs(frames) do
    local inf = m[f]
    out[#out + 1] = {
      frame = f,
      name = inf.name or '',
      note = inf.note or '',
      color = inf.color or '',
      duration = inf.duration or 1,
      custom_data = inf.customData or '',
    }
  end
  return out
end

--@core_item_lookup
-- Resolves a timeline item reference:
--   "V1:0" / "A1:2" / "S1:0"  -> track type + 1-based track index + 0-based item index
--   "<uniqueId>"              -> TimelineItem unique id
--   { uniqueId = ... } | { uid = ... } | { trackType/tt, trackIndex, itemIndex } | { track = "V1", itemIndex = 0 }
--   { name = "...", start = frame? } -> scan tracks for a matching item name (and optional exact start frame)
-- Returns the TimelineItem object.
function sw_item_uid(it)
  local u = sw_try(function() return it:GetUniqueId() end)
  if u and u ~= '' then return u end
  return nil
end

function sw_item_from_ref(ref, tl)
  tl = tl or sw_current_timeline()
  if ref == nil then sw_fail('Timeline item reference is required') end
  if type(ref) == 'string' then
    local c, t, idx = ref:match('^([VvAaSs])(%d+)[:#@](%d+)$')
    if c then
      local tt = (string.upper(c) == 'V' and 'video') or (string.upper(c) == 'A' and 'audio') or 'subtitle'
      ref = { trackType = tt, trackIndex = tonumber(t), itemIndex = tonumber(idx) }
    elseif #ref >= 30 and ref:match('^[%x%-]+$') then
      ref = { uniqueId = ref }
    else
      ref = { name = ref }
    end
  end
  if type(ref) ~= 'table' then sw_fail('Bad timeline item reference: ' .. tostring(ref)) end
  local uid = ref.uniqueId or ref.uid
  if uid and uid ~= '' then
    local uid_s = string.lower(tostring(uid))
    local ok, list = pcall(function() return tl:GetItemsByUniqueIds({ uid }) end)
    if ok and type(list) == 'table' and list[1] ~= nil then return list[1] end
    for _, tt in ipairs({ 'video', 'audio', 'subtitle' }) do
      local cnt = tonumber(sw_try(function() return tl:GetTrackCount(tt) end)) or 0
      for i = 1, cnt do
        for _, it in ipairs(sw_timeline_items(tl, tt, i)) do
          local u = sw_item_uid(it)
          if u and string.lower(u) == uid_s then return it end
        end
      end
    end
    sw_fail('Timeline item not found by unique id: ' .. tostring(uid))
  end
  if ref.track then
    local tt, ti = sw_parse_track(ref.track)
    ref.trackType = ref.trackType or tt
    ref.trackIndex = ref.trackIndex or ti
  end
  if ref.tt then ref.trackType = ref.trackType or ref.tt end
  if ref.trackType or ref.trackIndex or ref.itemIndex then
    if ref.trackType == nil or ref.trackIndex == nil then
      sw_fail('Item reference needs both trackType and trackIndex (or use a string like "V1:0")')
    end
    local tt_idx = tonumber(ref.trackIndex) or 0
    local max_tracks = tonumber(sw_try(function() return tl:GetTrackCount(ref.trackType) end)) or 0
    if tt_idx < 1 or tt_idx > max_tracks then
      sw_fail('Track ' .. sw_track_label(ref.trackType, tt_idx) .. ' does not exist (timeline has ' .. tostring(max_tracks) .. ' ' .. tostring(ref.trackType) .. ' track(s))')
    end
    local arr = sw_timeline_items(tl, ref.trackType, tt_idx)
    if ref.itemIndex ~= nil then
      local it = arr[(tonumber(ref.itemIndex) or 0) + 1]
      if not it then
        sw_fail(string.format('No item at %s:%d (track has %d item(s))',
          sw_track_label(ref.trackType, tt_idx), tonumber(ref.itemIndex) or 0, #arr))
      end
      return it
    end
    for _, it in ipairs(arr) do
      local nm = sw_try(function() return it:GetName() end)
      local ok = (ref.name == nil or tostring(nm) == tostring(ref.name))
      if ok and ref.start ~= nil then
        local st = tonumber(sw_try(function() return it:GetStart() end))
        ok = st ~= nil and math.abs(st - tonumber(ref.start)) < 0.01
      end
      if ok then return it end
    end
    sw_fail('Timeline item not found on track ' .. tostring(ref.trackType) .. ' ' .. tostring(ref.trackIndex))
  end
  if ref.name ~= nil or ref.start ~= nil then
    for _, tt in ipairs({ 'video', 'audio', 'subtitle' }) do
      local cnt = tonumber(sw_try(function() return tl:GetTrackCount(tt) end)) or 0
      for i = 1, cnt do
        for _, it in ipairs(sw_timeline_items(tl, tt, i)) do
          local nm = sw_try(function() return it:GetName() end)
          local ok = (ref.name == nil or tostring(nm) == tostring(ref.name))
          if ok and ref.start ~= nil then
            local st = tonumber(sw_try(function() return it:GetStart() end))
            ok = st ~= nil and math.abs(st - tonumber(ref.start)) < 0.01
          end
          if ok then return it end
        end
      end
    end
    sw_fail('Timeline item not found: name=' .. tostring(ref.name) .. ' start=' .. tostring(ref.start))
  end
  sw_fail('Timeline item reference is empty')
end

--@core_serialize
function sw_ser_clip(rec, full)
  local c = rec.clip
  local out = {
    name = rec.name,
    bin = rec.bin,
    path = rec.path,
    uid = rec.uid,
  }
  out.media_id = sw_try(function() return c:GetMediaId() end)
  out.duration = sw_try(function() return c:GetClipProperty('Duration') end)
  out.fps = sw_try(function() return c:GetClipProperty('FPS') end)
  out.type = sw_try(function() return c:GetClipProperty('Type') end)
  out.resolution = sw_try(function() return c:GetClipProperty('Resolution') end)
  out.color = sw_try(function() return c:GetClipColor() end)
  out.flags = sw_try(function() return c:GetFlagList() end)
  if full then
    out.properties = sw_try(function() return c:GetClipProperty() end)
    out.metadata = sw_try(function() return c:GetMetadata() end)
    out.markers = sw_markers_array(c)
  end
  return out
end

function sw_ser_effect(e)
  local info = sw_try(function() return e:GetInfo() end) or {}
  return {
    info = info,
    enabled = sw_try(function() return e:GetIsEnabled() end),
    index = sw_try(function() return e:GetIndex() end),
  }
end

function sw_ser_item_brief(it)
  local rec = {}
  rec.name = sw_try(function() return it:GetName() end) or ''
  rec.type = sw_try(function() return it:GetType() end)
  rec.uid = sw_item_uid(it)
  local pos = sw_try(function() return it:GetPosition() end)
  if type(pos) == 'table' then
    rec.track_type = pos.trackType
    rec.track_index = pos.trackIndex
    rec.start = pos.startFrame
  else
    local tt, ti = sw_try(function() return it:GetTrackTypeAndIndex() end)
    rec.track_type = tt
    rec.track_index = ti
    rec.start = sw_try(function() return it:GetStart() end)
  end
  rec['end'] = sw_try(function() return it:GetEnd() end)
  rec.duration = sw_try(function() return it:GetDuration() end)
  rec.source_start = sw_try(function() return it:GetSourceStartFrame() end)
  rec.source_end = sw_try(function() return it:GetSourceEndFrame() end)
  rec.left_offset = sw_try(function() return it:GetLeftOffset() end)
  rec.right_offset = sw_try(function() return it:GetRightOffset() end)
  rec.enabled = sw_try(function() return it:GetClipEnabled() end)
  rec.color = sw_try(function() return it:GetClipColor() end)
  rec.flags = sw_try(function() return it:GetFlagList() end)
  local mpi = sw_try(function() return it:GetMediaPoolItem() end)
  if mpi then
    rec.media_path = sw_try(function() return mpi:GetClipProperty('File Path') end)
    rec.clip_name = sw_try(function() return mpi:GetName() end)
  end
  local cc = tonumber(sw_try(function() return it:GetFusionCompCount() end)) or 0
  if cc > 0 then rec.fusion_comps = cc end
  return rec
end

function sw_ser_item_full(it)
  local out = sw_ser_item_brief(it)
  out.properties = sw_try(function() return it:GetProperties() end)
  out.speed = sw_try(function() return it:GetSpeed() end)
  out.fades = sw_try(function() return it:GetFades() end)
  out.markers = sw_markers_array(it)
  out.fusion_comp_names = sw_try(function() return it:GetFusionCompNameList() end)
  out.fusion_comp_count = sw_try(function() return it:GetFusionCompCount() end)
  local linked = sw_try(function() return it:GetLinkedItems() end)
  if type(linked) == 'table' and linked[1] ~= nil then
    local ls = {}
    for _, li in ipairs(linked) do ls[#ls + 1] = sw_ser_item_brief(li) end
    out.linked_items = ls
  end
  out.takes_count = sw_try(function() return it:GetTakesCount() end)
  out.selected_take_index = sw_try(function() return it:GetSelectedTakeIndex() end)
  out.cdl = sw_try(function() return it:GetCDL(1) end)
  local effects = {}
  for _, cat in ipairs({ 'fusion', 'ofx', 'audio' }) do
    local ok, list = pcall(function() return it:GetEffects(cat) end)
    if ok and type(list) == 'table' then
      for _, e in ipairs(list) do
        local se = sw_ser_effect(e)
        se.category = cat
        effects[#effects + 1] = se
      end
    end
  end
  out.effects = effects
  return out
end

function sw_ser_graph(g)
  if not g then return nil end
  local n = tonumber(sw_try(function() return g:GetNumNodes() end)) or 0
  local nodes = {}
  for i = 1, n do
    local rec = { index = i }
    rec.label = sw_try(function() return g:GetNodeLabel(i) end) or ''
    rec.lut = sw_try(function() return g:GetLUT(i) end) or ''
    rec.color = sw_try(function() return g:GetNodeColor(i) end) or ''
    rec.enabled = sw_try(function() return g:GetNodeEnabled(i) end)
    rec.cache_mode = sw_try(function() return g:GetNodeCacheMode(i) end)
    local tools = sw_try(function() return g:GetToolsInNode(i) end)
    if type(tools) == 'table' then
      local tl = {}
      for k, val in pairs(tools) do
        if type(k) == 'number' and type(val) == 'string' then tl[#tl + 1] = val end
      end
      rec.tools = tl
    end
    nodes[#nodes + 1] = rec
  end
  return { node_count = n, nodes = nodes }
end

function sw_ser_timeline(tl, opts)
  opts = opts or {}
  local info = {}
  info.name = sw_try(function() return tl:GetName() end)
  info.uid = sw_try(function() return tl:GetUniqueId() end)
  info.start_frame = sw_try(function() return tl:GetStartFrame() end)
  info.end_frame = sw_try(function() return tl:GetEndFrame() end)
  info.start_timecode = sw_try(function() return tl:GetStartTimecode() end)
  info.current_timecode = sw_try(function() return tl:GetCurrentTimecode() end)
  info.enabled = sw_try(function() return tl:GetIsEnabled() end)
  info.video_tracks = tonumber(sw_try(function() return tl:GetTrackCount('video') end)) or 0
  info.audio_tracks = tonumber(sw_try(function() return tl:GetTrackCount('audio') end)) or 0
  info.subtitle_tracks = tonumber(sw_try(function() return tl:GetTrackCount('subtitle') end)) or 0
  if opts.include_markers then info.markers = sw_markers_array(tl) end
  if opts.include_settings then info.settings = sw_try(function() return tl:GetSettings() end) end
  if opts.include_items then
    for _, tt in ipairs({ 'video', 'audio', 'subtitle' }) do
      local cnt = info[tt .. '_tracks'] or 0
      local tracks = {}
      for i = 1, cnt do
        local trec = { index = i, type = tt, track = sw_track_label(tt, i) }
        trec.name = sw_try(function() return tl:GetTrackName(tt, i) end) or ''
        trec.sub_type = sw_try(function() return tl:GetTrackSubType(tt, i) end) or ''
        trec.enabled = sw_try(function() return tl:GetIsTrackEnabled(tt, i) end)
        trec.locked = sw_try(function() return tl:GetIsTrackLocked(tt, i) end)
        local arr = {}
        for idx, it in ipairs(sw_timeline_items(tl, tt, i)) do
          local r = sw_ser_item_brief(it)
          r.index = idx - 1
          r.track = sw_track_label(tt, i)
          arr[#arr + 1] = r
        end
        trec.items = arr
        tracks[#tracks + 1] = trec
      end
      info[tt .. '_track_list'] = tracks
    end
  end
  return info
end

function sw_ser_project(p, pm)
  p = p or sw_project()
  local out = {}
  out.name = sw_try(function() return p:GetName() end)
  out.uid = sw_try(function() return p:GetUniqueId() end)
  out.timeline_count = sw_timeline_count(p)
  local cur = sw_try(function() return p:GetCurrentTimeline() end)
  local cur_name = nil
  if cur then cur_name = sw_try(function() return cur:GetName() end) end
  out.current_timeline = cur_name
  return out
end
