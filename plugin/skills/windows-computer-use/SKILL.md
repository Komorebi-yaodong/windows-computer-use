---
name: windows-computer-use
description: >-
  Control Windows desktop applications visually and semantically using the
  windows-computer-use MCP tools (Win32 DPI-aware capture, fast UI Automation
  Set-of-Marks grounding, ROI zoom, Unicode/Chinese input, batched actions, and
  frame-diff waiting). Use whenever the user asks to inspect, click, type in,
  or automate native Windows desktop software (such as Unreal Engine 5, Blender,
  Office, WeChat, Jianying, CAD, or Explorer).
---

# Windows Computer Use Playbook

## 1. Core Loop: Programmatic (`desktop_run_code`) + Semantic (`*_text`) + Visual (`observe`)

0. **Programmatic Execution (`desktop_run_code` + `desktop_reset` — Fastest for Multi-Step Flows!)**:
   - Call `desktop_run_code(get_api_reference=True)` once to inspect the pre-loaded `cua` Python API (`cua.focus`, `cua.close_window`, `cua.handle_modal`, `cua.click_text`, `cua.find_icon`/`cua.click_icon`, `cua.wait_region_change`/`cua.wait_region_settle`, `cua.mouse_move_rel`, `cua.observe`, `cua.demo`, etc.).
   - Write short persistent Python scripts combining loops, `if/else`, UIA/OCR filtering, and waits in **1 single round-trip** instead of 10–20 LLM turns. Variables survive across calls; call `inspect(val)` ONLY for the specific text/screenshot you want sent into LLM context.
   - **v0.5 Reliability & Speed Primitives inside `cua`**:
     - **Strict Focus & Safe Close**: `cua.focus(..., strict=True)` verifies real `GetForegroundWindow() == hwnd` (auto-retries via `AttachThreadInput` and populates `covered_by_title` when covered); use `cua.close_window(...)` (`WM_CLOSE` + `IsWindow` polling) instead of guessing `Ctrl+F4`/`Alt+F4`.
     - **Zero-Cost Modal Guard**: Call `cua.handle_modal()` after risky clicks — `< 2ms` pure Win32 check with **0 OCR / 0 screenshots** when no modal exists.
     - **Ultra-Fast Capture (`< 40ms`)**: Call `cua.observe(include_uia=False, include_ocr="never", draw_grid=False)` for high-frequency polling or mid-action frame capture (use `save_clean_to="*.jpg"` for ~30ms disk capture).
     - **Local Region Waits**: Prefer `cua.wait_region_change(region)` and `cua.wait_region_settle(region)` over `cua.sleep(...)` — immune to taskbar clocks and unrelated background motion.
     - **Textless Icon Buttons**: Use `cua.crop_template(region, save_to)` + `cua.find_icon(...)` / `cua.click_icon(...)` (pure Pillow ZNCC fallback with zero OpenCV dependency) for ▶/■/`+`/toolbar icons.
     - **Relative Mouse**: Use `cua.mouse_move_rel(dx, dy, steps=..., duration_ms=...)` for mouse-locked 3D viewports, CAD orbit, games, or RDP relative pointers.
   - Any held key/mouse button (`cua.toggle_key` / `cua.toggle_mouse`) is tracked and automatically released in reverse order on error or `desktop_reset()`.

0.5. **Human-Like Demo, Multi-App Screen Recording, Silent Captions & Optional MiMo Voice-Clone Narration (`desktop_demo` / `cua.demo` — v3.2)**:
   - For writing operation manuals or recording subtitled tutorial videos **without TTS**, call `cua.demo.start(output_dir=..., title=..., capture_scope="screen", humanize=True, record_video=True, tts_voice=None, auto_record_actions=False)`.
   - Use `cua.demo.caption("...", hold_s=0.0)` (or `desktop_demo(action="caption", description="...")`) to drop zero-TTS live explanatory subtitles synced to the recording timeline, and `cua.demo.step(description="...")` for curated milestone screenshots (for `manual.docx`).
   - On `cua.demo.stop(build_docx=True, mux_audio=False, burn_subtitles=True)`, the engine automatically probes video size via `ffprobe`/`ffmpeg`, writes `caption_subtitles.srt/.ass`, burns crisp Chinese ASS subtitles directly into `demo_subtitled.mp4` (no audio track), and builds `manual.md` + `manual.docx`.
   - For narrated videos **with TTS**, pass `tts_voice="clone"`, pre-synthesize via `cua.demo.prepare_narrations([...])`, call `cua.demo.narrate("...", wait=True|False)`, and stop with `mux_audio=True, burn_subtitles=True` to produce `demo_narrated.mp4`.
   - Use `capture_scope="screen"` for multi-app tutorials (e.g., Unreal Engine 5 ↔ Visual Studio / VS Code ↔ Blueprint) so one continuous MP4 captures the entire work area without taskbars.
   - While presenting an explainer document during a long background operation, use `cua.bg_find_text(...)` or `cua.is_url_ready(url)` to poll completion without stealing foreground focus.

