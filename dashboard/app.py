"""CreatorOS Studio — Dark Creative Studio dashboard (Human-in-the-loop, QA, Media & Analytics).

UI layer only: every FastAPI call, n8n webhook and key session_state name from the previous
version is preserved (selected_content_id, selected_phil_id, phil_voice_preview, phil_applied_speed_{pid}).
"""

import html
import os
from collections import Counter
from pathlib import Path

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
    initial_sidebar_state="expanded",
)

# ---------------------------------------------------------------------------
# Design system (Dark Creative Studio)
# ---------------------------------------------------------------------------
STUDIO_CSS = """
<style>

:root {
    --bg: #0B0F19;
    --card: #131A2A;
    --card-2: #182138;
    --line: rgba(255,255,255,0.08);
    --line-hover: rgba(124,92,255,0.55);
    --text: #F1F5F9;
    --muted: #94A3B8;
    --primary: #7C5CFF;
    --primary-2: #5B8CFF;
    --radius: 12px;
}

.stApp, .stApp p, .stApp label, .stApp li, .stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5,
.stApp button, .stApp input, .stApp textarea, .stApp select, [data-testid="stSidebar"] {
    font-family: 'Segoe UI', system-ui, sans-serif;
}

.block-container { padding-top: 1.5rem; padding-bottom: 2rem; max-width: 1680px; }
footer, [data-testid="stFooter"] { visibility: hidden; height: 0; }

/* Cards, inputs, buttons, tabs: soft radius + hairline border */
[data-testid="stVerticalBlockBorderWrapper"] {
    border-radius: var(--radius);
    border: 1px solid var(--line);
    background: var(--card);
    transition: border-color .18s ease, box-shadow .18s ease;
}
[data-testid="stVerticalBlockBorderWrapper"]:hover { border-color: rgba(255,255,255,0.14); }
.stButton > button, .stDownloadButton > button, [data-testid^="stBaseButton"] {
    border-radius: var(--radius);
    border: 1px solid var(--line);
    transition: transform .12s ease, border-color .18s ease, box-shadow .18s ease;
}
.stButton > button:hover, .stDownloadButton > button:hover, [data-testid^="stBaseButton"]:hover {
    border-color: var(--line-hover);
    transform: translateY(-1px);
}
[data-testid="stBaseButton-primary"], .stButton > button[kind="primary"] {
    background: linear-gradient(135deg, #7C5CFF, #5B8CFF);
    border: none; color: #fff; font-weight: 600;
    box-shadow: 0 6px 18px rgba(124,92,255,0.28);
}
[data-testid="stBaseButton-primary"]:hover, .stButton > button[kind="primary"]:hover {
    box-shadow: 0 8px 24px rgba(124,92,255,0.42);
    filter: brightness(1.06);
}
[data-baseweb="input"], [data-baseweb="textarea"], [data-baseweb="select"] > div {
    border-radius: var(--radius) !important;
    border-color: var(--line) !important;
}
.stTabs [data-baseweb="tab-list"] { gap: 6px; border-bottom: 1px solid var(--line); }
.stTabs [data-baseweb="tab"] {
    border-radius: var(--radius); padding: 8px 14px; background: transparent; color: var(--muted);
}
.stTabs [aria-selected="true"] { background: rgba(124,92,255,0.14); color: var(--text); }
.stTabs [data-baseweb="tab-highlight"] { background: var(--primary); }
[data-testid="stSidebar"] { background: var(--card); border-right: 1px solid var(--line); }
[data-testid="stImage"] img { border-radius: var(--radius); border: 1px solid var(--line); }
[data-testid="stExpander"] { border-radius: var(--radius); border: 1px solid var(--line); }

/* Brand + health */
.brand { display:flex; align-items:center; gap:10px; margin: 2px 0 10px 0; }
.brand-logo {
    width:38px; height:38px; border-radius:11px; display:flex; align-items:center; justify-content:center;
    background: linear-gradient(135deg,#7C5CFF,#5B8CFF); font-size:1.15rem;
    box-shadow: 0 6px 16px rgba(124,92,255,0.35);
}
.brand-name { font-weight:700; font-size:1.02rem; color: var(--text); line-height:1.15; }
.brand-sub { font-size:0.72rem; color: var(--muted); }
.health-row {
    display:flex; gap:10px; flex-wrap:wrap; font-size:0.78rem; color: var(--text);
    background: var(--card-2); border:1px solid var(--line); border-radius:10px; padding:6px 10px; margin-bottom:6px;
}
.health-row .sep { color: var(--muted); }

/* KPI bar */
.kpi-bar { display:grid; grid-template-columns: repeat(4, minmax(0,1fr)); gap:12px; margin: 4px 0 14px 0; }
.kpi-card {
    background: var(--card); border:1px solid var(--line); border-radius: var(--radius);
    padding: 12px 16px; display:flex; align-items:center; gap:12px;
    transition: border-color .18s ease, transform .18s ease;
}
.kpi-card:hover { border-color: var(--line-hover); transform: translateY(-1px); }
.kpi-icon { width:36px; height:36px; border-radius:10px; display:flex; align-items:center; justify-content:center; font-size:1.05rem; }
.kpi-value { font-size:1.5rem; font-weight:700; line-height:1.05; color: var(--text); }
.kpi-label { font-size:0.74rem; color: var(--muted); }

.page-title { font-size:1.35rem; font-weight:700; margin:0; color: var(--text); }
.page-title span { background: linear-gradient(135deg,#A78BFA,#60A5FA); -webkit-background-clip:text; -webkit-text-fill-color:transparent; }
.page-sub { font-size:0.8rem; color: var(--muted); margin: 0 0 10px 0; }
.section-title { font-size:0.95rem; font-weight:600; color: var(--text); margin: 4px 0 8px 0; }
.muted { color: var(--muted); font-size:0.78rem; }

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

/* Project queue card */
[class*="st-key-pcard_"] {
    background: var(--card-2); border: 1px solid var(--line); border-radius: var(--radius);
    padding: 10px 12px 6px 12px; margin-bottom: 8px; transition: border-color .18s ease, transform .18s ease;
}
[class*="st-key-pcard_"]:hover { border-color: var(--line-hover); transform: translateY(-1px); }
[class*="st-key-pcard_active_"] { border-color: var(--primary); background: rgba(124,92,255,0.10); }
.pcard-title { font-weight:600; font-size:0.88rem; color: var(--text); line-height:1.25; }
.pcard-sub { font-size:0.72rem; color: var(--muted); margin-bottom:6px; }

/* Phone mockup */
.st-key-phone_frame {
    max-width: 290px; margin: 0 auto 0.75rem auto; padding: 8px; background:#05070D;
    border: 6px solid #1E293B; border-radius: 24px; box-shadow: 0 14px 44px rgba(0,0,0,0.55);
}
.st-key-phone_frame video { width:100%; aspect-ratio: 9 / 16; object-fit: contain; border-radius: 16px; background:#000; }
.phone-empty {
    aspect-ratio: 9 / 16; border-radius:16px; background: radial-gradient(circle at 50% 30%, #1B2440, #05070D);
    display:flex; flex-direction:column; align-items:center; justify-content:center; text-align:center;
    color: var(--muted); font-size:0.8rem; padding: 18px;
}
.phone-empty b { color: var(--text); font-size:2rem; display:block; margin-bottom:6px; }

/* Act cards */
.act-card { border-left: 3px solid var(--primary); padding: 2px 0 2px 12px; margin: 6px 0; }
.act-title { font-weight:600; font-size:0.85rem; color: var(--text); margin-bottom:2px; }
.act-text { font-size:0.84rem; color:#CBD5E1; line-height:1.5; }
.thumb-cap { font-size:0.72rem; color: var(--muted); margin: 2px 0 6px 0; }
</style>
"""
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
    return f'<span class="status-pill pill-{_e(key)}">{_e(status or "DRAFT")}</span>'


