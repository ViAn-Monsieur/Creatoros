import json
import re
from urllib.parse import urlparse
import requests
import trafilatura
from bs4 import BeautifulSoup
from app.core.config import (
    USER_AGENT, REQUEST_TIMEOUT, MAX_HTML_MB, MIN_CONTENT_LENGTH,
    MAX_IMAGES_PER_ARTICLE
)
from app.core.utils import normalize_url, normalize_datetime, clean_text
import logging

logger = logging.getLogger(__name__)

def _meta(soup, *keys):
    for key in keys:
        tag = soup.find("meta", attrs={"property": key}) or soup.find("meta", attrs={"name": key})
        if tag and tag.get("content"):
            return clean_text(tag["content"])
    return ""


def _jsonld_objects(soup):
    objects = []
    for tag in soup.find_all("script", type="application/ld+json"):
        raw = tag.string or tag.get_text()
        if not raw:
            continue
        try:
            data = json.loads(raw)
            stack = data if isinstance(data, list) else [data]
            while stack:
                item = stack.pop()
                if isinstance(item, dict):
                    objects.append(item)
                    graph = item.get("@graph")
                    if isinstance(graph, list):
                        stack.extend(graph)
                elif isinstance(item, list):
                    stack.extend(item)
        except (json.JSONDecodeError, TypeError):
            continue
    return objects


def _find_article_schema(objects):
    for obj in objects:
        types = obj.get("@type", [])
        if isinstance(types, str):
            types = [types]
        if any("Article" in str(t) or "NewsArticle" in str(t) for t in types):
            return obj
    return {}


def _schema_author(schema):
    author = schema.get("author")
    if isinstance(author, dict):
        return [clean_text(author.get("name", ""))] if author.get("name") else []
    if isinstance(author, list):
        return [clean_text(x.get("name", "")) for x in author if isinstance(x, dict) and x.get("name")]
    if isinstance(author, str):
        return [clean_text(author)]
    return []


def _extract_images(soup, base_url):
    images, seen = [], set()
    # Ưu tiên ảnh nằm trong vùng nội dung bài báo
    containers = soup.select(
        "article, .fck_detail, .article-content, .detail-content, "
        ".content-detail, .detail__content, [itemprop='articleBody']"
    )
    search_roots = containers or [soup]
    for root in search_roots:
        for img in root.find_all("img"):
            candidates = [
                img.get("src"), img.get("data-src"), img.get("data-original"),
                img.get("data-lazy-src"), img.get("data-srcset")
            ]
            srcset = img.get("srcset")
            if srcset:
                candidates.append(srcset.split(",")[-1].strip().split(" ")[0])
            raw_url = next((x for x in candidates if x and not x.startswith("data:")), "")
            url = normalize_url(raw_url, base_url)
            if not url or url in seen:
                continue
            seen.add(url)
            figure = img.find_parent("figure")
            caption_tag = figure.find("figcaption") if figure else None
            caption = clean_text(caption_tag.get_text(" ", strip=True)) if caption_tag else ""
            images.append({
                "url": url,
                "caption": caption,
                "alt": clean_text(img.get("alt", "")),
                "title": clean_text(img.get("title", "")),
            })
            if len(images) >= MAX_IMAGES_PER_ARTICLE:
                return images
    return images


def _extract_videos(soup, base_url):
    videos, seen = [], set()
    for tag in soup.find_all(["video", "iframe"]):
        raw = tag.get("src")
        if tag.name == "video":
            source = tag.find("source")
            raw = raw or (source.get("src") if source else "")
        url = normalize_url(raw, base_url)
        if url and url not in seen:
            seen.add(url)
            videos.append({
                "url": url,
                "type": tag.name,
                "thumbnail": normalize_url(tag.get("poster", ""), base_url)
            })
    return videos


def _extract_categories(soup, schema):
    values = []
    section = schema.get("articleSection")
    if isinstance(section, list):
        values.extend(section)
    elif section:
        values.append(section)
    for selector in [
        "meta[property='article:section']",
        "meta[name='news_keywords']"
    ]:
        tag = soup.select_one(selector)
        if tag and tag.get("content"):
            values.extend(re.split(r"[,;]", tag["content"]))
    result = []
    for value in values:
        value = clean_text(value)
        if value and value not in result:
            result.append(value)
    return result


