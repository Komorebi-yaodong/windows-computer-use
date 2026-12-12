"""Unit, WinRT OCR accuracy, and MCP handshake tests for windows-computer-use v2."""

from __future__ import annotations

import ctypes
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from win_cu import code_runtime, demo_recorder, input_driver, mcp_server, ocr_engine
from win_cu.engine import DesktopEngine
from win_cu.models import Rect, UIElement


class TestModelsAndGeometry(unittest.TestCase):
    def test_rect_normalization_roundtrip(self) -> None:
        r = Rect(100, 50, 1100, 1050)  # 1000x1000
        self.assertEqual(r.point_to_normalized(600, 550), (500, 500))
        self.assertEqual(r.normalized_to_point(500, 500), (600, 550))
        sub = r.normalized_to_subrect(250, 250, 750, 750)
        self.assertEqual((sub.left, sub.top, sub.right, sub.bottom), (350, 300, 850, 800))

    def test_win32_input_struct_size_64bit(self) -> None:
        if ctypes.sizeof(ctypes.c_void_p) == 8:
            self.assertEqual(ctypes.sizeof(input_driver.INPUT), 40)

    def test_cross_popup_dedup_prefers_popup(self) -> None:
        popup_el = UIElement(
            id=0, name="确定", control_type="Button", short_type="Btn",
            rect=Rect(500, 500, 580, 530), norm_rect=(500, 500, 580, 530),
            norm_center=(540, 515), is_enabled=True, is_popup=True,
        )
        main_dup = UIElement(
            id=0, name="确定", control_type="Button", short_type="Btn",
            rect=Rect(501, 500, 581, 530), norm_rect=(501, 500, 581, 530),
            norm_center=(541, 515), is_enabled=True, is_popup=False,
        )
        cands = [main_dup, popup_el]
        cands.sort(key=lambda e: (0 if e.is_popup else 1, 0 if e.is_enabled else 1, 0 if (e.name or e.help_text) else 1, e.rect.area))
        deduped: list[UIElement] = []
        for cand in cands:
            cx, cy = cand.rect.center
            if not any(abs(cx - k.rect.center[0]) <= 8 and abs(cy - k.rect.center[1]) <= 8 for k in deduped):
                deduped.append(cand)
        self.assertEqual(len(deduped), 1)
        self.assertTrue(deduped[0].is_popup)

    def test_mcp_server_registers_all_sixteen_v3_tools(self) -> None:
        names = set(mcp_server.mcp._tool_manager._tools.keys())
        expected = {
            "desktop_windows",
            "desktop_observe",
            "desktop_find_text",
            "desktop_click_text",
            "desktop_wait_text",
            "desktop_click",
            "desktop_type",
            "desktop_hotkey",
            "desktop_drag",
            "desktop_scroll",
            "desktop_batch",
            "desktop_wait",
            "desktop_clipboard",
            "desktop_run_code",
            "desktop_reset",
            "desktop_demo",
        }
        self.assertEqual(names, expected, f"MCP tools mismatch (must remain strictly 16): {names ^ expected}")


class TestWinRTOcr(unittest.TestCase):
    def test_word_span_tight_rect_matching(self) -> None:
        words = [
            ocr_engine.OCRWord("常", Rect(100, 10, 112, 24)),
            ocr_engine.OCRWord("规", Rect(112, 10, 124, 24)),
            ocr_engine.OCRWord("配", Rect(150, 10, 162, 24)),
            ocr_engine.OCRWord("置", Rect(162, 10, 174, 24)),
            ocr_engine.OCRWord("内", Rect(200, 10, 212, 24)),
            ocr_engine.OCRWord("容", Rect(212, 10, 224, 24)),
        ]
        line = ocr_engine.OCRLine(
            text="常规 配置 内容",
            rect=Rect(100, 10, 224, 24),
            words=words,
        )
        hits = ocr_engine.find_query_in_lines([line], "配置")
        self.assertEqual(len(hits), 1)
        matched_txt, tight_rect, _full = hits[0]
        self.assertEqual(matched_txt, "配置")
        # Tight rect must target ONLY '配置' (150..174), NOT the whole line (100..224)!
        self.assertEqual((tight_rect.left, tight_rect.right), (150, 174))

    def test_real_desktop_screenshot_ocr(self) -> None:
        if not ocr_engine.is_available():
            self.skipTest("WinRT OCR not available")
        from winrt.windows.media.ocr import OcrEngine

        langs = [lang.language_tag for lang in OcrEngine.available_recognizer_languages]
        if not langs:
            self.skipTest("No WinRT OCR language pack installed on this runner")

        zh_tag = next((tag for tag in langs if tag.lower().startswith("zh")), None)
        shot = Path(__file__).resolve().parent.parent / "benchmarks" / "uia_som_calculator_notepad.jpg"
        if zh_tag and shot.exists():
            im = Image.open(shot)
            # Crop left Calculator header region (0%..33% X, 0%..25% Y)
            w, h = im.size
            crop_rect = Rect(0, 0, int(w * 0.33), int(h * 0.25))
            crop = im.crop((crop_rect.left, crop_rect.top, crop_rect.right, crop_rect.bottom))
            lines, ms = ocr_engine.recognize_image(crop, crop_rect, language_tag=zh_tag)
            self.assertGreaterEqual(len(lines), 2)
            self.assertLess(ms, 2000)
            hits = ocr_engine.find_query_in_lines(lines, "历史记录")
            self.assertGreaterEqual(len(hits), 1)
            return

        # English / non-Chinese Windows runners (e.g. GitHub Actions windows-latest):
        # verify real WinRT OCR end-to-end on a clean synthetic banner.
        from PIL import ImageDraw, ImageFont

        banner = Image.new("RGB", (640, 120), (255, 255, 255))
        draw = ImageDraw.Draw(banner)
        try:
            font = ImageFont.truetype("arial.ttf", 48)
        except Exception:
            font = ImageFont.load_default()
        draw.text((24, 30), "WINDOWS COMPUTER USE", fill=(0, 0, 0), font=font)
        lines, ms = ocr_engine.recognize_image(banner, Rect(0, 0, 640, 120))
        self.assertGreaterEqual(len(lines), 1)
        self.assertLess(ms, 3000)
        hits = ocr_engine.find_query_in_lines(lines, "WINDOWS")
        self.assertGreaterEqual(len(hits), 1)

    def test_fuzzy_ocr_matching_and_length_guard(self) -> None:
        # 1. Synthetic line "0 地图一 3D" -> fuzzy query "地图_3D" must hit >=0.66 and exclude "0"
        rect_zero = Rect(100, 10, 114, 26)
        rect_map = Rect(120, 10, 168, 26)
        rect_3d = Rect(172, 10, 196, 26)
        line_tab = ocr_engine.OCRLine(
            text="0 地图一 3D",
            rect=Rect(100, 10, 196, 26),
            words=[
                ocr_engine.OCRWord("0", rect_zero),
                ocr_engine.OCRWord("地图一", rect_map),
                ocr_engine.OCRWord("3D", rect_3d),
            ],
        )
        hits = ocr_engine.fuzzy_find_in_lines([line_tab], "地图_3D", min_ratio=0.66)
        self.assertGreaterEqual(len(hits), 1)
        matched_txt, tight_rect, _full, score = hits[0]
        self.assertGreaterEqual(score, 0.66)
        self.assertGreaterEqual(tight_rect.left, rect_map.left)
        self.assertNotIn("0", matched_txt)

        # 2. Synthetic misread banner "取计已亮成。" vs "获取计数已完成"
        banner_words = [
            ocr_engine.OCRWord(ch, Rect(200 + i * 14, 900, 212 + i * 14, 916))
            for i, ch in enumerate("取计已亮成。")
        ]
        line_banner = ocr_engine.OCRLine(
            text="取计已亮成。",
            rect=Rect(200, 900, 284, 916),
            words=banner_words,
        )
        banner_hits = ocr_engine.fuzzy_find_in_lines([line_banner], "获取计数已完成", min_ratio=0.5)
        self.assertGreaterEqual(len(banner_hits), 1)
        self.assertGreaterEqual(banner_hits[0][3], 0.6)

        # 3. 2-char query "分析" must be skipped by length guard (< 3)
        line_tab2 = ocr_engine.OCRLine(
            text="分祈",
            rect=Rect(50, 10, 80, 26),
            words=[ocr_engine.OCRWord("分祈", Rect(50, 10, 80, 26))],
        )
        self.assertEqual(ocr_engine.fuzzy_find_in_lines([line_tab2], "分析"), [])

    def test_text_tools_accept_window_selectors_and_fuzzy(self) -> None:
        import inspect
        for fn in (
            mcp_server.desktop_find_text,
            mcp_server.desktop_click_text,
            mcp_server.desktop_wait_text,
        ):
            params = inspect.signature(fn).parameters
            for expected in ("hwnd", "title_contains", "process_name", "fuzzy"):
                self.assertIn(expected, params, f"{fn.__name__} missing param {expected}")