def mood_badge_html(mood: str) -> str:
    m = (mood or "contemplative").strip().lower()
    return f'<span class="mood-badge mood-{_e(m)}">🌙 {_e(m)}</span>'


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


def kpi_card_html(icon: str, value, label: str, tint: str) -> str:
    return (
        '<div class="kpi-card">'
        f'<div class="kpi-icon" style="background:{tint}">{icon}</div>'
        f'<div><div class="kpi-value">{_e(value)}</div><div class="kpi-label">{_e(label)}</div></div>'
        "</div>"
    )


def flash_now() -> None:
    """Render and clear a one-shot message stored before st.rerun()."""
    flash = st.session_state.pop("phil_flash", None)
    if flash and flash[0] in ("success", "info", "warning", "error"):
        getattr(st, flash[0])(flash[1])


def set_flash(kind: str, message: str) -> None:
    st.session_state["phil_flash"] = (kind, message)


def current_voice_cfg() -> tuple[str, str, float]:
    prov = st.session_state.get("phil_top_tts_prov", "auto")
    return (
        prov,
        st.session_state.get(f"phil_top_vid_{prov}", "") or "",
        float(st.session_state.get("phil_speech_speed", 1.05)),
    )


REVIEW_TAB = "📝 Kiểm duyệt & Xuất bản"
PODCAST_TAB = "🎙️ Podcast Tổng hợp"
PHILOSOPHY_TAB = "✨ Philosophy Shorts (Module 2)"
LOGS_TAB = "📊 Lịch sử & Thống kê"

TAB_INPUT_PREFIXES = {
    REVIEW_TAB: ("title_", "sum_", "post_", "tags_", "note_", "plat_"),
    PODCAST_TAB: ("podcast_input_",),
    PHILOSOPHY_TAB: (
        "phil_seed_topic", "phil_new_", "phil_top_", "phil_speech_speed", "phil_prev_mood",
        "p_vi_", "p_en_", "p_nar_", "p_cap_", "p_vmode_", "p_lay_", "p_sub_", "phil_plat_",
    ),
}

active_tab = st.session_state.get("dashboard_tab", REVIEW_TAB)
for tab_name, prefixes in TAB_INPUT_PREFIXES.items():
    if tab_name != active_tab:
        # Keep edits when Streamlit cleans up widgets from the hidden tab.
        for state_key in st.session_state:
            if state_key.startswith(prefixes):
                st.session_state[state_key] = st.session_state[state_key]


# ---------------------------------------------------------------------------
# Shared data (sidebar, KPI bar, tabs)
# ---------------------------------------------------------------------------
health, n8n_ok = service_health()
hdata = health.get("data") or {}
fastapi_ok = health.get("status") in ("success", "partial")
all_q = (api_get("/tools/db/review-queue", params={"limit": 100}).get("data") or {}).get("items") or []
phil_all = (api_get("/tools/philosophy/projects", params={"limit": 50}).get("data") or {}).get("projects") or []

# --- SIDEBAR ---------------------------------------------------------------
M1_STATUSES = {"PENDING_REVIEW", "APPROVED", "PUBLISHED", "REJECTED"}

with st.sidebar:
    st.markdown(
        '<div class="brand"><div class="brand-logo">🎬</div>'
        '<div><div class="brand-name">CreatorOS Studio</div>'
        '<div class="brand-sub">Multi-Agent Content Workbench</div></div></div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        '<div class="health-row">'
        f'<span>{"🟢" if fastapi_ok else "🔴"} FastAPI :8001</span><span class="sep">|</span>'
        f'<span>{"🟢" if n8n_ok else "🔴"} n8n :5678</span></div>',
        unsafe_allow_html=True,
    )
    if fastapi_ok:
        st.caption(
            f"SQLite {'✅' if hdata.get('sqlite_ok') else '❌'} · FFmpeg {'✅' if hdata.get('ffmpeg_path') else '❌'}"
            f" · Ollama {'✅' if hdata.get('ollama_ok') else '⚪'}"
        )

    if active_tab == PHILOSOPHY_TAB:
        el_probe = (api_get("/tools/philosophy/tts/voices", params={"provider": "auto"}).get("data") or {}).get(
            "elevenlabs_subscription"
        ) or {}
        if el_probe.get("configured"):
            lim_c = int(el_probe.get("character_limit") or 0)
            rem_c = int(el_probe.get("remaining_characters") or 0)
            if lim_c > 0:
                st.progress(max(0.0, min(1.0, rem_c / lim_c)), text=f"ElevenLabs: {rem_c:,} / {lim_c:,} ký tự")
            else:
                st.caption("🔋 ElevenLabs API Key đã kết nối")

    st.button("🔄 Làm mới dữ liệu", width="stretch", on_click=service_health.clear)

    st.divider()
    st.markdown('<div class="section-title">🔍 Bộ lọc nhanh</div>', unsafe_allow_html=True)
    status_filter = st.selectbox(
        "Trạng thái",
        ["ALL", "DRAFT", "RENDERING", "PENDING_REVIEW", "APPROVED", "PUBLISHED", "REJECTED"],
        index=0,
    )
    search_query = st.text_input("Tìm theo tiêu đề / hashtag", placeholder="VD: AI, Amor Fati, VnExpress...")
    max_items = st.slider("Số bài hiển thị", min_value=5, max_value=50, value=20, step=5)

    with st.expander("🔗 Truy cập nhanh"):
        st.markdown("- [n8n Workflows (5678)](http://localhost:5678)")
        st.markdown("- [FastAPI Swagger Docs (8001)](http://localhost:8001/docs)")
        st.markdown("- [DB Stats JSON](http://localhost:8001/tools/db/stats)")

