"""Demo & Tutorial Recorder v3.1: StackShot annotated PNGs, SRT/ASS subtitles, Xiaomi MiMo TTS narration, multi-app screen MP4 & Word SOP export."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from . import input_driver, tts_engine, vision, win32_api
from .models import Rect


def _load_cjk_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in (
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
    ):
        if Path(candidate).exists():
            try:
                return ImageFont.truetype(candidate, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def annotate_tutorial_image(
    raw_img: Image.Image,
    capture_rect: Rect,
    step_num: int,
    target_rect: Rect | None = None,
    target_point: tuple[int, int] | None = None,
    drag_to_point: tuple[int, int] | None = None,
    caption: str = "",
    burn_caption: bool = False,
) -> Image.Image:
    """Draw clean StackShot-style tutorial callout annotations (red box + numbered circle badge)."""
    canvas = raw_img.convert("RGBA")
    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    w, h = canvas.size

    red = (230, 57, 70)
    badge_r = 15
    badge_font = _load_cjk_font(16)

    def _to_local(px: int, py: int) -> tuple[int, int]:
        lx = int(round((px - capture_rect.left) * w / max(1, capture_rect.width)))
        ly = int(round((py - capture_rect.top) * h / max(1, capture_rect.height)))
        return max(0, min(w - 1, lx)), max(0, min(h - 1, ly))

    anchor_x, anchor_y = w // 2, h // 2

    if target_rect is not None and target_rect.is_valid:
        x1, y1 = _to_local(target_rect.left, target_rect.top)
        x2, y2 = _to_local(target_rect.right, target_rect.bottom)
        pad = 4
        rx1, ry1 = max(2, x1 - pad), max(2, y1 - pad)
        rx2, ry2 = min(w - 3, x2 + pad), min(h - 3, y2 + pad)
        draw.rounded_rectangle([rx1, ry1, rx2, ry2], radius=6, fill=(*red, 36), outline=(*red, 245), width=3)
        anchor_x = rx1 - badge_r - 4 if rx1 > badge_r * 2 + 8 else min(w - badge_r - 4, rx2 + badge_r + 4)
        anchor_y = max(badge_r + 4, ry1 - 4)
    elif target_point is not None:
        lx, ly = _to_local(*target_point)
        draw.ellipse([lx - 22, ly - 22, lx + 22, ly + 22], fill=(*red, 38), outline=(*red, 235), width=3)
        draw.ellipse([lx - 6, ly - 6, lx + 6, ly + 6], fill=(*red, 240))
        anchor_x = lx - 34 if lx > 56 else lx + 34
        anchor_y = max(badge_r + 4, ly - 20)

    if target_point is not None and drag_to_point is not None:
        sx, sy = _to_local(*target_point)
        ex, ey = _to_local(*drag_to_point)
        draw.line([(sx, sy), (ex, ey)], fill=(*red, 235), width=4)
        draw.ellipse([ex - 10, ey - 10, ex + 10, ey + 10], outline=(*red, 245), width=3)

    if target_rect is not None or target_point is not None:
        bx = max(badge_r + 4, min(w - badge_r - 4, anchor_x))
        by = max(badge_r + 4, min(h - badge_r - 4, anchor_y))
        draw.ellipse(
            [bx - badge_r - 2, by - badge_r - 2, bx + badge_r + 2, by + badge_r + 2],
            fill=(255, 255, 255, 245),
        )
        draw.ellipse(
            [bx - badge_r, by - badge_r, bx + badge_r, by + badge_r],
            fill=(*red, 250),
        )
        label = str(step_num)
        bbox = draw.textbbox((0, 0), label, font=badge_font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        draw.text((bx - tw / 2, by - th / 2 - 2), label, fill=(255, 255, 255, 255), font=badge_font)

    if burn_caption and caption.strip():
        cap_font = _load_cjk_font(18)
        text = f"步骤 {step_num}：{caption.strip()}"
        bbox = draw.textbbox((0, 0), text, font=cap_font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        bar_x1, bar_y1 = 18, h - th - 30
        bar_x2, bar_y2 = min(w - 18, bar_x1 + tw + 28), h - 14
        draw.rounded_rectangle([bar_x1, bar_y1, bar_x2, bar_y2], radius=8, fill=(15, 23, 42, 215))
        draw.text((bar_x1 + 14, bar_y1 + 6), text, fill=(255, 255, 255, 255), font=cap_font)

    return Image.alpha_composite(canvas, overlay).convert("RGB")


def _fmt_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hrs = ms_total // 3_600_000
    rem = ms_total % 3_600_000
    mins = rem // 60_000
    rem %= 60_000
    secs = rem // 1000
    ms = rem % 1000
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def _fmt_ass_time(seconds: float) -> str:
    cs_total = max(0, int(round(seconds * 100)))
    hrs = cs_total // 360_000
    rem = cs_total % 360_000
    mins = rem // 6_000
    rem %= 6_000
    secs = rem // 100
    cs = rem % 100
    return f"{hrs}:{mins:02d}:{secs:02d}.{cs:02d}"


def _wrap_subtitle_cjk(text: str, max_chars: int = 34) -> str:
    """Wrap long narration lines cleanly into <= 2 balanced lines for video subtitles."""
    t = " ".join(text.strip().split())
    if len(t) <= max_chars:
        return t
    # Prefer splitting at Chinese/English punctuation near midpoint
    mid = len(t) // 2
    best_idx = -1
    best_dist = 999
    for idx, ch in enumerate(t):
        if ch in "，。！？；：、,.!?;":
            dist = abs(idx - mid)
            if dist < best_dist and idx >= 6 and idx <= len(t) - 5:
                best_dist = dist
                best_idx = idx + 1
    if best_idx > 0:
        return t[:best_idx].strip() + r"\N" + t[best_idx:].strip()
    return t[:max_chars].strip() + r"\N" + t[max_chars:].strip()


def _split_subtitle_chunks(text: str, max_chars: int = 24) -> list[str]:
    """Split a narration cue at natural punctuation into crisp, single-line B-Station style subtitles."""
    import re

    clean = " ".join(text.replace("{", "（").replace("}", "）").strip().split())
    if not clean:
        return []
    if len(clean) <= max_chars:
        return [clean]

    # Split first by major sentence punctuation, then by commas/semicolons
    raw_parts = [p.strip() for p in re.split(r"(?<=[。！？!?；;，,、])", clean) if p.strip()]
    chunks: list[str] = []
    cur = ""
    for part in raw_parts:
        # Strip trailing comma/period for cleaner modern video subtitle look when splitting
        if not cur:
            cur = part
        elif len(cur) + len(part) <= max_chars:
            cur += part
        else:
            chunks.append(cur.rstrip("，,、"))
            cur = part
    if cur:
        chunks.append(cur.rstrip("，,、"))

    # Safety hard-wrap if any single chunk still exceeds max_chars * 1.4
    final: list[str] = []
    for c in chunks:
        if len(c) <= int(max_chars * 1.35):
            final.append(c)
        else:
            mid = len(c) // 2
            final.append(c[:mid].strip())
            final.append(c[mid:].strip())
    return [c for c in final if c]


def write_ass_subtitles(
    cues: list[tuple[float, float, str]],
    out_ass: Path,
    play_res_x: int = 1920,
    play_res_y: int = 1040,
    max_line_chars: int = 24,
) -> Path:
    """Write crisp single-line B-Station/tutorial-grade ASS subtitles auto-chunked by natural clauses."""
    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {play_res_x}",
        f"PlayResY: {play_res_y}",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        # Clean crisp Microsoft YaHei 32pt with sleek semi-transparent dark pill background
        "Style: Default,Microsoft YaHei,32,&H00FFFFFF,&H000000FF,&H55101726,&H55101726,1,0,0,0,100,100,0.5,0,3,8,0,2,48,48,30,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for ts, te, txt in cues:
        chunks = _split_subtitle_chunks(txt, max_chars=max_line_chars)
        if not chunks:
            continue
        dur = max(0.4, te - ts)
        weights = [max(1, len(c)) for c in chunks]
        total_w = float(sum(weights))
        cursor = ts
        for idx, (chunk, w) in enumerate(zip(chunks, weights)):
            seg_dur = dur * (w / total_w)
            seg_end = te if idx == len(chunks) - 1 else min(te, cursor + seg_dur)
            header.append(
                f"Dialogue: 0,{_fmt_ass_time(cursor)},{_fmt_ass_time(max(cursor + 0.25, seg_end))},Default,,0,0,0,,{chunk}"
            )
            cursor = seg_end
    out_ass.write_text("\n".join(header) + "\n", encoding="utf-8-sig")
    return out_ass


def find_ffmpeg_binary() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    for cand in (
        str(Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe"),
        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
    ):
        if Path(cand).exists():
            return cand
    return None


def find_ffprobe_binary() -> str | None:
    found = shutil.which("ffprobe")
    if found:
        return found
    ff = find_ffmpeg_binary()
    if ff:
        cand = Path(ff).with_name("ffprobe.exe")
        if cand.exists():
            return str(cand)
    return None


def probe_video_meta(video_path: Path) -> tuple[float, int, int]:
    """Return (duration_s, width, height) of an MP4 video via ffprobe, with ffmpeg -i stderr fallback."""
    if not video_path.exists():
        return 0.0, 1920, 1040

    ffprobe = find_ffprobe_binary()
    if ffprobe:
        try:
            res = subprocess.run(
                [
                    ffprobe,
                    "-v", "error",
                    "-select_streams", "v:0",
                    "-show_entries", "stream=width,height:format=duration",
                    "-of", "json",
                    str(video_path),
                ],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            data = json.loads(res.stdout)
            dur = float((data.get("format") or {}).get("duration") or 0.0)
            streams = data.get("streams") or [{}]
            w = int(streams[0].get("width") or 1920)
            h = int(streams[0].get("height") or 1040)
            if dur > 0 or (w > 0 and h > 0):
                return dur, w, h
        except Exception:
            pass

    ffmpeg = find_ffmpeg_binary()
    if ffmpeg:
        try:
            res = subprocess.run(
                [ffmpeg, "-i", str(video_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            stderr = res.stderr or ""
            dur = 0.0
            m_dur = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", stderr)
            if m_dur:
                dur = int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3))
            w, h = 1920, 1040
            m_res = re.search(r"Video:[^\r\n]*?,\s*(\d{2,5})x(\d{2,5})(?:[\s,\[])", stderr)
            if m_res:
                w, h = int(m_res.group(1)), int(m_res.group(2))
            return dur, w, h
        except Exception:
            pass

    return 0.0, 1920, 1040


def burn_subtitles_to_video(
    video_path: Path,
    ass_subtitles_path: Path,
    out_mp4: Path,
    crf: int = 20,
) -> Path:
    """Burn ASS subtitles onto a silent MP4 (no TTS/audio track) using local ffmpeg."""
    ffmpeg = find_ffmpeg_binary()
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH; cannot burn subtitles into video.")
    if not video_path.exists():
        raise FileNotFoundError(f"Source video not found: {video_path}")
    if not ass_subtitles_path.exists():
        raise FileNotFoundError(f"ASS subtitle file not found: {ass_subtitles_path}")

    work_dir = out_mp4.parent
    work_dir.mkdir(parents=True, exist_ok=True)
    local_ass = work_dir / "_burn_subs.ass"
    if ass_subtitles_path.resolve() != local_ass.resolve():
        local_ass.write_bytes(ass_subtitles_path.read_bytes())

    cmd = [
        ffmpeg,
        "-y",
        "-i", str(video_path.resolve()),
        "-vf", "ass=_burn_subs.ass",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", str(int(crf)),
        "-pix_fmt", "yuv420p",
        "-an",
        "-movflags", "+faststart",
        str(out_mp4.resolve()),
    ]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(work_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    finally:
        if local_ass.exists():
            try:
                local_ass.unlink()
            except Exception:
                pass

    if proc.returncode != 0 or not out_mp4.exists():
        raise RuntimeError(f"ffmpeg subtitle burn failed (rc={proc.returncode}): {proc.stderr[-600:]}")
    return out_mp4


def mux_video_with_narration(
    video_path: Path,
    narration_wav: Path,
    out_mp4: Path,
    ass_subtitles_path: Path | None = None,
    vocal_polish: bool = True,
) -> Path:
    """Mux silent video MP4 + master WAV voiceover (+ optional studio de-mud vocal EQ & burned ASS subtitles)."""
    ffmpeg = find_ffmpeg_binary()
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found on PATH; cannot mux narrated video.")

    work_dir = out_mp4.parent
    cmd = [
        ffmpeg,
        "-y",
        "-i", str(video_path.resolve()),
        "-i", str(narration_wav.resolve()),
    ]
    if ass_subtitles_path and ass_subtitles_path.exists():
        # Copy/use relative ASCII filename inside work_dir to avoid Windows CJK/colon escaping issues
        local_ass = work_dir / "_burn_subs.ass"
        if ass_subtitles_path.resolve() != local_ass.resolve():
            local_ass.write_bytes(ass_subtitles_path.read_bytes())
        cmd.extend([
            "-vf", "ass=_burn_subs.ass",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "20",
            "-pix_fmt", "yuv420p",
        ])
    else:
        cmd.extend(["-c:v", "copy"])

    if vocal_polish:
        # Studio vocal de-mud + crisp air chain: removes desk-mic 260Hz nasal muddiness without shifting pitch
        cmd.extend([
            "-af",
            "highpass=f=85,equalizer=f=260:t=q:w=1.3:g=-3.5,equalizer=f=3200:t=q:w=1.4:g=2.2,highshelf=f=5500:g=2.5,alimiter=limit=0.95",
        ])

    cmd.extend([
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "44100",
        "-map", "0:v:0",
        "-map", "1:a:0",
        "-movflags", "+faststart",
        str(out_mp4.resolve()),
    ])
    proc = subprocess.run(
        cmd,
        cwd=str(work_dir),
        capture_output=True,
        text=True,
        timeout=180,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    local_ass = work_dir / "_burn_subs.ass"
    if local_ass.exists():
        try:
            local_ass.unlink()
        except Exception:
            pass
    if proc.returncode != 0 or not out_mp4.exists():
        raise RuntimeError(f"ffmpeg mux failed (rc={proc.returncode}): {proc.stderr[-600:]}")
    return out_mp4


def dub_video_with_mimo_tts(
    video_path: str | Path,
    cues: list[tuple[float, str]],
    out_mp4: str | Path,
    tts_config: tts_engine.TTSConfig | None = None,
    burn_subtitles: bool = True,
) -> dict[str, Any]:
    """Post-dub any recorded MP4 with Xiaomi MiMo TTS voiceover + synced SRT/ASS subtitles."""
    vpath = Path(video_path)
    out_path = Path(out_mp4)
    out_dir = out_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    client = tts_engine.MiMoTTSClient(tts_config)
    texts = [txt for _t, txt in cues if txt.strip()]
    clips = client.synthesize_batch(texts, max_workers=3)

    wav_cues: list[tuple[float, Path]] = []
    cue_texts: list[str] = []
    for t_req, txt in cues:
        clean = txt.strip()
        if not clean:
            continue
        wav_cues.append((float(t_req), clips[clean].path))
        cue_texts.append(clean)

    vid_dur, vw, vh = probe_video_meta(vpath)
    master_wav = out_dir / "narration_timeline.wav"
    _, intervals = tts_engine.build_timeline_wav(wav_cues, total_duration_s=vid_dur, out_wav=master_wav)

    srt_lines: list[str] = []
    ass_cues: list[tuple[float, float, str]] = []
    for idx, ((ts, te), txt) in enumerate(zip(intervals, cue_texts), start=1):
        srt_lines.extend([str(idx), f"{_fmt_srt_time(ts)} --> {_fmt_srt_time(te)}", txt, ""])
        ass_cues.append((ts, te, txt))

    srt_path = out_dir / "narration_subtitles.srt"
    srt_path.write_text("\n".join(srt_lines), encoding="utf-8")
    ass_path = write_ass_subtitles(ass_cues, out_dir / "narration_subtitles.ass", play_res_x=vw, play_res_y=vh)

    mux_video_with_narration(
        video_path=vpath,
        narration_wav=master_wav,
        out_mp4=out_path,
        ass_subtitles_path=ass_path if burn_subtitles else None,
    )
    final_dur, _, _ = probe_video_meta(out_path)
    return {
        "out_mp4": str(out_path),
        "size_bytes": out_path.stat().st_size,
        "duration_s": round(final_dur, 2),
        "cue_count": len(ass_cues),
        "model": client.model,
        "srt_path": str(srt_path),
        "ass_path": str(ass_path),
        "timeline_wav": str(master_wav),
    }


@dataclass
class DemoStepRecord:
    step: int
    t_start_s: float
    t_end_s: float
    action: str
    description: str
    clean_png: str
    annotated_png: str
    target_px: tuple[int, int] | None = None


@dataclass
class DemoNarrationRecord:
    index: int
    t_start_s: float
    t_end_s: float
    duration_s: float
    text: str
    subtitle: str
    wav_path: str


@dataclass
class DemoCaptionRecord:
    index: int
    t_start_s: float
    t_end_s: float
    text: str
    explicit_duration: bool = False


class DemoRecorder:
    """Manages a human-paced Demo / Tutorial recording session with multi-app screen capture, silent captions & optional MiMo TTS."""

    def __init__(self) -> None:
        self.active: bool = False
        self.title: str = ""
        self.output_dir: Path | None = None
        self.capture_scope: str = "window"  # "window" | "screen"
        self.humanize: bool = True
        self.step_pause_ms: int = 700
        self.burn_caption: bool = False
        self.auto_record_actions: bool = True
        self.started_at: float = 0.0
        self.steps: list[DemoStepRecord] = []
        self.narrations: list[DemoNarrationRecord] = []
        self.captions: list[DemoCaptionRecord] = []
        self._ffmpeg_proc: subprocess.Popen | None = None
        self.video_path: Path | None = None
        self._video_rect: Rect | None = None
        self._tts_client: tts_engine.MiMoTTSClient | None = None
        self._tts_config: tts_engine.TTSConfig = tts_engine.TTSConfig()
        self._active_narration_end_mono: float = 0.0

    def find_ffmpeg(self) -> str | None:
        return find_ffmpeg_binary()

    def _get_tts_client(self) -> tts_engine.MiMoTTSClient:
        if self._tts_client is None:
            self._tts_client = tts_engine.MiMoTTSClient(self._tts_config)
        return self._tts_client

    def configure_tts(
        self,
        voice: str = "clone",
        model: str = "auto",
        voice_ref_path: str | None = None,
        style_prompt: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
    ) -> tts_engine.MiMoTTSClient:
        self._tts_config = tts_engine.TTSConfig(
            api_key=api_key,
            base_url=base_url,
            model=model,
            voice=voice,
            voice_ref_path=voice_ref_path,
            style_prompt=style_prompt,
        )
        self._tts_client = tts_engine.MiMoTTSClient(self._tts_config)
        return self._tts_client

    def prepare_narrations(
        self,
        texts: list[str],
        style_prompt: str | None = None,
        max_workers: int = 3,
    ) -> dict[str, float]:
        """Pre-synthesize all narration lines via Xiaomi MiMo TTS before recording so zero API latency hits the video."""
        client = self._get_tts_client()
        clips = client.synthesize_batch(texts, style_prompt=style_prompt, max_workers=max_workers)
        return {k: v.duration_s for k, v in clips.items()}

    def start(
        self,
        output_dir: str | Path,
        title: str = "软件操作实战手册",
        humanize: bool = True,
        step_pause_ms: int = 700,
        burn_caption: bool = False,
        record_video: bool = False,
        video_rect: Rect | None = None,
        capture_scope: str = "window",
        fps: int = 30,
        tts_voice: str | None = None,
        tts_model: str = "auto",
        tts_voice_ref: str | None = None,
        tts_style: str | None = None,
        auto_record_actions: bool = True,
    ) -> str:
        if self.active:
            self.stop(build_docx=False, mux_audio=False, burn_subtitles=False)

        out = Path(output_dir)
        (out / "clean").mkdir(parents=True, exist_ok=True)
        (out / "steps").mkdir(parents=True, exist_ok=True)
        (out / "audio").mkdir(parents=True, exist_ok=True)

        self.active = True
        self.title = title
        self.output_dir = out
        self.capture_scope = "screen" if str(capture_scope).lower().strip() == "screen" else "window"
        self.humanize = bool(humanize)
        self.step_pause_ms = max(0, int(step_pause_ms))
        self.burn_caption = bool(burn_caption)
        self.auto_record_actions = bool(auto_record_actions)
        self.started_at = time.perf_counter()
        self.steps = []
        self.narrations = []
        self.captions = []
        self.video_path = None
        self._ffmpeg_proc = None
        self._active_narration_end_mono = 0.0

        if tts_voice is not None or tts_voice_ref is not None or tts_style is not None or tts_model != "auto":
            self.configure_tts(
                voice=tts_voice or "clone",
                model=tts_model,
                voice_ref_path=tts_voice_ref,
                style_prompt=tts_style,
            )

        vid_note = ""
        if record_video:
            ffmpeg = self.find_ffmpeg()
            if not ffmpeg:
                vid_note = " (record_video requested, but ffmpeg not found on PATH; continuing screenshots+SRT only)"
            else:
                if self.capture_scope == "screen":
                    rect = video_rect or win32_api.get_primary_monitor_work_area()
                else:
                    rect = video_rect or win32_api.get_primary_monitor_rect()
                vs = win32_api.get_virtual_screen_rect()
                rect = rect.clip(vs)
                vw = rect.width - (rect.width % 2)
                vh = rect.height - (rect.height % 2)
                self._video_rect = Rect(rect.left, rect.top, rect.left + vw, rect.top + vh)
                vpath = out / "demo_recording.mp4"
                cmd = [
                    ffmpeg,
                    "-y",
                    "-f", "gdigrab",
                    "-framerate", str(max(10, min(60, fps))),
                    "-draw_mouse", "1",
                    "-offset_x", str(rect.left),
                    "-offset_y", str(rect.top),
                    "-video_size", f"{vw}x{vh}",
                    "-i", "desktop",
                    "-c:v", "libx264",
                    "-preset", "veryfast",
                    "-crf", "22",
                    "-pix_fmt", "yuv420p",
                    str(vpath),
                ]
                self._ffmpeg_proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                self.video_path = vpath
                vid_note = f" | ffmpeg recording [{self.capture_scope}] ({vw}x{vh}@{fps}fps) -> {vpath}"

        return (
            f"Demo session started: '{title}' -> {out} "
            f"(scope={self.capture_scope}, humanize={self.humanize}, step_pause_ms={self.step_pause_ms}){vid_note}"
        )

    def narrate(
        self,
        text: str,
        wait: bool = True,
        subtitle: str | None = None,
        hold_extra_s: float = 0.25,
        style_prompt: str | None = None,
    ) -> DemoNarrationRecord:
        """Synthesize/schedule a MiMo TTS voiceover cue synchronized to the live recording timeline."""
        if not self.active or self.output_dir is None:
            raise RuntimeError("No active demo session; call cua.demo.start(...) first.")

        # Wait if a previous async narration hasn't finished yet so voices never collide
        if self._active_narration_end_mono > time.perf_counter():
            self.wait_narration(extra_s=0.08)

        client = self._get_tts_client()
        idx = len(self.narrations) + 1
        out_wav = self.output_dir / "audio" / f"cue_{idx:03d}.wav"
        clip = client.synthesize(text=text, out_path=out_wav, style_prompt=style_prompt, use_cache=True)

        now_mono = time.perf_counter()
        t_now = max(0.0, now_mono - self.started_at)
        if self.narrations:
            t_start = max(t_now, self.narrations[-1].t_end_s + 0.1)
        else:
            t_start = t_now
        t_end = round(t_start + clip.duration_s, 3)

        rec = DemoNarrationRecord(
            index=idx,
            t_start_s=round(t_start, 3),
            t_end_s=t_end,
            duration_s=clip.duration_s,
            text=clip.text,
            subtitle=(subtitle or clip.text).strip(),
            wav_path=str(out_wav),
        )
        self.narrations.append(rec)
        self._active_narration_end_mono = now_mono + clip.duration_s

        if wait:
            self.wait_narration(extra_s=hold_extra_s)
        return rec

    def wait_narration(self, extra_s: float = 0.15) -> None:
        """Sleep cleanly (with safety guard polling) until the active narration cue completes."""
        target = self._active_narration_end_mono + max(0.0, float(extra_s))
        while time.perf_counter() < target:
            input_driver.check_safety_guard()
            time.sleep(min(0.1, max(0.0, target - time.perf_counter())))

    def caption(
        self,
        text: str,
        duration_s: float | None = None,
        hold_s: float = 0.0,
    ) -> DemoCaptionRecord:
        """Record a zero-TTS explanatory subtitle cue synced to the live recording timeline."""
        if not self.active or self.output_dir is None:
            raise RuntimeError("No active demo session; call cua.demo.start(...) first.")
        clean = " ".join(text.strip().split())
        if not clean:
            raise ValueError("caption text must not be empty.")

        t_now = round(max(0.0, time.perf_counter() - self.started_at), 3)
        if self.captions:
            prev = self.captions[-1]
            if not prev.explicit_duration:
                # Smoothly stretch or trim the previous open caption right up to this cue
                prev.t_end_s = round(max(prev.t_start_s + 0.35, min(prev.t_start_s + 15.0, t_now - 0.02)), 3)
            elif prev.t_end_s > t_now - 0.02:
                prev.t_end_s = round(max(prev.t_start_s + 0.35, t_now - 0.02), 3)
            t_start = round(max(t_now, prev.t_end_s + 0.02), 3)
        else:
            t_start = t_now

        explicit = duration_s is not None and float(duration_s) > 0
        est_dur = float(duration_s) if explicit else max(2.6, min(10.0, len(clean) * 0.17 + 1.2))
        rec = DemoCaptionRecord(
            index=len(self.captions) + 1,
            t_start_s=t_start,
            t_end_s=round(t_start + est_dur, 3),
            text=clean,
            explicit_duration=explicit,
        )
        self.captions.append(rec)

        if hold_s and float(hold_s) > 0:
            target = time.perf_counter() + float(hold_s)
            while time.perf_counter() < target:
                input_driver.check_safety_guard()
                time.sleep(min(0.1, max(0.0, target - time.perf_counter())))
        return rec

    def record_step(
        self,
        description: str,
        action: str,
        capture_rect: Rect,
        target_rect: Rect | None = None,
        target_point: tuple[int, int] | None = None,
        drag_to_point: tuple[int, int] | None = None,
        raw_img: Image.Image | None = None,
        manual: bool = False,
    ) -> DemoStepRecord | None:
        if not self.active or self.output_dir is None:
            return None
        if not manual and not self.auto_record_actions:
            return None

        t_now = max(0.0, time.perf_counter() - self.started_at)
        step_num = len(self.steps) + 1
        img = raw_img if raw_img is not None else vision.capture_rect_image(capture_rect)

        clean_path = self.output_dir / "clean" / f"step_{step_num:03d}_clean.png"
        ann_path = self.output_dir / "steps" / f"step_{step_num:03d}_annotated.png"
        img.save(clean_path, format="PNG", compress_level=1)

        ann_img = annotate_tutorial_image(
            raw_img=img,
            capture_rect=capture_rect,
            step_num=step_num,
            target_rect=target_rect,
            target_point=target_point,
            drag_to_point=drag_to_point,
            caption=description,
            burn_caption=self.burn_caption,
        )
        ann_img.save(ann_path, format="PNG", compress_level=1)

        if self.steps and self.steps[-1].t_end_s <= self.steps[-1].t_start_s + 0.1:
            self.steps[-1].t_end_s = max(self.steps[-1].t_start_s + 1.2, t_now)

        rec = DemoStepRecord(
            step=step_num,
            t_start_s=round(t_now, 2),
            t_end_s=round(t_now + max(1.8, self.step_pause_ms / 1000.0 + 1.0), 2),
            action=action,
            description=description,
            clean_png=str(clean_path),
            annotated_png=str(ann_path),
            target_px=target_point or (target_rect.center if target_rect else None),
        )
        self.steps.append(rec)
        return rec

    def _stop_ffmpeg(self) -> str:
        if self._ffmpeg_proc is None:
            return ""
        proc = self._ffmpeg_proc
        self._ffmpeg_proc = None
        try:
            if proc.poll() is None and proc.stdin is not None:
                proc.stdin.write(b"q\n")
                proc.stdin.flush()
                proc.wait(timeout=8.0)
        except Exception:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                pass
        if self.video_path and self.video_path.exists():
            return f"Video saved: {self.video_path} ({self.video_path.stat().st_size:,} bytes)"
        return "Video stopped."

    def _export_artifacts(
        self,
        build_docx: bool = True,
        mux_audio: bool = True,
        burn_subtitles: bool = True,
    ) -> dict[str, str]:
        assert self.output_dir is not None
        out = self.output_dir
        artifacts: dict[str, str] = {}

        # 1. steps.json
        json_path = out / "steps.json"
        payload = {
            "title": self.title,
            "capture_scope": self.capture_scope,
            "step_count": len(self.steps),
            "narration_count": len(self.narrations),
            "caption_count": len(self.captions),
            "video": str(self.video_path) if self.video_path and self.video_path.exists() else None,
            "steps": [asdict(s) for s in self.steps],
            "narrations": [asdict(n) for n in self.narrations],
            "captions": [asdict(c) for c in self.captions],
        }
        json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        artifacts["steps_json"] = str(json_path)

        # Resolve video dimensions/duration once for ASS subtitle alignment
        has_video = bool(self.video_path and self.video_path.exists())
        if has_video and self.video_path is not None:
            vid_dur, vw, vh = probe_video_meta(self.video_path)
        else:
            vid_dur = 0.0
            vw = self._video_rect.width if self._video_rect else 1920
            vh = self._video_rect.height if self._video_rect else 1040

        # 2. subtitles.srt (step-based, strictly non-overlapping)
        srt_lines: list[str] = []
        step_clean_cues: list[tuple[float, float, str]] = []
        has_manual_steps = any(s.action == "verify" for s in self.steps)
        for idx, s in enumerate(self.steps):
            t_start = s.t_start_s
            t_end = s.t_end_s
            if idx + 1 < len(self.steps):
                next_start = self.steps[idx + 1].t_start_s
                t_end = min(max(t_end, min(next_start - 0.05, t_start + 4.5)), max(t_start + 0.35, next_start - 0.05))
                if next_start > t_start:
                    t_end = min(t_end, next_start - 0.02)
            srt_lines.append(str(s.step))
            srt_lines.append(f"{_fmt_srt_time(t_start)} --> {_fmt_srt_time(t_end)}")
            srt_lines.append(f"步骤 {s.step}：{s.description}")
            srt_lines.append("")

        # Build clean subtitle cues from steps (filtering raw pixel-click noise when curated verify steps exist)
        src_steps = [
            s for s in self.steps
            if (not has_manual_steps) or s.action == "verify" or not s.description.startswith("点击位置 (")
        ]
        for idx, s in enumerate(src_steps):
            ts = s.t_start_s
            if idx + 1 < len(src_steps):
                te = max(ts + 0.35, src_steps[idx + 1].t_start_s - 0.03)
            else:
                fallback_end = max(s.t_end_s, ts + 2.0)
                te = max(ts + 0.35, min(vid_dur - 0.05, max(fallback_end, vid_dur - 0.05))) if vid_dur > ts + 0.4 else fallback_end
            step_clean_cues.append((round(ts, 3), round(te, 3), s.description))

        srt_path = out / "subtitles.srt"
        srt_path.write_text("\n".join(srt_lines), encoding="utf-8")
        artifacts["subtitles_srt"] = str(srt_path)

        # 2.2 Silent explanatory captions (zero-TTS) -> caption_subtitles.srt + caption_subtitles.ass
        caption_ass_path: Path | None = None
        if self.captions:
            csrt_lines: list[str] = []
            cass_cues: list[tuple[float, float, str]] = []
            for idx, c in enumerate(self.captions):
                ts = c.t_start_s
                if idx + 1 < len(self.captions):
                    next_start = self.captions[idx + 1].t_start_s
                    te = min(c.t_end_s, max(ts + 0.35, next_start - 0.02))
                else:
                    if not c.explicit_duration and vid_dur > ts + 0.4:
                        te = min(vid_dur - 0.05, max(c.t_end_s, min(vid_dur - 0.05, ts + 15.0)))
                    elif vid_dur > ts + 0.4:
                        te = min(vid_dur - 0.05, c.t_end_s)
                    else:
                        te = c.t_end_s
                te = round(max(ts + 0.3, te), 3)
                csrt_lines.extend([str(idx + 1), f"{_fmt_srt_time(ts)} --> {_fmt_srt_time(te)}", c.text, ""])
                cass_cues.append((ts, te, c.text))

            csrt_path = out / "caption_subtitles.srt"
            csrt_path.write_text("\n".join(csrt_lines), encoding="utf-8")
            caption_ass_path = write_ass_subtitles(cass_cues, out / "caption_subtitles.ass", play_res_x=vw, play_res_y=vh)
            artifacts["caption_srt"] = str(csrt_path)
            artifacts["caption_ass"] = str(caption_ass_path)

        # 2.5 Narration timeline WAV + SRT + ASS + Muxed Narrated MP4
        if self.narrations:
            narr_dur = vid_dur if vid_dur > 0 else (self.narrations[-1].t_end_s + 0.5)
            wav_cues = [(n.t_start_s, Path(n.wav_path)) for n in self.narrations if Path(n.wav_path).exists()]
            if wav_cues:
                master_wav = out / "narration_timeline.wav"
                _, intervals = tts_engine.build_timeline_wav(wav_cues, total_duration_s=narr_dur, out_wav=master_wav)
                artifacts["narration_wav"] = str(master_wav)

                nsrt_lines: list[str] = []
                ass_cues: list[tuple[float, float, str]] = []
                for idx, ((ts, te), n) in enumerate(zip(intervals, self.narrations), start=1):
                    nsrt_lines.extend([str(idx), f"{_fmt_srt_time(ts)} --> {_fmt_srt_time(te)}", n.subtitle, ""])
                    ass_cues.append((ts, te, n.subtitle))
                nsrt_path = out / "narration_subtitles.srt"
                nsrt_path.write_text("\n".join(nsrt_lines), encoding="utf-8")
                nass_path = write_ass_subtitles(ass_cues, out / "narration_subtitles.ass", play_res_x=vw, play_res_y=vh)
                artifacts["narration_srt"] = str(nsrt_path)
                artifacts["narration_ass"] = str(nass_path)

                if mux_audio and has_video and self.video_path is not None:
                    try:
                        narrated_mp4 = out / "demo_narrated.mp4"
                        mux_video_with_narration(
                            video_path=self.video_path,
                            narration_wav=master_wav,
                            out_mp4=narrated_mp4,
                            ass_subtitles_path=nass_path if burn_subtitles else None,
                        )
                        artifacts["narrated_mp4"] = str(narrated_mp4)
                    except Exception as exc:
                        artifacts["narrated_mp4_error"] = str(exc)

        # 2.8 Silent (no-TTS) automatic ASS subtitle burn -> demo_subtitled.mp4
        if burn_subtitles and has_video and self.video_path is not None and "narrated_mp4" not in artifacts:
            ass_to_burn = caption_ass_path
            if ass_to_burn is None and step_clean_cues:
                ass_to_burn = write_ass_subtitles(step_clean_cues, out / "subtitles.ass", play_res_x=vw, play_res_y=vh)
                artifacts["subtitles_ass"] = str(ass_to_burn)
            if ass_to_burn is not None and ass_to_burn.exists():
                try:
                    subtitled_mp4 = out / "demo_subtitled.mp4"
                    burn_subtitles_to_video(
                        video_path=self.video_path,
                        ass_subtitles_path=ass_to_burn,
                        out_mp4=subtitled_mp4,
                    )
                    artifacts["subtitled_mp4"] = str(subtitled_mp4)
                except Exception as exc:
                    artifacts["subtitled_mp4_error"] = str(exc)

        # 3. manual.md
        md_lines = [f"# {self.title}", "", f"> 共记录 {len(self.steps)} 个操作步骤，{len(self.captions)} 条讲解字幕。", ""]
        if self.captions:
            md_lines.extend(["## 讲解脉络", ""])
            for c in self.captions:
                md_lines.append(f"- `{c.t_start_s:05.1f}s` {c.text}")
            md_lines.append("")
        for s in self.steps:
            rel_img = Path(s.annotated_png).relative_to(out).as_posix()
            md_lines.append(f"## 步骤 {s.step}：{s.description}")
            md_lines.append("")
            md_lines.append(f"- 动作：`{s.action}`（时间点 `{s.t_start_s:.1f}s`）")
            md_lines.append("")
            md_lines.append(f"![步骤 {s.step}：{s.description}]({rel_img})")
            md_lines.append("")
        md_path = out / "manual.md"
        md_path.write_text("\n".join(md_lines), encoding="utf-8")
        artifacts["manual_md"] = str(md_path)

        # 4. manual.docx
        if build_docx:
            try:
                from docx import Document
                from docx.enum.text import WD_ALIGN_PARAGRAPH
                from docx.oxml.ns import qn
                from docx.shared import Cm, Pt, RGBColor

                doc = Document()
                normal = doc.styles["Normal"]
                normal.font.name = "Calibri"
                normal.font.size = Pt(10.5)
                normal._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")

                h = doc.add_heading(self.title, level=0)
                for r in h.runs:
                    r.font.name = "微软雅黑"
                    r.font.color.rgb = RGBColor(0x0F, 0x3D, 0x6E)

                meta_txt = f"自动录制实现手册  |  共 {len(self.steps)} 个关键步骤"
                if self.captions:
                    meta_txt += f"  |  {len(self.captions)} 条讲解字幕"
                meta = doc.add_paragraph(meta_txt)
                meta.runs[0].font.color.rgb = RGBColor(0x5A, 0x65, 0x73)

                if self.captions:
                    ch = doc.add_heading("一、全流程讲解脉络", level=1)
                    for r in ch.runs:
                        r.font.name = "微软雅黑"
                    for c in self.captions:
                        p_c = doc.add_paragraph(style="List Bullet")
                        r_ts = p_c.add_run(f"[{c.t_start_s:05.1f}s] ")
                        r_ts.bold = True
                        r_ts.font.color.rgb = RGBColor(0x0F, 0x3D, 0x6E)
                        p_c.add_run(c.text)

                if self.steps:
                    sh_root = doc.add_heading("二、图文操作步骤详解" if self.captions else "操作步骤详解", level=1)
                    for r in sh_root.runs:
                        r.font.name = "微软雅黑"

                for s in self.steps:
                    sh = doc.add_heading(f"步骤 {s.step}：{s.description}", level=2)
                    sh.paragraph_format.keep_with_next = True
                    p_act = doc.add_paragraph(f"操作动作：{s.action}（时间点 {s.t_start_s:.1f}s）")
                    p_act.paragraph_format.space_after = Pt(4)
                    p_img = doc.add_paragraph()
                    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p_img.paragraph_format.keep_with_next = True
                    p_img.add_run().add_picture(s.annotated_png, width=Cm(15.2))
                    p_cap = doc.add_paragraph(f"图 {s.step}  {s.description}")
                    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p_cap.runs[0].font.size = Pt(9)
                    p_cap.runs[0].font.color.rgb = RGBColor(0x5A, 0x65, 0x73)

                docx_path = out / "manual.docx"
                doc.save(docx_path)
                artifacts["manual_docx"] = str(docx_path)
            except Exception as exc:
                artifacts["manual_docx_note"] = f"skipped ({exc})"

        return artifacts

    def stop(
        self,
        build_docx: bool = True,
        mux_audio: bool = True,
        burn_subtitles: bool = True,
    ) -> dict[str, Any]:
        if not self.active:
            return {"active": False, "message": "No active demo session."}

        if self._active_narration_end_mono > time.perf_counter():
            self.wait_narration(extra_s=0.2)

        vid_msg = self._stop_ffmpeg()
        artifacts = self._export_artifacts(
            build_docx=build_docx,
            mux_audio=mux_audio,
            burn_subtitles=burn_subtitles,
        )
        count = len(self.steps)
        ncount = len(self.narrations)
        ccount = len(self.captions)
        title = self.title
        self.active = False
        return {
            "active": False,
            "title": title,
            "capture_scope": self.capture_scope,
            "step_count": count,
            "narration_count": ncount,
            "caption_count": ccount,
            "video": vid_msg or None,
            "artifacts": artifacts,
        }

    def status(self) -> dict[str, Any]:
        return {
            "active": self.active,
            "title": self.title,
            "capture_scope": self.capture_scope,
            "output_dir": str(self.output_dir) if self.output_dir else None,
            "humanize": self.humanize,
            "step_pause_ms": self.step_pause_ms,
            "auto_record_actions": self.auto_record_actions,
            "step_count": len(self.steps),
            "narration_count": len(self.narrations),
            "caption_count": len(self.captions),
            "recording_video": bool(self._ffmpeg_proc and self._ffmpeg_proc.poll() is None),
        }
