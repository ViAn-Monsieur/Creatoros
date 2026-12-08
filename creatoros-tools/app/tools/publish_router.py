"""FastAPI router for Phase 6 Human Approval & Social Publishing.

Provides:
- GET  /tools/db/review-queue: Fetch contents with media assets and publish status.
- POST /tools/db/contents/{content_id}/review: Edit & Approve/Reject content.
- POST /tools/publish/export: Guarded publish (requires APPROVED, prevents duplicate publish, exports Social Package & logs).
- GET  /tools/db/runs: List workflow execution history for Dashboard.
- GET  /tools/db/publish-logs: List publish history for Dashboard.
"""

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

import requests
from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.db.database import get_connection

logger = logging.getLogger("creatoros.publish_tools")

router = APIRouter(tags=["Review & Publish Tools"])

_TOOLS_DIR = Path(__file__).resolve().parents[2]
_PUBLISHED_DIR = _TOOLS_DIR.parent / "data" / "published"
_PUBLISHED_DIR.mkdir(parents=True, exist_ok=True)


class ToolEnvelope(BaseModel):
    status: str = "success"
    tool_name: str
    execution_ms: int
    data: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class ReviewRequest(BaseModel):
    approval_status: str = Field(..., pattern="^(PENDING_REVIEW|APPROVED|REJECTED)$")
    title: str | None = None
    article_post: str | None = None
    summary: str | None = None
    hashtags: str | None = None
    reviewer_note: str | None = None


class PublishExportRequest(BaseModel):
    content_id: int
    platform: str = Field(
        default="social_package",
        description="social_package | facebook | youtube_shorts | tiktok | telegram | discord",
    )


class TelegramPublishRequest(BaseModel):
    content_id: int
    bot_token: str | None = None
    chat_id: str | None = None


class DiscordPublishRequest(BaseModel):
    content_id: int
    webhook_url: str | None = None


class PublishLogRecordRequest(BaseModel):
    content_id: int
    platform: str
    status: str = "SUCCESS"
    external_id: str | None = None
    published_url: str | None = None
    error_message: str | None = None


@router.get("/tools/db/review-queue", response_model=ToolEnvelope)
def get_review_queue(
    status: str | None = Query(default=None),
    content_id: int | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
) -> ToolEnvelope:
    """Return contents joined with media assets for review and publishing."""
    start = time.perf_counter()

    where_clauses = []
    params: list[Any] = []
    if status:
        where_clauses.append("c.approval_status = ?")
        params.append(status)
    if content_id is not None:
        where_clauses.append("c.id = ?")
        params.append(content_id)

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
    params.append(limit)

    with get_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT c.id AS content_id, c.run_id, c.title, c.article_post, c.summary,
                   c.video_script_json, c.podcast_segment, c.hashtags, c.citations_json,
                   c.approval_status, c.reviewer_note, c.created_at, c.updated_at
            FROM contents c
            {where_sql}
            ORDER BY c.id DESC
            LIMIT ?
            """,
            params,
        ).fetchall()

        items = []
        for r in rows:
            cid = r["content_id"]
            assets = conn.execute(
                "SELECT asset_type, file_path, duration_sec, file_size_bytes FROM media_assets WHERE content_id = ?",
                (cid,),
            ).fetchall()
            media_map = {
                a["asset_type"]: {
                    "file_path": a["file_path"],
                    "duration_sec": a["duration_sec"],
                    "file_size_bytes": a["file_size_bytes"],
                }
                for a in assets
            }
            items.append(
                {
                    "content_id": cid,
                    "run_id": r["run_id"],
                    "title": r["title"],
                    "article_post": r["article_post"],
                    "summary": r["summary"],
                    "video_script": json.loads(r["video_script_json"] or "[]"),
                    "podcast_segment": r["podcast_segment"],
                    "hashtags": r["hashtags"],
                    "citations": json.loads(r["citations_json"] or "[]"),
                    "approval_status": r["approval_status"],
                    "reviewer_note": r["reviewer_note"] or "",
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                    "media": media_map,
                }
            )

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="get_review_queue",
        execution_ms=elapsed_ms,
        data={"count": len(items), "items": items},
    )


@router.post("/tools/db/contents/{content_id}/review", response_model=ToolEnvelope)
def review_content(content_id: int, payload: ReviewRequest) -> ToolEnvelope:
    """Update content edits and set human approval status (APPROVED / REJECTED)."""
    start = time.perf_counter()
    with get_connection() as conn:
        cur = conn.execute(
            """
            UPDATE contents
            SET approval_status = ?,
                title = COALESCE(?, title),
                article_post = COALESCE(?, article_post),
                summary = COALESCE(?, summary),
                hashtags = COALESCE(?, hashtags),
                reviewer_note = COALESCE(?, reviewer_note),
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (
                payload.approval_status,
                payload.title,
                payload.article_post,
                payload.summary,
                payload.hashtags,
                payload.reviewer_note,
                content_id,
            ),
        )
        updated = cur.rowcount

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    if updated == 0:
        return ToolEnvelope(
            status="error",
            tool_name="review_content",
            execution_ms=elapsed_ms,
            error=f"content_id {content_id} not found",
        )
    return ToolEnvelope(
        status="success",
        tool_name="review_content",
        execution_ms=elapsed_ms,
        data={"content_id": content_id, "approval_status": payload.approval_status},
    )