def fetch_html(url):
    # Chỉ cho phép HTTP(S); crawler không nhận URL tùy ý từ người dùng.
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("URL không hợp lệ")

    response = requests.get(
        url,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "vi,en-US;q=0.8,en;q=0.6"},
        timeout=REQUEST_TIMEOUT,
        allow_redirects=True,
        stream=True,
    )
    response.raise_for_status()
    content = bytearray()
    limit = MAX_HTML_MB * 1024 * 1024
    for chunk in response.iter_content(64 * 1024):
        if not chunk:
            continue
        content.extend(chunk)
        if len(content) > limit:
            response.close()
            raise ValueError(f"HTML vượt giới hạn {MAX_HTML_MB} MB")
    response.close()
    encoding = response.encoding or response.apparent_encoding or "utf-8"
    try:
        html = bytes(content).decode(encoding, errors="replace")
    except LookupError:
        html = bytes(content).decode("utf-8", errors="replace")
    return html, response.url


def extract_article(rss_item):
    url = rss_item["sourceUrl"]
    html, final_url = fetch_html(url)
    soup = BeautifulSoup(html, "lxml")
    jsonld = _jsonld_objects(soup)
    schema = _find_article_schema(jsonld)

    extracted_json = trafilatura.extract(
        html,
        url=final_url,
        output_format="json",
        with_metadata=True,
        include_comments=False,
        include_tables=True,
        include_images=False,
        favor_recall=True,
    )
    extracted = {}
    if extracted_json:
        try:
            extracted = json.loads(extracted_json)
        except json.JSONDecodeError:
            extracted = {}

    title = (
        clean_text(schema.get("headline"))
        or _meta(soup, "og:title", "twitter:title")
        or clean_text(extracted.get("title"))
        or rss_item.get("rssTitle", "")
    )
    description = (
        clean_text(schema.get("description"))
        or _meta(soup, "og:description", "description", "twitter:description")
        or rss_item.get("rssSummary", "")
    )
    content = clean_text(extracted.get("text", ""))
    if not content:
        # Fallback nhẹ: chỉ lấy text trong vùng article, không lấy toàn bộ trang
        main = soup.find("article") or soup.select_one(
            "[itemprop='articleBody'], .fck_detail, .article-content, .detail-content"
        )
        if main:
            content = "\n\n".join(
                clean_text(p.get_text(" ", strip=True))
                for p in main.find_all(["p", "h2", "h3"])
                if clean_text(p.get_text(" ", strip=True))
            )

    authors = _schema_author(schema)
    if not authors and extracted.get("author"):
        authors = [clean_text(extracted["author"])]
    if not authors:
        author_meta = _meta(soup, "author", "article:author")
        authors = [author_meta] if author_meta else []

    published = (
        normalize_datetime(schema.get("datePublished"))
        or normalize_datetime(_meta(soup, "article:published_time", "datePublished"))
        or normalize_datetime(extracted.get("date"))
        or rss_item.get("rssPublishedAt")
    )
    updated = (
        normalize_datetime(schema.get("dateModified"))
        or normalize_datetime(_meta(soup, "article:modified_time", "dateModified"))
    )

    thumbnail = (
        normalize_url(schema.get("image", {}).get("url", ""), final_url)
        if isinstance(schema.get("image"), dict)
        else ""
    )
    thumbnail = thumbnail or normalize_url(_meta(soup, "og:image", "twitter:image"), final_url)

    images = _extract_images(soup, final_url)
    if thumbnail and all(item["url"] != thumbnail for item in images):
        images.insert(0, {"url": thumbnail, "caption": "", "alt": "", "title": "", "isThumbnail": True})

    videos = _extract_videos(soup, final_url)
    categories = _extract_categories(soup, schema)

    status = "SUCCESS" if len(content) >= MIN_CONTENT_LENGTH else "PARTIAL"
    missing = []
    if not content:
        missing.append("content")
    if not images:
        missing.append("images")
    if not published:
        missing.append("publishedAt")
    if not authors:
        missing.append("author")

    return {
        "sourceName": rss_item["sourceName"],
        "sourceUrl": url,
        "canonicalUrl": normalize_url(_meta(soup, "og:url"), final_url) or final_url,
        "title": title,
        "description": description,
        "content": content,
        "author": authors,
        "publishedAt": published,
        "updatedAt": updated,
        "category": categories,
        "tags": [],
        "thumbnail": thumbnail,
        "images": images,
        "videos": videos,
        "metadata": {
            "ogTitle": _meta(soup, "og:title"),
            "ogDescription": _meta(soup, "og:description"),
            "ogImage": _meta(soup, "og:image"),
            "language": soup.html.get("lang") if soup.html else None,
        },
        "extraction": {
            "status": status,
            "contentLength": len(content),
            "imageCount": len(images),
            "videoCount": len(videos),
            "method": "TRAFILATURA+BEAUTIFULSOUP+JSONLD",
            "missingFields": missing,
        },
    }
