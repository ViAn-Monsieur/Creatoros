import feedparser
import logging
from app.models.rss_item import RSSItem
from pydantic import ValidationError
from urllib.parse import urlparse
from app.core.config import RSS_SOURCES, USER_AGENT
from app.core.utils import normalize_url, clean_text, normalize_datetime

logger = logging.getLogger(__name__)
def _allowed_url(url, allowed_domains):
    host = (urlparse(url).hostname or "").lower()
    return host in allowed_domains


def read_all_feeds() -> list[RSSItem]:
    articles: list[RSSItem] = []
    for source_name, cfg in RSS_SOURCES.items():
        if not cfg["enabled"]:
            continue
        for feed_url in cfg["feeds"]:
            try:
                # Chuẩn hóa URL
                feed_data = feedparser.parse(
                                    feed_url,
                                    request_headers={"User-Agent": USER_AGENT}
                                )
                if feed_data.bozo and not feed_data.entries:
                    logger.warning("RSS lỗi %s: %s", feed_url, feed_data.bozo_exception)
                    continue
                # Khởi tạo RSSItem bằng model_validate()
                for entry in feed_data.entries:
                    try:
                        link = normalize_url(entry.get("link", ""))
                        if not link or not _allowed_url(link, cfg["domains"]):
                            continue

                        summary = entry.get("summary", "")
                        item = RSSItem.model_validate({
                            "sourceName": source_name,
                            "sourceUrl": link,
                            "rssTitle": clean_text(entry.get("title", "")),
                            "rssSummary": clean_text(summary),
                            "rssPublishedAt": normalize_datetime(
                                entry.get("published") or entry.get("updated")
                            ) or None,
                        })
                        # Thêm RSSItem hợp lệ vào articles
                        articles.append(item)
                    except ValidationError as exc:
                        logger.warning("RSS item không hợp lệ: %s", exc)
                        continue
            except Exception as exc:
                logger.exception("Không đọc được RSS %s: %s", feed_url, exc)
                continue
    unique: dict[str, RSSItem] = {}
    for article in articles:
        unique.setdefault(str(article.source_url), article)
    logger.info("Đọc được %s URL bài viết từ RSS", len(unique))
    return list(unique.values())
