"""Antigravity / MCP stdio server for Windows Desktop Computer Use (mcp 1.x / 2.x)."""

from __future__ import annotations

import base64
import json
import sys
import time
from typing import Any, NoReturn

try:
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    _MCP_V1 = False
except ImportError:  # pragma: no cover - fallback for mcp 1.x FastMCP
    from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore[assignment]
    from mcp.server.fastmcp.exceptions import ToolError
    _MCP_V1 = True
from mcp.types import ImageContent, TextContent

from .models import Observation
from .mcp_dispatch import DesktopDispatcher
from .mcp_settings import MCPSettings

_settings = MCPSettings.from_env()

if sys.platform == "win32":
    from .code_runtime import API_REFERENCE_DOC, PersistentCodeRuntime
    from .engine import DesktopEngine
    from .input_driver import EmergencyStopError
else:  # pragma: no cover - allow schema inspection (e.g. Glama Linux container)
    API_REFERENCE_DOC = "windows-computer-use requires Windows 10/11 to execute desktop actions."

    class EmergencyStopError(RuntimeError):
        pass

    class _NonWindowsStub:
        def __getattr__(self, name: str) -> Any:
            def _raise(*_args: Any, **_kwargs: Any) -> Any:
                raise RuntimeError("windows-computer-use requires Windows 10/11 (Win32/UIA/WinRT).")
            return _raise

    DesktopEngine = _NonWindowsStub  # type: ignore[misc,assignment]
    PersistentCodeRuntime = lambda _eng: _NonWindowsStub()  # type: ignore[misc,assignment]

mcp = MCPServer(
    name="windows-computer-use",
    instructions=(
        "Windows Desktop Computer Use v0.5 server. Supports BOTH high-speed programmatic execution "
        "(`desktop_run_code` with persistent `cua` Python session + `inspect()`, plus `desktop_reset`) "
        "AND direct semantic/visual tools (`desktop_windows`, `desktop_find_text`, `desktop_click_text`, "
        "`desktop_wait_text`, `desktop_observe`, `desktop_batch`, `desktop_demo`). "
        "Use `desktop_demo` (or `cua.demo`) to record human-paced tutorials with cubic Bezier mouse glides, "
        "StackShot-style red-box numbered screenshots, SRT subtitles, Word manuals, and optional ffmpeg MP4. "
        "Physical kill-switch: move mouse to top-left corner or press Pause / Ctrl+Alt+Shift+Q."
        " This server's cua API is synchronous Python; use its own API reference rather than a client's native computer-use API. "
        "First call desktop_run_code(get_api_reference=True). Prefer UIA/OCR text grounding, "
        "explicit coordinate spaces and verification after changes. Use include_image=False "
        "for text-only models; screenshots require image input support. Python variables and "
        "target windows are shared within this server process and reset on restart. Run only "
        "one workflow per desktop. Calls are serialized; cancellation/timeouts are cooperative "
        "and cannot interrupt a blocking native call until it returns. Python is not sandboxed."
        + _settings.instructions
    ),
)

_engine = DesktopEngine()
_runtime = PersistentCodeRuntime(_engine)


def _release_inputs() -> None:
    if sys.platform == "win32":
        from .input_driver import release_all_held_inputs
        release_all_held_inputs()


_dispatcher = DesktopDispatcher(_release_inputs, interruption_error=ToolError)


def _desktop_tool():
    def register(fn):
        mcp.tool()(_dispatcher.wrap(fn))
        return fn  # Keep the synchronous Python API and its signature intact.
    return register


def _obs_to_blocks(
    obs: Observation,
    prefix: str = "",
    uia_diff_only: bool = False,
    include_image: bool = True,
) -> list[TextContent | ImageContent]:
    text_mode = include_image and _settings.image_mode == "text"
    include_image = include_image and not text_mode
    if include_image and not obs.unchanged and obs.annotated_image_bytes is None:
        _engine.ensure_observation_bytes(obs)
    body = _engine.format_observation_text(obs, uia_diff_only=uia_diff_only)
    text = f"{prefix}\n{body}" if prefix else body
    blocks: list[TextContent | ImageContent] = [TextContent(type="text", text=text)]
    if text_mode:
        blocks.append(_image_omitted())
    if include_image and obs.annotated_image_bytes and not obs.unchanged:
        mime = "image/png" if obs.image_format == "png" else "image/jpeg"
        b64 = base64.b64encode(obs.annotated_image_bytes).decode("ascii")
        blocks.append(ImageContent(type="image", data=b64, mimeType=mime))
    return blocks


