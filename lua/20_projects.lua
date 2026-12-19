-- Project manager / project lifecycle / project settings.

--@projects_list
function sw_list_projects()
  local pm = sw_pm()
  local out = { projects = {}, folders = {} }
  out.current_folder = sw_try(function() return pm:GetCurrentFolder() end)
  local list = sw_try(function() return pm:GetProjectListInCurrentFolder() end)
  if type(list) == 'table' then
    for _, v in ipairs(list) do out.projects[#out.projects + 1] = tostring(v) end
    table.sort(out.projects)
  end
  local folders = sw_try(function() return pm:GetFolderListInCurrentFolder() end)
  if type(folders) == 'table' then
    for _, v in ipairs(folders) do out.folders[#out.folders + 1] = tostring(v) end
    table.sort(out.folders)
  end
  out.attributes = sw_try(function() return pm:GetProjectAttributesInCurrentFolder() end)
  local cur = sw_try(function() return pm:GetCurrentProject() end)
  if cur then
    out.current = sw_try(function() return cur:GetName() end)
    if out.current then out.projects_include_current = true end
  end
  return sw_json(out)
end

--@projects_load
function sw_load_project(name)
  if not name or name == '' then sw_fail('Project name is required') end
  local pm = sw_pm()
  local ok, p = pcall(function() return pm:LoadProject(name) end)
  if not ok then sw_fail(tostring(p)) end
  sw_wait(0.8)
  local cur = sw_try(function() return pm:GetCurrentProject() end)
  local cur_name = cur and sw_try(function() return cur:GetName() end) or nil
  if not p or not cur then sw_fail('LoadProject failed: project not found or could not be loaded: ' .. tostring(name)) end
  return sw_json({ ok = true, requested = name, loaded = true, current = cur_name, project = sw_ser_project(cur) })
end

--@projects_create
function sw_create_project(name, fps, width, height, media_path)
  if not name or name == '' then sw_fail('Project name is required') end
  local pm = sw_pm()
  local mp_arg = nil
  if media_path ~= nil and tostring(media_path) ~= '' then mp_arg = tostring(media_path) end
  local okc, p
  if mp_arg then
    okc, p = pcall(function() return pm:CreateProject(name, mp_arg) end)
  else
    okc, p = pcall(function() return pm:CreateProject(name) end)
  end
  if not okc then sw_fail(tostring(p)) end
  if not p then sw_fail('CreateProject failed (a project named "' .. tostring(name) .. '" may already exist)') end
  sw_wait(1.0)
  local fps_s = tostring(tonumber(fps) or 60)
  local w_s = tostring(tonumber(width) or 1920)
  local h_s = tostring(tonumber(height) or 1080)
  local settings = {
    timelineFrameRate = fps_s,
    timelinePlaybackFrameRate = fps_s,
    timelineResolutionWidth = w_s,
    timelineResolutionHeight = h_s,
    timelineDropFrameTimecode = '0',
  }
  local applied = {}
  local oks, ress = pcall(function() return p:SetSettings(settings) end)
  if oks and ress then
    for k, _ in pairs(settings) do applied[k] = true end
  else
    for k, v in pairs(settings) do
      local ok1, r1 = pcall(function() return p:SetSetting(k, v) end)
      applied[k] = (ok1 and r1) and true or false
    end
  end
  sw_wait(0.4)
  local st = sw_try(function() return p:GetSettings() end) or {}
  return sw_json({
    ok = true,
    project = sw_try(function() return p:GetName() end),
    settings = applied,
    fps = st.timelineFrameRate,
    width = st.timelineResolutionWidth,
    height = st.timelineResolutionHeight,
  })
end

--@projects_save
function sw_save_project()
  local pm = sw_pm()
  local p = pm:GetCurrentProject()
  if not p then sw_fail('No project is currently open') end
  local ok, res = pcall(function() return pm:SaveProject() end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ saved = (res and true or false), project = sw_try(function() return p:GetName() end) })
end

--@projects_close
function sw_close_project(save)
  local pm = sw_pm()
  local p = pm:GetCurrentProject()
  if not p then sw_fail('No project is currently open') end
  local saved = nil
  if save ~= false then
    saved = sw_try(function() return pm:SaveProject() end)
    sw_wait(0.3)
  end
  local ok, res = pcall(function() return pm:CloseProject(p) end)
  if not ok then sw_fail(tostring(res)) end
  sw_wait(0.4)
  local cur = sw_try(function() return pm:GetCurrentProject() end)
  return sw_json({
    ok = (res and true or false),
    saved = saved,
    current = cur and sw_try(function() return cur:GetName() end) or nil,
  })
end

--@projects_delete
function sw_delete_project(name)
  if not name or name == '' then sw_fail('Project name is required') end
  local pm = sw_pm()
  local cur = sw_try(function() return pm:GetCurrentProject() end)
  local cur_name = cur and sw_try(function() return cur:GetName() end) or nil
  if cur_name == name then
    sw_fail('Cannot delete the project that is currently open; load another project first')
  end
  local ok, res = pcall(function() return pm:DeleteProject(name) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), deleted = name })
end

--@projects_io
function sw_import_project(path, name)
  if not path or tostring(path) == '' then sw_fail('file_path is required') end
  local pm = sw_pm()
  local nm = nil
  if name ~= nil and tostring(name) ~= '' then nm = tostring(name) end
  local ok, res
  if nm then
    ok, res = pcall(function() return pm:ImportProject(path, nm) end)
  else
    ok, res = pcall(function() return pm:ImportProject(path) end)
  end
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), imported = path, name = nm })
end