def _load_publish_context(conn, content_id: int, platform: str, tool_name: str, start: float):
    """Validate content existence, human approval, and duplicate publish guard."""
    row = conn.execute("SELECT * FROM contents WHERE id = ?", (content_id,)).fetchone()
    if not row:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return None, None, ToolEnvelope(
            status="error",
            tool_name=tool_name,
            execution_ms=elapsed_ms,
            error=f"content_id {content_id} not found",
        )

    if row["approval_status"] not in ("APPROVED", "PUBLISHED"):
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return None, None, ToolEnvelope(
            status="error",
            tool_name=tool_name,
            execution_ms=elapsed_ms,
            error=f"Human approval required: current status is '{row['approval_status']}'",
        )

    dup = conn.execute(
        "SELECT id, published_url, published_at FROM publish_logs WHERE content_id = ? AND platform = ? AND status = 'SUCCESS'",
        (content_id, platform),
    ).fetchone()
    if dup:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return None, None, ToolEnvelope(
            status="partial",
            tool_name=tool_name,
            execution_ms=elapsed_ms,
            warnings=[f"Already published to '{platform}' at {dup['published_at']}"],
            data={
                "content_id": content_id,
                "platform": platform,
                "already_published": True,
                "published_url": dup["published_url"],
            },
        )

    assets = conn.execute(
        "SELECT asset_type, file_path, duration_sec FROM media_assets WHERE content_id = ?",
        (content_id,),
    ).fetchall()
    media = {a["asset_type"]: a["file_path"] for a in assets}
    return row, media, None


def _format_caption(row, platform: str) -> str:
    citations = json.loads(row["citations_json"] or "[]")
    cite_line = "\n".join(f"- {u}" for u in citations[:3])
    if platform in ("tiktok", "youtube_shorts"):
        return f"{row['title']}\n\n{row['summary'] or ''}\n\n{row['hashtags'] or ''}\nNguon:\n{cite_line}".strip()
    return f"{row['title']}\n\n{row['article_post'] or row['summary'] or ''}\n\n{row['hashtags'] or ''}\n\nNguon:\n{cite_line}".strip()


