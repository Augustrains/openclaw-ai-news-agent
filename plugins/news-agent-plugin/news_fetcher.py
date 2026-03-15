from __future__ import annotations

import argparse
import json
import logging
import re
from dataclasses import dataclass, asdict, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Pattern, Tuple

import feedparser
from dateutil import parser as date_parser
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

# =============================
# Logging
# =============================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger("news_fetcher")


# =============================
# Constants
# =============================
DEFAULT_RSS_FEEDS: Dict[str, str] = {
    "Reuters World": "https://feeds.reuters.com/Reuters/worldNews",
    "Reuters Business": "https://feeds.reuters.com/reuters/businessNews",
    "Reuters Technology": "https://feeds.reuters.com/reuters/technologyNews",
    "AP Top News": "https://apnews.com/hub/ap-top-news?output=rss",
    "TechCrunch": "https://techcrunch.com/feed/",
    "The Verge": "https://www.theverge.com/rss/index.xml",
    "Ars Technica": "https://feeds.arstechnica.com/arstechnica/index",
}

DEFAULT_USER_AGENT = (
    "news-agent/1.0 (RSS fetcher for OpenClaw tool)"
)


# =============================
# Data Models
# =============================
@dataclass(slots=True)
class NewsItem:
    title: str
    link: str
    source: str
    published_at: Optional[str]
    summary: str
    matched_keywords: List[str] = field(default_factory=list)


@dataclass(slots=True)
class FetchStats:
    total_feeds: int = 0
    successful_feeds: int = 0
    failed_feeds: int = 0
    total_entries_seen: int = 0
    total_items_returned: int = 0


# =============================
# Text Utilities
# =============================
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")


def clean_html(text: str) -> str:
    """Remove HTML tags and collapse whitespace."""
    if not text:
        return ""
    text = _HTML_TAG_RE.sub(" ", text)
    return _WHITESPACE_RE.sub(" ", text).strip()


def normalize_text(text: str) -> str:
    """Normalize text for keyword matching."""
    if not text:
        return ""
    return _WHITESPACE_RE.sub(" ", text).strip().lower()


def parse_datetime(value: Any) -> Optional[str]:
    """Parse a datetime-like value into ISO 8601 UTC string."""
    if not value:
        return None

    try:
        dt = date_parser.parse(str(value))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return None


# =============================
# Keyword Matching
# =============================
def compile_keyword_patterns(
    keywords: Optional[Iterable[str]],
) -> List[Tuple[str, Pattern[str]]]:
    """
    Precompile regex patterns once for all keywords.
    Returns a list of (original_keyword, compiled_pattern).
    """
    if not keywords:
        return []

    compiled: List[Tuple[str, Pattern[str]]] = []
    seen_normalized = set()

    for kw in keywords:
        kw_original = (kw or "").strip()
        kw_norm = normalize_text(kw_original)

        if not kw_norm or kw_norm in seen_normalized:
            continue

        seen_normalized.add(kw_norm)
        pattern = re.compile(r"\b" + re.escape(kw_norm) + r"\b", re.IGNORECASE)
        compiled.append((kw_original, pattern))

    return compiled


def keyword_match(text: str, compiled_patterns: List[Tuple[str, Pattern[str]]]) -> List[str]:
    """Return matched original keywords using precompiled patterns."""
    if not compiled_patterns:
        return []

    text_norm = normalize_text(text)
    matched: List[str] = []

    for original_kw, pattern in compiled_patterns:
        if pattern.search(text_norm):
            matched.append(original_kw)

    return matched


# =============================
# Feed Parsing Helpers
# =============================
def extract_entry_fields(entry: Any) -> Tuple[str, str, str, Optional[str]]:
    """Extract normalized fields from a feed entry."""
    title = clean_html(getattr(entry, "title", "") or "")
    link = getattr(entry, "link", "") or ""
    summary = clean_html(
        getattr(entry, "summary", "")
        or getattr(entry, "description", "")
        or ""
    )
    published_raw = (
        getattr(entry, "published", None)
        or getattr(entry, "updated", None)
        or None
    )
    published_at = parse_datetime(published_raw)

    return title, link, summary, published_at


def make_dedupe_key(title: str, link: str) -> str:
    """Create a stable dedupe key."""
    title_norm = normalize_text(title)
    link_norm = (link or "").strip().lower()
    return f"{title_norm}||{link_norm}"


def parse_feed(
    source_name: str,
    rss_url: str,
    max_items_per_feed: int,
    compiled_patterns: List[Tuple[str, Pattern[str]]],
) -> Tuple[List[NewsItem], int, bool]:
    """
    Parse a single RSS feed and return:
    - matched items
    - number of entries scanned
    - whether the feed request/parsing itself succeeded
    """
    items: List[NewsItem] = []

    try:
        feed = feedparser.parse(
            rss_url,
            agent=DEFAULT_USER_AGENT,
        )

        logger.info("FETCHING FEED | source=%s | url=%s", source_name, rss_url)

        if getattr(feed, "bozo", 0):
            logger.warning("Feed parse warning | source=%s | url=%s", source_name, rss_url)

        entries = getattr(feed, "entries", [])[:max_items_per_feed]
        entries_seen = len(entries)
        logger.info(
            "FEED ENTRIES | source=%s | entries_seen=%s",
            source_name,
            entries_seen
        )

        for entry in entries:
            title, link, summary, published_at = extract_entry_fields(entry)
            full_text = f"{title} {summary}"
            matched_keywords = keyword_match(full_text, compiled_patterns)
            
            if matched_keywords:
                logger.info(
                    "MATCHED NEWS | source=%s | title=%s | keywords=%s",
                    source_name,
                    title[:80],
                    matched_keywords
                )

            if compiled_patterns and not matched_keywords:
                continue

            items.append(
                NewsItem(
                    title=title,
                    link=link,
                    source=source_name,
                    published_at=published_at,
                    summary=summary,
                    matched_keywords=matched_keywords,
                )
            )

        return items, entries_seen, True

    except Exception as e:
        logger.warning(
            "Failed to fetch feed | source=%s | url=%s | error=%s",
            source_name,
            rss_url,
            e,
        )
        return [], 0, False


