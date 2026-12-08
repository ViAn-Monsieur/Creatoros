"""FastAPI router for Module 2 (Philosophy Shorts) — Visual Director & Multi-Provider Asset Agent.

Provides:
- POST /tools/philosophy/assets/fetch:
  1. Orchestrates 4 visual providers (gemini_imagen, flux_pollinations, pexels, pixabay)
     for Body scenes via VisualProviderManager.
  2. Prepares 8-10 real artistic high-contrast `hook_images` in parallel (Pollinations FLUX /
     Pixabay / Pexels) and 1 symbolic Hero `title_card_image` (Gemini Imagen / Pollinations / Stock).
  3. Zero-monochrome fallback: if any API fails or runs offline, extracts keyframes from body
     B-roll videos / body images / `data/media/images/` (verified non-monochrome via ImageStat)
     so Intro NEVER uses plain single-color backgrounds.
  4. Exports `hook_images[]`, `hook_teasers[]`, `title_card_image`, and `scenes[]` into `storyboard.json`.
"""

import hashlib
import json
import logging
import math
import os
import random
import subprocess
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from PIL import Image, ImageDraw, ImageEnhance, ImageOps, ImageStat
from pydantic import BaseModel, Field

from app.db.database import get_connection
from app.tools.philosophy_project_files import project_file_operation
from app.tools.visual_providers import VisualProviderManager

logger = logging.getLogger("creatoros.philosophy_visual")

router = APIRouter(tags=["Module 2: Philosophy Visuals"])

_TOOLS_DIR = Path(__file__).resolve().parents[2]
_MEDIA_ROOT = _TOOLS_DIR.parent / "data" / "media"
_SHARED_IMG_DIR = _MEDIA_ROOT / "images"
_PHIL_ROOT = _MEDIA_ROOT / "philosophy"
_PHIL_IMG = _PHIL_ROOT / "images"
_PHIL_SB = _PHIL_ROOT / "storyboards"

for _d in (_PHIL_IMG, _PHIL_SB):
    _d.mkdir(parents=True, exist_ok=True)

# 10 surreal, high-contrast, diverse-palette cinematic motifs for the Hook Flash Montage
HOOK_ART_MOTIFS: list[tuple[str, list[str]]] = [
    (
        "surreal golden wheat field swaying under dramatic amber sunset clouds, tiny lone silhouette, 35mm film photography, high contrast, vertical 9:16",
        ["golden wheat field", "sunset meadow"],
    ),
    (
        "lone free diver suspended in deep cobalt blue ocean abyss with piercing sunbeams from water surface, dramatic underwater photography, vertical 9:16",
        ["underwater sunbeams", "deep ocean diver"],
    ),
    (
        "mysterious human silhouette standing against glowing crimson red dusk horizon and mist, high contrast chiaroscuro cinema, vertical 9:16",
        ["red sunset silhouette", "crimson sky"],
    ),
    (
        "vast starry Milky Way galaxy night sky glowing over dark desert sand dunes, cosmic solitude, crisp contrast astrophotography, vertical 9:16",
        ["starry night sky", "milky way desert"],
    ),
    (
        "antique brass hourglass with glowing golden sand grains falling in dark moody wooden study, dramatic rim light macro cinema, vertical 9:16",
        ["hourglass sand", "vintage clock"],
    ),
    (
        "solitary white lighthouse beam cutting through stormy teal sea waves at twilight, dramatic moody film photography, vertical 9:16",
        ["lighthouse storm", "ocean waves dusk"],
    ),
    (
        "golden morning sunbeams piercing misty ancient emerald pine forest with floating dust motes, cinematic nature photography, vertical 9:16",
        ["forest sunbeams", "misty trees"],
    ),
    (
        "rain-soaked glass window at midnight reflecting vibrant neon city bokeh lights, melancholic Wong Kar-wai 35mm film aesthetic, vertical 9:16",
        ["rain window night", "city bokeh"],
    ),
    (
        "lone wanderer standing on high mountain ridge above a sea of clouds at dawn, indigo and warm gold contrast, vertical 9:16",
        ["mountain clouds dawn", "ridge hiker"],
    ),
    (
        "ancient weathered stone archway opening onto a mirror-still alpine lake reflecting twilight stars, surreal poetic cinema, vertical 9:16",
        ["mirror lake twilight", "stone arch"],
    ),
]