def _image_omitted() -> TextContent:
    return TextContent(
        type="text",
        text="[IMAGE_OMITTED] WIN_CU_IMAGE_MODE=text: image output is disabled. "
        "Use UIA/OCR text or inspect textual values; image pixels have not been provided.",
    )


def _post_action_blocks(
    summary: str,
    observe_after: bool = True,
    settle_ms: int = 350,
    draw_grid: bool = False,
    uia_diff_only: bool = False,
) -> list[TextContent | ImageContent]:
    if not observe_after:
        return [TextContent(type="text", text=summary)]
    if settle_ms > 0:
        time.sleep(settle_ms / 1000.0)
    obs = _engine.observe(
        scope="window",
        draw_grid=draw_grid,
        skip_if_unchanged=True,
    )
    return _obs_to_blocks(obs, prefix=summary, uia_diff_only=uia_diff_only, include_image=True)


def _err(exc: Exception) -> NoReturn:
    prefix = "[EMERGENCY_STOP] " if isinstance(exc, EmergencyStopError) else "[ERROR] "
    # Both MCP SDK generations map ToolError to a standard isError result.
    raise ToolError(f"{prefix}{exc}") from exc


@_desktop_tool()
def desktop_windows(
    action: str = "list",
    hwnd: int | None = None,
    title_contains: str | None = None,
    process_name: str | None = None,
    x: int | None = None,
    y: int | None = None,
    width: int | None = None,
    height: int | None = None,
    allowed_processes: list[str] | None = None,
) -> list[TextContent]:
    """List, focus, maximize, restore, minimize, close, or resize Windows desktop windows.

    Args:
        action: 'list' | 'focus' | 'maximize' | 'restore' | 'minimize' | 'close' | 'move_resize' | 'set_allowlist'.
        hwnd: Optional explicit window handle.
        title_contains: Case-insensitive substring filter for window title.
        process_name: Case-insensitive substring filter for executable name (e.g. 'UnrealEditor.exe' or 'notepad.exe').
        x, y, width, height: Target geometry for action='move_resize'.
        allowed_processes: Optional process allowlist for action='set_allowlist' (empty list clears restriction).
    """
    try:
        act = action.lower().strip()
        if act == "diagnostics":
            from . import win32_api
            diag = win32_api.get_desktop_diagnostics()
            mons = [
                {"index": m.index, "primary": m.is_primary, "rect": m.rect.to_dict()}
                for m in win32_api.list_monitors()
            ]
            return [
                TextContent(
                    type="text",
                    text=f"Diagnostics: {diag}\nMonitors: {mons}\nAllowed: {sorted(_engine.allowed_processes) or '(unrestricted)'}",
                )
            ]
        if act == "set_allowlist":
            _engine.allowed_processes = {p.lower().strip() for p in (allowed_processes or []) if p.strip()}
            return [
                TextContent(
                    type="text",
                    text=f"Allowed processes set to: {sorted(_engine.allowed_processes) or '(unrestricted)'}",
                )
            ]
        if act == "list":
            wins = _engine.list_windows(
                process_filter=process_name, title_filter=title_contains
            )
            if not wins:
                return [TextContent(type="text", text="No matching visible windows found.")]
            lines = [f"Visible windows ({len(wins)}):"] + [w.compact_line() for w in wins[:40]]
            return [TextContent(type="text", text="\n".join(lines))]

        ok, _win, msg = _engine.manage_window(
            action=act,
            hwnd=hwnd,
            title_contains=title_contains,
            process_name=process_name,
            x=x,
            y=y,
            width=width,
            height=height,
        )
        return [TextContent(type="text", text=("OK: " if ok else "WARN: ") + msg)]
    except Exception as exc:
        return _err(exc)


