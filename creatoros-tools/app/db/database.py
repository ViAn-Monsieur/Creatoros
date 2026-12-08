"""SQLite database initialization and connection helper for CreatorOS MVP.

Uses WAL mode so FastAPI Tool Server and Streamlit Dashboard can read/write
concurrently without lock contention.
"""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

# Default DB path: <repo_root>/data/creatoros.db
_TOOLS_DIR = Path(__file__).resolve().parents[2]
_DEFAULT_DB_PATH = _TOOLS_DIR.parent / "data" / "creatoros.db"


def get_db_path() -> Path:
    """Return configured SQLite database path and ensure parent directory exists."""
    raw = os.getenv("CREATOROS_DB_PATH", str(_DEFAULT_DB_PATH))
    db_path = Path(raw)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return db_path


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """Yield a configured SQLite connection with row_factory and WAL mode."""
    conn = sqlite3.connect(str(get_db_path()), timeout=15.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS workflow_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL UNIQUE,
    workflow_name TEXT NOT NULL,
    topic TEXT,
    status TEXT NOT NULL DEFAULT 'RUNNING',
    started_at TEXT NOT NULL DEFAULT (datetime('now')),
    finished_at TEXT,
    agent_trace_json TEXT,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS articles_raw (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT,
    source_name TEXT NOT NULL,
    source_url TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    description TEXT,
    content TEXT,
    published_at TEXT,
    image_urls_json TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (run_id) REFERENCES workflow_runs(run_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS articles_selected (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    raw_article_id INTEGER,
    topic TEXT NOT NULL,
    reliability_score REAL DEFAULT 0.0,
    verified_summary TEXT,
    source_urls_json TEXT,
    selection_reason TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (run_id) REFERENCES workflow_runs(run_id) ON DELETE CASCADE,
    FOREIGN KEY (raw_article_id) REFERENCES articles_raw(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS contents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    selected_article_id INTEGER,
    title TEXT NOT NULL,
    article_post TEXT,
    summary TEXT,
    video_script_json TEXT,
    podcast_segment TEXT,
    hashtags TEXT,
    citations_json TEXT,
    approval_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW',
    reviewer_note TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (run_id) REFERENCES workflow_runs(run_id) ON DELETE CASCADE,
    FOREIGN KEY (selected_article_id) REFERENCES articles_selected(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS media_assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    content_id INTEGER,
    asset_type TEXT NOT NULL,
    file_path TEXT NOT NULL,
    duration_sec REAL DEFAULT 0.0,
    file_size_bytes INTEGER DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (run_id) REFERENCES workflow_runs(run_id) ON DELETE CASCADE,
    FOREIGN KEY (content_id) REFERENCES contents(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS publish_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content_id INTEGER NOT NULL,
    platform TEXT NOT NULL,
    status TEXT NOT NULL,
    external_id TEXT,
    published_url TEXT,
    error_message TEXT,
    published_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (content_id) REFERENCES contents(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS philosophy_projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT,
    title_vi TEXT NOT NULL,
    title_en TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'philosophy',
    core_angle TEXT DEFAULT '',
    mood TEXT NOT NULL DEFAULT 'contemplative',
    hook_prefix TEXT DEFAULT 'Hôm nay chúng ta nói về...',
    hook_teasers_json TEXT DEFAULT '[]',
    hook_voice_line TEXT DEFAULT '',
    full_narration TEXT DEFAULT '',
    script_json TEXT DEFAULT '[]',
    social_caption TEXT DEFAULT '',
    style_bible TEXT DEFAULT '',
    storyboard_json TEXT DEFAULT '[]',
    audio_plan_json TEXT DEFAULT '{}',
    layout_preset TEXT NOT NULL DEFAULT 'fullscreen_9_16',
    subtitle_style TEXT NOT NULL DEFAULT 'yellow_highlight',
    tts_provider_used TEXT DEFAULT '',
    tts_voice_used TEXT DEFAULT '',
    voice_path TEXT DEFAULT '',
    word_timestamps_path TEXT DEFAULT '',
    ass_path TEXT DEFAULT '',
    video_path TEXT DEFAULT '',
    duration_sec REAL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    reviewer_note TEXT DEFAULT '',
    published_content_id INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_articles_raw_url ON articles_raw(source_url);
CREATE INDEX IF NOT EXISTS idx_contents_status ON contents(approval_status);
CREATE INDEX IF NOT EXISTS idx_workflow_runs_id ON workflow_runs(run_id);
CREATE INDEX IF NOT EXISTS idx_philosophy_status ON philosophy_projects(status);
"""


def init_db() -> Path:
    """Create all MVP tables if they do not exist and return the DB path."""
    with get_connection() as conn:
        conn.executescript(SCHEMA_SQL)
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(philosophy_projects)").fetchall()}
        if "tts_provider_used" not in cols:
            conn.execute("ALTER TABLE philosophy_projects ADD COLUMN tts_provider_used TEXT DEFAULT ''")
        if "tts_voice_used" not in cols:
            conn.execute("ALTER TABLE philosophy_projects ADD COLUMN tts_voice_used TEXT DEFAULT ''")
    return get_db_path()
