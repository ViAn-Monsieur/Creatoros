"""FastAPI router for Phase 5 Media Production tools.

Provides:
- GET  /tools/db/contents-for-media: Fetch contents needing video/podcast rendering.
- POST /tools/media/tts: Synthesize Vietnamese speech MP3 using edge-tts.
- POST /tools/media/srt: Generate timestamped SRT subtitles using faster-whisper (CPU int8, freed immediately).
- POST /tools/media/video: Render 720x1280 MP4 video with FFmpeg (images + audio + burned SRT).
- POST /tools/media/podcast: Concatenate podcast intro + segments + outro into a single MP3.
"""

import asyncio
import gc
import hashlib
import io
import json
import logging
import re
import subprocess
import time
from pathlib import Path
from typing import Any

import requests
from fastapi import APIRouter, Query
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field

from app.core.config import REQUEST_TIMEOUT, USER_AGENT
from app.core.security import validate_public_http_url
from app.db.database import get_connection

logger = logging.getLogger("creatoros.media_tools")

router = APIRouter(tags=["Media Tools"])

_TOOLS_DIR = Path(__file__).resolve().parents[2]
_MEDIA_ROOT = _TOOLS_DIR.parent / "data" / "media"
_AUDIO_DIR = _MEDIA_ROOT / "audio"
_VIDEO_DIR = _MEDIA_ROOT / "video"
_SUB_DIR = _MEDIA_ROOT / "subtitles"
_IMG_DIR = _MEDIA_ROOT / "images"

for _d in (_AUDIO_DIR, _VIDEO_DIR, _SUB_DIR, _IMG_DIR):
    _d.mkdir(parents=True, exist_ok=True)


class ToolEnvelope(BaseModel):
    status: str = "success"
    tool_name: str
    execution_ms: int
    data: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class TTSRequest(BaseModel):
    run_id: str
    content_id: int | None = None
    text: str = Field(..., min_length=5)
    voice: str = Field(default="vi-VN-HoaiMyNeural")
    output_name: str | None = None


class SRTRequest(BaseModel):
    run_id: str
    content_id: int | None = None
    audio_path: str
    model_size: str = Field(default="base", description="tiny | base | small")


class VideoRenderRequest(BaseModel):
    run_id: str
    content_id: int
    title: str = "CreatorOS News"
    audio_path: str
    srt_path: str | None = None
    image_urls: list[str] = Field(default_factory=list)


class PodcastRenderRequest(BaseModel):
    run_id: str
    content_ids: list[int] = Field(default_factory=list)
    voice: str = Field(default="vi-VN-HoaiMyNeural")


def _probe_media(path: Path) -> dict[str, Any]:
    """Inspect media file using ffprobe to verify integrity, size, and duration."""
    if not path.exists():
        return {"exists": False, "file_size_bytes": 0, "duration_sec": 0.0, "streams": []}

    size_bytes = path.stat().st_size
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
        info = json.loads(proc.stdout or "{}")
        duration = float((info.get("format") or {}).get("duration") or 0.0)
        streams = [s.get("codec_type") for s in (info.get("streams") or [])]
        return {
            "exists": True,
            "file_size_bytes": size_bytes,
            "duration_sec": round(duration, 2),
            "streams": streams,
        }
    except Exception as exc:
        logger.warning("ffprobe failed for %s: %s", path, exc)
        return {"exists": True, "file_size_bytes": size_bytes, "duration_sec": 0.0, "streams": []}


def _record_asset(
    run_id: str,
    content_id: int | None,
    asset_type: str,
    file_path: Path,
    probe: dict[str, Any],
) -> int:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO workflow_runs (run_id, workflow_name, status)
            VALUES (?, 'WF-04 Media Production', 'RUNNING')
            ON CONFLICT(run_id) DO NOTHING
            """,
            (run_id,),
        )
        cur = conn.execute(
            """
            INSERT INTO media_assets (run_id, content_id, asset_type, file_path, duration_sec, file_size_bytes)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                content_id,
                asset_type,
                str(file_path),
                probe.get("duration_sec", 0.0),
                probe.get("file_size_bytes", 0),
            ),
        )
        return cur.lastrowid


