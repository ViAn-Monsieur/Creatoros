"""FastAPI router for Module 2 (Philosophy Shorts) — DB CRUD, TTS, Word-Level Alignment & Audio Plan.

Provides:
- GET  /tools/philosophy/topics/recent: Recent topic titles for deduplication by Agent 1.
- POST /tools/philosophy/topics: Create a new philosophy project from Agent 1 output.
- GET  /tools/philosophy/projects: List philosophy projects (for Streamlit & n8n).
- GET  /tools/philosophy/projects/{project_id}: Fetch a single philosophy project.
- POST /tools/philosophy/scripts: Save 4-Act script from Agent 2.
- POST /tools/philosophy/projects/{project_id}/review: Approve/reject/edit & sync to contents for WF-06.
- POST /tools/philosophy/tts: Generate voice.mp3 (edge-tts + gTTS fallback).
- POST /tools/philosophy/align: Word-level timestamps via faster-whisper (RAM freed immediately).
- POST /tools/philosophy/audio-plan: Select mood BGM & Hook SFX (auto-creates placeholder SFX if missing).
"""

import asyncio
import base64
import gc
import hashlib
import json
import logging
import os
import re
import sqlite3
import subprocess
import time
import wave
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests
from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.core.config import USER_AGENT
from app.core.security import validate_public_http_url
from app.db.database import get_connection
from app.tools.media_router import _probe_media
from app.tools.philosophy_project_files import ProjectCleanupError, project_file_operation, remove_project_and_files

logger = logging.getLogger("creatoros.philosophy_media")

router = APIRouter(tags=["Module 2: Philosophy Media & DB"])

_TOOLS_DIR = Path(__file__).resolve().parents[2]
_MEDIA_ROOT = _TOOLS_DIR.parent / "data" / "media"
_PHIL_ROOT = _MEDIA_ROOT / "philosophy"
_PHIL_AUDIO = _PHIL_ROOT / "audio"
_PHIL_SUBS = _PHIL_ROOT / "subtitles"
_PREVIEW_AUDIO_DIR = _MEDIA_ROOT / "audio" / "voice_previews"
_BGM_ROOT = _MEDIA_ROOT / "bgm"
_SFX_ROOT = _MEDIA_ROOT / "sfx"

for _d in (
    _PHIL_AUDIO,
    _PHIL_SUBS,
    _PREVIEW_AUDIO_DIR,
    _BGM_ROOT / "melancholic",
    _BGM_ROOT / "hopeful",
    _BGM_ROOT / "contemplative",
    _BGM_ROOT / "stoic",
    _SFX_ROOT,
):
    _d.mkdir(parents=True, exist_ok=True)


class ToolEnvelope(BaseModel):
    status: str = "success"
    tool_name: str
    execution_ms: int
    data: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class TopicCreateRequest(BaseModel):
    run_id: str | None = None
    title_vi: str = Field(..., min_length=2)
    title_en: str = ""
    category: str = Field(default="philosophy")
    core_angle: str = ""
    mood: str = Field(default="contemplative")
    hook_prefix: str = Field(default="Hôm nay chúng ta nói về...")
    hook_teasers: list[str] = Field(default_factory=list)
    layout_preset: str = Field(default="fullscreen_9_16")
    subtitle_style: str = Field(default="yellow_highlight")


class ScriptSegmentIn(BaseModel):
    act: int = Field(..., ge=1, le=4)
    text: str
    emotion: str = "reflective"
    preferred_visual_type: str = "ai_image"
    visual_metaphor: str = ""
    stock_keywords: list[str] = Field(default_factory=list)
    camera_motion: str = "zoom_in"
    start_time: float | None = None
    end_time: float | None = None


class ScriptSaveRequest(BaseModel):
    topic_id: int
    hook_voice_line: str = ""
    full_narration: str = Field(..., min_length=10)
    segments: list[ScriptSegmentIn] = Field(default_factory=list)
    social_caption: str = ""


class PhilosophyReviewRequest(BaseModel):
    status: str = Field(..., pattern="^(DRAFT|RENDERING|PENDING_REVIEW|APPROVED|REJECTED|PUBLISHED)$")
    title_vi: str | None = None
    title_en: str | None = None
    full_narration: str | None = None
    social_caption: str | None = None
    layout_preset: str | None = None
    subtitle_style: str | None = None
    reviewer_note: str | None = None
    sync_for_publish: bool = False


MIN_SPEECH_SPEED = 0.85
MAX_SPEECH_SPEED = 4.00


class PhilosophyTTSRequest(BaseModel):
    project_id: int
    tts_provider: str | None = Field(
        default=None,
        description="auto | elevenlabs | gemini_tts | pollinations_audio | edge_tts (defaults to TTS_PROVIDER env)",
    )
    voice_id: str | None = Field(
        default=None,
        description="Unified voice ID selected on Studio for the chosen provider",
    )
    elevenlabs_voice_id: str | None = Field(
        default=None,
        description="ElevenLabs voice_id (defaults to ELEVENLABS_VOICE_ID env)",
    )
    gemini_voice: str | None = Field(
        default=None,
        description="Aoede | Vindemiatrix | Kore | Leda | Charon | Orus (defaults to GEMINI_TTS_VOICE env)",
    )
    pollinations_voice: str | None = Field(
        default=None,
        description="Pollinations voice name (defaults to POLLINATIONS_TTS_VOICE env)",
    )
    voice: str | None = Field(default=None, description="Edge-TTS fallback voice (defaults to EDGE_TTS_VOICE env)")
    speech_speed: float | None = Field(
        default=None,
        ge=MIN_SPEECH_SPEED,
        le=MAX_SPEECH_SPEED,
        description="Speech speed multiplier (default 1.05, range 0.85 - 4.00)",
    )


class TTSPreviewRequest(BaseModel):
    provider: str = Field(
        default="auto",
        description="auto | elevenlabs | gemini_tts | pollinations_audio | edge_tts",
    )
    voice_id: str = Field(default="", description="Selected voice_id or voice name")
    mood: str = Field(default="melancholic")
    speech_speed: float = Field(default=1.05, ge=MIN_SPEECH_SPEED, le=MAX_SPEECH_SPEED)
    sample_text: str = Field(
        default="Hôm nay chúng ta nói về... những khoảnh khắc nhỏ bé làm nên ý nghĩa của cuộc đời."
    )
    use_free_preview_url: bool = Field(
        default=False,
        description="For ElevenLabs: return 0-credit native preview_url instead of synthesizing Vietnamese text",
    )
    force_refresh: bool = False


class PhilosophyAlignRequest(BaseModel):
    project_id: int
    model_size: str = Field(default="base")


class AudioPlanRequest(BaseModel):
    project_id: int
    mood: str | None = None


def ensure_placeholder_sfx() -> dict[str, str]:
    """Create lightweight placeholder shutter_rapid.mp3 and drop.mp3 via FFmpeg if absent."""
    shutter = _SFX_ROOT / "shutter_rapid.mp3"
    drop = _SFX_ROOT / "drop.mp3"

    if not shutter.is_file():
        # Short rhythmic click-like burst (2.0s)
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=900:duration=2.0",
                "-af",
                "tremolo=f=8:d=0.9,volume=0.18",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "96k",
                str(shutter),
            ],
            capture_output=True,
            timeout=20,
            check=False,
        )

    if not drop.is_file():
        # Deep resonant bass drop (1.2s)
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=85:duration=1.2",
                "-af",
                "afade=t=out:st=0.2:d=1.0,volume=0.35",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "96k",
                str(drop),
            ],
            capture_output=True,
            timeout=20,
            check=False,
        )

    return {
        "shutter_sfx": str(shutter) if shutter.is_file() else "",
        "drop_sfx": str(drop) if drop.is_file() else "",
    }


