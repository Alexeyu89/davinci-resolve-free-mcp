-- System / application level functions.

--@system_ping
function sw_ping()
  local r = sw_resolve()
  local ver = sw_try(function() return r:GetVersion() end)
  local fields = nil
  if type(ver) == 'table' then
    fields = {}
    for i = 1, 8 do
      if ver[i] ~= nil then fields[#fields + 1] = ver[i] else break end
    end
    if #fields == 0 then fields = nil end
  end
  return sw_json({
    ok = true,
    version = sw_try(function() return r:GetVersionString() end),
    version_fields = fields,
    product = sw_try(function() return r:GetProductName() end),
    is_studio = sw_try(function() return r:IsStudio() end),
  })
end

--@system_info
function sw_info()
  local r = sw_resolve()
  local out = {}
  out.version = sw_try(function() return r:GetVersionString() end)
  out.product = sw_try(function() return r:GetProductName() end)
  out.is_studio = sw_try(function() return r:IsStudio() end)
  out.current_page = sw_try(function() return r:GetCurrentPage() end)
  out.keyframe_mode = sw_try(function() return r:GetKeyframeMode() end)
  local pm = sw_pm()
  local folder = sw_try(function() return pm:GetCurrentFolder() end)
  out.project_folder = folder
  local projects = sw_try(function() return pm:GetProjectListInCurrentFolder() end)
  out.projects_in_folder = type(projects) == 'table' and #projects or 0
  local p = sw_try(function() return pm:GetCurrentProject() end)
  if p then
    out.project = sw_ser_project(p)
    out.rendering = sw_try(function() return p:IsRenderingInProgress() end)
    local job_ids = sw_try(function() return p:GetRenderJobList() end)
    if type(job_ids) == 'table' then out.render_job_count = #job_ids end
  end
  return sw_json(out)
end

--@system_open_page
function sw_open_page(page)
  local r = sw_resolve()
  local name = string.lower(tostring(page or ''))
  local allowed = { media = true, photo = true, cut = true, edit = true, fusion = true, color = true, fairlight = true, deliver = true }
  if not allowed[name] then
    sw_fail('Invalid page "' .. tostring(page) .. '" (allowed: media, photo, cut, edit, fusion, color, fairlight, deliver)')
  end
  local ok, res = pcall(function() return r:OpenPage(name) end)
  if not ok then sw_fail(tostring(res)) end
  sw_wait(0.15)
  return sw_json({
    ok = (res and true or false),
    page = name,
    current_page = sw_try(function() return r:GetCurrentPage() end),
  })
end

--@system_keyframe_mode
function sw_set_keyframe_mode(mode)
  local r = sw_resolve()
  local m = tonumber(mode)
  if m == nil then sw_fail('mode must be a number (resolve.KEYFRAME_MODE_*: 0 all, 1 color, 2 sizing)') end
  local ok, res = pcall(function() return r:SetKeyframeMode(m) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), keyframe_mode = sw_try(function() return r:GetKeyframeMode() end) })
end

--@system_effects
function sw_get_effects(media_type, match)
  local r = sw_resolve()
  local mt = (media_type == nil or media_type == '') and 'video' or tostring(media_type)
  local ok, list = pcall(function() return r:GetEffectsList(mt) end)
  if not ok then sw_fail(tostring(list)) end
  local needle = match and string.lower(tostring(match)) or ''
  local out = {}
  local total = 0
  if type(list) == 'table' then
    for _, e in ipairs(list) do
      total = total + 1
      if type(e) == 'table' then
        local nm = tostring(e.name or '')
        local id = tostring(e.id or '')
        if needle == '' or string.find(string.lower(nm), needle, 1, true) or string.find(string.lower(id), needle, 1, true) then
          out[#out + 1] = { name = nm, id = id, category = e.category }
        end
      end
    end
  end
  return sw_json({ media_type = mt, total = total, count = #out, effects = out })
end