def _format_srt_timestamp(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hrs, rem = divmod(ms_total, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def _create_fallback_card(title: str, out_path: Path) -> Path:
    """Create a clean 720x1280 dark card with title text using Pillow."""
    img = Image.new("RGB", (720, 1280), color=(18, 28, 46))
    draw = ImageDraw.Draw(img)

    # Subtle accent bar
    draw.rectangle([(60, 420), (180, 430)], fill=(56, 189, 248))

    try:
        font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 38)
        small_font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 24)
    except OSError:
        font = ImageFont.load_default()
        small_font = font

    draw.text((60, 360), "CREATOROS NEWS", fill=(56, 189, 248), font=small_font)

    words = (title or "CreatorOS News").split()
    lines: list[str] = []
    cur = ""
    for w in words:
        test = f"{cur} {w}".strip()
        if len(test) <= 28:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)

    y = 460
    for line in lines[:6]:
        draw.text((60, y), line, fill=(241, 245, 249), font=font)
        y += 54

    img.save(str(out_path), format="JPEG", quality=90)
    return out_path


def _decorate_image_for_reel(im: Image.Image, title: str, out_path: Path) -> Path:
    """Resize/crop image to 720x1280 and add a sleek top title banner."""
    target_w, target_h = 720, 1280
    rgb = im.convert("RGB")
    src_w, src_h = rgb.size
    scale = max(target_w / src_w, target_h / src_h)
    new_w, new_h = int(src_w * scale), int(src_h * scale)
    resized = rgb.resize((new_w, new_h), Image.Resampling.LANCZOS)
    left = (new_w - target_w) // 2
    top = (new_h - target_h) // 2
    cropped = resized.crop((left, top, left + target_w, top + target_h)).convert("RGBA")

    # Semi-transparent top banner for Vietnamese title legibility
    overlay = Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.rectangle([(0, 0), (target_w, 290)], fill=(12, 18, 32, 195))
    draw.rectangle([(44, 42), (164, 48)], fill=(56, 189, 248, 255))

    try:
        font = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", 32)
        small_font = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", 19)
    except OSError:
        try:
            font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 32)
            small_font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 19)
        except OSError:
            font = ImageFont.load_default()
            small_font = font

    draw.text((44, 58), "CREATOROS NEWS", fill=(56, 189, 248, 255), font=small_font)

    words = (title or "CreatorOS News").split()
    lines: list[str] = []
    cur = ""
    for w in words:
        test = f"{cur} {w}".strip()
        if len(test) <= 34:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)

    y = 95
    for line in lines[:4]:
        draw.text((44, y), line, fill=(248, 250, 252, 255), font=font)
        y += 42

    combined = Image.alpha_composite(cropped, overlay).convert("RGB")
    combined.save(str(out_path), format="JPEG", quality=90)
    return out_path


def _prepare_images(image_urls: list[str], content_id: int, title: str) -> list[Path]:
    """Download up to 3 high-res unique images (SSRF-safe) or generate a Pillow fallback card."""
    paths: list[Path] = []
    seen_hashes: set[str] = set()
    for idx, url in enumerate(image_urls[:6], start=1):
        if len(paths) >= 3:
            break
        try:
            ok, _reason = validate_public_http_url(url)
            if not ok:
                continue
            resp = requests.get(
                url,
                headers={"User-Agent": USER_AGENT},
                timeout=REQUEST_TIMEOUT,
            )
            resp.raise_for_status()
            if not resp.headers.get("Content-Type", "").startswith("image/"):
                continue
            raw_bytes = resp.content
            if len(raw_bytes) < 4096 or len(raw_bytes) > 10 * 1024 * 1024:
                continue
            digest = hashlib.sha256(raw_bytes).hexdigest()[:12]
            if digest in seen_hashes:
                continue

            with Image.open(io.BytesIO(raw_bytes)) as im:
                w, h = im.size
                if w < 300 or h < 200:
                    continue
                img_path = _IMG_DIR / f"content_{content_id}_{idx}_{digest}.jpg"
                _decorate_image_for_reel(im, title, img_path)

            seen_hashes.add(digest)
            paths.append(img_path)
        except Exception as exc:
            logger.warning("Skipping image %s: %s", url, exc)

    if not paths:
        fallback = _IMG_DIR / f"content_{content_id}_card.jpg"
        paths.append(_create_fallback_card(title, fallback))
    return paths