def _row_to_project(r) -> dict[str, Any]:
    return {
        "project_id": r["id"],
        "run_id": r["run_id"],
        "title_vi": r["title_vi"],
        "title_en": r["title_en"],
        "category": r["category"],
        "core_angle": r["core_angle"],
        "mood": r["mood"],
        "hook_prefix": r["hook_prefix"],
        "hook_teasers": json.loads(r["hook_teasers_json"] or "[]"),
        "hook_voice_line": r["hook_voice_line"],
        "full_narration": r["full_narration"],
        "segments": json.loads(r["script_json"] or "[]"),
        "social_caption": r["social_caption"],
        "style_bible": r["style_bible"],
        "storyboard": json.loads(r["storyboard_json"] or "{}"),
        "audio_plan": json.loads(r["audio_plan_json"] or "{}"),
        "layout_preset": r["layout_preset"],
        "subtitle_style": r["subtitle_style"],
        "tts_provider_used": r["tts_provider_used"] if "tts_provider_used" in r.keys() else "",
        "tts_voice_used": r["tts_voice_used"] if "tts_voice_used" in r.keys() else "",
        "voice_path": r["voice_path"],
        "word_timestamps_path": r["word_timestamps_path"],
        "ass_path": r["ass_path"],
        "video_path": r["video_path"],
        "duration_sec": r["duration_sec"],
        "status": r["status"],
        "reviewer_note": r["reviewer_note"] or "",
        "published_content_id": r["published_content_id"],
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
    }


@router.get("/tools/philosophy/topics/recent", response_model=ToolEnvelope)
def get_recent_topics(limit: int = Query(default=30, ge=1, le=100)) -> ToolEnvelope:
    """Return recent philosophy topic titles so Agent 1 avoids duplicates."""
    start = time.perf_counter()
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT id, title_vi, title_en, category, mood, status, created_at FROM philosophy_projects ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    topics = [dict(r) for r in rows]
    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="get_recent_philosophy_topics",
        execution_ms=elapsed_ms,
        data={"count": len(topics), "topics": topics},
    )


@router.post("/tools/philosophy/topics", response_model=ToolEnvelope)
def create_topic(payload: TopicCreateRequest) -> ToolEnvelope:
    """Create a new Philosophy Shorts project row from Agent 1."""
    start = time.perf_counter()
    run_id = payload.run_id or f"phil-{int(time.time())}"
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO philosophy_projects (
                run_id, title_vi, title_en, category, core_angle, mood,
                hook_prefix, hook_teasers_json, layout_preset, subtitle_style, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'DRAFT')
            """,
            (
                run_id,
                payload.title_vi.strip(),
                payload.title_en.strip(),
                payload.category,
                payload.core_angle.strip(),
                payload.mood,
                payload.hook_prefix.strip(),
                json.dumps(payload.hook_teasers, ensure_ascii=False),
                payload.layout_preset,
                payload.subtitle_style,
            ),
        )
        project_id = cur.lastrowid

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="create_philosophy_topic",
        execution_ms=elapsed_ms,
        data={"project_id": project_id, "topic_id": project_id, "run_id": run_id, "status": "DRAFT"},
    )


@router.get("/tools/philosophy/projects", response_model=ToolEnvelope)
def list_projects(
    status: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    run_id: str | None = None,
) -> ToolEnvelope:
    """List philosophy projects for Streamlit Studio and n8n."""
    start = time.perf_counter()
    filters = [(column, value) for column, value in (("status", status), ("run_id", run_id)) if value]
    where = " WHERE " + " AND ".join(f"{column} = ?" for column, _ in filters) if filters else ""
    with get_connection() as conn:
        rows = conn.execute(
            f"SELECT * FROM philosophy_projects{where} ORDER BY id DESC LIMIT ?",
            (*[value for _, value in filters], limit),
        ).fetchall()
    projects = [_row_to_project(r) for r in rows]
    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="list_philosophy_projects",
        execution_ms=elapsed_ms,
        data={"count": len(projects), "projects": projects},
    )


@router.get("/tools/philosophy/projects/{project_id}", response_model=ToolEnvelope)
def get_project(project_id: int) -> ToolEnvelope:
    """Fetch a single philosophy project by ID."""
    start = time.perf_counter()
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM philosophy_projects WHERE id = ?", (project_id,)).fetchone()
    elapsed_ms = int((time.perf_counter() - start) * 1000)
    if not row:
        return ToolEnvelope(
            status="error",
            tool_name="get_philosophy_project",
            execution_ms=elapsed_ms,
            error=f"project_id {project_id} not found",
        )
    return ToolEnvelope(
        status="success",
        tool_name="get_philosophy_project",
        execution_ms=elapsed_ms,
        data=_row_to_project(row),
    )


@router.delete("/tools/philosophy/projects/{project_id}", response_model=ToolEnvelope)
@project_file_operation(lambda project_id: project_id, removing=True)
def delete_project(project_id: int) -> ToolEnvelope:
    start = time.perf_counter()
    try:
        counts = remove_project_and_files(project_id)
    except (OSError, ValueError, sqlite3.Error, ProjectCleanupError):
        logger.exception("Could not remove philosophy project %s", project_id)
        return ToolEnvelope(
            status="error", tool_name="delete_philosophy_project",
            execution_ms=int((time.perf_counter() - start) * 1000),
            error="Chưa hoàn tất việc xóa. Hãy kiểm tra tệp tài nguyên và thử lại.",
        )
    return ToolEnvelope(
        status="partial" if counts["pending_files"] or counts["pending_directories"] else "success",
        tool_name="delete_philosophy_project", execution_ms=int((time.perf_counter() - start) * 1000),
        data={"project_id": project_id, **counts},
    )


@router.post("/tools/philosophy/scripts", response_model=ToolEnvelope)
@project_file_operation(lambda payload: payload.topic_id)
def save_script(payload: ScriptSaveRequest) -> ToolEnvelope:
    """Save 4-Act script generated by Agent 2 into philosophy_projects."""
    start = time.perf_counter()
    seg_dicts = [s.model_dump() for s in payload.segments]
    with get_connection() as conn:
        cur = conn.execute(
            """
            UPDATE philosophy_projects
            SET hook_voice_line = ?,
                full_narration = ?,
                script_json = ?,
                social_caption = ?,
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (
                payload.hook_voice_line.strip(),
                payload.full_narration.strip(),
                json.dumps(seg_dicts, ensure_ascii=False),
                payload.social_caption.strip(),
                payload.topic_id,
            ),
        )
        updated = cur.rowcount

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    if updated == 0:
        return ToolEnvelope(
            status="error",
            tool_name="save_philosophy_script",
            execution_ms=elapsed_ms,
            error=f"topic_id {payload.topic_id} not found",
        )
    return ToolEnvelope(
        status="success",
        tool_name="save_philosophy_script",
        execution_ms=elapsed_ms,
        data={"project_id": payload.topic_id, "segment_count": len(seg_dicts)},
    )


