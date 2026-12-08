"""CreatorOS FastAPI Tool Server (Phase 1 – Foundation).

Exposes specialized Python tools for n8n workflows over HTTP REST JSON.
Does NOT act as a central orchestrator; n8n controls workflow and AI Agents.
"""

import logging
import os
import shutil
import time
from contextlib import asynccontextmanager
from typing import Any

import requests
from fastapi import FastAPI
from pydantic import BaseModel, Field

from app.db.database import get_connection, init_db
from app.tools.content_router import router as content_router
from app.tools.media_router import router as media_router
from app.tools.philosophy_media_router import router as philosophy_media_router
from app.tools.philosophy_render_router import router as philosophy_render_router
from app.tools.philosophy_visual_router import router as philosophy_visual_router
from app.tools.publish_router import router as publish_router
from app.tools.qa_router import router as qa_router
from app.tools.research_router import router as research_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("creatoros.tool_server")

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")


class ToolResponse(BaseModel):
    """Standardized response envelope for n8n HTTP Request / Tool nodes."""

    status: str = Field(default="success", description="success | partial | error")
    tool_name: str
    execution_ms: int
    data: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class WorkflowRunCreate(BaseModel):
    run_id: str
    workflow_name: str
    topic: str | None = None


class WorkflowRunUpdate(BaseModel):
    status: str
    agent_trace_json: str | None = None
    error_message: str | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db_path = init_db()
    logger.info("CreatorOS SQLite database initialized at %s", db_path)
    yield


app = FastAPI(
    title="CreatorOS Tool Server",
    description="Specialized Python Tools API for n8n News Creator workflows",
    version="0.2.0",
    lifespan=lifespan,
)
app.include_router(research_router)
app.include_router(content_router)
app.include_router(media_router)
app.include_router(publish_router)
app.include_router(qa_router)
app.include_router(philosophy_media_router)
app.include_router(philosophy_visual_router)
app.include_router(philosophy_render_router)


@app.get("/health", response_model=ToolResponse)
def health_check() -> ToolResponse:
    """Check SQLite, FFmpeg, and Ollama connectivity."""
    start = time.perf_counter()
    warnings: list[str] = []

    # 1. SQLite check
    db_ok = False
    try:
        with get_connection() as conn:
            conn.execute("SELECT 1").fetchone()
        db_ok = True
    except Exception as exc:
        warnings.append(f"SQLite error: {exc}")

    # 2. FFmpeg check
    ffmpeg_path = shutil.which("ffmpeg")
    if not ffmpeg_path:
        warnings.append("ffmpeg not found in PATH")

    # 3. Ollama check (non-blocking short timeout)
    ollama_ok = False
    ollama_models: list[str] = []
    try:
        resp = requests.get(f"{OLLAMA_BASE_URL.rstrip('/')}/api/tags", timeout=3)
        if resp.status_code == 200:
            ollama_ok = True
            models = resp.json().get("models") or []
            ollama_models = [m.get("name", "") for m in models if m.get("name")]
        else:
            warnings.append(f"Ollama returned HTTP {resp.status_code}")
    except requests.RequestException:
        warnings.append(f"Ollama not reachable at {OLLAMA_BASE_URL}")

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    status = "success" if (db_ok and ffmpeg_path and ollama_ok) else "partial"

    return ToolResponse(
        status=status,
        tool_name="health_check",
        execution_ms=elapsed_ms,
        data={
            "sqlite_ok": db_ok,
            "ffmpeg_path": ffmpeg_path,
            "ollama_ok": ollama_ok,
            "ollama_models": ollama_models,
        },
        warnings=warnings,
    )


@app.post("/tools/db/runs", response_model=ToolResponse)
def create_workflow_run(payload: WorkflowRunCreate) -> ToolResponse:
    """Register or update a workflow execution run in SQLite."""
    start = time.perf_counter()
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO workflow_runs (run_id, workflow_name, topic, status)
            VALUES (?, ?, ?, 'RUNNING')
            ON CONFLICT(run_id) DO UPDATE SET
                workflow_name = excluded.workflow_name,
                topic = COALESCE(excluded.topic, workflow_runs.topic)
            """,
            (payload.run_id, payload.workflow_name, payload.topic),
        )
    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolResponse(
        status="success",
        tool_name="create_workflow_run",
        execution_ms=elapsed_ms,
        data={"run_id": payload.run_id, "status": "RUNNING"},
    )


@app.patch("/tools/db/runs/{run_id}", response_model=ToolResponse)
def update_workflow_run(run_id: str, payload: WorkflowRunUpdate) -> ToolResponse:
    """Update workflow run status and optional agent trace."""
    start = time.perf_counter()
    with get_connection() as conn:
        cur = conn.execute(
            """
            UPDATE workflow_runs
            SET status = ?,
                finished_at = CASE WHEN ? IN ('SUCCESS', 'FAILED') THEN datetime('now') ELSE finished_at END,
                agent_trace_json = COALESCE(?, agent_trace_json),
                error_message = COALESCE(?, error_message)
            WHERE run_id = ?
            """,
            (
                payload.status,
                payload.status,
                payload.agent_trace_json,
                payload.error_message,
                run_id,
            ),
        )
        updated = cur.rowcount
    elapsed_ms = int((time.perf_counter() - start) * 1000)
    if updated == 0:
        return ToolResponse(
            status="error",
            tool_name="update_workflow_run",
            execution_ms=elapsed_ms,
            error=f"run_id '{run_id}' not found",
        )
    return ToolResponse(
        status="success",
        tool_name="update_workflow_run",
        execution_ms=elapsed_ms,
        data={"run_id": run_id, "status": payload.status},
    )


@app.get("/tools/db/stats", response_model=ToolResponse)
def get_stats() -> ToolResponse:
    """Return basic row counts from SQLite for Dashboard & health verification."""
    start = time.perf_counter()
    with get_connection() as conn:
        stats = {
            "workflow_runs": conn.execute("SELECT COUNT(*) FROM workflow_runs").fetchone()[0],
            "articles_raw": conn.execute("SELECT COUNT(*) FROM articles_raw").fetchone()[0],
            "articles_selected": conn.execute("SELECT COUNT(*) FROM articles_selected").fetchone()[0],
            "contents": conn.execute("SELECT COUNT(*) FROM contents").fetchone()[0],
            "media_assets": conn.execute("SELECT COUNT(*) FROM media_assets").fetchone()[0],
            "publish_logs": conn.execute("SELECT COUNT(*) FROM publish_logs").fetchone()[0],
        }
    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolResponse(
        status="success",
        tool_name="get_stats",
        execution_ms=elapsed_ms,
        data=stats,
    )
