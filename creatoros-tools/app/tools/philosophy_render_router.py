"""FastAPI router for Module 2 (Philosophy Shorts) — Smooth Sub-Pixel Auto-Editor, .ass Karaoke & FFmpeg Renderer.

Anti-Jitter & Smooth Cinema Pipeline:
- True 64-bit floating-point sub-pixel Ken Burns (`PIL.Image.resize(..., box=(x0, y0, x1, y1), BICUBIC)`)
  with cosine ease-in-out curves — completely eliminates FFmpeg `zoompan` integer-pixel rounding shake/wobble.
- Static RGBA typography overlays on Intro Beat 1 & Beat 4 so background art glides smoothly while text
  stays 100% motionless and razor-sharp (and letterbox/pinned headers in 1:1 & 16:9 never wobble).
- Stock Video B-roll normalization with gentle slow-motion (`setpts`) instead of abrupt mid-sentence jump loops,
  plus frame-blended `framerate=fps=30` interpolation to eliminate 24fps->30fps 3:2 cadence stutter.
- Overlapping `xfade=transition=fade:duration=0.30` cross-dissolves across Title Card -> 4-Act Body scenes
  with exact telescoping duration compensation so word-level `.ass` karaoke subtitles stay 100% synced.
"""

import json
import logging
import math
import os
import subprocess
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field

from app.db.database import get_connection
from app.tools.media_router import _probe_media
from app.tools.philosophy_project_files import project_file_operation

logger = logging.getLogger("creatoros.philosophy_render")

router = APIRouter(tags=["Module 2: Philosophy Render"])

_TOOLS_DIR = Path(__file__).resolve().parents[2]
_PHIL_ROOT = _TOOLS_DIR.parent / "data" / "media" / "philosophy"
_PHIL_VIDEO = _PHIL_ROOT / "video"
_PHIL_SUBS = _PHIL_ROOT / "subtitles"
_PHIL_IMG = _PHIL_ROOT / "images"

for _d in (_PHIL_VIDEO, _PHIL_SUBS, _PHIL_IMG):
    _d.mkdir(parents=True, exist_ok=True)

FPS = 30
XFADE_DUR = 0.30


class ToolEnvelope(BaseModel):
    status: str = "success"
    tool_name: str
    execution_ms: int
    data: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class RenderPhilosophyRequest(BaseModel):
    project_id: int
    layout_preset: str | None = Field(
        default=None,
        description="fullscreen_9_16 | square_letterbox | wide_letterbox_pinned_title",
    )
    subtitle_style: str | None = Field(
        default=None,
        description="yellow_highlight | cyan_highlight",
    )
    speech_speed: float | None = Field(
        default=None,
        ge=0.85,
        le=1.30,
        description="Tracked speech_speed metadata for the render pass",
    )
    watermark: str | None = None


def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        ["C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arial.ttf"]
        if bold
        else ["C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/segoeui.ttf"]
    )
    for fp in candidates:
        try:
            return ImageFont.truetype(fp, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _wrap_lines(text: str, max_chars: int) -> list[str]:
    words = (text or "").split()
    lines: list[str] = []
    cur = ""
    for w in words:
        test = f"{cur} {w}".strip()
        if len(test) <= max_chars:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _fmt_ass_time(seconds: float) -> str:
    cs_total = max(0, int(round(seconds * 100)))
    hrs, rem = divmod(cs_total, 360_000)
    mins, rem = divmod(rem, 6_000)
    secs, cs = divmod(rem, 100)
    return f"{hrs}:{mins:02d}:{secs:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    return (text or "").replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def generate_ass_subtitles(
    words: list[dict[str, Any]],
    out_path: Path,
    subtitle_style: str = "yellow_highlight",
    layout_preset: str = "fullscreen_9_16",
    time_offset: float = 0.0,
    words_per_line: int = 4,
    watermark: str = "@CreatorOS",
    total_duration: float = 60.0,
) -> Path:
    """Generate a SubStation Alpha (.ass) file with word-level color highlight karaoke."""
    highlight_bgr = "&H00D7FF&" if subtitle_style != "cyan_highlight" else "&HFFE500&"
    margin_v = 190 if layout_preset == "fullscreen_9_16" else 160

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 720
PlayResY: 1280
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Karaoke,Arial,40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,2,2,40,40,{margin_v},1
Style: Watermark,Arial,22,&H80FFFFFF,&H80FFFFFF,&H90000000,&H00000000,-1,0,0,0,100,100,1,0,1,1,0,2,20,20,42,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header.strip()]

    if watermark:
        lines.append(
            f"Dialogue: 0,0:00:00.00,{_fmt_ass_time(total_duration + time_offset + 2.0)},Watermark,,0,0,0,,{_escape_ass_text(watermark)}"
        )

    chunk_size = max(3, min(5, words_per_line))
    for i in range(0, len(words), chunk_size):
        chunk = words[i : i + chunk_size]
        if not chunk:
            continue
        for active_idx, active_w in enumerate(chunk):
            w_start = float(active_w.get("start", 0.0)) + time_offset
            w_end = float(active_w.get("end", w_start + 0.35)) + time_offset
            if w_end <= w_start:
                w_end = w_start + 0.25

            parts = []
            for j, w in enumerate(chunk):
                tok = _escape_ass_text(str(w.get("word", "")).strip())
                if j == active_idx:
                    parts.append(f"{{\\c{highlight_bgr}\\b1}}{tok}{{\\c&H00FFFFFF&}}")
                else:
                    parts.append(tok)
            text_line = " ".join(parts)
            lines.append(
                f"Dialogue: 1,{_fmt_ass_time(w_start)},{_fmt_ass_time(w_end)},Karaoke,,0,0,0,,{text_line}"
            )

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


