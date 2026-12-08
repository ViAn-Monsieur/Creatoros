"""FastAPI router for Phase 3 Research Automation tools.

Provides:
- POST /tools/extract: Extract clean article text, metadata, and images using Trafilatura/BS4.
- POST /tools/dedup: Deduplicate articles by URL & title similarity and persist to SQLite.
- GET  /tools/db/raw: Read raw articles from SQLite.
- POST /tools/db/selected: Save top selected & verified articles from Research Agent.
"""

import hashlib
import io
import json
import logging
import os
import re
import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from fastapi import APIRouter, Query
from PIL import Image
from pydantic import BaseModel, Field

from app.core.config import REQUEST_TIMEOUT, USER_AGENT
from app.core.security import validate_public_http_url
from app.db.database import get_connection
from crawler.article_extractor import extract_article

logger = logging.getLogger("creatoros.research_tools")

router = APIRouter(tags=["Research Tools"])

_TOOLS_DIR = Path(__file__).resolve().parents[2]
_MEDIA_IMAGES_DIR = _TOOLS_DIR.parent / "data" / "media" / "images"


class ToolEnvelope(BaseModel):
    status: str = "success"
    tool_name: str
    execution_ms: int
    data: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class ExtractRequest(BaseModel):
    url: str = Field(..., description="Article URL to extract")
    source_name: str = Field(default="Web", description="Publisher or source name")
    rss_title: str = Field(default="", description="Fallback title from RSS/search")
    rss_summary: str = Field(default="", description="Fallback summary from RSS/search")
    rss_published_at: str | None = Field(default=None, description="Fallback published timestamp")
    download_images: bool = Field(default=False, description="Download top images locally")
    max_content_chars: int = Field(default=4000, ge=200, le=20000)


class RawArticleIn(BaseModel):
    source_name: str = "Web"
    source_url: str
    title: str
    description: str = ""
    content: str = ""
    published_at: str | None = None
    images: list[str] = Field(default_factory=list)


class DedupRequest(BaseModel):
    run_id: str | None = None
    articles: list[RawArticleIn] = Field(default_factory=list)
    similarity_threshold: float = Field(default=0.72, ge=0.3, le=1.0)
    save_to_db: bool = True


class SelectedArticleIn(BaseModel):
    source_name: str
    source_url: str
    title: str
    verified_summary: str
    reliability_score: float = Field(default=0.8, ge=0.0, le=1.0)
    selection_reason: str = ""
    source_urls: list[str] = Field(default_factory=list)


class SaveSelectedRequest(BaseModel):
    run_id: str
    topic: str = "General"
    selected_articles: list[SelectedArticleIn] = Field(default_factory=list)


class TavilySearchRequest(BaseModel):
    query: str = Field(..., min_length=2)
    max_results: int = Field(default=5, ge=1, le=10)
    topic: str = Field(default="news", description="news | general")
    api_key: str | None = None


