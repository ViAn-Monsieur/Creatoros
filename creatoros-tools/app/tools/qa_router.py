"""FastAPI router for Quality Assurance & Security Inspection tools.

Provides:
- POST /tools/qa/verify-content: Validate AI-generated content length, structure, and citation provenance.
- POST /tools/qa/inspect-media: Inspect generated video/audio files via ffprobe.
"""

import json
import logging
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.core.security import validate_public_http_url
from app.db.database import get_connection
from app.tools.media_router import _probe_media

logger = logging.getLogger("creatoros.qa_tools")

router = APIRouter(tags=["Quality & Security Tools"])


class ToolEnvelope(BaseModel):
    status: str = "success"
    tool_name: str
    execution_ms: int
    data: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class VerifyContentRequest(BaseModel):
    content_id: int | None = None
    article_post: str = ""
    summary: str = ""
    video_script: list[dict[str, Any]] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)


class InspectMediaRequest(BaseModel):
    content_id: int | None = None
    file_path: str | None = None


@router.post("/tools/qa/verify-content", response_model=ToolEnvelope)
def verify_content(payload: VerifyContentRequest) -> ToolEnvelope:
    """Verify content completeness and check citation URLs against SQLite raw sources."""
    start = time.perf_counter()
    article_post = payload.article_post
    summary = payload.summary
    video_script = payload.video_script
    citations = payload.citations

    with get_connection() as conn:
        if payload.content_id is not None:
            row = conn.execute("SELECT * FROM contents WHERE id = ?", (payload.content_id,)).fetchone()
            if not row:
                elapsed_ms = int((time.perf_counter() - start) * 1000)
                return ToolEnvelope(
                    status="error",
                    tool_name="verify_content",
                    execution_ms=elapsed_ms,
                    error=f"content_id {payload.content_id} not found",
                )
            article_post = row["article_post"] or ""
            summary = row["summary"] or ""
            video_script = json.loads(row["video_script_json"] or "[]")
            citations = json.loads(row["citations_json"] or "[]")

        known_urls = {
            r["source_url"].strip()
            for r in conn.execute("SELECT source_url FROM articles_raw").fetchall()
            if r["source_url"]
        }

    issues: list[str] = []
    warnings: list[str] = []
    score = 1.0

    if len(article_post.strip()) < 200:
        issues.append("article_post too short (< 200 chars)")
        score -= 0.25
    if len(summary.strip()) < 40:
        issues.append("summary too short (< 40 chars)")
        score -= 0.15
    if len(video_script) < 2:
        issues.append("video_script has fewer than 2 scenes")
        score -= 0.25
    if not citations:
        issues.append("missing citations")
        score -= 0.35
    else:
        valid_urls = 0
        matched_db = 0
        for u in citations:
            ok, _ = validate_public_http_url(u)
            if ok:
                valid_urls += 1
            if u.strip() in known_urls:
                matched_db += 1
        if valid_urls == 0:
            issues.append("no valid public HTTP/HTTPS citation URLs")
            score -= 0.35
        elif known_urls and matched_db == 0:
            warnings.append("citations do not match any URL in articles_raw")

    score = max(0.0, round(score, 2))
    passed = len(issues) == 0

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success" if passed else "partial",
        tool_name="verify_content",
        execution_ms=elapsed_ms,
        data={"passed": passed, "quality_score": score, "issues": issues, "citation_count": len(citations)},
        warnings=warnings,
    )


@router.post("/tools/qa/inspect-media", response_model=ToolEnvelope)
def inspect_media(payload: InspectMediaRequest) -> ToolEnvelope:
    """Inspect generated media files via ffprobe to verify streams, size, and duration."""
    start = time.perf_counter()
    targets: list[tuple[str, Path]] = []

    if payload.file_path:
        p = Path(payload.file_path)
        targets.append((p.suffix.lstrip(".") or "file", p))
    elif payload.content_id is not None:
        with get_connection() as conn:
            rows = conn.execute(
                "SELECT asset_type, file_path FROM media_assets WHERE content_id = ?",
                (payload.content_id,),
            ).fetchall()
        for r in rows:
            targets.append((r["asset_type"], Path(r["file_path"])))
    else:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="error",
            tool_name="inspect_media",
            execution_ms=elapsed_ms,
            error="Provide either content_id or file_path",
        )

    results = []
    all_ok = len(targets) > 0
    for kind, path in targets:
        if kind == "subtitle":
            exists = path.is_file()
            size = path.stat().st_size if exists else 0
            ok = exists and size > 0
            results.append({"type": kind, "path": str(path), "ok": ok, "file_size_bytes": size})
        else:
            probe = _probe_media(path)
            ok = probe["exists"] and probe["file_size_bytes"] > 0 and probe["duration_sec"] > 0
            results.append({"type": kind, "path": str(path), "ok": ok, **probe})
        if not ok:
            all_ok = False

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success" if all_ok else "partial",
        tool_name="inspect_media",
        execution_ms=elapsed_ms,
        data={"all_ok": all_ok, "checked_count": len(results), "assets": results},
    )
