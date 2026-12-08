"""Pixabay Stock Video & Photo Provider (PIXABAY_API_KEY)."""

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

logger = logging.getLogger("creatoros.visual_providers.pixabay")


class PixabayProvider(BaseVisualProvider):
    """Fetches cinematic B-roll videos or high-res photos from Pixabay."""

    name = "pixabay"

    def is_available(self) -> bool:
        return bool(os.getenv("PIXABAY_API_KEY", "").strip())

    def fetch(
        self,
        prompt: str,
        keywords: list[str],
        want_type: str,
        out_path: Path,
        seen_hashes: set[str],
    ) -> VisualAsset | None:
        api_key = os.getenv("PIXABAY_API_KEY", "").strip()
        if not api_key:
            return None

        query = (keywords[0] if keywords else prompt)[:80]
        headers = {"User-Agent": USER_AGENT}

        if want_type == "video":
            try:
                resp = requests.get(
                    "https://pixabay.com/api/videos/",
                    headers=headers,
                    params={"key": api_key, "q": query, "per_page": 3},
                    timeout=15,
                )
                if resp.status_code == 200:
                    for hit in resp.json().get("hits") or []:
                        vids = hit.get("videos") or {}
                        candidate = vids.get("medium") or vids.get("small") or vids.get("large") or {}
                        link = candidate.get("url")
                        if link:
                            mp4_path = out_path.with_suffix(".mp4")
                            asset = download_and_verify_video(link, mp4_path, seen_hashes, self.name)
                            if asset:
                                return asset
            except Exception as exc:
                logger.warning("[pixabay] Video search failed (%s): %s", query, exc)

        # Photo search
        try:
            resp = requests.get(
                "https://pixabay.com/api/",
                headers=headers,
                params={"key": api_key, "q": query, "image_type": "photo", "orientation": "vertical", "per_page": 4},
                timeout=15,
            )
            if resp.status_code == 200:
                for hit in resp.json().get("hits") or []:
                    img_url = hit.get("largeImageURL") or hit.get("webformatURL")
                    if img_url:
                        asset = download_and_verify_image(
                            img_url, out_path.with_suffix(".jpg"), seen_hashes, self.name, min_side=720
                        )
                        if asset:
                            return asset
        except Exception as exc:
            logger.warning("[pixabay] Photo search failed (%s): %s", query, exc)

        return None