def _normalize_title(text: str) -> str:
    cleaned = re.sub(r"[^\w\s]", " ", (text or "").lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _is_similar_title(a: str, b: str, threshold: float) -> bool:
    if not a or not b:
        return False
    return SequenceMatcher(None, a, b).ratio() >= threshold


def _download_top_images(image_urls: list[str], source_url: str, max_count: int = 3) -> list[str]:
    _MEDIA_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", source_url[-40:])
    saved_paths: list[str] = []
    seen_hashes: set[str] = set()

    for idx, img_url in enumerate(image_urls[: max_count * 2], start=1):
        if len(saved_paths) >= max_count:
            break
        try:
            ok, _reason = validate_public_http_url(img_url)
            if not ok:
                continue
            resp = requests.get(
                img_url,
                headers={"User-Agent": USER_AGENT},
                timeout=REQUEST_TIMEOUT,
            )
            resp.raise_for_status()
            if not resp.headers.get("Content-Type", "").startswith("image/"):
                continue
            raw_bytes = resp.content
            if len(raw_bytes) < 4096 or len(raw_bytes) > 10 * 1024 * 1024:
                continue

            digest = hashlib.sha256(raw_bytes).hexdigest()[:16]
            if digest in seen_hashes:
                continue

            with Image.open(io.BytesIO(raw_bytes)) as im:
                w, h = im.size
                if w < 300 or h < 200:
                    continue
                out_path = _MEDIA_IMAGES_DIR / f"{safe_id}_{digest}.jpg"
                im.convert("RGB").save(out_path, format="JPEG", quality=90)

            seen_hashes.add(digest)
            saved_paths.append(str(out_path))
        except Exception as exc:
            logger.warning("Failed to download image %s: %s", img_url, exc)

    return saved_paths


@router.post("/tools/extract", response_model=ToolEnvelope)
def extract_article_tool(payload: ExtractRequest) -> ToolEnvelope:
    """Extract clean text, metadata, and images from an article URL (with SSRF guard)."""
    start = time.perf_counter()
    warnings: list[str] = []

    url_ok, url_err = validate_public_http_url(payload.url)
    if not url_ok:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="error",
            tool_name="extract_article",
            execution_ms=elapsed_ms,
            error=f"Blocked URL ({url_err})",
        )

    rss_input = {
        "sourceName": payload.source_name,
        "sourceUrl": payload.url,
        "rssTitle": payload.rss_title,
        "rssSummary": payload.rss_summary,
        "rssPublishedAt": payload.rss_published_at,
    }

    try:
        article = extract_article(rss_input)
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        logger.warning("Extract failed for %s: %s", payload.url, exc)
        return ToolEnvelope(
            status="error",
            tool_name="extract_article",
            execution_ms=elapsed_ms,
            error=str(exc),
        )

    image_urls = [
        img.get("url", "")
        for img in (article.get("images") or [])
        if isinstance(img, dict) and img.get("url")
    ]
    local_images: list[str] = []
    if payload.download_images and image_urls:
        local_images = _download_top_images(image_urls, payload.url)
        if not local_images:
            warnings.append("No images could be downloaded locally")

    content = (article.get("content") or "")[: payload.max_content_chars]
    ext_meta = article.get("extraction") or {}
    status = "success" if ext_meta.get("status") == "SUCCESS" else "partial"

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status=status,
        tool_name="extract_article",
        execution_ms=elapsed_ms,
        data={
            "source_name": article.get("sourceName", payload.source_name),
            "source_url": article.get("sourceUrl", payload.url),
            "title": article.get("title", ""),
            "description": article.get("description", ""),
            "content": content,
            "author": article.get("author", []),
            "published_at": article.get("publishedAt"),
            "thumbnail": article.get("thumbnail", ""),
            "images": image_urls[:5],
            "local_images": local_images,
            "extraction_status": ext_meta.get("status", "PARTIAL"),
            "content_length": ext_meta.get("contentLength", len(content)),
        },
        warnings=warnings,
    )