# --- HEADER + KPI BAR --------------------------------------------------------
st.markdown(
    '<p class="page-title">🎬 <span>CreatorOS Studio</span></p>'
    '<p class="page-sub">Human-in-the-loop Review • Multi-Channel Publishing • Philosophy Shorts • Media & QA Analytics</p>',
    unsafe_allow_html=True,
)

_all_status = [i.get("approval_status") for i in all_q] + [p.get("status") for p in phil_all]
st.markdown(
    '<div class="kpi-bar">'
    + kpi_card_html("📦", len(_all_status), "Tổng dự án", "rgba(124,92,255,0.18)")
    + kpi_card_html("⏳", _all_status.count("PENDING_REVIEW"), "Chờ duyệt", "rgba(251,146,60,0.18)")
    + kpi_card_html("✅", _all_status.count("APPROVED"), "Đã duyệt", "rgba(20,184,166,0.18)")
    + kpi_card_html("🚀", _all_status.count("PUBLISHED"), "Đã xuất bản", "rgba(167,139,250,0.2)")
    + "</div>",
    unsafe_allow_html=True,
)

tab_review, tab_podcast, tab_phil, tab_logs = st.tabs(
    [REVIEW_TAB, PODCAST_TAB, PHILOSOPHY_TAB, LOGS_TAB],
    key="dashboard_tab",
    on_change="rerun",
)