@router.post("/tools/publish/export", response_model=ToolEnvelope)
def publish_export(payload: PublishExportRequest) -> ToolEnvelope:
    """Export an APPROVED content package (with platform-ready caption) and log publication."""
    start = time.perf_counter()

    with get_connection() as conn:
        row, media, guard_err = _load_publish_context(
            conn, payload.content_id, payload.platform, "publish_export", start
        )
        if guard_err is not None:
            return guard_err

        citations = json.loads(row["citations_json"] or "[]")
        caption_text = _format_caption(row, payload.platform)
        package = {
            "content_id": payload.content_id,
            "platform": payload.platform,
            "title": row["title"],
            "summary": row["summary"],
            "article_post": row["article_post"],
            "hashtags": row["hashtags"],
            "citations": citations,
            "media": media,
            "ready_caption": caption_text,
        }
        out_dir = _PUBLISHED_DIR / payload.platform if payload.platform != "social_package" else _PUBLISHED_DIR
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / f"content_{payload.content_id}_{payload.platform}.json"
        txt_file = out_dir / f"content_{payload.content_id}_{payload.platform}_caption.txt"
        out_file.write_text(json.dumps(package, ensure_ascii=False, indent=2), encoding="utf-8")
        txt_file.write_text(caption_text, encoding="utf-8")

        conn.execute(
            """
            INSERT INTO publish_logs (content_id, platform, status, external_id, published_url)
            VALUES (?, ?, 'SUCCESS', ?, ?)
            """,
            (payload.content_id, payload.platform, out_file.name, str(out_file)),
        )
        conn.execute(
            "UPDATE contents SET approval_status = 'PUBLISHED', updated_at = datetime('now') WHERE id = ?",
            (payload.content_id,),
        )

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="publish_export",
        execution_ms=elapsed_ms,
        data={
            "content_id": payload.content_id,
            "platform": payload.platform,
            "package_path": str(out_file),
            "caption_path": str(txt_file),
            "already_published": False,
        },
    )


@router.post("/tools/publish/telegram", response_model=ToolEnvelope)
def publish_telegram(payload: TelegramPublishRequest) -> ToolEnvelope:
    """Publish an APPROVED content item + MP4 video to Telegram via Bot API."""
    start = time.perf_counter()
    bot_token = payload.bot_token or os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = payload.chat_id or os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not bot_token or not chat_id:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="error",
            tool_name="publish_telegram",
            execution_ms=elapsed_ms,
            error="Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID in creatoros-tools/.env",
        )

    with get_connection() as conn:
        row, media, guard_err = _load_publish_context(
            conn, payload.content_id, "telegram", "publish_telegram", start
        )
        if guard_err is not None:
            return guard_err

        text = _format_caption(row, "telegram")[:4000]
        base_url = f"https://api.telegram.org/bot{bot_token}"
        try:
            msg_resp = requests.post(
                f"{base_url}/sendMessage",
                json={"chat_id": chat_id, "text": text, "disable_web_page_preview": False},
                timeout=20,
            )
            msg_data = msg_resp.json()
            if not msg_data.get("ok"):
                raise RuntimeError(msg_data.get("description", "Telegram sendMessage failed"))

            msg_id = str((msg_data.get("result") or {}).get("message_id", ""))
            raw_video = media.get("video") or ""
            video_path = Path(raw_video) if raw_video else None
            if video_path is not None and video_path.is_file():
                with open(video_path, "rb") as vf:
                    requests.post(
                        f"{base_url}/sendVideo",
                        data={"chat_id": chat_id, "caption": (row["title"] or "")[:1000]},
                        files={"video": vf},
                        timeout=60,
                    )
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            return ToolEnvelope(
                status="error",
                tool_name="publish_telegram",
                execution_ms=elapsed_ms,
                error=str(exc),
            )

        conn.execute(
            """
            INSERT INTO publish_logs (content_id, platform, status, external_id, published_url)
            VALUES (?, 'telegram', 'SUCCESS', ?, ?)
            """,
            (payload.content_id, msg_id, f"telegram://chat/{chat_id}/msg/{msg_id}"),
        )
        conn.execute(
            "UPDATE contents SET approval_status = 'PUBLISHED', updated_at = datetime('now') WHERE id = ?",
            (payload.content_id,),
        )

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="publish_telegram",
        execution_ms=elapsed_ms,
        data={"content_id": payload.content_id, "platform": "telegram", "message_id": msg_id},
    )