@router.post("/tools/dedup", response_model=ToolEnvelope)
def dedup_articles_tool(payload: DedupRequest) -> ToolEnvelope:
    """Deduplicate articles by URL & title similarity and optionally persist to SQLite."""
    start = time.perf_counter()
    unique_articles: list[dict[str, Any]] = []
    duplicate_details: list[dict[str, str]] = []

    with get_connection() as conn:
        if payload.save_to_db and payload.run_id:
            conn.execute(
                """
                INSERT INTO workflow_runs (run_id, workflow_name, status)
                VALUES (?, 'WF-01 News Collection', 'RUNNING')
                ON CONFLICT(run_id) DO NOTHING
                """,
                (payload.run_id,),
            )

        existing_rows = conn.execute(
            "SELECT source_url, title FROM articles_raw ORDER BY id DESC LIMIT 300"
        ).fetchall()
        seen_urls = {row["source_url"].strip() for row in existing_rows if row["source_url"]}
        seen_titles = [_normalize_title(row["title"]) for row in existing_rows if row["title"]]

        for item in payload.articles:
            url = item.source_url.strip()
            norm_title = _normalize_title(item.title)

            if not url or url in seen_urls:
                duplicate_details.append({"url": url, "title": item.title, "reason": "duplicate_url"})
                continue

            if any(_is_similar_title(norm_title, prev, payload.similarity_threshold) for prev in seen_titles):
                duplicate_details.append({"url": url, "title": item.title, "reason": "similar_title"})
                continue

            seen_urls.add(url)
            if norm_title:
                seen_titles.append(norm_title)

            raw_id = None
            if payload.save_to_db:
                cur = conn.execute(
                    """
                    INSERT INTO articles_raw (
                        run_id, source_name, source_url, title,
                        description, content, published_at, image_urls_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        payload.run_id,
                        item.source_name,
                        url,
                        item.title,
                        item.description,
                        item.content,
                        item.published_at,
                        json.dumps(item.images, ensure_ascii=False),
                    ),
                )
                raw_id = cur.lastrowid

            unique_articles.append(
                {
                    "raw_article_id": raw_id,
                    "source_name": item.source_name,
                    "source_url": url,
                    "title": item.title,
                    "description": item.description,
                    "content": item.content,
                    "published_at": item.published_at,
                    "images": item.images,
                }
            )

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="dedup_articles",
        execution_ms=elapsed_ms,
        data={
            "total_received": len(payload.articles),
            "unique_count": len(unique_articles),
            "duplicates_removed": len(duplicate_details),
            "unique_articles": unique_articles,
            "duplicate_details": duplicate_details,
        },
    )


@router.get("/tools/db/raw", response_model=ToolEnvelope)
def get_raw_articles(
    run_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
) -> ToolEnvelope:
    """Fetch recent raw articles from SQLite for Research Agent."""
    start = time.perf_counter()
    with get_connection() as conn:
        if run_id:
            rows = conn.execute(
                """
                SELECT id, run_id, source_name, source_url, title, description,
                       substr(COALESCE(content, ''), 1, 1500) AS content_preview,
                       published_at, image_urls_json, created_at
                FROM articles_raw
                WHERE run_id = ?
                ORDER BY id DESC LIMIT ?
                """,
                (run_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, run_id, source_name, source_url, title, description,
                       substr(COALESCE(content, ''), 1, 1500) AS content_preview,
                       published_at, image_urls_json, created_at
                FROM articles_raw
                ORDER BY id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()

    articles = []
    for r in rows:
        articles.append(
            {
                "raw_article_id": r["id"],
                "run_id": r["run_id"],
                "source_name": r["source_name"],
                "source_url": r["source_url"],
                "title": r["title"],
                "description": r["description"],
                "content_preview": r["content_preview"],
                "published_at": r["published_at"],
                "images": json.loads(r["image_urls_json"] or "[]"),
            }
        )

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="get_raw_articles",
        execution_ms=elapsed_ms,
        data={"count": len(articles), "articles": articles},
    )


@router.post("/tools/db/selected", response_model=ToolEnvelope)
def save_selected_articles(payload: SaveSelectedRequest) -> ToolEnvelope:
    """Save top selected & verified articles from WF-02 Research Agent into SQLite."""
    start = time.perf_counter()
    saved_ids: list[int] = []

    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO workflow_runs (run_id, workflow_name, topic, status)
            VALUES (?, 'WF-02 Research Agent', ?, 'RUNNING')
            ON CONFLICT(run_id) DO UPDATE SET
                topic = COALESCE(excluded.topic, workflow_runs.topic)
            """,
            (payload.run_id, payload.topic),
        )

        for item in payload.selected_articles:
            raw_row = conn.execute(
                "SELECT id FROM articles_raw WHERE source_url = ?",
                (item.source_url.strip(),),
            ).fetchone()
            raw_id = raw_row["id"] if raw_row else None

            urls = item.source_urls or [item.source_url]
            cur = conn.execute(
                """
                INSERT INTO articles_selected (
                    run_id, raw_article_id, topic, reliability_score,
                    verified_summary, source_urls_json, selection_reason
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload.run_id,
                    raw_id,
                    payload.topic,
                    item.reliability_score,
                    item.verified_summary,
                    json.dumps(urls, ensure_ascii=False),
                    item.selection_reason,
                ),
            )
            saved_ids.append(cur.lastrowid)

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="save_selected_articles",
        execution_ms=elapsed_ms,
        data={"run_id": payload.run_id, "saved_count": len(saved_ids), "selected_ids": saved_ids},
    )


@router.post("/tools/tavily/search", response_model=ToolEnvelope)
def tavily_search(payload: TavilySearchRequest) -> ToolEnvelope:
    """Search news/web articles via Tavily API and normalize into RawArticleIn format."""
    start = time.perf_counter()
    api_key = (payload.api_key or os.getenv("TAVILY_API_KEY", "")).strip()
    if not api_key:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="error",
            tool_name="tavily_search",
            execution_ms=elapsed_ms,
            error="Missing TAVILY_API_KEY in creatoros-tools/.env",
        )

    try:
        resp = requests.post(
            "https://api.tavily.com/search",
            json={
                "api_key": api_key,
                "query": payload.query,
                "topic": payload.topic,
                "search_depth": "basic",
                "max_results": payload.max_results,
                "include_images": True,
            },
            timeout=20,
        )
        resp.raise_for_status()
        body = resp.json()
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(status="error", tool_name="tavily_search", execution_ms=elapsed_ms, error=str(exc))

    raw_images = [img if isinstance(img, str) else img.get("url", "") for img in (body.get("images") or [])]
    articles = []
    for item in body.get("results") or []:
        url = (item.get("url") or "").strip()
        if not url:
            continue
        articles.append(
            {
                "source_name": "Tavily",
                "source_url": url,
                "title": item.get("title") or "",
                "description": (item.get("content") or "")[:400],
                "content": item.get("content") or "",
                "published_at": item.get("published_date"),
                "images": [u for u in raw_images[:3] if u],
            }
        )

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="tavily_search",
        execution_ms=elapsed_ms,
        data={"query": payload.query, "count": len(articles), "articles": articles},
    )