# --- TAB 1: REVIEW & PUBLISH (Master-Detail Workspace) ---
if tab_review.open:
    with tab_review:
        if status_filter == "ALL":
            items = all_q[:max_items]
        elif status_filter in M1_STATUSES:
            queue_res = api_get("/tools/db/review-queue", params={"limit": max_items, "status": status_filter})
            items = (queue_res.get("data") or {}).get("items") or []
        else:
            items = []

        if search_query.strip():
            q = search_query.strip().lower()
            items = [
                i
                for i in items
                if q in (i.get("title") or "").lower()
                or q in (i.get("hashtags") or "").lower()
                or q in (i.get("summary") or "").lower()
            ]

        if not items:
            st.info("Chưa có nội dung nào phù hợp bộ lọc hiện tại.")
        else:
            item_ids = [i["content_id"] for i in items]
            if (
                "selected_content_id" not in st.session_state
                or st.session_state["selected_content_id"] not in item_ids
            ):
                st.session_state["selected_content_id"] = item_ids[0]

            cur_idx = item_ids.index(st.session_state["selected_content_id"])

            col_list, col_detail = st.columns([1.15, 2.85], gap="large")

            # --- LEFT PANE: Compact Article Queue ---
            with col_list:
                st.markdown(f'<div class="section-title">📋 Danh sách bài ({len(items)})</div>', unsafe_allow_html=True)
                nav1, nav2 = st.columns(2)
                if nav1.button("◀ Bài trước", disabled=(cur_idx <= 0), width="stretch"):
                    st.session_state["selected_content_id"] = item_ids[cur_idx - 1]
                    st.rerun()
                if nav2.button("Bài sau ▶", disabled=(cur_idx >= len(item_ids) - 1), width="stretch"):
                    st.session_state["selected_content_id"] = item_ids[cur_idx + 1]
                    st.rerun()

                st.caption(f"Đang xem bài **{cur_idx + 1} / {len(items)}**")

                status_icon = {
                    "PENDING_REVIEW": "🟠",
                    "APPROVED": "🟢",
                    "PUBLISHED": "🟣",
                    "REJECTED": "🔴",
                }
                with st.container(height=640, border=True):
                    for it in items:
                        it_id = it["content_id"]
                        icon = status_icon.get(it["approval_status"], "⚪")
                        is_selected = it_id == st.session_state["selected_content_id"]
                        short_title = (it["title"] or "")[:52] + ("..." if len(it["title"] or "") > 52 else "")
                        label = f"{icon} #{it_id} {short_title}"
                        if st.button(
                            label,
                            key=f"select_btn_{it_id}",
                            type="primary" if is_selected else "secondary",
                            width="stretch",
                        ):
                            st.session_state["selected_content_id"] = it_id
                            st.rerun()

            # --- RIGHT PANE: Focused Single-Article Review Workspace ---
            item = items[cur_idx]
            cid = item["content_id"]
            badge = item["approval_status"]
            media = item.get("media") or {}

            with col_detail:
                st.markdown(f"### #{cid} — {item['title']}")
                st.markdown(
                    f"{status_pill_html(badge)} <span class='muted'>run_id: <code>{_e(item.get('run_id', '-'))}</code>"
                    f" · Tạo lúc: <code>{_e(item.get('created_at', '-'))}</code></span>",
                    unsafe_allow_html=True,
                )

                # Action Bar (always visible at top of detail pane)
                act1, act2, act3, act4 = st.columns([1.4, 1.0, 1.3, 1.3])
                with act1:
                    platform_choice = st.selectbox(
                        "Kênh xuất bản",
                        ["telegram", "discord", "facebook", "youtube_shorts", "tiktok", "social_package"],
                        key=f"plat_{cid}",
                        label_visibility="collapsed",
                    )
                with act2:
                    if st.button("🔍 QA Check", key=f"qa_{cid}", width="stretch"):
                        qa_c = api_post("/tools/qa/verify-content", {"content_id": cid})
                        qa_m = api_post("/tools/qa/inspect-media", {"content_id": cid})
                        c_data = qa_c.get("data") or {}
                        m_data = qa_m.get("data") or {}
                        st.session_state[f"qa_msg_{cid}"] = (
                            f"Content QA: {'✅ PASS' if c_data.get('passed') else '⚠️ WARN'} (Score: {c_data.get('quality_score')}) | "
                            f"Media QA: {'✅ OK' if m_data.get('all_ok') else '⚠️ Thiếu/Lỗi'} ({m_data.get('checked_count', 0)} files)"
                            + (f" — Lưu ý: {'; '.join(c_data['issues'])}" if c_data.get("issues") else "")
                        )
                with act3:
                    publish_clicked = st.button(
                        f"🚀 Xuất bản ({platform_choice})",
                        key=f"pub_{cid}",
                        type="primary",
                        disabled=(badge not in ("APPROVED", "PUBLISHED")),
                        width="stretch",
                    )
                with act4:
                    reject_clicked = st.button("❌ Từ chối", key=f"rej_{cid}", width="stretch")

                if st.session_state.get(f"qa_msg_{cid}"):
                    st.info(st.session_state[f"qa_msg_{cid}"])

                d_left, d_right = st.columns([1.45, 1.0], gap="medium")

                with d_left:
                    sub_post, sub_script, sub_pod = st.tabs(
                        ["📄 Bài viết & Caption", "🎬 Kịch bản Video", "🎙️ Kịch bản Podcast"]
                    )

                    with sub_post:
                        new_title = st.text_input("Tiêu đề", value=st.session_state.get(f"title_{cid}", item["title"]), key=f"title_{cid}")
                        new_summary = st.text_area("Tóm tắt / Caption ngắn", value=st.session_state.get(f"sum_{cid}", item["summary"] or ""), height=80, key=f"sum_{cid}")
                        new_post = st.text_area("Bài viết chi tiết", value=st.session_state.get(f"post_{cid}", item["article_post"] or ""), height=230, key=f"post_{cid}")
                        new_tags = st.text_input("Hashtags", value=st.session_state.get(f"tags_{cid}", item["hashtags"] or ""), key=f"tags_{cid}")
                        note = st.text_input("Ghi chú duyệt / QA", value=st.session_state.get(f"note_{cid}", item["reviewer_note"] or ""), key=f"note_{cid}")

                        citations = item.get("citations") or []
                        if citations:
                            links_md = " • ".join(f"[Nguồn {idx}]({u})" for idx, u in enumerate(citations, start=1))
                            st.markdown(f"**Trích dẫn nguồn:** {links_md}")

                        if st.button("✅ Lưu thay đổi & Phê duyệt", key=f"app_{cid}", type="primary", width="stretch"):
                            r = api_post(
                                f"/tools/db/contents/{cid}/review",
                                {
                                    "approval_status": "APPROVED",
                                    "title": new_title,
                                    "summary": new_summary,
                                    "article_post": new_post,
                                    "hashtags": new_tags,
                                    "reviewer_note": note,
                                },
                            )
                            if r.get("status") == "success":
                                st.success("Đã phê duyệt! Sẵn sàng xuất bản.")
                                st.rerun()
                            else:
                                st.error(r.get("error"))

                    with sub_script:
                        scenes = item.get("video_script") or []
                        if scenes:
                            total_sec = sum(float(s.get("duration_sec") or 0) for s in scenes if isinstance(s, dict))
                            full_narration = "\n\n".join(
                                str(s.get("narration") or "").strip()
                                for s in scenes
                                if isinstance(s, dict) and s.get("narration")
                            )
                            word_count = len(full_narration.split())

                            m1, m2, m3 = st.columns(3)
                            m1.metric("Số cảnh", len(scenes))
                            m2.metric("Thời lượng dự kiến", f"{round(total_sec, 1)}s")
                            m3.metric("Độ dài lời đọc", f"{word_count} từ")

                            for idx, sc in enumerate(scenes, start=1):
                                if not isinstance(sc, dict):
                                    continue
                                s_no = sc.get("scene_no", idx)
                                s_dur = sc.get("duration_sec", 0)
                                s_nar = (sc.get("narration") or "").strip()
                                s_vis = (sc.get("visual_suggestion") or "").strip()
                                with st.container(border=True):
                                    st.markdown(f"**🎬 Cảnh {s_no}** &nbsp;•&nbsp; `⏱️ {s_dur}s`")
                                    st.markdown(f"**🗣️ Lời đọc:** {s_nar}")
                                    if s_vis:
                                        st.caption(f"🖼️ Gợi ý hình ảnh: {s_vis}")

                            if full_narration:
                                with st.expander("📋 Xem toàn văn lời đọc liền mạch"):
                                    st.text_area(
                                        "Lời đọc ghép từ các cảnh",
                                        value=full_narration,
                                        height=140,
                                        key=f"full_nar_{cid}",
                                    )
                        else:
                            st.info("Chưa có kịch bản chia scene.")

                    with sub_pod:
                        st.write(item.get("podcast_segment") or "Chưa có đoạn dẫn podcast.")

                with d_right:
                    video_info = media.get("video")
                    audio_info = media.get("audio")
                    sub_info = media.get("subtitle")

                    if video_info and Path(video_info["file_path"]).is_file():
                        size_mb = round((video_info.get("file_size_bytes") or 0) / (1024 * 1024), 2)
                        st.markdown(f"**🎬 Video MP4** — `{video_info.get('duration_sec', 0)}s` ({size_mb} MB)")
                        st.video(video_info["file_path"])
                    else:
                        st.info("Chưa có video MP4 cho bài viết này.")

                    if audio_info and Path(audio_info["file_path"]).is_file():
                        st.markdown(f"**🔊 Giọng đọc Audio** — `{audio_info.get('duration_sec', 0)}s`")
                        st.audio(audio_info["file_path"])

                    if sub_info and Path(sub_info["file_path"]).is_file():
                        with st.expander(f"💬 Phụ đề ({Path(sub_info['file_path']).name})"):
                            st.code(Path(sub_info["file_path"]).read_text(encoding="utf-8")[:1500], language="text")

                if reject_clicked:
                    r = api_post(
                        f"/tools/db/contents/{cid}/review",
                        {"approval_status": "REJECTED", "reviewer_note": note or "Cần chỉnh sửa lại"},
                    )
                    if r.get("status") == "success":
                        st.warning("Đã chuyển trạng thái REJECTED.")
                        st.rerun()
                    else:
                        st.error(r.get("error"))

                if publish_clicked:
                    with st.spinner(f"Đang xuất bản lên {platform_choice}..."):
                        ok, msg = trigger_publish(cid, platform_choice)
                    if ok:
                        st.success(msg)
                        st.rerun()
                    else:
                        st.error(msg)

# --- TAB 2: PODCAST STUDIO ---
if tab_podcast.open:
    with tab_podcast:
        all_contents_for_pod = all_q[:30]
        bgm_exists = (ROOT_DIR / "data" / "media" / "bgm.mp3").is_file()

        col_builder, col_episodes = st.columns([1.25, 1.75], gap="large")

        # Left: Podcast Builder
        with col_builder:
            with st.container(border=True):
                st.markdown('<div class="section-title">🎚️ Tạo tập Podcast mới</div>', unsafe_allow_html=True)
                st.caption(
                    f"Nhạc nền BGM (`data/media/bgm.mp3`): {'✅ Đã sẵn sàng (tự trộn -20dB)' if bgm_exists else '⚪ Chưa có (chỉ dùng giọng đọc)'}"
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
            st.markdown(f'<div class="section-title">🎧 Thư viện Tập Podcast ({len(podcasts)} tập)</div>', unsafe_allow_html=True)

            if not podcasts:
                st.info("Chưa có file Podcast nào trong `data/media/audio/`. Hãy tạo tập đầu tiên ở cột bên trái!")
            else:
                for idx, pod in enumerate(podcasts):
                    size_mb = round(pod.stat().st_size / (1024 * 1024), 2)
                    created_str = pd.Timestamp(pod.stat().st_mtime, unit="s", tz="Asia/Ho_Chi_Minh").strftime("%d/%m/%Y %H:%M")
                    with st.container(border=True):
                        ep_head, ep_dl, ep_del = st.columns([3.2, 1.1, 0.8])
                        with ep_head:
                            st.markdown(f"**🎙️ {pod.name}**")
                            st.caption(f"🕒 {created_str}  •  📦 `{size_mb} MB`")
                        with ep_dl:
                            st.download_button(
                                "⬇️ Tải MP3",
                                data=pod.read_bytes,
                                file_name=pod.name,
                                mime="audio/mpeg",
                                on_click="ignore",
                                key=f"dl_pod_{idx}_{pod.name}",
                                width="stretch",
                            )
                        with ep_del:
                            if st.button("🗑️", key=f"del_pod_{idx}_{pod.name}", help="Xóa file Podcast này", width="stretch"):
                                pod.unlink(missing_ok=True)
                                st.rerun()
                        st.audio(str(pod))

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
    "auto": "⚡ Auto (ElevenLabs → Gemini → Pollinations → Edge)",
    "elevenlabs": "💎 ElevenLabs (Multilingual v2)",
    "gemini_tts": "✨ Gemini 2.5 TTS",
    "pollinations_audio": "🌸 Pollinations Audio",
    "edge_tts": "🎙️ Edge-TTS (+5%, -3Hz)",
}


