-- Gallery: albums, grabbing stills, exporting stills.

--@gallery_info
function sw_gallery_info()
  local g = sw_try(function() return sw_resolve():GetGallery() end)
  if not g then sw_fail('Gallery is not available') end
  local out = {}
  local cur = sw_try(function() return g:GetCurrentStillAlbum() end)
  if cur then out.current_album = sw_try(function() return g:GetAlbumName(cur) end) end
  local function album_list(albums)
    local arr = {}
    if type(albums) == 'table' then
      for i, a in ipairs(albums) do
        local nm = sw_try(function() return g:GetAlbumName(a) end)
        local stills = sw_try(function() return a:GetStills() end)
        arr[#arr + 1] = { index = i - 1, name = nm or '', still_count = (type(stills) == 'table') and #stills or 0 }
      end
    end
    return arr
  end
  out.still_albums = album_list(sw_try(function() return g:GetGalleryStillAlbums() end))
  out.powergrade_albums = album_list(sw_try(function() return g:GetGalleryPowerGradeAlbums() end))
  return sw_json(out)
end

--@gallery_stills
function sw_gallery_grab_still(timeline)
  local r = sw_resolve()
  local tl = sw_get_timeline_obj(timeline)
  -- GrabStill reliably works while the Color page is showing the timeline; switch briefly and restore.
  local prev = sw_try(function() return r:GetCurrentPage() end)
  if prev ~= 'color' then
    pcall(function() r:OpenPage('color') end)
    sw_wait(0.6)
  end
  local ok, still = pcall(function() return tl:GrabStill() end)
  if prev ~= nil and prev ~= 'color' then
    pcall(function() r:OpenPage(prev) end)
    sw_wait(0.25)
  end
  if not ok then sw_fail(tostring(still)) end
  if not still then sw_fail('GrabStill returned nil (put the playhead over a video clip on the current timeline first)') end
  sw_wait(0.15)
  local g = sw_try(function() return r:GetGallery() end)
  local out = { ok = true, grabbed = true, page_restored = prev or 'color' }
  if g then
    local cur = sw_try(function() return g:GetCurrentStillAlbum() end)
    if cur then
      out.album = sw_try(function() return g:GetAlbumName(cur) end)
      local stills = sw_try(function() return cur:GetStills() end)
      out.album_still_count = (type(stills) == 'table') and #stills or nil
    end
  end
  return sw_json(out)
end

function sw_gallery_export_album(album_index, power_grade, folder_path, prefix, format)
  if not folder_path or tostring(folder_path) == '' then sw_fail('folder_path is required') end
  local g = sw_try(function() return sw_resolve():GetGallery() end)
  if not g then sw_fail('Gallery is not available') end
  local use_pg = sw_bool(power_grade, false)
  local albums = use_pg and sw_try(function() return g:GetGalleryPowerGradeAlbums() end) or sw_try(function() return g:GetGalleryStillAlbums() end)
  if type(albums) ~= 'table' or #albums == 0 then sw_fail('No gallery albums found') end
  local idx = tonumber(album_index) or 0
  local album = albums[idx + 1]
  if not album then sw_fail('Album index out of range: ' .. tostring(idx) .. ' (albums: ' .. tostring(#albums) .. ')') end
  local stills = sw_try(function() return album:GetStills() end) or {}
  if #stills == 0 then sw_fail('Album has no stills') end
  local nm = sw_try(function() return g:GetAlbumName(album) end) or ''
  local ok, res = pcall(function() return album:ExportStills(stills, tostring(folder_path), tostring(prefix or 'still'), tostring(format or 'png')) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), album = nm, album_index = idx, exported = #stills, folder_path = folder_path, format = format or 'png' })
end
