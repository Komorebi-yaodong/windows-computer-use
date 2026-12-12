"""Stateful DesktopEngine uniting Win32 windows, Fast UIA, Vision/SoM, Input, and Context Protection."""

from __future__ import annotations

from pathlib import Path
import tempfile
import time
from typing import Any

from PIL import Image

from . import input_driver, ocr_engine, uia_scanner, vision, win32_api
from .demo_recorder import DemoRecorder
from .models import IconMatch, Observation, Rect, TextMatch, UIElement, WindowInfo


class DesktopEngine:
    """High-level Windows Desktop Computer Use engine."""

    def __init__(
        self,
        artifact_dir: str | Path | None = None,
        max_saved_shots: int = 30,
    ) -> None:
        win32_api.enable_dpi_awareness()
        self.artifact_dir = (
            Path(artifact_dir)
            if artifact_dir
            else Path(tempfile.gettempdir()) / "win_cu_shots"
        )
        self.artifact_dir.mkdir(parents=True, exist_ok=True)
        self.max_saved_shots = max_saved_shots

        self.last_observation: Observation | None = None
        self._last_raw_image: Image.Image | None = None
        self._last_elements_sig: dict[str, str] = {}
        self.target_hwnd: int | None = None
        self._last_target_window: WindowInfo | None = None
        self._last_scope: str = "window"
        self.allowed_processes: set[str] = set()  # Empty means unrestricted
        self._shot_counter = 0
        self.adaptive_uia: bool = True
        self._uia_zero_streaks: dict[tuple[int, str], int] = {}
        self._adaptive_skip_uia: set[tuple[int, str]] = set()
        self._last_uia_skip_reason: str = ""
        self.demo = DemoRecorder()

    def reset_adaptive_cache(self) -> None:
        """Clear learned zero-UIA window heuristics (e.g. on desktop_reset)."""
        self._uia_zero_streaks.clear()
        self._adaptive_skip_uia.clear()
        self._last_uia_skip_reason = ""

    def _filter_uia_targets(
        self,
        win: WindowInfo | None,
        scan_targets: list[tuple[int, bool]],
        force_uia: bool = False,
    ) -> list[tuple[int, bool]]:
        """Drop fragile Qt5/GPU HWNDs (0 COM probes) and learned zero-UIA HWNDs while keeping native popups."""
        self._last_uia_skip_reason = ""
        if not self.adaptive_uia or force_uia or win is None:
            return scan_targets

        main_cls = win.class_name
        main_key = (win.pid, main_cls)
        main_learned_skip = main_key in self._adaptive_skip_uia
        filtered: list[tuple[int, bool]] = []
        skip_reasons: list[str] = []

        for h, is_pop in scan_targets:
            if not is_pop and h == win.hwnd and main_learned_skip:
                skip_reasons.append(f"learned-zero-uia:{main_cls}")
                continue

            cls_hint = main_cls if h == win.hwnd else None
            fragile, reason = win32_api.is_fragile_uia_window(
                h,
                class_name=cls_hint,
                parent_class=(main_cls if is_pop else None),
            )
            if fragile:
                skip_reasons.append(reason)
                if h == win.hwnd:
                    self._adaptive_skip_uia.add(main_key)
                continue

            filtered.append((h, is_pop))

        if skip_reasons:
            self._last_uia_skip_reason = ", ".join(dict.fromkeys(skip_reasons))
        return filtered

    def _record_uia_probe(
        self,
        win: WindowInfo | None,
        is_zoomed: bool,
        popup_count: int,
        element_count: int,
    ) -> None:
        """Learn per-(pid, class_name) whether a custom-rendered window exposes zero UIA elements."""
        if not self.adaptive_uia or win is None or is_zoomed or popup_count > 0:
            return
        if win.class_name in ("Progman", "WorkerW", "#32770"):
            return
        key = (win.pid, win.class_name)
        if element_count > 0:
            self._uia_zero_streaks.pop(key, None)
            self._adaptive_skip_uia.discard(key)
        else:
            streak = self._uia_zero_streaks.get(key, 0) + 1
            self._uia_zero_streaks[key] = streak
            if streak >= 2:
                self._adaptive_skip_uia.add(key)

    # ------------------------------------------------------------------
    # Window Discovery & Focus
    # ------------------------------------------------------------------
    def list_windows(
        self,
        process_filter: str | None = None,
        title_filter: str | None = None,
    ) -> list[WindowInfo]:
        return win32_api.list_windows(
            process_filter=process_filter, title_filter=title_filter
        )

    def resolve_window(
        self,
        hwnd: int | None = None,
        title_contains: str | None = None,
        process_name: str | None = None,
    ) -> WindowInfo | None:
        if hwnd:
            return win32_api.get_window_info(hwnd)
        if title_contains or process_name:
            matches = win32_api.list_windows(
                process_filter=process_name, title_filter=title_contains
            )
            if matches:
                # Prefer non-minimized foreground or largest matching window
                matches.sort(
                    key=lambda w: (
                        0 if w.is_foreground else 1,
                        0 if not w.is_minimized else 1,
                        -w.rect.area,
                    )
                )
                return matches[0]
            return None
        if self.target_hwnd:
            info = win32_api.get_window_info(self.target_hwnd)
            if info and not info.is_minimized:
                return info
        return win32_api.get_foreground_window_info()

    def manage_window(
        self,
        action: str = "focus",
        hwnd: int | None = None,
        title_contains: str | None = None,
        process_name: str | None = None,
        x: int | None = None,
        y: int | None = None,
        width: int | None = None,
        height: int | None = None,
        strict: bool = False,
    ) -> tuple[bool, WindowInfo | None, str]:
        win = self.resolve_window(
            hwnd=hwnd, title_contains=title_contains, process_name=process_name
        )
        if not win:
            if strict:
                raise LookupError(
                    f"No matching window found (hwnd={hwnd}, title={title_contains!r}, process={process_name!r})."
                )
            return False, None, "No matching window found."

        act = action.lower().strip()
        if act == "close":
            closed = self.close_window(hwnd=win.hwnd)
            return closed, win, f"Window action 'close' ({'closed' if closed else 'still open'}) -> {win.compact_line()}"

        if act == "move_resize":
            if None in (x, y, width, height):
                return False, win, "move_resize requires x, y, width, height."
            ok = win32_api.move_resize_window(win.hwnd, int(x), int(y), int(width), int(height))
            win32_api.focus_window(win.hwnd, "focus")
        else:
            ok = win32_api.focus_window(win.hwnd, act)

        if act != "minimize":
            time.sleep(0.08 if ok else 0.12)
        refreshed = win32_api.get_window_info(win.hwnd) or win

        fg_warn = ""
        desync_warn = ""
        if act in ("focus", "maximize", "restore", "move_resize"):
            fg_hwnd = win32_api.get_foreground_hwnd()
            is_really_fg = fg_hwnd == refreshed.hwnd
            refreshed.is_foreground = is_really_fg
            if is_really_fg:
                refreshed.covered_by_hwnd = 0
                refreshed.covered_by_title = ""
                ok = True
            else:
                ok = False
                refreshed.covered_by_hwnd = fg_hwnd
                refreshed.covered_by_title = (
                    win32_api.get_window_title(fg_hwnd) if fg_hwnd else ""
                )
                fg_warn = (
                    f" WARNING: target window did not reach foreground; "
                    f"covered by hwnd={refreshed.covered_by_hwnd} ({refreshed.covered_by_title!r})."
                )

            # Guard against dual-layer D3D/Qt5 offscreen render-child desync (frozen DWM ghost shell)
            desync_children = win32_api.find_offscreen_render_children(refreshed.hwnd)
            if desync_children:
                parts = []
                for ch in desync_children[:3]:
                    ch_r: Rect = ch["rect"]  # type: ignore[assignment]
                    parts.append(
                        f"{ch.get('class_name') or 'child'}@({ch_r.left},{ch_r.top},{ch_r.right},{ch_r.bottom})"
                    )
                refreshed.render_desync_detected = True
                refreshed.render_desync_detail = "; ".join(parts)
                ok = False
                desync_warn = (
                    f" WARNING: RENDER_DESYNC — parent window is on-screen but visible child render layer(s) "
                    f"[{refreshed.render_desync_detail}] remain parked offscreen (< -10000). "
                    f"Do NOT click the frozen DWM frame; wake this app via its taskbar/tray icon or global hotkey."
                )

            self.target_hwnd = refreshed.hwnd
            self._last_target_window = refreshed
            if strict and not is_really_fg:
                raise RuntimeError(
                    f"Focus failed (strict=True): target hwnd={refreshed.hwnd} ({refreshed.title!r}) "
                    f"is covered by foreground hwnd={refreshed.covered_by_hwnd} ({refreshed.covered_by_title!r})."
                )
            if strict and refreshed.render_desync_detected:
                raise RuntimeError(
                    f"Focus aborted (strict=True, RENDER_DESYNC): target hwnd={refreshed.hwnd} ({refreshed.title!r}) "
                    f"has visible child render layer(s) stuck offscreen [{refreshed.render_desync_detail}]. "
                    f"Wake the app via its taskbar/tray icon or hotkey instead of raw Win32 restore."
                )

        warn = (
            " WARNING: target process is elevated (Administrator); Windows UIPI blocks input from non-elevated agents."
            if refreshed.uipi_blocked
            else ""
        )
        return ok, refreshed, f"Window action '{act}' -> {refreshed.compact_line()}{fg_warn}{desync_warn}{warn}"

    def close_window(
        self,
        title_contains: str | None = None,
        process_name: str | None = None,
        hwnd: int | None = None,
        timeout_s: float = 3.0,
    ) -> bool:
        """Safely close a window via WM_CLOSE and poll IsWindow until dismissed or timed out."""
        win = self.resolve_window(
            hwnd=hwnd, title_contains=title_contains, process_name=process_name
        )
        if not win:
            return False
        closed = win32_api.close_window(win.hwnd, timeout_s=timeout_s)
        if closed and self.target_hwnd == win.hwnd:
            self.target_hwnd = None
            self._last_target_window = None
        return closed

    def handle_modal(
        self,
        buttons: tuple[str, ...] | list[str] = ("确认", "确定", "OK", "是", "继续"),
        process_name: str | None = None,
        title_contains: str | None = None,
        hwnd: int | None = None,
        timeout_s: float = 0.5,
        wait_appear: bool = False,
        fuzzy: bool = True,
    ) -> str | None:
        """Zero-cost Win32 modal detector + button clicker (0 OCR / 0 screenshot when no modal exists)."""
        input_driver.check_safety_guard()
        target_hwnd: int | None = None
        target_pid: int | None = None

        if hwnd is not None:
            target_hwnd = int(hwnd)
            if win32_api.is_window(target_hwnd):
                target_pid = win32_api.get_window_pid(target_hwnd)
        elif process_name or title_contains:
            win = self.resolve_window(title_contains=title_contains, process_name=process_name)
            if win is not None:
                target_hwnd = win.hwnd
                target_pid = win.pid
        elif self.target_hwnd and win32_api.is_window(self.target_hwnd):
            target_hwnd = self.target_hwnd
            if self._last_target_window and self._last_target_window.hwnd == target_hwnd:
                target_pid = self._last_target_window.pid
            else:
                target_pid = win32_api.get_window_pid(target_hwnd)
        else:
            fg_h = win32_api.get_foreground_hwnd()
            if fg_h:
                target_hwnd = fg_h
                target_pid = win32_api.get_window_pid(fg_h)

        popups = win32_api.find_modal_popups(target_hwnd=target_hwnd, pid=target_pid)
        if not popups and wait_appear and timeout_s > 0:
            deadline = time.perf_counter() + float(timeout_s)
            while not popups and time.perf_counter() < deadline:
                input_driver.check_safety_guard()
                time.sleep(0.05)
                popups = win32_api.find_modal_popups(target_hwnd=target_hwnd, pid=target_pid)

        if not popups:
            return None

        btn_list = [str(b).strip() for b in buttons if str(b).strip()]
        if not btn_list:
            return None
        query = "|".join(btn_list)
        btn_norms = [(idx, lbl, ocr_engine._normalize_for_match(lbl)) for idx, lbl in enumerate(btn_list)]

        def _match_priority(m: TextMatch) -> tuple[int, str]:
            t_norm = ocr_engine._normalize_for_match(m.text)
            # 1. Exact normalized match
            for idx, lbl, l_norm in btn_norms:
                if t_norm == l_norm:
                    return idx, lbl
            # 2. Substring match
            for idx, lbl, l_norm in btn_norms:
                if l_norm and (l_norm in t_norm or t_norm in l_norm):
                    return idx, lbl
            return len(btn_list), m.text

        for modal in popups:
            self._check_allowlist(modal)
            if modal.uipi_blocked:
                raise PermissionError(
                    f"Modal window '{modal.title}' ({modal.process_name}) is elevated; Windows UIPI blocks input."
                )
            matches, _rect, _stats = self.find_text(
                query=query,
                scope="window",
                hwnd=modal.hwnd,
                include_uia=True,
                include_ocr=True,
                fuzzy=fuzzy,
            )
            if not matches:
                continue

            ranked = [
                (_match_priority(m)[0], -m.score, 0 if m.source == "UIA" else 1, _match_priority(m)[1], m)
                for m in matches
            ]
            ranked.sort(key=lambda item: (item[0], item[1], item[2]))
            _prio, _neg_score, _src_rank, matched_label, chosen = ranked[0]
            px, py = chosen.screen_center
            humanize = self.demo.active and self.demo.humanize
            input_driver.click_at(px, py, button="left", clicks=1, humanize=humanize)

            # Wait briefly for modal dismissal so subsequent clicks never race
            dismiss_deadline = time.perf_counter() + max(0.15, float(timeout_s))
            while time.perf_counter() < dismiss_deadline:
                if not win32_api.is_window(modal.hwnd):
                    break
                time.sleep(0.03)
            return matched_label

        return None

    def _check_allowlist(self, win: WindowInfo | None) -> None:
        if not self.allowed_processes or win is None:
            return
        if win.process_name.lower() not in self.allowed_processes:
            raise PermissionError(
                f"Process '{win.process_name}' is not in allowed_processes={sorted(self.allowed_processes)}."
            )

    def _cleanup_old_shots(self) -> None:
        files = sorted(
            self.artifact_dir.glob("obs_*.*"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old in files[self.max_saved_shots :]:
            try:
                old.unlink(missing_ok=True)
            except Exception:
                pass

    def _resolve_capture_context(
        self,
        scope: str = "window",
        hwnd: int | None = None,
        title_contains: str | None = None,
        process_name: str | None = None,
        monitor_index: int = 0,
        region: list[float] | None = None,
        focus_first: bool = False,
    ) -> tuple[WindowInfo | None, Rect, Rect, bool, list[tuple[int, bool]], int]:
        """Resolve (target_window, base_rect, screen_clamped_capture_rect, is_zoomed, scan_targets, popup_count)."""
        win: WindowInfo | None = None
        if scope == "window":
            win = self.resolve_window(
                hwnd=hwnd, title_contains=title_contains, process_name=process_name
            )
            if win and focus_first:
                win32_api.focus_window(win.hwnd, "focus")
                time.sleep(0.15)
                win = win32_api.get_window_info(win.hwnd) or win
            if win:
                self.target_hwnd = win.hwnd
                self._last_target_window = win

        vs = win32_api.get_virtual_screen_rect()

        # Determine base capture rectangle and clamp to physical virtual screen BEFORE ROI math
        if scope == "window" and win and not win.is_minimized and win.rect.is_valid:
            base_rect = win.rect.clip(vs)
            if not base_rect.is_valid:
                base_rect = win32_api.get_primary_monitor_rect()
        elif scope == "monitor":
            mons = win32_api.list_monitors()
            base_rect = (
                mons[monitor_index].rect
                if 0 <= monitor_index < len(mons)
                else win32_api.get_primary_monitor_rect()
            )
        else:
            base_rect = win32_api.get_primary_monitor_rect()

        is_zoomed = False
        if region and len(region) == 4:
            capture_rect = base_rect.normalized_to_subrect(
                region[0], region[1], region[2], region[3]
            ).clip(vs)
            if not capture_rect.is_valid:
                capture_rect = base_rect
            is_zoomed = True
        else:
            capture_rect = base_rect

        # Discover same-PID interactive popups/menus/dialogs (strictly ignore hover tooltips!)
        scan_targets: list[tuple[int, bool]] = []
        popup_count = 0
        if scope in ("screen", "monitor"):
            desk_lv = win32_api.find_desktop_icon_hwnd()
            if desk_lv:
                scan_targets.append((desk_lv, False))
            fg = win32_api.get_foreground_window_info()
            if fg and fg.class_name not in ("Progman", "WorkerW"):
                win = fg
                scan_targets.insert(0, (fg.hwnd, False))
        elif win is not None:
            if win.class_name in ("Progman", "WorkerW"):
                desk_lv = win32_api.find_desktop_icon_hwnd()
                if desk_lv:
                    scan_targets.append((desk_lv, False))
            else:
                pid_wins = win32_api.list_pid_windows(win.pid)
                for pw in pid_wins:
                    is_popup = pw.hwnd != win.hwnd
                    if is_popup:
                        # Non-interactive hover tooltips MUST NOT expand capture_rect or shift coords!
                        if pw.is_tooltip:
                            continue
                        popup_count += 1
                        if (
                            not is_zoomed
                            and pw.rect.intersects(capture_rect)
                            and pw.rect.area < base_rect.area * 0.95
                        ):
                            pw_clipped = pw.rect.clip(vs)
                            if pw_clipped.is_valid:
                                capture_rect = Rect(
                                    min(capture_rect.left, pw_clipped.left),
                                    min(capture_rect.top, pw_clipped.top),
                                    max(capture_rect.right, pw_clipped.right),
                                    max(capture_rect.bottom, pw_clipped.bottom),
                                )
                    scan_targets.append((pw.hwnd, is_popup))
                if not scan_targets:
                    scan_targets.append((win.hwnd, False))
        else:
            desk_lv = win32_api.find_desktop_icon_hwnd()
            if desk_lv:
                scan_targets.append((desk_lv, False))

        # Final physical screen clamp guarantees capture_rect.size == raw_img.size (zero coordinate drift)
        clamped = capture_rect.clip(vs)
        if clamped.is_valid:
            capture_rect = clamped
        return win, base_rect, capture_rect, is_zoomed, scan_targets, popup_count

    def _resolve_capture_context_fast(
        self,
        scope: str = "window",
        hwnd: int | None = None,
        title_contains: str | None = None,
        process_name: str | None = None,
        monitor_index: int = 0,
        region: list[float] | None = None,
    ) -> tuple[WindowInfo | None, Rect, Rect, bool]:
        """Ultra-fast (< 1ms) capture context avoiding EnumWindows / list_pid_windows."""
        win: WindowInfo | None = None
        if scope == "window":
            if hwnd is None and not title_contains and not process_name and self.target_hwnd:
                cached = self._last_target_window
                if (
                    cached is not None
                    and cached.hwnd == self.target_hwnd
                    and win32_api.is_window(self.target_hwnd)
                    and not win32_api.user32.IsIconic(self.target_hwnd)
                ):
                    rect = win32_api.get_window_rect(self.target_hwnd)
                    fg_h = win32_api.get_foreground_hwnd()
                    win = WindowInfo(
                        hwnd=cached.hwnd,
                        pid=cached.pid,
                        process_name=cached.process_name,
                        title=cached.title,
                        class_name=cached.class_name,
                        rect=rect,
                        is_minimized=False,
                        is_maximized=cached.is_maximized,
                        is_foreground=(cached.hwnd == fg_h),
                        is_elevated=cached.is_elevated,
                        uipi_blocked=cached.uipi_blocked,
                    )
                else:
                    win = self.resolve_window()
                    if win is not None:
                        self.target_hwnd = win.hwnd
                        self._last_target_window = win
            else:
                if (
                    hwnd is not None
                    and self._last_target_window is not None
                    and self._last_target_window.hwnd == hwnd
                    and win32_api.is_window(hwnd)
                    and not win32_api.user32.IsIconic(hwnd)
                ):
                    cached = self._last_target_window
                    rect = win32_api.get_window_rect(hwnd)
                    fg_h = win32_api.get_foreground_hwnd()
                    win = WindowInfo(
                        hwnd=cached.hwnd,
                        pid=cached.pid,
                        process_name=cached.process_name,
                        title=cached.title,
                        class_name=cached.class_name,
                        rect=rect,
                        is_minimized=False,
                        is_maximized=cached.is_maximized,
                        is_foreground=(cached.hwnd == fg_h),
                        is_elevated=cached.is_elevated,
                        uipi_blocked=cached.uipi_blocked,
                    )
                else:
                    win = self.resolve_window(
                        hwnd=hwnd, title_contains=title_contains, process_name=process_name
                    )
                    if win is not None:
                        self.target_hwnd = win.hwnd
                        self._last_target_window = win

        vs = win32_api.get_virtual_screen_rect()
        if scope == "window" and win and not win.is_minimized and win.rect.is_valid:
            base_rect = win.rect.clip(vs)
            if not base_rect.is_valid:
                base_rect = win32_api.get_primary_monitor_rect()
        elif scope == "monitor":
            mons = win32_api.list_monitors()
            base_rect = (
                mons[monitor_index].rect
                if 0 <= monitor_index < len(mons)
                else win32_api.get_primary_monitor_rect()
            )
        else:
            base_rect = win32_api.get_primary_monitor_rect()

        is_zoomed = False
        if region and len(region) == 4:
            capture_rect = base_rect.normalized_to_subrect(
                region[0], region[1], region[2], region[3]
            ).clip(vs)
            if not capture_rect.is_valid:
                capture_rect = base_rect
            is_zoomed = True
        else:
            capture_rect = base_rect

        clamped = capture_rect.clip(vs)
        if clamped.is_valid:
            capture_rect = clamped
        return win, base_rect, capture_rect, is_zoomed

    def ensure_observation_bytes(self, obs: Observation) -> bytes | None:
        """Lazily encode a fast-path Observation into JPEG/PNG bytes only when sent to an LLM."""
        if obs.unchanged or obs.annotated_image_bytes is not None:
            return obs.annotated_image_bytes
        raw_img = obs._raw_image
        if raw_img is None:
            return None
        img = raw_img
        max_dim = obs._lazy_max_dim
        if max_dim > 0 and max(img.width, img.height) > max_dim:
            scale = max_dim / float(max(img.width, img.height))
            img = img.resize(
                (max(1, int(round(img.width * scale))), max(1, int(round(img.height * scale)))),
                Image.Resampling.LANCZOS,
            )
        img_bytes, img_fmt = vision.encode_image(
            img.convert("RGB"),
            fmt=("png" if obs._lazy_lossless else "jpeg"),
            quality=82,
        )
        obs.annotated_image_bytes = img_bytes
        obs.image_width = img.width
        obs.image_height = img.height
        obs.image_format = img_fmt
        if not obs.annotated_image_path:
            self._shot_counter += 1
            ext = "png" if img_fmt == "png" else "jpg"
            shot_path = self.artifact_dir / f"obs_{int(time.time())}_{self._shot_counter:04d}.{ext}"
            shot_path.write_bytes(img_bytes)
            self._cleanup_old_shots()
            obs.annotated_image_path = str(shot_path)
        return img_bytes

    # ------------------------------------------------------------------
    # Observation (PID-aware UIA + WinRT OCR + SoM + Zoom + Frame Diff)
    # ------------------------------------------------------------------
    def observe(
        self,
        scope: str = "window",  # "window" | "screen" | "monitor"
        hwnd: int | None = None,
        title_contains: str | None = None,
        process_name: str | None = None,
        monitor_index: int = 0,
        region: list[float] | None = None,  # [x1, y1, x2, y2] in 0..1000 relative to base capture
        focus_first: bool = False,
        include_uia: bool = True,
        include_ocr: str | bool = "auto",  # "auto" | "never" | True | False
        draw_som: bool = True,
        draw_grid: bool = False,
        max_elements: int = 100,
        max_dim: int = 1280,
        lossless: bool = False,
        skip_if_unchanged: bool = False,
        unchanged_threshold: float = 0.25,
        save_clean_to: str | None = None,
    ) -> Observation:
        ocr_mode = (
            include_ocr.lower().strip()
            if isinstance(include_ocr, str)
            else ("true" if include_ocr else "false")
        )
        fast_path = (
            not include_uia
            and ocr_mode in ("false", "off", "never", "no", "0")
            and not draw_grid
            and not focus_first
        )

        if fast_path:
            win, base_rect, capture_rect, is_zoomed = self._resolve_capture_context_fast(
                scope=scope,
                hwnd=hwnd,
                title_contains=title_contains,
                process_name=process_name,
                monitor_index=monitor_index,
                region=region,
            )
            self._last_scope = scope
            raw_img = vision.capture_rect_image(capture_rect)

            clean_note = ""
            saved_path = ""
            if save_clean_to:
                out_path = vision.save_image_fast(raw_img, save_clean_to)
                saved_path = str(out_path)
                clean_note = f"Clean screenshot saved: {out_path}"

            diff_pct: float | None = None
            if (
                skip_if_unchanged
                and self._last_raw_image is not None
                and self.last_observation is not None
                and self.last_observation.capture_rect == capture_rect
            ):
                diff_pct = vision.compute_image_diff(self._last_raw_image, raw_img)
                if diff_pct <= unchanged_threshold:
                    return Observation(
                        timestamp=time.time(),
                        capture_rect=capture_rect,
                        image_width=self.last_observation.image_width,
                        image_height=self.last_observation.image_height,
                        annotated_image_path=saved_path or self.last_observation.annotated_image_path,
                        annotated_image_bytes=None,
                        image_format=self.last_observation.image_format,
                        target_window=win,
                        base_rect=base_rect,
                        elements=[],
                        ocr_lines=[],
                        popup_count=0,
                        uia_scan_ms=0,
                        ocr_scan_ms=0,
                        diff_percent=diff_pct,
                        unchanged=True,
                        is_zoomed=is_zoomed,
                        note=f"Screen unchanged (diff={diff_pct}%). Reusing previous observation.",
                    )

            lazy_lossless = lossless or is_zoomed
            lazy_max_dim = max(max_dim, 1600) if is_zoomed else max_dim
            obs = Observation(
                timestamp=time.time(),
                capture_rect=capture_rect,
                image_width=raw_img.width,
                image_height=raw_img.height,
                annotated_image_path=saved_path,
                annotated_image_bytes=None,
                image_format=("png" if lazy_lossless else "jpeg"),
                target_window=win,
                base_rect=base_rect,
                elements=[],
                ocr_lines=[],
                popup_count=0,
                uia_scan_ms=0,
                ocr_scan_ms=0,
                diff_percent=diff_pct,
                unchanged=False,
                is_zoomed=is_zoomed,
                note=clean_note,
                _raw_image=raw_img,
                _lazy_max_dim=lazy_max_dim,
                _lazy_lossless=lazy_lossless,
            )
            self.last_observation = obs
            self._last_raw_image = raw_img
            return obs

        win, base_rect, capture_rect, is_zoomed, scan_targets, popup_count = self._resolve_capture_context(
            scope=scope,
            hwnd=hwnd,
            title_contains=title_contains,
            process_name=process_name,
            monitor_index=monitor_index,
            region=region,
            focus_first=focus_first,
        )
        self._last_scope = scope

        if is_zoomed:
            if not lossless:
                lossless = True
            max_dim = max(max_dim, 1600)

        # Capture raw screenshot
        raw_img = vision.capture_rect_image(capture_rect)

        # Optional clean full-resolution screenshot export (e.g., for documentation/Word tutorials)
        clean_note = ""
        if save_clean_to:
            out_path = vision.save_image_fast(raw_img, save_clean_to)
            clean_note = f"Clean screenshot saved: {out_path}"

        # Compute frame diff against previous raw screenshot of same size/rect
        diff_pct = None
        unchanged = False
        if (
            self._last_raw_image is not None
            and self.last_observation is not None
            and self.last_observation.capture_rect == capture_rect
        ):
            diff_pct = vision.compute_image_diff(self._last_raw_image, raw_img)
            if skip_if_unchanged and diff_pct <= unchanged_threshold:
                unchanged = True

        if unchanged and self.last_observation is not None:
            # Reuse cached elements and avoid sending a duplicate image into context!
            return Observation(
                timestamp=time.time(),
                capture_rect=capture_rect,
                image_width=self.last_observation.image_width,
                image_height=self.last_observation.image_height,
                annotated_image_path=self.last_observation.annotated_image_path,
                annotated_image_bytes=None,
                image_format=self.last_observation.image_format,
                target_window=win,
                base_rect=base_rect,
                elements=self.last_observation.elements,
                ocr_lines=self.last_observation.ocr_lines,
                popup_count=popup_count,
                uia_scan_ms=0,
                ocr_scan_ms=0,
                diff_percent=diff_pct,
                unchanged=True,
                is_zoomed=is_zoomed,
                note=f"Screen unchanged (diff={diff_pct}%). Reusing previous observation.",
            )

        # Scan UIA elements (skips fragile Qt5/GPU shells with 0 COM probes and learned zero-UIA windows)
        elements: list[UIElement] = []
        uia_ms = 0
        uia_skip_note = ""
        if include_uia and scan_targets:
            effective_targets = self._filter_uia_targets(win, scan_targets)
            if self._last_uia_skip_reason:
                uia_skip_note = (
                    f"UIA auto-downgraded ({self._last_uia_skip_reason}); "
                    f"use WinRT OCR (click_text/find_text) or click_px/click_icon."
                )
            if effective_targets:
                elements, uia_ms = uia_scanner.scan_hwnds(
                    effective_targets,
                    capture_rect=capture_rect,
                    max_elements=max_elements,
                    timeout_ms=(450 if is_zoomed else 750),
                    seed_from_region=is_zoomed,
                )
                self._record_uia_probe(win, is_zoomed, popup_count, len(elements))

        # Optional / Auto WinRT OCR (triggers automatically on zoomed ROIs with sparse UIA!)
        should_ocr = (
            ocr_mode in ("true", "on", "always", "yes", "1")
            or (ocr_mode == "auto" and is_zoomed and len(elements) < 8)
        )
        ocr_lines: list[Any] = []
        ocr_ms = 0
        if should_ocr and ocr_engine.is_available():
            try:
                ocr_lines, ocr_ms = ocr_engine.recognize_image(raw_img, capture_rect)
            except Exception:
                ocr_lines, ocr_ms = [], 0

        # Annotate & encode
        annotated = vision.annotate_image(
            raw_img=raw_img,
            capture_rect=capture_rect,
            elements=elements,
            max_dim=max_dim,
            draw_som=(draw_som and bool(elements)),
            draw_grid=(draw_grid or (is_zoomed and len(elements) < 8)),
        )
        img_bytes, img_fmt = vision.encode_image(
            annotated, fmt=("png" if lossless else "jpeg"), quality=82
        )

        self._shot_counter += 1
        ext = "png" if img_fmt == "png" else "jpg"
        shot_path = self.artifact_dir / f"obs_{int(time.time())}_{self._shot_counter:04d}.{ext}"
        shot_path.write_bytes(img_bytes)
        self._cleanup_old_shots()

        combined_note = " | ".join(p for p in (clean_note, uia_skip_note) if p)

        obs = Observation(
            timestamp=time.time(),
            capture_rect=capture_rect,
            image_width=annotated.width,
            image_height=annotated.height,
            annotated_image_path=str(shot_path),
            annotated_image_bytes=img_bytes,
            image_format=img_fmt,
            target_window=win,
            base_rect=base_rect,
            elements=elements,
            ocr_lines=ocr_lines,
            popup_count=popup_count,
            uia_scan_ms=uia_ms,
            ocr_scan_ms=ocr_ms,
            diff_percent=diff_pct,
            unchanged=False,
            is_zoomed=is_zoomed,
            note=combined_note,
        )
        self.last_observation = obs
        self._last_raw_image = raw_img
        return obs

    def format_observation_text(
        self,
        obs: Observation,
        uia_diff_only: bool = False,
    ) -> str:
        lines: list[str] = []
        if obs.target_window:
            lines.append(f"Window: {obs.target_window.compact_line()}")
            if obs.target_window.uipi_blocked:
                lines.append(
                    "WARNING: Target window runs as Administrator (UIPI active) — clicks/keys from non-elevated process will be blocked."
                )
        lines.append(
            f"Capture: {obs.capture_rect.width}x{obs.capture_rect.height}@{obs.capture_rect.left},{obs.capture_rect.top} "
            f"-> image {obs.image_width}x{obs.image_height} ({obs.image_format})"
            + (" [ZOOMED_ROI]" if obs.is_zoomed else "")
            + (f" popups={obs.popup_count}" if obs.popup_count else "")
            + (f" diff={obs.diff_percent}%" if obs.diff_percent is not None else "")
            + f" uia={len(obs.elements)} ({obs.uia_scan_ms}ms)"
            + (f" ocr={len(obs.ocr_lines)} ({obs.ocr_scan_ms}ms)" if obs.ocr_lines or obs.ocr_scan_ms else "")
        )
        if obs.annotated_image_path:
            lines.append(f"Saved: {obs.annotated_image_path}")
        if obs.note:
            lines.append(obs.note)

        if obs.unchanged:
            return "\n".join(lines)

        current_sig = {
            f"{e.short_type}|{e.name}|{e.automation_id}|{e.norm_center}": e.compact_line()
            for e in obs.elements
        }

        if obs.elements:
            if uia_diff_only and self._last_elements_sig:
                added = [
                    line
                    for key, line in current_sig.items()
                    if key not in self._last_elements_sig
                ]
                removed_count = sum(
                    1 for key in self._last_elements_sig if key not in current_sig
                )
                lines.append(
                    f"Elements diff (+{len(added)} / -{removed_count}, total={len(obs.elements)}):"
                )
                lines.extend(added[:60] if added else ["(no element changes)"])
            else:
                lines.append("Elements (0..1000 normalized center; click by [id] or (x,y)):")
                for e in obs.elements:
                    lines.append(e.compact_line())
        elif not obs.ocr_lines:
            lines.append(
                "Elements: (none via UIA — likely GPU/custom canvas; use normalized 0..1000 x,y coordinates)"
            )

        if obs.ocr_lines:
            lines.append("OCR text (0..1000 normalized center; click by (x,y) or desktop_click_text):")
            for ol in obs.ocr_lines[:45]:
                lines.append("  " + ol.compact_line())
            if len(obs.ocr_lines) > 45:
                lines.append(f"  ... (+{len(obs.ocr_lines) - 45} more lines; use desktop_find_text or narrow region)")

        self._last_elements_sig = current_sig
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Target Resolution (Element ID or Normalized 0..1000 Coords)
    # ------------------------------------------------------------------
    def _ensure_capture_rect(self) -> Rect:
        if self.last_observation is not None:
            return self.last_observation.capture_rect
        fg = win32_api.get_foreground_window_info()
        if fg and not fg.is_minimized and fg.rect.is_valid:
            return fg.rect
        return win32_api.get_primary_monitor_rect()

    def _resolve_window_rect(self) -> Rect:
        """Return the active target window's clean base rect (unaffected by tooltips or ROI zoom)."""
        vs = win32_api.get_virtual_screen_rect()
        win = self.resolve_window()
        if win and not win.is_minimized and win.rect.is_valid:
            clipped = win.rect.clip(vs)
            if clipped.is_valid:
                return clipped
        if self.last_observation is not None and self.last_observation.base_rect is not None:
            return self.last_observation.base_rect
        return win32_api.get_primary_monitor_rect()

    def _resolve_region_rect(
        self,
        region: list[float] | tuple[float, ...] | None,
        space: str = "window",
    ) -> tuple[Rect, Rect]:
        """Resolve `(base_rect, target_rect)` in physical screen pixels for region waits and icon matching."""
        vs = win32_api.get_virtual_screen_rect()
        sp = (space or "window").lower().strip()
        if sp in ("px", "pixel", "pixels"):
            base_rect = self._resolve_window_rect()
            if region is None:
                return base_rect, base_rect
            if len(region) != 4:
                raise ValueError(f"region must have 4 elements [x1, y1, x2, y2], got {region!r}")
            x1, y1, x2, y2 = (int(round(float(v))) for v in region)
            target = Rect(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)).clip(vs)
            if not target.is_valid:
                raise ValueError(f"Pixel region {region!r} is empty or outside virtual screen {vs}.")
            return base_rect, target

        if sp == "window":
            base_rect = self._resolve_window_rect()
        elif sp == "last":
            base_rect = self._ensure_capture_rect().clip(vs)
        elif sp in ("desktop", "screen"):
            base_rect = win32_api.get_primary_monitor_rect().clip(vs)
        else:
            raise ValueError(
                f"Unknown coordinate space {space!r} (expected 'window'|'last'|'desktop'|'px')."
            )

        if not base_rect.is_valid:
            base_rect = win32_api.get_primary_monitor_rect()
        if region is None:
            return base_rect, base_rect
        if len(region) != 4:
            raise ValueError(f"region must have 4 elements [x1, y1, x2, y2], got {region!r}")
        target = base_rect.normalized_to_subrect(
            float(region[0]), float(region[1]), float(region[2]), float(region[3])
        ).clip(vs)
        if not target.is_valid:
            target = base_rect
        return base_rect, target

    def wait_region_change(
        self,
        region: list[float] | tuple[float, ...],
        space: str = "window",
        min_diff: float = 0.02,
        timeout_s: float = 10.0,
        poll_ms: int = 80,
    ) -> bool:
        """Poll a local region until normalized grayscale MAD against baseline reaches `min_diff`."""
        _base, target_rect = self._resolve_region_rect(region, space=space)
        baseline = vision.capture_rect_image(target_rect)
        t0 = time.perf_counter()
        poll_s = max(0.015, float(poll_ms) / 1000.0)
        threshold = max(0.0, float(min_diff))

        while True:
            input_driver.check_safety_guard()
            elapsed = time.perf_counter() - t0
            if elapsed >= timeout_s:
                return False
            time.sleep(min(poll_s, max(0.0, timeout_s - elapsed)))
            curr = vision.capture_rect_image(target_rect)
            if vision.compute_frame_mad(baseline, curr) >= threshold:
                return True

    def wait_region_settle(
        self,
        region: list[float] | tuple[float, ...],
        space: str = "window",
        stable_ms: int = 350,
        max_diff: float = 0.005,
        timeout_s: float = 10.0,
        poll_ms: int = 80,
    ) -> bool:
        """Poll a local region until consecutive frame MAD stays `< max_diff` for `stable_ms`."""
        _base, target_rect = self._resolve_region_rect(region, space=space)
        prev = vision.capture_rect_image(target_rect)
        t0 = time.perf_counter()
        prev_ts = t0
        stable_since: float | None = None
        poll_s = max(0.015, float(poll_ms) / 1000.0)
        threshold = max(0.0, float(max_diff))
        req_stable_ms = max(0.0, float(stable_ms))

        while True:
            input_driver.check_safety_guard()
            elapsed = time.perf_counter() - t0
            if elapsed >= timeout_s:
                return False
            time.sleep(min(poll_s, max(0.0, timeout_s - elapsed)))
            curr = vision.capture_rect_image(target_rect)
            now = time.perf_counter()
            mad = vision.compute_frame_mad(prev, curr)
            if mad < threshold:
                if stable_since is None:
                    stable_since = prev_ts
                if (now - stable_since) * 1000.0 >= req_stable_ms:
                    return True
            else:
                stable_since = None
            prev = curr
            prev_ts = now

    def mouse_move_rel(
        self,
        dx: int,
        dy: int,
        steps: int = 1,
        duration_ms: int = 0,
    ) -> None:
        """Send pure Win32 relative mouse deltas (for 3D viewports, games, CAD orbit, remote desktops)."""
        input_driver.check_safety_guard(corner_failsafe=False)
        fg = win32_api.get_foreground_window_info()
        self._check_allowlist(fg)
        if fg and fg.uipi_blocked:
            raise PermissionError(
                f"Active window '{fg.title}' ({fg.process_name}) is running as Administrator; Windows UIPI blocks input."
            )
        input_driver.move_mouse_relative(dx=dx, dy=dy, steps=steps, duration_ms=duration_ms)

    # ------------------------------------------------------------------
    # Lightweight Icon Template Matching (v0.5)
    # ------------------------------------------------------------------
    def crop_template(
        self,
        region: list[float] | tuple[float, ...],
        save_to: str | Path,
        space: str = "window",
    ) -> str:
        """Capture a region and save it as a reusable icon template image."""
        _base, target_rect = self._resolve_region_rect(region, space=space)
        img = vision.capture_rect_image(target_rect)
        out_path = vision.save_image_fast(img, save_to)
        return str(out_path)

    def find_icon(
        self,
        template_path: str | Path,
        region: list[float] | tuple[float, ...] | None = None,
        space: str = "window",
        threshold: float = 0.88,
        scales: tuple[float, ...] | list[float] = (1.0,),
        max_results: int = 20,
        backend: str = "auto",
    ) -> list[IconMatch]:
        """Locate occurrences of an icon template inside a window/region (cv2 -> numpy -> Pillow)."""
        tpath = Path(template_path)
        if not tpath.exists():
            raise FileNotFoundError(f"Icon template not found: {tpath}")
        with Image.open(tpath) as tmpl_raw:
            tmpl_img = tmpl_raw.copy()

        base_rect, target_rect = self._resolve_region_rect(region, space=space)
        hay_img = vision.capture_rect_image(target_rect)
        return vision.match_template(
            haystack_img=hay_img,
            template_img=tmpl_img,
            capture_rect=target_rect,
            base_rect=base_rect,
            threshold=threshold,
            scales=scales,
            template_path=str(tpath),
            max_results=max_results,
            backend=backend,
        )

    def click_icon(
        self,
        template_path: str | Path,
        occurrence: int = 1,
        region: list[float] | tuple[float, ...] | None = None,
        space: str = "window",
        threshold: float = 0.88,
        scales: tuple[float, ...] | list[float] = (1.0,),
        button: str = "left",
        clicks: int = 1,
        offset_x: int = 0,
        offset_y: int = 0,
        modifiers: list[str] | None = None,
        hover_only: bool = False,
        hold_ms: int = 0,
        note: str | None = None,
        backend: str = "auto",
    ) -> IconMatch:
        """Find an icon template and click the requested occurrence, returning the matched IconMatch."""
        self._preflight_target()
        matches = self.find_icon(
            template_path=template_path,
            region=region,
            space=space,
            threshold=threshold,
            scales=scales,
            backend=backend,
        )
        if not matches:
            raise LookupError(
                f"Icon template {str(template_path)!r} not found (threshold={threshold}, region={region}, space={space})."
            )
        idx = (len(matches) - 1) if occurrence < 0 else (occurrence - 1)
        if idx < 0 or idx >= len(matches):
            raise IndexError(
                f"Occurrence {occurrence} out of range for icon {str(template_path)!r} (found {len(matches)} matches)."
            )
        chosen = matches[idx]
        px = chosen.screen_center[0] + int(offset_x)
        py = chosen.screen_center[1] + int(offset_y)
        humanize = self.demo.active and self.demo.humanize

        if self.demo.active:
            icon_name = Path(template_path).stem
            step_desc = note or f"点击图标「{icon_name}」"
            target_r = (
                chosen.rect
                if (offset_x == 0 and offset_y == 0)
                else Rect(px - 14, py - 14, px + 14, py + 14)
            )
            self.demo.record_step(
                description=step_desc,
                action=f"click_icon({icon_name!r})",
                capture_rect=self._demo_window_rect(),
                target_rect=target_r,
                target_point=(px, py),
            )

        input_driver.click_at(
            px,
            py,
            button=button,
            clicks=clicks,
            modifiers=modifiers,
            hover_only=hover_only,
            hold_ms=hold_ms,
            humanize=humanize,
        )
        self._demo_pause()
        return chosen

    def resolve_point(
        self,
        element_id: int | None = None,
        x: float | None = None,
        y: float | None = None,
        space: str = "last",  # "last" | "window" | "desktop" | "px"
    ) -> tuple[int, int, str]:
        if element_id is not None:
            if self.last_observation is None:
                raise ValueError("No prior observation available; call desktop_observe first.")
            elem = self.last_observation.element_by_id(int(element_id))
            if elem is None:
                raise ValueError(
                    f"Element [{element_id}] not found in last observation (valid 1..{len(self.last_observation.elements)})."
                )
            px, py = elem.rect.center
            return px, py, f"element [{elem.id}] {elem.short_type} '{elem.name}'"
        if x is not None and y is not None:
            sp = (space or "last").lower().strip()
            if sp in ("px", "pixel", "pixels"):
                px, py = int(round(float(x))), int(round(float(y)))
                return px, py, f"px({px},{py})"
            if sp == "window":
                rect = self._resolve_window_rect()
                px, py = rect.normalized_to_point(x, y)
                return px, py, f"win_norm({int(x)},{int(y)}) -> px({px},{py})"
            if sp in ("desktop", "screen"):
                rect = win32_api.get_primary_monitor_rect()
                px, py = rect.normalized_to_point(x, y)
                return px, py, f"desk_norm({int(x)},{int(y)}) -> px({px},{py})"
            if sp == "last":
                rect = self._ensure_capture_rect()
                px, py = rect.normalized_to_point(x, y)
                return px, py, f"norm({int(x)},{int(y)}) -> px({px},{py})"
            raise ValueError(f"Unknown coordinate space {space!r} (expected 'last'|'window'|'desktop'|'px').")
        raise ValueError("Provide either element_id or both x and y.")

    def _preflight_target(self, auto_refocus: bool = True) -> None:
        input_driver.check_safety_guard()
        fg = win32_api.get_foreground_window_info()

        # Guard against stray popups/notifications stealing focus mid-workflow
        if (
            auto_refocus
            and self._last_scope == "window"
            and self.target_hwnd
        ):
            target = win32_api.get_window_info(self.target_hwnd)
            if (
                target is not None
                and not target.is_minimized
                and target.class_name not in ("Progman", "WorkerW")
                and (fg is None or fg.pid != target.pid)
            ):
                win32_api.focus_window(target.hwnd, "focus")
                time.sleep(0.12)
                fg = win32_api.get_foreground_window_info()

        self._check_allowlist(fg)
        if fg and fg.uipi_blocked:
            raise PermissionError(
                f"Active window '{fg.title}' ({fg.process_name}) is running as Administrator; Windows UIPI blocks input."
            )

    # ------------------------------------------------------------------
    # Semantic Text Grounding (Hybrid UIA + Native Windows WinRT OCR)
    # ------------------------------------------------------------------
    def find_text(
        self,
        query: str,
        scope: str = "window",
        hwnd: int | None = None,
        title_contains: str | None = None,
        process_name: str | None = None,
        region: list[float] | None = None,
        match: str = "contains",  # "contains" | "exact"
        include_uia: bool = True,
        include_ocr: bool = True,
        fuzzy: bool = True,
    ) -> tuple[list[TextMatch], Rect, str]:
        """Find visible UI text via hybrid UIA + native WinRT OCR (supports '|' OR queries).

        OCR pass order:
          1. Default-scale exact/substring search.
          2. If any query misses, retry ONCE with high-contrast upscaled OCR (3.0x on ROIs <=1100px,
             or 2x2 overlapping tiled 2.5x on full windows >1100px) to rescue small dark/colored-button text.
          3. If still missed and fuzzy=True, run sliding-window fuzzy matching (len >= 3) over all OCR passes.
        """
        queries = [q.strip() for q in query.split("|") if q.strip()]
        if not queries:
            raise ValueError("query must be non-empty.")

        win, base_rect, capture_rect, is_zoomed, scan_targets, popup_count = self._resolve_capture_context(
            scope=scope,
            hwnd=hwnd,
            title_contains=title_contains,
            process_name=process_name,
            region=region,
            focus_first=False,
        )

        def _make_match(
            text: str, line_text: str, rect_px: Rect, source: str, score: float
        ) -> TextMatch:
            cx, cy = rect_px.center
            return TextMatch(
                text=text,
                line_text=line_text,
                rect=rect_px,
                norm_center=capture_rect.point_to_normalized(cx, cy),
                source=source,
                score=score,
                screen_center=(cx, cy),
                window_norm_center=base_rect.point_to_normalized(cx, cy),
            )

        matches: list[TextMatch] = []
        matched_queries: set[str] = set()
        uia_ms = 0
        ocr_ms = 0

        # 1. Fast UIA text search (if enabled; adaptively skips proven zero-UIA main HWNDs)
        if include_uia and scan_targets:
            effective_targets = self._filter_uia_targets(win, scan_targets)
            if effective_targets:
                elements, uia_ms = uia_scanner.scan_hwnds(
                    effective_targets,
                    capture_rect=capture_rect,
                    max_elements=160,
                    timeout_ms=(350 if is_zoomed else 500),
                    seed_from_region=is_zoomed,
                )
                self._record_uia_probe(win, is_zoomed, popup_count, len(elements))
                for e in elements:
                    haystacks = [s for s in (e.name, e.value, e.help_text) if s]
                    for h in haystacks:
                        h_norm = ocr_engine._normalize_for_match(h)
                        hit_q: str | None = None
                        for q in queries:
                            q_norm = ocr_engine._normalize_for_match(q)
                            if (match == "exact" and h_norm == q_norm) or (
                                match != "exact" and q_norm in h_norm
                            ):
                                hit_q = q
                                break
                        if hit_q is not None:
                            matched_queries.add(hit_q)
                            matches.append(
                                _make_match(
                                    text=h,
                                    line_text=f"{e.short_type} {e.name or e.value}".strip(),
                                    rect_px=e.rect,
                                    source="UIA",
                                    score=1.0,
                                )
                            )
                            break

        # 2. Native WinRT OCR search (word-span tight bounding boxes!)
        if include_ocr and ocr_engine.is_available():
            raw_img = vision.capture_rect_image(capture_rect)
            ocr_lines_1, ms1 = ocr_engine.recognize_image(raw_img, capture_rect)
            ocr_ms += ms1

            # Pass 1: default-scale exact/substring search
            for q in queries:
                hits_1 = ocr_engine.find_query_in_lines(ocr_lines_1, q, match=match)
                if hits_1:
                    matched_queries.add(q)
                    for matched_txt, rect_px, full_line in hits_1:
                        matches.append(_make_match(matched_txt, full_line, rect_px, "OCR", 1.0))

            # Pass 2: generic high-contrast upscaled retry (3.0x on ROIs, 2x2 tiled 2.5x on full windows)
            missed = [q for q in queries if q not in matched_queries]
            ocr_lines_2: list[Any] = []
            if missed:
                ocr_lines_2, ms2 = ocr_engine.recognize_tiled(
                    raw_img, capture_rect, scale=2.5, enhance=True
                )
                ocr_ms += ms2
                for q in missed:
                    hits_2 = ocr_engine.find_query_in_lines(ocr_lines_2, q, match=match)
                    if hits_2:
                        matched_queries.add(q)
                        for matched_txt, rect_px, full_line in hits_2:
                            matches.append(_make_match(matched_txt, full_line, rect_px, "OCR", 1.0))

            # Pass 3: Fuzzy sliding-window fallback (len >= 3) over union of OCR passes
            still_missed = [q for q in queries if q not in matched_queries]
            if still_missed and fuzzy:
                all_ocr_lines = ocr_lines_1 + ocr_lines_2
                for q in still_missed:
                    for matched_txt, rect_px, full_line, score in ocr_engine.fuzzy_find_in_lines(
                        all_ocr_lines, q
                    ):
                        matched_queries.add(q)
                        matches.append(_make_match(matched_txt, full_line, rect_px, "OCR", score))

        # Deduplicate overlapping UIA/OCR hits (prefer exact/higher score, then UIA over OCR)
        matches.sort(
            key=lambda m: (
                -m.score,
                0 if m.source == "UIA" else 1,
                m.rect.top // 16,
                m.rect.left,
            )
        )
        deduped: list[TextMatch] = []
        for cand in matches:
            cx, cy = cand.rect.center
            if not any(
                abs(cx - k.rect.center[0]) <= 14 and abs(cy - k.rect.center[1]) <= 14
                for k in deduped
            ):
                deduped.append(cand)

        deduped.sort(key=lambda m: (m.rect.top // 16, m.rect.left))
        stats = f"capture={capture_rect.width}x{capture_rect.height}@{capture_rect.left},{capture_rect.top} uia={uia_ms}ms ocr={ocr_ms}ms"
        return deduped, capture_rect, stats

    # ------------------------------------------------------------------
    # Demo / Tutorial Recording Mode (v3.1: multi-app screen + MiMo TTS)
    # ------------------------------------------------------------------
    def _demo_window_rect(self) -> Rect:
        vs = win32_api.get_virtual_screen_rect()
        if self.demo.capture_scope == "screen":
            return win32_api.get_primary_monitor_work_area().clip(vs)
        win = self.resolve_window()
        if win and not win.is_minimized and win.rect.is_valid:
            clipped = win.rect.clip(vs)
            if clipped.is_valid:
                return clipped
        return win32_api.get_primary_monitor_work_area().clip(vs)

    def _demo_pause(self) -> None:
        if self.demo.active and self.demo.step_pause_ms > 0:
            end = time.perf_counter() + self.demo.step_pause_ms / 1000.0
            while time.perf_counter() < end:
                input_driver.check_safety_guard()
                time.sleep(min(0.1, max(0.0, end - time.perf_counter())))

    def demo_start(
        self,
        output_dir: str | Path,
        title: str = "软件操作实战手册",
        humanize: bool = True,
        step_pause_ms: int = 700,
        burn_caption: bool = False,
        record_video: bool = False,
        capture_scope: str = "window",
        fps: int = 30,
        tts_voice: str | None = None,
        tts_model: str = "auto",
        tts_voice_ref: str | None = None,
        tts_style: str | None = None,
        auto_record_actions: bool = True,
    ) -> str:
        scope_norm = "screen" if str(capture_scope).lower().strip() == "screen" else "window"
        if record_video:
            if scope_norm == "screen":
                vid_rect = win32_api.get_primary_monitor_work_area().clip(win32_api.get_virtual_screen_rect())
            else:
                vid_rect = self._demo_window_rect()
        else:
            vid_rect = None
        return self.demo.start(
            output_dir=output_dir,
            title=title,
            humanize=humanize,
            step_pause_ms=step_pause_ms,
            burn_caption=burn_caption,
            record_video=record_video,
            video_rect=vid_rect,
            capture_scope=scope_norm,
            fps=fps,
            tts_voice=tts_voice,
            tts_model=tts_model,
            tts_voice_ref=tts_voice_ref,
            tts_style=tts_style,
            auto_record_actions=auto_record_actions,
        )

    def demo_prepare_narrations(
        self,
        texts: list[str],
        style_prompt: str | None = None,
        max_workers: int = 3,
    ) -> dict[str, float]:
        return self.demo.prepare_narrations(texts=texts, style_prompt=style_prompt, max_workers=max_workers)

    def demo_narrate(
        self,
        text: str,
        wait: bool = True,
        subtitle: str | None = None,
        hold_extra_s: float = 0.25,
        style_prompt: str | None = None,
    ) -> str:
        rec = self.demo.narrate(
            text=text,
            wait=wait,
            subtitle=subtitle,
            hold_extra_s=hold_extra_s,
            style_prompt=style_prompt,
        )
        return (
            f"Narration #{rec.index} [{rec.t_start_s:.2f}s->{rec.t_end_s:.2f}s, {rec.duration_s:.2f}s] "
            f"wait={wait}: {rec.text[:48]}"
        )

    def demo_wait_narration(self, extra_s: float = 0.15) -> None:
        self.demo.wait_narration(extra_s=extra_s)

    def demo_caption(
        self,
        text: str,
        duration_s: float | None = None,
        hold_s: float = 0.0,
    ) -> str:
        rec = self.demo.caption(text=text, duration_s=duration_s, hold_s=hold_s)
        return f"Caption #{rec.index} [{rec.t_start_s:.2f}s->{rec.t_end_s:.2f}s]: {rec.text[:60]}"

    def demo_capture_step(
        self,
        description: str,
        action: str = "verify",
        region: list[float] | None = None,
    ) -> str:
        if not self.demo.active:
            raise RuntimeError("No active demo session; call desktop_demo(action='start', ...) first.")
        base = self._demo_window_rect()
        cap = base.normalized_to_subrect(*region).clip(win32_api.get_virtual_screen_rect()) if (region and len(region) == 4) else base
        rec = self.demo.record_step(description=description, action=action, capture_rect=cap, manual=True)
        if rec is None:
            return "Failed to record step."
        return f"Recorded step {rec.step}: '{rec.description}' -> {rec.annotated_png}"

    def demo_stop(
        self,
        build_docx: bool = True,
        mux_audio: bool = True,
        burn_subtitles: bool = True,
    ) -> dict[str, Any]:
        return self.demo.stop(
            build_docx=build_docx,
            mux_audio=mux_audio,
            burn_subtitles=burn_subtitles,
        )

    def demo_status(self) -> dict[str, Any]:
        return self.demo.status()

    def bg_find_text(
        self,
        query: str,
        process_name: str | None = None,
        title_contains: str | None = None,
        hwnd: int | None = None,
        region: list[float] | None = None,
    ) -> list[TextMatch]:
        """Inspect UIA text inside a background window WITHOUT stealing foreground focus."""
        matches, _rect, _stats = self.find_text(
            query=query,
            scope="window",
            hwnd=hwnd,
            title_contains=title_contains,
            process_name=process_name,
            region=region,
            include_uia=True,
            include_ocr=False,
            fuzzy=False,
        )
        return matches

    def click_text(
        self,
        query: str,
        occurrence: int = 1,  # 1-based; -1 selects last match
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
        hold_ms: int = 0,
        include_uia: bool = True,
        include_ocr: bool = True,
        fuzzy: bool = True,
        note: str | None = None,
    ) -> str:
        """Locate visible UI text via UIA + WinRT OCR and click it directly in one step."""
        if hwnd is not None or title_contains or process_name:
            win = self.resolve_window(
                hwnd=hwnd, title_contains=title_contains, process_name=process_name
            )
            if win is not None:
                win32_api.focus_window(win.hwnd, "focus")
                time.sleep(0.12)
                self.target_hwnd = win.hwnd

        self._preflight_target()
        matches, _rect, stats = self.find_text(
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
            raise LookupError(f"Text {query!r} not found ({stats}).")

        idx = (len(matches) - 1) if occurrence < 0 else (occurrence - 1)
        if idx < 0 or idx >= len(matches):
            raise IndexError(
                f"Occurrence {occurrence} out of range for {query!r} (found {len(matches)} matches)."
            )

        chosen = matches[idx]
        px = chosen.rect.center[0] + int(offset_x)
        py = chosen.rect.center[1] + int(offset_y)
        humanize = self.demo.active and self.demo.humanize

        if self.demo.active:
            step_desc = note or f"点击「{chosen.text}」"
            target_r = (
                chosen.rect
                if (offset_x == 0 and offset_y == 0)
                else Rect(px - 14, py - 14, px + 14, py + 14)
            )
            self.demo.record_step(
                description=step_desc,
                action=f"click_text({chosen.text!r})",
                capture_rect=self._demo_window_rect(),
                target_rect=target_r,
                target_point=(px, py),
            )

        input_driver.click_at(
            px,
            py,
            button=button,
            clicks=clicks,
            modifiers=modifiers,
            hover_only=hover_only,
            hold_ms=hold_ms,
            humanize=humanize,
        )
        self._demo_pause()
        verb = "Hovered" if hover_only else f"Clicked({button} x{clicks})"
        off_str = f" offset=({offset_x},{offset_y})" if (offset_x or offset_y) else ""
        fuzzy_str = f" ~fuzzy={chosen.score:.2f}" if chosen.score < 1.0 else ""
        return (
            f"{verb} <{chosen.source}> text {chosen.text!r}{fuzzy_str} (#{idx + 1}/{len(matches)}) "
            f"at px({px},{py}){off_str} [{stats}]"
        )

    def wait_text(
        self,
        query: str,
        region: list[float] | None = None,
        scope: str = "window",
        hwnd: int | None = None,
        title_contains: str | None = None,
        process_name: str | None = None,
        wait_until: str = "appear",  # "appear" | "disappear"
        timeout_s: float = 30.0,
        poll_ms: int = 600,
        match: str = "contains",
        fuzzy: bool = False,
    ) -> str:
        """Poll screen/region with hybrid UIA + WinRT OCR until `query` (supports '|' OR) appears or disappears."""
        mode = wait_until.lower().strip()
        if mode not in ("appear", "disappear"):
            raise ValueError(f"wait_until must be 'appear' or 'disappear', got {wait_until!r}")

        t0 = time.perf_counter()
        polls = 0
        while True:
            input_driver.check_safety_guard()
            polls += 1
            matches, _rect, _stats = self.find_text(
                query=query,
                scope=scope,
                hwnd=hwnd,
                title_contains=title_contains,
                process_name=process_name,
                region=region,
                match=match,
                include_uia=True,
                include_ocr=True,
                fuzzy=fuzzy,
            )
            elapsed = time.perf_counter() - t0
            if mode == "appear" and matches:
                hit = matches[0]
                return (
                    f"Text appeared after {elapsed:.2f}s (polls={polls}): "
                    f"{hit.compact_line(1)}"
                )
            if mode == "disappear" and not matches:
                return f"Text {query!r} disappeared after {elapsed:.2f}s (polls={polls})."
            if elapsed >= timeout_s:
                return (
                    f"Timeout after {elapsed:.1f}s waiting for {query!r} to {mode} "
                    f"(polls={polls}, last_hits={len(matches)})."
                )
            time.sleep(max(0.15, poll_ms / 1000.0))

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def click(
        self,
        element_id: int | None = None,
        x: float | None = None,
        y: float | None = None,
        space: str = "last",
        button: str = "left",
        clicks: int = 1,
        modifiers: list[str] | None = None,
        hover_only: bool = False,
        hold_ms: int = 0,
        note: str | None = None,
    ) -> str:
        self._preflight_target()
        px, py, desc = self.resolve_point(element_id=element_id, x=x, y=y, space=space)
        humanize = self.demo.active and self.demo.humanize
        if self.demo.active:
            elem = (
                self.last_observation.element_by_id(int(element_id))
                if (element_id is not None and self.last_observation is not None)
                else None
            )
            step_desc = note or (
                f"点击「{elem.name or elem.help_text or elem.short_type}」"
                if elem is not None
                else f"点击位置 ({px}, {py})"
            )
            self.demo.record_step(
                description=step_desc,
                action=f"click({desc})",
                capture_rect=self._demo_window_rect(),
                target_rect=elem.rect if elem is not None else None,
                target_point=(px, py),
            )
        input_driver.click_at(
            px,
            py,
            button=button,
            clicks=clicks,
            modifiers=modifiers,
            hover_only=hover_only,
            hold_ms=hold_ms,
            humanize=humanize,
        )
        self._demo_pause()
        verb = "Hovered" if hover_only else f"Clicked({button} x{clicks})"
        return f"{verb} {desc}"

    def drag(
        self,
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
        note: str | None = None,
    ) -> str:
        self._preflight_target()
        x1, y1, d1 = self.resolve_point(element_id=from_element_id, x=from_x, y=from_y, space=space)
        x2, y2, d2 = self.resolve_point(element_id=to_element_id, x=to_x, y=to_y, space=space)
        humanize = self.demo.active and self.demo.humanize
        if self.demo.active:
            self.demo.record_step(
                description=note or f"拖拽 {d1} 至 {d2}",
                action=f"drag({d1} -> {d2})",
                capture_rect=self._demo_window_rect(),
                target_point=(x1, y1),
                drag_to_point=(x2, y2),
            )
        input_driver.drag_between(
            x1,
            y1,
            x2,
            y2,
            button=button,
            duration_ms=(max(duration_ms, 550) if humanize else duration_ms),
            modifiers=modifiers,
            humanize=humanize,
        )
        self._demo_pause()
        return f"Dragged({button}, {duration_ms}ms) from {d1} to {d2}"

    def scroll(
        self,
        delta_y: int = 0,
        delta_x: int = 0,
        element_id: int | None = None,
        x: float | None = None,
        y: float | None = None,
        space: str = "last",
    ) -> str:
        self._preflight_target()
        px: int | None = None
        py: int | None = None
        desc = "current cursor"
        if element_id is not None or (x is not None and y is not None):
            px, py, desc = self.resolve_point(element_id=element_id, x=x, y=y, space=space)
        input_driver.scroll_at(px, py, delta_y=delta_y, delta_x=delta_x)
        return f"Scrolled(dy={delta_y}, dx={delta_x}) at {desc}"

    def type_text(
        self,
        text: str,
        element_id: int | None = None,
        x: float | None = None,
        y: float | None = None,
        space: str = "last",
        clear_first: bool = False,
        press_enter: bool = False,
        method: str = "auto",
        note: str | None = None,
    ) -> str:
        self._preflight_target()
        target_desc = "focused control"
        humanize = self.demo.active and self.demo.humanize
        px_opt: tuple[int, int] | None = None
        if element_id is not None or (x is not None and y is not None):
            px, py, target_desc = self.resolve_point(element_id=element_id, x=x, y=y, space=space)
            px_opt = (px, py)
            input_driver.click_at(px, py, button="left", clicks=1, humanize=humanize)
            time.sleep(0.08)
        input_driver.type_text(
            text=text,
            method=method,
            clear_first=clear_first,
            press_enter=press_enter,
            humanize=humanize,
        )
        if self.demo.active:
            preview_s = text[:32] + ("…" if len(text) > 32 else "")
            self.demo.record_step(
                description=note or f"输入「{preview_s}」" + ("并回车" if press_enter else ""),
                action=f"type({preview_s!r})",
                capture_rect=self._demo_window_rect(),
                target_point=px_opt,
            )
            self._demo_pause()
        preview = text[:40] + ("…" if len(text) > 40 else "")
        return f"Typed {preview!r} into {target_desc}" + (" + Enter" if press_enter else "")

    def hotkey(self, keys: list[str] | str, note: str | None = None) -> str:
        self._preflight_target()
        input_driver.send_hotkey(keys)
        if self.demo.active:
            self.demo.record_step(
                description=note or f"按下快捷键 {keys}",
                action=f"hotkey({keys!r})",
                capture_rect=self._demo_window_rect(),
            )
            self._demo_pause()
        return f"Sent hotkey {keys!r}"

    def execute_batch(self, actions: list[dict[str, Any]]) -> list[str]:
        """Execute an ordered array of actions (ChatGPT-style batching) with takeover checks."""
        logs: list[str] = []
        expected_cursor: tuple[int, int] | None = None

        for idx, act in enumerate(actions):
            input_driver.check_safety_guard(expected_cursor=expected_cursor)
            kind = str(act.get("type", "")).lower().strip()
            if kind == "click":
                res = self.click(
                    element_id=act.get("element_id"),
                    x=act.get("x"),
                    y=act.get("y"),
                    space=act.get("space", "last"),
                    button=act.get("button", "left"),
                    clicks=int(act.get("clicks", 1)),
                    modifiers=act.get("modifiers"),
                    hover_only=bool(act.get("hover_only", False)),
                )
                expected_cursor = win32_api.get_cursor_pos()
            elif kind == "type":
                res = self.type_text(
                    text=str(act.get("text", "")),
                    element_id=act.get("element_id"),
                    x=act.get("x"),
                    y=act.get("y"),
                    space=act.get("space", "last"),
                    clear_first=bool(act.get("clear_first", False)),
                    press_enter=bool(act.get("press_enter", act.get("enter", False))),
                    method=act.get("method", "auto"),
                )
                expected_cursor = win32_api.get_cursor_pos()
            elif kind == "hotkey":
                res = self.hotkey(act.get("keys", ""))
            elif kind == "drag":
                res = self.drag(
                    from_element_id=act.get("from_element_id"),
                    from_x=act.get("from_x"),
                    from_y=act.get("from_y"),
                    to_element_id=act.get("to_element_id"),
                    to_x=act.get("to_x"),
                    to_y=act.get("to_y"),
                    space=act.get("space", "last"),
                    button=act.get("button", "left"),
                    duration_ms=int(act.get("duration_ms", 350)),
                    modifiers=act.get("modifiers"),
                )
                expected_cursor = win32_api.get_cursor_pos()
            elif kind == "scroll":
                res = self.scroll(
                    delta_y=int(act.get("delta_y", 0)),
                    delta_x=int(act.get("delta_x", 0)),
                    element_id=act.get("element_id"),
                    x=act.get("x"),
                    y=act.get("y"),
                    space=act.get("space", "last"),
                )
                expected_cursor = win32_api.get_cursor_pos()
            elif kind == "click_text":
                res = self.click_text(
                    query=str(act.get("query", "")),
                    occurrence=int(act.get("occurrence", 1)),
                    region=act.get("region"),
                    scope=act.get("scope", "window"),
                    hwnd=act.get("hwnd"),
                    title_contains=act.get("title_contains"),
                    process_name=act.get("process_name"),
                    match=act.get("match", "contains"),
                    button=act.get("button", "left"),
                    clicks=int(act.get("clicks", 1)),
                    offset_x=int(act.get("offset_x", 0)),
                    offset_y=int(act.get("offset_y", 0)),
                    modifiers=act.get("modifiers"),
                    hover_only=bool(act.get("hover_only", False)),
                    fuzzy=bool(act.get("fuzzy", True)),
                )
                expected_cursor = win32_api.get_cursor_pos()
            elif kind == "wait":
                ms = int(act.get("ms", 400))
                time.sleep(max(0, ms) / 1000.0)
                res = f"Waited {ms}ms"
            else:
                raise ValueError(f"Batch step {idx + 1}: unknown action type {kind!r}")

            logs.append(f"{idx + 1}. {res}")
            explicit_delay = "delay_after_ms" in act
            delay_ms = int(act.get("delay_after_ms", 120))
            if (idx < len(actions) - 1 or explicit_delay) and delay_ms > 0:
                time.sleep(delay_ms / 1000.0)

        return logs

    def wait_visual(
        self,
        mode: str = "fixed",  # "fixed" | "change" | "stable"
        timeout_s: float = 10.0,
        poll_ms: int = 400,
        stable_ms: int = 1200,
        diff_threshold: float = 0.5,
    ) -> str:
        """Wait fixed time, wait for visual change, or wait until animations/loading stabilize."""
        t0 = time.perf_counter()
        if mode == "fixed":
            end = t0 + max(0.0, timeout_s)
            while time.perf_counter() < end:
                input_driver.check_safety_guard()
                time.sleep(min(0.2, max(0.0, end - time.perf_counter())))
            return f"Waited {timeout_s:.1f}s."

        rect = self._ensure_capture_rect()
        baseline = self._last_raw_image or vision.capture_rect_image(rect)
        last_frame = baseline
        stable_since: float | None = None
        saw_change = False

        while time.perf_counter() - t0 < timeout_s:
            input_driver.check_safety_guard()
            time.sleep(max(0.1, poll_ms / 1000.0))
            curr = vision.capture_rect_image(rect)

            if mode == "change":
                d = vision.compute_image_diff(baseline, curr)
                if d >= diff_threshold:
                    return f"Visual change detected ({d}%) after {time.perf_counter() - t0:.2f}s."
            elif mode == "stable":
                step_d = vision.compute_image_diff(last_frame, curr)
                if step_d >= diff_threshold:
                    saw_change = True
                    stable_since = None
                else:
                    if stable_since is None:
                        stable_since = time.perf_counter()
                    elif (time.perf_counter() - stable_since) * 1000.0 >= stable_ms:
                        return (
                            f"Screen stabilized after {time.perf_counter() - t0:.2f}s "
                            f"(saw_change={saw_change})."
                        )
                last_frame = curr
            else:
                raise ValueError(f"Unknown wait mode: {mode!r}")

        return f"Wait ({mode}) timed out after {timeout_s:.1f}s."

    def clipboard(self, action: str = "get", text: str | None = None) -> str:
        act = action.lower()
        if act == "get":
            val = win32_api.get_clipboard_text()
            return val if val is not None else ""
        if act == "set":
            ok = win32_api.set_clipboard_text(text or "")
            return "Clipboard updated." if ok else "Failed to set clipboard."
        raise ValueError(f"Invalid clipboard action: {action!r}")