def _grid_chunks(seq: list, size: int = 3):
    for i in range(0, len(seq), size):
        yield seq[i : i + size]


if tab_phil.open:
    with tab_phil:
        flash_now()

        phil_items = phil_all
        if status_filter != "ALL":
            phil_items = [p for p in phil_items if p.get("status") == status_filter]
        if search_query.strip():
            _q2 = search_query.strip().lower()
            phil_items = [
                p
                for p in phil_items
                if _q2 in (p.get("title_vi") or "").lower() or _q2 in (p.get("title_en") or "").lower()
            ]

        col_queue, col_bench, col_phone = st.columns([1.1, 2.2, 1.2], gap="medium")

        # ===================== LEFT: Project Queue =====================
        create_clicked = False
        with col_queue:
            st.markdown(f'<div class="section-title">🧠 Project Queue ({len(phil_items)})</div>', unsafe_allow_html=True)

            with st.popover("➕ Tạo dự án mới", width="stretch"):
                seed_topic = st.text_input(
                    "Chủ đề gợi ý (để trống để Agent 1 tự chọn)",
                    placeholder="VD: Thuyết Cuộc Gặp Cuối Cùng, Amor Fati...",
                    key="phil_seed_topic",
                )
                new_layout = st.selectbox(
                    "Layout Preset",
                    LAYOUTS,
                    format_func=lambda x: LAYOUT_LABELS[x],
                    key="phil_new_layout",
                )
                new_sub = st.selectbox(
                    "Màu Sub Karaoke",
                    SUBS,
                    format_func=lambda x: SUB_LABELS[x],
                    key="phil_new_sub",
                )
                new_vmode = st.selectbox(
                    "Visual Mode",
                    VMODES[:4],
                    format_func=lambda x: VMODE_LABELS[x],
                    key="phil_new_vmode",
                )
                create_clicked = st.button("🚀 Chạy Agent 1 (WF-P01)", type="primary", width="stretch")

            if not phil_items:
                st.info("Chưa có dự án phù hợp. Bấm **➕ Tạo dự án mới** để bắt đầu!")
                p_idx = -1
            else:
                p_ids = [p["project_id"] for p in phil_items]
                if "selected_phil_id" not in st.session_state or st.session_state["selected_phil_id"] not in p_ids:
                    st.session_state["selected_phil_id"] = p_ids[0]
                p_idx = p_ids.index(st.session_state["selected_phil_id"])

                pn1, pn2 = st.columns(2)
                if pn1.button("◀ Trước", key="phil_prev", disabled=(p_idx <= 0), width="stretch"):
                    st.session_state["selected_phil_id"] = p_ids[p_idx - 1]
                    st.rerun()
                if pn2.button("Sau ▶", key="phil_next", disabled=(p_idx >= len(p_ids) - 1), width="stretch"):
                    st.session_state["selected_phil_id"] = p_ids[p_idx + 1]
                    st.rerun()
                st.caption(f"Đang xem **{p_idx + 1} / {len(p_ids)}**")

                with st.container(height=600, border=False):
                    for pr in phil_items:
                        pid_i = pr["project_id"]
                        is_active = pid_i == st.session_state["selected_phil_id"]
                        with st.container(key=f"pcard_active_{pid_i}" if is_active else f"pcard_{pid_i}"):
                            st.markdown(
                                f'<div class="pcard-title">#{pid_i} · {_e(pr.get("title_vi"))}</div>'
                                f'<div class="pcard-sub">{_e(pr.get("title_en"))}</div>'
                                f'{status_pill_html(pr.get("status"))}{mood_badge_html(pr.get("mood"))}',
                                unsafe_allow_html=True,
                            )
                            if st.button(
                                "▶ Đang xem" if is_active else "Mở dự án",
                                key=f"phil_sel_{pid_i}",
                                type="primary" if is_active else "secondary",
                                width="stretch",
                            ):
                                st.session_state["selected_phil_id"] = pid_i
                                st.rerun()

        # ===================== MIDDLE + RIGHT: only when a project is selected =====================
        rerender_clicked = approve_clicked = phil_pub_clicked = qa_clicked = False
        if p_idx >= 0:
            proj = phil_items[p_idx]
            pid = proj["project_id"]
            p_status = proj["status"]
            tts_used = proj.get("tts_provider_used") or ""
            tts_voice = proj.get("tts_voice_used") or ""
            sb_data = proj.get("storyboard") if isinstance(proj.get("storyboard"), dict) else {}
            segs = proj.get("segments") or []

            # ---------------- MIDDLE: Creative Workbench ----------------
            with col_bench:
                tts_badge = provider_badge_html(tts_used) if tts_used else '<span class="prov-badge">TTS: chờ tạo</span>'
                st.markdown(f"### #{pid} — {_e(proj['title_vi'])}")
                st.markdown(
                    f"<span class='muted'>{_e(proj['title_en'])}</span><br>"
                    f"{status_pill_html(p_status)}{mood_badge_html(proj['mood'])}{tts_badge}"
                    f"<span class='mood-badge'>{_e(LAYOUT_LABELS.get(proj['layout_preset'], proj['layout_preset']))}</span>",
                    unsafe_allow_html=True,
                )

                tab_script, tab_story, tab_voice = st.tabs(
                    ["📝 Kịch bản 4 hồi", "🎞️ Storyboard & Visual", "🎙️ Giọng đọc & Âm thanh"]
                )

                # ---- 📝 Script tab ----
                with tab_script:
                    hook_line = proj.get("hook_voice_line") or ""
                    teasers = proj.get("hook_teasers") or []
                    with st.container(border=True):
                        st.markdown('<div class="act-title">⚡ Hook — Slot Machine</div>', unsafe_allow_html=True)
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

                    st.markdown('<div class="section-title">✏️ Chỉnh sửa trực tiếp</div>', unsafe_allow_html=True)
                    te1, te2 = st.columns(2)
                    ed_vi = te1.text_input("Tiêu đề Tiếng Việt", value=st.session_state.get(f"p_vi_{pid}", proj["title_vi"]), key=f"p_vi_{pid}")
                    ed_en = te2.text_input("Tiêu đề Tiếng Anh", value=st.session_state.get(f"p_en_{pid}", proj["title_en"]), key=f"p_en_{pid}")
                    ed_nar = st.text_area("Lời bình đầy đủ (4 hồi)", value=st.session_state.get(f"p_nar_{pid}", proj["full_narration"] or ""), height=190, key=f"p_nar_{pid}")
                    ed_cap = st.text_area("Social Caption & Hashtags", value=st.session_state.get(f"p_cap_{pid}", proj["social_caption"] or ""), height=80, key=f"p_cap_{pid}")

                # ---- 🎞️ Storyboard tab ----
                with tab_story:
                    cur_vmode = sb_data.get("visual_provider_mode", "hybrid")
                    sv1, sv2 = st.columns([1.6, 1.0])
                    ed_vmode = sv1.selectbox(
                        "Visual Provider Mode",
                        VMODES,
                        index=VMODES.index(cur_vmode) if cur_vmode in VMODES else 0,
                        format_func=lambda x: VMODE_LABELS[x],
                        key=f"p_vmode_{pid}",
                    )
                    with sv2:
                        st.write("")
                        st.write("")
                        fetch_vis_clicked = st.button("🔄 Fetch lại Visual", key=f"p_fetch_vis_{pid}", width="stretch")

                    prov_sum = sb_data.get("provider_summary") or {}
                    if prov_sum:
                        st.markdown(
                            "<span class='muted'>Nguồn ảnh thực tế:</span> "
                            + "".join(f"{provider_badge_html(k)}<span class='muted'>×{v}&nbsp;&nbsp;</span>" for k, v in prov_sum.items()),
                            unsafe_allow_html=True,
                        )

                    hook_imgs = [p for p in (sb_data.get("hook_images") or sb_data.get("hook_frames") or []) if Path(p).is_file()]
                    hook_teasers_sb = sb_data.get("hook_teasers") or teasers
                    title_img = sb_data.get("title_card_image") or sb_data.get("title_card_path") or ""
                    sb_scenes = sb_data.get("scenes") or []

                    if not (hook_imgs or sb_scenes):
                        st.info("Chưa có Storyboard — bấm **🔄 Fetch lại Visual** để tải ảnh cho Intro và thân bài.")

                    if hook_imgs:
                        st.markdown('<div class="section-title">⚡ Hook Montage</div>', unsafe_allow_html=True)
                        for row_imgs in _grid_chunks(list(enumerate(hook_imgs)), 3):
                            gcols = st.columns(3)
                            for gcol, (hi, hp) in zip(gcols, row_imgs):
                                with gcol:
                                    st.image(hp, width="stretch")
                                    cap = hook_teasers_sb[hi] if hi < len(hook_teasers_sb) else ""
                                    st.markdown(f'<div class="thumb-cap">#{hi + 1} · {_e(cap)}</div>', unsafe_allow_html=True)

                    if title_img and Path(title_img).is_file():
                        st.markdown('<div class="section-title">🏷️ Title Card</div>', unsafe_allow_html=True)
                        tc_a, tc_b = st.columns([1, 2])
                        with tc_a:
                            st.image(title_img, width="stretch")
                        with tc_b:
                            st.markdown(
                                f"<div class='act-title'>{_e(proj['title_vi']).upper()}</div>"
                                f"<div class='act-text'>{_e(proj['title_en']).upper()}</div>",
                                unsafe_allow_html=True,
                            )

                    if sb_scenes:
                        st.markdown('<div class="section-title">🎬 Các cảnh thân bài</div>', unsafe_allow_html=True)
                        for row_sc in _grid_chunks(sb_scenes, 3):
                            gcols = st.columns(3)
                            for gcol, sc in zip(gcols, row_sc):
                                sc_no = int(sc.get("scene_no") or 0)
                                apath = sc.get("asset_path") or sc.get("image_path") or ""
                                with gcol:
                                    if apath and Path(apath).is_file():
                                        if (sc.get("media_type") == "video") or Path(apath).suffix.lower() in (".mp4", ".mov", ".webm"):
                                            st.video(apath)
                                        else:
                                            st.image(apath, width="stretch")
                                    else:
                                        st.markdown('<div class="phone-empty" style="aspect-ratio:9/16"><b>🖼️</b>Thiếu ảnh</div>', unsafe_allow_html=True)
                                    st.markdown(
                                        f'{provider_badge_html(sc.get("provider_used"))}'
                                        f'<span class="mood-badge">Hồi {_e(sc.get("act", ""))} · {_e(sc.get("media_type", "image"))}</span>',
                                        unsafe_allow_html=True,
                                    )
                                    if st.button("🔄 Đổi ảnh", key=f"p_swap_scene_{pid}_{sc_no}", width="stretch"):
                                        with st.spinner(f"Đang tìm ảnh mới cho cảnh {sc_no}..."):
                                            sw = api_post(
                                                "/tools/philosophy/assets/replace-scene",
                                                {"project_id": pid, "scene_no": sc_no, "visual_provider_mode": ed_vmode},
                                                timeout=120,
                                            )
                                        if sw.get("status") == "success":
                                            set_flash("success", f"Đã đổi ảnh cảnh {sc_no} ({sw['data'].get('provider_used')}). Bấm 🎬 Render lại để áp dụng.")
                                            st.rerun()
                                        else:
                                            st.error(sw.get("error"))

                    if fetch_vis_clicked:
                        with st.spinner(f"Đang fetch visual theo chế độ `{ed_vmode}`..."):
                            fr = api_post(
                                "/tools/philosophy/assets/fetch",
                                {"project_id": pid, "visual_provider_mode": ed_vmode},
                                timeout=240,
                            )
                        if fr.get("status") == "success":
                            set_flash("success", f"Đã cập nhật Storyboard ({fr['data'].get('provider_summary')})!")
                            st.rerun()
                        else:
                            st.error(fr.get("error"))

                # ---- 🎙️ Voice & Audio tab ----
                with tab_voice:
                    vc1, vc2 = st.columns([1.2, 1.5])
                    sel_tts_prov = vc1.selectbox(
                        "Nguồn giọng",
                        list(TTS_PROV_LABELS.keys()),
                        format_func=lambda x: TTS_PROV_LABELS[x],
                        key="phil_top_tts_prov",
                    )
                    vcat_data = api_get("/tools/philosophy/tts/voices", params={"provider": sel_tts_prov}).get("data") or {}
                    voice_list = vcat_data.get("voices") or [
                        {"voice_id": "Aoede", "name": "Aoede", "description": "Nữ trầm ấm, sâu lắng", "preview_url": ""}
                    ]
                    el_sub = vcat_data.get("elevenlabs_subscription") or {}
                    voice_map = {v["voice_id"]: v for v in voice_list if v.get("voice_id")}
                    voice_ids = list(voice_map.keys()) or ["Aoede"]
                    sel_voice_id = vc2.selectbox(
                        "Chọn giọng đọc",
                        voice_ids,
                        format_func=lambda vid: f"{voice_map[vid].get('name', vid)} — {voice_map[vid].get('description', '')}"
                        if vid in voice_map
                        else vid,
                        key=f"phil_top_vid_{sel_tts_prov}",
                    )

                    vs1, vs2, vs3 = st.columns([1.5, 1.0, 1.0])
                    sel_speech_speed = vs1.slider(
                        "Tốc độ đọc",
                        min_value=0.85,
                        max_value=1.25,
                        value=1.05,
                        step=0.05,
                        format="%.2fx",
                        key="phil_speech_speed",
                    )
                    prev_mood = vs2.selectbox(
                        "Mood nghe thử",
                        ["melancholic", "contemplative", "hopeful", "stoic"],
                        index=["melancholic", "contemplative", "hopeful", "stoic"].index(proj["mood"])
                        if proj["mood"] in ("melancholic", "contemplative", "hopeful", "stoic")
                        else 0,
                        key="phil_prev_mood",
                    )
                    with vs3:
                        st.write("")
                        st.write("")
                        preview_clicked = st.button("🔊 Nghe thử giọng", key="phil_btn_preview_voice", width="stretch")

                    if el_sub.get("configured"):
                        rem_c = int(el_sub.get("remaining_characters") or 0)
                        lim_c = int(el_sub.get("character_limit") or 0)
                        if lim_c > 0:
                            st.progress(max(0.0, min(1.0, rem_c / lim_c)), text=f"🔋 ElevenLabs còn lại: {rem_c:,} / {lim_c:,} ký tự")

                    free_prev_clicked = False
                    if (voice_map.get(sel_voice_id) or {}).get("preview_url"):
                        if st.button("🆓 Nghe mẫu gốc ElevenLabs (0 credit)", key="phil_btn_free_el_prev"):
                            free_prev_clicked = True

                    if preview_clicked or free_prev_clicked:
                        with st.spinner("Đang chuẩn bị mẫu giọng nghe thử (ưu tiên Cache 0 credit)..."):
                            pr_res = api_post(
                                "/tools/philosophy/tts/preview",
                                {
                                    "provider": sel_tts_prov,
                                    "voice_id": sel_voice_id,
                                    "mood": prev_mood,
                                    "speech_speed": sel_speech_speed,
                                    "use_free_preview_url": free_prev_clicked,
                                },
                                timeout=90,
                            )
                        if pr_res.get("status") == "success":
                            st.session_state["phil_voice_preview"] = pr_res.get("data") or {}
                        else:
                            st.error(pr_res.get("error") or "Không thể tạo mẫu nghe thử.")

                    prev_state = st.session_state.get("phil_voice_preview")
                    if isinstance(prev_state, dict) and (prev_state.get("audio_path") or prev_state.get("preview_url")):
                        cache_tag = "⚡ Từ Cache / 0 credit" if prev_state.get("cached") else "✨ Mới tạo & đã lưu Cache"
                        fb_note = f" | ⚠️ Fallback: `{prev_state['fallback_reason']}`" if prev_state.get("fallback_reason") else ""
                        st.markdown(
                            f"{provider_badge_html(prev_state.get('tts_provider_used'))}"
                            f"<span class='muted'>{_e(prev_state.get('voice_id_used'))} — {cache_tag}{fb_note}</span>",
                            unsafe_allow_html=True,
                        )
                        if prev_state.get("preview_url"):
                            st.audio(prev_state["preview_url"])
                        elif prev_state.get("audio_path") and Path(prev_state["audio_path"]).is_file():
                            st.audio(prev_state["audio_path"])

                    st.divider()
                    lc1, lc2 = st.columns(2)
                    ed_lay = lc1.selectbox(
                        "Layout Preset",
                        LAYOUTS,
                        index=LAYOUTS.index(proj["layout_preset"]) if proj["layout_preset"] in LAYOUTS else 0,
                        format_func=lambda x: LAYOUT_LABELS[x],
                        key=f"p_lay_{pid}",
                    )
                    ed_sub = lc2.selectbox(
                        "Màu Sub Karaoke",
                        SUBS,
                        index=SUBS.index(proj["subtitle_style"]) if proj["subtitle_style"] in SUBS else 0,
                        format_func=lambda x: SUB_LABELS[x],
                        key=f"p_sub_{pid}",
                    )

                    regen_tts_clicked = st.button("🎙️ Tạo lại giọng đọc", key=f"p_regen_tts_{pid}", type="primary", width="stretch")
                    ap = Path(proj.get("voice_path") or "")
                    if ap.is_file():
                        st.markdown(
                            f"<span class='muted'>Giọng đọc hiện tại</span> {provider_badge_html(tts_used)}"
                            f"<span class='muted'>{_e(tts_voice)}</span>",
                            unsafe_allow_html=True,
                        )
                        st.audio(str(ap))

                    if regen_tts_clicked:
                        if ed_nar.strip() and ed_nar.strip() != (proj.get("full_narration") or "").strip():
                            api_post(
                                f"/tools/philosophy/projects/{pid}/review",
                                {"status": p_status, "full_narration": ed_nar.strip()},
                            )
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

            # ---------------- RIGHT: Phone Preview & Actions ----------------
            with col_phone:
                st.markdown('<div class="section-title">📱 Phone Preview</div>', unsafe_allow_html=True)
                vp = Path(proj.get("video_path") or "")
                with st.container(key="phone_frame"):
                    if vp.is_file():
                        st.video(str(vp))
                    else:
                        st.markdown(
                            '<div class="phone-empty"><b>🎬</b>Chưa có video .mp4<br>Bấm <b style="font-size:.9rem;display:inline">Render lại</b> hoặc chạy WF-P05</div>',
                            unsafe_allow_html=True,
                        )
                if vp.is_file():
                    st.markdown(
                        f"<div class='muted' style='text-align:center'>⏱️ {proj.get('duration_sec', 0)}s</div>",
                        unsafe_allow_html=True,
                    )

                rerender_clicked = st.button("🎬 Render lại", key=f"phil_ren_{pid}", width="stretch")

                qa_clicked = st.button("🔍 QA Check", key=f"phil_qa_{pid}", width="stretch")
                if qa_clicked:
                    if proj.get("video_path"):
                        qa_r = api_post("/tools/qa/inspect-media", {"file_path": proj["video_path"]})
                        qd = qa_r.get("data") or {}
                        dur_qa = (qd.get("assets") or [{}])[0].get("duration_sec", 0)
                        st.session_state[f"phil_qa_msg_{pid}"] = (bool(qd.get("all_ok")), f"{dur_qa}s")
                    else:
                        st.session_state[f"phil_qa_msg_{pid}"] = (False, "chưa có video")
                qa_state = st.session_state.get(f"phil_qa_msg_{pid}")
                if qa_state:
                    ok_qa, qa_detail = qa_state
                    st.markdown(
                        f'<span class="status-pill {"pill-approved" if ok_qa else "pill-fail"}">'
                        f'{"✅ QA PASS" if ok_qa else "⚠️ QA FAIL"} · {_e(qa_detail)}</span>',
                        unsafe_allow_html=True,
                    )

                approve_clicked = st.button("✅ Duyệt bài", key=f"p_app_{pid}", width="stretch")

                p_plat = st.selectbox(
                    "Kênh xuất bản",
                    ["telegram", "tiktok", "youtube_shorts", "facebook", "discord", "social_package"],
                    key=f"phil_plat_{pid}",
                    label_visibility="collapsed",
                )
                phil_pub_clicked = st.button(
                    f"🚀 Xuất bản WF-06 ({p_plat})",
                    key=f"phil_pub_{pid}",
                    type="primary",
                    disabled=(p_status not in ("APPROVED", "PUBLISHED")),
                    width="stretch",
                )
                if p_status not in ("APPROVED", "PUBLISHED"):
                    st.caption("Cần ✅ Duyệt bài trước khi xuất bản.")

                assp = Path(proj.get("ass_path") or "")
                if assp.is_file():
                    with st.expander(f"💬 Phụ đề Karaoke ({assp.name})"):
                        st.code(assp.read_text(encoding="utf-8")[:1500], language="text")

                # ---- action handlers (right column) ----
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

                if rerender_clicked:
                    prev_applied_spd = st.session_state.get(f"phil_applied_speed_{pid}")
                    if prev_applied_spd is not None and abs(prev_applied_spd - sel_speech_speed) >= 0.01:
                        with st.spinner(f"Cập nhật tốc độ giọng đọc {sel_speech_speed:.2f}x & đồng bộ phụ đề..."):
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

        # ===================== Create-project handler (needs voice cfg from session) =====================
        if create_clicked:
            c_prov, c_vid, c_spd = current_voice_cfg()
            triggered_n8n = False
            try:
                wh_r = requests.post(
                    N8N_PHILOSOPHY_WEBHOOK,
                    json={
                        "seed_topic": (seed_topic or "").strip(),
                        "layout_preset": new_layout,
                        "subtitle_style": new_sub,
                        "visual_provider_mode": new_vmode,
                        "tts_provider": c_prov,
                        "voice_id": c_vid,
                        "speech_speed": c_spd,
                    },
                    timeout=15,
                )
                if wh_r.status_code in (200, 201):
                    triggered_n8n = True
                    set_flash("success", "Đã kích hoạt chuỗi WF-P01 → WF-P05 trên n8n!")
                    st.rerun()
            except requests.RequestException:
                pass
            if not triggered_n8n:
                # Fallback: create DRAFT directly in SQLite so user can run WF-P02..P05 or edit
                res = api_post(
                    "/tools/philosophy/topics",
                    {
                        "title_vi": (seed_topic or "").strip() or "Thuyết Cuộc Gặp Cuối Cùng",
                        "title_en": "Philosophy Reflection",
                        "layout_preset": new_layout,
                        "subtitle_style": new_sub,
                    },
                )
                if res.get("status") == "success":
                    set_flash(
                        "info",
                        f"WF-P01 webhook chưa bật Active — đã tạo DRAFT #{res['data']['project_id']}. "
                        "Bạn có thể bật Active WF-P01 hoặc chạy WF-P02 trên n8n!",
                    )
                    st.rerun()
                else:
                    st.error(res.get("error"))