# =============================
# Core Fetch Logic
# =============================
def fetch_news(
    keywords: Optional[List[str]] = None,
    max_items_per_feed: int = 10,
    feed_urls: Optional[Dict[str, str]] = None,
    deduplicate: bool = True,
    max_workers: Optional[int] = None,
) -> Tuple[List[NewsItem], FetchStats]:
    """
    Fetch news from RSS feeds concurrently and optionally filter by keywords.
    """
    feed_urls = feed_urls or DEFAULT_RSS_FEEDS
    compiled_patterns = compile_keyword_patterns(keywords)

    stats = FetchStats(total_feeds=len(feed_urls))
    results: List[NewsItem] = []
    seen_keys = set()

    # 默认线程数：不超过 8，也不超过 feed 数量
    if max_workers is None:
        max_workers = min(8, max(1, len(feed_urls)))

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_source = {
            executor.submit(
                parse_feed,
                source_name,
                rss_url,
                max_items_per_feed,
                compiled_patterns,
            ): (source_name, rss_url)
            for source_name, rss_url in feed_urls.items()
        }

        for future in as_completed(future_to_source):
            source_name, rss_url = future_to_source[future]

            try:
                items, entries_seen, success = future.result()
            except Exception as e:
                logger.warning(
                    "Unhandled worker error | source=%s | url=%s | error=%s",
                    source_name,
                    rss_url,
                    e,
                )
                items, entries_seen, success = [], 0, False

            stats.total_entries_seen += entries_seen
            if success:
                stats.successful_feeds += 1
            else:
                stats.failed_feeds += 1

            for item in items:
                if deduplicate:
                    dedupe_key = make_dedupe_key(item.title, item.link)
                    if dedupe_key in seen_keys:
                        continue
                    seen_keys.add(dedupe_key)

                results.append(item)

    def sort_key(item: NewsItem) -> datetime:
        if item.published_at:
            try:
                return date_parser.parse(item.published_at)
            except Exception:
                pass
        return datetime(1970, 1, 1, tzinfo=timezone.utc)

    results.sort(key=sort_key, reverse=True)
    stats.total_items_returned = len(results)
    logger.info(
            "FETCH COMPLETE | feeds=%s | entries_seen=%s | results=%s",
            stats.total_feeds,
            stats.total_entries_seen,
            stats.total_items_returned
        )
    return results, stats


# =============================
# Tool-Friendly Interface
# =============================
def fetch_news_as_dict(
    keywords: Optional[List[str]] = None,
    max_items_per_feed: int = 10,
    feed_urls: Optional[Dict[str, str]] = None,
    deduplicate: bool = True,
    max_workers: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Return a stable dict structure for LLM/tool consumption.
    """
    logger.info("LOCAL_NEWS TOOL CALLED | keywords=%s | max_items_per_feed=%s", keywords, max_items_per_feed)
    items, stats = fetch_news(
        keywords=keywords,
        max_items_per_feed=max_items_per_feed,
        feed_urls=feed_urls,
        deduplicate=deduplicate,
        max_workers=max_workers,
    )

    return {
        "ok": True,
        "total": len(items),
        "keywords": keywords or [],
        "max_items_per_feed": max_items_per_feed,
        "deduplicate": deduplicate,
        "max_workers": max_workers,
        "stats": asdict(stats),
        "items": [asdict(item) for item in items],
    }


def split_query_to_keywords(query: str) -> List[str]:
    if not query:
        return []
    return [x.strip() for x in query.split() if x.strip()]

# =============================
# CLI
# =============================
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch news from RSS feeds and output JSON."
    )
    parser.add_argument(
        "query",
        nargs="?",
        default="",
        help="Query string from OpenClaw plugin"
    )
    parser.add_argument(
        "--keywords",
        nargs="*",
        default=[],
        help="Keywords to filter news, e.g. --keywords AI OpenAI DeepSeek",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Disable all log output (silent mode).",
    )
    parser.add_argument(
        "--max-items",
        type=int,
        default=10,
        help="Maximum number of entries to scan per feed.",
    )
    parser.add_argument(
        "--no-dedup",
        action="store_true",
        help="Disable deduplication.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=None,
        help="Number of concurrent workers for fetching feeds.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    if args.quiet:
        logging.disable(logging.CRITICAL)

    max_items = max(1, args.max_items)
    workers = None if args.workers is None else max(1, args.workers)
    
    keywords = args.keywords or split_query_to_keywords(args.query)

    result = fetch_news_as_dict(
        keywords=keywords,
        max_items_per_feed=max_items,
        deduplicate=not args.no_dedup,
        max_workers=workers,
    )

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
