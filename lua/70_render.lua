-- Render (Deliver page): config, formats/codecs, jobs, rendering, frame/still export.

--@render_helpers
function sw_render_format_ext(fmt, p)
  local f = tostring(fmt)
  local formats = sw_try(function() return p:GetRenderFormats() end) or {}
  for _, ext in pairs(formats) do
    if type(ext) == 'string' and string.lower(ext) == string.lower(f) then return ext end
  end
  for name, ext in pairs(formats) do
    if type(name) == 'string' and string.lower(name) == string.lower(f) and type(ext) == 'string' then return ext end
  end
  -- tolerate common aliases
  local low = string.lower(f)
  if low == 'prores' then return 'mov' end
  if low == 'h264' or low == 'h265' then return 'mp4' end
  return f
end

function sw_render_codec_id(p, ext, codec)
  local c = tostring(codec)
  local codecs = sw_try(function() return p:GetRenderCodecs(ext) end) or {}
  for _, id in pairs(codecs) do
    if type(id) == 'string' and string.lower(id) == string.lower(c) then return id end
  end
  for name, id in pairs(codecs) do
    if type(name) == 'string' and string.lower(name) == string.lower(c) and type(id) == 'string' then return id end
  end
  return c
end

--@render_config
function sw_render_get_config()
  local p = sw_project()
  local st = sw_try(function() return p:GetSettings() end) or {}
  local out = {}
  local cur = sw_try(function() return p:GetCurrentRenderFormatAndCodec() end)
  out.current = cur
  out.video_formats = sw_try(function() return p:GetRenderFormats() end)
  out.audio_formats = sw_try(function() return p:GetAudioRenderFormats() end)
  out.presets = sw_try(function() return p:GetRenderPresetList() end)
  out.quick_export_presets = sw_try(function() return p:GetQuickExportRenderPresets() end)
  if type(cur) == 'table' and cur.format then
    out.codecs_for_current_format = sw_try(function() return p:GetRenderCodecs(cur.format) end)
    out.resolutions_for_current = sw_try(function() return p:GetRenderResolutions(cur.format, cur.codec) end)
  end
  local mode = sw_try(function() return p:GetCurrentRenderMode() end)
  out.current_mode = mode
  out.mode_note = 'render mode: 0 = Individual clips, 1 = Single clip'
  out.project_fps = st.timelineFrameRate
  out.project_width = st.timelineResolutionWidth
  out.project_height = st.timelineResolutionHeight
  out.in_progress = sw_try(function() return p:IsRenderingInProgress() end) or false
  return sw_json(out)
end

--@render_settings
function sw_render_set_format(format, codec)
  if not format or tostring(format) == '' then sw_fail('format is required (e.g. "mp4", "mov", "QuickTime", "mp3")') end
  local p = sw_project()
  local ext = sw_render_format_ext(format, p)
  local cod = codec
  if cod == nil or tostring(cod) == '' then
    local cur = sw_try(function() return p:GetCurrentRenderFormatAndCodec() end) or {}
    cod = cur.codec
    if cod == nil then sw_fail('codec is required when no codec is currently selected') end
  else
    cod = sw_render_codec_id(p, ext, cod)
  end
  local ok, res = pcall(function() return p:SetCurrentRenderFormatAndCodec(ext, cod) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({
    ok = (res and true or false),
    format = ext,
    codec = cod,
    current = sw_try(function() return p:GetCurrentRenderFormatAndCodec() end),
  })
end

function sw_render_set_mode(mode)
  local m = nil
  if type(mode) == 'string' then
    local s = string.lower(mode)
    if s == 'individual' or s == 'individual clips' or s == 'individual_clips' or s == '0' then m = 0
    elseif s == 'single' or s == 'single clip' or s == 'single_clip' or s == '1' then m = 1 end
  end
  if m == nil then m = tonumber(mode) end
  if m == nil then sw_fail('mode must be 0 (Individual clips) or 1 (Single clip)') end
  local p = sw_project()
  local ok, res = pcall(function() return p:SetCurrentRenderMode(m) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), current_mode = sw_try(function() return p:GetCurrentRenderMode() end) })
end

function sw_render_codecs(format)
  if not format or tostring(format) == '' then sw_fail('format is required (e.g. "mp4")') end
  local p = sw_project()
  local ext = sw_render_format_ext(format, p)
  local codecs = sw_try(function() return p:GetRenderCodecs(ext) end)
  if type(codecs) ~= 'table' then sw_fail('No codecs available for format "' .. tostring(format) .. '"') end
  return sw_json({ format = ext, codecs = codecs })
end