@router.post("/tools/philosophy/projects/{project_id}/review", response_model=ToolEnvelope)
@project_file_operation(lambda project_id, payload: project_id)
def review_project(project_id: int, payload: PhilosophyReviewRequest) -> ToolEnvelope:
    """Edit/approve/reject a philosophy project and optionally bridge to contents table for WF-06."""
    start = time.perf_counter()
    published_content_id: int | None = None

    with get_connection() as conn:
        row = conn.execute("SELECT * FROM philosophy_projects WHERE id = ?", (project_id,)).fetchone()
        if not row:
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            return ToolEnvelope(
                status="error",
                tool_name="review_philosophy_project",
                execution_ms=elapsed_ms,
                error=f"project_id {project_id} not found",
            )

        conn.execute(
            """
            UPDATE philosophy_projects
            SET status = ?,
                title_vi = COALESCE(?, title_vi),
                title_en = COALESCE(?, title_en),
                full_narration = COALESCE(?, full_narration),
                social_caption = COALESCE(?, social_caption),
                layout_preset = COALESCE(?, layout_preset),
                subtitle_style = COALESCE(?, subtitle_style),
                reviewer_note = COALESCE(?, reviewer_note),
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (
                payload.status,
                payload.title_vi,
                payload.title_en,
                payload.full_narration,
                payload.social_caption,
                payload.layout_preset,
                payload.subtitle_style,
                payload.reviewer_note,
                project_id,
            ),
        )

        # Bridge into contents + media_assets so WF-06 Social Publishing works natively
        published_content_id = row["published_content_id"]
        if payload.sync_for_publish or payload.status == "APPROVED":
            updated_row = conn.execute("SELECT * FROM philosophy_projects WHERE id = ?", (project_id,)).fetchone()
            run_id = updated_row["run_id"] or f"phil-{project_id}"
            conn.execute(
                """
                INSERT INTO workflow_runs (run_id, workflow_name, topic, status)
                VALUES (?, 'Module 2 Philosophy Shorts', ?, 'SUCCESS')
                ON CONFLICT(run_id) DO NOTHING
                """,
                (run_id, updated_row["title_vi"]),
            )
            full_title = (
                f"{updated_row['title_vi']} ({updated_row['title_en']})"
                if updated_row["title_en"]
                else updated_row["title_vi"]
            )
            if published_content_id:
                conn.execute(
                    """
                    UPDATE contents
                    SET title = ?, article_post = ?, summary = ?, approval_status = 'APPROVED', updated_at = datetime('now')
                    WHERE id = ?
                    """,
                    (
                        full_title,
                        updated_row["social_caption"] or updated_row["full_narration"],
                        updated_row["social_caption"] or updated_row["core_angle"],
                        published_content_id,
                    ),
                )
            else:
                cur = conn.execute(
                    """
                    INSERT INTO contents (
                        run_id, title, article_post, summary, video_script_json,
                        podcast_segment, hashtags, citations_json, approval_status, reviewer_note
                    )
                    VALUES (?, ?, ?, ?, ?, '', '#Philosophy #Reflection #CreatorOS', '[]', 'APPROVED', 'Module 2 Philosophy Short')
                    """,
                    (
                        run_id,
                        full_title,
                        updated_row["social_caption"] or updated_row["full_narration"],
                        updated_row["social_caption"] or updated_row["core_angle"],
                        updated_row["script_json"] or "[]",
                    ),
                )
                published_content_id = cur.lastrowid
                conn.execute(
                    "UPDATE philosophy_projects SET published_content_id = ? WHERE id = ?",
                    (published_content_id, project_id),
                )

            if updated_row["video_path"] and Path(updated_row["video_path"]).is_file():
                probe = _probe_media(Path(updated_row["video_path"]))
                conn.execute(
                    "DELETE FROM media_assets WHERE content_id = ? AND asset_type = 'video'",
                    (published_content_id,),
                )
                conn.execute(
                    """
                    INSERT INTO media_assets (run_id, content_id, asset_type, file_path, duration_sec, file_size_bytes)
                    VALUES (?, ?, 'video', ?, ?, ?)
                    """,
                    (
                        run_id,
                        published_content_id,
                        updated_row["video_path"],
                        probe.get("duration_sec", 0.0),
                        probe.get("file_size_bytes", 0),
                    ),
                )

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="review_philosophy_project",
        execution_ms=elapsed_ms,
        data={
            "project_id": project_id,
            "status": payload.status,
            "published_content_id": published_content_id,
        },
    )


MOOD_TTS_INSTRUCTIONS: dict[str, str] = {
    "melancholic": (
        "Đọc bằng giọng tiếng Việt tự nhiên, trầm ấm, nhịp vừa phải và mạch lạc như kể chuyện TikTok, "
        "ngắt nghỉ gọn gàng, không đọc chậm lê thê, có chiều sâu cảm xúc:"
    ),
    "contemplative": (
        "Đọc bằng giọng tiếng Việt tự nhiên, trầm ấm, nhịp vừa phải và mạch lạc như kể chuyện TikTok, "
        "ngắt nghỉ gọn gàng, không đọc chậm lê thê:"
    ),
    "hopeful": (
        "Đọc bằng giọng tiếng Việt tự nhiên, trầm ấm, truyền cảm hứng nhẹ nhàng, nhịp vừa phải và mạch lạc như kể chuyện TikTok, "
        "ngắt nghỉ gọn gàng, không đọc chậm lê thê:"
    ),
    "stoic": (
        "Đọc bằng giọng tiếng Việt trầm tĩnh, vững vàng, dứt khoát, nhịp vừa phải và mạch lạc như kể chuyện TikTok, "
        "ngắt nghỉ gọn gàng, không đọc chậm lê thê:"
    ),
}

PODCAST_WARM_AF = (
    "highpass=f=80,"
    "equalizer=f=220:t=q:w=1.2:g=3,"
    "equalizer=f=3200:t=q:w=1.5:g=1.5,"
    "acompressor=threshold=-20dB:ratio=2.5:attack=15:release=180,"
    "loudnorm=I=-16:TP=-1.5:LRA=11,"
    "adelay=300|300,"
    "apad=pad_dur=0.5"
)

ALL_TTS_PROVIDERS = ["elevenlabs", "gemini_tts", "pollinations_audio", "edge_tts"]
ELEVENLABS_MAX_SPEED = 1.20
EDGE_TTS_MAX_SPEED = 1.30

DEFAULT_PREVIEW_SAMPLE_TEXT = (
    "Hôm nay chúng ta nói về... những khoảnh khắc nhỏ bé làm nên ý nghĩa của cuộc đời."
)

GEMINI_VOICE_CATALOG: list[dict[str, Any]] = [
    {"voice_id": "Aoede", "name": "Aoede", "gender": "female", "description": "Nữ trầm ấm, sâu lắng", "preview_url": ""},
    {"voice_id": "Vindemiatrix", "name": "Vindemiatrix", "gender": "female", "description": "Nữ nhẹ nhàng, chữa lành", "preview_url": ""},
    {"voice_id": "Kore", "name": "Kore", "gender": "female", "description": "Nữ rõ ràng, điềm tĩnh", "preview_url": ""},
    {"voice_id": "Leda", "name": "Leda", "gender": "female", "description": "Nữ mềm mại, hoài niệm", "preview_url": ""},
    {"voice_id": "Charon", "name": "Charon", "gender": "male", "description": "Nam trầm sâu, hợp Stoic", "preview_url": ""},
    {"voice_id": "Orus", "name": "Orus", "gender": "male", "description": "Nam vững vàng, triết lý", "preview_url": ""},
]

POLLINATIONS_VOICE_CATALOG: list[dict[str, Any]] = [
    {"voice_id": "nova", "name": "Nova", "gender": "female", "description": "Nữ tự nhiên, ấm áp", "preview_url": ""},
    {"voice_id": "shimmer", "name": "Shimmer", "gender": "female", "description": "Nữ nhẹ nhàng, êm dịu", "preview_url": ""},
    {"voice_id": "alloy", "name": "Alloy", "gender": "neutral", "description": "Trung tính, cân bằng", "preview_url": ""},
    {"voice_id": "echo", "name": "Echo", "gender": "male", "description": "Nam trầm vừa, rõ chữ", "preview_url": ""},
    {"voice_id": "onyx", "name": "Onyx", "gender": "male", "description": "Nam trầm sâu, chững chạc", "preview_url": ""},
    {"voice_id": "fable", "name": "Fable", "gender": "neutral", "description": "Kể chuyện truyền cảm", "preview_url": ""},
]

EDGE_VOICE_CATALOG: list[dict[str, Any]] = [
    {"voice_id": "vi-VN-HoaiMyNeural", "name": "Hoài My (vi-VN)", "gender": "female", "description": "Nữ tiếng Việt trầm ấm (+5%, -3Hz)", "preview_url": ""},
    {"voice_id": "vi-VN-NamMinhNeural", "name": "Nam Minh (vi-VN)", "gender": "male", "description": "Nam tiếng Việt điềm đạm (+5%, -3Hz)", "preview_url": ""},
]

ELEVENLABS_PRESET_VOICES: list[dict[str, Any]] = [
    {"voice_id": "EXAVITQu4vr4xnSDxMaL", "name": "Sarah", "gender": "female", "description": "Nữ mềm mại, tâm sự sâu lắng (Multilingual v2)", "preview_url": ""},
    {"voice_id": "21m00Tcm4TlvDq8ikWAM", "name": "Rachel", "gender": "female", "description": "Nữ điềm tĩnh, kể chuyện cuốn hút", "preview_url": ""},
    {"voice_id": "XB0fDUnXU5powFXDhCwa", "name": "Charlotte", "gender": "female", "description": "Nữ ấm áp, giàu cảm xúc", "preview_url": ""},
    {"voice_id": "nPczCjzI2devNBz1zQrb", "name": "Brian", "gender": "male", "description": "Nam trầm ấm, triết lý Stoic", "preview_url": ""},
    {"voice_id": "pNInz6obpgDQGcFmaJgB", "name": "Adam", "gender": "male", "description": "Nam sâu sắc, giọng đọc đêm khuya", "preview_url": ""},
]

_KNOWN_GEMINI_VOICES = {v["voice_id"].lower(): v["voice_id"] for v in GEMINI_VOICE_CATALOG}
_KNOWN_POLL_VOICES = {v["voice_id"].lower(): v["voice_id"] for v in POLLINATIONS_VOICE_CATALOG}

# 10-minute in-memory cache for ElevenLabs /v1/voices + /v1/user/subscription
_ELEVENLABS_VOICES_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_ELEVENLABS_CACHE_TTL_SEC = 600.0


def clear_elevenlabs_voices_cache() -> None:
    """Clear in-memory ElevenLabs voices cache (used in tests or key rotation)."""
    _ELEVENLABS_VOICES_CACHE.clear()


def _resolve_speech_speed(val: float | None) -> float:
    if val is not None:
        raw = float(val)
    else:
        try:
            raw = float(os.getenv("TTS_SPEECH_SPEED", "1.05"))
        except ValueError:
            raw = 1.05
    return round(max(MIN_SPEECH_SPEED, min(MAX_SPEECH_SPEED, raw)), 2)


def _edge_rate_from_speed(speech_speed: float) -> str:
    pct = int(round((speech_speed - 1.0) * 100))
    return f"{pct:+d}%"


def _try_elevenlabs_tts(
    narration: str,
    voice_id: str,
    raw_mp3_path: Path,
    speech_speed: float = 1.05,
) -> tuple[bool, str]:
    """Tier 1: ElevenLabs Multilingual v2 TTS.

    Passes voice_settings.speed clamped to [0.7, 1.2].
    Detects HTTP 401/402/429 or JSON quota_exceeded/character_limit/credits and
    returns (False, reason) so caller immediately falls back to gemini_tts.
    """
    api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        return False, "elevenlabs_key_not_set"

    vid = (voice_id or os.getenv("ELEVENLABS_VOICE_ID", "EXAVITQu4vr4xnSDxMaL")).strip() or "EXAVITQu4vr4xnSDxMaL"
    model_id = os.getenv("ELEVENLABS_MODEL", "eleven_multilingual_v2").strip() or "eleven_multilingual_v2"
    el_speed = round(max(0.70, min(ELEVENLABS_MAX_SPEED, speech_speed)), 2)
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{quote(vid, safe='')}"
    ok, _ = validate_public_http_url(url)
    if not ok:
        return False, "elevenlabs_url_blocked"

    headers = {
        "xi-api-key": api_key,
        "Accept": "audio/mpeg",
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
    }
    body = {
        "text": narration,
        "model_id": model_id,
        "voice_settings": {
            "stability": 0.45,
            "similarity_boost": 0.75,
            "style": 0.35,
            "speed": el_speed,
            "use_speaker_boost": True,
        },
    }

    try:
        resp = requests.post(url, headers=headers, json=body, timeout=45)
        err_text_lower = ""
        if resp.status_code != 200:
            try:
                err_text_lower = json.dumps(resp.json(), ensure_ascii=False).lower()
            except Exception:
                err_text_lower = (resp.text or "").lower()

        is_quota_err = (
            resp.status_code in (401, 402, 429)
            or any(k in err_text_lower for k in ("quota_exceeded", "character_limit", "credits"))
        )
        if is_quota_err:
            reason = f"elevenlabs_quota_exceeded_http_{resp.status_code}"
            logger.warning("ElevenLabs quota exceeded -> fallback to gemini_tts (HTTP %s: %s)", resp.status_code, err_text_lower[:180])
            return False, reason

        if resp.status_code != 200:
            reason = f"elevenlabs_http_{resp.status_code}"
            logger.warning("[elevenlabs] HTTP %s -> fallback to gemini_tts", resp.status_code)
            return False, reason

        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "application/json" in ctype:
            raw_json = (resp.text or "").lower()
            if any(k in raw_json for k in ("quota_exceeded", "character_limit", "credits")):
                logger.warning("ElevenLabs quota exceeded -> fallback to gemini_tts (%s)", raw_json[:180])
                return False, "elevenlabs_quota_exceeded_json"
            return False, "elevenlabs_unexpected_json"

        if len(resp.content) < 512:
            return False, "elevenlabs_empty_audio"

        raw_mp3_path.parent.mkdir(parents=True, exist_ok=True)
        raw_mp3_path.write_bytes(resp.content)
        return True, ""
    except Exception as exc:
        logger.warning("[elevenlabs] Request error -> fallback to gemini_tts: %s", exc)
        return False, f"elevenlabs_error:{type(exc).__name__}"


def _split_text_chunks(text: str, max_chars: int = 400) -> list[str]:
    """Split Vietnamese narration by sentence/clause boundaries into chunks <= max_chars."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return []
    if len(cleaned) <= max_chars:
        return [cleaned]

    raw_parts = re.split(r"(?<=[.?!…;])\s+", cleaned)
    chunks: list[str] = []
    cur = ""
    for part in raw_parts:
        if len(part) > max_chars:
            # Further split long sentence on commas or words
            sub_parts = re.split(r"(?<=,)\s+", part)
        else:
            sub_parts = [part]

        for sp in sub_parts:
            if not sp:
                continue
            if len(sp) > max_chars:
                words = sp.split(" ")
                for w in words:
                    cand = f"{cur} {w}".strip()
                    if len(cand) <= max_chars:
                        cur = cand
                    else:
                        if cur:
                            chunks.append(cur)
                        cur = w
            else:
                cand = f"{cur} {sp}".strip()
                if len(cand) <= max_chars:
                    cur = cand
                else:
                    if cur:
                        chunks.append(cur)
                    cur = sp
    if cur:
        chunks.append(cur)
    return chunks


def _try_gemini_tts(narration: str, mood: str, voice_name: str, raw_wav_path: Path) -> bool:
    """Primary Tier 1: Gemini 2.5 Flash Preview TTS (raw s16le 24kHz mono PCM -> WAV).

    Retries up to 2 times on transient network/5xx errors; immediately falls back on 429/4xx.
    """
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return False

    model = os.getenv("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts").strip() or "gemini-2.5-flash-preview-tts"
    instruction = MOOD_TTS_INSTRUCTIONS.get(mood.lower(), MOOD_TTS_INSTRUCTIONS["contemplative"])
    styled_text = f"{instruction}\n\n{narration}"

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    ok, _ = validate_public_http_url(url)
    if not ok:
        return False

    body = {
        "contents": [{"parts": [{"text": styled_text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": voice_name}
                }
            },
        },
    }
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
    }

    for attempt in range(3):
        try:
            resp = requests.post(url, headers=headers, json=body, timeout=45)
            if resp.status_code == 429 or (400 <= resp.status_code < 500):
                logger.warning("[gemini_tts] HTTP %s (quota/client error), falling back immediately.", resp.status_code)
                return False
            if resp.status_code >= 500:
                logger.warning("[gemini_tts] HTTP %s on attempt %d/3", resp.status_code, attempt + 1)
                if attempt < 2:
                    time.sleep(2.0)
                    continue
                return False

            data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                return False
            parts = ((candidates[0].get("content") or {}).get("parts")) or []
            b64_audio = ""
            for p in parts:
                inline = p.get("inlineData") or p.get("inline_data") or {}
                if inline.get("data"):
                    b64_audio = inline["data"]
                    break
            if not b64_audio:
                return False

            pcm_bytes = base64.b64decode(b64_audio)
            if len(pcm_bytes) < 1024:
                return False

            raw_wav_path.parent.mkdir(parents=True, exist_ok=True)
            if pcm_bytes[:4] == b"RIFF":
                raw_wav_path.write_bytes(pcm_bytes)
            else:
                with wave.open(str(raw_wav_path), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)  # s16le = 16-bit (2 bytes)
                    wf.setframerate(24000)
                    wf.writeframes(pcm_bytes)
            return raw_wav_path.is_file() and raw_wav_path.stat().st_size > 1024
        except requests.RequestException as exc:
            logger.warning("[gemini_tts] Network error on attempt %d/3: %s", attempt + 1, exc)
            if attempt < 2:
                time.sleep(2.0)
                continue
            return False
        except Exception as exc:
            logger.warning("[gemini_tts] Unexpected error: %s", exc)
            return False
    return False


def _try_pollinations_audio(narration: str, voice_name: str, raw_mp3_path: Path) -> bool:
    """Fallback Tier 1: Pollinations Audio GET gen.pollinations.ai/audio/{text}?voice={voice}.

    Splits long narration into <= 400 char sentence chunks and concatenates via FFmpeg.
    """
    chunks = _split_text_chunks(narration, max_chars=400)
    if not chunks:
        return False

    api_key = os.getenv("POLLINATIONS_API_KEY", "").strip()
    headers = {"User-Agent": USER_AGENT}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    chunk_files: list[Path] = []
    concat_txt = raw_mp3_path.with_name(f"{raw_mp3_path.stem}_concat.txt")

    try:
        for idx, chunk in enumerate(chunks, start=1):
            url = f"https://gen.pollinations.ai/audio/{quote(chunk, safe='')}?voice={quote(voice_name, safe='')}"
            ok, _ = validate_public_http_url(url)
            if not ok:
                return False
            resp = requests.get(url, headers=headers, timeout=30)
            if resp.status_code != 200:
                logger.warning("[pollinations_audio] HTTP %s on chunk %d/%d", resp.status_code, idx, len(chunks))
                return False
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if ("text/html" in ctype or "application/json" in ctype) or len(resp.content) < 512:
                logger.warning("[pollinations_audio] Invalid audio payload (%s, %d bytes)", ctype, len(resp.content))
                return False
            cpath = raw_mp3_path.with_name(f"{raw_mp3_path.stem}_{idx:02d}.mp3")
            cpath.write_bytes(resp.content)
            chunk_files.append(cpath)

        if len(chunk_files) == 1:
            raw_mp3_path.write_bytes(chunk_files[0].read_bytes())
            return True

        concat_txt.write_text("\n".join(f"file '{cf.name}'" for cf in chunk_files), encoding="utf-8")
        proc = subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_txt.name, "-c", "copy", raw_mp3_path.name],
            cwd=str(raw_mp3_path.parent),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        return proc.returncode == 0 and raw_mp3_path.is_file() and raw_mp3_path.stat().st_size > 512
    except Exception as exc:
        logger.warning("[pollinations_audio] Failed: %s", exc)
        return False
    finally:
        for cf in chunk_files:
            cf.unlink(missing_ok=True)
        concat_txt.unlink(missing_ok=True)


