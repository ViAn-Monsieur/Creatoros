import hashlib
import json
import os
import re
import logging
from datetime import datetime, timezone
from dateutil import parser as date_parser
from urllib.parse import urljoin, urlparse
from app.core.config import LOG_DIR, OUTPUT_DIR

os.makedirs(LOG_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)
logger = logging.getLogger(__name__)

def normalize_url(url: str, base_url: str = "") -> str:
    if not url:
        return ""
    url = url.strip()
    if url.startswith("//"):
        url = "https:" + url
    elif base_url:
        url = urljoin(base_url, url)
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    return url.split("#", 1)[0]

def normalize_datetime(value: str) -> str:
    if not value:
        return ""
    try:
        dt = date_parser.parse(value)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return ""

def stable_id(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:16] 

def clean_text(value):
    if not value:
        return ""
    value = re.sub(r"\s+", " ", value)
    return value.strip()

def save_json(data, filename=None):
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    if filename is None:
        filename = f"articles_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.json"
    path = os.path.join(OUTPUT_DIR, filename)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return path