function sw_render_resolutions(format, codec)
  local p = sw_project()
  local ext, cod = nil, nil
  if format ~= nil and tostring(format) ~= '' then
    ext = sw_render_format_ext(format, p)
    if codec ~= nil and tostring(codec) ~= '' then cod = sw_render_codec_id(p, ext, codec) end
  end
  local ok, res
  if ext and cod then ok, res = pcall(function() return p:GetRenderResolutions(ext, cod) end)
  elseif ext then ok, res = pcall(function() return p:GetRenderResolutions(ext) end)
  else ok, res = pcall(function() return p:GetRenderResolutions() end) end
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ format = ext, codec = cod, resolutions = res })
end

function sw_render_load_preset(name)
  if not name or tostring(name) == '' then sw_fail('Preset name is required') end
  local p = sw_project()
  local ok, res = pcall(function() return p:LoadRenderPreset(tostring(name)) end)
  if not ok then sw_fail(tostring(res)) end
  local out = { ok = (res and true or false), preset = name }
  if out.ok then
    out.current = sw_try(function() return p:GetCurrentRenderFormatAndCodec() end)
    out.current_mode = sw_try(function() return p:GetCurrentRenderMode() end)
  end
  return sw_json(out)
end

function sw_render_save_preset(name)
  if not name or tostring(name) == '' then sw_fail('Preset name is required') end
  local p = sw_project()
  local ok, res = pcall(function() return p:SaveAsNewRenderPreset(tostring(name)) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), preset = name })
end

--@render_jobs
function sw_render_prepare_settings(target_dir, filename, format, codec, mark_in, mark_out, extra)
  if not target_dir or tostring(target_dir) == '' then sw_fail('target_dir is required (absolute output directory)') end
  local p = sw_project()
  local cur = sw_try(function() return p:GetCurrentRenderFormatAndCodec() end) or {}
  if format ~= nil and tostring(format) ~= '' then
    local ext = sw_render_format_ext(format, p)
    local cod
    if codec ~= nil and tostring(codec) ~= '' then cod = sw_render_codec_id(p, ext, codec) else cod = cur.codec end
    if cod == nil then sw_fail('codec is required') end
    local okf, resf = pcall(function() return p:SetCurrentRenderFormatAndCodec(ext, cod) end)
    if not okf then sw_fail(tostring(resf)) end
    if not resf then sw_fail('SetCurrentRenderFormatAndCodec failed for format "' .. ext .. '" / codec "' .. tostring(cod) .. '"') end
  elseif codec ~= nil and tostring(codec) ~= '' then
    local ext = cur.format
    if not ext then sw_fail('format is required') end
    local cod = sw_render_codec_id(p, ext, codec)
    local okf, resf = pcall(function() return p:SetCurrentRenderFormatAndCodec(ext, cod) end)
    if not okf then sw_fail(tostring(resf)) end
    if not resf then sw_fail('SetCurrentRenderFormatAndCodec failed for codec "' .. tostring(cod) .. '"') end
  end
  local st = sw_try(function() return p:GetSettings() end) or {}
  local settings = {
    TargetDir = tostring(target_dir),
    CustomName = tostring(filename or 'export'),
    ExportVideo = true,
    ExportAudio = true,
    FormatWidth = tonumber(st.timelineResolutionWidth) or 1920,
    FormatHeight = tonumber(st.timelineResolutionHeight) or 1080,
    FrameRate = tonumber(st.timelineFrameRate) or 60,
  }
  if mark_in ~= nil and mark_out ~= nil then
    settings.SelectAllFrames = false
    settings.MarkIn = tonumber(mark_in)
    settings.MarkOut = tonumber(mark_out)
  else
    settings.SelectAllFrames = true
  end
  if type(extra) == 'table' then
    for k, v in pairs(extra) do
      if v ~= nil then settings[tostring(k)] = v end
    end
  end
  local oks, ress = pcall(function() return p:SetRenderSettings(settings) end)
  if not oks then sw_fail(tostring(ress)) end
  if not ress then sw_fail('SetRenderSettings returned false (check setting keys/values, e.g. FrameRate/FormatWidth/FormatHeight/VideoQuality)') end
  return settings, sw_try(function() return p:GetCurrentRenderFormatAndCodec() end)
end

function sw_render_queue(target_dir, filename, format, codec, mark_in, mark_out, extra)
  local p = sw_project()
  local settings = sw_render_prepare_settings(target_dir, filename, format, codec, mark_in, mark_out, extra)
  local okj, job = pcall(function() return p:AddRenderJob() end)
  if not okj then sw_fail(tostring(job)) end
  if not job or job == '' then sw_fail('AddRenderJob failed (render settings were rejected)') end
  return sw_json({
    ok = true,
    job_id = job,
    queued = true,
    started = false,
    target_dir = settings.TargetDir,
    filename = settings.CustomName,
    format = sw_try(function() return p:GetCurrentRenderFormatAndCodec() end),
    mark_in = mark_in,
    mark_out = mark_out,
  })