async def _try_refined_edge_tts(
    narration: str,
    voice_name: str,
    raw_mp3_path: Path,
    speech_speed: float = 1.05,
) -> bool:
    """Fallback Tier 4: Refined Edge-TTS (rate derived from speech_speed, e.g. 1.05 -> +5%, pitch=-3Hz). NO gTTS!"""
    import edge_tts

    default_edge = os.getenv("EDGE_TTS_VOICE", "vi-VN-HoaiMyNeural").strip() or "vi-VN-HoaiMyNeural"
    edge_voice = voice_name if "Neural" in (voice_name or "") else default_edge
    rate_str = _edge_rate_from_speed(speech_speed)
    for attempt in range(3):
        try:
            communicate = edge_tts.Communicate(
                narration,
                edge_voice,
                rate=rate_str,
                pitch="-3Hz",
            )
            await asyncio.wait_for(communicate.save(str(raw_mp3_path)), timeout=25.0)
            if raw_mp3_path.is_file() and raw_mp3_path.stat().st_size > 512:
                return True
        except Exception as exc:
            logger.warning("[edge_tts] Attempt %d/3 failed: %s", attempt + 1, exc)
            if attempt < 2:
                await asyncio.sleep(1.5)
    return False


def _tempo_filter(atempo: float) -> str:
    if atempo == 1.0:
        return ""
    # Keep each filter at or below 2x so FFmpeg does not skip samples.
    if atempo > 2.0:
        return f"atempo=2.0000,atempo={atempo / 2:.4f}"
    return f"atempo={atempo:.4f}"