# Distinct film color-grade tints applied when deriving fallback frames from real photos/keyframes
FILM_GRADE_TINTS: list[tuple[tuple[float, float, float], float]] = [
    ((1.12, 0.96, 0.78), 1.22),  # Golden wheat / amber sunset
    ((0.76, 0.94, 1.22), 1.25),  # Deep cobalt ocean
    ((1.24, 0.80, 0.78), 1.26),  # Crimson dusk
    ((0.84, 0.88, 1.18), 1.20),  # Midnight indigo stars
    ((1.14, 1.02, 0.82), 1.18),  # Vintage brass / hourglass
    ((0.80, 1.06, 1.08), 1.22),  # Stormy emerald teal
    ((0.92, 1.12, 0.88), 1.20),  # Misty forest gold-green
    ((1.08, 0.86, 1.14), 1.24),  # Neon rain magenta-teal
    ((1.06, 0.98, 1.12), 1.20),  # Dawn ridge pastel
    ((0.88, 0.96, 1.14), 1.22),  # Alpine twilight
]


class ToolEnvelope(BaseModel):
    status: str = "success"
    tool_name: str
    execution_ms: int
    data: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None


class FetchAssetsRequest(BaseModel):
    project_id: int
    style_bible: str = Field(
        default="35mm film photography, melancholic moody lighting, muted teal and warm sunset tones, poetic silhouette, soft grain, vertical 9:16"
    )
    visual_prompts: list[str] = Field(default_factory=list)
    visual_provider_mode: str | None = Field(
        default=None,
        description="hybrid | ai_only | stock_only | round_robin | local_art",
    )
    source: str | None = Field(
        default=None,
        description="Backward-compatible alias: auto | hybrid | stock | ai | local_art",
    )


def get_visual_provider_manager() -> VisualProviderManager:
    """Factory for VisualProviderManager (easily mockable in unit tests)."""
    return VisualProviderManager()


def _resolve_provider_mode(payload: FetchAssetsRequest) -> str:
    if payload.visual_provider_mode:
        return payload.visual_provider_mode.strip().lower()
    if payload.source:
        alias = payload.source.strip().lower()
        mapping = {
            "local_art": "local_art",
            "ai": "ai_only",
            "stock": "stock_only",
            "auto": os.getenv("VISUAL_PROVIDER_MODE", "hybrid"),
        }
        return mapping.get(alias, alias)
    return os.getenv("VISUAL_PROVIDER_MODE", "hybrid").strip().lower()


def is_rich_non_monochrome_image(img_path: Path, min_stddev: float = 16.0) -> bool:
    """Verify an image exists, is valid, and is NOT a solid/flat single-color frame."""
    if not img_path.is_file() or img_path.stat().st_size < 2048:
        return False
    try:
        with Image.open(img_path) as im:
            rgb = im.convert("RGB")
            if rgb.size[0] < 240 or rgb.size[1] < 240:
                return False
            stat = ImageStat.Stat(rgb)
            avg_std = sum(stat.stddev) / 3.0
            if avg_std < min_stddev:
                return False
            colors = rgb.resize((64, 64)).getcolors(maxcolors=4096)
            if colors is not None and len(colors) < 60:
                return False
        return True
    except Exception:
        return False


def _extract_keyframes_from_videos(video_paths: list[Path], project_id: int) -> list[Path]:
    """Extract crisp photographic keyframes from downloaded B-roll MP4s for fallback pool."""
    extracted: list[Path] = []
    timestamps = ["0.35", "1.10", "2.00"]
    kf_idx = 1
    for vp in video_paths:
        if not vp.is_file():
            continue
        for ts in timestamps:
            out_kf = _PHIL_IMG / f"proj_{project_id}_broll_kf_{kf_idx:02d}.jpg"
            kf_idx += 1
            proc = subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-ss",
                    ts,
                    "-i",
                    str(vp),
                    "-frames:v",
                    "1",
                    "-q:v",
                    "3",
                    str(out_kf),
                ],
                capture_output=True,
                timeout=20,
                check=False,
            )
            if proc.returncode == 0 and is_rich_non_monochrome_image(out_kf):
                extracted.append(out_kf)
    return extracted


