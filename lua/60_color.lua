-- Color page: node graph inspection, LUTs, node metadata, CDL, DRX grades, LUT export.

--@color_helpers
function sw_item_graph(item_ref, layer, timeline)
  local tl = sw_get_timeline_obj(timeline)
  if item_ref == nil or item_ref == '' then
    local ok, g = pcall(function() return tl:GetNodeGraph() end)
    if not ok then sw_fail(tostring(g)) end
    if not g then sw_fail('Timeline:GetNodeGraph() returned nil') end
    return g, tl, nil
  end
  local it = sw_item_from_ref(item_ref, tl)
  local ok, g
  if layer ~= nil and tostring(layer) ~= '' then
    ok, g = pcall(function() return it:GetNodeGraph(tonumber(layer)) end)
  else
    ok, g = pcall(function() return it:GetNodeGraph() end)
  end
  if not ok then sw_fail(tostring(g)) end
  if not g then sw_fail('TimelineItem:GetNodeGraph() returned nil') end
  return g, tl, it
end

function sw_num_or_nil(v)
  if v == nil then return nil end
  local n = tonumber(v)
  return n
end

--@color_graph_get
function sw_get_node_graph(item_ref, layer, timeline)
  local g, tl, it = sw_item_graph(item_ref, layer, timeline)
  local out = sw_ser_graph(g)
  out.timeline = sw_try(function() return tl:GetName() end)
  if it then out.item = sw_ser_item_brief(it) end
  if layer ~= nil and tostring(layer) ~= '' then out.layer = tonumber(layer) end
  out.note = 'node indices are 1-based, as in the Resolve scripting API'
  return sw_json(out)
end

--@color_lut_node
function sw_set_lut(item_ref, node_index, lut_path, layer, timeline)
  if item_ref == nil or item_ref == '' then sw_fail('item_ref is required') end
  if not lut_path or tostring(lut_path) == '' then sw_fail('lut_path is required (absolute path to a .cube/.3dl LUT file)') end
  local idx = tonumber(node_index)
  if not idx then sw_fail('node_index is required (1-based)') end
  pcall(function() return sw_project():RefreshLUTList() end)
  local g = sw_item_graph(item_ref, layer, timeline)
  local ok, res = pcall(function() return g:SetLUT(idx, tostring(lut_path)) end)
  if not ok then sw_fail(tostring(res)) end
  local got = sw_try(function() return g:GetLUT(idx) end)
  local out = { ok = (res and true or false), node_index = idx, lut = got or '', lut_path = lut_path }
  if not out.ok then
    out.note = 'SetLUT returned false: the LUT file must be inside a Resolve LUT folder (Watch folder / ProgramData ... Support\\LUT) or referenced by its relative LUT path'
  end
  return sw_json(out)
end

function sw_set_node(item_ref, node_index, label, color, enabled, cache_mode, layer, timeline)
  if item_ref == nil or item_ref == '' then sw_fail('item_ref is required') end
  local idx = tonumber(node_index)
  if not idx then sw_fail('node_index is required (1-based)') end
  local g = sw_item_graph(item_ref, layer, timeline)
  local out = { ok = true, node_index = idx }
  if label ~= nil then
    local o, r = pcall(function() return g:SetNodeLabel(idx, tostring(label)) end)
    out.label_set = (o and r) and true or false
    if not out.label_set then out.ok = false end
  end
  if color ~= nil then
    local o, r = pcall(function() return g:SetNodeColor(idx, tostring(color)) end)
    out.color_set = (o and r) and true or false
    if not out.color_set then out.ok = false end
  end
  if enabled ~= nil then
    local val = sw_bool(enabled, true)
    local o, r = pcall(function() return g:SetNodeEnabled(idx, val) end)
    out.enabled_set = (o and r) and true or false
    if not out.enabled_set then out.ok = false end
  end
  if cache_mode ~= nil then
    local o, r = pcall(function() return g:SetNodeCacheMode(idx, tonumber(cache_mode) or 0) end)
    out.cache_set = (o and r) and true or false
    if not out.cache_set then out.ok = false end
  end
  out.node = {
    index = idx,
    label = sw_try(function() return g:GetNodeLabel(idx) end),
    color = sw_try(function() return g:GetNodeColor(idx) end),
    enabled = sw_try(function() return g:GetNodeEnabled(idx) end),
    cache_mode = sw_try(function() return g:GetNodeCacheMode(idx) end),
    lut = sw_try(function() return g:GetLUT(idx) end),
  }
  return sw_json(out)
