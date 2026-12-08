"""Visual Provider Registry & Multi-Provider Orchestration Manager.

Supports 4 modes (VISUAL_PROVIDER_MODE):
- hybrid (default): Hook/Title prefer AI Art; Body routes by preferred_visual_type.
- ai_only: 100% AI Art (gemini_imagen <-> flux_pollinations).
- stock_only: 100% Stock B-roll/Photo (pexels <-> pixabay).
- round_robin: Cycles all 4 providers across scenes for maximum variety.

Automatic fallback chain on missing key / error / rate-limit:
gemini_imagen -> flux_pollinations -> pexels -> pixabay -> None (caller falls back to local_cinematic_art).
"""

import logging
import os
from pathlib import Path

from app.tools.visual_providers.base import BaseVisualProvider, VisualAsset
from app.tools.visual_providers.flux_pollinations_provider import FluxPollinationsProvider
from app.tools.visual_providers.imagen_provider import GeminiImagenProvider
from app.tools.visual_providers.pexels_provider import PexelsProvider
from app.tools.visual_providers.pixabay_provider import PixabayProvider

logger = logging.getLogger("creatoros.visual_providers.manager")

ALL_FALLBACK_ORDER = ["gemini_imagen", "flux_pollinations", "pexels", "pixabay"]


class VisualProviderManager:
    """Manages provider selection, coordination modes, and automatic fallback."""

    def __init__(self, providers: dict[str, BaseVisualProvider] | None = None):
        self.providers: dict[str, BaseVisualProvider] = providers or {
            "gemini_imagen": GeminiImagenProvider(),
            "flux_pollinations": FluxPollinationsProvider(),
            "pexels": PexelsProvider(),
            "pixabay": PixabayProvider(),
        }

    def _build_order(self, mode: str, preferred_visual_type: str, scene_idx: int) -> tuple[list[str], str]:
        mode = (mode or os.getenv("VISUAL_PROVIDER_MODE", "hybrid")).strip().lower()
        pref = (preferred_visual_type or "ai_image").strip().lower()

        if mode == "ai_only":
            primary = ["gemini_imagen", "flux_pollinations"] if scene_idx % 2 == 1 else ["flux_pollinations", "gemini_imagen"]
            want_type = "image"
        elif mode == "stock_only":
            primary = ["pexels", "pixabay"] if scene_idx % 2 == 1 else ["pixabay", "pexels"]
            want_type = "video" if pref == "stock_video" else "image"
        elif mode == "round_robin":
            shift = (scene_idx - 1) % len(ALL_FALLBACK_ORDER)
            primary = ALL_FALLBACK_ORDER[shift:] + ALL_FALLBACK_ORDER[:shift]
            want_type = "video" if (primary[0] in ("pexels", "pixabay") and pref == "stock_video") else "image"
        else:
            # hybrid (default)
            if pref == "stock_video":
                primary = ["pexels", "pixabay", "gemini_imagen", "flux_pollinations"]
                want_type = "video"
            elif pref == "stock_image":
                primary = ["pexels", "pixabay", "gemini_imagen", "flux_pollinations"]
                want_type = "image"
            else:
                primary = ["gemini_imagen", "flux_pollinations", "pexels", "pixabay"]
                want_type = "image"

        # Always append full fallback chain without duplicates
        order: list[str] = []
        for p in primary + ALL_FALLBACK_ORDER:
            if p not in order and p in self.providers:
                order.append(p)
        return order, want_type

    def acquire_asset(
        self,
        prompt: str,
        keywords: list[str],
        out_path: Path,
        seen_hashes: set[str],
        mode: str = "hybrid",
        preferred_visual_type: str = "ai_image",
        scene_idx: int = 1,
    ) -> tuple[VisualAsset | None, list[str]]:
        """Try providers in priority order with automatic fallback; return (asset, attempted_log)."""
        if mode == "local_art":
            return None, ["local_art"]

        order, want_type = self._build_order(mode, preferred_visual_type, scene_idx)
        attempted: list[str] = []

        for pname in order:
            provider = self.providers.get(pname)
            if not provider or not provider.is_available():
                attempted.append(f"{pname}:skipped")
                continue

            req_type = want_type if pname in ("pexels", "pixabay") else "image"
            asset = provider.fetch(
                prompt=prompt,
                keywords=keywords,
                want_type=req_type,
                out_path=out_path,
                seen_hashes=seen_hashes,
            )
            if asset is not None:
                attempted.append(f"{pname}:ok({asset.media_type})")
                return asset, attempted
            attempted.append(f"{pname}:failed")

        return None, attempted