def _collect_real_fallback_pool(
    project_id: int,
    body_images: list[Path],
    body_videos: list[Path],
    fetched_hooks: list[Path],
) -> list[Path]:
    """Assemble real photographic/AI/keyframe images so Intro never uses plain backgrounds."""
    pool: list[Path] = []
    seen_paths: set[str] = set()

    def _add(p: Path) -> None:
        key = str(p.resolve())
        if key not in seen_paths and is_rich_non_monochrome_image(p):
            seen_paths.add(key)
            pool.append(p)

    for p in body_images:
        _add(p)
    for kf in _extract_keyframes_from_videos(body_videos, project_id):
        _add(kf)
    for p in fetched_hooks:
        _add(p)

    # Check existing clean scene images in data/media/philosophy/images/
    if _PHIL_IMG.is_dir():
        for p in sorted(_PHIL_IMG.glob("proj_*_scene_*.jpg"), reverse=True)[:16]:
            _add(p)

    # Check real article photographs in data/media/images/
    if _SHARED_IMG_DIR.is_dir():
        for p in sorted(_SHARED_IMG_DIR.glob("*.jpg"), reverse=True)[:24]:
            _add(p)
        for p in sorted(_SHARED_IMG_DIR.glob("*.png"), reverse=True)[:12]:
            _add(p)

    return pool


def _derive_distinct_art_frame(src_path: Path, out_path: Path, variant_idx: int) -> Path:
    """Create a center-cropped 720x1280 high-contrast cinematic variant from a real source photo."""
    rgb_mult, contrast_factor = FILM_GRADE_TINTS[variant_idx % len(FILM_GRADE_TINTS)]
    with Image.open(src_path) as im:
        rgb = im.convert("RGB")
        # Slight varied crop offset + optional horizontal mirror on odd variants for visual diversity
        if variant_idx % 2 == 1:
            rgb = ImageOps.mirror(rgb)
        sw, sh = rgb.size
        tw, th = 720, 1280
        zoom = 1.0 + 0.04 * (variant_idx % 4)
        scale = max(tw / sw, th / sh) * zoom
        nw, nh = max(tw, int(sw * scale)), max(th, int(sh * scale))
        resized = rgb.resize((nw, nh), Image.Resampling.LANCZOS)

        max_dx = max(0, nw - tw)
        max_dy = max(0, nh - th)
        left = int(max_dx * ((variant_idx * 37 % 100) / 100.0))
        top = int(max_dy * ((variant_idx * 53 % 100) / 100.0))
        cropped = resized.crop((left, top, left + tw, top + th))

        r_ch, g_ch, b_ch = cropped.split()
        r_ch = r_ch.point(lambda v: min(255, int(v * rgb_mult[0])))
        g_ch = g_ch.point(lambda v: min(255, int(v * rgb_mult[1])))
        b_ch = b_ch.point(lambda v: min(255, int(v * rgb_mult[2])))
        graded = Image.merge("RGB", (r_ch, g_ch, b_ch))
        graded = ImageEnhance.Contrast(graded).enhance(contrast_factor)
        graded.save(str(out_path), format="JPEG", quality=92)
    return out_path


