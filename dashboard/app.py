"""Review, produce and publish content through the CreatorOS FastAPI and n8n services."""

import html
import math
import os
import stat
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal
from uuid import uuid4

import pandas as pd
import requests
import streamlit as st

API_BASE = os.getenv("CREATOROS_API_URL", "http://127.0.0.1:8001")
N8N_BASE = os.getenv("CREATOROS_N8N_URL", "http://localhost:5678")
N8N_PUBLISH_WEBHOOK = os.getenv(
    "CREATOROS_N8N_PUBLISH_WEBHOOK",
    "http://localhost:5678/webhook/creatoros-publish",
)
N8N_PHILOSOPHY_WEBHOOK = os.getenv(
    "CREATOROS_N8N_PHILOSOPHY_WEBHOOK",
    "http://localhost:5678/webhook/creatoros-philosophy-start",
)
ROOT_DIR = Path(__file__).resolve().parents[1]
AUDIO_DIR = ROOT_DIR / "data" / "media" / "audio"

st.set_page_config(
    page_title="CreatorOS Studio",
    page_icon="🎬",
    layout="wide",
)

# ---------------------------------------------------------------------------
# Design system (Dark Creative Studio)
# ---------------------------------------------------------------------------
STUDIO_CSS = """
<style>

:root {
    --surface: #151c29;
    --line: #303a4d;
    --text: #f3f5fb;
    --muted: #a6b2c8;
    --primary: #779bf9;
    --radius: 10px;
}

.stApp, .stApp button, .stApp input, .stApp textarea {
    font-family: 'Segoe UI', system-ui, sans-serif;
}
.block-container {
    --studio-inset: .625rem;
    --rail-width: 4.625rem;
    padding: var(--studio-inset) .75rem;
    max-width: 1800px;
}
.block-container > [data-testid="stVerticalBlock"]:has(> .st-key-dashboard_tab) {
    display: grid;
    grid-template-columns: var(--rail-width) minmax(0, 1fr);
    grid-template-rows: 3rem max-content minmax(0, 1fr) auto;
    min-height: calc(100dvh - 2 * var(--studio-inset));
    gap: 0 .75rem;
    align-items: start;
}
.block-container > [data-testid="stVerticalBlock"]:has(> .st-key-dashboard_tab)::before {
    content: "";
    grid-area: 1 / 1 / -1 / 2;
    align-self: stretch;
    background: #131a27;
    border: 1px solid #263145;
    border-radius: var(--radius);
    pointer-events: none;
}
[data-testid="stLayoutWrapper"]:has(> .st-key-studio_css) { display: none; }
[data-testid="stLayoutWrapper"]:has(> .st-key-studio_brand) {
    grid-area: 1 / 1;
    place-self: center;
}
[data-testid="stLayoutWrapper"]:has(> .st-key-studio_tools) {
    grid-area: 4 / 1;
    justify-self: center;
    padding-bottom: .5rem;
}
.st-key-dashboard_tab, .st-key-dashboard_tab > div { display: contents; }
.st-key-dashboard_tab > div > [role="tablist"] {
    grid-area: 2 / 1;
    display: flex;
    flex-direction: column;
    align-items: stretch;
    gap: .2rem;
    padding: .25rem .35rem;
    min-width: 0;
    overflow: visible;
    border: 0;
}
.st-key-dashboard_tab > div > [role="tablist"] [role="tab"] {
    display: flex;
    flex-direction: column;
    justify-content: center;
    min-width: 0;
    min-height: 2.9rem;
    gap: .2rem;
    padding: .35rem .15rem;
    color: var(--muted);
    border-radius: .5rem;
    white-space: nowrap;
}
.st-key-dashboard_tab > div > [role="tablist"] [role="tab"] p { font-size: .68rem; }
.st-key-dashboard_tab > div > [role="tablist"] [role="tab"]:hover { background: #1c2637; }
.st-key-dashboard_tab > div > [role="tablist"] [role="tab"][aria-selected="true"] {
    color: #dce7ff;
    background: #223251;
    font-weight: 600;
}
.st-key-dashboard_tab > div > [role="tablist"] [role="tab"]::before {
    font-family: "Material Symbols Rounded";
    font-size: 1.15rem;
    line-height: 1;
    font-feature-settings: "liga";
}
.st-key-dashboard_tab > div > [role="tablist"] [role="tab"]:nth-child(1)::before { content: "fact_check" / ""; }
.st-key-dashboard_tab > div > [role="tablist"] [role="tab"]:nth-child(2)::before { content: "graphic_eq" / ""; }
.st-key-dashboard_tab > div > [role="tablist"] [role="tab"]:nth-child(3)::before { content: "movie" / ""; }
.st-key-dashboard_tab > div > [role="tablist"] [role="tab"]:nth-child(4)::before { content: "history" / ""; }
.st-key-dashboard_tab > div > [data-testid="stTabPanel"] {
    grid-area: 1 / 2 / -1 / -1;
    min-width: 0;
    padding-top: 0;
}
.studio-mark {
    display: grid;
    place-items: center;
    width: 2rem;
    height: 2rem;
    margin-inline: auto;
    border-radius: .55rem;
    background: #263858;
    color: #dce7ff;
    font-weight: 750;
    font-size: 1rem;
}
.st-key-studio_tools { flex-direction: column; align-items: center; }
.st-key-studio_tools button {
    position: relative;
    min-width: 1.9rem;
    min-height: 1.9rem;
    padding: .2rem;
    border: 0;
    border-radius: .45rem;
    color: var(--muted);
}
.st-key-studio_tools button:hover { background: #1c2637; color: var(--text); }
.st-key-studio_tools button p {
    position: absolute;
    width: 1px;
    height: 1px;
    clip-path: inset(50%);
    overflow: hidden;
    white-space: nowrap;
}
.stApp h1 { font-size: clamp(1.55rem, 2.6vw, 2.25rem); letter-spacing: -.035em; }
.stApp h3 { font-size: 1.15rem; letter-spacing: -.015em; }
.stTabs [data-baseweb="tab-list"] { gap: .35rem; border-bottom: 1px solid var(--line); }
.stTabs [data-baseweb="tab"] { padding-inline: .85rem; color: var(--muted); }
.stTabs [aria-selected="true"] { color: var(--text); font-weight: 600; }
.stTabs [data-baseweb="tab-highlight"] { background: var(--primary); }
.desk-heading {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: .5rem;
    padding-bottom: .55rem;
    border-bottom: 1px solid var(--line);
    color: var(--text);
}
.desk-heading strong { font-size: .9rem; }
.desk-heading span { font-size: .76rem; color: var(--muted); white-space: nowrap; }
.desk-heading .desk-warning { color: #fbbf24; }
.desk-item-title {
    color: var(--text);
    font-size: 1.02rem;
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.st-key-desk_queue, .st-key-desk_monitor, .st-key-desk_inspector {
    background: var(--surface);
    border-radius: var(--radius);
    min-width: 0;
}
.st-key-desk_queue_body button {
    justify-content: flex-start;
    text-align: left;
    min-height: 2.25rem;
    padding: .35rem .55rem;
}
.st-key-desk_queue_body button p {
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
}
.st-key-desk_queue_body button p + p { color: var(--muted); font-size: .75rem; }
.st-key-phil_queue_header { border-bottom: 1px solid var(--line); padding-bottom: .4rem; }
.st-key-phil_queue_header button { padding-inline: .45rem; }
.st-key-phil_scene_strip {
    overflow-x: auto;
    scrollbar-width: thin;
    overscroll-behavior-x: contain;
    padding-bottom: .15rem;
}
.st-key-phil_scene_strip > [data-testid="stLayoutWrapper"] { flex: none; }
.st-key-phil_scene_strip img {
    width: 4.25rem;
    height: 2.5rem;
    object-fit: cover;
    border-radius: .35rem;
}
.st-key-phil_scene_strip button { min-height: 1.8rem; padding: .12rem .25rem; }
.st-key-phil_scene_strip button p { font-size: .72rem; white-space: nowrap; }
.scene-tile-empty {
    display: grid;
    place-items: center;
    height: 2.5rem;
    border-radius: .35rem;
    background: #202a3a;
    color: var(--muted);
    font-size: .7rem;
}
[data-testid="stLayoutWrapper"]:has(> .st-key-phil_mobile_nav),
.st-key-phil_mobile_nav [data-testid="stElementContainer"]:has([data-phil-pane]) { display: none; }
.st-key-desk_monitor_body [data-testid="stMarkdownContainer"] > p { line-height: 1.65; }
.st-key-desk_video {
    background: #080c13;
    border: 1px solid var(--line);
    border-radius: var(--radius);
    overflow: hidden;
}
.st-key-desk_video video { display: block; width: 100%; max-height: min(50dvh, 480px); object-fit: contain; }
.desk-video-empty {
    display: grid;
    place-items: center;
    min-height: clamp(10rem, 30dvh, 22rem);
    padding: 1rem;
    color: var(--muted);
    text-align: center;
}
:is(.st-key-desk_actions, .st-key-desk_monitor_actions) { border-top: 1px solid var(--line); padding-top: .65rem; }
.section-title { font-weight: 600; color: var(--text); }
.muted { color: var(--muted); font-size: .83rem; }

@media (min-width: 1050px) and (min-height: 550px) {
    .block-container:has(.st-key-desk_queue) {
        --desk-height: calc(100dvh - 2 * var(--studio-inset));
    }
    .block-container [data-testid="stLayoutWrapper"]:has(> :is(.st-key-desk_queue, .st-key-desk_monitor, .st-key-desk_inspector)) {
        height: var(--desk-height);
        flex: none;
    }
    :is(.st-key-desk_queue, .st-key-desk_monitor, .st-key-desk_inspector) >
        [data-testid="stLayoutWrapper"]:has(> :is(.st-key-desk_queue_body, .st-key-desk_monitor_body, .st-key-desk_inspector_body)) {
        flex: 1 1 0;
        min-height: 0;
    }
    :is(.st-key-desk_monitor, .st-key-desk_inspector) > [data-testid="stTabs"],
    :is(.st-key-desk_monitor, .st-key-desk_inspector) > [data-testid="stTabs"] > div,
    [data-testid="stTabPanel"]:not([hidden]):has(:is(.st-key-desk_monitor_body, .st-key-desk_inspector_tab_body)),
    [data-testid="stTabPanel"]:has(:is(.st-key-desk_monitor_body, .st-key-desk_inspector_tab_body)) > [data-testid="stVerticalBlock"],
    [data-testid="stTabPanel"] [data-testid="stLayoutWrapper"]:has(> :is(.st-key-desk_monitor_body, .st-key-desk_inspector_tab_body)) {
        display: flex;
        flex-direction: column;
        flex: 1 1 0;
        min-height: 0;
    }
    :is(.st-key-desk_queue_body, .st-key-desk_monitor_body, .st-key-desk_inspector_body, .st-key-desk_inspector_tab_body) {
        height: 100%;
        min-height: 0;
        overflow-y: auto;
        overscroll-behavior-y: contain;
        scrollbar-gutter: stable;
        scrollbar-width: thin;
        padding-right: .25rem;
    }
}

@media (max-width: 899px) {
    .block-container > [data-testid="stVerticalBlock"]:has(> .st-key-dashboard_tab) {
        grid-template-columns: max-content minmax(0, 1fr) max-content;
        grid-template-rows: 2.75rem auto;
        gap: .45rem .35rem;
        align-items: center;
    }
    .block-container > [data-testid="stVerticalBlock"]:has(> .st-key-dashboard_tab)::before { content: none; }
    [data-testid="stLayoutWrapper"]:has(> .st-key-studio_tools) { grid-area: 1 / 3; padding-bottom: 0; }
    .st-key-studio_tools { flex-direction: row; }
    .st-key-dashboard_tab > div > [role="tablist"] {
        grid-area: 1 / 2;
        flex-direction: row;
        gap: .15rem;
        padding: 0;
        overflow-x: auto;
        scrollbar-width: none;
    }
    .st-key-dashboard_tab > div > [role="tablist"] [role="tab"] { min-height: 2.65rem; padding-inline: .35rem; }
    .st-key-dashboard_tab > div > [data-testid="stTabPanel"] { grid-area: 2 / 1 / 3 / -1; align-self: start; }
    .st-key-desk_queue_body { max-height: 11rem; overflow-y: auto; }
    [data-testid="stLayoutWrapper"]:has(> .st-key-phil_mobile_nav) {
        display: flex;
        position: sticky;
        top: 0;
        z-index: 5;
        background: #101521;
        padding-block: .3rem;
    }
    .st-key-phil_workbench [data-testid="stColumn"]:has(> [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] > :is(.st-key-desk_queue, .st-key-desk_monitor, .st-key-desk_inspector)) {
        flex-basis: 100%;
    }
    .block-container:has([data-phil-pane="projects"]) .st-key-phil_workbench [data-testid="stColumn"]:has(> [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] > :is(.st-key-desk_monitor, .st-key-desk_inspector)),
    .block-container:has([data-phil-pane="preview"]) .st-key-phil_workbench [data-testid="stColumn"]:has(> [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] > :is(.st-key-desk_queue, .st-key-desk_inspector)),
    .block-container:has([data-phil-pane="settings"]) .st-key-phil_workbench [data-testid="stColumn"]:has(> [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] > :is(.st-key-desk_queue, .st-key-desk_monitor)) {
        display: none;
    }
}
@media (max-width: 370px) {
    .st-key-dashboard_tab > div > [role="tablist"] [role="tab"] p {
        position: absolute;
        clip-path: inset(50%);
        width: 1px;
        height: 1px;
        overflow: hidden;
    }
    .st-key-dashboard_tab > div > [role="tablist"] [role="tab"] { min-width: 2.15rem; }
}

/* Status pill / Mood badge / Provider badge */
.status-pill, .mood-badge, .prov-badge {
    display:inline-block; padding: 2px 10px; border-radius:999px; font-size:0.72rem; font-weight:600;
    margin: 0 6px 4px 0; border:1px solid transparent; white-space:nowrap;
}
.pill-draft { background: rgba(148,163,184,0.14); color:#CBD5E1; border-color: rgba(148,163,184,0.28); }
.pill-rendering { background: rgba(59,130,246,0.15); color:#93C5FD; border-color: rgba(59,130,246,0.35); }
.pill-pending_review, .pill-pending { background: rgba(251,146,60,0.15); color:#FDBA74; border-color: rgba(251,146,60,0.35); }
.pill-approved { background: rgba(20,184,166,0.15); color:#5EEAD4; border-color: rgba(20,184,166,0.35); }
.pill-published { background: rgba(167,139,250,0.17); color:#C4B5FD; border-color: rgba(167,139,250,0.38); }
.pill-rejected { background: rgba(244,63,94,0.15); color:#FDA4AF; border-color: rgba(244,63,94,0.35); }
.pill-fail { background: rgba(244,63,94,0.15); color:#FDA4AF; border-color: rgba(244,63,94,0.35); }
.mood-badge { background: rgba(255,255,255,0.05); color:#E2E8F0; border-color: var(--line); }
.mood-melancholic { color:#93C5FD; } .mood-contemplative { color:#C4B5FD; }
.mood-hopeful { color:#FCD34D; } .mood-stoic { color:#CBD5E1; }
.prov-badge { background: rgba(124,92,255,0.12); color:#C4B5FD; border-color: rgba(124,92,255,0.3); }
.prov-pollinations { background: rgba(236,72,153,0.12); color:#F9A8D4; border-color: rgba(236,72,153,0.3); }
.prov-imagen { background: rgba(59,130,246,0.12); color:#93C5FD; border-color: rgba(59,130,246,0.3); }
.prov-pixabay { background: rgba(34,197,94,0.12); color:#86EFAC; border-color: rgba(34,197,94,0.3); }
.prov-pexels { background: rgba(20,184,166,0.12); color:#5EEAD4; border-color: rgba(20,184,166,0.3); }
.prov-elevenlabs { background: rgba(250,204,21,0.12); color:#FDE047; border-color: rgba(250,204,21,0.3); }


/* Act cards */
.act-card { border-left: 3px solid var(--primary); padding: 2px 0 2px 12px; margin: 6px 0; }
.act-title { font-weight:600; font-size:0.85rem; color: var(--text); margin-bottom:2px; }
.act-text { font-size:0.84rem; color:#CBD5E1; line-height:1.5; }
.thumb-cap { font-size:0.72rem; color: var(--muted); margin: 2px 0 6px 0; }
</style>
"""
with st.container(key="studio_css"):
    st.markdown(STUDIO_CSS, unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# API helpers (unchanged behaviour)
# ---------------------------------------------------------------------------
def api_get(path: str, params: dict | None = None, timeout: int = 10) -> dict:
    try:
        r = requests.get(f"{API_BASE}{path}", params=params, timeout=timeout)
        return r.json()
    except Exception as exc:
        return {"status": "error", "error": str(exc), "data": {}}


def api_post(path: str, payload: dict, timeout: int = 30) -> dict:
    try:
        r = requests.post(f"{API_BASE}{path}", json=payload, timeout=timeout)
        return r.json()
    except Exception as exc:
        return {"status": "error", "error": str(exc), "data": {}}


def trigger_publish(content_id: int, platform: str) -> tuple[bool, str]:
    """Try n8n WF-06 Webhook first; fallback to direct FastAPI publish endpoints."""
    try:
        resp = requests.post(
            N8N_PUBLISH_WEBHOOK,
            json={"content_id": content_id, "platform": platform},
            timeout=25,
        )
        if resp.status_code in (200, 201):
            return True, f"Đã xuất bản qua n8n WF-06 ({platform})"
    except requests.RequestException:
        pass

    if platform == "telegram":
        res = api_post("/tools/publish/telegram", {"content_id": content_id}, timeout=60)
    elif platform == "discord":
        res = api_post("/tools/publish/discord", {"content_id": content_id}, timeout=60)
    else:
        res = api_post("/tools/publish/export", {"content_id": content_id, "platform": platform}, timeout=20)

    if res.get("status") == "success":
        detail = res["data"].get("package_path") or res["data"].get("message_id") or "OK"
        return True, f"Đã xuất bản ({platform}): {detail}"
    if res.get("status") == "partial":
        return True, f"Đã xuất bản trước đó: {res['data'].get('published_url')}"
    return False, res.get("error") or "Lỗi xuất bản"


def check_n8n() -> bool:
    try:
        return requests.get(f"{N8N_BASE}/healthz", timeout=2).status_code == 200
    except requests.RequestException:
        return False


@st.cache_data(ttl=30, show_spinner=False)
def service_health() -> tuple[dict, bool]:
    return api_get("/health", timeout=4), check_n8n()


# ---------------------------------------------------------------------------
# HTML component helpers
# ---------------------------------------------------------------------------
def _e(value) -> str:
    return html.escape(str(value if value is not None else ""))


def status_pill_html(status: str) -> str:
    key = (status or "DRAFT").strip().lower()
    return f'<span class="status-pill pill-{_e(key)}">{_e(STATUS_LABELS.get(key.upper(), status))}</span>'


PROVIDER_LABELS = {
    "flux_pollinations": ("Pollinations", "pollinations"),
    "pollinations_audio": ("Pollinations Audio", "pollinations"),
    "gemini_imagen": ("Imagen", "imagen"),
    "gemini_tts": ("Gemini TTS", "imagen"),
    "pixabay": ("Pixabay", "pixabay"),
    "pexels": ("Pexels", "pexels"),
    "elevenlabs": ("ElevenLabs", "elevenlabs"),
    "edge_tts": ("Edge TTS", ""),
    "local_cinematic_art": ("Local Art", ""),
    "fallback_real_pool": ("Real Pool", ""),
}


def provider_badge_html(provider: str) -> str:
    label, cls = PROVIDER_LABELS.get(provider or "", ((provider or "pending"), ""))
    return f'<span class="prov-badge prov-{cls}">{_e(label)}</span>'


def flash_now() -> None:
    """Render and clear a one-shot message stored before st.rerun()."""
    flash = st.session_state.pop("phil_flash", None)
    if flash and flash[0] in ("success", "info", "warning", "error"):
        st.toast(flash[1])


def set_flash(kind: str, message: str) -> None:
    st.session_state["phil_flash"] = (kind, message)


def current_voice_cfg() -> tuple[str, str, float]:
    prov = st.session_state.get("phil_top_tts_prov", "auto")
    return (
        prov,
        st.session_state.get(f"phil_top_vid_{prov}", "") or "",
        float(st.session_state.get("phil_speech_speed", 1.05)),
    )


@dataclass(frozen=True)
class ProjectCreationResult:
    state: Literal["complete", "error"]
    label: str
    detail: str
    project_id: int | None = None


PHILOSOPHY_STAGES = (
    "WF-P01 · Tìm chủ đề",
    "WF-P02 · Viết kịch bản",
    "WF-P03 · Giọng đọc và đồng bộ lời thoại",
    "WF-P04 · Tạo hình ảnh và storyboard",
    "WF-P05 · Render video",
)


def completed_philosophy_stages(project: dict) -> int:
    if project.get("video_path") and project.get("status") in ("PENDING_REVIEW", "APPROVED", "PUBLISHED", "REJECTED"):
        return len(PHILOSOPHY_STAGES)
    if project.get("storyboard") or project.get("status") == "RENDERING":
        return 4
    if project.get("audio_plan"):
        return 3
    if project.get("full_narration"):
        return 2
    return 1 if project.get("project_id") else 0


def load_creation_checkpoint(run_id: str, previous: dict) -> dict:
    if project_id := previous.get("project_id"):
        result = api_get(f"/tools/philosophy/projects/{project_id}", timeout=3)
        candidates = [result.get("data") or {}] if result.get("status") == "success" else []
    else:
        result = api_get("/tools/philosophy/projects", params={"run_id": run_id, "limit": 100}, timeout=3)
        candidates = (result.get("data") or {}).get("projects") or []
    for project in candidates:
        if project.get("run_id") == run_id and completed_philosophy_stages(project) >= completed_philosophy_stages(previous):
            return project
    return previous


def show_philosophy_stages(status, completed: int, running: bool) -> None:
    status.progress(completed / len(PHILOSOPHY_STAGES), text=f"{completed}/{len(PHILOSOPHY_STAGES)} công đoạn đã ghi nhận")
    for index, stage in enumerate(PHILOSOPHY_STAGES):
        if index < completed:
            status.markdown(f"✓ {stage}")
        elif index == completed and running:
            status.markdown(f"**→ {stage}**")
        else:
            status.markdown(f"· {stage}")


def philosophy_stage_label(completed: int) -> str:
    if completed < len(PHILOSOPHY_STAGES):
        return PHILOSOPHY_STAGES[completed]
    return "Đã render · n8n đang hoàn tất"


def save_philosophy_draft(payload: dict, reason: str) -> ProjectCreationResult:
    result = api_post(
        "/tools/philosophy/topics",
        {
            "title_vi": payload["seed_topic"] or "Thuyết Cuộc Gặp Cuối Cùng",
            "title_en": "Philosophy Reflection",
            "layout_preset": payload["layout_preset"],
            "subtitle_style": payload["subtitle_style"],
        },
    )
    project_id = (result.get("data") or {}).get("project_id")
    if result.get("status") == "success" and project_id:
        return ProjectCreationResult(
            "complete", f"Đã lưu bản nháp #{project_id}",
            f"{reason} Studio đã lưu bản nháp. Quy trình sản xuất tự động chưa chạy.", project_id,
        )
    return ProjectCreationResult("error", "Chưa tạo được dự án", result.get("error") or "Không thể lưu bản nháp.")


def run_philosophy_creation(payload: dict) -> ProjectCreationResult:
    uncertain = ProjectCreationResult(
        "error", "Chưa xác nhận được kết quả",
        "n8n có thể vẫn đang xử lý. Kiểm tra lịch sử chạy hoặc làm mới danh sách trước khi gửi lại.",
    )
    try:
        response = requests.post(N8N_PHILOSOPHY_WEBHOOK, json=payload, timeout=(4, 600))
    except requests.ConnectTimeout:
        return save_philosophy_draft(payload, "Không kết nối được với webhook n8n.")
    except requests.RequestException:
        return uncertain

    if response.status_code in (404, 405):
        return save_philosophy_draft(payload, "Webhook tạo dự án chưa khả dụng.")
    if response.status_code >= 500:
        return uncertain
    if not response.ok:
        return ProjectCreationResult("error", "n8n từ chối yêu cầu", f"Webhook trả mã HTTP {response.status_code}.")

    try:
        body = response.json()
    except ValueError:
        body = {}
    if isinstance(body, list):
        body = body[0] if body else {}
    body = body if isinstance(body, dict) else {}
    if body.get("status") in ("error", "failed"):
        return ProjectCreationResult("error", "Quy trình tạo dự án gặp lỗi", str(body.get("error") or "Xem lần chạy trong n8n."))

    data = body.get("data") if isinstance(body.get("data"), dict) else body
    project_id = data.get("project_id")
    if isinstance(project_id, int) and project_id > 0:
        if data.get("status") == "PENDING_REVIEW":
            return ProjectCreationResult("complete", f"Dự án #{project_id} chờ duyệt", "Đã có bản dựng để kiểm duyệt.", project_id)
        return ProjectCreationResult("complete", f"Đã tạo dự án #{project_id}", "Mở dự án để xem trạng thái mới nhất.", project_id)
    return ProjectCreationResult(
        "complete", "n8n đã nhận yêu cầu",
        "Webhook chưa trả mã dự án. Theo dõi lần chạy trên n8n hoặc làm mới danh sách khi dự án xuất hiện.",
    )


@st.cache_resource
def project_creation_executor() -> ThreadPoolExecutor:
    return ThreadPoolExecutor(max_workers=4, thread_name_prefix="creatoros-project")


@st.fragment(run_every=2.0)
def watch_philosophy_creation() -> None:
    job = st.session_state.get("phil_creation_job")
    if job is None:
        return
    run_id = st.session_state.get("phil_creation_run_id")
    checkpoint = st.session_state.get("phil_creation_checkpoint", {})
    status = None
    if not job.done():
        label = philosophy_stage_label(completed_philosophy_stages(checkpoint)) if run_id else "Đang tạo dự án…"
        status = st.status(label, state="running", expanded=False)
    if run_id:
        checkpoint = load_creation_checkpoint(run_id, checkpoint)
    st.session_state["phil_creation_checkpoint"] = checkpoint
    completed = completed_philosophy_stages(checkpoint)
    if status is not None and not job.done():
        if run_id:
            status.update(label=philosophy_stage_label(completed))
        if completed == 0:
            status.caption("Đang chờ WF-P01 lưu chủ đề và mã dự án.")
        show_philosophy_stages(status, completed, running=True)
        return

    try:
        result = job.result()
    except Exception:
        result = ProjectCreationResult(
            "error", "Chưa xác nhận được kết quả", "Kiểm tra lịch sử chạy n8n trước khi gửi lại.",
        )
    if project_id := checkpoint.get("project_id"):
        result = replace(result, project_id=project_id)
        if completed == len(PHILOSOPHY_STAGES):
            if result.state == "complete":
                result = ProjectCreationResult("complete", f"Dự án #{project_id} đã render", "Đã có bản dựng để kiểm duyệt.", project_id)
            else:
                result = replace(result, detail=f"Đã có bản dựng. {result.detail}")
    st.session_state["phil_creation_result"] = result
    del st.session_state["phil_creation_job"]
    st.rerun()


REVIEW_TAB = "Kiểm duyệt"
PODCAST_TAB = "Podcast"
PHILOSOPHY_TAB = "Video ngắn"
LOGS_TAB = "Lịch sử"
PHIL_SCRIPT = "Kịch bản"
PHIL_VISUALS = "Hình ảnh"
PHIL_VOICE = "Giọng đọc"

STATUS_LABELS = {
    "ALL": "Tất cả",
    "DRAFT": "Bản nháp",
    "RENDERING": "Đang render",
    "PENDING_REVIEW": "Chờ duyệt",
    "APPROVED": "Đã duyệt",
    "PUBLISHED": "Đã xuất bản",
    "REJECTED": "Yêu cầu sửa",
}

PLATFORM_LABELS = {
    "telegram": "Telegram",
    "discord": "Discord",
    "facebook": "Gói Facebook",
    "youtube_shorts": "Gói YouTube Shorts",
    "tiktok": "Gói TikTok",
    "social_package": "Gói đa kênh",
}

TAB_INPUT_PREFIXES = {
    REVIEW_TAB: ("title_", "sum_", "post_", "tags_", "note_", "plat_", "review_filter", "review_search"),
    PODCAST_TAB: ("podcast_input_",),
    PHILOSOPHY_TAB: (
        "phil_seed_topic", "phil_new_", "phil_top_", "phil_speech_speed", "phil_prev_mood",
        "p_vi_", "p_en_", "p_nar_", "p_cap_", "p_vmode_", "p_lay_", "p_sub_", "phil_plat_",
        "phil_filter", "phil_search", "phil_mobile_pane",
    ),
}

active_tab = st.session_state.get("dashboard_tab", REVIEW_TAB)
hidden_prefixes = [prefix for tab_name, prefixes in TAB_INPUT_PREFIXES.items() if tab_name != active_tab for prefix in prefixes]
if active_tab == PHILOSOPHY_TAB:
    active_panel = st.session_state.get("phil_details", PHIL_SCRIPT)
    if active_panel != PHIL_SCRIPT:
        hidden_prefixes.extend(("p_vi_", "p_en_", "p_nar_", "p_cap_"))
    if active_panel != PHIL_VISUALS:
        hidden_prefixes.extend(("p_vmode_", "p_lay_", "p_sub_"))
    if active_panel != PHIL_VOICE:
        hidden_prefixes.extend(("phil_top_", "phil_speech_speed", "phil_prev_mood"))

# Streamlit cleans up widgets from hidden panels after each run.
for state_key in st.session_state:
    if state_key.startswith(tuple(hidden_prefixes)):
        st.session_state[state_key] = st.session_state[state_key]


# --- WORKSPACE NAVIGATION ----------------------------------------------------
with st.container(key="studio_brand"):
    st.markdown(
        '<div class="studio-mark" role="img" aria-label="CreatorOS Studio" title="CreatorOS Studio">C</div>',
        unsafe_allow_html=True,
    )
with st.container(key="studio_tools", horizontal=True, vertical_alignment="center", gap="xsmall", wrap=False):
    st.button("Làm mới", icon=":material/refresh:", help="Làm mới Studio", on_click=service_health.clear)
    system = st.popover("Hệ thống", icon=":material/settings:", help="Hệ thống và kết nối", on_change="rerun", key="system_panel")
    if system.open:
        with system:
            health, n8n_ok = service_health()
            hdata = health.get("data") or {}
            fastapi_ok = health.get("status") in ("success", "partial")
            st.write(f"FastAPI {'🟢' if fastapi_ok else '🔴'} · n8n {'🟢' if n8n_ok else '🔴'}")
            if fastapi_ok:
                st.caption(
                    f"SQLite {'✅' if hdata.get('sqlite_ok') else '❌'} · FFmpeg {'✅' if hdata.get('ffmpeg_path') else '❌'}"
                    f" · Ollama {'✅' if hdata.get('ollama_ok') else '⚪'}"
                )
            st.markdown("[n8n Workflows](http://localhost:5678) · [FastAPI Docs](http://localhost:8001/docs) · [DB Stats](http://localhost:8001/tools/db/stats)")

tab_review, tab_podcast, tab_phil, tab_logs = st.tabs(
    [REVIEW_TAB, PODCAST_TAB, PHILOSOPHY_TAB, LOGS_TAB],
    key="dashboard_tab",
    on_change="rerun",
)


def desk_heading(name: str, detail: str = "", *, warning: bool = False) -> None:
    detail_class = ' class="desk-warning"' if warning else ""
    st.markdown(
        f'<div class="desk-heading"><strong>{_e(name)}</strong><span{detail_class}>{_e(detail)}</span></div>',
        unsafe_allow_html=True,
    )


def review_media(media: dict) -> None:
    video = Path((media.get("video") or {}).get("file_path") or "")
    audio = Path((media.get("audio") or {}).get("file_path") or "")
    subtitle = Path((media.get("subtitle") or {}).get("file_path") or "")
    with st.container(key="desk_video"):
        if video.is_file():
            st.video(str(video))
        else:
            st.markdown(
                '<div class="desk-video-empty">Chưa có bản dựng video</div>',
                unsafe_allow_html=True,
            )
    if audio.is_file():
        st.audio(str(audio))
    if subtitle.is_file():
        with st.expander("Phụ đề"):
            st.code(subtitle.read_text(encoding="utf-8")[:1500], language="text")


def review_script(item: dict) -> None:
    cid = item["content_id"]
    scenes = [scene for scene in item.get("video_script") or [] if isinstance(scene, dict)]
    if scenes:
        total = sum(float(scene.get("duration_sec") or 0) for scene in scenes)
        st.caption(f"{len(scenes)} cảnh · {total:g} giây dự kiến")
        index = st.segmented_control(
            "Chọn cảnh", list(range(len(scenes))),
            format_func=lambda idx: str(scenes[idx].get("scene_no", idx + 1)),
            default=0, key=f"review_scene_{cid}", label_visibility="collapsed",
        )
        scene = scenes[index if index is not None else 0]
        st.subheader(f"Cảnh {scene.get('scene_no') or (index or 0) + 1}")
        st.caption(f"{scene.get('duration_sec', 0)} giây")
        st.write(scene.get("narration") or "Chưa có lời đọc.")
        if visual := scene.get("visual_suggestion"):
            st.caption("Gợi ý hình ảnh")
            st.write(visual)
        narration = "\n\n".join(scene["narration"] for scene in scenes if scene.get("narration"))
        if narration:
            with st.expander("Toàn văn lời đọc"):
                st.text_area("Lời đọc", value=narration, height=140, key=f"full_nar_{cid}")
    else:
        st.caption("Chưa có kịch bản video.")
    with st.expander("Kịch bản podcast"):
        st.write(item.get("podcast_segment") or "Chưa có đoạn dẫn podcast.")


# --- KIỂM DUYỆT -------------------------------------------------------------
if tab_review.open:
    with tab_review:
        feedback = st.session_state.pop("review_feedback", None)
        if feedback:
            st.toast(feedback, icon=":material/check_circle:")

        browser, monitor, inspector = st.columns([1.02, 2.2, 1.48], gap="small")
        with browser, st.container(key="desk_queue", border=True, gap="small"):
            desk_heading("Hàng chờ")
            review_statuses = ["PENDING_REVIEW", "APPROVED", "PUBLISHED", "REJECTED", "ALL"]
            status_filter = st.selectbox(
                "Trạng thái", review_statuses,
                index=review_statuses.index(st.session_state.get("review_filter", "PENDING_REVIEW")),
                format_func=STATUS_LABELS.__getitem__, key="review_filter", label_visibility="collapsed",
            )
            search_query = st.text_input(
                "Tìm bài", value=st.session_state.get("review_search", ""), placeholder="Tìm bài",
                key="review_search", label_visibility="collapsed", icon=":material/search:",
            ).strip().casefold()
            params = {"limit": 100}
            if status_filter != "ALL":
                params["status"] = status_filter
            queue_res = api_get("/tools/db/review-queue", params=params)
            items = (queue_res.get("data") or {}).get("items") or []
            if search_query:
                items = [
                    item for item in items
                    if any(search_query in (item.get(field) or "").casefold() for field in ("title", "summary", "hashtags"))
                ]

            item_ids = [row["content_id"] for row in items]
            selected_id = st.session_state.get("selected_content_id")
            current_index = item_ids.index(selected_id) if selected_id in item_ids else 0
            page_size = 8
            page_start = current_index // page_size * page_size
            with st.container(key="desk_queue_body", gap="xsmall"):
                if queue_res.get("status") != "success":
                    st.error("Không tải được hàng chờ.")
                elif not items:
                    st.caption("Không có bài phù hợp.")
                for index, row in enumerate(items[page_start:page_start + page_size], page_start):
                    row_id = row["content_id"]
                    if st.button(
                        row.get("title") or f"Bài #{row_id}",
                        icon=":material/chevron_right:" if index == current_index else None,
                        key=f"select_btn_{row_id}",
                        type="secondary" if index == current_index else "tertiary",
                        width="stretch", help=STATUS_LABELS.get(row["approval_status"]),
                    ):
                        st.session_state["selected_content_id"] = row_id
                        st.rerun()

            if items:
                st.caption(f"{page_start + 1}–{min(page_start + page_size, len(items))} / {len(items)} bài")
                before, after = st.columns(2)
                if before.button("Trang trước", disabled=page_start == 0, width="stretch", key="review_previous_page"):
                    st.session_state["selected_content_id"] = item_ids[page_start - page_size]
                    st.rerun()
                if after.button("Trang sau", disabled=page_start + page_size >= len(items), width="stretch", key="review_next_page"):
                    st.session_state["selected_content_id"] = item_ids[page_start + page_size]
                    st.rerun()

        if items:
            item = items[current_index]
            cid = item["content_id"]
            status = item["approval_status"]
            media = item.get("media") or {}
            st.session_state["selected_content_id"] = cid
            draft = {
                field: st.session_state.get(f"{key}_{cid}", item.get(field) or "")
                for field, key in (
                    ("title", "title"), ("summary", "sum"), ("article_post", "post"),
                    ("hashtags", "tags"), ("reviewer_note", "note"),
                )
            }
            with monitor, st.container(key="desk_monitor", border=True, gap="small"):
                desk_heading("Xem trước", f"Bài #{cid}")
                title = draft["title"] or "Bài viết chưa có tiêu đề"
                st.markdown(
                    f'<div class="desk-item-title" title="{_e(title)}">{_e(title)}</div>',
                    unsafe_allow_html=True,
                )
                article, assets, scripts = st.tabs(
                    ["Bài viết", "Video", "Kịch bản"], key="review_details", on_change="rerun",
                )
                if article.open:
                    with article, st.container(key="desk_monitor_body"):
                        if draft["summary"]:
                            st.markdown(f"**Tóm tắt**\n\n{draft['summary']}")
                        if draft["article_post"]:
                            st.markdown(draft["article_post"])
                        else:
                            st.caption("Bài viết chưa có nội dung.")
                        with st.expander("Nguồn và thông tin bài"):
                            citations = item.get("citations") or []
                            if citations:
                                st.markdown(" · ".join(f"[Nguồn {index}]({url})" for index, url in enumerate(citations, 1)))
                            else:
                                st.caption("Chưa có nguồn đính kèm.")
                            st.caption(f"Tạo lúc {item.get('created_at') or '—'} · Run {item.get('run_id') or '—'}")
                if assets.open:
                    with assets, st.container(key="desk_monitor_body"):
                        review_media(media)
                if scripts.open:
                    with scripts, st.container(key="desk_monitor_body"):
                        review_script(item)

                monitor_actions = st.container(
                    key="desk_monitor_actions", horizontal=True, horizontal_alignment="right", gap="xsmall",
                )
                with monitor_actions:
                    can_publish = status in ("APPROVED", "PUBLISHED")
                    approve_clicked = st.button(
                        "Lưu & duyệt lại" if can_publish else "Lưu & duyệt",
                        icon=":material/check:", key=f"app_{cid}", type="secondary" if can_publish else "primary",
                    )
                    publish_clicked = False
                    if can_publish:
                        with st.popover("Xuất bản", icon=":material/send:", type="primary"):
                            platform_choice = st.selectbox(
                                "Kênh xuất bản", list(PLATFORM_LABELS),
                                format_func=PLATFORM_LABELS.__getitem__, key=f"plat_{cid}",
                            )
                            publish_clicked = st.button("Xác nhận xuất bản", key=f"pub_{cid}", type="primary", width="stretch")

            with inspector, st.container(key="desk_inspector", border=True, gap="small"):
                desk_heading("Chỉnh sửa bài viết")
                st.markdown(status_pill_html(status), unsafe_allow_html=True)
                with st.container(key="desk_inspector_body", gap="small"):
                    st.text_input("Tiêu đề", value=draft["title"], key=f"title_{cid}")
                    st.text_area("Bài viết", value=draft["article_post"], height=200, key=f"post_{cid}")
                    with st.expander("Caption, hashtag và ghi chú"):
                        st.text_area("Tóm tắt / Caption", value=draft["summary"], height=90, key=f"sum_{cid}")
                        st.text_input("Hashtag", value=draft["hashtags"], key=f"tags_{cid}")
                        st.text_input("Ghi chú kiểm duyệt", value=draft["reviewer_note"], key=f"note_{cid}")
                    if qa_message := st.session_state.get(f"qa_msg_{cid}"):
                        st.info(qa_message)

                with st.container(key="desk_actions"):
                    with st.popover("Tác vụ", icon=":material/more_horiz:", width="stretch"):
                        if st.button("Kiểm tra chất lượng", key=f"qa_{cid}", width="stretch"):
                            qa_c = api_post("/tools/qa/verify-content", {"content_id": cid})
                            qa_m = api_post("/tools/qa/inspect-media", {"content_id": cid})
                            c_data = qa_c.get("data") or {}
                            m_data = qa_m.get("data") or {}
                            if qa_c.get("status") == "error" or qa_m.get("status") == "error":
                                qa_message = qa_c.get("error") or qa_m.get("error") or "Không thể kiểm tra chất lượng."
                            else:
                                qa_message = (
                                    f"Nội dung {'đạt' if c_data.get('passed') else 'cần xem lại'}"
                                    f" · Media {'đạt' if m_data.get('all_ok') else 'thiếu hoặc lỗi'}"
                                )
                                if c_data.get("issues"):
                                    qa_message += " · " + ", ".join(c_data["issues"])
                            st.session_state[f"qa_msg_{cid}"] = qa_message
                            st.rerun()
                        reject_clicked = st.button("Yêu cầu chỉnh sửa", key=f"rej_{cid}", width="stretch")

            with monitor_actions:
                if approve_clicked or reject_clicked:
                    payload = {"approval_status": "APPROVED", **draft}
                    if reject_clicked:
                        payload = {"approval_status": "REJECTED", "reviewer_note": draft["reviewer_note"] or "Cần chỉnh sửa lại"}
                    result = api_post(f"/tools/db/contents/{cid}/review", payload)
                    if result.get("status") == "success":
                        st.session_state["review_feedback"] = "Đã chuyển bài sang Yêu cầu sửa." if reject_clicked else "Đã duyệt bài."
                        st.rerun()
                    else:
                        st.error(result.get("error") or "Không thể lưu trạng thái bài viết.")

                if publish_clicked:
                    with st.spinner(f"Đang chuẩn bị xuất bản qua {PLATFORM_LABELS[platform_choice]}..."):
                        ok, message = trigger_publish(cid, platform_choice)
                    if ok:
                        st.session_state["review_feedback"] = message
                        st.rerun()
                    else:
                        st.error(message)
        else:
            with monitor, st.container(key="desk_monitor", border=True):
                desk_heading("Xem trước")
                st.caption("Chọn một bài trong hàng chờ để xem nội dung.")
            with inspector, st.container(key="desk_inspector", border=True):
                desk_heading("Chỉnh sửa bài viết")
                st.caption("Thông tin bài đã chọn sẽ hiện ở đây.")

# --- TAB 2: PODCAST STUDIO ---
if tab_podcast.open:
    with tab_podcast:
        st.title("Podcast")
        queue_data = api_get("/tools/db/review-queue", params={"limit": 30}).get("data") or {}
        all_contents_for_pod = queue_data.get("items") or []
        bgm_exists = (ROOT_DIR / "data" / "media" / "bgm.mp3").is_file()

        col_builder, col_episodes = st.columns([1.25, 1.75], gap="large")

        # Left: Podcast Builder
        with col_builder:
            with st.container(border=True):
                st.subheader("Tạo tập")
                st.caption(
                    "Đã có nhạc nền." if bgm_exists else "Tập sẽ chỉ dùng giọng đọc."
                )

                eligible = [c for c in all_contents_for_pod if (c.get("podcast_segment") or "").strip()]
                if not eligible:
                    st.info("Chưa có bài viết nào có kịch bản Podcast.")
                else:
                    label_map = {
                        f"#{c['content_id']} — {(c['title'] or '')[:55]}": c["content_id"]
                        for c in eligible
                    }
                    all_labels = list(label_map.keys())
                    selected_labels = st.multiselect(
                        "Chọn các tin đưa vào tập Podcast",
                        options=all_labels,
                        default=all_labels[: min(5, len(all_labels))],
                        key="podcast_input_articles",
                    )
                    voice_choice = st.selectbox(
                        "Giọng đọc phát thanh viên",
                        options=["vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural"],
                        format_func=lambda v: "🎙️ Hoài My (Nữ - Truyền cảm)" if "HoaiMy" in v else "🎙️ Nam Minh (Nam - Thời sự)",
                        key="podcast_input_voice",
                    )
                    default_ep = f"tap_{pd.Timestamp.now().strftime('%Y%m%d_%H%M')}"
                    ep_name = st.text_input(
                        "Mã / Tên tập Podcast",
                        value=st.session_state.get("podcast_input_name", default_ep),
                        key="podcast_input_name",
                    )

                    if st.button(
                        f"✨ Tạo Podcast ({len(selected_labels)} tin)",
                        type="primary",
                        disabled=(len(selected_labels) == 0),
                        width="stretch",
                    ):
                        chosen_ids = [label_map[lbl] for lbl in selected_labels]
                        with st.spinner("Đang tổng hợp giọng đọc & ghép Podcast MP3..."):
                            res = api_post(
                                "/tools/media/podcast",
                                {
                                    "run_id": ep_name.strip() or default_ep,
                                    "content_ids": chosen_ids,
                                    "voice": voice_choice,
                                },
                                timeout=180,
                            )
                        if res.get("status") == "success":
                            dur = res["data"].get("duration_sec", 0)
                            st.success(f"Đã xuất bản tập Podcast mới thành công ({dur}s)!")
                            st.rerun()
                        else:
                            st.error(res.get("error") or "Không thể tạo Podcast")

        # Right: Episode Library
        with col_episodes:
            podcasts = (
                sorted(AUDIO_DIR.glob("podcast_*.mp3"), key=lambda p: p.stat().st_mtime, reverse=True)
                if AUDIO_DIR.exists()
                else []
            )
            st.subheader("Thư viện")
            st.caption(f"{len(podcasts)} tập")

            if not podcasts:
                st.info("Chưa có tập podcast.")
            else:
                for pod in podcasts:
                    episode = st.expander(pod.name, icon=":material/headphones:", key=f"episode_{pod.name}", on_change="rerun")
                    if episode.open:
                        with episode:
                            stat = pod.stat()
                            size_mb = stat.st_size / (1024 * 1024)
                            created = pd.Timestamp(stat.st_mtime, unit="s", tz="Asia/Ho_Chi_Minh").strftime("%d/%m/%Y %H:%M")
                            st.caption(f"{created} · {size_mb:.2f} MB")
                            st.audio(str(pod))
                            download, remove = st.columns(2)
                            download.download_button(
                                "Tải MP3", data=pod.read_bytes, file_name=pod.name, mime="audio/mpeg",
                                on_click="ignore", key=f"dl_pod_{pod.name}", width="stretch",
                            )
                            with remove.popover("Xóa tập", width="stretch"):
                                st.caption("Tệp MP3 sẽ bị xóa khỏi thư viện.")
                                if st.button("Xác nhận xóa", key=f"del_pod_{pod.name}", width="stretch"):
                                    pod.unlink(missing_ok=True)
                                    st.rerun()

# --- TAB 3: PHILOSOPHY SHORTS (MODULE 2) — 3-column Creative Workbench ---
LAYOUTS = ["fullscreen_9_16", "square_letterbox", "wide_letterbox_pinned_title"]
LAYOUT_LABELS = {
    "fullscreen_9_16": "📱 9:16 Full-screen",
    "square_letterbox": "⬛ 1:1 Vuông (nền đen)",
    "wide_letterbox_pinned_title": "🖥️ 16:9 Ngang + Tiêu đề",
}
SUBS = ["yellow_highlight", "cyan_highlight"]
SUB_LABELS = {"yellow_highlight": "🟡 Vàng (#FFD700)", "cyan_highlight": "🩵 Xanh ngọc (#00E5FF)"}
VMODES = ["hybrid", "ai_only", "stock_only", "round_robin", "local_art"]
VMODE_LABELS = {
    "hybrid": "🔀 Hybrid (AI + Stock)",
    "ai_only": "🎨 AI Art Only",
    "stock_only": "🎥 Stock B-roll",
    "round_robin": "🔄 Round Robin",
    "local_art": "🖼️ Local Art",
}
TTS_PROV_LABELS = {
    "auto": "Tự động",
    "elevenlabs": "ElevenLabs",
    "gemini_tts": "Gemini TTS",
    "pollinations_audio": "Pollinations Audio",
    "edge_tts": "Edge TTS",
}


PHIL_PANES = {"projects": "Dự án", "preview": "Xem trước", "settings": "Thiết lập"}


VOICE_MOOD_LABELS = {
    "melancholic": "Trầm",
    "contemplative": "Chiêm nghiệm",
    "hopeful": "Hy vọng",
    "stoic": "Điềm tĩnh",
}


@st.cache_data(ttl=30, show_spinner=False)
def philosophy_voice_catalog(provider: str) -> dict:
    return api_get("/tools/philosophy/tts/voices", params={"provider": provider}, timeout=5).get("data") or {}


def philosophy_voice_controls(
    prefix: str, defaults: tuple[str, str, float], mood_default: str, *, creating: bool = False,
) -> tuple[str, str, float]:
    default_provider, default_voice, default_speed = defaults
    providers = list(TTS_PROV_LABELS)
    source_col, voice_col = st.columns(2) if creating else (st, st)
    provider = source_col.selectbox(
        "Nguồn giọng", providers, format_func=TTS_PROV_LABELS.__getitem__,
        index=providers.index(default_provider), key=f"{prefix}_top_tts_prov",
    )
    catalog = philosophy_voice_catalog(provider)
    voices = {voice["voice_id"]: voice for voice in catalog.get("voices") or [] if voice.get("voice_id")}
    voice_ids = ["", *voices] if creating or not voices else list(voices)
    voice_key = f"{prefix}_top_vid_{provider}"
    if voice_key in st.session_state and st.session_state[voice_key] not in voice_ids:
        del st.session_state[voice_key]
    voice_id = voice_col.selectbox(
        "Giọng đọc", voice_ids, key=voice_key,
        index=voice_ids.index(default_voice) if provider == default_provider and default_voice in voice_ids else 0,
        format_func=lambda vid: (voices[vid].get("name") or vid) if vid else "Giọng mặc định",
    )
    voice = voices.get(voice_id, {})
    if description := voice.get("description"):
        st.caption(description)
    if not voices:
        st.caption("Danh sách giọng chưa khả dụng. Bạn có thể dùng giọng mặc định.")

    speed_col, mood_col = st.columns(2)
    speed = speed_col.slider(
        "Tốc độ đọc", min_value=0.85, max_value=4.00, value=default_speed,
        step=0.01, format="%.2fx", key=f"{prefix}_speech_speed", help="Mỗi nấc thay đổi 0,01×.",
    )
    speed = round(speed, 2)
    moods = list(VOICE_MOOD_LABELS)
    mood = mood_col.selectbox(
        "Sắc thái nghe thử", moods, format_func=VOICE_MOOD_LABELS.__getitem__,
        index=moods.index(mood_default) if mood_default in moods else 1, key=f"{prefix}_prev_mood",
    )

    subscription = catalog.get("elevenlabs_subscription") or {}
    if catalog.get("active_catalog_provider") == "elevenlabs" and (limit := int(subscription.get("character_limit") or 0)) > 0:
        remaining = int(subscription.get("remaining_characters") or 0)
        st.progress(max(0.0, min(1.0, remaining / limit)), text=f"ElevenLabs còn {remaining:,} / {limit:,} ký tự")

    sample_col, original_col = st.columns(2) if voice.get("preview_url") else (st, None)
    sample_clicked = sample_col.button(
        "Nghe thử giọng", icon=":material/play_circle:", key=f"{prefix}_btn_preview_voice", width="stretch",
    )
    original_clicked = original_col is not None and original_col.button(
        "Mẫu gốc ElevenLabs", key=f"{prefix}_btn_free_el_prev", width="stretch",
        help="Mẫu gốc phát ở tốc độ có sẵn của ElevenLabs và không tốn credit.",
    )
    preview_key = f"{prefix}_voice_preview"
    selection = (provider, voice_id, mood, speed)
    if sample_clicked or original_clicked:
        st.session_state.pop(preview_key, None)
        with st.spinner("Đang chuẩn bị mẫu giọng…"):
            result = api_post(
                "/tools/philosophy/tts/preview",
                {
                    "provider": "elevenlabs" if original_clicked else provider,
                    "voice_id": voice_id,
                    "mood": mood,
                    "speech_speed": speed,
                    "use_free_preview_url": original_clicked,
                },
                timeout=90,
            )
        if result.get("status") == "success":
            st.session_state[preview_key] = (selection, result.get("data") or {})
        else:
            st.error(result.get("error") or "Không thể tạo mẫu nghe thử.")

    saved_preview = st.session_state.get(preview_key)
    if isinstance(saved_preview, tuple) and saved_preview[0] == selection:
        preview = saved_preview[1]
        sample = preview.get("preview_url")
        if not sample and (audio_path := preview.get("audio_path")) and Path(audio_path).is_file():
            sample = audio_path
        if sample:
            status = "Mẫu đã lưu · không tốn credit" if preview.get("cached") else "Mẫu mới"
            st.markdown(
                f"{provider_badge_html(preview.get('tts_provider_used'))}"
                f"<span class='muted'>{_e(preview.get('voice_id_used'))} · {status}</span>",
                unsafe_allow_html=True,
            )
            if reason := preview.get("fallback_reason"):
                st.caption(f"Đã dùng nguồn giọng dự phòng ({reason}).")
            st.audio(sample)
    return provider, voice_id, speed


@dataclass(frozen=True)
class StoryboardFrame:
    label: str
    path: str
    description: str = ""
    scene: dict | None = None

    @property
    def is_video(self) -> bool:
        return (self.scene or {}).get("media_type") == "video" or Path(self.path).suffix.lower() in (".mp4", ".mov", ".webm")


def storyboard_frames(storyboard: dict, project: dict) -> list[StoryboardFrame]:
    hooks = storyboard.get("hook_images") or storyboard.get("hook_frames") or []
    teasers = storyboard.get("hook_teasers") or project.get("hook_teasers") or []
    frames = [
        StoryboardFrame(f"Mở {index + 1}", path or "", teasers[index] if index < len(teasers) else "")
        for index, path in enumerate(hooks)
    ]
    title_path = storyboard.get("title_card_image") or storyboard.get("title_card_path")
    if title_path:
        frames.append(StoryboardFrame("Tiêu đề", title_path, project.get("title_vi") or ""))
    for index, scene in enumerate(storyboard.get("scenes") or [], 1):
        if isinstance(scene, dict):
            frames.append(StoryboardFrame(
                f"Cảnh {scene.get('scene_no') or index}",
                scene.get("asset_path") or scene.get("image_path") or "",
                scene=scene,
            ))
    return frames


def media_version(path: str | Path) -> tuple[int, int] | None:
    try:
        info = Path(path).stat()
    except OSError:
        return None
    if stat.S_ISREG(info.st_mode) and info.st_size:
        return info.st_mtime_ns, info.st_size
    return None


@st.cache_data(show_spinner=False, max_entries=96)
def rendered_duration(video: str, version: tuple[int, int]) -> float | None:
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", video],
            capture_output=True, text=True, check=True, timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        duration = float(result.stdout.strip())
        return duration if math.isfinite(duration) and duration > 0 else None
    except (ValueError, OSError, subprocess.SubprocessError):
        return None


def select_philosophy_inspector(label: str) -> None:
    st.session_state["phil_details"] = label
    st.session_state["phil_mobile_pane"] = "settings"


def select_storyboard_frame(project_id: int, index: int) -> None:
    st.session_state[f"phil_scene_{project_id}"] = index
    select_philosophy_inspector(PHIL_VISUALS)


def select_philosophy_project(project_id: int) -> None:
    st.session_state["selected_phil_id"] = project_id
    st.session_state["phil_mobile_pane"] = "preview"


def show_storyboard_strip(project_id: int, frames: list[StoryboardFrame], active_index: int) -> None:
    if not frames:
        return
    st.caption("Storyboard")
    with st.container(key="phil_scene_strip", horizontal=True, wrap=False, gap="xsmall"):
        for index, frame in enumerate(frames):
            with st.container(width=68, gap="xxsmall"):
                if frame.path and not frame.is_video and Path(frame.path).is_file():
                    st.image(frame.path, width=68)
                else:
                    label = "Video" if frame.is_video and frame.path and Path(frame.path).is_file() else "Chưa có ảnh"
                    st.markdown(f'<div class="scene-tile-empty">{label}</div>', unsafe_allow_html=True)
                st.button(
                    frame.label, key=f"phil_pick_frame_{project_id}_{index}",
                    type="primary" if index == active_index else "tertiary", width="stretch",
                    on_click=select_storyboard_frame, args=(project_id, index),
                )


@st.dialog("Tạo dự án video", width="medium")
def new_philosophy_project_dialog() -> None:
    creating_project = st.session_state.get("phil_creation_job") is not None
    seed_topic = st.text_input(
        "Chủ đề gợi ý", placeholder="Để trống để hệ thống chọn chủ đề", key="phil_seed_topic",
    )
    layout, subtitle = st.columns(2)
    new_layout = layout.selectbox(
        "Bố cục video", LAYOUTS, format_func=LAYOUT_LABELS.__getitem__, key="phil_new_layout",
    )
    new_sub = subtitle.selectbox(
        "Màu phụ đề", SUBS, format_func=SUB_LABELS.__getitem__, key="phil_new_sub",
    )
    new_vmode = st.selectbox(
        "Nguồn hình ảnh", VMODES[:4], format_func=VMODE_LABELS.__getitem__, key="phil_new_vmode",
    )
    with st.expander("Cài đặt giọng đọc", expanded=True):
        provider, voice_id, speech_speed = philosophy_voice_controls(
            "phil_new", current_voice_cfg(), "contemplative", creating=True,
        )
    if creating_project:
        st.info("Yêu cầu trước đang được xử lý.")
    cancel, submit = st.columns(2)
    if cancel.button("Hủy", key="phil_new_cancel", width="stretch"):
        st.rerun()
    submitted = submit.button(
        "Tạo dự án", key="phil_new_submit", type="primary", width="stretch", disabled=creating_project,
    )

    if submitted and not creating_project:
        run_id = f"phil-studio-{uuid4().hex}"
        payload = {
            "run_id": run_id,
            "seed_topic": seed_topic.strip(),
            "layout_preset": new_layout,
            "subtitle_style": new_sub,
            "visual_provider_mode": new_vmode,
            "tts_provider": provider,
            "voice_id": voice_id,
            "speech_speed": speech_speed,
        }
        st.session_state["phil_creation_run_id"] = run_id
        st.session_state.pop("phil_creation_checkpoint", None)
        st.session_state["phil_creation_job"] = project_creation_executor().submit(run_philosophy_creation, payload)
        st.session_state.pop("phil_creation_result", None)
        st.rerun()


def delete_philosophy_project(project_id: int) -> dict:
    try:
        response = requests.delete(f"{API_BASE}/tools/philosophy/projects/{project_id}", timeout=45)
        result = response.json()
        if response.status_code == 405:
            return {"status": "error", "error": "Máy chủ CreatorOS cần được khởi động lại để hỗ trợ xóa dự án."}
        if response.status_code == 409:
            return {"status": "error", "error": result.get("detail")}
        return result
    except (requests.RequestException, ValueError):
        return {"status": "error", "error": "Chưa nhận được kết quả xóa từ máy chủ. Hãy thử lại."}


@st.dialog("Xóa dự án", width="small")
def delete_philosophy_project_dialog(project_id: int, title: str) -> None:
    st.write(f"**#{project_id} · {title or 'Chưa có tiêu đề'}**")
    st.warning(
        "Dự án và các tệp được tạo riêng cho dự án sẽ bị xóa vĩnh viễn. "
        "Tài nguyên dùng chung và lịch sử xuất bản sẽ được giữ lại."
    )
    cancel, confirm = st.columns(2)
    if cancel.button("Hủy", key="phil_cancel_delete", width="stretch"):
        st.rerun()
    if confirm.button("Xóa dự án", key="phil_confirm_delete", type="primary", width="stretch"):
        with st.spinner("Đang xóa dự án và dọn tệp…"):
            result = delete_philosophy_project(project_id)
        if result.get("status") not in ("success", "partial"):
            st.error(result.get("error") or "Chưa thể xóa dự án. Hãy thử lại.")
            return
        if st.session_state.get("selected_phil_id") == project_id:
            st.session_state.pop("selected_phil_id", None)
        if st.session_state.get("phil_open_created") == project_id:
            st.session_state.pop("phil_open_created", None)
        creation = st.session_state.get("phil_creation_result")
        if creation and creation.project_id == project_id:
            st.session_state.pop("phil_creation_result", None)
            st.session_state.pop("phil_creation_checkpoint", None)
        st.session_state["phil_mobile_pane"] = "projects"
        if result["status"] == "partial":
            pending = st.session_state.setdefault("phil_pending_deletions", set())
            pending.add(project_id)
        else:
            set_flash("success", f"Đã xóa dự án #{project_id} và dọn các tệp riêng của dự án.")
        st.rerun()


if tab_phil.open:
    with tab_phil:
        flash_now()
        if new_project_id := st.session_state.pop("phil_open_created", None):
            st.session_state["phil_filter"] = "ALL"
            st.session_state["phil_search"] = ""
            select_philosophy_project(new_project_id)
        with st.container(key="phil_mobile_nav", gap="xxsmall"):
            pane = st.segmented_control(
                "Không gian dự án", list(PHIL_PANES), format_func=PHIL_PANES.__getitem__,
                default="projects", required=True, key="phil_mobile_pane", label_visibility="collapsed", width="stretch",
            )
            st.markdown(f'<span data-phil-pane="{_e(pane or "projects")}"></span>', unsafe_allow_html=True)
        workspace = st.container(key="phil_workbench")
        browser, monitor, inspector = workspace.columns([1.02, 2.2, 1.48], gap="small")
        with browser, st.container(key="desk_queue", border=True, gap="small"):
            creating_project = st.session_state.get("phil_creation_job") is not None
            with st.container(key="phil_queue_header", horizontal=True, vertical_alignment="center",
                              horizontal_alignment="distribute", gap="xxsmall"):
                st.markdown("**Dự án video**", width="content")
                if st.button(
                    "Tạo mới", icon=":material/add:", key="phil_open_new_project",
                    disabled=creating_project,
                ):
                    new_philosophy_project_dialog()
            if creating_project:
                watch_philosophy_creation()
            elif creation := st.session_state.get("phil_creation_result"):
                status = st.status(creation.label, state=creation.state, expanded=False)
                status.caption(creation.detail)
                if checkpoint := st.session_state.get("phil_creation_checkpoint"):
                    show_philosophy_stages(status, completed_philosophy_stages(checkpoint), running=False)
                if creation.project_id:
                    if status.button("Mở dự án", key="phil_open_creation_result", width="stretch"):
                        st.session_state["phil_open_created"] = creation.project_id
                        st.rerun()
                if creation.state == "error" or not creation.project_id:
                    status.link_button("Xem lần chạy trong n8n", f"{N8N_BASE.rstrip('/')}/home/executions")
            pending_deletions = st.session_state.get("phil_pending_deletions", set())
            for deleted_id in sorted(pending_deletions):
                st.warning(f"Dự án #{deleted_id} đã xóa. Một số tệp vẫn đang chờ dọn.")
                if st.button("Thử dọn lại", key=f"phil_retry_delete_{deleted_id}", width="stretch"):
                    result = delete_philosophy_project(deleted_id)
                    if result.get("status") == "success":
                        pending_deletions.discard(deleted_id)
                        set_flash("success", f"Đã dọn xong tệp của dự án #{deleted_id}.")
                        st.rerun()
                    st.error(result.get("error") or "Chưa dọn xong. Hãy đóng tệp đang mở và thử lại.")
            project_statuses = list(STATUS_LABELS)
            phil_status = st.selectbox(
                "Trạng thái dự án", project_statuses,
                index=project_statuses.index(st.session_state.get("phil_filter", "ALL")),
                format_func=STATUS_LABELS.__getitem__, key="phil_filter", label_visibility="collapsed",
            )
            phil_query = st.text_input(
                "Tìm dự án", value=st.session_state.get("phil_search", ""), placeholder="Tìm dự án",
                key="phil_search", label_visibility="collapsed", icon=":material/search:",
            ).strip().casefold()
            params = {"limit": 50}
            if phil_status != "ALL":
                params["status"] = phil_status
            project_result = api_get("/tools/philosophy/projects", params=params)
            projects = (project_result.get("data") or {}).get("projects") or []
            if phil_query:
                projects = [
                    project for project in projects
                    if phil_query in f"#{project['project_id']}"
                    or any(phil_query in (project.get(field) or "").casefold() for field in ("title_vi", "title_en"))
                ]
            project_ids = [project["project_id"] for project in projects]
            selected_id = st.session_state.get("selected_phil_id")
            current_index = project_ids.index(selected_id) if selected_id in project_ids else 0
            proj = projects[current_index] if projects else None
            if proj:
                st.session_state["selected_phil_id"] = proj["project_id"]
            with st.container(key="desk_queue_body", gap="xsmall"):
                if project_result.get("status") != "success":
                    st.error("Không tải được dự án.")
                elif not projects:
                    st.caption("Không có dự án phù hợp.")
                for index, project in enumerate(projects):
                    project_id = project["project_id"]
                    name = " ".join((project.get("title_vi") or "Chưa có tiêu đề").split())
                    project_status = project.get("status") or "DRAFT"
                    subtitle = f"#{project_id} · {STATUS_LABELS.get(project_status, project_status)}"
                    st.button(
                        f"{name}\n\n{subtitle}",
                        icon=":material/chevron_right:" if index == current_index else None,
                        key=f"phil_open_{project_id}", type="secondary" if index == current_index else "tertiary",
                        width="stretch", on_click=select_philosophy_project, args=(project_id,),
                    )

        if proj:
            pid = proj["project_id"]
            p_status = proj["status"]
            tts_used = proj.get("tts_provider_used") or ""
            tts_voice = proj.get("tts_voice_used") or ""
            sb_data = proj.get("storyboard") if isinstance(proj.get("storyboard"), dict) else {}
            segs = proj.get("segments") or []
            ed_vi = st.session_state.get(f"p_vi_{pid}", proj["title_vi"])
            ed_en = st.session_state.get(f"p_en_{pid}", proj["title_en"])
            ed_nar = st.session_state.get(f"p_nar_{pid}", proj.get("full_narration") or "")
            ed_cap = st.session_state.get(f"p_cap_{pid}", proj.get("social_caption") or "")
            ed_lay = st.session_state.get(f"p_lay_{pid}", proj["layout_preset"])
            ed_lay = ed_lay if ed_lay in LAYOUTS else LAYOUTS[0]
            ed_sub = st.session_state.get(f"p_sub_{pid}", proj["subtitle_style"])
            ed_sub = ed_sub if ed_sub in SUBS else SUBS[0]
            sel_tts_prov, sel_voice_id, sel_speech_speed = current_voice_cfg()
            frames = storyboard_frames(sb_data, proj)
            frame_index = min(st.session_state.get(f"phil_scene_{pid}", 0), len(frames) - 1) if frames else 0
            frame = frames[frame_index] if frames else None
            video = Path(proj.get("video_path") or "")
            video_version = media_version(video)
            voice = Path(proj.get("voice_path") or "")
            voice_version = media_version(voice)
            pending_run = st.session_state.get("phil_creation_run_id")
            creation_running = bool(
                creating_project and pending_run and proj.get("run_id") == pending_run
            )
            pipeline_running = p_status == "RENDERING" or creation_running


            with inspector, st.container(key="desk_inspector", border=True, gap="small"):
                desk_heading("Thiết lập video", STATUS_LABELS.get(p_status, p_status))
                tab_script, tab_story, tab_voice = st.tabs(
                    [PHIL_SCRIPT, PHIL_VISUALS, PHIL_VOICE], key="phil_details", on_change="rerun",
                )

                # ---- 📝 Script tab ----
                if tab_script.open:
                    with tab_script, st.container(key="desk_inspector_tab_body"):
                        te1, te2 = st.columns(2)
                        ed_vi = te1.text_input("Tiêu đề Tiếng Việt", value=ed_vi, key=f"p_vi_{pid}")
                        ed_en = te2.text_input("Tiêu đề Tiếng Anh", value=ed_en, key=f"p_en_{pid}")
                        ed_nar = st.text_area("Lời bình đầy đủ (4 hồi)", value=ed_nar, height=190, key=f"p_nar_{pid}")
                        ed_cap = st.text_area("Caption và hashtag", value=ed_cap, height=80, key=f"p_cap_{pid}")
                        if p_status in ("DRAFT", "REJECTED") and st.button(
                            "Lưu bản nháp", key=f"phil_save_draft_{pid}", disabled=pipeline_running,
                        ):
                            saved = api_post(
                                f"/tools/philosophy/projects/{pid}/review",
                                {
                                    "status": p_status, "title_vi": ed_vi, "title_en": ed_en,
                                    "full_narration": ed_nar, "social_caption": ed_cap,
                                },
                            )
                            if saved.get("status") == "success":
                                if voice_version and ed_nar.strip() != (proj.get("full_narration") or "").strip():
                                    st.session_state[f"phil_voice_stale_{pid}"] = voice_version
                                set_flash("success", "Đã lưu bản nháp.")
                                st.rerun()
                            st.error(saved.get("error") or "Không thể lưu bản nháp.")
                        with st.expander("Xem cấu trúc kịch bản"):
                            hook_line = proj.get("hook_voice_line") or ""
                            teasers = proj.get("hook_teasers") or []
                            with st.container(border=True):
                                st.markdown('<div class="act-title">Câu mở đầu</div>', unsafe_allow_html=True)
                                st.markdown(
                                    f'<div class="act-text">{_e(hook_line) if hook_line else "<i>Chưa có câu mở đầu.</i>"}</div>',
                                    unsafe_allow_html=True,
                                )
                                if teasers:
                                    st.markdown(
                                        "".join(f'<span class="mood-badge">{_e(t)}</span>' for t in teasers[:10]),
                                        unsafe_allow_html=True,
                                    )

                            act_names = {1: "Hồi 1 — Đặt vấn đề", 2: "Hồi 2 — Cốt lõi học thuyết", 3: "Hồi 3 — Ví dụ đời thường", 4: "Hồi 4 — Chiêm nghiệm"}
                            if segs:
                                by_act: dict[int, list[dict]] = {}
                                for sg in segs:
                                    by_act.setdefault(int(sg.get("act") or 1), []).append(sg)
                                for act_no in sorted(by_act):
                                    with st.container(border=True):
                                        st.markdown(
                                            f'<div class="act-title">🎬 {_e(act_names.get(act_no, f"Hồi {act_no}"))}</div>',
                                            unsafe_allow_html=True,
                                        )
                                        for sg in by_act[act_no]:
                                            emo = sg.get("emotion") or ""
                                            st.markdown(
                                                f'<div class="act-card"><div class="act-text">{_e(sg.get("text"))}</div>'
                                                f'<div class="thumb-cap">🎭 {_e(emo)} · 🎥 {_e(sg.get("camera_motion", "zoom_in"))}</div></div>',
                                                unsafe_allow_html=True,
                                            )
                            else:
                                st.info("Chưa có kịch bản 4 hồi (chạy WF-P02 để sinh).")

                if tab_story.open:
                    with tab_story, st.container(key="desk_inspector_tab_body"):
                        cur_vmode = st.session_state.get(f"p_vmode_{pid}", sb_data.get("visual_provider_mode", "hybrid"))
                        with st.expander("Nguồn hình ảnh, bố cục và phụ đề", expanded=frame is None):
                            ed_vmode = st.selectbox(
                                "Nguồn hình ảnh", VMODES,
                                index=VMODES.index(cur_vmode) if cur_vmode in VMODES else 0,
                                format_func=VMODE_LABELS.__getitem__, key=f"p_vmode_{pid}",
                            )
                            ed_lay = st.selectbox(
                                "Bố cục", LAYOUTS, index=LAYOUTS.index(ed_lay),
                                format_func=LAYOUT_LABELS.__getitem__, key=f"p_lay_{pid}",
                            )
                            ed_sub = st.selectbox(
                                "Màu phụ đề", SUBS, index=SUBS.index(ed_sub),
                                format_func=SUB_LABELS.__getitem__, key=f"p_sub_{pid}",
                            )
                            if st.button(
                                "Cập nhật storyboard" if frames else "Tạo storyboard",
                                key=f"p_fetch_vis_{pid}", width="stretch", disabled=pipeline_running or not segs,
                            ):
                                with st.spinner("Đang chuẩn bị hình ảnh…"):
                                    fetched = api_post(
                                        "/tools/philosophy/assets/fetch",
                                        {"project_id": pid, "visual_provider_mode": ed_vmode}, timeout=240,
                                    )
                                if fetched.get("status") == "success":
                                    set_flash("success", "Đã cập nhật storyboard.")
                                    st.rerun()
                                st.error(fetched.get("error") or "Không thể cập nhật storyboard.")

                        if frame is None:
                            if segs:
                                st.caption("Chưa có storyboard. Tạo storyboard để bắt đầu chọn cảnh.")
                            else:
                                st.caption("Cần tạo kịch bản có phân cảnh trước.")
                        else:
                            st.subheader(frame.label)
                            if frame.description:
                                st.caption(frame.description)
                            if frame.path and Path(frame.path).is_file():
                                if frame.is_video:
                                    st.video(frame.path)
                                else:
                                    st.image(frame.path, width=230)
                            else:
                                st.caption("Cảnh này chưa có tệp xem trước.")
                            if frame.scene:
                                scene = frame.scene
                                st.markdown(provider_badge_html(scene.get("provider_used")), unsafe_allow_html=True)
                                if scene.get("act"):
                                    st.caption(f"Hồi {scene['act']}")
                                if scene_no := scene.get("scene_no"):
                                    if st.button("Đổi ảnh cảnh", key=f"p_swap_scene_{pid}_{scene_no}", disabled=pipeline_running):
                                        with st.spinner(f"Đang tìm hình mới cho cảnh {scene_no}…"):
                                            swapped = api_post(
                                                "/tools/philosophy/assets/replace-scene",
                                                {"project_id": pid, "scene_no": scene_no, "visual_provider_mode": ed_vmode},
                                                timeout=120,
                                            )
                                        if swapped.get("status") == "success":
                                            set_flash("success", f"Đã đổi ảnh cảnh {scene_no}.")
                                            st.rerun()
                                        st.error(swapped.get("error") or "Không thể đổi ảnh cảnh này.")

                # ---- 🎙️ Voice & Audio tab ----
                if tab_voice.open:
                    with tab_voice, st.container(key="desk_inspector_tab_body"):
                        sel_tts_prov, sel_voice_id, sel_speech_speed = philosophy_voice_controls(
                            "phil", (sel_tts_prov, sel_voice_id, sel_speech_speed), proj["mood"],
                        )

                        st.divider()
                        regen_tts_clicked = st.button(
                            "Tạo lại giọng đọc" if voice_version else "Tạo giọng đọc",
                            icon=":material/record_voice_over:", key=f"p_regen_tts_{pid}", type="primary",
                            width="stretch", disabled=pipeline_running or not ed_nar.strip(),
                        )
                        if not ed_nar.strip():
                            st.caption("Cần có lời bình trong tab Kịch bản.")
                        ap = Path(proj.get("voice_path") or "")
                        if ap.is_file():
                            st.markdown(
                                f"<span class='muted'>Giọng đọc hiện tại</span> {provider_badge_html(tts_used)}"
                                f"<span class='muted'>{_e(tts_voice)}</span>",
                                unsafe_allow_html=True,
                            )
                            st.audio(str(ap))

                        narration_saved = True
                        if regen_tts_clicked and ed_nar.strip() != (proj.get("full_narration") or "").strip():
                            saved = api_post(
                                f"/tools/philosophy/projects/{pid}/review",
                                {"status": p_status, "full_narration": ed_nar.strip()},
                            )
                            narration_saved = saved.get("status") == "success"
                            if not narration_saved:
                                st.error(saved.get("error") or "Không thể lưu lời bình.")
                            elif voice_version:
                                st.session_state[f"phil_voice_stale_{pid}"] = voice_version
                        if regen_tts_clicked and narration_saved:
                            with st.spinner(f"Đang sinh giọng ấm Podcast ({sel_tts_prov} / {sel_voice_id} @ {sel_speech_speed:.2f}x) + hậu kỳ FFmpeg..."):
                                tr = api_post(
                                    "/tools/philosophy/tts",
                                    {
                                        "project_id": pid,
                                        "tts_provider": sel_tts_prov,
                                        "voice_id": sel_voice_id,
                                        "speech_speed": sel_speech_speed,
                                    },
                                    timeout=150,
                                )
                                if tr.get("status") == "success":
                                    st.session_state[f"phil_applied_speed_{pid}"] = sel_speech_speed
                                    api_post("/tools/philosophy/align", {"project_id": pid, "model_size": "base"}, timeout=180)
                            if tr.get("status") == "success":
                                td = tr.get("data") or {}
                                fb_txt = f" (Fallback: {td['fallback_reason']})" if td.get("fallback_reason") else ""
                                set_flash(
                                    "success",
                                    f"Đã sinh giọng đọc {td.get('tts_provider_used')} ({td.get('voice_id_used')}, {td.get('duration_sec')}s){fb_txt}!",
                                )
                                st.rerun()
                            else:
                                st.error(tr.get("error"))

                with st.container(key="desk_actions"):
                    if st.button(
                        "Xóa dự án", icon=":material/delete:", type="tertiary", key=f"phil_delete_{pid}",
                        disabled=creation_running,
                    ):
                        delete_philosophy_project_dialog(pid, proj.get("title_vi") or "")

            storyboard_file = ROOT_DIR / "data" / "media" / "philosophy" / "storyboards" / f"proj_{pid}_storyboard.json"
            frame_versions = [media_version(frame.path) for frame in frames if frame.path]
            narration_changed = ed_nar.strip() != (proj.get("full_narration") or "").strip()
            voice_requires_update = narration_changed or (
                bool(voice_version) and st.session_state.get(f"phil_voice_stale_{pid}") == voice_version
            )
            applied_speed = st.session_state.get(f"phil_applied_speed_{pid}")
            speed_changed = applied_speed is not None and round(applied_speed, 2) != round(sel_speech_speed, 2)
            format_changed = ed_lay != proj["layout_preset"] or ed_sub != proj["subtitle_style"]
            render_inputs = (
                voice_version, media_version(proj.get("word_timestamps_path") or ""),
                media_version(storyboard_file), *frame_versions,
            )
            inputs_changed = bool(video_version) and any(
                version and version[0] > video_version[0] for version in render_inputs
            )
            outdated = bool(video_version and (inputs_changed or voice_requires_update or format_changed or speed_changed))
            needs_render = not video_version or outdated or p_status == "DRAFT"
            missing = None
            if not ed_nar.strip():
                missing = (PHIL_SCRIPT, "Thêm lời bình", "Dự án chưa có lời bình. Mở Kịch bản để bắt đầu.")
            elif not voice_version or voice_requires_update:
                missing = (PHIL_VOICE, "Mở giọng đọc", "Tạo giọng đọc cho lời bình hiện tại trước khi render.")
            elif not any(frame_versions):
                missing = (PHIL_VISUALS, "Mở storyboard", "Chưa có hình ảnh cho bản dựng. Mở Hình ảnh để tạo storyboard.")

            with monitor, st.container(key="desk_monitor", border=True, gap="small"):
                preview_state = "Cần render lại" if outdated and not pipeline_running else STATUS_LABELS.get(p_status, p_status)
                desk_heading("Xem bản dựng", f"#{pid} · {preview_state}", warning=outdated and not pipeline_running)
                title = ed_vi or f"Dự án #{pid}"
                st.markdown(f'<div class="desk-item-title" title="{_e(title)}">{_e(title)}</div>', unsafe_allow_html=True)
                with st.container(key="desk_monitor_body"):
                    with st.container(key="desk_video"):
                        if video_version:
                            st.video(str(video))
                        else:
                            empty_message = "Đang tạo bản dựng" if pipeline_running else "Chưa có bản dựng"
                            st.markdown(f'<div class="desk-video-empty">{empty_message}</div>', unsafe_allow_html=True)
                    if video_version:
                        if duration := rendered_duration(str(video), video_version):
                            st.caption(f"Bản dựng · {duration:.1f} giây")
                    if outdated:
                        st.warning("Bản dựng hiện tại chưa cập nhật những thay đổi mới.")
                    if pipeline_running:
                        st.caption("Theo dõi tiến trình ở danh sách dự án hoặc trong n8n.")
                    elif needs_render and missing:
                        st.info(missing[2])
                    elif needs_render and not outdated:
                        st.caption("Đã có giọng đọc và hình ảnh. Render để tạo bản dựng kiểm duyệt.")
                    subtitle = Path(proj.get("ass_path") or "")
                    if video_version and subtitle.is_file():
                        with st.expander("Phụ đề Karaoke"):
                            st.code(subtitle.read_text(encoding="utf-8")[:1500], language="text")
                    qa_state = st.session_state.get(f"phil_qa_msg_{pid}")
                    if qa_state and len(qa_state) == 3 and qa_state[0] == video_version:
                        _, ok_qa, qa_detail = qa_state
                        st.caption(f"Kiểm tra {'đạt' if ok_qa else 'cần xem lại'} · {qa_detail}")

                show_storyboard_strip(pid, frames, frame_index)

                with st.container(key="desk_monitor_actions", horizontal=True, horizontal_alignment="right", gap="xsmall"):
                    rerender_clicked = approve_clicked = phil_pub_clicked = False
                    can_publish = p_status in ("APPROVED", "PUBLISHED")
                    if pipeline_running:
                        st.link_button("Theo dõi n8n", f"{N8N_BASE.rstrip('/')}/home/executions", icon=":material/open_in_new:")
                    elif needs_render:
                        if missing:
                            st.button(
                                missing[1], key=f"phil_next_{pid}", type="primary",
                                on_click=select_philosophy_inspector, args=(missing[0],),
                            )
                        else:
                            rerender_clicked = st.button(
                                "Render lại" if video_version else "Render video",
                                icon=":material/movie:", key=f"phil_ren_{pid}", type="primary",
                            )
                    else:
                        if not missing:
                            rerender_clicked = st.button("Render lại", key=f"phil_ren_{pid}", type="tertiary")
                        if st.button("Kiểm tra video", key=f"phil_qa_{pid}"):
                            qa_res = api_post("/tools/qa/inspect-media", {"file_path": str(video)})
                            qa_data = qa_res.get("data") or {}
                            if qa_res.get("status") == "error":
                                st.error(qa_res.get("error") or "Không thể kiểm tra video.")
                            else:
                                duration = (qa_data.get("assets") or [{}])[0].get("duration_sec", 0)
                                st.session_state[f"phil_qa_msg_{pid}"] = (video_version, bool(qa_data.get("all_ok")), f"{duration}s")
                                st.rerun()
                        approve_clicked = st.button(
                            "Lưu & duyệt lại" if can_publish else "Lưu & duyệt",
                            icon=":material/check:", key=f"p_app_{pid}", type="secondary" if can_publish else "primary",
                        )
                        if can_publish:
                            with st.popover("Xuất bản", icon=":material/send:", type="primary"):
                                p_plat = st.selectbox(
                                    "Kênh xuất bản", list(PLATFORM_LABELS),
                                    format_func=PLATFORM_LABELS.__getitem__, key=f"phil_plat_{pid}",
                                )
                                phil_pub_clicked = st.button(
                                    "Xác nhận xuất bản", key=f"phil_pub_{pid}", type="primary", width="stretch",
                                )

                if approve_clicked:
                    r = api_post(
                        f"/tools/philosophy/projects/{pid}/review",
                        {
                            "status": "APPROVED",
                            "title_vi": ed_vi,
                            "title_en": ed_en,
                            "full_narration": ed_nar,
                            "social_caption": ed_cap,
                            "layout_preset": ed_lay,
                            "subtitle_style": ed_sub,
                            "sync_for_publish": True,
                        },
                    )
                    if r.get("status") == "success":
                        set_flash("success", f"Đã duyệt! Linked content_id=#{r['data'].get('published_content_id')}")
                        st.rerun()
                    else:
                        st.error(r.get("error"))

                render_allowed = rerender_clicked
                if rerender_clicked and speed_changed:
                    with st.spinner(f"Cập nhật tốc độ giọng đọc {sel_speech_speed:.2f}x và đồng bộ phụ đề…"):
                        tr_spd = api_post(
                            "/tools/philosophy/tts",
                            {
                                "project_id": pid,
                                "tts_provider": sel_tts_prov,
                                "voice_id": sel_voice_id,
                                "speech_speed": sel_speech_speed,
                            },
                            timeout=150,
                        )
                        if tr_spd.get("status") == "success":
                            st.session_state[f"phil_applied_speed_{pid}"] = sel_speech_speed
                            api_post("/tools/philosophy/align", {"project_id": pid, "model_size": "base"}, timeout=180)
                        else:
                            render_allowed = False
                            st.error(tr_spd.get("error") or "Không thể cập nhật tốc độ giọng đọc.")
                if render_allowed:
                    with st.spinner("Đang render lại Philosophy Short MP4..."):
                        rr = api_post(
                            "/tools/philosophy/render",
                            {
                                "project_id": pid,
                                "layout_preset": ed_lay,
                                "subtitle_style": ed_sub,
                                "speech_speed": sel_speech_speed,
                            },
                            timeout=300,
                        )
                    if rr.get("status") == "success":
                        set_flash("success", f"Render xong ({rr['data'].get('duration_sec')}s)!")
                        st.rerun()
                    else:
                        st.error(rr.get("error"))

                if phil_pub_clicked:
                    cid_link = proj.get("published_content_id")
                    if not cid_link:
                        sync_r = api_post(
                            f"/tools/philosophy/projects/{pid}/review",
                            {"status": "APPROVED", "sync_for_publish": True},
                        )
                        cid_link = (sync_r.get("data") or {}).get("published_content_id")
                    if cid_link:
                        with st.spinner(f"Đang xuất bản qua WF-06 ({p_plat})..."):
                            ok, msg = trigger_publish(int(cid_link), p_plat)
                        if ok:
                            api_post(f"/tools/philosophy/projects/{pid}/review", {"status": "PUBLISHED"})
                            set_flash("success", msg)
                            st.rerun()
                        else:
                            st.error(msg)
                    else:
                        st.error("Không thể liên kết content_id để xuất bản.")

        else:
            with monitor, st.container(key="desk_monitor", border=True):
                desk_heading("Xem bản dựng")
                st.caption("Chọn một dự án để xem bản dựng.")
            with inspector, st.container(key="desk_inspector", border=True):
                desk_heading("Thiết lập video")
                st.caption("Kịch bản, hình ảnh và giọng đọc sẽ hiện ở đây.")

# --- LỊCH SỬ ---------------------------------------------------------------
if tab_logs.open:
    with tab_logs:
        st.title("Lịch sử hoạt động")
        published, workflows, overview = st.tabs(
            ["Xuất bản", "Workflow", "Thống kê"], key="activity_view", on_change="rerun",
        )
        if published.open:
            with published:
                logs_res = api_get("/tools/db/publish-logs", params={"limit": 30})
                logs = (logs_res.get("data") or {}).get("logs") or []
                if logs:
                    st.dataframe(logs, width="stretch", hide_index=True)
                elif logs_res.get("status") == "success":
                    st.caption("Chưa có bài nào được xuất bản.")
                else:
                    st.error("Không tải được lịch sử xuất bản.")
        if workflows.open:
            with workflows:
                runs_res = api_get("/tools/db/runs", params={"limit": 30})
                runs = (runs_res.get("data") or {}).get("runs") or []
                if runs:
                    st.dataframe(runs, width="stretch", hide_index=True)
                elif runs_res.get("status") == "success":
                    st.caption("Chưa có lịch sử chạy.")
                else:
                    st.error("Không tải được lịch sử workflow.")
        if overview.open:
            with overview:
                stats = api_get("/tools/db/stats").get("data") or {}
                articles, content, deliveries = st.columns(3)
                articles.metric("Tin đã chọn", stats.get("articles_selected", "—"))
                content.metric("Nội dung", stats.get("contents", "—"))
                deliveries.metric("Lượt xuất bản", stats.get("publish_logs", "—"))
                stats_queue = api_get("/tools/db/review-queue", params={"limit": 100}).get("data") or {}
                if entries := stats_queue.get("items"):
                    counts = Counter(STATUS_LABELS.get(item["approval_status"], item["approval_status"]) for item in entries)
                    chart_data = pd.DataFrame(counts.items(), columns=["Trạng thái", "Số bài"]).set_index("Trạng thái")
                    st.subheader("Trạng thái nội dung")
                    st.caption(f"{len(entries)} bài gần nhất")
                    st.bar_chart(chart_data, color="#779bf9")