@_desktop_tool()
def desktop_observe(
    scope: str = "window",
    hwnd: int | None = None,
    title_contains: str | None = None,
    process_name: str | None = None,
    monitor_index: int = 0,
    region: list[float] | None = None,
    focus_first: bool = False,
    include_uia: bool = True,
    include_ocr: str = "auto",
    include_image: bool = True,
    draw_som: bool = True,
    draw_grid: bool = False,
    max_elements: int = 100,
    max_dim: int = 1280,
    lossless: bool = False,
    uia_diff_only: bool = False,
    skip_if_unchanged: bool = False,
    save_clean_to: str | None = None,
) -> list[TextContent | ImageContent]:
    """Capture target window/screen/ROI zoom with UIA Set-of-Marks tags, optional WinRT OCR text, and compact element list.

    Args:
        scope: 'window' (default, captures target/active window + same-PID popups), 'monitor', or 'screen'.
        hwnd/title_contains/process_name: Optional target window selector when scope='window'.
        monitor_index: Monitor index when scope='monitor'.
        region: Optional [x1, y1, x2, y2] in 0..1000 normalized coords to zoom in at 1:1 native detail.
        focus_first: Bring target window to foreground before capturing.
        include_uia: Scan Windows UI Automation controls (region-seeded on zoomed ROIs).
        include_ocr: 'auto' (runs WinRT OCR automatically on zoomed ROIs with sparse UIA), 'true', or 'false'.
        include_image: Set false for ultra-fast text-only (UIA + OCR) inspection without emitting an image.
        draw_som: Draw numbered bounding boxes [1], [2], ... onto the returned screenshot.
        draw_grid: Overlay a subtle 10x10 normalized (0..1000) grid (useful for GPU map/drawing canvases).
        max_elements: Cap returned UIA controls (default 100) to protect context budget.
        max_dim: Max image width/height in pixels (default 1280).
        lossless: Encode PNG instead of compact JPEG (auto-enabled when region zoom is used).
        uia_diff_only: Return only newly appeared/changed UIA controls compared to previous observe.
        skip_if_unchanged: If screen barely changed, return text notice without resending duplicate image.
        save_clean_to: Optional file path to save a full-resolution unannotated clean PNG (great for tutorials/reports).
    """
    try:
        obs = _engine.observe(
            scope=scope,
            hwnd=hwnd,
            title_contains=title_contains,
            process_name=process_name,
            monitor_index=monitor_index,
            region=region,
            focus_first=focus_first,
            include_uia=include_uia,
            include_ocr=include_ocr,
            draw_som=draw_som,
            draw_grid=draw_grid,
            max_elements=max_elements,
            max_dim=max_dim,
            lossless=lossless,
            skip_if_unchanged=skip_if_unchanged,
            save_clean_to=save_clean_to,
        )
        return _obs_to_blocks(obs, uia_diff_only=uia_diff_only, include_image=include_image)
    except Exception as exc:
        return _err(exc)


@_desktop_tool()
def desktop_find_text(
    query: str,
    region: list[float] | None = None,
    scope: str = "window",
    hwnd: int | None = None,
    title_contains: str | None = None,
    process_name: str | None = None,
    match: str = "contains",
    include_uia: bool = True,
    include_ocr: bool = True,
    fuzzy: bool = True,
) -> list[TextContent]:
    """Find visible text via hybrid UIA + native Windows WinRT OCR without returning a screenshot.

    Supports '|' OR queries (e.g. '运行|Run', '已完成|失败'), automatic 3x OCR retry on small regions,
    and optional sliding-window fuzzy fallback for 3+ char queries. Accepts optional hwnd/title_contains/process_name.
    """
    try:
        matches, _rect, stats = _engine.find_text(
            query=query,
            scope=scope,
            hwnd=hwnd,
            title_contains=title_contains,
            process_name=process_name,
            region=region,
            match=match,
            include_uia=include_uia,
            include_ocr=include_ocr,
            fuzzy=fuzzy,
        )
        if not matches:
            return [TextContent(type="text", text=f"No matches for {query!r} ({stats}).")]
        lines = [f"Found {len(matches)} match(es) for {query!r} ({stats}):"]
        for i, m in enumerate(matches[:30], start=1):
            lines.append("  " + m.compact_line(i))
        return [TextContent(type="text", text="\n".join(lines))]
    except Exception as exc:
        return _err(exc)


