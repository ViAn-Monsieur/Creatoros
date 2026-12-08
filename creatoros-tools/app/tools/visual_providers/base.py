"""Base interfaces and shared SSRF-safe download/validation helpers for Visual Providers."""

import hashlib
import io
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

import requests
from PIL import Image

from app.core.config import REQUEST_TIMEOUT, USER_AGENT
from app.core.security import validate_public_http_url

logger = logging.getLogger("creatoros.visual_providers")


@dataclass
class VisualAsset:
    """Normalized visual asset returned by any provider."""

    media_type: str  # "image" | "video"
    file_path: str
    provider: str
    source_url: str = ""
    sha256: str = ""


class BaseVisualProvider(ABC):
    """Abstract base class for AI Image & Stock Photo/Video providers."""

    name: str = "base"

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if this provider is configured and enabled."""

    @abstractmethod
    def fetch(
        self,
        prompt: str,
        keywords: list[str],
        want_type: str,  # "image" | "video"
        out_path: Path,
        seen_hashes: set[str],
    ) -> VisualAsset | None:
        """Attempt to fetch or generate a visual asset. Return None on failure/skip."""


def download_and_verify_image(
    url: str,
    out_path: Path,
    seen_hashes: set[str],
    provider_name: str,
    min_side: int = 720,
    headers: dict[str, str] | None = None,
    timeout: int | tuple[float, float] | None = None,
) -> VisualAsset | None:
    """Download an image URL with SSRF guard, min-resolution filter, and SHA-256 dedup."""
    ok, reason = validate_public_http_url(url)
    if not ok:
        logger.warning("[%s] Blocked URL %s: %s", provider_name, url, reason)
        return None

    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)

    try:
        resp = requests.get(url, headers=req_headers, timeout=timeout or REQUEST_TIMEOUT)
        resp.raise_for_status()
        ctype = resp.headers.get("Content-Type", "")
        if ctype and not ctype.startswith("image/"):
            return None
        raw = resp.content
        if len(raw) < 4096 or len(raw) > 15 * 1024 * 1024:
            return None

        digest = hashlib.sha256(raw).hexdigest()
        if digest in seen_hashes:
            return None

        with Image.open(io.BytesIO(raw)) as im:
            w, h = im.size
            if max(w, h) < min_side:
                return None
            out_path.parent.mkdir(parents=True, exist_ok=True)
            im.convert("RGB").save(out_path, format="JPEG", quality=90)

        seen_hashes.add(digest)
        return VisualAsset(
            media_type="image",
            file_path=str(out_path),
            provider=provider_name,
            source_url=url,
            sha256=digest,
        )
    except Exception as exc:
        logger.warning("[%s] Image download failed (%s): %s", provider_name, url, exc)
        return None


def download_and_verify_video(
    url: str,
    out_path: Path,
    seen_hashes: set[str],
    provider_name: str,
    max_mb: int = 35,
) -> VisualAsset | None:
    """Download a stock B-roll MP4 video with SSRF guard, size cap, and SHA-256 dedup."""
    ok, reason = validate_public_http_url(url)
    if not ok:
        logger.warning("[%s] Blocked video URL %s: %s", provider_name, url, reason)
        return None

    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=(6, 18), stream=True)
        resp.raise_for_status()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        hasher = hashlib.sha256()
        total = 0
        limit = max_mb * 1024 * 1024
        with open(out_path, "wb") as f:
            for chunk in resp.iter_content(128 * 1024):
                if chunk:
                    total += len(chunk)
                    if total > limit:
                        raise ValueError(f"Video exceeds {max_mb}MB cap")
                    hasher.update(chunk)
                    f.write(chunk)

        if total < 16384:
            out_path.unlink(missing_ok=True)
            return None

        digest = hasher.hexdigest()
        if digest in seen_hashes:
            out_path.unlink(missing_ok=True)
            return None

        seen_hashes.add(digest)
        return VisualAsset(
            media_type="video",
            file_path=str(out_path),
            provider=provider_name,
            source_url=url,
            sha256=digest,
        )
    except Exception as exc:
        out_path.unlink(missing_ok=True)
        logger.warning("[%s] Video download failed (%s): %s", provider_name, url, exc)
        return None