def _synthesize_surreal_landscape_emergency(seed_idx: int, out_path: Path, width: int = 720, height: int = 1280) -> Path:
    """Last-resort offline multi-layer landscape (sky + celestial sun/moon + 3 mountain ridges + lake reflection + stars).

    Only used when running in a completely empty temp directory with zero network and zero local photos.
    Produces high spatial variance (stddev > 35, >1000 colors) — never a single-color background.
    """
    palettes = [
        ((18, 24, 52), (218, 122, 48), (255, 214, 120), (14, 18, 30)),
        ((8, 34, 68), (24, 128, 168), (185, 242, 255), (6, 18, 36)),
        ((38, 10, 22), (196, 46, 52), (255, 168, 120), (18, 8, 14)),
        ((10, 14, 34), (58, 72, 132), (240, 246, 255), (8, 10, 20)),
    ]
    sky_top, sky_horizon, sun_col, ridge_base = palettes[seed_idx % len(palettes)]
    rng = random.Random(seed_idx * 9973 + 42)

    img = Image.new("RGB", (width, height), sky_top)
    draw = ImageDraw.Draw(img)
    horizon_y = int(height * 0.58)

    # Sky gradient
    for y in range(horizon_y):
        t = (y / max(1, horizon_y)) ** 1.3
        col = tuple(int(sky_top[c] + (sky_horizon[c] - sky_top[c]) * t) for c in range(3))
        draw.line([(0, y), (width, y)], fill=col)

    # Stars in upper sky
    for _ in range(140):
        sx = rng.randint(4, width - 5)
        sy = rng.randint(4, int(horizon_y * 0.72))
        br = rng.randint(170, 255)
        r_s = 1 if rng.random() < 0.8 else 2
        draw.ellipse([(sx - r_s, sy - r_s), (sx + r_s, sy + r_s)], fill=(br, br, min(255, br + 15)))

    # Celestial sun / moon disc + halo
    cx = int(width * (0.28 + 0.44 * ((seed_idx * 29) % 10) / 10.0))
    cy = int(horizon_y * (0.55 + 0.25 * ((seed_idx * 17) % 10) / 10.0))
    sun_r = 68 + (seed_idx % 4) * 14
    for halo in range(sun_r * 3, sun_r, -8):
        alpha_t = 1.0 - (halo - sun_r) / (sun_r * 2)
        hc = tuple(min(255, int(sky_horizon[c] * (1 - alpha_t * 0.5) + sun_col[c] * (alpha_t * 0.5))) for c in range(3))
        draw.ellipse([(cx - halo, cy - halo), (cx + halo, cy + halo)], fill=hc)
    draw.ellipse([(cx - sun_r, cy - sun_r), (cx + sun_r, cy + sun_r)], fill=sun_col)

    # 3 layered procedural mountain ridges
    for layer in range(3):
        base_y = int(horizon_y - 90 + layer * 42)
        amp = 75 - layer * 18
        freq1 = 0.007 + layer * 0.003
        freq2 = 0.019 + layer * 0.005
        phase = seed_idx * 1.7 + layer * 2.3
        shade = tuple(max(4, ridge_base[c] + (2 - layer) * 16) for c in range(3))
        poly = [(0, horizon_y + 40)]
        for x in range(0, width + 8, 8):
            y_off = amp * math.sin(x * freq1 + phase) + (amp * 0.45) * math.cos(x * freq2 - phase)
            poly.append((x, int(base_y + y_off)))
        poly.append((width, horizon_y + 40))
        draw.polygon(poly, fill=shade)

    # Mirror lake below horizon with shimmering sun reflection
    for y in range(horizon_y, height):
        t = (y - horizon_y) / max(1, height - horizon_y)
        water_col = tuple(max(6, int(sky_horizon[c] * (0.68 - 0.45 * t) + sky_top[c] * 0.35)) for c in range(3))
        draw.line([(0, y), (width, y)], fill=water_col)
        if y % 5 == 0:
            shimmer_w = int(sun_r * (1.1 - 0.55 * t) + rng.randint(-12, 16))
            if shimmer_w > 6:
                sc = tuple(min(255, int(sun_col[c] * (0.78 - 0.4 * t))) for c in range(3))
                draw.line([(cx - shimmer_w, y), (cx + shimmer_w, y)], fill=sc, width=2)

    img.save(str(out_path), format="JPEG", quality=92)
    return out_path