# --- TAB 4: ANALYTICS & LOGS ---
if tab_logs.open:
    with tab_logs:
        stats = (api_get("/tools/db/stats").get("data")) or {}
        st.markdown(
            '<div class="kpi-bar" style="grid-template-columns: repeat(6, minmax(0,1fr));">'
            + kpi_card_html("🔁", stats.get("workflow_runs", 0), "Workflow Runs", "rgba(91,140,255,0.18)")
            + kpi_card_html("📰", stats.get("articles_raw", 0), "Tin thô (RSS)", "rgba(148,163,184,0.18)")
            + kpi_card_html("🎯", stats.get("articles_selected", 0), "Tin đã chọn", "rgba(251,146,60,0.18)")
            + kpi_card_html("🤖", stats.get("contents", 0), "Nội dung AI", "rgba(124,92,255,0.18)")
            + kpi_card_html("🎞️", stats.get("media_assets", 0), "Media Assets", "rgba(20,184,166,0.18)")
            + kpi_card_html("🚀", stats.get("publish_logs", 0), "Đã xuất bản", "rgba(167,139,250,0.2)")
            + "</div>",
            unsafe_allow_html=True,
        )

        if all_q:
            st.markdown('<div class="section-title">📈 Phân bổ trạng thái nội dung</div>', unsafe_allow_html=True)
            counts = Counter(i["approval_status"] for i in all_q)
            chart_df = pd.DataFrame(
                {"Trạng thái": list(counts.keys()), "Số lượng": list(counts.values())}
            ).set_index("Trạng thái")
            with st.container(border=True):
                st.bar_chart(chart_df, color="#7C5CFF")

        st.markdown('<div class="section-title">📜 Lịch sử chạy Workflow</div>', unsafe_allow_html=True)
        runs = (api_get("/tools/db/runs", params={"limit": 30}).get("data") or {}).get("runs") or []
        if runs:
            st.dataframe(runs, width="stretch", hide_index=True)
        else:
            st.info("Chưa có lịch sử chạy.")

        st.markdown('<div class="section-title">🚀 Lịch sử Xuất bản (Publish Logs)</div>', unsafe_allow_html=True)
        plogs = (api_get("/tools/db/publish-logs", params={"limit": 30}).get("data") or {}).get("logs") or []
        if plogs:
            st.dataframe(plogs, width="stretch", hide_index=True)
        else:
            st.info("Chưa có bài nào được xuất bản.")
