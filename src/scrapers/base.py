from __future__ import annotations

import hashlib
import re
from abc import ABC, abstractmethod
from pathlib import Path
from urllib.parse import urlparse

import httpx

from src.config import AppConfig
from src.models import MediaItem, ThreadPost


def slugify_id(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", value).strip("_")
    return cleaned[:64] or hashlib.sha1(value.encode("utf-8")).hexdigest()[:12]


async def download_asset(
    url: str,
    dest_dir: Path,
    prefix: str = "img",
    referer: str = "https://www.threads.net/",
) -> Path | None:
    if not url or not url.startswith(("http://", "https://")):
        return None
    dest_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
    ext = Path(urlparse(url).path).suffix.lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
        ext = ".jpg"
    out_path = dest_dir / f"{prefix}_{digest}{ext}"
    if out_path.exists() and out_path.stat().st_size > 0:
        return out_path

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "Referer": referer,
    }
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=20.0) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code == 200 and resp.content:
                out_path.write_bytes(resp.content)
                return out_path
    except Exception:
        return None
    return None


async def download_post_assets(post: ThreadPost, cache_dir: Path, referer: str) -> None:
    media_dir = cache_dir / slugify_id(f"{post.platform}_{post.post_id}") / "media"
    if post.avatar_url:
        post.avatar_path = await download_asset(post.avatar_url, media_dir, "avatar_post", referer)

    for idx, item in enumerate(post.media):
        item.local_path = await download_asset(item.url, media_dir, f"post_{idx}", referer)

    for c_idx, comment in enumerate(post.comments):
        if comment.avatar_url:
            comment.avatar_path = await download_asset(
                comment.avatar_url, media_dir, f"avatar_c{c_idx}", referer
            )
        for m_idx, item in enumerate(comment.media):
            item.local_path = await download_asset(
                item.url, media_dir, f"c{c_idx}_{m_idx}", referer
            )


class BaseScraper(ABC):
    name: str = "base"

    @abstractmethod
    def can_handle(self, url: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    async def fetch(self, url: str, cfg: AppConfig) -> ThreadPost:
        raise NotImplementedError