@router.get("/tools/db/contents-for-media", response_model=ToolEnvelope)
def get_contents_for_media(
    limit: int = Query(default=5, ge=1, le=20),
    only_pending: bool = Query(default=True),
) -> ToolEnvelope:
    """Fetch contents joined with raw article images for WF-04 Media Production."""
    start = time.perf_counter()
    where_sql = (
        "WHERE NOT EXISTS (SELECT 1 FROM media_assets m WHERE m.content_id = c.id AND m.asset_type = 'video')"
        if only_pending
        else ""
    )

    query = f"""
        SELECT
            c.id AS content_id,
            c.run_id,
            c.title,
            c.video_script_json,
            c.podcast_segment,
            r.image_urls_json
        FROM contents c
        LEFT JOIN articles_selected s ON c.selected_article_id = s.id
        LEFT JOIN articles_raw r ON s.raw_article_id = r.id
        {where_sql}
        ORDER BY c.id DESC
        LIMIT ?
    """
    with get_connection() as conn:
        rows = conn.execute(query, (limit,)).fetchall()

    items = []
    for row in rows:
        script = json.loads(row["video_script_json"] or "[]")
        narration = " ".join(
            str(scene.get("narration", "")).strip()
            for scene in script
            if isinstance(scene, dict) and scene.get("narration")
        ).strip()
        if not narration:
            narration = row["podcast_segment"] or row["title"]

        items.append(
            {
                "content_id": row["content_id"],
                "run_id": row["run_id"],
                "title": row["title"],
                "narration_text": narration,
                "podcast_segment": row["podcast_segment"] or "",
                "image_urls": json.loads(row["image_urls_json"] or "[]"),
            }
        )

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="get_contents_for_media",
        execution_ms=elapsed_ms,
        data={"count": len(items), "contents": items},
    )


async def _synthesize_tts_with_retry(text: str, out_path: Path, voice: str, retries: int = 2) -> str:
    """Synthesize Vietnamese speech with edge-tts (fast timeout) and automatic gTTS fallback.

    Returns the engine name used ('edge-tts' or 'gtts').
    """
    import edge_tts

    last_exc: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            comm = edge_tts.Communicate(text.strip(), voice=voice)
            await asyncio.wait_for(comm.save(str(out_path)), timeout=12.0)
            if out_path.exists() and out_path.stat().st_size > 0:
                return "edge-tts"
        except Exception as exc:
            last_exc = exc
            logger.warning("edge-tts attempt %s/%s failed (%s): %s", attempt, retries, voice, exc)
            if out_path.exists() and out_path.stat().st_size == 0:
                out_path.unlink(missing_ok=True)
            await asyncio.sleep(0.5)

    # Automatic fallback to gTTS (HTTP REST, immune to Edge-TTS WebSocket throttling)
    try:
        from gtts import gTTS

        logger.info("Falling back to gTTS (vi) for %s", out_path.name)
        tts = gTTS(text=text.strip(), lang="vi", slow=False)
        await asyncio.to_thread(tts.save, str(out_path))
        if out_path.exists() and out_path.stat().st_size > 0:
            return "gtts"
    except Exception as gtts_exc:
        logger.error("gTTS fallback also failed: %s", gtts_exc)
        raise gtts_exc from last_exc

    if last_exc:
        raise last_exc
    raise RuntimeError("TTS synthesis produced an empty file")


@router.post("/tools/media/tts", response_model=ToolEnvelope)
async def generate_tts(payload: TTSRequest) -> ToolEnvelope:
    """Synthesize Vietnamese speech MP3 using edge-tts."""
    start = time.perf_counter()
    safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", payload.output_name or f"content_{payload.content_id or int(time.time())}")
    out_path = _AUDIO_DIR / f"{safe_name}.mp3"

    try:
        await _synthesize_tts_with_retry(payload.text, out_path, payload.voice)
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(status="error", tool_name="generate_tts", execution_ms=elapsed_ms, error=str(exc))

    probe = _probe_media(out_path)
    asset_id = _record_asset(payload.run_id, payload.content_id, "audio", out_path, probe)
    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success" if probe["duration_sec"] > 0 else "error",
        tool_name="generate_tts",
        execution_ms=elapsed_ms,
        data={
            "asset_id": asset_id,
            "audio_path": str(out_path),
            "duration_sec": probe["duration_sec"],
            "file_size_bytes": probe["file_size_bytes"],
        },
    )