end

--@color_cdl
function sw_cdl_string(v)
  if type(v) == 'table' then
    local parts = {}
    for i = 1, #v do parts[#parts + 1] = tostring(v[i]) end
    return table.concat(parts, ' ')
  end
  return tostring(v)
end

function sw_get_cdl(item_ref, node_index, timeline)
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local idx = tonumber(node_index) or 1
  local ok, res = pcall(function() return it:GetCDL(idx) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ item = sw_try(function() return it:GetName() end), node_index = idx, cdl = res })
end

function sw_set_cdl(item_ref, cdl, timeline)
  if type(cdl) ~= 'table' then sw_fail('cdl must be an object: {NodeIndex, Slope, Offset, Power, Saturation}') end
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local payload = {
    NodeIndex = tonumber(cdl.NodeIndex) or 1,
    Saturation = tonumber(cdl.Saturation) or 1.0,
  }
  if cdl.Slope ~= nil then payload.Slope = sw_cdl_string(cdl.Slope) end
  if cdl.Offset ~= nil then payload.Offset = sw_cdl_string(cdl.Offset) end
  if cdl.Power ~= nil then payload.Power = sw_cdl_string(cdl.Power) end
  if cdl.Saturation == nil then payload.Saturation = nil end
  local ok, res = pcall(function() return it:SetCDL(payload) end)
  if not ok then sw_fail(tostring(res)) end
  local after = sw_try(function() return it:GetCDL(payload.NodeIndex) end)
  return sw_json({ ok = (res and true or false), node_index = payload.NodeIndex, cdl = after })
end

--@color_grades
function sw_apply_grade_drx(item_ref, file_path, grade_mode, all_layers, layer, timeline)
  if not file_path or tostring(file_path) == '' then sw_fail('file_path is required (a .drx still export)') end
  local g = sw_item_graph(item_ref, layer, timeline)
  local gm = tonumber(grade_mode) or 0
  local al = sw_bool(all_layers, false)
  local km = sw_const_by_name('KEYFRAME_MODE_ALL', 0)
  local ok, res = pcall(function() return g:ApplyGradeFromDRX(tostring(file_path), gm, al, km) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), file_path = file_path, grade_mode = gm, apply_to_all_layers = al })
end

function sw_reset_grades(item_ref, layer, timeline)
  local g = sw_item_graph(item_ref, layer, timeline)
  local ok, res = pcall(function() return g:ResetAllGrades() end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false) })
end

function sw_export_item_lut(item_ref, file_path, lut_type, layer, timeline)
  if not file_path or tostring(file_path) == '' then sw_fail('file_path is required') end
  local tl = sw_get_timeline_obj(timeline)
  local it = sw_item_from_ref(item_ref, tl)
  local t = string.lower(tostring(lut_type or '33'))
  local consts = {
    ['17'] = 'EXPORT_LUT_17PTCUBE', ['33'] = 'EXPORT_LUT_33PTCUBE', ['65'] = 'EXPORT_LUT_65PTCUBE',
    ['panasonic'] = 'EXPORT_LUT_PANASONICVLUT', ['vlt'] = 'EXPORT_LUT_PANASONICVLUT',
  }
  local cname = consts[t]
  if not cname then sw_fail('lut_type must be 17, 33, 65 or panasonic') end
  local cval = sw_const_by_name(cname)
  if cval == nil then sw_fail('Resolve constant ' .. cname .. ' is not available') end
  local ok, res = pcall(function() return it:ExportLUT(cval, tostring(file_path)) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), file_path = file_path, lut_type = t })
end
