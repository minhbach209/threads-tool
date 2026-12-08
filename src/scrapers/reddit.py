from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import urlparse

import httpx

from src.config import AppConfig
from src.models import MediaItem, ThreadComment, ThreadPost
from src.scrapers.base import BaseScraper, download_post_assets


def _extract_reddit_media(post_data: dict[str, Any]) -> list[MediaItem]:
    items: list[MediaItem] = []
    if post_data.get("is_gallery") and post_data.get("media_metadata"):
        gallery_items = (post_data.get("gallery_data") or {}).get("items") or []
        meta = post_data["media_metadata"]
        for entry in gallery_items:
            mid = entry.get("media_id")
            if mid and mid in meta:
                s = (meta[mid].get("s") or {}).get("u")
                if s:
                    items.append(MediaItem(url=html.unescape(s)))
        if items:
            return items

    url = post_data.get("url_overridden_by_dest") or post_data.get("url") or ""
    if re.search(r"\.(jpg|jpeg|png|webp)(\?.*)?$", url, re.I):
        items.append(MediaItem(url=html.unescape(url)))
        return items

    preview_imgs = (post_data.get("preview") or {}).get("images") or []
    for pimg in preview_imgs:
        src = ((pimg.get("source") or {}).get("url")) or ""
        if src:
            items.append(MediaItem(url=html.unescape(src)))
    return items


class RedditScraper(BaseScraper):
    name = "reddit"

    def can_handle(self, url: str) -> bool:
        host = urlparse(url).netloc.lower()
        return "reddit.com" in host or "redd.it" in host

    async def fetch(self, url: str, cfg: AppConfig) -> ThreadPost:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ThreadVideoBot/1.0",
        }
        async with httpx.AsyncClient(follow_redirects=True, timeout=25.0) as client:
            resp = await client.get(url, headers=headers)
            final_url = str(resp.url).split("?")[0].rstrip("/")
            json_url = f"{final_url}.json?limit=50&sort=top"
            jresp = await client.get(json_url, headers=headers)
            jresp.raise_for_status()
            payload = jresp.json()

        post_data = payload[0]["data"]["children"][0]["data"]
        title = (post_data.get("title") or "").strip()
        selftext = (post_data.get("selftext") or "").strip()
        full_text = f"{title}\n\n{selftext}".strip() if selftext else title

        comments: list[ThreadComment] = []
        raw_comments = payload[1]["data"]["children"]
        for child in raw_comments:
            if child.get("kind") != "t1":
                continue
            cdata = child.get("data") or {}
            author = cdata.get("author") or ""
            body = (cdata.get("body") or "").strip()
            if not author or author in {"AutoModerator", "[deleted]"}:
                continue
            if body in {"[deleted]", "[removed]"} or len(body) < cfg.scraper.min_comment_length:
                continue
            comments.append(
                ThreadComment(
                    author=author,
                    display_name=f"u/{author}",
                    text=body,
                    likes=int(cdata.get("score") or 0),
                )
            )

        if cfg.scraper.sort_comments_by == "likes":
            comments.sort(key=lambda c: c.likes, reverse=True)

        post = ThreadPost(
            platform="reddit",
            post_id=post_data.get("id") or "reddit",
            url=final_url,
            author=post_data.get("author") or "redditor",
            display_name=f"r/{post_data.get('subreddit', 'reddit')}",
            text=full_text,
            likes=int(post_data.get("score") or 0),
            replies_count=int(post_data.get("num_comments") or len(comments)),
            media=_extract_reddit_media(post_data),
            comments=comments[: cfg.scraper.max_comments],
        )
        await download_post_assets(post, cfg.resolve_path(cfg.paths.cache_dir), "https://www.reddit.com/")
        return post