@router.post("/tools/media/srt", response_model=ToolEnvelope)
def generate_subtitles(payload: SRTRequest) -> ToolEnvelope:
    """Generate timestamped SRT file from audio using faster-whisper (CPU int8)."""
    from faster_whisper import WhisperModel

    start = time.perf_counter()
    audio_path = Path(payload.audio_path)
    if not audio_path.exists():
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="error",
            tool_name="generate_subtitles",
            execution_ms=elapsed_ms,
            error=f"Audio file not found: {audio_path}",
        )

    out_name = f"content_{payload.content_id}.srt" if payload.content_id else f"{audio_path.stem}.srt"
    srt_path = _SUB_DIR / out_name

    model = None
    segment_count = 0
    try:
        model = WhisperModel(payload.model_size, device="cpu", compute_type="int8")
        segments, _info = model.transcribe(str(audio_path), language="vi", beam_size=1)
        lines: list[str] = []
        for idx, seg in enumerate(segments, start=1):
            text = (seg.text or "").strip()
            if not text:
                continue
            lines.append(f"{idx}")
            lines.append(f"{_format_srt_timestamp(seg.start)} --> {_format_srt_timestamp(seg.end)}")
            lines.append(text)
            lines.append("")
            segment_count += 1
        srt_path.write_text("\n".join(lines), encoding="utf-8")
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(status="error", tool_name="generate_subtitles", execution_ms=elapsed_ms, error=str(exc))
    finally:
        # Release faster-whisper model from RAM immediately (16GB RAM protection)
        if model is not None:
            del model
        gc.collect()

    probe = _probe_media(srt_path)
    asset_id = _record_asset(payload.run_id, payload.content_id, "subtitle", srt_path, probe)
    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="generate_subtitles",
        execution_ms=elapsed_ms,
        data={
            "asset_id": asset_id,
            "srt_path": str(srt_path),
            "segment_count": segment_count,
            "file_size_bytes": probe["file_size_bytes"],
        },
    )


@router.post("/tools/media/video", response_model=ToolEnvelope)
def render_video(payload: VideoRenderRequest) -> ToolEnvelope:
    """Render 720x1280 MP4 video using FFmpeg from images + audio + optional SRT."""
    start = time.perf_counter()
    warnings: list[str] = []
    audio_path = Path(payload.audio_path)
    if not audio_path.exists():
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(status="error", tool_name="render_video", execution_ms=elapsed_ms, error="Audio file missing")

    audio_probe = _probe_media(audio_path)
    total_dur = max(5.0, audio_probe.get("duration_sec") or 10.0)
    images = _prepare_images(payload.image_urls, payload.content_id, payload.title)

    # Write FFmpeg concat list using relative paths (immune to non-ASCII parent dirs)
    concat_file = _VIDEO_DIR / f"concat_{payload.content_id}.txt"
    per_img_dur = round(total_dur / len(images), 2)
    concat_lines = []
    for img in images:
        concat_lines.append(f"file '../images/{img.name}'")
        concat_lines.append(f"duration {per_img_dur}")
    concat_lines.append(f"file '../images/{images[-1].name}'")
    concat_file.write_text("\n".join(concat_lines), encoding="utf-8")

    out_path = _VIDEO_DIR / f"video_content_{payload.content_id}.mp4"

    # Clean 30fps broadcast framing without 720p zoompan integer-rounding wobble
    fade_out_st = max(0.0, round(total_dur - 0.35, 2))
    vf_base = (
        "fps=30,scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,"
        f"fade=t=in:st=0:d=0.25,fade=t=out:st={fade_out_st}:d=0.35,format=yuv420p"
    )
    srt_path = Path(payload.srt_path) if payload.srt_path else None
    use_srt = srt_path is not None and srt_path.exists() and srt_path.stat().st_size > 0

    def _run_ffmpeg(with_srt: bool) -> subprocess.CompletedProcess:
        vf = vf_base
        if with_srt and srt_path is not None:
            escaped_srt = str(srt_path).replace("\\", "/").replace(":", "\\:")
            vf = (
                f"{vf_base},subtitles='{escaped_srt}':"
                "force_style='FontName=Arial,FontSize=15,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,Outline=2,MarginV=36'"
            )
        cmd = [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            concat_file.name,
            "-i",
            str(audio_path),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-t",
            str(round(total_dur, 2)),
            out_path.name,
        ]
        return subprocess.run(cmd, cwd=str(_VIDEO_DIR), capture_output=True, text=True, timeout=180, check=False)

    proc = _run_ffmpeg(use_srt)
    if proc.returncode != 0 and use_srt:
        warnings.append("Subtitle burn-in failed, rendered clean video without hardsubs")
        proc = _run_ffmpeg(False)

    if concat_file.exists():
        concat_file.unlink(missing_ok=True)

    if proc.returncode != 0:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="error",
            tool_name="render_video",
            execution_ms=elapsed_ms,
            error=f"FFmpeg error: {(proc.stderr or '')[-400:]}",
        )

    probe = _probe_media(out_path)
    asset_id = _record_asset(payload.run_id, payload.content_id, "video", out_path, probe)
    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success" if probe["file_size_bytes"] > 0 else "error",
        tool_name="render_video",
        execution_ms=elapsed_ms,
        data={
            "asset_id": asset_id,
            "video_path": str(out_path),
            "duration_sec": probe["duration_sec"],
            "file_size_bytes": probe["file_size_bytes"],
            "streams": probe["streams"],
        },
        warnings=warnings,
    )


