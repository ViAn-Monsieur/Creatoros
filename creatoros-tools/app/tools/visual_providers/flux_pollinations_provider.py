"""Pollinations AI Image Provider (FLUX via gen.pollinations.ai).

Uses Pollinations API as the primary FLUX image source:
- POLLINATIONS_ENABLED=true
- POLLINATIONS_API_KEY=sk_... (optional Bearer token; if empty, calls without Authorization header)
- POLLINATIONS_MODEL=black-forest-labs/flux.1-schnell

Includes ASCII prompt sanitization (prevents Cloudflare WAF SSL resets on long UTF-8 paths),
14s fast timeout, and a 2-strike 60s circuit breaker so slow/throttled API periods
fall back rapidly to Pixabay without stalling HTTP clients.
"""

import inspect
import logging
import os
import random
import re
import time
from pathlib import Path
from urllib.parse import quote, urlencode

from app.tools.visual_providers.base import BaseVisualProvider, VisualAsset, download_and_verify_image

logger = logging.getLogger("creatoros.visual_providers.flux_pollinations")

DEFAULT_POLLINATIONS_MODEL = "black-forest-labs/flux.1-schnell"


def _clean_ascii_prompt(prompt: str, max_len: int = 190) -> str:
    ascii_only = re.sub(r"[^\x20-\x7E]+", " ", prompt or "")
    compact = re.sub(r"\s+", " ", ascii_only).strip(" ,")
    return (compact or "cinematic solitude 35mm film vertical")[:max_len]


class FluxPollinationsProvider(BaseVisualProvider):
    """Generates AI art via Pollinations API (gen.pollinations.ai/image/{prompt})."""

    name = "flux_pollinations"

    def __init__(self) -> None:
        self._consecutive_failures = 0
        self._cooldown_until = 0.0

    def is_available(self) -> bool:
        if time.monotonic() < self._cooldown_until:
            return False
        return os.getenv("POLLINATIONS_ENABLED", "true").strip().lower() in ("1", "true", "yes")

    def fetch(
        self,
        prompt: str,
        keywords: list[str],
        want_type: str,
        out_path: Path,
        seen_hashes: set[str],
    ) -> VisualAsset | None:
        if want_type == "video" or not self.is_available():
            return None

        model = os.getenv("POLLINATIONS_MODEL", DEFAULT_POLLINATIONS_MODEL).strip() or DEFAULT_POLLINATIONS_MODEL
        api_key = os.getenv("POLLINATIONS_API_KEY", "").strip()
        seed = random.randint(1, 999_999)

        clean_prompt = _clean_ascii_prompt(prompt, max_len=190)
        encoded_prompt = quote(clean_prompt, safe="")
        query = urlencode(
            {
                "model": model,
                "width": 720,
                "height": 1280,
                "seed": seed,
            }
        )
        poll_url = f"https://gen.pollinations.ai/image/{encoded_prompt}?{query}"
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else None

        dl_kwargs: dict = {
            "url": poll_url,
            "out_path": out_path,
            "seen_hashes": seen_hashes,
            "provider_name": self.name,
            "min_side": 512,
            "headers": headers,
        }
        if "timeout" in inspect.signature(download_and_verify_image).parameters:
            dl_kwargs["timeout"] = 14

        asset = download_and_verify_image(**dl_kwargs)
        if asset is None:
            self._consecutive_failures += 1
            if self._consecutive_failures >= 2:
                self._cooldown_until = time.monotonic() + 60.0
                logger.warning("[flux_pollinations] 2 consecutive failures -> 60s cooldown so fallback runs fast.")
            else:
                logger.warning("[flux_pollinations] Pollinations request failed or rate-limited; falling back.")
        else:
            self._consecutive_failures = 0
        return asset