def _fetch_single_hook_image(
    idx: int,
    style_bible: str,
    out_path: Path,
    manager: VisualProviderManager,
    seen_hashes: set[str],
    hash_lock: threading.Lock,
    deadline_monotonic: float,
) -> Path | None:
    """Worker to fetch one surreal high-contrast Hook background image within time budget."""
    if time.monotonic() >= deadline_monotonic:
        return None
    motif_prompt, motif_kw = HOOK_ART_MOTIFS[(idx - 1) % len(HOOK_ART_MOTIFS)]
    full_prompt = f"{motif_prompt}, {style_bible}, no text, no watermark"
    local_hashes: set[str] = set()
    with hash_lock:
        local_hashes.update(seen_hashes)

    # Alternate Pixabay CDN (fast <1.5s) & Pollinations FLUX to avoid Cloudflare burst resets
    order = (
        ("pixabay", "flux_pollinations", "pexels")
        if idx % 2 == 0
        else ("flux_pollinations", "pixabay", "pexels")
    )
    for pname in order:
        if time.monotonic() >= deadline_monotonic:
            break
        prov = manager.providers.get(pname)
        if not prov or not prov.is_available():
            continue
        asset = prov.fetch(
            prompt=full_prompt,
            keywords=motif_kw,
            want_type="image",
            out_path=out_path,
            seen_hashes=local_hashes,
        )
        if asset is not None and is_rich_non_monochrome_image(Path(asset.file_path)):
            with hash_lock:
                if asset.sha256:
                    seen_hashes.add(asset.sha256)
            return Path(asset.file_path)
    return None


