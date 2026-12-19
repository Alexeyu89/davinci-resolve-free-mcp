-- Media pool: bins, clips, import, clip properties, metadata, markers, appearance.

--@media_list
function sw_list_bins()
  local p = sw_project()
  local idx = sw_build_index(p)
  local bins = {}
  for _, f in ipairs(idx.folder_list) do
    local rec = {
      path = f.path,
      name = (f.path == '') and '(root)' or f.name,
      clip_count = #(sw_try(function() return f.folder:GetClipList() end) or {}),
      subfolder_count = #(sw_try(function() return f.folder:GetSubFolderList() end) or {}),
      uid = sw_try(function() return f.folder:GetUniqueId() end),
    }
    bins[#bins + 1] = rec
  end
  return sw_json({ count = #bins, bins = bins })
end

function sw_list_media(bin, include_properties, match)
  local p = sw_project()
  local idx = sw_build_index(p)
  local filter = nil
  if bin ~= nil and tostring(bin) ~= '' then
    local f, clean = sw_find_folder(bin, p, idx)
    filter = sw_norm(clean)
  end
  local needle = match and string.lower(tostring(match)) or ''
  local full = (include_properties == true or include_properties == 1 or include_properties == '1')
  local clips = {}
  for _, rec in ipairs(idx.clip_list) do
    local keep = true
    if filter ~= nil then
      local b = sw_norm(rec.bin)
      keep = (b == filter) or (filter ~= '' and string.sub(b, 1, #filter + 1) == filter .. '/')
    end
    if keep and needle ~= '' then
      keep = string.find(string.lower(rec.name), needle, 1, true) ~= nil or string.find(sw_norm(rec.path), needle, 1, true) ~= nil
    end
    if keep then clips[#clips + 1] = sw_ser_clip(rec, full) end
  end
  return sw_json({ count = #clips, clips = clips })
end

function sw_browse_folder(folder_path)
  local ms = sw_storage()
  local out = {}
  if folder_path == nil or tostring(folder_path) == '' then
    out.volumes = sw_try(function() return ms:GetMountedVolumeList() end) or {}
    return sw_json(out)
  end
  local fp = tostring(folder_path)
  out.path = fp
  out.folders = sw_try(function() return ms:GetSubFolderList(fp) end) or {}
  out.files = sw_try(function() return ms:GetFileList(fp) end) or {}
  return sw_json(out)
end

--@media_import
function sw_storage_import_paths(paths)
  local ms = sw_storage()
  local out = {}
  if type(paths) ~= 'table' or #paths == 0 then return out end
  local infos = {}
  for _, path_s in ipairs(paths) do infos[#infos + 1] = { media = path_s } end
  local ok, res = pcall(function() return ms:AddItemListToMediaPool(infos) end)
  if ok and type(res) == 'table' and #res > 0 then
    for _, it in ipairs(res) do out[#out + 1] = it end
    return out
  end
  -- Fallback for older Resolve builds / plain path API
  for _, path_s in ipairs(paths) do
    local ok2, r2 = pcall(function() return ms:AddItemsToMediaPool(path_s) end)
    if ok2 and type(r2) == 'table' then
      for _, it in ipairs(r2) do out[#out + 1] = it end
    end
  end
  return out
end

function sw_import_media(paths, bin_name)
  local p = sw_project()
  local mp = sw_mp(p)
  local idx = sw_build_index(p)
  local folder = idx.root
  local binpath = ''
  if bin_name ~= nil and tostring(bin_name) ~= '' then
    local cleanname = tostring(bin_name):gsub('^/+', ''):gsub('/+$', '')
    local existing = idx.folders[sw_norm(cleanname)]
    if existing then
      folder = existing
      binpath = cleanname
    else
      local cur = idx.root
      local acc = ''
      for part in string.gmatch(cleanname, '[^/]+') do
        acc = (acc == '' and part or (acc .. '/' .. part))
        local found = nil
        local subs = sw_try(function() return cur:GetSubFolderList() end) or {}
        for _, sf in ipairs(subs) do
          local nm = sw_try(function() return sf:GetName() end)
          if nm and string.lower(nm) == string.lower(part) then found = sf; break end
        end
        if not found then
          local ok, res = pcall(function() return mp:AddSubFolder(cur, part) end)
          if not (ok and res) then sw_fail('Could not create bin "' .. part .. '": ' .. tostring(res)) end
          found = res
        end
        cur = found
      end
      folder = cur
      binpath = acc
    end
  end
  pcall(function() mp:SetCurrentFolder(folder) end)
  pcall(function() mp:RefreshFolders() end)
  local valid, missing, infos = {}, {}, {}
  for _, path in ipairs(paths or {}) do
    local path_s = tostring(path)
    local exists = true
    if bmd ~= nil and bmd.fileexists ~= nil then
      local okf, f = pcall(bmd.fileexists, path_s)
      if okf then exists = (f and true or false) end
    end
    if exists then
      valid[#valid + 1] = path_s
      infos[#infos + 1] = { FilePath = path_s }
    else
      missing[#missing + 1] = path_s
    end
  end
  local imported = {}
  if #infos > 0 then
    local ok, res = pcall(function() return mp:ImportMedia(infos) end)
    if ok and type(res) == 'table' then
      for _, it in ipairs(res) do imported[#imported + 1] = it end
    end
    if #imported < #valid then
      local have = {}
      for _, it in ipairs(imported) do
        local fp = sw_try(function() return it:GetClipProperty('File Path') end)
        if fp then have[sw_norm(fp)] = true end
      end
      local todos = {}
      for _, path_s in ipairs(valid) do
        if not have[sw_norm(path_s)] then todos[#todos + 1] = path_s end
      end
      if #todos > 0 then
        local extra = sw_storage_import_paths(todos)
        for _, it in ipairs(extra) do imported[#imported + 1] = it end
      end
    end
  end
  local names = {}
  local items = {}
  for _, it in ipairs(imported) do
    local nm = sw_try(function() return it:GetName() end) or '?'
    names[#names + 1] = nm
    items[#items + 1] = {
      name = nm,
      path = sw_try(function() return it:GetClipProperty('File Path') end),
      uid = sw_try(function() return it:GetUniqueId() end),
      bin = binpath,
    }
  end
  pcall(function() mp:RefreshFolders() end)
  return sw_json({
    ok = ((#imported + #missing) > 0),
    requested = #(paths or {}),
    imported = #imported,
    names = names,
    items = items,
    missing = missing,
    bin = binpath,
  })
end

--@media_bins
function sw_create_bin(name, parent_path)
  if not name or tostring(name) == '' then sw_fail('Bin name is required') end
  local p = sw_project()
  local mp = sw_mp(p)
  local parent, clean_parent = sw_find_folder(parent_path or '', p)
  local nm = tostring(name)
  local existing = sw_try(function() return parent:GetSubFolderList() end) or {}
  for _, sf in ipairs(existing) do
    local sfn = sw_try(function() return sf:GetName() end)
    if sfn and string.lower(sfn) == string.lower(nm) then
      local path = (clean_parent == '' and nm) or (clean_parent .. '/' .. nm)
      return sw_json({ ok = true, created = false, path = path, uid = sw_try(function() return sf:GetUniqueId() end) })
    end
  end
  local ok, res = pcall(function() return mp:AddSubFolder(parent, nm) end)
  if not ok then sw_fail(tostring(res)) end
  if not res then sw_fail('AddSubFolder failed for "' .. nm .. '"') end
  local path = (clean_parent == '' and nm) or (clean_parent .. '/' .. nm)
  pcall(function() mp:RefreshFolders() end)
  return sw_json({ ok = true, created = true, path = path, uid = sw_try(function() return res:GetUniqueId() end) })
end

function sw_delete_bin(path)
  if path == nil or tostring(path) == '' then sw_fail('Bin path is required (cannot delete the root bin)') end
  local p = sw_project()
  local mp = sw_mp(p)
  local folder, clean = sw_find_folder(path, p)
  if clean == '' then sw_fail('Cannot delete the media pool root bin') end
  local ok, res = pcall(function() return mp:DeleteFolders({ folder }) end)
  if not ok then sw_fail(tostring(res)) end
  pcall(function() mp:RefreshFolders() end)
  return sw_json({ ok = (res and true or false), deleted = clean })
end

function sw_move_clips(clips, target_bin)
  if type(clips) ~= 'table' or #clips == 0 then sw_fail('clips must be a non-empty list of clip names/paths/unique ids') end
  if target_bin == nil or tostring(target_bin) == '' then sw_fail('target_bin path is required') end
  local p = sw_project()
  local mp = sw_mp(p)
  local idx = sw_build_index(p)
  local target, clean = sw_find_folder(target_bin, p, idx)
  local objs, names, notfound = {}, {}, {}
  for _, q in ipairs(clips) do
    local ok, rec = pcall(sw_find_clip_rec, q, p, idx)
    if ok and rec then objs[#objs + 1] = rec.clip; names[#names + 1] = rec.name else notfound[#notfound + 1] = tostring(q) end
  end
  if #objs == 0 then sw_fail('No matching clips found to move') end
  local pc_ok, pc_res = pcall(function() return mp:MoveClips(objs, target) end)
  if not pc_ok then sw_fail(tostring(pc_res)) end
  pcall(function() mp:RefreshFolders() end)
  return sw_json({ ok = (pc_res and true or false), moved = #objs, target_bin = clean, clips = names, not_found = notfound })
end

function sw_delete_clips(clips)
  if type(clips) ~= 'table' or #clips == 0 then sw_fail('clips must be a non-empty list of clip names/paths/unique ids') end
  local p = sw_project()
  local mp = sw_mp(p)
  local idx = sw_build_index(p)
  local objs, names, notfound = {}, {}, {}
  for _, q in ipairs(clips) do
    local ok, rec = pcall(sw_find_clip_rec, q, p, idx)
    if ok and rec then objs[#objs + 1] = rec.clip; names[#names + 1] = rec.name else notfound[#notfound + 1] = tostring(q) end
  end
  if #objs == 0 then sw_fail('No matching clips found to delete') end
  local ok, res = pcall(function() return mp:DeleteClips(objs) end)
  if not ok then sw_fail(tostring(res)) end
  pcall(function() mp:RefreshFolders() end)
  return sw_json({ ok = (res and true or false), deleted = #objs, clips = names, not_found = notfound })
end

function sw_relink_clips(clips, folder_path)
  if type(clips) ~= 'table' or #clips == 0 then sw_fail('clips must be a non-empty list') end
  if not folder_path or tostring(folder_path) == '' then sw_fail('folder_path is required') end
  local p = sw_project()
  local mp = sw_mp(p)
  local idx = sw_build_index(p)
  local objs, names = {}, {}
  for _, q in ipairs(clips) do
    local ok, rec = pcall(sw_find_clip_rec, q, p, idx)
    if ok and rec then objs[#objs + 1] = rec.clip; names[#names + 1] = rec.name end
  end
  if #objs == 0 then sw_fail('No matching clips found to relink') end
  local ok, res = pcall(function() return mp:RelinkClips(objs, tostring(folder_path)) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), relinked = #objs, clips = names, folder = folder_path })
end

--@media_clip_ops
function sw_link_proxy(clip, proxy_path)
  if not proxy_path or tostring(proxy_path) == '' then sw_fail('proxy_path is required') end
  local p = sw_project()
  local c = sw_find_clip(clip, p)
  local ok, res = pcall(function() return c:LinkProxyMedia(tostring(proxy_path)) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), clip = sw_try(function() return c:GetName() end), proxy_path = proxy_path })
end

function sw_link_full_res(clip, full_path)
  if not full_path or tostring(full_path) == '' then sw_fail('full_path is required') end
  local p = sw_project()
  local c = sw_find_clip(clip, p)
  local ok, res = pcall(function() return c:LinkFullResolutionMedia(tostring(full_path)) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), clip = sw_try(function() return c:GetName() end), full_path = full_path })
end

function sw_unlink_proxy(clip)
  local p = sw_project()
  local c = sw_find_clip(clip, p)
  local ok, res = pcall(function() return c:UnlinkProxyMedia() end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), clip = sw_try(function() return c:GetName() end) })
end

function sw_replace_clip(clip, new_path, preserve_subclip)
  if not new_path or tostring(new_path) == '' then sw_fail('new_path is required') end
  local p = sw_project()
  local c = sw_find_clip(clip, p)
  local ok, res
  if preserve_subclip == true or preserve_subclip == 1 or preserve_subclip == '1' then
    ok, res = pcall(function() return c:ReplaceClipPreserveSubClip(tostring(new_path)) end)
  else
    ok, res = pcall(function() return c:ReplaceClip(tostring(new_path)) end)
  end
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), clip = sw_try(function() return c:GetName() end), new_path = new_path })
end

--@media_clip_props
function sw_get_clip(clip, include_properties, include_metadata, include_markers)
  local p = sw_project()
  local idx = sw_build_index(p)
  local rec = sw_find_clip_rec(clip, p, idx)
  local out = sw_ser_clip(rec, true)
  if include_metadata == false or include_metadata == 0 or include_metadata == '0' then
    out.metadata = nil
  end
  if include_properties == false or include_properties == 0 or include_properties == '0' then
    out.properties = nil
  end
  if include_markers == false or include_markers == 0 or include_markers == '0' then
    out.markers = nil
  end
  return sw_json(out)
end

function sw_set_clip_properties(clip, properties)
  if type(properties) ~= 'table' then sw_fail('properties must be an object of clip property names to values') end
  local p = sw_project()
  local c = sw_find_clip(clip, p)
  local results = {}
  local all_ok = true
  local n = 0
  for k, v in pairs(properties) do
    local key = tostring(k)
    -- Keep the original Lua type for values: some properties require numbers (e.g. 'Super Scale' = 1..4)
    -- while others require strings (e.g. 'FPS' = '30'). Only booleans are normalized to '1'/'0'.
    local val = v
    if type(v) == 'boolean' then val = v and '1' or '0' end
    local ok, res = pcall(function() return c:SetClipProperty(key, val) end)
    local good = (ok and res) and true or false
    results[key] = good
    n = n + 1
    if not good then all_ok = false end
  end
  return sw_json({ ok = all_ok, count = n, results = results, clip = sw_try(function() return c:GetName() end) })
end

function sw_get_clip_metadata(clip, metadata_type)
  local p = sw_project()
  local c = sw_find_clip(clip, p)
  local ok, res
  if metadata_type ~= nil and tostring(metadata_type) ~= '' then
    ok, res = pcall(function() return c:GetMetadata(tostring(metadata_type)) end)
  else
    ok, res = pcall(function() return c:GetMetadata() end)
  end
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ clip = sw_try(function() return c:GetName() end), metadata = res })
end

function sw_set_clip_metadata(clip, metadata)
  if type(metadata) ~= 'table' then sw_fail('metadata must be an object of key/value pairs') end
  local p = sw_project()
  local c = sw_find_clip(clip, p)
  local ok, res = pcall(function() return c:SetMetadata(metadata) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), clip = sw_try(function() return c:GetName() end) })
end

--@media_clip_appearance
function sw_clip_appearance(clip, color, add_flag, clear_flags)
  local p = sw_project()
  local c = sw_find_clip(clip, p)
  local out = { ok = true }
  if color ~= nil then
    if tostring(color) == '' then
      local o, r = pcall(function() return c:ClearClipColor() end)
      out.color_ok = (o and r) and true or false
    else
      local o, r = pcall(function() return c:SetClipColor(tostring(color)) end)
      out.color_ok = (o and r) and true or false
    end
    if not out.color_ok then out.ok = false end
  end
  if add_flag ~= nil and tostring(add_flag) ~= '' then
    local o, r = pcall(function() return c:AddFlag(tostring(add_flag)) end)
    out.flag_added = (o and r) and true or false
    if not out.flag_added then out.ok = false end
  end
  if clear_flags ~= nil and tostring(clear_flags) ~= '' then
    local o, r = pcall(function() return c:ClearFlags(tostring(clear_flags)) end)
    out.flags_cleared = (o and r) and true or false
    if not out.flags_cleared then out.ok = false end
  end
  out.color = sw_try(function() return c:GetClipColor() end) or ''
  out.flags = sw_try(function() return c:GetFlagList() end) or {}
  return sw_json(out)
end

--@media_clip_markers
function sw_get_clip_markers(clip)
  local p = sw_project()
  local c = sw_find_clip(clip, p)
  local markers = sw_markers_array(c)
  return sw_json({ clip = sw_try(function() return c:GetName() end), count = #markers, markers = markers })
end

function sw_add_clip_marker(clip, frame, name, note, color, duration, custom_data)
  local p = sw_project()
  local c = sw_find_clip(clip, p)
  local f = tonumber(frame)
  if f == nil then sw_fail('frame is required (0-based from start of the media pool clip)') end
  local dur = math.max(1, tonumber(duration) or 1)
  local cd = (custom_data ~= nil and tostring(custom_data) ~= '') and tostring(custom_data) or nil
  local ok, res
  if cd then
    ok, res = pcall(function() return c:AddMarker(f, color or 'Blue', name or '', note or '', dur, cd) end)
  else
    ok, res = pcall(function() return c:AddMarker(f, color or 'Blue', name or '', note or '', dur) end)
  end
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), frame = f, clip = sw_try(function() return c:GetName() end) })
end

function sw_delete_clip_marker(clip, frame, color, custom_data)
  local p = sw_project()
  local c = sw_find_clip(clip, p)
  local ok, res, what
  if frame ~= nil then
    local f = tonumber(frame)
    if not f then sw_fail('frame must be a number') end
    what = 'frame'
    ok, res = pcall(function() return c:DeleteMarkerAtFrame(f) end)
  elseif custom_data ~= nil and tostring(custom_data) ~= '' then
    what = 'custom_data'
    ok, res = pcall(function() return c:DeleteMarkerByCustomData(tostring(custom_data)) end)
  elseif color ~= nil and tostring(color) ~= '' then
    what = 'color'
    ok, res = pcall(function() return c:DeleteMarkersByColor(tostring(color)) end)
  else
    sw_fail('Specify frame, color (use "All" for every marker) or custom_data')
  end
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), by = what, clip = sw_try(function() return c:GetName() end) })
end

--@media_timeline_from_clips
function sw_create_timeline_from_clips(name, clips)
  if not name or tostring(name) == '' then sw_fail('Timeline name is required') end
  if type(clips) ~= 'table' or #clips == 0 then sw_fail('clips must be a non-empty list of clip names/paths/unique ids') end
  local p = sw_project()
  local mp = sw_mp(p)
  local idx = sw_build_index(p)
  local infos = {}
  for _, q in ipairs(clips) do
    local rec = sw_find_clip_rec(q, p, idx)
    infos[#infos + 1] = { mediaPoolItem = rec.clip }
  end
  local ok, tl = pcall(function() return mp:CreateTimelineFromClips(tostring(name), infos) end)
  if not ok then sw_fail(tostring(tl)) end
  if not tl then sw_fail('CreateTimelineFromClips failed (name may already exist)') end
  sw_wait(0.25)
  return sw_json({ ok = true, timeline = sw_ser_timeline(tl, { include_items = false }), clips_used = #infos })
end