@_desktop_tool()
def desktop_click_text(
    query: str,
    occurrence: int = 1,
    region: list[float] | None = None,
    scope: str = "window",
    hwnd: int | None = None,
    title_contains: str | None = None,
    process_name: str | None = None,
    match: str = "contains",
    button: str = "left",
    clicks: int = 1,
    offset_x: int = 0,
    offset_y: int = 0,
    modifiers: list[str] | None = None,
    hover_only: bool = False,
    fuzzy: bool = True,
    observe_after: bool = False,
    settle_ms: int = 350,
) -> list[TextContent | ImageContent]:
    """Find visible UI text via UIA + WinRT OCR and click it directly in ONE single round-trip.

    Args:
        query: Text to locate (supports '|' OR queries, e.g. '运行|确定').
        occurrence: 1-based match index (use -1 for the last match in reading order).
        region: Optional [x1, y1, x2, y2] in 0..1000 to restrict search (e.g. [770,180,1000,980] for right pane).
        hwnd/title_contains/process_name: Optional target window selector (auto-focuses before clicking).
        offset_x, offset_y: Physical pixel offset from matched text center (e.g. offset_x=-20 to click a checkbox left of a label).
        fuzzy: Enable sliding-window fuzzy OCR fallback for 3+ char queries (default True).
        observe_after: Defaults to False for fast 1-turn execution; set True if you need a fresh screenshot afterward.
    """
    try:
        summary = _engine.click_text(
            query=query,
            occurrence=occurrence,
            region=region,
            scope=scope,
            hwnd=hwnd,
            title_contains=title_contains,
            process_name=process_name,
            match=match,
            button=button,
            clicks=clicks,
            offset_x=offset_x,
            offset_y=offset_y,
            modifiers=modifiers,
            hover_only=hover_only,
            fuzzy=fuzzy,
        )
        return _post_action_blocks(summary, observe_after=observe_after, settle_ms=settle_ms)
    except Exception as exc:
        return _err(exc)


@_desktop_tool()
def desktop_wait_text(
    query: str,
    region: list[float] | None = None,
    scope: str = "window",
    hwnd: int | None = None,
    title_contains: str | None = None,
    process_name: str | None = None,
    wait_until: str = "appear",
    timeout_s: float = 30.0,
    poll_ms: int = 600,
    match: str = "contains",
    fuzzy: bool = False,
    observe_after: bool = False,
) -> list[TextContent | ImageContent]:
    """Poll window or ROI with hybrid UIA + WinRT OCR until text appears or disappears.

    Supports '|' OR queries (e.g. '已完成|完成|成功|失败|ERROR'). Strict by default (fuzzy=False)
    to avoid false positives; pass fuzzy=True if small banners suffer single-character OCR misreads.
    """
    try:
        summary = _engine.wait_text(
            query=query,
            region=region,
            scope=scope,
            hwnd=hwnd,
            title_contains=title_contains,
            process_name=process_name,
            wait_until=wait_until,
            timeout_s=timeout_s,
            poll_ms=poll_ms,
            match=match,
            fuzzy=fuzzy,
        )
        return _post_action_blocks(summary, observe_after=observe_after, settle_ms=100)
    except Exception as exc:
        return _err(exc)