def _apply_podcast_mastering(
    raw_audio_path: Path,
    final_mp3_path: Path,
    atempo: float = 1.0,
) -> bool:
    """Apply optional pitch-preserving atempo + warm podcast EQ, compression, -16 LUFS normalization."""
    final_mp3_path.parent.mkdir(parents=True, exist_ok=True)
    rel_in = os.path.relpath(raw_audio_path, final_mp3_path.parent)
    tempo_filter = _tempo_filter(atempo)
    af_chain = f"{tempo_filter},{PODCAST_WARM_AF}" if tempo_filter else PODCAST_WARM_AF
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        rel_in,
        "-af",
        af_chain,
        "-ar",
        "44100",
        "-ac",
        "2",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "192k",
        final_mp3_path.name,
    ]
    proc = subprocess.run(cmd, cwd=str(final_mp3_path.parent), capture_output=True, text=True, timeout=90, check=False)
    return proc.returncode == 0 and final_mp3_path.is_file() and final_mp3_path.stat().st_size > 1024


def _build_tts_provider_order(preferred: str | None) -> list[str]:
    pref = (preferred or os.getenv("TTS_PROVIDER", "auto")).strip().lower()
    if pref in ("", "auto"):
        return list(ALL_TTS_PROVIDERS)
    order: list[str] = []
    if pref in ALL_TTS_PROVIDERS:
        order.append(pref)
    for p in ALL_TTS_PROVIDERS:
        if p not in order:
            order.append(p)
    return order


def _resolve_tier_voices(
    voice_id: str | None,
    elevenlabs_voice_id: str | None = None,
    gemini_voice: str | None = None,
    pollinations_voice: str | None = None,
    edge_voice: str | None = None,
    preferred_provider: str | None = None,
) -> dict[str, str]:
    """Map unified `voice_id` cleanly to its matching tier while keeping safe defaults for fallback tiers."""
    el_v = (elevenlabs_voice_id or os.getenv("ELEVENLABS_VOICE_ID", "EXAVITQu4vr4xnSDxMaL")).strip() or "EXAVITQu4vr4xnSDxMaL"
    gm_v = (gemini_voice or os.getenv("GEMINI_TTS_VOICE", "Aoede")).strip() or "Aoede"
    pl_v = (pollinations_voice or os.getenv("POLLINATIONS_TTS_VOICE", "nova")).strip() or "nova"
    ed_v = (edge_voice or os.getenv("EDGE_TTS_VOICE", "vi-VN-HoaiMyNeural")).strip() or "vi-VN-HoaiMyNeural"
    if "Neural" not in ed_v:
        ed_v = "vi-VN-HoaiMyNeural"

    vid = (voice_id or "").strip()
    pref = (preferred_provider or "").strip().lower()
    if vid:
        low = vid.lower()
        if low in _KNOWN_GEMINI_VOICES:
            gm_v = _KNOWN_GEMINI_VOICES[low]
        elif low in _KNOWN_POLL_VOICES:
            pl_v = _KNOWN_POLL_VOICES[low]
        elif "neural" in low:
            ed_v = vid
        elif pref == "gemini_tts":
            gm_v = vid
        elif pref == "pollinations_audio":
            pl_v = vid
        else:
            el_v = vid

    return {
        "elevenlabs": el_v,
        "gemini_tts": gm_v,
        "pollinations_audio": pl_v,
        "edge_tts": ed_v,
    }