@router.post("/tools/philosophy/assets/fetch", response_model=ToolEnvelope)
@project_file_operation(lambda payload: payload.project_id)
def fetch_philosophy_assets(payload: FetchAssetsRequest) -> ToolEnvelope:
    """Prepare Body assets, 8-10 real artistic Hook background images, and 1 Hero Title Card image."""
    start = time.perf_counter()
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM philosophy_projects WHERE id = ?", (payload.project_id,)).fetchone()
    if not row:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolEnvelope(
            status="error",
            tool_name="fetch_philosophy_assets",
            execution_ms=elapsed_ms,
            error=f"project_id {payload.project_id} not found",
        )

    provider_mode = _resolve_provider_mode(payload)
    manager = get_visual_provider_manager()

    teasers = [str(t).strip() for t in json.loads(row["hook_teasers_json"] or "[]") if str(t).strip()]
    if len(teasers) < 8:
        defaults = [
            "Hiệu ứng Spotlight",
            "Thuyết Con Nhím",
            "Amor Fati",
            "Nghịch lý Lựa chọn",
            "Hiệu ứng Dunning-Kruger",
            "Triết lý Stoicism",
            "Sonder",
            row["title_vi"],
        ]
        for d in defaults:
            if len(teasers) >= 8:
                break
            if d not in teasers:
                teasers.append(d)
    teasers = teasers[:10]

    # 1. Fetch Body scenes first so downloaded images & B-roll videos feed the fallback pool
    segments = json.loads(row["script_json"] or "[]")
    if not segments:
        segments = [
            {
                "act": 1,
                "text": row["full_narration"] or row["title_vi"],
                "preferred_visual_type": "ai_image",
                "visual_metaphor": row["title_en"],
                "stock_keywords": [row["title_en"] or "cinematic solitude"],
                "camera_motion": "zoom_in",
                "start_time": 0.0,
                "end_time": max(10.0, float(row["duration_sec"] or 15.0)),
            }
        ]

    seen_hashes: set[str] = set()
    storyboard_scenes: list[dict[str, Any]] = []
    provider_counter: Counter[str] = Counter()
    body_images: list[Path] = []
    body_videos: list[Path] = []
    missing_body_indices: list[int] = []

    for idx, seg in enumerate(segments, start=1):
        prompt = (
            payload.visual_prompts[idx - 1]
            if idx - 1 < len(payload.visual_prompts) and payload.visual_prompts[idx - 1]
            else f"{seg.get('visual_metaphor') or row['title_en'] or 'solitude sunset'}, {payload.style_bible}"
        )
        raw_kw = seg.get("stock_keywords")
        if isinstance(raw_kw, list) and raw_kw:
            keywords = [str(k).strip() for k in raw_kw if str(k).strip()]
        else:
            keywords = [str(seg.get("visual_metaphor") or row["title_en"] or "cinematic solitude")]

        pref_type = str(seg.get("preferred_visual_type") or ("stock_video" if idx % 2 == 0 else "ai_image"))
        base_out = _PHIL_IMG / f"proj_{payload.project_id}_scene_{idx:02d}.jpg"

        asset, attempted = manager.acquire_asset(
            prompt=prompt,
            keywords=keywords,
            out_path=base_out,
            seen_hashes=seen_hashes,
            mode=provider_mode,
            preferred_visual_type=pref_type,
            scene_idx=idx,
        )

        if asset is not None:
            asset_path = asset.file_path
            provider_used = asset.provider
            media_type = asset.media_type
            source_url = asset.source_url
            if media_type == "video":
                body_videos.append(Path(asset_path))
            else:
                body_images.append(Path(asset_path))
        else:
            asset_path = str(base_out)
            provider_used = "fallback_real_pool"
            media_type = "image"
            source_url = ""
            missing_body_indices.append(idx - 1)

        provider_counter[provider_used] += 1
        storyboard_scenes.append(
            {
                "scene_no": idx,
                "act": seg.get("act", idx),
                "start_time": seg.get("start_time", 0.0),
                "end_time": seg.get("end_time", 5.0),
                "camera_motion": seg.get("camera_motion", "zoom_in"),
                "preferred_visual_type": pref_type,
                "stock_keywords": keywords,
                "visual_prompt": prompt,
                "provider_used": provider_used,
                "media_type": media_type,
                "attempted_providers": attempted,
                "source_url": source_url,
                "asset_path": asset_path,
                "image_path": asset_path,
            }
        )

    # 2. Fetch 8-10 Hook background images (`hook_images`) with a hard 65s overall budget
    deadline = start + 65.0
    hook_results: dict[int, Path | None] = {i: None for i in range(1, len(teasers) + 1)}
    hash_lock = threading.Lock()
    if provider_mode != "local_art" and time.perf_counter() < deadline:
        # Convert perf_counter budget to monotonic deadline
        mono_deadline = time.monotonic() + max(5.0, deadline - time.perf_counter())
        with ThreadPoolExecutor(max_workers=2) as pool_exec:
            futures = {
                pool_exec.submit(
                    _fetch_single_hook_image,
                    idx,
                    payload.style_bible,
                    _PHIL_IMG / f"proj_{payload.project_id}_hook_bg_{idx:02d}.jpg",
                    manager,
                    seen_hashes,
                    hash_lock,
                    mono_deadline,
                ): idx
                for idx, _teaser in enumerate(teasers, start=1)
            }
            for fut, idx in futures.items():
                try:
                    hook_results[idx] = fut.result()
                except Exception as exc:
                    logger.warning("Hook image %d worker failed: %s", idx, exc)

    # 3. Fetch 1 Hero `title_card_image` with clear atmospheric center space for bilingual title
    title_bg_out = _PHIL_IMG / f"proj_{payload.project_id}_title_bg.jpg"
    title_card_asset = None
    if provider_mode != "local_art" and time.perf_counter() < (start + 75.0):
        hero_prompt = (
            f"cinematic symbolic hero artwork representing {row['title_en'] or row['title_vi']}, "
            f"{row['core_angle'] or 'deep philosophical reflection'}, "
            f"clean atmospheric negative space in center for typography, {payload.style_bible}, no text"
        )
        hero_kw = [row["title_en"] or "cinematic horizon", "dramatic twilight sky"]
        title_card_asset, _ = manager.acquire_asset(
            prompt=hero_prompt,
            keywords=hero_kw,
            out_path=title_bg_out,
            seen_hashes=seen_hashes,
            mode="hybrid",
            preferred_visual_type="ai_image",
            scene_idx=99,
        )

    # 4. Build Zero-Monochrome Real Fallback Pool (body images + extracted B-roll keyframes + data/media/images)
    fetched_hook_paths = [p for p in hook_results.values() if p is not None]
    if title_card_asset and is_rich_non_monochrome_image(Path(title_card_asset.file_path)):
        fetched_hook_paths.append(Path(title_card_asset.file_path))

    fallback_pool = _collect_real_fallback_pool(
        project_id=payload.project_id,
        body_images=body_images,
        body_videos=body_videos,
        fetched_hooks=fetched_hook_paths,
    )

    def _fill_from_real_pool(target_out: Path, variant_seed: int) -> Path:
        if fallback_pool:
            src = fallback_pool[variant_seed % len(fallback_pool)]
            return _derive_distinct_art_frame(src, target_out, variant_seed)
        return _synthesize_surreal_landscape_emergency(variant_seed, target_out)

    # Backfill any missing body scenes
    for b_idx in missing_body_indices:
        sc = storyboard_scenes[b_idx]
        filled = _fill_from_real_pool(Path(sc["asset_path"]), b_idx + 20)
        sc["asset_path"] = str(filled)
        sc["image_path"] = str(filled)

    # Finalize 8-10 hook_images (guaranteed 100% real/rich non-monochrome images)
    hook_images: list[str] = []
    for idx in range(1, len(teasers) + 1):
        hp = hook_results.get(idx)
        if hp is None or not is_rich_non_monochrome_image(hp):
            target_hp = _PHIL_IMG / f"proj_{payload.project_id}_hook_bg_{idx:02d}.jpg"
            hp = _fill_from_real_pool(target_hp, idx - 1)
        hook_images.append(str(hp))

    # Finalize Hero title_card_image
    if title_card_asset is not None and is_rich_non_monochrome_image(Path(title_card_asset.file_path)):
        final_title_bg = Path(title_card_asset.file_path)
    else:
        final_title_bg = _fill_from_real_pool(title_bg_out, 77)

    hook_prefix = (row["hook_prefix"] or "Hôm nay chúng ta nói về...").strip()
    storyboard = {
        "project_id": payload.project_id,
        "visual_provider_mode": provider_mode,
        "style_bible": payload.style_bible,
        "provider_summary": dict(provider_counter),
        "hook_prefix": hook_prefix,
        "hook_teasers": teasers,
        "hook_images": hook_images,
        "title_card_image": str(final_title_bg),
        # Backward-compatible aliases
        "hook_frames": hook_images,
        "title_card_path": str(final_title_bg),
        "scenes": storyboard_scenes,
    }
    sb_file = _PHIL_SB / f"proj_{payload.project_id}_storyboard.json"
    sb_file.write_text(json.dumps(storyboard, ensure_ascii=False, indent=2), encoding="utf-8")

    with get_connection() as conn:
        conn.execute(
            "UPDATE philosophy_projects SET style_bible = ?, storyboard_json = ?, updated_at = datetime('now') WHERE id = ?",
            (payload.style_bible, json.dumps(storyboard, ensure_ascii=False), payload.project_id),
        )

    elapsed_ms = int((time.perf_counter() - start) * 1000)
    return ToolEnvelope(
        status="success",
        tool_name="fetch_philosophy_assets",
        execution_ms=elapsed_ms,
        data={
            "project_id": payload.project_id,
            "visual_provider_mode": provider_mode,
            "provider_summary": dict(provider_counter),
            "storyboard_path": str(sb_file),
            "hook_image_count": len(hook_images),
            "hook_frame_count": len(hook_images),
            "scene_count": len(storyboard_scenes),
            "title_card_image": str(final_title_bg),
            "title_card_path": str(final_title_bg),
        },
    )