function sw_export_project(file_path, name, with_stills_luts)
  if not file_path or tostring(file_path) == '' then sw_fail('file_path is required') end
  local pm = sw_pm()
  local nm = name
  if nm == nil or tostring(nm) == '' then
    local p = pm:GetCurrentProject()
    if not p then sw_fail('No project is currently open and no project name was given') end
    nm = sw_try(function() return p:GetName() end)
  end
  local with_stills = true
  if with_stills_luts == false or with_stills_luts == 0 or with_stills_luts == '0' then with_stills = false end
  local ok, res = pcall(function() return pm:ExportProject(nm, file_path, with_stills) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), project = nm, file_path = file_path })
end

function sw_archive_project(file_path, name, src_media, render_cache, proxy_media)
  if not file_path or tostring(file_path) == '' then sw_fail('file_path is required') end
  local pm = sw_pm()
  local nm = name
  if nm == nil or tostring(nm) == '' then
    local p = pm:GetCurrentProject()
    if not p then sw_fail('No project is currently open and no project name was given') end
    nm = sw_try(function() return p:GetName() end)
  end
  local a_src = (src_media ~= false and src_media ~= 0 and src_media ~= '0')
  local a_cache = (render_cache ~= false and render_cache ~= 0 and render_cache ~= '0')
  local a_proxy = (proxy_media == true or proxy_media == 1 or proxy_media == '1')
  local ok, res = pcall(function() return pm:ArchiveProject(nm, file_path, a_src, a_cache, a_proxy) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), project = nm, file_path = file_path })
end

function sw_restore_project(file_path, name)
  if not file_path or tostring(file_path) == '' then sw_fail('file_path is required') end
  local pm = sw_pm()
  local nm = nil
  if name ~= nil and tostring(name) ~= '' then nm = tostring(name) end
  local ok, res
  if nm then
    ok, res = pcall(function() return pm:RestoreProject(file_path, nm) end)
  else
    ok, res = pcall(function() return pm:RestoreProject(file_path) end)
  end
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), file_path = file_path, name = nm })
end

--@projects_folders
function sw_open_folder(folder)
  local pm = sw_pm()
  local f = tostring(folder or '')
  local ok, res
  if f == '' or f == '/' then
    ok, res = pcall(function() return pm:GotoRootFolder() end)
  elseif f == '..' then
    ok, res = pcall(function() return pm:GotoParentFolder() end)
  else
    ok, res = pcall(function() return pm:OpenFolder(f) end)
  end
  if not ok then sw_fail(tostring(res)) end
  return sw_json({
    ok = (res and true or false),
    folder = sw_try(function() return pm:GetCurrentFolder() end),
    projects = sw_try(function() return pm:GetProjectListInCurrentFolder() end),
  })
end

function sw_create_folder(name)
  if not name or tostring(name) == '' then sw_fail('Folder name is required') end
  local pm = sw_pm()
  local ok, res = pcall(function() return pm:CreateFolder(tostring(name)) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), folder = sw_try(function() return pm:GetCurrentFolder() end) })
end

--@projects_settings
function sw_normalize_settings(t)
  local out = {}
  if type(t) ~= 'table' then return out end
  for k, v in pairs(t) do
    local key = tostring(k)
    if type(v) == 'boolean' then
      out[key] = v and '1' or '0'
    elseif v ~= nil and type(v) ~= 'table' then
      out[key] = tostring(v)
    elseif type(v) == 'table' then
      out[key] = v
    end
  end
  return out
end

function sw_get_settings(keys, match)
  local p = sw_project()
  local all = sw_try(function() return p:GetSettings() end)
  if type(all) ~= 'table' then sw_fail('Project:GetSettings() is not available') end
  local wanted = nil
  if type(keys) == 'table' and #keys > 0 then
    wanted = {}
    for _, k in ipairs(keys) do wanted[tostring(k)] = true end
  end
  local needle = match and string.lower(tostring(match)) or ''
  local out = {}
  local n = 0
  for k, v in pairs(all) do
    if type(k) == 'string' and k:sub(1, 2) ~= '__' then
      local keep = true
      if wanted and not wanted[k] then keep = false end
      if keep and needle ~= '' and not string.find(string.lower(k), needle, 1, true) then keep = false end
      if keep then out[k] = v; n = n + 1 end
    end
  end
  return sw_json({ count = n, settings = out })
end

function sw_set_settings(settings)
  if type(settings) ~= 'table' then sw_fail('settings must be an object of key/value pairs') end
  local p = sw_project()
  local norm = sw_normalize_settings(settings)
  local count = 0
  for _ in pairs(norm) do count = count + 1 end
  if count == 0 then sw_fail('settings is empty') end
  local ok, res = pcall(function() return p:SetSettings(norm) end)
  if not ok then sw_fail(tostring(res)) end
  if res then return sw_json({ ok = true, applied = norm }) end
  -- Batch call returned false: apply one by one to report which keys fail.
  local results = {}
  local all_ok = true
  local ok_keys = 0
  for k, v in pairs(norm) do
    local o1, r1 = pcall(function() return p:SetSetting(k, v) end)
    local good = (o1 and r1) and true or false
    results[k] = good
    if good then ok_keys = ok_keys + 1 else all_ok = false end
  end
  return sw_json({ ok = all_ok, results = results, ok_keys = ok_keys, note = 'batch SetSettings returned false; retried one-by-one via SetSetting' })
end

function sw_set_setting(key, value)
  if not key or tostring(key) == '' then sw_fail('Setting key is required') end
  local p = sw_project()
  local k = tostring(key)
  local v
  if type(value) == 'boolean' then v = value and '1' or '0' else v = tostring(value) end
  local ok, res = pcall(function() return p:SetSetting(k, v) end)
  if not ok then sw_fail(tostring(res)) end
  local after = sw_try(function() return p:GetSetting(k) end)
  return sw_json({ ok = (res and true or false), key = k, value = v, now = after })
end