async def _synthesize_four_tier_tts(
    narration: str,
    mood: str,
    out_path: Path,
    tag_id: str,
    preferred_provider: str | None = None,
    tier_voices: dict[str, str] | None = None,
    speech_speed: float = 1.05,
) -> dict[str, Any]:
    """Execute 4-tier TTS (elevenlabs -> gemini_tts -> pollinations_audio -> edge_tts) + FFmpeg Podcast Mastering."""
    speed = _resolve_speech_speed(speech_speed)
    voices = tier_voices or _resolve_tier_voices(None)
    provider_order = _build_tts_provider_order(preferred_provider)
    attempted: list[str] = []
    fallback_reasons: list[str] = []
    raw_candidates: list[Path] = []
    chosen_raw: Path | None = None
    tts_provider_used = ""
    voice_id_used = ""
    warnings: list[str] = []

    for idx, pname in enumerate(provider_order):
        v_target = voices[pname]
        if pname == "elevenlabs":
            if not os.getenv("ELEVENLABS_API_KEY", "").strip():
                attempted.append("elevenlabs:skipped(no_key)")
                if (preferred_provider or "").strip().lower() == "elevenlabs":
                    fallback_reasons.append("elevenlabs_key_not_set")
                continue
            raw_el = _PHIL_AUDIO / f"{tag_id}_raw_el.mp3"
            raw_candidates.append(raw_el)
            ok, reason = await asyncio.to_thread(_try_elevenlabs_tts, narration, v_target, raw_el, speed)
            if ok:
                chosen_raw = raw_el
                tts_provider_used = "elevenlabs"
                voice_id_used = v_target
                attempted.append(f"elevenlabs({v_target}):ok")
                break
            attempted.append(f"elevenlabs({v_target}):failed({reason})")
            if reason:
                fallback_reasons.append(reason)

        elif pname == "gemini_tts":
            raw_wav = _PHIL_AUDIO / f"{tag_id}_raw_gemini.wav"
            raw_candidates.append(raw_wav)
            ok = await asyncio.to_thread(_try_gemini_tts, narration, mood, v_target, raw_wav)
            if ok:
                chosen_raw = raw_wav
                tts_provider_used = "gemini_tts"
                voice_id_used = v_target
                attempted.append(f"gemini_tts({v_target}):ok")
                break
            attempted.append(f"gemini_tts({v_target}):failed")
            if idx == 0 or fallback_reasons:
                fallback_reasons.append("gemini_tts_failed_or_quota")

        elif pname == "pollinations_audio":
            raw_poll = _PHIL_AUDIO / f"{tag_id}_raw_poll.mp3"
            raw_candidates.append(raw_poll)
            ok = await asyncio.to_thread(_try_pollinations_audio, narration, v_target, raw_poll)
            if ok:
                chosen_raw = raw_poll
                tts_provider_used = "pollinations_audio"
                voice_id_used = v_target
                attempted.append(f"pollinations_audio({v_target}):ok")
                break
            attempted.append(f"pollinations_audio({v_target}):failed")
            if idx == 0 or fallback_reasons:
                fallback_reasons.append("pollinations_audio_failed")

        elif pname == "edge_tts":
            raw_edge = _PHIL_AUDIO / f"{tag_id}_raw_edge.mp3"
            raw_candidates.append(raw_edge)
            ok = await _try_refined_edge_tts(narration, v_target, raw_edge, min(speed, EDGE_TTS_MAX_SPEED))
            if ok:
                chosen_raw = raw_edge
                tts_provider_used = "edge_tts"
                voice_id_used = v_target
                attempted.append(f"edge_tts({v_target}):ok")
                break
            attempted.append("edge_tts:failed")

    try:
        if chosen_raw is None:
            return {
                "ok": False,
                "error": f"All Module 2 TTS providers failed (gTTS disabled): {attempted}",
                "attempted_providers": attempted,
                "fallback_reason": "; ".join(fallback_reasons),
            }

        native_limit = {"elevenlabs": ELEVENLABS_MAX_SPEED, "edge_tts": EDGE_TTS_MAX_SPEED}.get(tts_provider_used)
        native_speed = min(speed, native_limit) if native_limit is not None else 1.0
        post_atempo = speed / native_speed
        mastered = await asyncio.to_thread(_apply_podcast_mastering, chosen_raw, out_path, post_atempo)
        if not mastered:
            warnings.append("FFmpeg podcast mastering failed; used basic audio conversion")
            rel_in = os.path.relpath(chosen_raw, out_path.parent)
            tempo_filter = _tempo_filter(post_atempo)
            tempo_args = ["-af", tempo_filter] if tempo_filter else []
            subprocess.run(
                ["ffmpeg", "-y", "-i", rel_in, *tempo_args, "-ar", "44100", "-ac", "2", "-b:a", "192k", out_path.name],
                cwd=str(out_path.parent),
                capture_output=True,
                timeout=60,
                check=True,
            )
    finally:
        for rc in raw_candidates:
            rc.unlink(missing_ok=True)

    return {
        "ok": True,
        "tts_provider_used": tts_provider_used,
        "voice_id_used": voice_id_used,
        "speech_speed": speed,
        "fallback_reason": "; ".join(fallback_reasons),
        "attempted_providers": attempted,
        "warnings": warnings,
    }


def _fetch_elevenlabs_voices_and_quota() -> dict[str, Any]:
    """Fetch ElevenLabs account voices & remaining character quota with 10-minute RAM cache."""
    api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        return {
            "voices": ELEVENLABS_PRESET_VOICES,
            "source": "preset_no_api_key",
            "subscription": {
                "configured": False,
                "character_count": 0,
                "character_limit": 0,
                "remaining_characters": 0,
                "tier": "unconfigured",
            },
        }

    key_hash = hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]
    now = time.monotonic()
    cached = _ELEVENLABS_VOICES_CACHE.get(key_hash)
    if cached and (now - cached[0]) < _ELEVENLABS_CACHE_TTL_SEC:
        return cached[1]

    headers = {"xi-api-key": api_key, "Accept": "application/json", "User-Agent": USER_AGENT}
    voices_out: list[dict[str, Any]] = []
    source_tag = "preset_fallback"

    try:
        v_resp = requests.get("https://api.elevenlabs.io/v1/voices", headers=headers, timeout=12)
        if v_resp.status_code == 200:
            raw_voices = (v_resp.json() or {}).get("voices") or []
            for v in raw_voices:
                labels = v.get("labels") or {}
                desc_parts = [str(val) for val in labels.values() if val]
                voices_out.append(
                    {
                        "voice_id": v.get("voice_id", ""),
                        "name": v.get("name", "Voice"),
                        "labels": labels,
                        "gender": labels.get("gender", ""),
                        "description": ", ".join(desc_parts) if desc_parts else (v.get("category") or "ElevenLabs Voice"),
                        "preview_url": v.get("preview_url") or "",
                    }
                )
            if voices_out:
                source_tag = "live_account"
    except Exception as exc:
        logger.warning("[elevenlabs] Failed to list voices: %s", exc)

    if not voices_out:
        voices_out = list(ELEVENLABS_PRESET_VOICES)

    sub_info = {
        "configured": True,
        "character_count": 0,
        "character_limit": 0,
        "remaining_characters": 0,
        "tier": "unknown",
    }
    try:
        s_resp = requests.get("https://api.elevenlabs.io/v1/user/subscription", headers=headers, timeout=8)
        if s_resp.status_code == 200:
            sd = s_resp.json() or {}
            used = int(sd.get("character_count") or 0)
            limit = int(sd.get("character_limit") or 0)
            sub_info = {
                "configured": True,
                "character_count": used,
                "character_limit": limit,
                "remaining_characters": max(0, limit - used),
                "tier": str(sd.get("tier") or "free"),
            }
    except Exception as exc:
        logger.warning("[elevenlabs] Failed to check subscription quota: %s", exc)

    payload = {"voices": voices_out, "source": source_tag, "subscription": sub_info}
    _ELEVENLABS_VOICES_CACHE[key_hash] = (now, payload)
    return payload