@_desktop_tool()
def desktop_click(
    element_id: int | None = None,
    x: float | None = None,
    y: float | None = None,
    space: str = "last",
    button: str = "left",
    clicks: int = 1,
    modifiers: list[str] | None = None,
    hover_only: bool = False,
    observe_after: bool = True,
    settle_ms: int = 350,
    draw_grid: bool = False,
) -> list[TextContent | ImageContent]:
    """Click (or hover) an element by [element_id] or coordinates in explicit `space`.

    Args:
        element_id: Numbered tag ID from the latest desktop_observe.
        x, y: Coordinates interpreted according to `space`.
        space: 'last' (0..1000 of latest observe rect), 'window' (0..1000 of clean base window rect, immune to ROI/tooltips), 'desktop' (0..1000 of primary monitor), or 'px' (physical screen pixels).
        button: 'left' | 'right' | 'middle'.
        clicks: 1 for single click, 2 for double click.
        modifiers: Optional held keys during click, e.g. ['ctrl'] or ['shift'].
        hover_only: Move cursor without clicking (useful to reveal tooltips or hover menus).
        observe_after: Automatically capture updated screen after settle_ms (skips duplicate image if unchanged).
    """
    try:
        summary = _engine.click(
            element_id=element_id,
            x=x,
            y=y,
            space=space,
            button=button,
            clicks=clicks,
            modifiers=modifiers,
            hover_only=hover_only,
        )
        return _post_action_blocks(
            summary, observe_after=observe_after, settle_ms=settle_ms, draw_grid=draw_grid
        )
    except Exception as exc:
        return _err(exc)


@_desktop_tool()
def desktop_type(
    text: str,
    element_id: int | None = None,
    x: float | None = None,
    y: float | None = None,
    space: str = "last",
    clear_first: bool = False,
    press_enter: bool = False,
    method: str = "auto",
    observe_after: bool = True,
    settle_ms: int = 300,
) -> list[TextContent | ImageContent]:
    """Type Unicode/Chinese/English text into the focused control or optional target element/coords.

    Args:
        text: Text to enter (full Chinese & Unicode support).
        element_id / x, y: Optional input box to click first before typing.
        space: Coordinate space for x, y ('last' | 'window' | 'desktop' | 'px').
        clear_first: Send Ctrl+A then Backspace before typing.
        press_enter: Press Enter after typing.
        method: 'auto' (direct Unicode for short text, clipboard snapshot paste for long/multiline), 'unicode', or 'clipboard'.
        observe_after: Capture updated screen after typing.
    """
    try:
        summary = _engine.type_text(
            text=text,
            element_id=element_id,
            x=x,
            y=y,
            space=space,
            clear_first=clear_first,
            press_enter=press_enter,
            method=method,
        )
        return _post_action_blocks(summary, observe_after=observe_after, settle_ms=settle_ms)
    except Exception as exc:
        return _err(exc)


@_desktop_tool()
def desktop_hotkey(
    keys: str,
    observe_after: bool = True,
    settle_ms: int = 350,
) -> list[TextContent | ImageContent]:
    """Send a keyboard shortcut or single key (e.g. 'ctrl+s', 'alt+f4', 'ctrl+shift+p', 'enter', 'esc')."""
    try:
        summary = _engine.hotkey(keys)
        return _post_action_blocks(summary, observe_after=observe_after, settle_ms=settle_ms)
    except Exception as exc:
        return _err(exc)


@_desktop_tool()
def desktop_drag(
    from_element_id: int | None = None,
    from_x: float | None = None,
    from_y: float | None = None,
    to_element_id: int | None = None,
    to_x: float | None = None,
    to_y: float | None = None,
    space: str = "last",
    button: str = "left",
    duration_ms: int = 350,
    modifiers: list[str] | None = None,
    observe_after: bool = True,
    settle_ms: int = 350,
    draw_grid: bool = False,
) -> list[TextContent | ImageContent]:
    """Smoothly drag mouse between two elements or coordinates in `space` ('last'|'window'|'desktop'|'px')."""
    try:
        summary = _engine.drag(
            from_element_id=from_element_id,
            from_x=from_x,
            from_y=from_y,
            to_element_id=to_element_id,
            to_x=to_x,
            to_y=to_y,
            space=space,
            button=button,
            duration_ms=duration_ms,
            modifiers=modifiers,
        )
        return _post_action_blocks(
            summary, observe_after=observe_after, settle_ms=settle_ms, draw_grid=draw_grid
        )
    except Exception as exc:
        return _err(exc)


