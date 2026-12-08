"""Pexels Stock Video & Photo Provider (PEXELS_API_KEY)."""

import logging
import os
from pathlib import Path

import requests

from app.core.config import USER_AGENT
from app.tools.visual_providers.base import (
    BaseVisualProvider,
    VisualAsset,
    download_and_verify_image,
    download_and_verify_video,
)

logger = logging.getLogger("creatoros.visual_providers.pexels")


class PexelsProvider(BaseVisualProvider):
    """Fetches portrait cinematic B-roll videos or high-res photos from Pexels."""

    name = "pexels"

    def is_available(self) -> bool:
        return bool(os.getenv("PEXELS_API_KEY", "").strip())

    def fetch(
        self,
        prompt: str,
        keywords: list[str],
        want_type: str,
        out_path: Path,
        seen_hashes: set[str],
    ) -> VisualAsset | None:
        api_key = os.getenv("PEXELS_API_KEY", "").strip()
        if not api_key:
            return None

        query = (keywords[0] if keywords else prompt)[:80]
        headers = {"Authorization": api_key, "User-Agent": USER_AGENT}

        if want_type == "video":
            try:
                resp = requests.get(
                    "https://api.pexels.com/videos/search",
                    headers=headers,
                    params={"query": query, "orientation": "portrait", "per_page": 3},
                    timeout=15,
                )
                if resp.status_code == 200:
                    for vid in resp.json().get("videos") or []:
                        files = sorted(
                            vid.get("video_files") or [],
                            key=lambda f: abs((f.get("width") or 0) - 720),
                        )
                        for vf in files:
                            if (vf.get("width") or 0) >= 540 and vf.get("link"):
                                mp4_path = out_path.with_suffix(".mp4")
                                asset = download_and_verify_video(vf["link"], mp4_path, seen_hashes, self.name)
                                if asset:
                                    return asset
            except Exception as exc:
                logger.warning("[pexels] Video search failed (%s): %s", query, exc)

        # Photo search (or fallback if video search yielded nothing)
        try:
            resp = requests.get(
                "https://api.pexels.com/v1/search",
                headers=headers,
                params={"query": query, "orientation": "portrait", "per_page": 4},
                timeout=15,
            )
            if resp.status_code == 200:
                for photo in resp.json().get("photos") or []:
                    src = photo.get("src") or {}
                    img_url = src.get("large2x") or src.get("portrait") or src.get("large")
                    if img_url:
                        asset = download_and_verify_image(
                            img_url, out_path.with_suffix(".jpg"), seen_hashes, self.name, min_side=720
                        )
                        if asset:
                            return asset
        except Exception as exc:
            logger.warning("[pexels] Photo search failed (%s): %s", query, exc)

        return None