def _viewport_for_layout(layout_preset: str) -> tuple[int, int, int, int]:
    """Return active viewport `(vx, vy, vw, vh)` inside a 720x1280 frame."""
    if layout_preset == "square_letterbox":
        return 0, (1280 - 720) // 2, 720, 720
    if layout_preset == "wide_letterbox_pinned_title":
        return 0, 410, 720, 405
    return 0, 0, 720, 1280


def _build_base_layout_canvas(layout_preset: str, title_vi: str = "", title_en: str = "") -> Image.Image:
    """Create the static 720x1280 base canvas (including motionless pinned header for 16:9 layout)."""
    canvas = Image.new("RGB", (720, 1280), (6, 8, 12))
    if layout_preset == "wide_letterbox_pinned_title":
        draw = ImageDraw.Draw(canvas)
        f_vi = _load_font(32, bold=True)
        f_en = _load_font(19, bold=False)
        t_vi = (title_vi or "").upper()[:42]
        if t_vi:
            b1 = draw.textbbox((0, 0), t_vi, font=f_vi)
            draw.text(((720 - (b1[2] - b1[0])) // 2, 265), t_vi, fill=(255, 255, 255), font=f_vi)
        if title_en:
            t_en = title_en.upper()[:52]
            b2 = draw.textbbox((0, 0), t_en, font=f_en)
            draw.text(((720 - (b2[2] - b2[0])) // 2, 316), t_en, fill=(255, 215, 0), font=f_en)
    return canvas


def _create_pinned_title_canvas(out_path: Path, title_vi: str, title_en: str) -> Path:
    canvas = _build_base_layout_canvas("wide_letterbox_pinned_title", title_vi, title_en)
    canvas.save(str(out_path), format="JPEG", quality=92)
    return out_path


def _prepare_supersampled_source(src_path: Path, vw: int, vh: int, oversample: int = 2) -> Image.Image:
    """Center-crop and supersample `src_path` to `(vw * oversample, vh * oversample)` using LANCZOS."""
    tw, th = vw * oversample, vh * oversample
    with Image.open(src_path) as im:
        rgb = im.convert("RGB")
        sw, sh = rgb.size
        # Add 8% extra margin on width when panning horizontally so pan never hits edges
        scale = max(tw / max(1, sw), th / max(1, sh))
        nw, nh = max(tw, int(math.ceil(sw * scale))), max(th, int(math.ceil(sh * scale)))
        resized = rgb.resize((nw, nh), Image.Resampling.LANCZOS)
        left = (nw - tw) // 2
        top = (nh - th) // 2
        return resized.crop((left, top, left + tw, top + th))


def _build_centered_text_overlay_rgba(
    vw: int,
    vh: int,
    center_text: str,
    dark_alpha: float = 0.35,
    font_size: int = 42,
    stroke_px: int = 4,
) -> Image.Image:
    """Build a static RGBA layer (dark scrim + centered bold outlined text) for rock-steady Intro titles."""
    scrim_a = max(0, min(255, int(round(dark_alpha * 255))))
    overlay = Image.new("RGBA", (vw, vh), (0, 0, 0, scrim_a))
    draw = ImageDraw.Draw(overlay)

    adj_size = font_size if vh >= 720 else max(28, int(font_size * 0.78))
    font = _load_font(adj_size, bold=True)
    lines = _wrap_lines((center_text or "").upper(), 18 if adj_size >= 42 else 24)[:3]
    line_step = adj_size + 16
    total_h = len(lines) * line_step
    cy = (vh - total_h) // 2

    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font, stroke_width=stroke_px)
        tw = bbox[2] - bbox[0]
        cx = (vw - tw) // 2
        draw.text((cx + 3, cy + 3), line, fill=(0, 0, 0, 230), font=font, stroke_width=stroke_px, stroke_fill=(0, 0, 0, 230))
        draw.text((cx, cy), line, fill=(255, 255, 255, 255), font=font, stroke_width=stroke_px, stroke_fill=(0, 0, 0, 255))
        cy += line_step
    return overlay


def _build_hero_title_overlay_rgba(
    vw: int,
    vh: int,
    title_vi: str,
    title_en: str,
    mood: str,
    dark_alpha: float = 0.42,
) -> Image.Image:
    """Build a static RGBA layer for Beat 4 Hero Title Card so text stays 100% motionless while bg zooms."""
    scrim_a = max(0, min(255, int(round(dark_alpha * 255))))
    overlay = Image.new("RGBA", (vw, vh), (0, 0, 0, scrim_a))
    draw = ImageDraw.Draw(overlay)

    vi_size = 46 if vh >= 720 else 34
    en_size = 25 if vh >= 720 else 20
    f_vi = _load_font(vi_size, bold=True)
    f_en = _load_font(en_size, bold=True)

    vi_rgb = (255, 59, 48) if (mood or "").lower() == "stoic" else (255, 215, 0)
    vi_fill = (*vi_rgb, 255)

    vi_lines = _wrap_lines((title_vi or "").upper(), 18 if vi_size >= 44 else 24)[:3]
    en_lines = _wrap_lines((title_en or "").upper(), 28)[:2] if title_en else []

    vi_step = vi_size + 16
    en_step = en_size + 12
    total_h = len(vi_lines) * vi_step + (18 + len(en_lines) * en_step if en_lines else 0)
    cy = (vh - total_h) // 2

    draw.rectangle([(vw // 2 - 70, cy - 24), (vw // 2 + 70, cy - 19)], fill=vi_fill)

    for line in vi_lines:
        bbox = draw.textbbox((0, 0), line, font=f_vi, stroke_width=4)
        tw = bbox[2] - bbox[0]
        cx = (vw - tw) // 2
        draw.text((cx + 4, cy + 4), line, fill=(0, 0, 0, 235), font=f_vi, stroke_width=4, stroke_fill=(0, 0, 0, 235))
        draw.text((cx, cy), line, fill=vi_fill, font=f_vi, stroke_width=4, stroke_fill=(0, 0, 0, 255))
        cy += vi_step

    if en_lines:
        cy += 14
        for line in en_lines:
            bbox = draw.textbbox((0, 0), line, font=f_en, stroke_width=3)
            tw = bbox[2] - bbox[0]
            cx = (vw - tw) // 2
            draw.text((cx + 3, cy + 3), line, fill=(0, 0, 0, 230), font=f_en, stroke_width=3, stroke_fill=(0, 0, 0, 230))
            draw.text((cx, cy), line, fill=(255, 255, 255, 255), font=f_en, stroke_width=3, stroke_fill=(0, 0, 0, 255))
            cy += en_step

    return overlay


def _compose_static_flash_card(
    bg_path: Path,
    out_path: Path,
    center_text: str,
    layout_preset: str,
    dark_alpha: float = 0.34,
    font_size: int = 44,
    title_vi: str = "",
    title_en: str = "",
) -> Path:
    """Compose one crisp static frame for the Slot Machine Flash Montage."""
    vx, vy, vw, vh = _viewport_for_layout(layout_preset)
    canvas = _build_base_layout_canvas(layout_preset, title_vi, title_en)
    bg_crop = _prepare_supersampled_source(bg_path, vw, vh, oversample=1).convert("RGBA")
    ov = _build_centered_text_overlay_rgba(vw, vh, center_text, dark_alpha=dark_alpha, font_size=font_size, stroke_px=4)
    merged = Image.alpha_composite(bg_crop, ov).convert("RGB")
    canvas.paste(merged, (vx, vy))
    canvas.save(str(out_path), format="JPEG", quality=92)
    return out_path


def _subpixel_ken_burns_box(
    sw: float,
    sh: float,
    motion: str,
    ease: float,
    max_zoom: float = 1.065,
) -> tuple[float, float, float, float]:
    """Compute exact 64-bit float `(x0, y0, x1, y1)` crop box with cosine ease-in-out (zero integer jitter)."""
    m = (motion or "zoom_in").strip().lower()
    if m == "zoom_out":
        z = max_zoom - (max_zoom - 1.0) * ease
        win_w, win_h = sw / z, sh / z
        x0 = (sw - win_w) * 0.5
        y0 = (sh - win_h) * 0.5
    elif m == "pan_left":
        z = max(1.06, max_zoom)
        win_w, win_h = sw / z, sh / z
        x0 = (sw - win_w) * (1.0 - ease)
        y0 = (sh - win_h) * 0.5
    elif m == "pan_right":
        z = max(1.06, max_zoom)
        win_w, win_h = sw / z, sh / z
        x0 = (sw - win_w) * ease
        y0 = (sh - win_h) * 0.5
    else:
        # zoom_in
        z = 1.0 + (max_zoom - 1.0) * ease
        win_w, win_h = sw / z, sh / z
        x0 = (sw - win_w) * 0.5
        y0 = (sh - win_h) * 0.5

    x0 = max(0.0, min(sw - win_w, x0))
    y0 = max(0.0, min(sh - win_h, y0))
    return (x0, y0, min(sw, x0 + win_w), min(sh, y0 + win_h))


def _render_smooth_ken_burns_clip(
    src_path: Path,
    seg_out: Path,
    dur: float,
    camera_motion: str = "zoom_in",
    layout_preset: str = "fullscreen_9_16",
    title_vi: str = "",
    title_en: str = "",
    max_zoom: float = 1.065,
    static_overlay_rgba: Image.Image | None = None,
    fade_in_sec: float = 0.0,
    fade_out_sec: float = 0.0,
) -> bool:
    """Render a jitter-free 30fps MP4 clip using Pillow 64-bit float sub-pixel resampling piped to FFmpeg."""
    total_frames = max(6, int(round(dur * FPS)))
    vx, vy, vw, vh = _viewport_for_layout(layout_preset)
    base_canvas = _build_base_layout_canvas(layout_preset, title_vi, title_en)
    hi_res = _prepare_supersampled_source(src_path, vw, vh, oversample=2)
    sw, sh = float(hi_res.size[0]), float(hi_res.size[1])

    vf_parts: list[str] = []
    if fade_in_sec > 0.01:
        vf_parts.append(f"fade=t=in:st=0:d={fade_in_sec:.2f}")
    if fade_out_sec > 0.01 and dur > fade_out_sec:
        vf_parts.append(f"fade=t=out:st={max(0.0, dur - fade_out_sec):.2f}:d={fade_out_sec:.2f}")
    vf_parts.append("format=yuv420p")
    vf_str = ",".join(vf_parts)

    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        "720x1280",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-vf",
        vf_str,
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "20",
        "-r",
        str(FPS),
        "-pix_fmt",
        "yuv420p",
        "-an",
        seg_out.name,
    ]

    proc = subprocess.Popen(
        cmd,
        cwd=str(_PHIL_VIDEO),
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        assert proc.stdin is not None
        denom = max(1, total_frames - 1)
        is_fullscreen = (vx == 0 and vy == 0 and vw == 720 and vh == 1280)

        for f_idx in range(total_frames):
            t = f_idx / denom
            ease = 0.5 - 0.5 * math.cos(math.pi * t)
            box = _subpixel_ken_burns_box(sw, sh, camera_motion, ease, max_zoom=max_zoom)
            sampled = hi_res.resize((vw, vh), Image.Resampling.BICUBIC, box=box)

            if static_overlay_rgba is not None:
                sampled = Image.alpha_composite(sampled.convert("RGBA"), static_overlay_rgba).convert("RGB")

            if is_fullscreen:
                proc.stdin.write(sampled.tobytes())
            else:
                frame = base_canvas.copy()
                frame.paste(sampled, (vx, vy))
                proc.stdin.write(frame.tobytes())

        proc.stdin.close()
        proc.stdin = None
        _, stderr_bytes = proc.communicate(timeout=120)
    except Exception as exc:
        logger.warning("Smooth Ken Burns pipe failed (%s): %s", seg_out.name, exc)
        proc.kill()
        proc.wait()
        return False

    if proc.returncode != 0:
        logger.warning("Smooth Ken Burns FFmpeg error: %s", stderr_bytes.decode("utf-8", errors="ignore")[-300:])
        return False
    return seg_out.is_file()


def _render_video_broll_segment(
    video_path: Path,
    seg_out: Path,
    dur: float,
    layout_preset: str,
    pinned_bg_path: Path | None = None,
) -> bool:
    """Normalize Stock Video B-roll smoothly:
    - Uses gentle cinematic slow-motion (`setpts`) instead of jarring mid-sentence jump-loops when slightly shorter.
    - Uses frame-blended `framerate=fps=30` to eliminate 24fps->30fps 3:2 cadence judder.
    """
    probe = _probe_media(video_path)
    src_dur = float(probe.get("duration_sec") or 0.0)

    # Smooth duration adaptation: avoid abrupt loop jump back to frame 0 mid-scene whenever possible
    need_loop = False
    pts_mult = 1.0
    if 0.6 < src_dur < dur:
        ratio = dur / src_dur
        if ratio <= 1.85:
            pts_mult = min(1.85, ratio * 1.03)
        else:
            pts_mult = 1.30
            need_loop = True
    elif src_dur <= 0.6:
        need_loop = True

    pts_filter = f"setpts={pts_mult:.3f}*PTS," if pts_mult > 1.01 else ""
    smooth_fps = f"{pts_filter}framerate=fps={FPS}:interp_start=15:interp_end=240:scene=100"

    input_loop_args = ["-stream_loop", "-1"] if need_loop else []

    if layout_preset == "wide_letterbox_pinned_title" and pinned_bg_path and pinned_bg_path.is_file():
        cmd = [
            "ffmpeg",
            "-y",
            "-loop",
            "1",
            "-t",
            f"{dur:.2f}",
            "-i",
            str(pinned_bg_path),
            *input_loop_args,
            "-i",
            str(video_path),
            "-filter_complex",
            f"[1:v]scale=720:405:force_original_aspect_ratio=increase,crop=720:405,{smooth_fps}[fg];"
            f"[0:v]fps={FPS}[bg];"
            "[bg][fg]overlay=0:410:shortest=1,format=yuv420p[vout]",
            "-map",
            "[vout]",
            "-t",
            f"{dur:.2f}",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-r",
            str(FPS),
            "-pix_fmt",
            "yuv420p",
            "-an",
            seg_out.name,
        ]
    else:
        if layout_preset == "square_letterbox":
            vf = (
                f"scale=720:720:force_original_aspect_ratio=increase,crop=720:720,"
                f"pad=720:1280:0:280:color=0x06080C,{smooth_fps},format=yuv420p"
            )
        else:
            vf = f"scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,{smooth_fps},format=yuv420p"
        cmd = [
            "ffmpeg",
            "-y",
            *input_loop_args,
            "-i",
            str(video_path),
            "-t",
            f"{dur:.2f}",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-r",
            str(FPS),
            "-pix_fmt",
            "yuv420p",
            "-an",
            seg_out.name,
        ]

    proc = subprocess.run(cmd, cwd=str(_PHIL_VIDEO), capture_output=True, text=True, timeout=120, check=False)
    return proc.returncode == 0 and seg_out.is_file()


def _crossfade_clips(
    clips_with_timeline_dur: list[tuple[Path, float]],
    out_mp4: Path,
    xfade_dur: float = XFADE_DUR,
) -> bool:
    """Join `(clip_path, timeline_dur)` segments with smooth optical `xfade` cross-dissolves.

    Each clip `0 .. N-2` was rendered with physical duration `timeline_dur + xfade_dur`,
    so `offset` telescopes cleanly (`sum(timeline_dur_0 .. timeline_dur_k)`) with zero drift.
    """
    if not clips_with_timeline_dur:
        return False
    if len(clips_with_timeline_dur) == 1:
        src = clips_with_timeline_dur[0][0]
        if src != out_mp4:
            out_mp4.write_bytes(src.read_bytes())
        return out_mp4.is_file()

    cmd = ["ffmpeg", "-y"]
    for cp, _ in clips_with_timeline_dur:
        cmd.extend(["-i", cp.name])

    filter_chains: list[str] = []
    cum_offset = 0.0
    prev_label = "[0:v]"

    for idx in range(1, len(clips_with_timeline_dur)):
        cum_offset += clips_with_timeline_dur[idx - 1][1]
        out_label = "[vout]" if idx == len(clips_with_timeline_dur) - 1 else f"[vx{idx}]"
        filter_chains.append(
            f"{prev_label}[{idx}:v]xfade=transition=fade:duration={xfade_dur:.2f}:offset={cum_offset:.2f}{out_label}"
        )
        prev_label = out_label

    cmd.extend(
        [
            "-filter_complex",
            ";".join(filter_chains),
            "-map",
            "[vout]",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-r",
            str(FPS),
            "-pix_fmt",
            "yuv420p",
            "-an",
            out_mp4.name,
        ]
    )
    proc = subprocess.run(cmd, cwd=str(_PHIL_VIDEO), capture_output=True, text=True, timeout=180, check=False)
    return proc.returncode == 0 and out_mp4.is_file()


def _build_smooth_intro(
    project_id: int,
    hook_prefix: str,
    hook_teasers: list[str],
    hook_bg_paths: list[Path],
    hero_bg_path: Path,
    title_vi: str,
    title_en: str,
    mood: str,
    layout: str,
    has_body_after: bool,
    temp_files: list[Path],
) -> tuple[list[Path], tuple[Path, float] | None, float, int, float, int]:
    """Build smooth, shake-free Intro:
    - Pre-Hero clips (`concat`): Beat 1 (1.25s smooth sub-pixel bg zoom + steady Hook Prefix)
      + Beat 2 (rhythmic 0.20s/card Slot Machine Flash Montage ending with smooth 0.18s dip-to-black).
    - Hero Title Card (`(hero_mp4, 1.65)`): smooth 0.30s fade-in from Beat Drop + 64-bit sub-pixel bg zoom
      under rock-steady Bilingual Title, with `+ XFADE_DUR` tail handle so it cross-dissolves into Act 1!
    """
    pre_hero_clips: list[Path] = []
    cur_dur = 0.0
    _, _, vw, vh = _viewport_for_layout(layout)
    lead_bg = hook_bg_paths[0] if hook_bg_paths else hero_bg_path

    # --- BEAT 1 (0.0s – 1.25s): Smooth sub-pixel bg zoom + rock-steady Hook Prefix text ---
    beat1_mp4 = _PHIL_VIDEO / f"proj_{project_id}_intro_b1.mp4"
    temp_files.append(beat1_mp4)
    b1_overlay = _build_centered_text_overlay_rgba(vw, vh, hook_prefix, dark_alpha=0.36, font_size=42, stroke_px=4)
    if _render_smooth_ken_burns_clip(
        src_path=lead_bg,
        seg_out=beat1_mp4,
        dur=1.25,
        camera_motion="zoom_in",
        layout_preset=layout,
        title_vi=title_vi,
        title_en=title_en,
        max_zoom=1.045,
        static_overlay_rgba=b1_overlay,
        fade_in_sec=0.22,
    ):
        pre_hero_clips.append(beat1_mp4)
        cur_dur += 1.25

    shutter_delay_ms = int(round(cur_dur * 1000))

    # --- BEAT 2 (1.25s – ~2.85s): Comfortable 0.20s/card Flash Montage + smooth 0.18s dip-to-black ---
    flash_dur = 0.0
    if hook_bg_paths:
        n_hooks = min(8, len(hook_bg_paths))
        per_frame = 0.20  # Exact 6 frames @ 30fps — crisp rhythm without eye-fatiguing strobe
        flash_lines: list[str] = []
        last_flash_img: Path | None = None

        for idx in range(n_hooks):
            bg_p = hook_bg_paths[idx]
            teaser_txt = hook_teasers[idx] if idx < len(hook_teasers) else title_vi
            card_p = _PHIL_IMG / f"proj_{project_id}_intro_flash_{idx + 1:02d}.jpg"
            temp_files.append(card_p)
            _compose_static_flash_card(
                bg_path=bg_p,
                out_path=card_p,
                center_text=teaser_txt,
                layout_preset=layout,
                dark_alpha=0.34,
                font_size=44,
                title_vi=title_vi,
                title_en=title_en,
            )
            flash_lines.append(f"file '../images/{card_p.name}'")
            flash_lines.append(f"duration {per_frame:.2f}")
            flash_dur += per_frame
            last_flash_img = card_p

        if last_flash_img is not None:
            flash_lines.append(f"file '../images/{last_flash_img.name}'")
            flash_txt = _PHIL_VIDEO / f"proj_{project_id}_intro_flash.txt"
            flash_txt.write_text("\n".join(flash_lines), encoding="utf-8")
            temp_files.append(flash_txt)

            beat2_mp4 = _PHIL_VIDEO / f"proj_{project_id}_intro_b2.mp4"
            temp_files.append(beat2_mp4)
            fade_out_st = max(0.0, flash_dur - 0.18)
            b2_proc = subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    flash_txt.name,
                    "-vf",
                    f"fps={FPS},scale=720:1280,fade=t=out:st={fade_out_st:.2f}:d=0.18,format=yuv420p",
                    "-t",
                    f"{flash_dur:.2f}",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "fast",
                    "-crf",
                    "20",
                    "-r",
                    str(FPS),
                    "-pix_fmt",
                    "yuv420p",
                    "-an",
                    beat2_mp4.name,
                ],
                cwd=str(_PHIL_VIDEO),
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            if b2_proc.returncode == 0 and beat2_mp4.is_file():
                pre_hero_clips.append(beat2_mp4)
                cur_dur += flash_dur
            else:
                flash_dur = 0.0

    drop_delay_ms = int(round(cur_dur * 1000))

    # --- BEAT 3 & 4: Clean Beat Drop fade-in (NO camera shake!) + Sub-Pixel Hero Title Card ---
    hero_timeline_dur = 1.65
    hero_phys_dur = hero_timeline_dur + (XFADE_DUR if has_body_after else 0.0)
    beat4_mp4 = _PHIL_VIDEO / f"proj_{project_id}_intro_b4.mp4"
    temp_files.append(beat4_mp4)
    hero_overlay = _build_hero_title_overlay_rgba(vw, vh, title_vi, title_en, mood, dark_alpha=0.42)

    hero_clip_tuple: tuple[Path, float] | None = None
    if _render_smooth_ken_burns_clip(
        src_path=hero_bg_path,
        seg_out=beat4_mp4,
        dur=hero_phys_dur,
        camera_motion="zoom_in",
        layout_preset=layout,
        title_vi=title_vi,
        title_en=title_en,
        max_zoom=1.055,
        static_overlay_rgba=hero_overlay,
        fade_in_sec=0.30,
    ):
        hero_clip_tuple = (beat4_mp4, hero_timeline_dur)
        cur_dur += hero_timeline_dur

    return pre_hero_clips, hero_clip_tuple, round(cur_dur, 2), shutter_delay_ms, round(flash_dur, 2), drop_delay_ms


@router.post("/tools/philosophy/render", response_model=ToolEnvelope)
@project_file_operation(lambda payload: payload.project_id)
def render_philosophy_short(payload: RenderPhilosophyRequest) -> ToolEnvelope:
    """Render full shake-free Philosophy Short MP4 with 64-bit sub-pixel Ken Burns & smooth xfade transitions."""
    start = time.perf_counter()
    warnings: list[str] = []
    temp_files: list[Path] = []

    with get_connection() as conn:
        row = conn.execute("SELECT * FROM philosophy_projects WHERE id = ?", (payload.project_id,)).fetchone()
    if not row:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="error",
            tool_name="render_philosophy_short",
            execution_ms=elapsed_ms,
            error=f"project_id {payload.project_id} not found",
        )

    voice_path = Path(row["voice_path"] or "")
    if not voice_path.is_file():
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="error",
            tool_name="render_philosophy_short",
            execution_ms=elapsed_ms,
            error="Voice MP3 missing. Run /tools/philosophy/tts first.",
        )

    layout = payload.layout_preset or row["layout_preset"] or "fullscreen_9_16"
    sub_style = payload.subtitle_style or row["subtitle_style"] or "yellow_highlight"
    watermark = payload.watermark or os.getenv("CHANNEL_WATERMARK", "@CreatorOS")
    mood = (row["mood"] or "contemplative").strip().lower()

    with get_connection() as conn:
        conn.execute(
            "UPDATE philosophy_projects SET status = 'RENDERING', layout_preset = ?, subtitle_style = ? WHERE id = ?",
            (layout, sub_style, payload.project_id),
        )

    voice_probe = _probe_media(voice_path)
    voice_dur = max(2.0, float(voice_probe.get("duration_sec") or 10.0))

    storyboard = json.loads(row["storyboard_json"] or "{}")
    raw_hooks = storyboard.get("hook_images") or storyboard.get("hook_frames") or []
    hook_bg_paths = [Path(p) for p in raw_hooks if Path(p).is_file()]
    hook_teasers = storyboard.get("hook_teasers") or json.loads(row["hook_teasers_json"] or "[]")
    hook_prefix = storyboard.get("hook_prefix") or row["hook_prefix"] or "Hôm nay chúng ta nói về..."

    hero_bg_str = storyboard.get("title_card_image") or storyboard.get("title_card_path") or ""
    hero_bg = Path(hero_bg_str)
    scenes = storyboard.get("scenes") or []

    if not hero_bg.is_file():
        if hook_bg_paths:
            hero_bg = hook_bg_paths[-1]
        else:
            for sc in scenes:
                cand = Path(sc.get("asset_path") or sc.get("image_path") or "")
                if cand.is_file() and cand.suffix.lower() in (".jpg", ".jpeg", ".png"):
                    hero_bg = cand
                    break

    valid_scenes = [
        sc for sc in scenes if Path(sc.get("asset_path") or sc.get("image_path") or "").is_file()
    ]
    has_body = bool(valid_scenes or hero_bg.is_file())

    pre_hero_clips: list[Path] = []
    xfade_Flow_clips: list[tuple[Path, float]] = []
    intro_dur = 0.0
    shutter_delay_ms = 1250
    flash_dur = 1.6
    drop_delay_ms = 2850

    if hero_bg.is_file() or hook_bg_paths:
        if not hero_bg.is_file():
            hero_bg = hook_bg_paths[0]
        pre_hero_clips, hero_tuple, intro_dur, shutter_delay_ms, flash_dur, drop_delay_ms = _build_smooth_intro(
            project_id=payload.project_id,
            hook_prefix=hook_prefix,
            hook_teasers=hook_teasers,
            hook_bg_paths=hook_bg_paths,
            hero_bg_path=hero_bg,
            title_vi=row["title_vi"],
            title_en=row["title_en"],
            mood=mood,
            layout=layout,
            has_body_after=has_body,
            temp_files=temp_files,
        )
        if hero_tuple is not None:
            xfade_Flow_clips.append(hero_tuple)
    else:
        warnings.append("No real Intro images available; skipping Intro")

    # 2. Body scenes (sub-pixel Ken Burns for images + smooth slow-mo/interpolated B-roll for videos)
    pinned_bg: Path | None = None
    if layout == "wide_letterbox_pinned_title":
        pinned_bg = _PHIL_IMG / f"proj_{payload.project_id}_pinned_bg.jpg"
        _create_pinned_title_canvas(pinned_bg, row["title_vi"], row["title_en"])
        temp_files.append(pinned_bg)

    video_broll_count = 0
    image_scene_count = 0
    if valid_scenes:
        per_scene = round(voice_dur / len(valid_scenes), 2)
        n_valid = len(valid_scenes)
        for idx, sc in enumerate(valid_scenes, start=1):
            sp = Path(sc.get("asset_path") or sc.get("image_path") or "")
            raw_span = round(float(sc.get("end_time") or 0.0) - float(sc.get("start_time") or 0.0), 2)
            timeline_dur = raw_span if raw_span > 1.0 else per_scene
            is_last_scene = (idx == n_valid)
            # Add XFADE_DUR tail handle to all clips except final, and +0.55s tail breathe on final clip
            phys_dur = timeline_dur + (0.55 if is_last_scene else XFADE_DUR)

            seg_out = _PHIL_VIDEO / f"proj_{payload.project_id}_seg_{idx:02d}.mp4"
            temp_files.append(seg_out)

            mtype = (sc.get("media_type") or "").lower()
            is_video = mtype == "video" or sp.suffix.lower() in (".mp4", ".mov", ".webm")

            if is_video:
                ok = _render_video_broll_segment(sp, seg_out, phys_dur, layout, pinned_bg)
                if ok:
                    xfade_Flow_clips.append((seg_out, timeline_dur))
                    video_broll_count += 1
                    continue
                warnings.append(f"B-roll video scene {idx} failed, falling back")
            else:
                ok = _render_smooth_ken_burns_clip(
                    src_path=sp,
                    seg_out=seg_out,
                    dur=phys_dur,
                    camera_motion=sc.get("camera_motion", "zoom_in"),
                    layout_preset=layout,
                    title_vi=row["title_vi"],
                    title_en=row["title_en"],
                    max_zoom=1.065,
                )
                if ok:
                    xfade_Flow_clips.append((seg_out, timeline_dur))
                    image_scene_count += 1
                    continue
                warnings.append(f"Image scene {idx} failed to render")

    if (video_broll_count + image_scene_count) == 0 and hero_bg.is_file():
        fb_seg = _PHIL_VIDEO / f"proj_{payload.project_id}_seg_fb.mp4"
        temp_files.append(fb_seg)
        if _render_smooth_ken_burns_clip(
            src_path=hero_bg,
            seg_out=fb_seg,
            dur=voice_dur + 0.55,
            camera_motion="zoom_in",
            layout_preset=layout,
            title_vi=row["title_vi"],
            title_en=row["title_en"],
            max_zoom=1.06,
        ):
            xfade_Flow_clips.append((fb_seg, voice_dur))
            image_scene_count += 1

    # Cross-dissolve Hero Title Card -> Scene 1 -> Scene 2 -> ... -> Scene N
    flow_mp4 = _PHIL_VIDEO / f"proj_{payload.project_id}_flow.mp4"
    temp_files.append(flow_mp4)
    master_segments: list[Path] = list(pre_hero_clips)

    if xfade_Flow_clips:
        if _crossfade_clips(xfade_Flow_clips, flow_mp4, xfade_dur=XFADE_DUR):
            master_segments.append(flow_mp4)
        else:
            warnings.append("xfade pass fell back to clean concat")
            master_segments.extend(cp for cp, _ in xfade_Flow_clips)

    master_concat = _PHIL_VIDEO / f"proj_{payload.project_id}_master_concat.txt"
    master_concat.write_text("\n".join(f"file '{clip.name}'" for clip in master_segments), encoding="utf-8")
    temp_files.append(master_concat)

    # 3. Generate .ass word-level karaoke subtitles
    words: list[dict[str, Any]] = []
    wt_path = Path(row["word_timestamps_path"] or "")
    if wt_path.is_file():
        words = (json.loads(wt_path.read_text(encoding="utf-8")) or {}).get("words") or []
    if not words:
        tokens = (row["full_narration"] or row["title_vi"] or "").split()
        if tokens:
            step = voice_dur / len(tokens)
            words = [
                {"word": t, "start": round(i * step, 3), "end": round((i + 1) * step, 3)}
                for i, t in enumerate(tokens)
            ]

    ass_path = _PHIL_SUBS / f"proj_{payload.project_id}.ass"
    generate_ass_subtitles(
        words=words,
        out_path=ass_path,
        subtitle_style=sub_style,
        layout_preset=layout,
        time_offset=round(intro_dur, 2),
        watermark=watermark,
        total_duration=voice_dur,
    )

    local_ass = _PHIL_VIDEO / f"proj_{payload.project_id}.ass"
    local_ass.write_text(ass_path.read_text(encoding="utf-8"), encoding="utf-8")
    temp_files.append(local_ass)

    total_dur = round(intro_dur + voice_dur + 0.5, 2)
    out_video = _PHIL_VIDEO / f"philosophy_proj_{payload.project_id}.mp4"

    # 4. Master pass: Clean unified 35mm grading (NO boiling temporal chroma noise!) + .ass + audio mix + smooth fade-out
    audio_plan = json.loads(row["audio_plan_json"] or "{}")
    bgm_path = Path(audio_plan.get("bgm_path") or "")
    shutter_path = Path(audio_plan.get("shutter_sfx") or "")
    drop_path = Path(audio_plan.get("drop_sfx") or "")

    voice_delay_ms = int(round(intro_dur * 1000))
    end_fade_st = max(0.0, total_dur - 0.40)

    def _run_master_ffmpeg(with_ass: bool) -> subprocess.CompletedProcess:
        vf = "eq=contrast=1.03:saturation=0.93:brightness=-0.01,vignette=PI/5"
        if with_ass:
            vf += f",ass='{local_ass.name}'"
        vf += f",fade=t=out:st={end_fade_st:.2f}:d=0.40,format=yuv420p"

        cmd = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", master_concat.name, "-i", str(voice_path)]
        filter_parts = [f"[1:a]adelay={voice_delay_ms}|{voice_delay_ms},volume=1.0[voice]"]
        mix_labels = ["[voice]"]
        next_idx = 2

        if shutter_path.is_file() and hook_bg_paths and flash_dur > 0:
            cmd.extend(["-stream_loop", "-1", "-i", str(shutter_path)])
            filter_parts.append(
                f"[{next_idx}:a]atrim=0:{flash_dur:.2f},asetpts=PTS-STARTPTS,"
                f"afade=t=out:st={max(0.0, flash_dur - 0.15):.2f}:d=0.15,"
                f"adelay={shutter_delay_ms}|{shutter_delay_ms},volume=0.40[shutter]"
            )
            mix_labels.append("[shutter]")
            next_idx += 1

        if drop_path.is_file() and intro_dur > 0:
            cmd.extend(["-i", str(drop_path)])
            filter_parts.append(f"[{next_idx}:a]adelay={drop_delay_ms}|{drop_delay_ms},volume=0.55[drop]")
            mix_labels.append("[drop]")
            next_idx += 1

        if bgm_path.is_file():
            cmd.extend(["-stream_loop", "-1", "-i", str(bgm_path)])
            fade_out_st = max(0.0, total_dur - 2.0)
            filter_parts.append(
                f"[{next_idx}:a]volume=0.12,afade=t=in:st=0:d=1.2,afade=t=out:st={fade_out_st}:d=2[bgm]"
            )
            mix_labels.append("[bgm]")
            next_idx += 1

        if len(mix_labels) > 1:
            filter_parts.append(
                f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=longest:dropout_transition=2,dynaudnorm[aout]"
            )
        else:
            filter_parts.append("[voice]dynaudnorm[aout]")

        cmd.extend(
            [
                "-filter_complex",
                ";".join(filter_parts),
                "-map",
                "0:v",
                "-map",
                "[aout]",
                "-vf",
                vf,
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                "20",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                "-t",
                str(total_dur),
                out_video.name,
            ]
        )
        return subprocess.run(cmd, cwd=str(_PHIL_VIDEO), capture_output=True, text=True, timeout=240, check=False)

    proc = _run_master_ffmpeg(with_ass=True)
    if proc.returncode != 0:
        warnings.append("ASS subtitle burn-in failed, falling back to clean video")
        proc = _run_master_ffmpeg(with_ass=False)

    for tf in temp_files:
        tf.unlink(missing_ok=True)

    if proc.returncode != 0:
        with get_connection() as conn:
            conn.execute("UPDATE philosophy_projects SET status = 'DRAFT' WHERE id = ?", (payload.project_id,))
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="error",
            tool_name="render_philosophy_short",
            execution_ms=elapsed_ms,
            error=f"FFmpeg render error: {(proc.stderr or '')[-400:]}",
        )

    probe = _probe_media(out_video)
    final_status = "PENDING_REVIEW" if (probe["file_size_bytes"] > 0 and probe["duration_sec"] > 0) else "DRAFT"
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE philosophy_projects
            SET ass_path = ?, video_path = ?, duration_sec = ?, status = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (str(ass_path), str(out_video), probe.get("duration_sec", 0.0), final_status, payload.project_id),
        )

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success" if final_status == "PENDING_REVIEW" else "error",
        tool_name="render_philosophy_short",
        execution_ms=elapsed_ms,
        data={
            "project_id": payload.project_id,
            "video_path": str(out_video),
            "ass_path": str(ass_path),
            "intro_duration_sec": intro_dur,
            "duration_sec": probe.get("duration_sec", 0.0),
            "file_size_bytes": probe.get("file_size_bytes", 0),
            "streams": probe.get("streams", []),
            "image_scenes_rendered": image_scene_count,
            "video_broll_scenes_rendered": video_broll_count,
            "status": final_status,
        },
        warnings=warnings,
    )