@router.get("/tools/philosophy/tts/voices", response_model=ToolEnvelope)
def list_philosophy_tts_voices(
    provider: str = Query(default="auto", description="auto | elevenlabs | gemini_tts | pollinations_audio | edge_tts"),
) -> ToolEnvelope:
    """Return available voices for the selected TTS provider + ElevenLabs remaining free character quota."""
    start = time.perf_counter()
    prov = (provider or "auto").strip().lower()
    el_bundle = _fetch_elevenlabs_voices_and_quota()

    if prov == "elevenlabs":
        voices = el_bundle["voices"]
        active_provider = "elevenlabs"
    elif prov == "gemini_tts":
        voices = GEMINI_VOICE_CATALOG
        active_provider = "gemini_tts"
    elif prov == "pollinations_audio":
        voices = POLLINATIONS_VOICE_CATALOG
        active_provider = "pollinations_audio"
    elif prov == "edge_tts":
        voices = EDGE_VOICE_CATALOG
        active_provider = "edge_tts"
    else:
        # auto: prefer ElevenLabs voices if key is configured & has remaining quota, else Gemini TTS voices
        sub = el_bundle["subscription"]
        has_el_quota = sub["configured"] and (sub["character_limit"] == 0 or sub["remaining_characters"] > 120)
        if has_el_quota:
            voices = el_bundle["voices"]
            active_provider = "elevenlabs"
        else:
            voices = GEMINI_VOICE_CATALOG
            active_provider = "gemini_tts"

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="list_philosophy_tts_voices",
        execution_ms=elapsed_ms,
        data={
            "requested_provider": prov,
            "active_catalog_provider": active_provider,
            "voices": voices,
            "elevenlabs_subscription": el_bundle["subscription"],
        },
    )


def _sanitize_token(val: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", (val or "").strip())[:48] or "default"


@router.post("/tools/philosophy/tts/preview", response_model=ToolEnvelope)
async def preview_philosophy_tts_voice(payload: TTSPreviewRequest) -> ToolEnvelope:
    """Preview a TTS voice with disk caching in data/media/audio/voice_previews/ to save credits."""
    start = time.perf_counter()
    prov = (payload.provider or "auto").strip().lower()
    mood = (payload.mood or "melancholic").strip().lower()
    sample_text = (payload.sample_text or DEFAULT_PREVIEW_SAMPLE_TEXT).strip()

    tier_voices = _resolve_tier_voices(voice_id=payload.voice_id, preferred_provider=prov)
    effective_prov = prov if prov in ALL_TTS_PROVIDERS else (
        "elevenlabs" if os.getenv("ELEVENLABS_API_KEY", "").strip() else "gemini_tts"
    )
    resolved_vid = payload.voice_id.strip() or tier_voices[effective_prov]

    # Option 1: Zero-credit native ElevenLabs preview_url
    if payload.use_free_preview_url and effective_prov == "elevenlabs":
        el_bundle = await asyncio.to_thread(_fetch_elevenlabs_voices_and_quota)
        preview_url = ""
        for v in el_bundle["voices"]:
            if v.get("voice_id") == resolved_vid and v.get("preview_url"):
                preview_url = v["preview_url"]
                break
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        if not preview_url:
            return ToolEnvelope(
                status="error",
                tool_name="preview_philosophy_tts_voice",
                execution_ms=elapsed_ms,
                error="No free preview_url available for this ElevenLabs voice (configure ELEVENLABS_API_KEY or use Vietnamese preview).",
            )
        return ToolEnvelope(
            status="success",
            tool_name="preview_philosophy_tts_voice",
            execution_ms=elapsed_ms,
            data={
                "audio_path": "",
                "preview_url": preview_url,
                "cached": True,
                "zero_credit": True,
                "tts_provider_used": "elevenlabs",
                "voice_id_used": resolved_vid,
            },
        )

    # Option 2: Cached Vietnamese sample MP3 in data/media/audio/voice_previews/
    speed = _resolve_speech_speed(payload.speech_speed)
    safe_p = _sanitize_token(effective_prov)
    safe_v = _sanitize_token(resolved_vid)
    safe_m = _sanitize_token(mood)
    spd_suffix = "" if abs(speed - 1.05) < 0.005 else f"_{int(round(speed * 100))}x"
    if speed > ELEVENLABS_MAX_SPEED:
        spd_suffix += "_tempo"
    if sample_text == DEFAULT_PREVIEW_SAMPLE_TEXT:
        cache_name = f"{safe_p}_{safe_v}_{safe_m}{spd_suffix}.mp3"
    else:
        txt_hash = hashlib.sha256(sample_text.encode("utf-8")).hexdigest()[:8]
        cache_name = f"{safe_p}_{safe_v}_{safe_m}{spd_suffix}_{txt_hash}.mp3"

    cache_path = _PREVIEW_AUDIO_DIR / cache_name
    if cache_path.is_file() and cache_path.stat().st_size > 1024 and not payload.force_refresh:
        probe = _probe_media(cache_path)
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="success",
            tool_name="preview_philosophy_tts_voice",
            execution_ms=elapsed_ms,
            data={
                "audio_path": str(cache_path),
                "preview_url": "",
                "cached": True,
                "zero_credit": True,
                "duration_sec": probe.get("duration_sec", 0.0),
                "tts_provider_used": effective_prov,
                "voice_id_used": resolved_vid,
                "speech_speed": speed,
                "fallback_reason": "",
            },
        )

    synth = await _synthesize_four_tier_tts(
        narration=sample_text,
        mood=mood,
        out_path=cache_path,
        tag_id=f"preview_{safe_p}_{safe_v}",
        preferred_provider=prov,
        tier_voices=tier_voices,
        speech_speed=speed,
    )
    elapsed_ms = int((time.perf_counter() - start) * 1000)
    if not synth["ok"]:
        return ToolEnvelope(
            status="error",
            tool_name="preview_philosophy_tts_voice",
            execution_ms=elapsed_ms,
            error=synth["error"],
        )

    probe = _probe_media(cache_path)
    return ToolEnvelope(
        status="success",
        tool_name="preview_philosophy_tts_voice",
        execution_ms=elapsed_ms,
        data={
            "audio_path": str(cache_path),
            "preview_url": "",
            "cached": False,
            "zero_credit": False,
            "duration_sec": probe.get("duration_sec", 0.0),
            "tts_provider_used": synth["tts_provider_used"],
            "voice_id_used": synth["voice_id_used"],
            "speech_speed": synth["speech_speed"],
            "fallback_reason": synth["fallback_reason"],
            "attempted_providers": synth["attempted_providers"],
        },
        warnings=synth.get("warnings", []),
    )