@router.post("/tools/publish/discord", response_model=ToolEnvelope)
def publish_discord(payload: DiscordPublishRequest) -> ToolEnvelope:
    """Publish an APPROVED content item + MP4 video to Discord via Webhook."""
    start = time.perf_counter()
    webhook_url = payload.webhook_url or os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook_url:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="error",
            tool_name="publish_discord",
            execution_ms=elapsed_ms,
            error="Missing DISCORD_WEBHOOK_URL in creatoros-tools/.env",
        )

    with get_connection() as conn:
        row, media, guard_err = _load_publish_context(
            conn, payload.content_id, "discord", "publish_discord", start
        )
        if guard_err is not None:
            return guard_err

        content_msg = _format_caption(row, "discord")[:1950]
        raw_video = media.get("video") or ""
        video_path = Path(raw_video) if raw_video else None
        try:
            if video_path is not None and video_path.is_file() and video_path.stat().st_size < 24 * 1024 * 1024:
                with open(video_path, "rb") as vf:
                    resp = requests.post(
                        webhook_url,
                        data={"content": content_msg},
                        files={"file": (video_path.name, vf, "video/mp4")},
                        timeout=60,
                    )
            else:
                resp = requests.post(webhook_url, json={"content": content_msg}, timeout=20)
            if resp.status_code not in (200, 204):
                raise RuntimeError(f"Discord HTTP {resp.status_code}: {resp.text[:200]}")
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            return ToolEnvelope(
                status="error",
                tool_name="publish_discord",
                execution_ms=elapsed_ms,
                error=str(exc),
            )

        conn.execute(
            """
            INSERT INTO publish_logs (content_id, platform, status, external_id, published_url)
            VALUES (?, 'discord', 'SUCCESS', ?, ?)
            """,
            (payload.content_id, f"discord_{payload.content_id}", "discord://webhook"),
        )
        conn.execute(
            "UPDATE contents SET approval_status = 'PUBLISHED', updated_at = datetime('now') WHERE id = ?",
            (payload.content_id,),
        )

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="publish_discord",
        execution_ms=elapsed_ms,
        data={"content_id": payload.content_id, "platform": "discord"},
    )


@router.get("/tools/db/runs", response_model=ToolEnvelope)
def list_workflow_runs(limit: int = Query(default=20, ge=1, le=100)) -> ToolEnvelope:
    """List workflow execution runs for Streamlit Dashboard."""
    start = time.perf_counter()
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT run_id, workflow_name, topic, status, started_at, finished_at, error_message FROM workflow_runs ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="list_workflow_runs",
        execution_ms=elapsed_ms,
        data={"runs": [dict(r) for r in rows]},
    )


@router.post("/tools/db/publish-log", response_model=ToolEnvelope)
def record_publish_log(payload: PublishLogRecordRequest) -> ToolEnvelope:
    """Record a publication result sent directly from n8n native nodes (e.g. Telegram node)."""
    start = time.perf_counter()
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO publish_logs (content_id, platform, status, external_id, published_url, error_message)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                payload.content_id,
                payload.platform,
                payload.status,
                payload.external_id,
                payload.published_url,
                payload.error_message,
            ),
        )
        log_id = cur.lastrowid
        if payload.status == "SUCCESS":
            conn.execute(
                "UPDATE contents SET approval_status = 'PUBLISHED', updated_at = datetime('now') WHERE id = ?",
                (payload.content_id,),
            )

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="record_publish_log",
        execution_ms=elapsed_ms,
        data={"log_id": log_id, "content_id": payload.content_id, "platform": payload.platform},
    )


@router.get("/tools/db/publish-logs", response_model=ToolEnvelope)
def list_publish_logs(limit: int = Query(default=20, ge=1, le=100)) -> ToolEnvelope:
    """List publish logs for Streamlit Dashboard."""
    start = time.perf_counter()
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT p.id, p.content_id, c.title, p.platform, p.status, p.published_url, p.published_at
            FROM publish_logs p
            LEFT JOIN contents c ON p.content_id = c.id
            ORDER BY p.id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="list_publish_logs",
        execution_ms=elapsed_ms,
        data={"logs": [dict(r) for r in rows]},
    )