@_desktop_tool()
def desktop_scroll(
    delta_y: int = 0,
    delta_x: int = 0,
    element_id: int | None = None,
    x: float | None = None,
    y: float | None = None,
    space: str = "last",
    observe_after: bool = True,
    settle_ms: int = 350,
    draw_grid: bool = False,
) -> list[TextContent | ImageContent]:
    """Scroll vertically/horizontally (positive delta_y = scroll UP / zoom IN; negative = scroll DOWN / zoom OUT)."""
    try:
        summary = _engine.scroll(
            delta_y=delta_y,
            delta_x=delta_x,
            element_id=element_id,
            x=x,
            y=y,
            space=space,
        )
        return _post_action_blocks(
            summary, observe_after=observe_after, settle_ms=settle_ms, draw_grid=draw_grid
        )
    except Exception as exc:
        return _err(exc)


@_desktop_tool()
def desktop_batch(
    actions: list[dict[str, Any]],
    observe_after: bool = True,
    settle_ms: int = 400,
    draw_grid: bool = False,
) -> list[TextContent | ImageContent]:
    """Execute multiple deterministic actions in one round-trip, then capture ONE final observation.

    Each item in `actions` is a dict with `type` in {'click', 'click_text', 'type', 'hotkey', 'drag', 'scroll', 'wait'}
    plus that action's parameters (and optional `delay_after_ms`).
    Example:
      [
        {"type": "click", "element_id": 14},
        {"type": "type", "text": "缓冲区", "clear_first": true, "press_enter": true},
        {"type": "wait", "ms": 600},
        {"type": "click_text", "query": "运行", "region": [770, 180, 1000, 980]}
      ]
    """
    try:
        logs = _engine.execute_batch(actions)
        summary = "Batch executed:\n" + "\n".join(logs)
        return _post_action_blocks(
            summary, observe_after=observe_after, settle_ms=settle_ms, draw_grid=draw_grid
        )
    except Exception as exc:
        return _err(exc)


@_desktop_tool()
def desktop_wait(
    mode: str = "stable",
    timeout_s: float = 10.0,
    poll_ms: int = 400,
    stable_ms: int = 1200,
    observe_after: bool = True,
    draw_grid: bool = False,
) -> list[TextContent | ImageContent]:
    """Wait for loading/processing (e.g. heavy desktop project open, build, or dialog settle).

    Args:
        mode: 'fixed' (sleep timeout_s), 'change' (return once screen changes), or 'stable' (wait until screen stops changing for stable_ms).
        timeout_s: Max seconds to wait.
    """
    try:
        summary = _engine.wait_visual(
            mode=mode,
            timeout_s=timeout_s,
            poll_ms=poll_ms,
            stable_ms=stable_ms,
        )
        return _post_action_blocks(
            summary, observe_after=observe_after, settle_ms=100, draw_grid=draw_grid
        )
    except Exception as exc:
        return _err(exc)


@_desktop_tool()
def desktop_clipboard(
    action: str = "get",
    text: str | None = None,
) -> list[TextContent]:
    """Read ('get') or write ('set') plain text on the Windows clipboard."""
    try:
        res = _engine.clipboard(action=action, text=text)
        return [TextContent(type="text", text=res)]
    except Exception as exc:
        return _err(exc)


