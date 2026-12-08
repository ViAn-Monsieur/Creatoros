"""FastAPI router for Phase 4 Content Production database operations.

Provides:
- GET  /tools/db/selected: Fetch selected articles (joined with raw metadata/images) for Content Agent.
- POST /tools/db/contents: Save generated article, summary, video script, podcast script, citations.
- GET  /tools/db/contents: List generated contents from SQLite.
"""

import json
import logging
import time
from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.db.database import get_connection

logger = logging.getLogger("creatoros.content_tools")

router = APIRouter(tags=["Content Tools"])


class ToolEnvelope(BaseModel):
    status: str = "success"
    tool_name: str
    execution_ms: int
    data: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class ContentItemIn(BaseModel):
    run_id: str
    selected_article_id: int | None = None
    title: str
    article_post: str
    summary: str = ""
    video_script_json: list[dict[str, Any]] | str = Field(default_factory=list)
    podcast_segment: str = ""
    hashtags: str = ""
    citations: list[str] = Field(default_factory=list)
    quality_check: str = "PASS"
    quality_issues: list[str] = Field(default_factory=list)


class SaveContentsRequest(BaseModel):
    contents: list[ContentItemIn] = Field(default_factory=list)


@router.get("/tools/db/selected", response_model=ToolEnvelope)
def get_selected_articles(
    run_id: str | None = Query(default=None),
    limit: int = Query(default=5, ge=1, le=20),
    only_pending: bool = Query(default=False, description="Skip articles that already have generated content"),
) -> ToolEnvelope:
    """Fetch selected articles joined with raw article title, source, and images."""
    start = time.perf_counter()

    where_clauses = []
    params: list[Any] = []
    if run_id:
        where_clauses.append("s.run_id = ?")
        params.append(run_id)
    if only_pending:
        where_clauses.append("NOT EXISTS (SELECT 1 FROM contents c WHERE c.selected_article_id = s.id)")

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
    params.append(limit)

    query = f"""
        SELECT
            s.id AS selected_article_id,
            s.run_id,
            s.topic,
            s.reliability_score,
            s.verified_summary,
            s.source_urls_json,
            s.selection_reason,
            r.source_name,
            r.source_url,
            r.title,
            r.image_urls_json,
            s.created_at
        FROM articles_selected s
        LEFT JOIN articles_raw r ON s.raw_article_id = r.id
        {where_sql}
        ORDER BY s.id DESC
        LIMIT ?
    """

    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()

    articles = []
    for row in rows:
        source_urls = json.loads(row["source_urls_json"] or "[]")
        primary_url = row["source_url"] or (source_urls[0] if source_urls else "")
        articles.append(
            {
                "selected_article_id": row["selected_article_id"],
                "run_id": row["run_id"],
                "topic": row["topic"],
                "source_name": row["source_name"] or "Verified Source",
                "source_url": primary_url,
                "source_urls": source_urls,
                "title": row["title"] or (row["verified_summary"] or "")[:80],
                "verified_summary": row["verified_summary"] or "",
                "reliability_score": row["reliability_score"],
                "selection_reason": row["selection_reason"] or "",
                "images": json.loads(row["image_urls_json"] or "[]"),
            }
        )

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="get_selected_articles",
        execution_ms=elapsed_ms,
        data={"count": len(articles), "selected_articles": articles},
    )


@router.post("/tools/db/contents", response_model=ToolEnvelope)
def save_contents(payload: SaveContentsRequest) -> ToolEnvelope:
    """Save generated content items from WF-03 Content Agent into SQLite."""
    start = time.perf_counter()
    saved_ids: list[int] = []

    with get_connection() as conn:
        for item in payload.contents:
            conn.execute(
                """
                INSERT INTO workflow_runs (run_id, workflow_name, status)
                VALUES (?, 'WF-03 Content Agent', 'RUNNING')
                ON CONFLICT(run_id) DO NOTHING
                """,
                (item.run_id,),
            )

            video_script_str = (
                item.video_script_json
                if isinstance(item.video_script_json, str)
                else json.dumps(item.video_script_json, ensure_ascii=False)
            )
            citations_str = json.dumps(item.citations, ensure_ascii=False)
            note = (
                f"Quality: {item.quality_check}"
                + (f" ({'; '.join(item.quality_issues)})" if item.quality_issues else "")
            )

            cur = conn.execute(
                """
                INSERT INTO contents (
                    run_id, selected_article_id, title, article_post, summary,
                    video_script_json, podcast_segment, hashtags, citations_json,
                    approval_status, reviewer_note
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING_REVIEW', ?)
                """,
                (
                    item.run_id,
                    item.selected_article_id,
                    item.title,
                    item.article_post,
                    item.summary,
                    video_script_str,
                    item.podcast_segment,
                    item.hashtags,
                    citations_str,
                    note,
                ),
            )
            saved_ids.append(cur.lastrowid)

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="save_contents",
        execution_ms=elapsed_ms,
        data={"saved_count": len(saved_ids), "content_ids": saved_ids},
    )


@router.get("/tools/db/contents", response_model=ToolEnvelope)
def list_contents(
    approval_status: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
) -> ToolEnvelope:
    """List generated contents from SQLite."""
    start = time.perf_counter()
    with get_connection() as conn:
        if approval_status:
            rows = conn.execute(
                """
                SELECT id, run_id, selected_article_id, title, summary,
                       article_post, video_script_json, podcast_segment,
                       hashtags, citations_json, approval_status, reviewer_note, created_at
                FROM contents
                WHERE approval_status = ?
                ORDER BY id DESC LIMIT ?
                """,
                (approval_status, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, run_id, selected_article_id, title, summary,
                       article_post, video_script_json, podcast_segment,
                       hashtags, citations_json, approval_status, reviewer_note, created_at
                FROM contents
                ORDER BY id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()

    items = []
    for r in rows:
        items.append(
            {
                "content_id": r["id"],
                "run_id": r["run_id"],
                "selected_article_id": r["selected_article_id"],
                "title": r["title"],
                "summary": r["summary"],
                "article_post": r["article_post"],
                "video_script": json.loads(r["video_script_json"] or "[]"),
                "podcast_segment": r["podcast_segment"],
                "hashtags": r["hashtags"],
                "citations": json.loads(r["citations_json"] or "[]"),
                "approval_status": r["approval_status"],
                "reviewer_note": r["reviewer_note"],
                "created_at": r["created_at"],
            }
        )

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="list_contents",
        execution_ms=elapsed_ms,
        data={"count": len(items), "contents": items},
    )