def _clean_podcast_segment(text: str) -> str:
    """Strip repeated greetings/outros, URLs, and hashtags from an individual news segment."""
    cleaned = re.sub(r"https?://\S+", "", text or "")
    cleaned = re.sub(r"#\S+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    # Remove leading greeting sentences so intro only plays once per episode
    greeting_patterns = [
        r"^(xin\s+)?chào(\s+mừng)?(\s+các\s+bạn|\s+quý\s+vị|\s+mọi\s+người)?[^.!?]*[.!?]\s*",
        r"^(hôm\s+nay\s+)?chúng\s+ta\s+(sẽ\s+)?cùng\s+(điểm\s+qua|tìm\s+hiểu)[^.!?]*[.!?]\s*",
    ]
    for pat in greeting_patterns:
        cleaned = re.sub(pat, "", cleaned, flags=re.IGNORECASE).strip()

    # Remove trailing outro sentences so outro only plays once at the end
    outro_patterns = [
        r"\s*(cảm\s+ơn(\s+các\s+bạn|\s+quý\s+vị)?\s+đã\s+(lắng\s+nghe|theo\s+dõi)[^.!?]*[.!?]?)$",
        r"\s*(hẹn\s+gặp\s+lại[^.!?]*[.!?]?)$",
    ]
    for pat in outro_patterns:
        cleaned = re.sub(pat, "", cleaned, flags=re.IGNORECASE).strip()

    return cleaned


@router.post("/tools/media/podcast", response_model=ToolEnvelope)
async def render_podcast(payload: PodcastRenderRequest) -> ToolEnvelope:
    """Synthesize a clean, non-repetitive, information-rich Podcast MP3 from selected contents."""
    start = time.perf_counter()
    with get_connection() as conn:
        if payload.content_ids:
            placeholders = ",".join("?" for _ in payload.content_ids)
            rows = conn.execute(
                f"SELECT id, title, podcast_segment, article_post FROM contents WHERE id IN ({placeholders}) ORDER BY id ASC",
                payload.content_ids,
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, title, podcast_segment, article_post FROM contents ORDER BY id DESC LIMIT 5"
            ).fetchall()

    # Deduplicate by normalized title so the same story is never read twice
    unique_rows = []
    seen_titles: set[str] = set()
    for r in rows:
        norm_t = re.sub(r"[^\w\s]", "", (r["title"] or "").lower()).strip()
        if norm_t and norm_t in seen_titles:
            continue
        if norm_t:
            seen_titles.add(norm_t)
        unique_rows.append(r)

    transitions = [
        "Mở đầu bản tin hôm nay:",
        "Chuyển sang tin đáng chú ý tiếp theo:",
        "Một diễn biến công nghệ nổi bật khác:",
        "Tiếp nối chương trình:",
        "Khép lại bản tin hôm nay:",
    ]

    segments_text = [
        f"Xin chào các bạn đến với bản tin công nghệ tổng hợp của CreatorOS. Hôm nay chúng ta sẽ điểm qua {len(unique_rows)} tin tức nổi bật nhất."
    ]
    for idx, r in enumerate(unique_rows):
        seg = _clean_podcast_segment(r["podcast_segment"] or "")
        # If podcast_segment is too brief (< 90 words), enrich with clean article_post
        if len(seg.split()) < 90 and (r["article_post"] or "").strip():
            post_clean = _clean_podcast_segment(r["article_post"])
            if len(post_clean.split()) > len(seg.split()):
                seg = post_clean
        if not seg:
            continue

        if idx == 0:
            lead = transitions[0]
        elif idx == len(unique_rows) - 1 and len(unique_rows) > 1:
            lead = transitions[-1]
        else:
            lead = transitions[1 + ((idx - 1) % 3)]

        title = (r["title"] or "").strip().rstrip(".")
        segments_text.append(f"{lead} {title}. {seg}")

    segments_text.append(
        "Đó là toàn bộ những điểm tin nổi bật nhất trong số phát sóng lần này. Cảm ơn các bạn đã đồng hành cùng CreatorOS và hẹn gặp lại ở bản tin tiếp theo."
    )

    if len(segments_text) <= 2:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="error",
            tool_name="render_podcast",
            execution_ms=elapsed_ms,
            error="No podcast segments found in contents table",
        )

    part_files: list[Path] = []
    safe_run = re.sub(r"[^a-zA-Z0-9_-]", "_", payload.run_id)
    try:
        for i, text in enumerate(segments_text):
            part_path = _AUDIO_DIR / f"pod_part_{safe_run}_{i}.mp3"
            await _synthesize_tts_with_retry(text, part_path, payload.voice)
            part_files.append(part_path)
    except Exception as exc:
        for p in part_files:
            p.unlink(missing_ok=True)
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(status="error", tool_name="render_podcast", execution_ms=elapsed_ms, error=str(exc))

    concat_list = _AUDIO_DIR / f"pod_concat_{safe_run}.txt"
    concat_list.write_text(
        "\n".join(f"file '{p.name}'" for p in part_files if p.exists() and p.stat().st_size > 0),
        encoding="utf-8",
    )
    out_path = _AUDIO_DIR / f"podcast_{safe_run}.mp3"

    bgm_path = _MEDIA_ROOT / "bgm.mp3"
    if bgm_path.is_file():
        cmd = [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            concat_list.name,
            "-stream_loop",
            "-1",
            "-i",
            str(bgm_path),
            "-filter_complex",
            "[1:a]volume=0.10[bgm];[0:a][bgm]amix=inputs=2:duration=first:dropout_transition=2[aout]",
            "-map",
            "[aout]",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "128k",
            out_path.name,
        ]
    else:
        cmd = [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            concat_list.name,
            "-c:a",
            "libmp3lame",
            "-b:a",
            "128k",
            out_path.name,
        ]
    proc = subprocess.run(cmd, cwd=str(_AUDIO_DIR), capture_output=True, text=True, timeout=120, check=False)

    concat_list.unlink(missing_ok=True)
    for p in part_files:
        p.unlink(missing_ok=True)

    if proc.returncode != 0:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="error",
            tool_name="render_podcast",
            execution_ms=elapsed_ms,
            error=f"FFmpeg podcast error: {(proc.stderr or '')[-400:]}",
        )

    probe = _probe_media(out_path)
    asset_id = _record_asset(payload.run_id, None, "podcast", out_path, probe)
    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success" if probe["file_size_bytes"] > 0 else "error",
        tool_name="render_podcast",
        execution_ms=elapsed_ms,
        data={
            "asset_id": asset_id,
            "podcast_path": str(out_path),
            "duration_sec": probe["duration_sec"],
            "file_size_bytes": probe["file_size_bytes"],
            "segment_count": len(rows),
        },
    )