end

function sw_render_start(target_dir, filename, format, codec, mark_in, mark_out, extra)
  local p = sw_project()
  local settings = sw_render_prepare_settings(target_dir, filename, format, codec, mark_in, mark_out, extra)
  local okj, job = pcall(function() return p:AddRenderJob() end)
  if not okj then sw_fail(tostring(job)) end
  if not job or job == '' then sw_fail('AddRenderJob failed (render settings were rejected)') end
  local okr, sr = pcall(function() return p:StartRendering({ job }) end)
  if not okr then sw_fail(tostring(sr)) end
  sw_wait(0.25)
  return sw_json({
    ok = true,
    job_id = job,
    started = (sr and true or false),
    target_dir = settings.TargetDir,
    filename = settings.CustomName,
    format = sw_try(function() return p:GetCurrentRenderFormatAndCodec() end),
    mark_in = mark_in,
    mark_out = mark_out,
  })
end

function sw_render_jobs()
  local p = sw_project()
  local out = {}
  out.in_progress = sw_try(function() return p:IsRenderingInProgress() end) or false
  local list = sw_try(function() return p:GetRenderJobList() end) or {}
  local jobs = {}
  if type(list) == 'table' then
    for _, job in ipairs(list) do
      local rec = {}
      if type(job) == 'table' then
        for k, v in pairs(job) do
          if not (type(k) == 'string' and k:sub(1, 2) == '__') then rec[k] = v end
        end
        local jid = rec.JobId or rec.JobID or rec.Id
        if jid then
          local st = sw_try(function() return p:GetRenderJobStatus(tostring(jid)) end)
          if type(st) == 'table' then
            local srec = {}
            for k, v in pairs(st) do
              if not (type(k) == 'string' and k:sub(1, 2) == '__') then srec[k] = v end
            end
            rec.status = srec
            rec.JobStatus = srec.JobStatus
            rec.CompletionPercentage = srec.CompletionPercentage
          end
        end
      end
      jobs[#jobs + 1] = rec
    end
  end
  out.jobs = jobs
  out.count = #jobs
  return sw_json(out)
end

function sw_render_stop()
  local p = sw_project()
  local ok, res = pcall(function() return p:StopRendering() end)
  sw_wait(0.35)
  local in_progress = sw_try(function() return p:IsRenderingInProgress() end)
  return sw_json({
    ok = ok,
    stopped = (ok and not in_progress) and true or false,
    in_progress = in_progress,
    message = ok and nil or tostring(res),
  })
end

function sw_render_delete_job(job_id)
  if not job_id or tostring(job_id) == '' then sw_fail('job_id is required') end
  local p = sw_project()
  local ok, res = pcall(function() return p:DeleteRenderJob(tostring(job_id)) end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false), job_id = job_id })
end

function sw_render_clear_jobs()
  local p = sw_project()
  local ok, res = pcall(function() return p:DeleteAllRenderJobs() end)
  if not ok then sw_fail(tostring(res)) end
  return sw_json({ ok = (res and true or false) })
end

--@render_export_frame
function sw_export_frame(file_path, frame_offset, max_dimension, quality, timeline)
  if not file_path or tostring(file_path) == '' then sw_fail('file_path is required (e.g. C:/tmp/frame.png)') end
  local p = sw_project()
  if frame_offset == nil then
    local ok, res = pcall(function() return p:ExportCurrentFrameAsStill(tostring(file_path)) end)
    if not ok then sw_fail(tostring(res)) end
    return sw_json({ ok = (res and true or false), file_path = file_path, source = 'current_viewer_frame' })
  end
  local tl = sw_get_timeline_obj(timeline, p)
  local f = tonumber(frame_offset)
  if not f then sw_fail('frame_offset must be a number (0-based offset from the timeline start)') end
  local opts = { outputType = 'file', filePath = tostring(file_path) }
  if max_dimension ~= nil and tonumber(max_dimension) and tonumber(max_dimension) > 0 then opts.maxDimension = tonumber(max_dimension) end
  if quality ~= nil and tonumber(quality) then opts.quality = tonumber(quality) end
  local ok, res = pcall(function() return tl:ExportFrame(f, opts) end)
  if not ok then sw_fail(tostring(res)) end
  local out = { ok = type(res) == 'table' and res.success and true or false, file_path = file_path, frame_offset = f, source = 'timeline' }
  if type(res) == 'table' then
    out.result = { success = res.success, error = res.error, width = res.width, height = res.height }
  else
    out.result = res
  end
  return sw_json(out)
end