@router.post("/tools/philosophy/tts", response_model=ToolEnvelope)
@project_file_operation(lambda payload: payload.project_id)
async def generate_philosophy_tts(payload: PhilosophyTTSRequest) -> ToolEnvelope:
    """Synthesize Vietnamese voice.mp3 via 4-Tier TTS (ElevenLabs -> Gemini -> Pollinations -> Edge) + Podcast Mastering."""
    start = time.perf_counter()
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM philosophy_projects WHERE id = ?", (payload.project_id,)).fetchone()
    if not row:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="error",
            tool_name="philosophy_tts",
            execution_ms=elapsed_ms,
            error=f"project_id {payload.project_id} not found",
        )

    narration = (row["full_narration"] or "").strip()
    if not narration:
        segments = json.loads(row["script_json"] or "[]")
        narration = " ".join(str(s.get("text", "")).strip() for s in segments if isinstance(s, dict)).strip()
    if not narration:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="error",
            tool_name="philosophy_tts",
            execution_ms=elapsed_ms,
            error="Project has empty narration/script",
        )

    mood = (row["mood"] or "contemplative").strip().lower()
    tier_voices = _resolve_tier_voices(
        voice_id=payload.voice_id,
        elevenlabs_voice_id=payload.elevenlabs_voice_id,
        gemini_voice=payload.gemini_voice,
        pollinations_voice=payload.pollinations_voice,
        edge_voice=payload.voice,
        preferred_provider=payload.tts_provider,
    )
    speed = _resolve_speech_speed(payload.speech_speed)
    out_path = _PHIL_AUDIO / f"proj_{payload.project_id}_voice.mp3"

    synth = await _synthesize_four_tier_tts(
        narration=narration,
        mood=mood,
        out_path=out_path,
        tag_id=f"proj_{payload.project_id}",
        preferred_provider=payload.tts_provider,
        tier_voices=tier_voices,
        speech_speed=speed,
    )
    if not synth["ok"]:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="error",
            tool_name="philosophy_tts",
            execution_ms=elapsed_ms,
            error=synth["error"],
        )

    tts_provider_used = synth["tts_provider_used"]
    voice_id_used = synth["voice_id_used"]
    fallback_reason = synth["fallback_reason"]

    probe = _probe_media(out_path)
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE philosophy_projects
            SET voice_path = ?, duration_sec = ?, tts_provider_used = ?, tts_voice_used = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (str(out_path), probe.get("duration_sec", 0.0), tts_provider_used, voice_id_used, payload.project_id),
        )

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="philosophy_tts",
        execution_ms=elapsed_ms,
        data={
            "project_id": payload.project_id,
            "voice_path": str(out_path),
            "duration_sec": probe.get("duration_sec", 0.0),
            "file_size_bytes": probe.get("file_size_bytes", 0),
            "tts_provider_used": tts_provider_used,
            "voice_id_used": voice_id_used,
            "tts_voice_used": voice_id_used,
            "speech_speed": synth["speech_speed"],
            "fallback_reason": fallback_reason,
            "attempted_providers": synth["attempted_providers"],
            "engine": tts_provider_used,
        },
        warnings=synth.get("warnings", []),
    )


@router.post("/tools/philosophy/align", response_model=ToolEnvelope)
@project_file_operation(lambda payload: payload.project_id)
def align_philosophy_words(payload: PhilosophyAlignRequest) -> ToolEnvelope:
    """Extract word-level timestamps with faster-whisper (CPU int8, freed immediately) and align segments."""
    from faster_whisper import WhisperModel

    start = time.perf_counter()
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM philosophy_projects WHERE id = ?", (payload.project_id,)).fetchone()
    if not row or not row["voice_path"] or not Path(row["voice_path"]).is_file():
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="error",
            tool_name="philosophy_align",
            execution_ms=elapsed_ms,
            error="Voice MP3 not found. Run /tools/philosophy/tts first.",
        )

    voice_path = Path(row["voice_path"])
    words_out = _PHIL_SUBS / f"proj_{payload.project_id}_words.json"
    words: list[dict[str, Any]] = []
    model = None

    try:
        model = WhisperModel(payload.model_size, device="cpu", compute_type="int8")
        segments_iter, _info = model.transcribe(
            str(voice_path), language="vi", beam_size=1, word_timestamps=True
        )
        for seg in segments_iter:
            if getattr(seg, "words", None):
                for w in seg.words:
                    tok = (w.word or "").strip()
                    if tok:
                        words.append(
                            {
                                "word": tok,
                                "start": round(float(w.start), 3),
                                "end": round(float(w.end), 3),
                            }
                        )
            else:
                text_tokens = (seg.text or "").strip().split()
                if text_tokens:
                    span = max(0.2, float(seg.end) - float(seg.start))
                    step = span / len(text_tokens)
                    for i, tok in enumerate(text_tokens):
                        words.append(
                            {
                                "word": tok,
                                "start": round(float(seg.start) + i * step, 3),
                                "end": round(float(seg.start) + (i + 1) * step, 3),
                            }
                        )
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(status="error", tool_name="philosophy_align", execution_ms=elapsed_ms, error=str(exc))
    finally:
        if model is not None:
            del model
        gc.collect()

    words_out.write_text(json.dumps({"words": words}, ensure_ascii=False, indent=2), encoding="utf-8")

    # Align segments proportionally across total duration
    total_dur = words[-1]["end"] if words else max(10.0, float(row["duration_sec"] or 10.0))
    script_segments = json.loads(row["script_json"] or "[]")
    if script_segments:
        weights = [max(1, len(str(s.get("text", "")).split())) for s in script_segments]
        total_w = sum(weights)
        cursor = 0.0
        for seg, w in zip(script_segments, weights):
            seg_dur = round(total_dur * (w / total_w), 2)
            seg["start_time"] = round(cursor, 2)
            seg["end_time"] = round(min(total_dur, cursor + seg_dur), 2)
            cursor += seg_dur

    with get_connection() as conn:
        conn.execute(
            """
            UPDATE philosophy_projects
            SET word_timestamps_path = ?, script_json = ?, duration_sec = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (str(words_out), json.dumps(script_segments, ensure_ascii=False), round(total_dur, 2), payload.project_id),
        )

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="philosophy_align",
        execution_ms=elapsed_ms,
        data={
            "project_id": payload.project_id,
            "word_timestamps_path": str(words_out),
            "word_count": len(words),
            "duration_sec": round(total_dur, 2),
            "aligned_segments": script_segments,
        },
    )


@router.post("/tools/philosophy/audio-plan", response_model=ToolEnvelope)
@project_file_operation(lambda payload: payload.project_id)
def build_audio_plan(payload: AudioPlanRequest) -> ToolEnvelope:
    """Select mood BGM and ensure Hook SFX files exist."""
    start = time.perf_counter()
    with get_connection() as conn:
        row = conn.execute("SELECT mood FROM philosophy_projects WHERE id = ?", (payload.project_id,)).fetchone()
    if not row:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="error",
            tool_name="philosophy_audio_plan",
            execution_ms=elapsed_ms,
            error=f"project_id {payload.project_id} not found",
        )

    mood = (payload.mood or row["mood"] or "contemplative").strip().lower()
    mood_dir = _BGM_ROOT / mood
    bgm_candidates = list(mood_dir.glob("*.mp3")) if mood_dir.is_dir() else []
    fallback_bgm = _MEDIA_ROOT / "bgm.mp3"
    bgm_path = str(bgm_candidates[0]) if bgm_candidates else (str(fallback_bgm) if fallback_bgm.is_file() else "")

    sfx = ensure_placeholder_sfx()
    plan = {
        "mood": mood,
        "bgm_path": bgm_path,
        "bgm_volume_db": -18,
        "shutter_sfx": sfx["shutter_sfx"],
        "drop_sfx": sfx["drop_sfx"],
    }

    with get_connection() as conn:
        conn.execute(
            "UPDATE philosophy_projects SET audio_plan_json = ?, updated_at = datetime('now') WHERE id = ?",
            (json.dumps(plan, ensure_ascii=False), payload.project_id),
        )

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="philosophy_audio_plan",
        execution_ms=elapsed_ms,
        data={"project_id": payload.project_id, "audio_plan": plan},
    )