1. **Discover & Focus (`desktop_windows`)**:
   - Call `desktop_windows(action="list")` to inspect open windows (check `ADMIN_UIPI_BLOCKED` warnings — non-elevated agents cannot control Administrator windows).
   - Call `desktop_windows(action="focus", process_name=...)` or `action="maximize"` to bring the target app cleanly to the foreground.
   - To interact with Windows Desktop icons (e.g. launching an app from the Desktop), send `desktop_hotkey("win+d")` then call `desktop_observe(scope="screen")`.

2. **Fast Zero-Image Semantic Actions (v2 WinRT OCR + UIA)**:
   - **`desktop_click_text(query, region=...)`**: For buttons, tabs, checkboxes, or pane items (especially inside deep WPF/GPU panes like Blueprint toolbars, CAD ribbons, or IDE panels), click directly by text in **1 single round-trip** with zero screenshot reading! Supports `|` OR queries (e.g. `"运行|确定"`), `occurrence` (`1`, `2`, `-1`), and pixel offsets (`offset_x=-20` to click a checkbox left of its label).
   - **`desktop_find_text(query, region=...)`**: Inspect exact text + normalized `(x, y)` coordinates across UIA + native WinRT OCR without emitting an image.
   - **`desktop_wait_text(query, region=..., timeout_s=60)`**: Wait for completion/error banners (e.g. `"已完成|已成功发布|失败|ERROR"`) or wait for progress text to `disappear` without polling screenshots.
   - `desktop_click_text` / `desktop_find_text` auto-retry at 3x scale on small regions and fall back to fuzzy matching (results tagged `~fuzzy=`). WinRT OCR may read `_` as `一`, so prefer distinctive substrings (e.g. `3D` instead of `地图_3D`).
   - `desktop_wait_text` is strict by default (`fuzzy=False`). Pass `fuzzy=True` or use broad OR lists (e.g. `已完成|完成|成功|失败|ERROR`) for small banner text.
   - All three text tools accept `process_name` / `hwnd` / `title_contains` to target a window directly without a prior focus call.

3. **Observe (`desktop_observe`)**:
   - Default `scope="window"` captures the target window (clipped cleanly to visible monitor bounds — zero maximized `-8px` border drift!) + any same-PID popups/dialogs, overlays numbered Set-of-Marks tags `[1]`, `[2]`, ..., and returns a compact element list.
   - **Dense professional UIs (e.g. Unreal Engine / CAD / Excel)**: Pass `region=[x1, y1, x2, y2]` (in `0..1000` coords) for lossless 1:1 native zoom. v2 automatically uses **region-seeded UIA (`ElementFromPoint`)** AND **auto WinRT OCR** (`include_ocr="auto"`) to return exact clickable text coordinates inside deep WPF panes — often letting you act without even calling `read_file` on the image! Pass `include_image=False` when you only need UIA + OCR text.
   - **GPU / custom canvases (e.g. 2D/3D Map View, drawing canvas)**: Pass `draw_grid=True` to overlay a `0..1000` coordinate reference grid, then use normalized `(x, y)` for `desktop_click`, `desktop_drag`, and `desktop_scroll`.
   - **Clean screenshots for reports/tutorials**: Pass `save_clean_to="<absolute_path>.png"` to save an unannotated full-resolution PNG alongside the AI's annotated view.

4. **Act Efficiently (`desktop_batch` / atomic actions)**:
   - Prefer `desktop_click_text` or `element_id` from the latest observation (zero coordinate drift). Never reuse an `element_id` in parallel with a fresh `desktop_observe` call, because IDs renumber on each observation.
   - Use **`desktop_batch`** whenever 2–5 deterministic steps follow in sequence (supports `click`, `click_text`, `type`, `hotkey`, `drag`, `scroll`, `wait`), so only ONE screenshot is returned at the end.
   - `desktop_type` supports full Chinese/Unicode (`method="auto"` uses direct `SendInput` Unicode for short text and lossless clipboard snapshot paste for long/multiline text). `desktop_hotkey` automatically turns off active Chinese IME composition so shortcuts are never swallowed.
   - `desktop_drag` includes WPF-friendly hold-before / drag-threshold nudge / hold-after-drop timing.
   - For long-running operations, prefer `desktop_wait_text("已完成|失败|ERROR", region=...)` or `desktop_wait(mode="stable", timeout_s=30)` instead of fixed sleeps.

## 2. Preventing Context Explosion

- **Isolate long multi-step phases in subagents**: If a workflow takes more than ~8 visual steps, delegate each phase (e.g. Phase 1: open & configure DB; Phase 2: draw features; Phase 3: build network; Phase 4: publish) to a subagent with `EnableMCPTools=True` so screenshots stay isolated inside the subagent and only a concise text summary + saved clean screenshot paths return to the main conversation.
- **Avoid redundant images**: Leave `observe_after=True` on final actions (it automatically skips duplicate screenshots when visual diff <= 0.25%), and pass `observe_after=False` on intermediate setup actions when chaining.
- **Use `uia_diff_only=True`** when stepping repeatedly through the same form/panel.

## 3. Safety & Guardrails

- **Physical Kill-Switch**: Moving the mouse to the top-left corner `(0, 0)` or pressing `Pause` / `Ctrl+Alt+Shift+Q` immediately aborts execution. Manual mouse movement during `desktop_batch` also triggers human-takeover abort.
- **Irreversible actions**: Unless explicitly authorized by the user's goal/prompt, confirm before deleting files, sending external messages, making payments, or overwriting important production data.