class TestV3RuntimeAndDemoRecorder(unittest.TestCase):
    def test_persistent_code_runtime_state_inspect_and_reset(self) -> None:
        eng = DesktopEngine()
        rt = code_runtime.PersistentCodeRuntime(eng)

        # Call 1: bind persistent state and project via inspect()
        r1 = rt.run("x = 41\ninspect('hello-v3', x + 1)\nx + 1")
        self.assertTrue(r1.ok, r1.error)
        self.assertIn("42", r1.stdout)
        self.assertEqual(r1.inspected_texts, ["hello-v3", "42"])

        # Call 2: variable survives across calls
        r2 = rt.run("x * 2")
        self.assertTrue(r2.ok, r2.error)
        self.assertIn("82", r2.stdout)

        # Reset clears user vars while keeping `cua` alive
        msg = rt.reset()
        self.assertIn("reset", msg.lower())
        r3 = rt.run("hasattr(cua, 'click_text') and 'x' not in globals()")
        self.assertTrue(r3.ok, r3.error)
        self.assertIn("True", r3.stdout)

    def test_demo_recorder_annotated_png_srt_md_and_docx_export(self) -> None:
        shot = Path(__file__).resolve().parent.parent / "benchmarks" / "uia_som_calculator_notepad.jpg"
        if shot.exists():
            raw_img = Image.open(shot).convert("RGB")
        else:
            raw_img = Image.new("RGB", (1280, 720), (240, 244, 248))

        cap_rect = Rect(0, 0, raw_img.width, raw_img.height)
        with tempfile.TemporaryDirectory() as tmp:
            rec = demo_recorder.DemoRecorder()
            rec.start(tmp, title="Windows Desktop Automation SOP Demo", record_video=False)
            rec.record_step(
                description="点击「分析」选项卡",
                action="click_text('分析')",
                capture_rect=cap_rect,
                target_rect=Rect(160, 35, 200, 62),
                target_point=(180, 49),
                raw_img=raw_img,
            )
            rec.record_step(
                description="点击「运行」执行工具并核对结果",
                action="click_text('运行')",
                capture_rect=cap_rect,
                target_rect=Rect(1820, 938, 1900, 968) if raw_img.width >= 1900 else Rect(900, 600, 980, 635),
                raw_img=raw_img,
            )
            out = rec.stop(build_docx=True)
            self.assertEqual(out["step_count"], 2)
            arts = out["artifacts"]
            self.assertTrue(Path(arts["steps_json"]).exists())
            self.assertTrue(Path(arts["subtitles_srt"]).exists())
            self.assertTrue(Path(arts["manual_md"]).exists())
            self.assertTrue(Path(arts["manual_docx"]).exists())
            srt_text = Path(arts["subtitles_srt"]).read_text(encoding="utf-8")
            self.assertIn("步骤 1：点击「分析」选项卡", srt_text)
            self.assertIn("-->", srt_text)
            ann_1 = Path(tmp) / "steps" / "step_001_annotated.png"
            self.assertTrue(ann_1.exists() and ann_1.stat().st_size > 1000)

    def test_v31_mimo_tts_routing_timeline_wav_and_ass_subtitles(self):
        import array
        import tempfile
        import wave
        from win_cu import demo_recorder, tts_engine

        self.assertEqual(
            tts_engine.resolve_mimo_base_url("tp-abc123"),
            "https://token-plan-cn.xiaomimimo.com/v1",
        )
        self.assertEqual(
            tts_engine.resolve_mimo_base_url("sk-abc123"),
            "https://api.xiaomimimo.com/v1",
        )

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            # Create two 0.5s synthetic 24kHz PCM16 mono WAV clips
            c1 = tdir / "c1.wav"
            c2 = tdir / "c2.wav"
            for p in (c1, c2):
                with wave.open(str(p), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(24000)
                    wf.writeframes(array.array("h", [1000] * 12000).tobytes())

            # Intentionally request overlapping start times (0.2s and 0.3s) -> mixer must prevent overlap
            out_wav, intervals = tts_engine.build_timeline_wav(
                [(0.2, c1), (0.3, c2)],
                total_duration_s=2.0,
                out_wav=tdir / "master.wav",
            )
            self.assertTrue(out_wav.exists())
            self.assertEqual(len(intervals), 2)
            self.assertGreaterEqual(intervals[1][0], intervals[0][1])
            dur, rate, ch = tts_engine.read_wav_info(out_wav)
            self.assertGreaterEqual(dur, 2.0)
            self.assertEqual(rate, 24000)
            self.assertEqual(ch, 1)

            ass_path = demo_recorder.write_ass_subtitles(
                [(0.2, 1.5, "这是一条用于检验自动换行的中文教程字幕测试文本，确保中文字幕渲染清晰无乱码。")],
                tdir / "subs.ass",
            )
            ass_txt = ass_path.read_text(encoding="utf-8-sig")
            self.assertIn("Microsoft YaHei", ass_txt)
            self.assertGreaterEqual(ass_txt.count("Dialogue:"), 2)

            # Verify DP silence-valley splitter cleanly slices a synthetic 3-sentence take
            sr = 24000
            tone_1s = [3000] * sr
            sil_04s = [0] * int(sr * 0.4)
            synth = array.array("h", [0] * int(sr * 0.1) + tone_1s + sil_04s + tone_1s + sil_04s + tone_1s + [0] * int(sr * 0.1))
            segs = tts_engine.split_samples_by_silences(
                synth,
                sample_rate=sr,
                texts=["第一句话测试。", "第二句话测试。", "第三句话测试。"],
            )
            self.assertIsNotNone(segs)
            assert segs is not None
            self.assertEqual(len(segs), 3)
            for seg in segs:
                dur_s = len(seg) / float(sr)
                self.assertGreater(dur_s, 0.85)
                self.assertLess(dur_s, 1.25)

    def test_v32_silent_captions_auto_subtitle_burn_and_ffmpeg_meta_probe(self) -> None:
        import subprocess
        from unittest import mock

        raw_img = Image.new("RGB", (640, 360), (20, 35, 55))
        cap_rect = Rect(0, 0, 640, 360)

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            rec = demo_recorder.DemoRecorder()
            rec.start(
                tdir,
                title="UE5.5 水库开闸放水无TTS字幕测试",
                record_video=False,
                auto_record_actions=False,
            )
            # Implicit action step should be skipped when auto_record_actions=False
            skipped = rec.record_step(
                description="点击位置 (100, 100)",
                action="click(100, 100)",
                capture_rect=cap_rect,
                raw_img=raw_img,
                manual=False,
            )
            self.assertIsNone(skipped)

            # Live silent captions (zero TTS) + curated manual milestone step
            c1 = rec.caption("第一步：用伯努利方程计算水库闸门出流速度")
            c2 = rec.caption("第二步：驱动 Niagara 水柱轨迹并触发水花溅射")
            self.assertEqual(c1.index, 1)
            self.assertEqual(c2.index, 2)
            self.assertLessEqual(c1.t_end_s, c2.t_start_s)

            kept = rec.record_step(
                description="蓝图连线并运行开闸模拟",
                action="verify",
                capture_rect=cap_rect,
                raw_img=raw_img,
                manual=True,
            )
            self.assertIsNotNone(kept)

            # If local ffmpeg is available, generate a real 1.5s test MP4 to verify end-to-end silent burn + probe fallback
            ff = demo_recorder.find_ffmpeg_binary()
            if ff:
                fake_mp4 = tdir / "demo_recording.mp4"
                subprocess.run(
                    [
                        ff, "-y", "-f", "lavfi", "-i", "color=c=0x18263A:s=640x360:d=1.5",
                        "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                        str(fake_mp4),
                    ],
                    check=True,
                    capture_output=True,
                )
                rec.video_path = fake_mp4
                with mock.patch.object(demo_recorder, "find_ffprobe_binary", return_value=None):
                    dur, vw, vh = demo_recorder.probe_video_meta(fake_mp4)
                self.assertGreater(dur, 1.0)
                self.assertEqual((vw, vh), (640, 360))

            out = rec.stop(build_docx=True, mux_audio=False, burn_subtitles=True)
            self.assertEqual(out["step_count"], 1)
            self.assertEqual(out["caption_count"], 2)
            self.assertEqual(out["narration_count"], 0)
            arts = out["artifacts"]
            self.assertTrue(Path(arts["caption_srt"]).exists())
            self.assertTrue(Path(arts["caption_ass"]).exists())
            self.assertTrue(Path(arts["manual_docx"]).exists())
            self.assertIn("伯努利方程", Path(arts["caption_ass"]).read_text(encoding="utf-8-sig"))
            self.assertIn("讲解脉络", Path(arts["manual_md"]).read_text(encoding="utf-8"))
            if ff:
                self.assertIn("subtitled_mp4", arts, arts)
                sub_mp4 = Path(arts["subtitled_mp4"])
                self.assertTrue(sub_mp4.exists() and sub_mp4.stat().st_size > 2000)


class TestV04CoordinateSafetyAndAdaptiveEngine(unittest.TestCase):
    def test_v04_tooltip_does_not_expand_capture_rect(self) -> None:
        from unittest import mock
        from win_cu.models import WindowInfo

        eng = DesktopEngine()
        main_win = WindowInfo(
            hwnd=1001, pid=4242, process_name="App.exe", title="Main",
            class_name="CustomWnd", rect=Rect(0, 0, 1920, 1040),
            is_minimized=False, is_maximized=True, is_foreground=True,
            is_elevated=False, uipi_blocked=False, is_tooltip=False,
        )
        tooltip_win = WindowInfo(
            hwnd=1002, pid=4242, process_name="App.exe", title="",
            class_name="CustomWnd", rect=Rect(1400, 990, 1880, 1080),
            is_minimized=False, is_maximized=False, is_foreground=False,
            is_elevated=False, uipi_blocked=False, is_tooltip=True,
        )
        menu_win = WindowInfo(
            hwnd=1003, pid=4242, process_name="App.exe", title="ContextMenu",
            class_name="MenuWnd", rect=Rect(1400, 990, 1880, 1080),
            is_minimized=False, is_maximized=False, is_foreground=False,
            is_elevated=False, uipi_blocked=False, is_tooltip=False,
        )

        vs = Rect(0, 0, 1920, 1080)
        with (
            mock.patch.object(eng, "resolve_window", return_value=main_win),
            mock.patch("win_cu.win32_api.get_virtual_screen_rect", return_value=vs),
            mock.patch("win_cu.win32_api.list_pid_windows", return_value=[main_win, tooltip_win]),
        ):
            _w, base_r, cap_r, _z, targets, popups = eng._resolve_capture_context(scope="window")
            # Hover tooltip MUST NOT expand capture_rect from 1040 -> 1080!
            self.assertEqual(base_r, Rect(0, 0, 1920, 1040))
            self.assertEqual(cap_r, Rect(0, 0, 1920, 1040))
            self.assertEqual(popups, 0)
            self.assertEqual(targets, [(1001, False)])

        with (
            mock.patch.object(eng, "resolve_window", return_value=main_win),
            mock.patch("win_cu.win32_api.get_virtual_screen_rect", return_value=vs),
            mock.patch("win_cu.win32_api.list_pid_windows", return_value=[main_win, menu_win]),
        ):
            _w, base_r, cap_r, _z, targets, popups = eng._resolve_capture_context(scope="window")
            # Genuine interactive menu popup still expands capture_rect while base_rect stays clean!
            self.assertEqual(base_r, Rect(0, 0, 1920, 1040))
            self.assertEqual(cap_r, Rect(0, 0, 1920, 1080))
            self.assertEqual(popups, 1)
            self.assertIn((1003, True), targets)

    def test_v04_stateless_coord_spaces_and_text_match_coords(self) -> None:
        from unittest import mock
        from win_cu.models import Observation, TextMatch, WindowInfo

        eng = DesktopEngine()
        main_win = WindowInfo(
            hwnd=2001, pid=9000, process_name="App.exe", title="App",
            class_name="Wnd", rect=Rect(0, 0, 1920, 1040),
            is_minimized=False, is_maximized=True, is_foreground=True,
            is_elevated=False,
        )
        # Simulate a prior zoomed ROI observation (right pane only)
        eng.last_observation = Observation(
            timestamp=1.0,
            capture_rect=Rect(1500, 200, 1920, 800),
            image_width=420,
            image_height=600,
            annotated_image_path="roi.png",
            target_window=main_win,
            base_rect=Rect(0, 0, 1920, 1040),
            is_zoomed=True,
        )

        # 1. space='px' always maps raw physical screen pixels directly
        px, py, _ = eng.resolve_point(x=1234, y=567, space="px")
        self.assertEqual((px, py), (1234, 567))

        # 2. space='window' ignores the stale ROI zoom and resolves against 1920x1040!
        with (
            mock.patch.object(eng, "resolve_window", return_value=main_win),
            mock.patch("win_cu.win32_api.get_virtual_screen_rect", return_value=Rect(0, 0, 1920, 1080)),
        ):
            wx, wy, _ = eng.resolve_point(x=500, y=500, space="window")
            self.assertAlmostEqual(wx, 960, delta=2)
            self.assertAlmostEqual(wy, 520, delta=2)

        # 3. space='last' preserves backward-compatible ROI mapping
        lx, ly, _ = eng.resolve_point(x=500, y=500, space="last")
        self.assertAlmostEqual(lx, 1710, delta=2)
        self.assertAlmostEqual(ly, 500, delta=2)

        # 4. TextMatch auto-populates screen_center and exposes window_norm_center
        tm = TextMatch(
            text="Run", line_text="Run", rect=Rect(1800, 960, 1900, 1000),
            norm_center=(850, 900), window_norm_center=(964, 942),
        )
        self.assertEqual(tm.screen_center, (1850, 980))
        self.assertIn("win=(964,942)", tm.compact_line(1))
        self.assertIn("px=(1850,980)", tm.compact_line(1))

    def test_v04_adaptive_zero_uia_skip_and_popup_preservation(self) -> None:
        from win_cu.models import WindowInfo

        eng = DesktopEngine()
        gpu_win = WindowInfo(
            hwnd=3001, pid=7777, process_name="CustomEngine.exe", title="Editor",
            class_name="CustomGPUWindow", rect=Rect(0, 0, 1920, 1040),
            is_minimized=False, is_maximized=True, is_foreground=True,
            is_elevated=False,
        )
        targets = [(3001, False), (3002, True)]

        # Before 2 zero-element full-window probes, main HWND is kept
        self.assertEqual(eng._filter_uia_targets(gpu_win, targets), targets)
        eng._record_uia_probe(gpu_win, is_zoomed=False, popup_count=0, element_count=0)
        self.assertEqual(eng._filter_uia_targets(gpu_win, targets), targets)

        # After 2nd consecutive zero-UIA probe, main HWND is skipped while popup HWND is preserved!
        eng._record_uia_probe(gpu_win, is_zoomed=False, popup_count=0, element_count=0)
        self.assertEqual(eng._filter_uia_targets(gpu_win, targets), [(3002, True)])

        # reset_adaptive_cache() clears learned skips
        eng.reset_adaptive_cache()
        self.assertEqual(eng._filter_uia_targets(gpu_win, targets), targets)

    def test_v04_observation_repr_truncates_image_bytes(self) -> None:
        from win_cu.models import Observation

        obs = Observation(
            timestamp=1.0,
            capture_rect=Rect(0, 0, 1920, 1040),
            image_width=1280,
            image_height=693,
            annotated_image_path="shot.png",
            annotated_image_bytes=b"\x89PNG" + b"0" * (512 * 1024 - 4),
            image_format="png",
        )
        rep = repr(obs)
        self.assertLess(len(rep), 320)
        self.assertIn("<bytes: 512.0KB>", rep)
        self.assertNotIn("\\x89PNG", rep)

    def test_v04_dark_ui_ocr_preprocessing_and_facade_px_helpers(self) -> None:
        from PIL import ImageStat

        # Dark image (mean luminance ~28) must invert cleanly to light background for WinRT OCR
        dark = Image.new("RGB", (200, 60), (24, 28, 34))
        enhanced = ocr_engine.preprocess_for_ocr(dark)
        self.assertGreater(ImageStat.Stat(enhanced).mean[0], 180.0)

        # Facade exposes click_px, drag_px, type_px, scroll_px and MCP tools accept `space`
        import inspect
        eng = DesktopEngine()
        fac = code_runtime.CuaFacade(eng)
        for m in ("click_px", "drag_px", "type_px", "scroll_px"):
            self.assertTrue(hasattr(fac, m), f"CuaFacade missing {m}")
        for fn in (mcp_server.desktop_click, mcp_server.desktop_type, mcp_server.desktop_drag, mcp_server.desktop_scroll):
            self.assertIn("space", inspect.signature(fn).parameters)


class TestV05GeneralCapabilities(unittest.TestCase):
    def test_v05_focus_strict_foreground_verification_and_covered_by(self) -> None:
        from unittest import mock
        from win_cu import win32_api
        from win_cu.models import WindowInfo

        target = WindowInfo(
            hwnd=5001, pid=8080, process_name="Editor.exe", title="Main Level",
            class_name="EditorWnd", rect=Rect(0, 0, 1920, 1040),
            is_minimized=False, is_maximized=True, is_foreground=False,
            is_elevated=False,
        )
        # Simulate Windows false positive: SetForegroundWindow returns 1, yet GetForegroundWindow stays on sibling 5002!
        with (
            mock.patch.object(win32_api.user32, "IsWindow", return_value=1),
            mock.patch.object(win32_api.user32, "IsIconic", return_value=0),
            mock.patch.object(win32_api.user32, "BringWindowToTop", return_value=1),
            mock.patch.object(win32_api.user32, "SetForegroundWindow", return_value=1),
            mock.patch.object(win32_api.user32, "GetForegroundWindow", return_value=5002),
            mock.patch.object(win32_api.user32, "GetWindowThreadProcessId", return_value=1234),
            mock.patch.object(win32_api.user32, "AttachThreadInput", return_value=1),
            mock.patch.object(win32_api.user32, "SetWindowPos", return_value=1),
            mock.patch.object(win32_api.user32, "ShowWindow", return_value=1),
        ):
            self.assertFalse(win32_api.focus_window(5001, "focus"))

        eng = DesktopEngine()
        with (
            mock.patch.object(eng, "resolve_window", return_value=target),
            mock.patch("win_cu.win32_api.focus_window", return_value=False),
            mock.patch("win_cu.win32_api.get_window_info", return_value=target),
            mock.patch("win_cu.win32_api.get_foreground_hwnd", return_value=5002),
            mock.patch("win_cu.win32_api.get_window_title", return_value="Blueprint SubWindow"),
        ):
            ok, win, msg = eng.manage_window(action="focus", hwnd=5001, strict=False)
            self.assertFalse(ok)
            self.assertIsNotNone(win)
            assert win is not None
            self.assertFalse(win.is_foreground)
            self.assertEqual(win.covered_by_hwnd, 5002)
            self.assertEqual(win.covered_by_title, "Blueprint SubWindow")
            self.assertIn("COVERED_BY", win.compact_line())
            self.assertIn("Blueprint SubWindow", msg)

            with self.assertRaises(RuntimeError) as ctx:
                eng.manage_window(action="focus", hwnd=5001, strict=True)
            self.assertIn("Blueprint SubWindow", str(ctx.exception))

    def test_v05_close_window_wm_close_and_timeout(self) -> None:
        from unittest import mock
        from win_cu import win32_api
        from win_cu.models import WindowInfo

        win = WindowInfo(
            hwnd=6001, pid=9090, process_name="App.exe", title="SubWindow",
            class_name="SubWnd", rect=Rect(100, 100, 900, 700),
            is_minimized=False, is_maximized=False, is_foreground=True,
            is_elevated=False,
        )
        eng = DesktopEngine()
        eng.target_hwnd = 6001

        # Case 1: window closes after WM_CLOSE -> returns True and clears target_hwnd
        with (
            mock.patch.object(eng, "resolve_window", return_value=win),
            mock.patch.object(win32_api.user32, "IsWindow", side_effect=[1, 1, 0]),
            mock.patch.object(win32_api.user32, "PostMessageW", return_value=1) as post_mock,
        ):
            self.assertTrue(eng.close_window(hwnd=6001, timeout_s=0.5))
            post_mock.assert_called_once_with(6001, win32_api.WM_CLOSE, 0, 0)
            self.assertIsNone(eng.target_hwnd)

        # Case 2: save prompt keeps window alive -> returns False cleanly on timeout
        with (
            mock.patch.object(eng, "resolve_window", return_value=win),
            mock.patch.object(win32_api.user32, "IsWindow", return_value=1),
            mock.patch.object(win32_api.user32, "PostMessageW", return_value=1),
        ):
            self.assertFalse(eng.close_window(hwnd=6001, timeout_s=0.08))

    def test_v05_handle_modal_zero_ocr_fast_path_and_priority_click(self) -> None:
        from unittest import mock
        from win_cu.models import TextMatch, WindowInfo

        eng = DesktopEngine()
        eng.target_hwnd = 7001

        # Case 1: No modal popup -> returns None immediately with ZERO find_text / OCR calls!
        with (
            mock.patch("win_cu.input_driver.check_safety_guard"),
            mock.patch("win_cu.win32_api.is_window", return_value=True),
            mock.patch("win_cu.win32_api.get_window_pid", return_value=4444),
            mock.patch("win_cu.win32_api.find_modal_popups", return_value=[]),
            mock.patch.object(eng, "find_text") as find_mock,
        ):
            self.assertIsNone(eng.handle_modal())
            find_mock.assert_not_called()

        # Case 2: Modal exists -> runs find_text ONLY on modal HWND and respects button priority order
        modal = WindowInfo(
            hwnd=7002, pid=4444, process_name="App.exe", title="Confirm",
            class_name="#32770", rect=Rect(600, 400, 960, 580),
            is_minimized=False, is_maximized=False, is_foreground=True,
            is_elevated=False,
        )
        m_ok = TextMatch(text="OK", line_text="OK", rect=Rect(700, 520, 760, 550), norm_center=(360, 750), source="UIA", score=1.0)
        m_confirm = TextMatch(text="确认", line_text="确认", rect=Rect(800, 520, 860, 550), norm_center=(638, 750), source="OCR", score=1.0)
        with (
            mock.patch("win_cu.input_driver.check_safety_guard"),
            mock.patch("win_cu.win32_api.is_window", side_effect=[True, False]),
            mock.patch("win_cu.win32_api.get_window_pid", return_value=4444),
            mock.patch("win_cu.win32_api.find_modal_popups", return_value=[modal]),
            mock.patch.object(eng, "find_text", return_value=([m_ok, m_confirm], modal.rect, "ok")) as find_mock,
            mock.patch("win_cu.input_driver.click_at") as click_mock,
        ):
            clicked = eng.handle_modal(buttons=("确认", "OK"), timeout_s=0.2)
            self.assertEqual(clicked, "确认")
            self.assertEqual(find_mock.call_args.kwargs["hwnd"], 7002)
            click_mock.assert_called_once()
            self.assertEqual(click_mock.call_args.args[:2], m_confirm.screen_center)

    def test_v05_fast_observe_path_and_lazy_inspect_encoding(self) -> None:
        from unittest import mock
        from win_cu.models import WindowInfo

        eng = DesktopEngine()
        main_win = WindowInfo(
            hwnd=8001, pid=5555, process_name="FastApp.exe", title="Canvas",
            class_name="CanvasWnd", rect=Rect(0, 0, 1280, 720),
            is_minimized=False, is_maximized=False, is_foreground=True,
            is_elevated=False,
        )
        eng.target_hwnd = 8001
        eng._last_target_window = main_win
        fake_img = Image.new("RGB", (1280, 720), (30, 40, 50))

        with tempfile.TemporaryDirectory() as tmp:
            clean_jpg = Path(tmp) / "fast.jpg"
            with (
                mock.patch("win_cu.win32_api.is_window", return_value=True),
                mock.patch("win_cu.win32_api.user32.IsIconic", return_value=0),
                mock.patch("win_cu.win32_api.get_window_rect", return_value=main_win.rect),
                mock.patch("win_cu.win32_api.get_foreground_hwnd", return_value=8001),
                mock.patch("win_cu.win32_api.get_virtual_screen_rect", return_value=Rect(0, 0, 1920, 1080)),
                mock.patch("win_cu.win32_api.list_pid_windows") as enum_mock,
                mock.patch("win_cu.vision.capture_rect_image", return_value=fake_img),
                mock.patch("win_cu.vision.annotate_image") as ann_mock,
            ):
                obs = eng.observe(
                    include_uia=False,
                    include_ocr="never",
                    draw_grid=False,
                    save_clean_to=str(clean_jpg),
                )
                # Fast path MUST skip EnumWindows and SoM annotation, and defer JPEG encoding!
                enum_mock.assert_not_called()
                ann_mock.assert_not_called()
                self.assertIsNone(obs.annotated_image_bytes)
                self.assertTrue(clean_jpg.exists() and clean_jpg.stat().st_size > 200)

                # Calling ensure_observation_bytes (as inspect() / MCP does) lazily encodes bytes!
                data = eng.ensure_observation_bytes(obs)
                self.assertIsNotNone(data)
                assert data is not None
                self.assertGreater(len(data), 200)
                self.assertEqual(obs.annotated_image_bytes, data)

    def test_v05_region_wait_change_and_settle_synthetic_frames(self) -> None:
        from unittest import mock
        from win_cu import vision

        f_dark = Image.new("RGB", (200, 120), (20, 20, 20))
        f_mid = Image.new("RGB", (200, 120), (140, 140, 140))
        f_bright = Image.new("RGB", (200, 120), (240, 240, 240))

        self.assertEqual(vision.compute_frame_mad(f_dark, f_dark), 0.0)
        self.assertAlmostEqual(vision.compute_frame_mad(Image.new("RGB", (32, 32), (0, 0, 0)), Image.new("RGB", (32, 32), (255, 255, 255))), 1.0, places=3)
        self.assertGreater(vision.compute_frame_mad(f_dark, f_mid), 0.4)

        eng = DesktopEngine()
        roi_rect = Rect(100, 100, 300, 220)

        # 1. wait_region_change succeeds as soon as frame jumps
        seq_change = [f_dark, f_dark, f_mid]
        with (
            mock.patch.object(eng, "_resolve_region_rect", return_value=(Rect(0, 0, 1920, 1080), roi_rect)),
            mock.patch("win_cu.input_driver.check_safety_guard"),
            mock.patch("win_cu.vision.capture_rect_image", side_effect=seq_change),
        ):
            self.assertTrue(eng.wait_region_change([0, 0, 200, 200], min_diff=0.05, timeout_s=2.0, poll_ms=15))

        # 2. wait_region_change returns False on static frames timeout
        with (
            mock.patch.object(eng, "_resolve_region_rect", return_value=(Rect(0, 0, 1920, 1080), roi_rect)),
            mock.patch("win_cu.input_driver.check_safety_guard"),
            mock.patch("win_cu.vision.capture_rect_image", return_value=f_dark),
        ):
            self.assertFalse(eng.wait_region_change([0, 0, 200, 200], min_diff=0.02, timeout_s=0.08, poll_ms=15))

        # 3. wait_region_settle waits past initial changes and returns True once frames stay stable
        frames = [f_dark, f_mid, f_bright]
        idx_holder = {"i": 0}

        def _next_settle_frame(_r):
            i = idx_holder["i"]
            idx_holder["i"] += 1
            return frames[i] if i < len(frames) else f_bright

        with (
            mock.patch.object(eng, "_resolve_region_rect", return_value=(Rect(0, 0, 1920, 1080), roi_rect)),
            mock.patch("win_cu.input_driver.check_safety_guard"),
            mock.patch("win_cu.vision.capture_rect_image", side_effect=_next_settle_frame),
        ):
            self.assertTrue(eng.wait_region_settle([0, 0, 200, 200], stable_ms=60, max_diff=0.005, timeout_s=2.0, poll_ms=15))
            self.assertGreaterEqual(idx_holder["i"], 5)

    def test_v05_mouse_move_rel_exact_sum_and_flags(self) -> None:
        from unittest import mock

        sent_events: list[tuple[int, int, int]] = []

        def _fake_send(inputs):
            for inp in inputs:
                sent_events.append((int(inp.mi.dwFlags), int(inp.mi.dx), int(inp.mi.dy)))
            return len(inputs)

        with (
            mock.patch("win_cu.input_driver.check_safety_guard"),
            mock.patch("win_cu.input_driver._send_inputs", side_effect=_fake_send),
        ):
            input_driver.move_mouse_relative(dx=17, dy=-13, steps=5, duration_ms=0)
            self.assertEqual(len(sent_events), 5)
            for flags, _dx, _dy in sent_events:
                self.assertEqual(flags, input_driver.MOUSEEVENTF_MOVE)
                self.assertEqual(flags & input_driver.MOUSEEVENTF_ABSOLUTE, 0)
                self.assertEqual(flags & input_driver.MOUSEEVENTF_VIRTUALDESK, 0)
            self.assertEqual(sum(e[1] for e in sent_events), 17)
            self.assertEqual(sum(e[2] for e in sent_events), -13)

            sent_events.clear()
            input_driver.move_mouse_relative(dx=-123, dy=89, steps=7, duration_ms=0)
            self.assertEqual(sum(e[1] for e in sent_events), -123)
            self.assertEqual(sum(e[2] for e in sent_events), 89)

    def test_v05_icon_matching_pillow_and_optional_backends_plus_real_icon(self) -> None:
        from PIL import ImageDraw
        from unittest import mock
        from win_cu import vision

        # Build a synthetic 400x100 dark toolbar with 2 identical "Play ▶" icons + 1 distractor square
        toolbar = Image.new("RGB", (400, 100), (34, 38, 46))
        tdraw = ImageDraw.Draw(toolbar)
        # Subtle toolbar border & distractor button
        tdraw.rectangle([0, 0, 399, 99], outline=(60, 66, 78))
        tdraw.rectangle([16, 36, 44, 64], fill=(80, 90, 105), outline=(210, 210, 210), width=2)

        # Create a 24x24 Play triangle icon template
        icon = Image.new("RGB", (24, 24), (34, 38, 46))
        idraw = ImageDraw.Draw(icon)
        idraw.rounded_rectangle([1, 1, 22, 22], radius=4, fill=(48, 54, 66), outline=(95, 105, 120))
        idraw.polygon([(8, 5), (8, 18), (19, 11)], fill=(64, 215, 110))

        # Paste icon at two positions: (120, 38) and (290, 38)
        toolbar.paste(icon, (120, 38))
        toolbar.paste(icon, (290, 38))

        cap_rect = Rect(500, 200, 900, 300)
        base_rect = Rect(0, 0, 1920, 1040)

        backends_to_test = ["pillow"]
        try:
            import numpy  # noqa: F401
            backends_to_test.append("numpy")
        except Exception:
            pass
        try:
            import cv2  # noqa: F401
            backends_to_test.append("cv2")
        except Exception:
            pass

        for be in backends_to_test:
            hits = vision.match_template(
                haystack_img=toolbar,
                template_img=icon,
                capture_rect=cap_rect,
                base_rect=base_rect,
                threshold=0.90,
                scales=(1.0,),
                template_path="play.png",
                backend=be,
            )
            self.assertEqual(len(hits), 2, f"Backend {be} expected 2 hits, got {hits}")
            centers = sorted(h.screen_center for h in hits)
            self.assertAlmostEqual(centers[0][0], 500 + 120 + 12, delta=1)
            self.assertAlmostEqual(centers[0][1], 200 + 38 + 12, delta=1)
            self.assertAlmostEqual(centers[1][0], 500 + 290 + 12, delta=1)
            self.assertAlmostEqual(centers[1][1], 200 + 38 + 12, delta=1)
            for h in hits:
                self.assertGreaterEqual(h.score, 0.98)
                self.assertEqual(len(h.bbox_px), 4)
                self.assertIsNotNone(h.window_norm_center)
                self.assertIn("<ICON>", h.compact_line(1))

        # Multi-scale check (icon pasted at 1.25x = 30x30) on pure Pillow backend
        big_icon = icon.resize((30, 30), Image.Resampling.LANCZOS)
        toolbar_ms = Image.new("RGB", (300, 90), (34, 38, 46))
        toolbar_ms.paste(big_icon, (140, 30))
        ms_hits = vision.match_template(
            haystack_img=toolbar_ms,
            template_img=icon,
            capture_rect=Rect(0, 0, 300, 90),
            threshold=0.88,
            scales=(1.0, 1.25),
            backend="pillow",
        )
        self.assertEqual(len(ms_hits), 1)
        self.assertAlmostEqual(ms_hits[0].scale, 1.25, places=2)
        self.assertAlmostEqual(ms_hits[0].screen_center[0], 155, delta=2)
        self.assertAlmostEqual(ms_hits[0].screen_center[1], 45, delta=2)

        # Real-screenshot toolbar icon test (benchmarks/v2_getcount_done.png) with pure Pillow backend
        shot = Path(__file__).resolve().parent.parent / "benchmarks" / "v2_getcount_done.png"
        if shot.exists():
            im = Image.open(shot).convert("RGB")
            ribbon = im.crop((0, 40, min(600, im.width), min(160, im.height)))
            # Crop a genuine 28x28 toolbar icon at (210, 26) inside the ribbon
            real_icon = ribbon.crop((210, 26, 238, 54))
            real_hits = vision.match_template(
                haystack_img=ribbon,
                template_img=real_icon,
                capture_rect=Rect(0, 40, ribbon.width, 40 + ribbon.height),
                threshold=0.95,
                backend="pillow",
            )
            self.assertGreaterEqual(len(real_hits), 1)
            self.assertAlmostEqual(real_hits[0].screen_center[0], 224, delta=1)
            self.assertAlmostEqual(real_hits[0].screen_center[1], 40 + 40, delta=1)

        # Verify CuaFacade, crop_template, click_icon, inspect(IconMatch), and API_REFERENCE_DOC
        eng = DesktopEngine()
        rt = code_runtime.PersistentCodeRuntime(eng)
        for name in (
            "close_window",
            "handle_modal",
            "wait_region_change",
            "wait_region_settle",
            "mouse_move_rel",
            "crop_template",
            "find_icon",
            "click_icon",
        ):
            self.assertTrue(hasattr(rt._cua, name), f"CuaFacade missing v0.5 method {name}")
            self.assertIn(name, code_runtime.API_REFERENCE_DOC)

        with tempfile.TemporaryDirectory() as tmp:
            tmpl_file = Path(tmp) / "play.png"
            with (
                mock.patch.object(eng, "_resolve_region_rect", return_value=(base_rect, cap_rect)),
                mock.patch("win_cu.vision.capture_rect_image", side_effect=[icon, toolbar]),
                mock.patch.object(eng, "_preflight_target"),
                mock.patch("win_cu.input_driver.click_at") as click_mock,
            ):
                saved = eng.crop_template([0, 0, 100, 100], save_to=tmpl_file)
                self.assertTrue(Path(saved).exists())
                matched = eng.click_icon(tmpl_file, occurrence=2, threshold=0.90, backend="pillow")
                self.assertGreaterEqual(matched.score, 0.98)
                click_mock.assert_called_once()
                self.assertEqual(click_mock.call_args.args[:2], matched.screen_center)

            # Verify inspect() formats IconMatch cleanly inside desktop_run_code
            r = rt.run(
                "from win_cu.models import IconMatch, Rect\n"
                "m = IconMatch(score=0.96, rect=Rect(10, 20, 34, 44), norm_center=(100, 200), template_path='play.png')\n"
                "inspect([m])"
            )
            self.assertTrue(r.ok, r.error)
            self.assertTrue(any("<ICON>" in t and "play.png" in t for t in r.inspected_texts))

    def test_v051_wm_syscommand_restore_preferred_over_show_window(self) -> None:
        from unittest import mock
        from win_cu import win32_api

        iconic_state = {"minimized": True}

        def _fake_send_msg_timeout(_hwnd, msg, wparam, _lparam, _flags, _timeout, _res):
            if msg == win32_api.WM_SYSCOMMAND and wparam == win32_api.SC_RESTORE:
                iconic_state["minimized"] = False
            return 1

        def _fake_is_iconic(_hwnd):
            return 1 if iconic_state["minimized"] else 0

        def _fake_rect(_hwnd):
            return Rect(-32000, -32000, -31840, -31972) if iconic_state["minimized"] else Rect(594, 146, 1634, 882)

        with (
            mock.patch.object(win32_api.user32, "IsWindow", return_value=1),
            mock.patch.object(win32_api.user32, "IsIconic", side_effect=_fake_is_iconic),
            mock.patch.object(win32_api, "get_window_rect", side_effect=_fake_rect),
            mock.patch.object(win32_api.user32, "SendMessageTimeoutW", side_effect=_fake_send_msg_timeout) as smt_mock,
            mock.patch.object(win32_api.user32, "ShowWindow", return_value=1) as sw_mock,
            mock.patch.object(win32_api, "find_offscreen_render_children", return_value=[]),
            mock.patch.object(win32_api.user32, "GetForegroundWindow", return_value=9001),
        ):
            ok = win32_api.focus_window(9001, "focus")
            self.assertTrue(ok)
            self.assertGreaterEqual(smt_mock.call_count, 1)
            self.assertEqual(smt_mock.call_args_list[0].args[1], win32_api.WM_SYSCOMMAND)
            self.assertEqual(smt_mock.call_args_list[0].args[2], win32_api.SC_RESTORE)
            # Because WM_SYSCOMMAND restored the window cleanly, ShowWindow(SW_RESTORE) was NOT needed!
            sw_mock.assert_not_called()

    def test_v051_offscreen_render_child_desync_detection_and_strict_abort(self) -> None:
        from unittest import mock
        from win_cu import win32_api
        from win_cu.models import WindowInfo

        wechat_parent = WindowInfo(
            hwnd=9100, pid=4321, process_name="Weixin.exe", title="微信",
            class_name="Qt51514QWindowIcon", rect=Rect(594, 146, 1634, 882),
            is_minimized=False, is_maximized=False, is_foreground=True,
            is_elevated=False,
        )
        stuck_child = {
            "hwnd": 9101,
            "class_name": "MMUIRenderSubWindowHW",
            "rect": Rect(-31992, -32000, -30968, -31272),
            "visible": True,
            "ex_style": win32_api.WS_EX_LAYERED | win32_api.WS_EX_TRANSPARENT,
            "is_layered": True,
            "is_transparent": True,
        }

        with (
            mock.patch.object(win32_api.user32, "IsWindow", return_value=1),
            mock.patch.object(win32_api.user32, "IsIconic", return_value=0),
            mock.patch.object(win32_api, "get_window_rect", return_value=wechat_parent.rect),
            mock.patch.object(win32_api, "list_child_windows", return_value=[stuck_child]),
        ):
            desynced = win32_api.find_offscreen_render_children(9100)
            self.assertEqual(len(desynced), 1)
            self.assertEqual(desynced[0]["class_name"], "MMUIRenderSubWindowHW")

        eng = DesktopEngine()
        with (
            mock.patch.object(eng, "resolve_window", return_value=wechat_parent),
            mock.patch("win_cu.win32_api.focus_window", return_value=True),
            mock.patch("win_cu.win32_api.get_window_info", return_value=wechat_parent),
            mock.patch("win_cu.win32_api.get_foreground_hwnd", return_value=9100),
            mock.patch("win_cu.win32_api.find_offscreen_render_children", return_value=[stuck_child]),
        ):
            ok, win, msg = eng.manage_window(action="focus", hwnd=9100, strict=False)
            self.assertFalse(ok)
            self.assertIsNotNone(win)
            assert win is not None
            self.assertTrue(win.render_desync_detected)
            self.assertIn("MMUIRenderSubWindowHW", win.render_desync_detail)
            self.assertIn("RENDER_DESYNC", win.compact_line())
            self.assertIn("RENDER_DESYNC", msg)

            with self.assertRaises(RuntimeError) as ctx:
                eng.manage_window(action="focus", hwnd=9100, strict=True)
            self.assertIn("RENDER_DESYNC", str(ctx.exception))

    def test_v051_fragile_qt5_and_gpu_uia_auto_downgrade_preserves_dialogs(self) -> None:
        from unittest import mock
        from win_cu import win32_api
        from win_cu.models import WindowInfo

        # Direct class checks (0 COM calls)
        self.assertTrue(win32_api.is_fragile_uia_window(0, "Qt51514QWindowIcon")[0])
        self.assertTrue(win32_api.is_fragile_uia_window(0, "UnrealWindow")[0])
        self.assertTrue(win32_api.is_fragile_uia_window(0, "MMUIRenderSubWindowHW")[0])
        self.assertTrue(win32_api.is_fragile_uia_window(0, "Chrome_WidgetWin_0", parent_class="Qt51514QWindowIcon")[0])

        # Standard apps, dialogs, and standalone Chromium MUST NOT be skipped
        self.assertFalse(win32_api.is_fragile_uia_window(0, "#32770")[0])
        self.assertFalse(win32_api.is_fragile_uia_window(0, "Notepad")[0])
        self.assertFalse(win32_api.is_fragile_uia_window(0, "ApplicationFrameWindow")[0])
        self.assertFalse(win32_api.is_fragile_uia_window(0, "Chrome_WidgetWin_1")[0])
        self.assertFalse(win32_api.is_fragile_uia_window(0, "Chrome_WidgetWin_0", parent_class="Chrome_WidgetWin_1")[0])

        eng = DesktopEngine()
        wx = WindowInfo(
            hwnd=9200, pid=4321, process_name="Weixin.exe", title="微信",
            class_name="Qt51514QWindowIcon", rect=Rect(100, 100, 1100, 800),
            is_minimized=False, is_maximized=False, is_foreground=True,
            is_elevated=False,
        )
        cls_map = {9200: "Qt51514QWindowIcon", 9201: "Chrome_WidgetWin_0", 9202: "#32770"}
        with mock.patch("win_cu.win32_api.get_window_class", side_effect=lambda h: cls_map.get(h, "")):
            # Main Qt51514QWindowIcon and embedded XWeb Chrome_WidgetWin_0 are dropped immediately;
            # native Save/Open file dialog (#32770) is preserved!
            kept = eng._filter_uia_targets(wx, [(9200, False), (9201, True), (9202, True)])
            self.assertEqual(kept, [(9202, True)])
            self.assertIn("qt5-custom-render", eng._last_uia_skip_reason)
            self.assertIn("qt5-embedded-web", eng._last_uia_skip_reason)


if __name__ == "__main__":
    unittest.main()
