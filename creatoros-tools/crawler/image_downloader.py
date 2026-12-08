import os
import re
import requests
from urllib.parse import urlparse
from app.core.config import IMAGE_DIR, DOWNLOAD_IMAGES, USER_AGENT, REQUEST_TIMEOUT
import logging

logger = logging.getLogger(__name__)

def download_article_images(article):
    if not DOWNLOAD_IMAGES:
        return article

    os.makedirs(IMAGE_DIR, exist_ok=True)
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", article.get("sourceUrl", "")[-50:])
    for index, image in enumerate(article.get("images", []), start=1):
        url = image.get("url")
        if not url:
            continue
        try:
            parsed = urlparse(url)
            if parsed.scheme not in ("http", "https"):
                continue
            response = requests.get(
                url, headers={"User-Agent": USER_AGENT},
                timeout=REQUEST_TIMEOUT, stream=True
            )
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "")
            if not content_type.startswith("image/"):
                continue
            ext = os.path.splitext(parsed.path)[1].lower()
            if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
                ext = ".img"
            path = os.path.join(IMAGE_DIR, f"{safe_id}_{index}{ext}")
            total = 0
            with open(path, "wb") as f:
                for chunk in response.iter_content(64 * 1024):
                    if chunk:
                        total += len(chunk)
                        if total > 12 * 1024 * 1024:
                            raise ValueError("Ảnh vượt giới hạn 12 MB")
                        f.write(chunk)
            image["localPath"] = os.path.relpath(path, os.path.dirname(IMAGE_DIR))
        except Exception as exc:
            logger.warning("Không tải được ảnh %s: %s", url, exc)
    return article