class ReplaceSceneRequest(BaseModel):
    project_id: int
    scene_no: int = Field(ge=1)
    visual_provider_mode: str | None = Field(
        default=None,
        description="hybrid | ai_only | stock_only | round_robin (local_art is promoted to hybrid for swaps)",
    )


@router.post("/tools/philosophy/assets/replace-scene", response_model=ToolEnvelope)
@project_file_operation(lambda payload: payload.project_id)
def replace_philosophy_scene(payload: ReplaceSceneRequest) -> ToolEnvelope:
    """Re-fetch ONE Body scene asset (used by Studio button '🔄 Đổi ảnh') without touching the others."""
    start = time.perf_counter()

    def _err(msg: str) -> ToolEnvelope:
        return ToolEnvelope(
            status="error",
            tool_name="replace_philosophy_scene",
            execution_ms=int((time.perf_counter() - start) * 1000),
            error=msg,
        )

    with get_connection() as conn:
        row = conn.execute("SELECT * FROM philosophy_projects WHERE id = ?", (payload.project_id,)).fetchone()
    if not row:
        return _err(f"project_id {payload.project_id} not found")

    try:
        storyboard = json.loads(row["storyboard_json"] or "{}")
    except json.JSONDecodeError:
        storyboard = {}
    scenes = storyboard.get("scenes") if isinstance(storyboard, dict) else None
    if not scenes:
        return _err("Project has no storyboard yet. Run Fetch Visual first.")

    target = next((s for s in scenes if int(s.get("scene_no", 0)) == payload.scene_no), None)
    if target is None:
        return _err(f"scene_no {payload.scene_no} not found in storyboard")

    mode = (payload.visual_provider_mode or storyboard.get("visual_provider_mode") or "hybrid").strip().lower()
    if mode == "local_art":
        mode = "hybrid"

    seen_hashes: set[str] = set()
    old_path = Path(target.get("asset_path") or target.get("image_path") or "")
    try:
        if old_path.is_file() and old_path.stat().st_size < 40 * 1024 * 1024:
            seen_hashes.add(hashlib.sha256(old_path.read_bytes()).hexdigest())
    except OSError:
        pass

    keywords = target.get("stock_keywords") or [row["title_en"] or "cinematic solitude"]
    prompt = target.get("visual_prompt") or f"{row['title_en'] or 'solitude'}, {storyboard.get('style_bible', '')}"
    out_path = _PHIL_IMG / f"proj_{payload.project_id}_scene_{payload.scene_no:02d}_r{int(time.time())}.jpg"

    manager = get_visual_provider_manager()
    asset, attempted = manager.acquire_asset(
        prompt=prompt,
        keywords=[str(k) for k in keywords],
        out_path=out_path,
        seen_hashes=seen_hashes,
        mode=mode,
        preferred_visual_type=str(target.get("preferred_visual_type") or "ai_image"),
        scene_idx=payload.scene_no + 1,
    )
    if asset is None:
        return _err(f"Không tải được ảnh mới (đã thử: {attempted}). Ảnh cũ được giữ nguyên.")

    target.update(
        {
            "provider_used": asset.provider,
            "media_type": asset.media_type,
            "attempted_providers": attempted,
            "source_url": asset.source_url,
            "asset_path": asset.file_path,
            "image_path": asset.file_path,
        }
    )
    summary = Counter(s.get("provider_used", "unknown") for s in scenes)
    storyboard["provider_summary"] = dict(summary)

    sb_file = _PHIL_SB / f"proj_{payload.project_id}_storyboard.json"
    sb_file.write_text(json.dumps(storyboard, ensure_ascii=False, indent=2), encoding="utf-8")
    with get_connection() as conn:
        conn.execute(
            "UPDATE philosophy_projects SET storyboard_json = ?, updated_at = datetime('now') WHERE id = ?",
            (json.dumps(storyboard, ensure_ascii=False), payload.project_id),
        )

    # Housekeeping: drop the previously swapped asset (never the original scene_XX.jpg)
    try:
        if old_path.is_file() and old_path != Path(asset.file_path) and "_r" in old_path.stem.split("scene_")[-1]:
            old_path.unlink(missing_ok=True)
    except OSError:
        pass

    return ToolEnvelope(
        status="success",
        tool_name="replace_philosophy_scene",
        execution_ms=int((time.perf_counter() - start) * 1000),
        data={
            "project_id": payload.project_id,
            "scene_no": payload.scene_no,
            "provider_used": asset.provider,
            "media_type": asset.media_type,
            "asset_path": asset.file_path,
            "attempted_providers": attempted,
        },
    )
