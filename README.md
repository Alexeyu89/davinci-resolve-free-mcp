# davinci-resolve-free-mcp

[![M8ven Score](https://m8ven.ai/badge/mcp/alexeyu89-davinci-resolve-free-mcp-xncytm?v=7b0556da7e20b1be7e3c972932e9b626)](https://m8ven.ai/mcp/alexeyu89/davinci-resolve-free-mcp-xncytm?s=readme)

**MCP-сервер + HTTP JSON API + CLI для бесплатного DaVinci Resolve (не Studio, Windows).**
118 инструментов для проектов, медиапула, монтажа, цвета, рендера и галереи — через встроенную
Lua-Консоль Resolve. Окно Консоли полностью невидимо, а во время работы инструментов **не
перехватываются фокус, курсор и ввод**: можно играть в полноэкранную игру или работать в другом
окне — активное окно не изменится.

> **English TL;DR** — MCP server, local HTTP JSON API and CLI for the **free** (non-Studio) edition of
> DaVinci Resolve 21 on Windows. 118 tools covering projects, media pool, timeline editing, color
> (node graph / LUT / CDL), rendering, gallery and frame/timeline export. The official external
> scripting API is Studio-only, so this project drives Resolve's built-in Lua Console through Windows
> UI Automation **in the background**: no window activation, no focus stealing, no cursor movement, no
> synthetic input. The Console window is kept off-screen and fully transparent (stealth). Tested on
> Resolve 21.2.2.9 free (102/103 live smoke checks pass; `ExportLUT` is Studio-only). Full docs are in
> Russian below.

- **MCP** (`server.py`, stdio) — 118 tools `resolve_*`, works with OpenCode, Claude Desktop, Cursor and any MCP client.
- **HTTP API** (`api_server.py`, FastAPI) — `http://127.0.0.1:8765`, Swagger at `/docs`.
- **CLI** (`resolve_cli.py`) — `ping`, `info`, `state`, `list`, `call`, `lua`, `describe`, `console-show`, `console-hide`.
- **Zero-touch** — no `SetForegroundWindow`, no focus/cursor access, no keyboard/mouse hooks; project create/load/close also run in the background.
- **Stealth** — the Console window is moved outside the virtual screen (`-30000, -30000`) and made transparent (`WS_EX_LAYERED`, alpha 0), so you never see it.
- **Self-healing** — reloads its Lua library (≈130 KB, 10 modules) after a Resolve restart; a cross-process mutex serializes MCP + HTTP + CLI.
- **Verified live** — `live_smoke_test.py` creates a temporary project, exercises 100+ operations (including a real H.264 render checked with ffprobe), restores the previously open project and deletes the temp project. Result on Resolve 21.2.2.9 Free: **102 PASS, 0 FAIL, 1 SKIP** (`resolve_export_lut` — Studio-only).

---

## Как это работает

В бесплатном Resolve внешний scripting API (`DaVinciResolveScript` / `fusionscript.dll`) отключён — это
функция Studio (проверено: встроенный `ResolvePython.exe` получает `scriptapp("Resolve") == None`).
Единственная доступная точка входа в Free — встроенная **Lua-Консоль** (`Workspace → Console`, F6), где
доступны `resolve`, `fusion`, `bmd` и внутренний scripting API.

Мост `resolve_bridge.py` работает с этой Консолью через Windows UI Automation и **никогда не активирует
её окно**:

- **Ввод:** `IUIAutomation ValuePattern.SetValue` пишет однострочную Lua-команду в поле ввода Консоли,
  затем `PostMessage` отправляет Enter. Окну Консоли выставлен `WS_EX_NOACTIVATE` — оно не может стать
  активным. Ни `SetFocus`, ни `SetForegroundWindow`, ни `SendInput`, ни перемещения курсора, ни буфера
  обмена при выполнении инструментов нет.
- **Вывод:** результат кодируется в hex и возвращается через
  `error("RESOLVE_MCP_OUT|<id>|<ok>|<hex-json>", 0)`; мост читает поле вывода Консоли через UI
  Automation. Полный текст, без обрезки и файлов-посредников.
- **Смена проекта — тоже в фоне.** `CreateProject`, `LoadProject`, `CloseProject` выполняются из скрытой
  неактивной Консоли полностью, пока активное окно остаётся у пользователя. Проверено под запущенной
  полноэкранной игрой в фореграунде: за время `ping`, `lua`, `create_project`, `save`, `load_project`,
  `delete_project` активное окно не изменилось ни на одном из ≈3000 замеров (каждые ~2 мс).
- **Stealth-режим (по умолчанию).** Окно Консоли делается полностью прозрачным (`WS_EX_LAYERED`,
  alpha 0) и увозится за пределы виртуального экрана — в `(-30000, -30000)`, оставаясь технически
  открытым. На экране не появляется ничего и ничего не разворачивается.
- **Консоль не открывается сама.** Если окно Консоли закрыто (например, после перезапуска Resolve),
  инструмент вернёт понятную ошибку с просьбой один раз нажать F6 (режим Lua). Автооткрытие можно
  включить переменной `RESOLVE_MCP_AUTO_OPEN_CONSOLE=1`; даже тогда оно пропускается, если в
  фореграунде полноэкранное окно (игра/видео) или пользователь вводил что-то за последние 1.5 с.
- **Автовосстановление.** После перезапуска Resolve мост сам находит уже открытую (в том числе
  невидимую) Консоль, перезагружает Lua-библиотеку и повторяет вызов.
- **Межпроцессный мьютекс** `Local\ResolveMCP_ConsoleBridge` сериализует доступ к Консоли, так что
  MCP-сервер, HTTP API и CLI могут работать одновременно.

Единственный побочный эффект работы инструментов — обычная нагрузка на CPU/GPU/диск внутри Resolve
(например, рендер или импорт тяжёлого медиа). На фокус, курсор, клавиатуру и окна это не влияет.

---

## Требования

- Windows 10/11.
- **DaVinci Resolve 21 Free** (проверено на 21.2.2.9; более старые версии с Lua-Консолью, скорее всего,
  тоже подойдут, но не тестировались).
- Python 3.11+ (проверено на 3.13) с пакетами из `requirements.txt`:
  `mcp`, `pywinauto`, `pillow`, `fastapi`, `uvicorn`, `pydantic`.
- Для живого теста — `ffmpeg` и `ffprobe` в `PATH` (только для генерации/проверки тестовых файлов).

## Установка

```powershell
git clone https://github.com/Alexeyu89/davinci-resolve-free-mcp.git
cd davinci-resolve-free-mcp
python -m pip install -r requirements.txt
```

### Первый запуск

1. Запустите DaVinci Resolve (Free) и откройте проект.
2. Один раз нажмите **F6** (`Workspace → Console`), убедитесь, что язык внизу окна Консоли — **Lua**.
   Больше ничего делать не нужно: первая же команда через сервер спрячет окно (увезёт за экран и
   сделает прозрачным) — дальше вы его не увидите.
3. Проверьте из папки репозитория:
   ```powershell
   python resolve_cli.py ping
   ```
   Ожидается JSON с `"ok": true`, `"version": "21.2.2.9"`, `"is_studio": false`.

После перезапуска Resolve нужно снова один раз нажать F6. Если инструмент вернул
`Resolve Console window not found` — нажмите F6 (режим Lua) и повторите вызов.

---

## Подключение MCP

### OpenCode (`opencode.jsonc`)

```jsonc
{
  "mcp": {
    "servers": {
      "davinci-resolve": {
        "type": "local",
        "command": [
          "C:\\Users\\<user>\\AppData\\Local\\Programs\\Python\\Python313\\python.exe",
          "C:\\Users\\<user>\\davinci-resolve-free-mcp\\server.py"
        ],
        "environment": {
          "PYTHONIOENCODING": "utf-8",
          "PYTHONUTF8": "1"
        }
      }
    }
  }
}
```

Укажите реальные пути: `where python` покажет ваш `python.exe`, путь к репозиторию — папку, куда вы
сделали `git clone`. После изменения конфига перезапустите OpenCode.

### Другие MCP-клиенты (Claude Desktop, Cursor, …)

```json
{
  "mcpServers": {
    "davinci-resolve": {
      "command": "C:\\Users\\<user>\\AppData\\Local\\Programs\\Python\\Python313\\python.exe",
      "args": ["C:\\Users\\<user>\\davinci-resolve-free-mcp\\server.py"],
      "env": { "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8" }
    }
  }
}
```

### Отбор инструментов (для небольших контекстов)

По умолчанию MCP отдаёт все 118 инструментов (ответ `tools/list` ≈ 75 КБ). Переменные окружения
`environment` у MCP-сервера позволяют отфильтровать набор (регулярные выражения Python по имени):

- `RESOLVE_MCP_INCLUDE="^resolve_(ping|info|...)$"` — регистрировать только подходящие;
- `RESOLVE_MCP_EXCLUDE="^resolve_(gallery|archive|restore)_"` — исключить подходящие.

Пример «лёгкого» набора для небольших контекстов (~53 инструмента): добавьте в `environment`
```jsonc
"RESOLVE_MCP_INCLUDE": "^resolve_(ping|info|open_page|lua|state|list_projects|create_project|load_project|save_project|list_timelines|create_timeline|set_current_timeline|get_timeline|get_markers|add_marker|delete_markers|set_playhead|list_media|list_bins|import_media|import_folder|create_bin|get_clip|set_clip_metadata|get_items|get_item|append_clip|append_clips|delete_items|move_item|set_item_bounds|set_item_properties|set_item_speed|set_item_fades|set_item_enabled|get_item_markers|add_item_marker|delete_item_markers|copy_grade|add_transition|get_node_graph|set_node|set_lut|set_cdl|get_cdl|render_get_config|render_set_format|render_start|render_queue|render_jobs|render_stop|render_delete_job|export_frame|export_timeline|build_draft|build_plan_in_current)$"
```
Ещё компактнее — оставить `resolve_lua` и управлять API через `resolve_lua(expression)`.

### Переменные окружения

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `RESOLVE_MCP_STEALTH` | `1` | `0` — отключить невидимость Консоли (окно остаётся там, куда его положили) |
| `RESOLVE_MCP_AUTO_OPEN_CONSOLE` | `0` | `1` — разрешить мосту самому нажать F6, если Консоль закрыта (не срабатывает при полноэкранном окне в фореграунде и при недавнем вводе) |
| `RESOLVE_MCP_INCLUDE` | — | regex: какие инструменты регистрировать в MCP |
| `RESOLVE_MCP_EXCLUDE` | — | regex: какие инструменты исключить из MCP |
| `RESOLVE_API_HOST` / `RESOLVE_API_PORT` | `127.0.0.1` / `8765` | адрес/порт HTTP API |
| `RESOLVE_LUT_ROOT` | `C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\LUT` | папка LUT Resolve (для автоустановки LUT) |
| `RESOLVE_MCP_TEST_DIR` | `C:\Users\Public\Documents\ResolveMCP_Test` | папка живого теста |

`console-show` / `console-hide` управляют видимостью окна вручную:

```powershell
python resolve_cli.py console-show   # вернуть окно на экран (в исходную позицию) и сфокусировать
python resolve_cli.py console-hide   # снова спрятать за экран (обычные команды прячут его и сами)
```

Исходная позиция окна сохраняется в `console_state.json` (создаётся при первом скрытии; файл в
`.gitignore`). Если его нет — окно откроется по центру основного экрана. При выключенном stealth уже
спрятанное окно само не вернётся — выполните `console-show` или перезапустите Resolve.

---

## HTTP API

```powershell
python api_server.py                 # http://127.0.0.1:8765  (Swagger UI: /docs)
# python api_server.py --host 127.0.0.1 --port 8765
```

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/` | Описание сервиса, версия Resolve, число инструментов |
| GET | `/health` | Пинг Resolve (200 / 503) |
| GET | `/tools` | Все инструменты с JSON-схемами аргументов |
| GET | `/tools/{name}` | Описание и схема одного инструмента |
| POST | `/tools/{name}` | Вызов инструмента; тело — JSON-объект аргументов |
| GET | `/state` | То же, что `resolve_state` |
| POST | `/lua` | `{"code": "<Lua>", "timeout": 120}` → выполнить Lua в Консоли |

```powershell
Invoke-RestMethod http://127.0.0.1:8765/health
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/tools/resolve_get_timeline `
  -ContentType 'application/json' -Body '{"include_items": false}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/tools/resolve_render_start `
  -ContentType 'application/json' -Body '{"target_dir":"D:\\out","filename":"export","format":"mp4","codec":"H264","mark_in":0,"mark_out":299}'
```

```python
import json, urllib.request

def call(tool, **args):
    req = urllib.request.Request(
        "http://127.0.0.1:8765/tools/" + tool,
        data=json.dumps(args).encode(),
        headers={"Content-Type": "application/json"},
    )
    return json.loads(urllib.request.urlopen(req).read())

print(call("resolve_get_markers"))
```

Ошибки инструментов возвращаются как HTTP 200 с `{"error": ...}` (как в MCP). Неизвестный инструмент —
404; тело не объект — 400. По умолчанию API слушает только `127.0.0.1` и не имеет аутентификации — не
выставляйте его в сеть без прокси/авторизации.

## CLI

```powershell
python resolve_cli.py ping
python resolve_cli.py info
python resolve_cli.py state
python resolve_cli.py list                 # все 118 имён
python resolve_cli.py list render          # фильтр по подстроке
python resolve_cli.py describe resolve_append_clips
python resolve_cli.py call resolve_list_media bin=TestBin
python resolve_cli.py call resolve_get_settings match=timelineFrameRate
python resolve_cli.py call resolve_set_item_properties item_ref=V1:0 --json '{\"Opacity\": 80, \"ZoomX\": 1.2}'
python resolve_cli.py call resolve_get_timeline --args-file args.json
python resolve_cli.py lua "return resolve:GetVersionString()"
```

- `call <tool> key=value ...` — значения парсятся как JSON, если получается (`80`, `true`, `[1,2]`),
  иначе остаются строкой.
- В PowerShell кавычки внутри `--json` нужно экранировать (`\"`) или использовать `key=value` /
  `--args-file args.json`.
- Код возврата 1, если в ответе есть `error`.

---

## Соглашения

- **Ответ инструментов** — JSON-строка. При ошибке: `{"error": "...", "type": "...", "tool": "..."}`.
  Многие операции возвращают `"ok": false` или `results` по ключам — проверяйте и их.
- **Ссылка на элемент таймлайна (`item_ref`)** — одно из:
  - `"V1:0"` — видеодорожка V1, элемент с индексом **0** в списке (0-based, как поле `index` в
    `resolve_get_timeline` / `resolve_get_items`); `"A1:2"`, `"V2:0"`, `"S1:0"` — аналогично;
  - `unique_id` (GUID) из `resolve_append_clip(s)` / `resolve_get_timeline`;
  - объект `{"trackType": "video", "trackIndex": 1, "itemIndex": 0}`, `{"uniqueId": "..."}`,
    `{"track": "V1", "itemIndex": 0}` или `{"name": "clip.mp4", "start": 120}`.
  После вставки/удаления/перехода индексы `V1:N` могут сдвигаться — для цепочек операций надёжнее
  `unique_id`.
- **Кадры (frames).**
  - Маркеры таймлайна (`resolve_add_marker`, `resolve_get_markers`): frame — 0-based смещение от начала
    таймлайна.
  - `record_frame` в `resolve_append_clip(s)`: 0-based смещение от начала таймлайна (внутри к
    `base + record_frame`, где `base = GetStartFrame()`).
  - `start`/`end`/`duration`/`source_start`/`source_end` элементов, `start_frame`/`end_frame` в
    `resolve_move_item` / `resolve_set_item_bounds`: абсолютные кадры таймлайна (как их отдаёт Resolve).
  - `resolve_export_frame(frame_offset=...)`: 0-based от начала таймлайна; без `frame_offset` — текущий
    кадр просмотрщика.
  - `mark_in`/`mark_out` в `resolve_render_start` / `resolve_render_queue`: кадры таймлайна (включительно).
  - Маркеры элементов таймлайна и клипов медиапула — 0-based от начала клипа.
- **Диапазон исходника в `append_clip(s)`:** `start_frame` и `end_frame` задаются **только парой**,
  `end_frame` **эксклюзивный**: длительность = `end_frame - start_frame`; остаток исходника становится
  «хвостами» (handles) для переходов. Пример: исходник 90 кадров, `start_frame=0, end_frame=60` → клип
  60 кадров и 30 кадров запаса справа. **Стиллы** игнорируют диапазон и получают длительность стилла
  проекта (5 с) — подрезайте `resolve_set_item_bounds`.
- **Переходы (`resolve_add_transition`)** требуют запаса медиа на стыке. Если клипы вставлены целиком
  без обрезки, Resolve не создаёт переход — инструмент вернёт ошибку.
- **`resolve_set_item_offsets`:** `left_offset` — сколько кадров исходника отрезано от головы
  (= source_start), `right_offset` — сколько отрезано от хвоста (source_end = длительность исходника −
  right_offset). `0` растягивает край до полного исходника (может перекрыть соседей!), увеличение —
  подрезает. В `resolve_get_item` есть `left_offset` / `right_offset`.
- **`resolve_set_clip_properties`** чувствителен к типам: `Super Scale` — число (`1..4`), `FPS` — строка
  (`"30"`). Булевы значения превращаются в `"1"/"0"`.
- **`resolve_set_lut`** принимает любой путь к `.cube` / `.3dl` / `.look`: если файл вне LUT-папки
  Resolve, он копируется в `...\DaVinci Resolve\Support\LUT\ResolveMCP\` и вызывается
  `RefreshLUTList()` (Resolve принимает `SetLUT` только из своих LUT-папок). Путь к корню LUT можно
  переопределить `RESOLVE_LUT_ROOT`.
- **После `resolve_render_load_preset`** кодек текущего формата может оказаться пустым — вызовите
  `resolve_render_set_format(format, codec)` перед `resolve_render_start` (или сразу задавайте
  `format`/`codec` в `resolve_render_start`).

---

## `resolve_lua` — запасной выход

Внутри Консоли доступны `resolve`, `fusion`, `bmd`, `sw_json(значение)` и все внутренние `sw_*`
функции библиотеки (`lua/*.lua` — там же реализация любого инструмента). `resolve_lua` принимает
выражение или операторы; чтобы получить значение, используйте `return`:

```lua
return resolve:GetVersionString()
return sw_json({count = resolve:GetProjectManager():GetCurrentProject():GetTimelineCount()})
local p = resolve:GetProjectManager():GetCurrentProject()
local tl = p:GetCurrentTimeline()
return tl:GetName()
```

Ограничения длины нет: код > 2.6 КБ автоматически стримится в Консоль частями и компилируется целиком.
Результат приводится к строке (`tostring`), поэтому таблицы оборачивайте в `sw_json(...)`. Так можно
сделать то, чего нет в готовых инструментах (Fusion-ноды через `comp:...`, нестандартные
RenderSettings и т.п.).

---

## Каталог инструментов (118)

### Система (6)
| Инструмент | Что делает |
|---|---|
| `resolve_ping` | Связь с Resolve, версия, `is_studio` |
| `resolve_info` | Версия, страница, keyframe mode, текущий проект, идёт ли рендер |
| `resolve_open_page(page)` | Переключить страницу: media, photo, cut, edit, fusion, color, fairlight, deliver |
| `resolve_set_keyframe_mode(mode)` | 0 = все, 1 = цвет, 2 = sizing |
| `resolve_get_effects(media_type, match)` | Список эффектов/титров/генераторов: category, id, name; фильтр подстрокой |
| `resolve_lua(expression, timeout)` | Произвольный Lua в Консоли; `return ...` — вернуть значение; длинные скрипты поддерживаются |

### Проекты (15)
| Инструмент | Что делает |
|---|---|
| `resolve_list_projects` | Проекты и папки в текущей папке библиотеки, атрибуты, текущий проект |
| `resolve_load_project(name)` | Открыть проект (в фоне, без фокуса) |
| `resolve_create_project(name, fps, width, height, media_path)` | Создать и открыть проект с настройками таймлайна |
| `resolve_save_project` | Сохранить текущий проект |
| `resolve_close_project(save=True)` | Закрыть текущий проект (с сохранением) |
| `resolve_delete_project(name)` | Удалить проект (не открытый) из текущей папки |
| `resolve_import_project(file_path, name)` | Импорт `.drp` в библиотеку |
| `resolve_export_project(file_path, name, with_stills_luts)` | Экспорт `.drp` |
| `resolve_archive_project(file_path, name, src_media, render_cache, proxy_media)` | Архив `.dra` (медиа/кэш/прокси), долгая операция |
| `resolve_restore_project(file_path, name)` | Восстановление `.dra` |
| `resolve_open_folder(folder)` | Перейти в папку библиотеки (`""` корень, `".."` вверх) |
| `resolve_create_folder(name)` | Создать папку библиотеки |
| `resolve_get_settings(keys, match)` | Настройки проекта (все / по ключам / по подстроке) |
| `resolve_set_settings(settings)` | Установить много настроек проекта |
| `resolve_set_setting(key, value)` | Установить одну настройку |

### Таймлайны, дорожки, маркеры, кадры (22)
| Инструмент | Что делает |
|---|---|
| `resolve_list_timelines` | Таймлайны проекта: индекс, имя, uid, диапазон, таймкод, дорожки, текущий |
| `resolve_create_timeline(name, timecode)` | Создать пустой таймлайн, сделать текущим, старт `00:00:00:00` |
| `resolve_duplicate_timeline(name, timeline)` | Дублировать таймлайн |
| `resolve_delete_timelines(timelines)` | Удалить таймлайны (имена/индексы) |
| `resolve_set_current_timeline(timeline)` | Сделать таймлайн текущим |
| `resolve_rename_timeline(new_name, timeline)` | Переименовать |
| `resolve_get_timeline(timeline, include_items)` | Подробно: дорожки, элементы, маркеры, uid |
| `resolve_get_timeline_settings(timeline)` | Настройки таймлайна |
| `resolve_set_timeline_settings(settings, timeline)` | Настройки таймлайна (`useCustomSettings: "1"`) |
| `resolve_set_timeline_start_timecode(timecode, timeline)` | Стартовый таймкод |
| `resolve_add_track(kind, count, subtype, timeline)` | Добавить дорожки (video/audio/subtitle) |
| `resolve_delete_track(kind, index, timeline)` | Удалить дорожку (1-based) |
| `resolve_set_track(kind, index, name, enabled, locked, timeline)` | Имя/вкл/блокировка дорожки |
| `resolve_get_markers(timeline)` | Маркеры таймлайна (массив со смещениями) |
| `resolve_add_marker(frame, name, note, color, duration, custom_data, timeline)` | Добавить маркер |
| `resolve_delete_markers(frame, color, custom_data, timeline)` | Удалить по кадру / цвету (`All`) / custom_data |
| `resolve_set_playhead(timecode, timeline)` | Перевести плейхед |
| `resolve_get_current_video_item(timeline)` | Видеоэлемент под плейхедом |
| `resolve_insert_generator(kind, name, timeline)` | Вставить генератор/титр/Fusion-композицию (generator, fusion_generator, fusion_composition, ofx_generator, title, fusion_title) |
| `resolve_export_timeline(file_path, format, subtype, timeline)` | Экспорт AAF/EDL/DRT/FCP7 XML/FCPXML 1.8/1.9/OTIO/CSV/TAB/ALE |
| `resolve_import_timeline(file_path, timeline_name, options)` | Импорт таймлайна из AAF/EDL/XML/FCPXML/DRT/OTIO |
| `resolve_export_frame(file_path, frame_offset, max_dimension, quality, timeline)` | Кадр таймлайна или текущий кадр просмотрщика в PNG/JPG/EXR/… |

### Медиапул (23)
| Инструмент | Что делает |
|---|---|
| `resolve_list_media(bin, include_properties, match)` | Клипы медиапула (имя, бин, путь, uid, длительность, fps, тип, цвет, флаги; свойства/метаданные по флагу) |
| `resolve_list_bins` | Бины: пути, счётчики клипов/подпапок, uid |
| `resolve_browse_folder(folder_path)` | Просмотр диска через Media Storage (тома → папки/файлы) |
| `resolve_import_media(paths, bin_name)` | Импорт файлов (батчами), вложенные бины `A/B` создаются |
| `resolve_import_folder(folder_path, bin_name, recursive, match)` | Импорт всех медиафайлов из папки на диске |
| `resolve_create_bin(name, parent_path)` | Создать бин (идемпотентно) |
| `resolve_delete_bin(path)` | Удалить бин (не корень) со всем содержимым |
| `resolve_move_clips(clips, target_bin)` | Переместить клипы в бин |
| `resolve_delete_clips(clips)` | Удалить клипы медиапула |
| `resolve_relink_clips(clips, folder_path)` | Перелинковать на папку с медиа |
| `resolve_link_proxy(clip, proxy_path)` | Привязать прокси |
| `resolve_link_full_resolution(clip, full_path)` | Привязать full-res |
| `resolve_unlink_proxy(clip)` | Отвязать прокси |
| `resolve_replace_clip(clip, new_path, preserve_subclip)` | Заменить исходник клипа |
| `resolve_get_clip(clip, include_properties, include_metadata, include_markers)` | Всё о клипе |
| `resolve_set_clip_properties(clip, properties)` | Clip Attributes (типы значений важны) |
| `resolve_get_clip_metadata(clip, metadata_type)` | Метаданные (все или одно поле) |
| `resolve_set_clip_metadata(clip, metadata)` | Установить метаданные |
| `resolve_clip_appearance(clip, color, add_flag, clear_flags)` | Цвет/флаги клипа |
| `resolve_get_clip_markers(clip)` | Маркеры клипа медиапула |
| `resolve_add_clip_marker(clip, frame, name, note, color, duration, custom_data)` | Добавить маркер клипа |
| `resolve_delete_clip_marker(clip, frame, color, custom_data)` | Удалить маркеры клипа |
| `resolve_create_timeline_from_clips(name, clips)` | Создать таймлайн из клипов медиапула |

### Элементы таймлайна / монтаж (25)
| Инструмент | Что делает |
|---|---|
| `resolve_get_items(track_type, track_index, timeline)` | Элементы дорожки (или все дорожки) |
| `resolve_get_item(item_ref, timeline)` | Полная карточка элемента: свойства, скорость, фейды, маркеры, эффекты, Fusion-компы, CDL |
| `resolve_append_clip(clip, track, record_frame, start_frame, end_frame, media_type, timeline)` | Добавить клип на дорожку |
| `resolve_append_clips(clips, timeline)` | Пакетное добавление: `[{clip, track, record_frame, start_frame, end_frame, media_type}, ...]`, ошибки по клипам |
| `resolve_delete_items(items, ripple, timeline)` | Удалить элементы (ripple по умолчанию) |
| `resolve_move_item(item_ref, start_frame, track, move_linked, timeline)` | Переместить элемент (абсолютный кадр и/или дорожка) |
| `resolve_set_item_bounds(item_ref, start_frame, end_frame, update_linked, timeline)` | Подрезка/растяжение краёв (SetStart/SetEnd) |
| `resolve_set_item_offsets(item_ref, left_offset, right_offset, update_linked, timeline)` | Сдвиг границ внутри исходника (left — отрезано от головы, right — от хвоста) |
| `resolve_set_item_properties(item_ref, properties, timeline)` | Transform/Crop/Composite/Opacity/Scaling/Retime/AudioVolume и др. (валидируется всё сразу) |
| `resolve_set_item_speed(item_ref, percentage, pitch_correction, ripple_timeline, stretch_keyframes, timeline)` | Скорость (100 = норма, 0 = freeze frame) |
| `resolve_set_item_fades(item_ref, fade_in, fade_out, timeline)` | Фейды в кадрах |
| `resolve_set_item_enabled(item_ref, enabled, timeline)` | Вкл/выкл элемент |
| `resolve_set_item_name(item_ref, name, timeline)` | Переименовать элемент (генераторы/титры/компаунды) |
| `resolve_item_appearance(item_ref, color, add_flag, clear_flags, timeline)` | Цвет/флаги элемента |
| `resolve_get_item_markers(item_ref, timeline)` | Маркеры элемента (от начала клипа) |
| `resolve_add_item_marker(item_ref, frame, name, note, color, duration, custom_data, timeline)` | Добавить маркер элемента |
| `resolve_delete_item_markers(item_ref, frame, color, custom_data, timeline)` | Удалить маркеры элемента |
| `resolve_copy_grade(source_item, target_items, timeline)` | Скопировать грейд на другие элементы |
| `resolve_add_transition(item_ref, transition_type, category, position, alignment, duration, timeline)` | Добавить переход на край элемента (нужны handles; по умолчанию Cross Dissolve / simple / end / center) |
| `resolve_add_fusion_comp(item_ref, timeline)` | Добавить Fusion-композицию |
| `resolve_import_fusion_comp(item_ref, file_path, timeline)` | Импорт `.comp` |
| `resolve_export_fusion_comp(item_ref, file_path, comp_index, timeline)` | Экспорт `.comp` |
| `resolve_delete_fusion_comp(item_ref, comp_name, timeline)` | Удалить композицию по имени (кроме последней) |
| `resolve_add_item_effect(item_ref, category, effect_id, timeline)` | Применить эффект (category: fusion/ofx/audio; id из `resolve_get_effects`) |
| `resolve_create_compound_clip(items, name, timeline)` | Создать compound clip из элементов |

### Цвет (8)
| Инструмент | Что делает |
|---|---|
| `resolve_get_node_graph(item_ref, layer, timeline)` | Граф нод клипа или таймлайна: label, LUT, цвет, enabled, cache_mode, инструменты |
| `resolve_set_lut(item_ref, node_index, lut_path, layer, timeline)` | Установить LUT на ноду (1-based); файл сам копируется в LUT-папку Resolve |
| `resolve_set_node(item_ref, node_index, label, color, enabled, cache_mode, layer, timeline)` | Имя/цвет/вкл/кэш ноды |
| `resolve_get_cdl(item_ref, node_index, timeline)` | ASC CDL ноды |
| `resolve_set_cdl(item_ref, cdl, timeline)` | Установить CDL (`NodeIndex`, `Slope`, `Offset`, `Power`, `Saturation`) |
| `resolve_apply_grade_drx(item_ref, file_path, grade_mode, all_layers, layer, timeline)` | Применить грейд из `.drx` (0 — без кеев, 1 — по source TC, 2 — по стартовым кадрам) |
| `resolve_reset_grades(item_ref, layer, timeline)` | Сбросить грейд |
| `resolve_export_lut(item_ref, file_path, lut_type, timeline)` | Экспорт LUT (17/33/65/panasonic) — в Free 21.2.2 возвращает `ok:false` |

### Рендер / Deliver (13)
| Инструмент | Что делает |
|---|---|
| `resolve_render_get_config` | Текущие формат/кодек/режим, доступные форматы/кодеки/разрешения, пресеты, fps/разрешение проекта |
| `resolve_render_set_format(format, codec)` | Выбрать формат/кодек (`mp4`/`H264`, `mov`/`ProRes422HQ`, …) |
| `resolve_render_set_mode(mode)` | 0 / `individual` — Individual clips; 1 / `single` — Single clip |
| `resolve_render_codecs(format)` | Кодеки формата |
| `resolve_render_resolutions(format, codec)` | Разрешения для формата/кодека |
| `resolve_render_load_preset(name)` | Загрузить пресет рендера (например `H.264 Master`) |
| `resolve_render_save_preset(name)` | Сохранить текущие настройки как пресет |
| `resolve_render_start(target_dir, filename, format, codec, mark_in, mark_out, settings)` | Создать задачу и запустить рендер текущего таймлайна; `settings` — доп. ключи RenderSettings (`VideoQuality`, `ExportAudio`, `EncodingProfile`, `ExportAlpha`, …) |
| `resolve_render_queue(...)` | То же, но только поставить в очередь без запуска |
| `resolve_render_jobs` | Задачи + живые статусы (`JobStatus`, `CompletionPercentage`, …) + `in_progress` |
| `resolve_render_stop` | Остановить рендер |
| `resolve_render_delete_job(job_id)` | Удалить задачу из очереди |
| `resolve_render_clear_jobs` | Очистить очередь задач |

### Галерея (3)
| Инструмент | Что делает |
|---|---|
| `resolve_gallery_info` | Альбомы stills и power grade, текущий альбом, число кадров |
| `resolve_gallery_grab_still(timeline)` | Снять still с кадра под плейхедом (кратко переключает Color page и возвращает страницу) |
| `resolve_gallery_export_album(album_index, folder_path, prefix, format, power_grade)` | Экспорт всех stills альбома |

### Сборка из JSON-плана и сводка состояния (3)
| Инструмент | Что делает |
|---|---|
| `resolve_state` | Краткое состояние: проект, настройки, таймлайны, текущий таймлайн с дорожками/клипами/маркерами |
| `resolve_build_draft(plan_path, timeline_name)` | Собрать черновик по JSON-плану в **новом** проекте (создаёт проект `*_MMDD-HHMMSS`) |
| `resolve_build_plan_in_current(plan_path, timeline_name)` | Собрать новый таймлайн по JSON-плану в текущем проекте |

Формат плана:
```json
{
  "project_name": "ResolveAutoEdit", "fps": 30, "width": 1920, "height": 1080,
  "timeline_name": "Draft", "video_tracks": 2, "audio_tracks": 1,
  "bins": [{"name": "Footage", "files": ["D:\\footage\\a.mp4", "D:\\footage\\b.mp4"]}],
  "clips": [
    {"file": "D:\\footage\\a.mp4", "track": "V1", "record_frame": 0, "start_frame": 0, "end_frame": 300, "label": "A"},
    {"file": "D:\\footage\\b.mp4", "track": "V1", "record_frame": 300, "label": "B"}
  ],
  "markers": [{"frame": 0, "name": "Intro", "note": "", "color": "Blue", "duration": 1}]
}
```
По умолчанию `plan_path` — `../edit_project/edit_plan.json` относительно папки репозитория; передавайте
свой путь явно.

---

## Рецепты

### Собрать ролик с нуля и отрендерить

```text
resolve_ping
resolve_create_project(name="MyEdit", fps=30, width=1920, height=1080)
resolve_import_folder(folder_path="D:\\footage", bin_name="Footage")
resolve_list_media(bin="Footage")
resolve_create_timeline(name="Main")
resolve_append_clips(clips=[
  {"clip":"a.mp4","track":"V1","record_frame":0,"start_frame":0,"end_frame":300},
  {"clip":"b.mp4","track":"V1","record_frame":300,"start_frame":0,"end_frame":240},
  {"clip":"music.wav","track":"A1","record_frame":0}
])
resolve_get_timeline()                    # unique_id элементов и проверка позиций
resolve_set_item_properties(item_ref="V1:1", properties={"Opacity": 85, "ZoomX": 1.1, "ZoomY": 1.1})
resolve_set_item_fades(item_ref="A1:0", fade_in=15, fade_out=30)
resolve_add_transition(item_ref="V1:0", transition_type="Cross Dissolve", duration=12)  # нужны handles
resolve_add_marker(frame=0, name="Intro", color="Blue")
resolve_copy_grade(source_item="V1:0", target_items=["V1:1"])
resolve_render_start(target_dir="D:\\renders", filename="MyEdit_v1", format="mp4", codec="H264",
                     settings={"VideoQuality": 16000})
# опрашивать resolve_render_jobs(), пока in_progress=false и JobStatus="Complete"
resolve_save_project()
```

### Проверить рендер и экспортировать кадр

```text
resolve_render_start(target_dir="D:\\renders", filename="check", mark_in=2100, mark_out=2111)
resolve_render_jobs()
resolve_export_frame(file_path="D:\\renders\\frame_2100.png", frame_offset=2100)
resolve_set_playhead(timecode="00:00:35:00")
resolve_export_frame(file_path="D:\\renders\\viewer.png")      # текущий кадр просмотрщика
```

### Цвет: LUT + CDL на ноду, копирование грейда

```text
resolve_get_node_graph(item_ref="V1:0")
resolve_set_lut(item_ref="V1:0", node_index=1, lut_path="D:\\LUTs\\Kodak_2383.cube")
resolve_set_cdl(item_ref="V1:0", cdl={"NodeIndex": 1, "Slope": "1.02 1.0 0.98", "Offset": "0 0 0", "Power": "1 1 1", "Saturation": 1.05})
resolve_copy_grade(source_item="V1:0", target_items=["V1:1", "V1:2"])
```

### Бэкап / перенос проекта

```text
resolve_save_project()
resolve_export_project(file_path="D:\\backup\\MyEdit.drp")
resolve_archive_project(file_path="D:\\backup\\MyEdit.dra", src_media=True, render_cache=False)
```

---

## Бесплатная версия vs Studio (что реально работает)

- Внешний API (`DaVinciResolveScript`) в Free недоступен — поэтому используется мост через Lua-Консоль.
- Скриптовый API — общее надмножество для Free/Studio; функции Studio в Free возвращают
  `false` / `ok:false`, инструменты возвращают это в JSON, не падая.
- Проверено на **Resolve 21.2.2.9 Free**:
  - `resolve_export_lut` (`TimelineItem:ExportLUT`) → `ok:false` (в Free недоступно).
  - Экспорт `FCPXML_1_10` пишет файл **0 байт** (особенность Resolve 21.2.2): используйте
    `FCPXML_1_9` (по умолчанию), `FCP_7_XML`, EDL, AAF, OTIO или CSV. Инструмент сам проверяет размер
    файла и вернёт ошибку с пояснением, если файл пустой.
  - `Timeline:GrabStill()` работает только на странице **Color** — `resolve_gallery_grab_still` сам
    кратко переключает страницу и возвращает прежнюю.
  - `DeleteFusionCompByName` не удаляет активную/последнюю композицию — инструмент сначала загружает
    другую; удалить единственную нельзя (Resolve требует хотя бы одну).
  - `Graph:SetLUT` принимает только файлы из LUT-папок Resolve — `resolve_set_lut` сам копирует файл
    в `...\Support\LUT\ResolveMCP\` и вызывает `RefreshLUTList()`.
  - `AddTransition` возвращает `nil` без media handles — обрезайте клипы (`start_frame`/`end_frame`).
  - `SetClipProperty`: `Super Scale` требует число, `FPS` — строку.
  - `LoadRenderPreset` может оставить кодек пустым — вызывайте `resolve_render_set_format`.
  - После `percentage=200` возврат `percentage=100` не восстанавливает длину клипа автоматически
    (используйте `ripple_timeline=true` или `resolve_set_item_bounds`).
- AI-функции (IntelliSearch, транскрибация, GenerateSpeech, Voice Isolation, Magic Mask и т.п.) —
  Studio/Extras и в Free недоступны.
- Всё, что не покрыто готовыми инструментами, доступно через `resolve_lua`.

---

## Живой тест

```powershell
python live_smoke_test.py
```

Тест генерирует ffmpeg-ом крошечные тестовые медиа в `C:\Users\Public\Documents\ResolveMCP_Test`
(переопределяется `RESOLVE_MCP_TEST_DIR`), сохраняет текущий проект, создаёт временный
`MCP_Test_<HHMMSS>`, выполняет 100+ проверок и в `finally` загружает исходный проект обратно и удаляет
временный. Тестовые файлы и временный LUT-файл после теста можно удалить вручную.

Покрытие (результат на 19.12.2026, Resolve 21.2.2.9 Free: **102 PASS / 0 FAIL / 1 SKIP**):
- проект: создание, настройки 30 fps / 1280×720, сохранение, экспорт `.drp`, импорт `.drp`, удаление;
- медиапул: импорт 4 файлов во вложенный бин, бины, перемещение, список, свойства/метаданные, маркеры,
  цвет/флаги;
- таймлайн: создание, дорожки, имя дорожки, переименование, маркеры, плейхед, экспорт FCPXML_1_9 и
  импорт обратно;
- элементы: append 4 клипов с диапазонами, get_item, свойства (Opacity/Zoom), фейды, скорость 200%→100%,
  вкл/выкл, маркеры, цвет/флаги, move, bounds, offsets, переход 12 кадров (с handles), копирование грейда;
- цвет: node graph, label/color ноды, внешний LUT (автоустановка), CDL, сброс грейда; ExportLUT — SKIP;
- Fusion: 2 композиции, экспорт, удаление одной, импорт;
- кадры/экспорт: PNG кадра таймлайна и кадра просмотрщика, FCPXML;
- галерея: список альбомов, grab still;
- рендер: конфиг, кодеки, разрешения, пресет, формат, режим, очередь, реальный рендер 0..29 (H.264 mp4
  1280×720 30 fps, 30 кадров, проверка ffprobe), очистка очереди, stop;
- восстановление исходного проекта и удаление временного; проверено, что открытый до теста проект и его
  таймлайн остаются без изменений.

Отдельно проверялась нулевая интерференция: во время `ping`, `lua`, `create_project`, `save`,
`load_project`, `delete_project` в фореграунде была запущена полноэкранная игра — активное окно не
изменилось ни на одном из ≈3000 замеров `GetForegroundWindow()` каждые ~2 мс; Консоль осталась скрытой.

---

## Решение проблем

| Симптом | Что делать |
|---|---|
| `Resolve Console window not found` | Откройте Resolve и один раз нажмите F6 (`Workspace → Console`), язык **Lua**. Сервер сам её не открывает (чтобы не забирать фокус); после первого вызова окно станет невидимым (stealth). После перезапуска Resolve — снова F6 и повторите вызов. |
| Не видно окно Консоли / нужно открыть вручную | Так и должно быть в stealth-режиме. `python resolve_cli.py console-show` — показать и сфокусировать, `console-hide` — спрятать обратно. Полностью отключить stealth: `RESOLVE_MCP_STEALTH=0`. |
| `No RESOLVE_MCP_OUT response ... timeout` | Resolve занят / открыт модальный диалог / завис рендер. Закройте диалог; в тексте ошибки — хвост вывода Консоли. Для `resolve_lua` можно увеличить `timeout`. |
| Команда «повисла» после таймаута | Она всё ещё может выполняться в Resolve; следующая команда встанет в очередь. Дождитесь завершения или перезапустите Resolve (проект сохраняется в базе). |
| Создание/загрузка проекта и фокус/курсор | Не перехватываются: ни один инструмент не активирует Консоль и не двигает курсор. Курсор может двигаться только вашей собственной мышью. |
| `No project is currently open` | Откройте проект в Resolve или `resolve_create_project`. |
| `Project:GetSettings()`/`Timeline:SetSettings` вернули false | Для настроек таймлайна сначала `resolve_set_timeline_settings({"useCustomSettings": "1"})`. Ключи/значения смотрите в `resolve_get_settings()`. |
| LUT не ставится (`ok:false`) | Проверьте, что файл существует; `resolve_set_lut` сам копирует его в LUT-папку и вызывает `RefreshLUTList`. Если папка `...\Support\LUT` недоступна для записи — дайте права или положите файл вручную в подпапку и передайте относительный путь / задайте `RESOLVE_LUT_ROOT`. |
| Переход не создаётся | У клипа нет запаса медиа на краю: обрежьте клип парой `start_frame`/`end_frame` (оставив кадры за пределами использования) или `resolve_set_item_offsets`. |
| Рендер не стартует / `AddRenderJob failed` | Проверьте `resolve_render_get_config`, формат/кодек и путь; после `resolve_render_load_preset` вызовите `resolve_render_set_format`. |
| PowerShell портит `--json '{"a":1}'` в CLI | Используйте `key=value`, экранируйте кавычки (`--json '{\"a\": 1}'`) или `--args-file args.json`. |
| Другой Python / нет модулей | `python -m pip install -r requirements.txt`; путь к `python.exe` в конфиге MCP должен указывать на интерпретатор с этими пакетами. |
| MCP-клиент не видит инструменты | Перезапустите клиент после изменения конфига. Проверьте `python resolve_cli.py ping` из папки репозитория. |
| Не подменяйте файлы медиа у открытого проекта «на лету» | Resolve может пометить клипы Offline, а рендер — зависнуть. Используйте `resolve_relink_clips` / `resolve_replace_clip` или закрывайте Resolve. |
| Завис рендер, `resolve_render_stop` не помог | Закройте Resolve (`Stop-Process -Name Resolve -Force`), запустите снова; проект сохранён в базе. Откройте Консоль (F6) — мост переподключится сам. |

---

## Структура репозитория

| Файл | Назначение |
|---|---|
| `server.py` | MCP stdio-сервер (`mcp.server.mcpserver.MCPServer`); регистрирует инструменты из `resolve_api.py`; поддерживает `RESOLVE_MCP_INCLUDE` / `RESOLVE_MCP_EXCLUDE` |
| `resolve_api.py` | 118 инструментов `resolve_*` (Python-обёртки над Lua-библиотекой) + хелперы (установка LUT, импорт папки, проверка размера экспорта) |
| `api_server.py` | HTTP JSON API (FastAPI + uvicorn): `/health`, `/tools`, `/tools/{name}`, `/lua`, `/state` |
| `resolve_cli.py` | Командная строка (`ping`, `info`, `state`, `list`, `call`, `lua`, `describe`, `console-show`, `console-hide`) |
| `resolve_bridge.py` | Мост к Консоли Resolve: UI Automation, zero-touch (без активации окна, фокуса и курсора), stealth, мьютекс, чанковая загрузка и стриминг Lua, автоперезагрузка |
| `lua/00_core.lua` | JSON-энкодер, поиск объектов, индексы медиапула/элементов, сериализаторы |
| `lua/10_system.lua` | ping/info/страницы/keyframe mode/эффекты |
| `lua/20_projects.lua` | Проекты, папки библиотеки, настройки, импорт/экспорт/архив |
| `lua/30_timelines.lua` | Таймлайны, настройки, дорожки, маркеры, плейхед, генераторы, экспорт/импорт |
| `lua/40_media.lua` | Медиапул: бины, импорт, клипы, свойства, метаданные, маркеры, прокси, таймлайн из клипов |
| `lua/50_items.lua` | Элементы таймлайна: append/delete/move/bounds/offsets, свойства, скорость, фейды, маркеры, переходы, Fusion-компы, эффекты, compound clip |
| `lua/60_color.lua` | Node graph, LUT, ноды, CDL, DRX, сброс грейда, ExportLUT |
| `lua/70_render.lua` | Deliver: конфиг, формат/кодек/режим, пресеты, очередь, статусы, стоп, экспорт кадра |
| `lua/80_gallery.lua` | Галерея: альбомы, grab still, экспорт альбома |
| `lua/90_legacy.lua` | `sw_state` (сводка состояния) и `sw_build_plan` (сборка по JSON-плану) |
| `live_smoke_test.py` | Живой тест (создаёт временный проект и всё возвращает назад) |
| `requirements.txt` | Зависимости Python |
| `README.md` | Этот файл |

Локальные файлы (не в репозитории): `console_state.json` (позиция окна Консоли для `console-show`),
`__pycache__/`.

---

## Безопасность

- MCP-сервер общается только через stdio; HTTP API по умолчанию слушает `127.0.0.1` и не имеет
  аутентификации — не выставляйте его в сеть без прокси/авторизации.
- Инструменты меняют реальный проект в Resolve. Особенно осторожно:
  `resolve_delete_project`, `resolve_close_project`, `resolve_delete_clips`, `resolve_delete_bin`,
  `resolve_delete_timelines`, `resolve_delete_items`, `resolve_replace_clip`, `resolve_relink_clips`,
  `resolve_reset_grades`, `resolve_apply_grade_drx`, `resolve_render_clear_jobs`, `resolve_delete_markers`.
  Перед крупными пакетными правками сохраняйте проект (`resolve_save_project`) и делайте экспорт
  (`resolve_export_project`) или архив.
- `resolve_create_project` / `resolve_load_project` / `resolve_build_draft` переключают текущий проект
  в Resolve — без активации Консоли, без перехвата фокуса и без движения курсора.
- `resolve_import_media` / `resolve_import_folder` / `resolve_set_lut` пишут файлы: первый — в медиапул
  Resolve, LUT копируется в `...\Support\LUT\ResolveMCP\`.

## Лицензия

MIT — см. [LICENSE](LICENSE).

Проект не аффилирован с Blackmagic Design. «DaVinci Resolve» — товарный знак Blackmagic Design.
Проект использует только документированный внутренний скриптовый доступ бесплатной версии Resolve
через её штатную Lua-Консоль и не изменяет файлы приложения и не обходит лицензионные ограничения.
