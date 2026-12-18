# src/rss_reader.py

import calendar
import feedparser
import requests
import json
import os
import logging
import time

CACHE_FILE = os.path.join("data", "cache.json")

# Skip feed entries published more than this many days ago. Article history
# forgets a URL after HISTORY_RETENTION_DAYS, so a feed that stops updating
# (rss.cnn.com/rss/edition.rss has served the same April 2023 items since
# 2024) re-offers its old items as new every retention period. Keep this
# below HISTORY_RETENTION_DAYS. Set MAX_ARTICLE_AGE_DAYS=0 to disable.
DEFAULT_MAX_ARTICLE_AGE_DAYS = 7

def load_cache():
    """Load cache from file."""
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r") as f:
                return json.load(f)
        except Exception as e:
            logging.error(f"Error loading cache: {e}")
    return {}

def save_cache(cache):
    """Save cache to file."""
    try:
        with open(CACHE_FILE, "w") as f:
            json.dump(cache, f)
    except Exception as e:
        logging.error(f"Error saving cache: {e}")

def fetch_feeds(rss_feed_urls, max_age_days=None):
    """Fetch articles from RSS feeds.

    Parameters:
        rss_feed_urls (list): Feed URLs to fetch.
        max_age_days (int): Skip entries published more than this many
            days ago (default DEFAULT_MAX_ARTICLE_AGE_DAYS; 0 disables).
            Entries without a parseable date are kept.
    """
    if max_age_days is None:
        max_age_days = DEFAULT_MAX_ARTICLE_AGE_DAYS
    cutoff = None
    if max_age_days and max_age_days > 0:
        cutoff = time.time() - max_age_days * 86400

    articles = []
    stale_count = 0
    cache = load_cache()
    headers = {
        "User-Agent": "RSSFeedMonitor/1.0 (+team@ai4altruism.org)",
        "Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.8"
    }

    for url in rss_feed_urls:
        url = url.strip()
        feed_headers = headers.copy()

        if url in cache:
            cached_info = cache[url]
            if cached_info.get("etag"):
                feed_headers["If-None-Match"] = cached_info["etag"]
            if cached_info.get("last_modified"):
                feed_headers["If-Modified-Since"] = cached_info["last_modified"]

        try:
            response = requests.get(url, headers=feed_headers, timeout=10)
            if response.status_code == 304:
                logging.info(f"Feed not modified: {url}")
                feed_content = cache[url].get("content", "")
            elif response.status_code == 200:
                feed_content = response.text
                cache[url] = {
                    "etag": response.headers.get("ETag"),
                    "last_modified": response.headers.get("Last-Modified"),
                    "content": feed_content
                }
            else:
                logging.warning(f"Received status code {response.status_code} for {url}")
                continue

            parsed_feed = feedparser.parse(feed_content)
            if parsed_feed.bozo:
                # bozo is also set for recoverable problems (a stray entity,
                # an encoding override, a truncated tail) when entries still
                # parsed; skip the feed only when nothing came through.
                if not parsed_feed.entries:
                    logging.warning(f"Error parsing feed: {url}. Error: {parsed_feed.bozo_exception}")
                    continue
                logging.warning(
                    f"Feed {url} parsed with a recoverable error ({parsed_feed.bozo_exception}); "
                    f"keeping {len(parsed_feed.entries)} entries."
                )

            for entry in parsed_feed.entries:
                # Age guard: feedparser normalizes *_parsed to UTC
                published = entry.get("published_parsed") or entry.get("updated_parsed")
                if cutoff and published:
                    try:
                        if calendar.timegm(published) < cutoff:
                            stale_count += 1
                            continue
                    except (TypeError, ValueError, OverflowError):
                        pass
                articles.append({
                    "title": entry.get("title", ""),
                    "link": entry.get("link", ""),
                    "summary": entry.get("summary", ""),
                    "published": entry.get("published", ""),
                })

        except Exception as e:
            logging.error(f"Exception fetching feed {url}: {e}")

    save_cache(cache)

    if stale_count:
        logging.info(
            f"Skipped {stale_count} feed entries older than {max_age_days} days"
        )
    return articles