@_desktop_tool()
def desktop_run_code(
    code: str = "",
    get_api_reference: bool = False,
    timeout_s: float = _settings.code_timeout_s,
) -> list[TextContent | ImageContent]:
    """Run persistent Python code with the pre-loaded `cua` desktop automation object (DeepSeek-style PTC).

    Keeps variables and window state alive across calls so multi-step loops, conditionals, waits,
    and UIA/OCR filtering run in ONE single turn instead of 10-20 LLM round-trips.
    Call `inspect(*values)` inside your script to project ONLY selected text or screenshots back.
    On error, all held keys/mouse buttons are automatically released in reverse order.
    Pass `get_api_reference=True` to print the concise `cua` Python API cheat sheet.
    timeout_s: Cooperative Python execution budget, greater than 0 and at most 600 seconds.
        Default comes from WIN_CU_CODE_TIMEOUT_S (120 if unset); see the tool schema.
        Native blocking calls cannot be interrupted until they return.
    """
    try:
        if get_api_reference or not code.strip():
            return [TextContent(type="text", text=API_REFERENCE_DOC + "\n\nMCP session settings:" + _settings.instructions)]

        res = _runtime.run(code, timeout_s=timeout_s)
        parts: list[str] = []
        status = "OK" if res.ok else "ERROR"
        parts.append(f"[{status}] desktop_run_code finished in {res.elapsed_ms}ms")
        if res.stdout.strip():
            parts.append("--- stdout ---\n" + res.stdout.rstrip())
        if res.inspected_texts:
            parts.append("--- inspect ---\n" + "\n".join(res.inspected_texts))
        if res.error:
            parts.append("--- error ---\n" + res.error.rstrip())
        if res.released_on_error:
            parts.append(f"[AUTO_RELEASED] Held inputs released on error: {res.released_on_error}")
        elif res.held_inputs:
            parts.append(
                f"[REMINDER] Held inputs still down across calls: {res.held_inputs}. "
                "Call cua.release_held() or desktop_reset() when done."
            )

        if not res.ok:
            raise ToolError("\n".join(parts))
        blocks: list[TextContent | ImageContent] = [TextContent(type="text", text="\n".join(parts))]
        if res.inspected_images and _settings.image_mode == "text":
            blocks.append(_image_omitted())
        for img_bytes, mime in res.inspected_images if _settings.image_mode == "inline" else ():
            b64 = base64.b64encode(img_bytes).decode("ascii")
            blocks.append(ImageContent(type="image", data=b64, mimeType=mime))
        return blocks
    except Exception as exc:
        return _err(exc)


@_desktop_tool()
def desktop_reset() -> list[TextContent]:
    """Reset the persistent `desktop_run_code` session, release all held keys/mouse buttons, and stop any active demo."""
    try:
        return [TextContent(type="text", text=_runtime.reset())]
    except Exception as exc:
        return _err(exc)


@_desktop_tool()
def desktop_demo(
    action: str = "status",
    output_dir: str | None = None,
    title: str = "软件操作实战手册",
    description: str = "",
    region: list[float] | None = None,
    humanize: bool = True,
    step_pause_ms: int = 700,
    burn_caption: bool = False,
    record_video: bool = False,
    capture_scope: str = "window",
    fps: int = 30,
    tts_voice: str | None = None,
    tts_voice_ref: str | None = None,
    wait: bool = True,
    duration_s: float | None = None,
    hold_s: float = 0.0,
    auto_record_actions: bool = True,
    build_docx: bool = True,
    mux_audio: bool = True,
    burn_subtitles: bool = True,
) -> list[TextContent]:
    """Control Human-Like Demo & Tutorial Recording mode (red-box PNGs, SRT/ASS, silent captions or MiMo TTS voiceover, Word manual, multi-app MP4).

    Args:
        action: 'start' | 'step' | 'caption' | 'narrate' | 'stop' | 'status'.
        output_dir: Directory to save clean PNGs, red-box step PNGs, steps.json, subtitles.srt, caption_subtitles.srt/.ass, manual.md, manual.docx, demo_recording.mp4, demo_subtitled.mp4, and demo_narrated.mp4.
        title: Document/tutorial title (for action='start').
        description: Step caption (action='step'), silent explanatory subtitle (action='caption'), or spoken TTS narration script (action='narrate').
        humanize: Enable cubic Bezier smooth cursor movement & human-paced char-by-char typing (default True).
        step_pause_ms: Pause after each demo action for readable video pacing (default 700ms).
        burn_caption: Burn step text bar directly onto annotated PNGs (default False).
        record_video: Also record MP4 with live mouse cursor via local ffmpeg gdigrab (default False).
        capture_scope: 'window' (single target window) or 'screen' (entire primary work area for multi-app switching tutorials).
        tts_voice: Optional MiMo TTS voice ('clone' uses saved ref audio, '白桦'/'冰糖'/'茉莉'/'苏打', or 'design').
        tts_voice_ref: Optional path to .mp3/.wav voice sample for Xiaomi MiMo v2.5 voice cloning.
        wait: For action='narrate', whether to wait until the voiceover finishes before returning (default True).
        duration_s: Optional explicit subtitle duration in seconds for action='caption'.
        hold_s: Optional pause in seconds after recording a caption so viewers can read it (action='caption').
        auto_record_actions: Auto-capture step PNGs on every click/type/drag (default True; set False when using curated action='step' milestones).
        build_docx: Auto-generate illustrated Word manual (`manual.docx`) on action='stop' (default True).
        mux_audio: Auto-mix recorded MiMo TTS narrations into `demo_narrated.mp4` on action='stop' (default True).
        burn_subtitles: Auto-burn crisp Chinese ASS subtitles into `demo_narrated.mp4` (with TTS) or `demo_subtitled.mp4` (without TTS) on action='stop' (default True).
    """
    try:
        act = action.lower().strip()
        if act == "start":
            if not output_dir:
                raise ValueError("action='start' requires output_dir.")
            msg = _engine.demo_start(
                output_dir=output_dir,
                title=title,
                humanize=humanize,
                step_pause_ms=step_pause_ms,
                burn_caption=burn_caption,
                record_video=record_video,
                capture_scope=capture_scope,
                fps=fps,
                tts_voice=tts_voice,
                tts_voice_ref=tts_voice_ref,
                auto_record_actions=auto_record_actions,
            )
            return [TextContent(type="text", text=msg)]
        if act == "step":
            if not description.strip():
                raise ValueError("action='step' requires description.")
            msg = _engine.demo_capture_step(description=description, region=region)
            return [TextContent(type="text", text=msg)]
        if act == "caption":
            if not description.strip():
                raise ValueError("action='caption' requires description (subtitle text).")
            msg = _engine.demo_caption(text=description, duration_s=duration_s, hold_s=hold_s)
            return [TextContent(type="text", text=msg)]
        if act == "narrate":
            if not description.strip():
                raise ValueError("action='narrate' requires description (spoken text).")
            msg = _engine.demo_narrate(text=description, wait=wait)
            return [TextContent(type="text", text=msg)]
        if act == "stop":
            info = _engine.demo_stop(
                build_docx=build_docx,
                mux_audio=mux_audio,
                burn_subtitles=burn_subtitles,
            )
            return [TextContent(type="text", text=json.dumps(info, ensure_ascii=False, indent=2))]
        if act == "status":
            return [TextContent(type="text", text=json.dumps(_engine.demo_status(), ensure_ascii=False, indent=2))]
        raise ValueError(f"Unknown demo action: {action!r} (expected start|step|caption|narrate|stop|status)")
    except Exception as exc:
        return _err(exc)


async def _run_legacy_stdio() -> None:
    """MCP 1.x waits for active requests on EOF; signal the worker first."""
    import anyio
    from anyio.abc import ObjectReceiveStream
    from mcp.server.stdio import stdio_server

    async with stdio_server() as (read_stream, write_stream):
        class CancelOnEOF(ObjectReceiveStream):
            async def receive(self):
                try:
                    return await read_stream.receive()
                except anyio.EndOfStream:
                    _dispatcher.cancel_all()
                    scope.cancel()  # Do not send late results to a closed session.
                    raise

            async def aclose(self):
                _dispatcher.cancel_all()
                await read_stream.aclose()

        # Same low-level entry point as FastMCP.run_stdio_async, with EOF relay.
        with anyio.CancelScope() as scope:
            await mcp._mcp_server.run(
                CancelOnEOF(), write_stream, mcp._mcp_server.create_initialization_options()
            )


def main() -> None:
    try:
        if _MCP_V1:
            import anyio
            anyio.run(_run_legacy_stdio)
        else:
            mcp.run(transport="stdio")
    finally:
        # Wait for cancelled work to unwind before resetting shared state.
        _dispatcher.close()
        if sys.platform == "win32":
            _runtime.reset()


if __name__ == "__main__":
    main()
