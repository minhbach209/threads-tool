from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from playwright.async_api import BrowserContext, Page, Response, async_playwright

from src.config import AppConfig
from src.models import MediaItem, ThreadComment, ThreadPost
from src.scrapers.base import BaseScraper, download_post_assets


def _pick_best_image_url(post_obj: dict[str, Any]) -> str | None:
    candidates = (post_obj.get("image_versions2") or {}).get("candidates") or []
    if not candidates:
        return None
    best = max(candidates, key=lambda c: (c.get("width") or 0) * (c.get("height") or 0))
    return best.get("url")


def _extract_media_from_post_obj(post_obj: dict[str, Any]) -> list[MediaItem]:
    items: list[MediaItem] = []
    carousel = post_obj.get("carousel_media") or []
    if carousel:
        for entry in carousel:
            url = _pick_best_image_url(entry)
            if url:
                media_type = "video_thumb" if entry.get("video_versions") else "image"
                items.append(MediaItem(url=url, media_type=media_type))
        return items

    url = _pick_best_image_url(post_obj)
    if url:
        media_type = "video_thumb" if post_obj.get("video_versions") else "image"
        items.append(MediaItem(url=url, media_type=media_type))
        return items

    giphy = post_obj.get("giphy_media_info") or {}
    if isinstance(giphy, dict):
        images = giphy.get("images") or {}
        still = (images.get("fixed_height_still") or images.get("original_still") or {}).get("url")
        if still:
            items.append(MediaItem(url=still, media_type="image"))
    return items


def _extract_caption_text(post_obj: dict[str, Any]) -> str:
    cap = (post_obj.get("caption") or {}).get("text")
    if isinstance(cap, str) and cap.strip():
        return cap.strip()
    tinfo = post_obj.get("text_post_app_info") or {}
    frags = (tinfo.get("text_fragments") or {}).get("fragments") or []
    if frags:
        joined = "".join(f.get("plaintext") or "" for f in frags if isinstance(f, dict))
        if joined.strip():
            return joined.strip()
    return ""


def _is_post_dict(obj: Any) -> bool:
    return (
        isinstance(obj, dict)
        and isinstance(obj.get("user"), dict)
        and bool(obj.get("code") or obj.get("pk") or obj.get("id"))
        and ("caption" in obj or "text_post_app_info" in obj)
    )


def _walk_threads_payload(
    obj: Any,
    posts_by_code: dict[str, dict[str, Any]],
    reply_chains: list[list[dict[str, Any]]],
    loose_replies: list[dict[str, Any]],
) -> None:
    """Trích xuất bài viết, chuỗi bình luận + trả lời bình luận từ Relay JSON / GraphQL."""
    if isinstance(obj, dict):
        # 1. Schema mới: data.media hoặc node bài viết đơn lẻ
        if _is_post_dict(obj):
            code = obj.get("code")
            if code:
                prev = posts_by_code.get(code)
                if prev is None or (obj.get("like_count") or 0) >= (prev.get("like_count") or 0):
                    merged = dict(prev or {})
                    for k, v in obj.items():
                        if v is not None:
                            merged[k] = v
                    posts_by_code[code] = merged

        # 2. Schema mới: direct_replies.edges[*].node.posts.edges[*].node (giữ nguyên chuỗi trả lời)
        if isinstance(obj.get("direct_replies"), dict):
            for edge in obj["direct_replies"].get("edges") or []:
                node = (edge or {}).get("node") or {}
                chain: list[dict[str, Any]] = []
                for post_edge in (node.get("posts") or {}).get("edges") or []:
                    rnode = (post_edge or {}).get("node")
                    if _is_post_dict(rnode):
                        chain.append(rnode)
                if chain:
                    reply_chains.append(chain)

        # 3. Schema cũ/GraphQL: thread_items
        if isinstance(obj.get("thread_items"), list):
            for item in obj["thread_items"]:
                if isinstance(item, dict) and _is_post_dict(item.get("post")):
                    p = item["post"]
                    code = p.get("code")
                    if code:
                        posts_by_code.setdefault(code, p)
                    tinfo = p.get("text_post_app_info") or {}
                    if tinfo.get("is_reply"):
                        loose_replies.append(p)

        for v in obj.values():
            _walk_threads_payload(v, posts_by_code, reply_chains, loose_replies)
    elif isinstance(obj, list):
        for v in obj:
            _walk_threads_payload(v, posts_by_code, reply_chains, loose_replies)


def _extract_post_code(url: str) -> str:
    match = re.search(r"/post/([A-Za-z0-9_-]+)", url)
    if match:
        return match.group(1)
    parts = [p for p in urlparse(url).path.split("/") if p]
    return parts[-1] if parts else "thread"


def _normalize_threads_url(url: str) -> str:
    # threads.com là domain chính thức hiện tại (link /share/... chạy ổn định trên threads.com)
    return url.replace("://threads.net", "://www.threads.com").replace(
        "://www.threads.net", "://www.threads.com"
    )


async def launch_persistent_browser(
    pw: Any,
    profile_dir: Path,
    headless: bool,
) -> BrowserContext:
    profile_dir.mkdir(parents=True, exist_ok=True)
    common_args = [
        "--disable-blink-features=AutomationControlled",
        "--no-sandbox",
    ]
    for channel in ("chrome", "msedge", None):
        try:
            kwargs: dict[str, Any] = {
                "user_data_dir": str(profile_dir),
                "headless": headless,
                "viewport": {"width": 1280, "height": 900},
                "locale": "vi-VN",
                "args": common_args,
            }
            if channel:
                kwargs["channel"] = channel
            return await pw.chromium.launch_persistent_context(**kwargs)
        except Exception:
            continue
    raise RuntimeError("Không thể khởi chạy trình duyệt Chrome/Edge/Chromium qua Playwright.")


async def open_threads_login_session(cfg: AppConfig) -> None:
    profile_dir = cfg.resolve_path(cfg.paths.browser_profile_dir)
    async with async_playwright() as pw:
        ctx = await launch_persistent_browser(pw, profile_dir, headless=False)
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto("https://www.threads.com/login", wait_until="domcontentloaded")
        print(
            "\n[Threads Login] Trình duyệt đã mở. Hãy đăng nhập tài khoản Threads nếu muốn lấy bình luận đầy đủ.\n"
            "Sau khi đăng nhập xong, hãy đóng cửa sổ trình duyệt để lưu phiên đăng nhập.\n"
        )
        while len(ctx.pages) > 0:
            await asyncio.sleep(0.8)
        await ctx.close()


class ThreadsScraper(BaseScraper):
    name = "threads"

    def can_handle(self, url: str) -> bool:
        host = urlparse(url).netloc.lower()
        return "threads.net" in host or "threads.com" in host

    async def fetch(self, url: str, cfg: AppConfig) -> ThreadPost:
        normalized_url = _normalize_threads_url(url)
        profile_dir = cfg.resolve_path(cfg.paths.browser_profile_dir)
        posts_by_code: dict[str, dict[str, Any]] = {}
        reply_chains: list[list[dict[str, Any]]] = []
        loose_replies: list[dict[str, Any]] = []

        async with async_playwright() as pw:
            ctx = await launch_persistent_browser(pw, profile_dir, headless=cfg.scraper.headless)
            try:
                page = ctx.pages[0] if ctx.pages else await ctx.new_page()

                async def on_response(resp: Response) -> None:
                    try:
                        if "graphql" in resp.url or "api/v1" in resp.url:
                            ct = resp.headers.get("content-type", "")
                            if "json" in ct or "javascript" in ct or "text/plain" in ct:
                                raw_text = await resp.text()
                                for line in raw_text.splitlines():
                                    line = line.strip()
                                    if line.startswith("{"):
                                        data = json.loads(line)
                                        _walk_threads_payload(data, posts_by_code, reply_chains, loose_replies)
                    except Exception:
                        pass

                page.on("response", on_response)
                await page.goto(
                    normalized_url,
                    wait_until="domcontentloaded",
                    timeout=cfg.scraper.timeout_seconds * 1000,
                )
                await page.wait_for_timeout(3000)

                # Cuộn nhẹ để kích hoạt tải thêm bình luận
                for _ in range(4):
                    await page.mouse.wheel(0, 1200)
                    await page.wait_for_timeout(1000)

                # Lấy code thực tế SAU KHI chuyển hướng (quan trọng với link /share/...)
                final_url = page.url
                target_code = _extract_post_code(final_url)

                # Đọc các thẻ <script type="application/json"> có liên quan tới bài viết
                script_texts: list[str] = await page.evaluate(
                    """() => Array.from(document.querySelectorAll('script[type="application/json"]'))
                        .map(s => s.textContent || '')"""
                )
                for txt in script_texts:
                    # Bỏ qua script feed gợi ý toàn cầu không chứa code bài hoặc bình luận
                    if target_code not in txt and "direct_replies" not in txt:
                        continue
                    try:
                        _walk_threads_payload(json.loads(txt), posts_by_code, reply_chains, loose_replies)
                    except Exception:
                        continue

                post = self._build_post_from_json(
                    final_url,
                    target_code,
                    posts_by_code,
                    reply_chains,
                    loose_replies,
                    cfg,
                )
                if post is None:
                    post = await self._fallback_dom_extract(page, final_url, target_code, cfg)
            finally:
                await ctx.close()

        await download_post_assets(post, cfg.resolve_path(cfg.paths.cache_dir), "https://www.threads.com/")
        return post

    def _build_post_from_json(
        self,
        url: str,
        target_code: str,
        posts_by_code: dict[str, dict[str, Any]],
        reply_chains: list[list[dict[str, Any]]],
        loose_replies: list[dict[str, Any]],
        cfg: AppConfig,
    ) -> ThreadPost | None:
        main_obj = posts_by_code.get(target_code)
        if main_obj is None:
            return None

        main_pk = str(main_obj.get("pk") or "")
        main_user = main_obj.get("user") or {}
        main_author = main_user.get("username") or "threads_user"
        main_caption = _extract_caption_text(main_obj)
        reply_info = main_obj.get("text_post_app_info") or {}

        seen_comment_keys: set[str] = set()

        def _make_comment(p: dict[str, Any], is_subreply: bool, reply_to: str) -> ThreadComment | None:
            if p.get("code") == target_code:
                return None
            tinfo = p.get("text_post_app_info") or {}
            root_author = (tinfo.get("root_post_author") or {}).get("username")
            reply_to_pk = str(tinfo.get("reply_to_post_id") or "")
            if not is_subreply and root_author and root_author != main_author and reply_to_pk and reply_to_pk != main_pk:
                return None

            c_text = _extract_caption_text(p)
            c_media = _extract_media_from_post_obj(p)
            if len(c_text) < cfg.scraper.min_comment_length and not c_media:
                return None

            c_user = p.get("user") or {}
            c_author = c_user.get("username") or "user"
            dedup_key = f"{c_author}:{c_text[:80]}"
            if dedup_key in seen_comment_keys:
                return None
            seen_comment_keys.add(dedup_key)

            return ThreadComment(
                author=c_author,
                display_name=c_user.get("full_name") or c_author,
                avatar_url=c_user.get("profile_pic_url") or "",
                text=c_text or "(Bình luận bằng hình ảnh)",
                likes=int(p.get("like_count") or 0),
                replies_count=int(tinfo.get("direct_reply_count") or 0),
                verified=bool(c_user.get("is_verified")),
                is_subreply=is_subreply,
                reply_to=reply_to,
                media=c_media,
            )

        # Xây dựng các chuỗi bình luận (bình luận cha + các bình luận trả lời nó)
        built_chains: list[list[ThreadComment]] = []
        for raw_chain in reply_chains:
            chain_comments: list[ThreadComment] = []
            parent_author = ""
            for idx, p in enumerate(raw_chain):
                is_sub = idx > 0
                c = _make_comment(p, is_subreply=is_sub, reply_to=parent_author if is_sub else "")
                if c is not None:
                    if not is_sub:
                        parent_author = c.author
                    chain_comments.append(c)
            if chain_comments:
                built_chains.append(chain_comments)

        if cfg.scraper.sort_comments_by == "likes":
            built_chains.sort(
                key=lambda ch: (ch[0].likes, max(x.likes for x in ch)),
                reverse=True,
            )

        comments: list[ThreadComment] = []
        for ch in built_chains:
            for item in ch:
                comments.append(item)
                if len(comments) >= cfg.scraper.max_comments:
                    break
            if len(comments) >= cfg.scraper.max_comments:
                break

        if len(comments) < cfg.scraper.max_comments:
            for p in loose_replies:
                c = _make_comment(p, is_subreply=False, reply_to="")
                if c is not None:
                    comments.append(c)
                    if len(comments) >= cfg.scraper.max_comments:
                        break

        return ThreadPost(
            platform="threads",
            post_id=main_obj.get("code") or target_code,
            url=url,
            author=main_author,
            display_name=main_user.get("full_name") or main_author,
            avatar_url=main_user.get("profile_pic_url") or "",
            text=main_caption,
            likes=int(main_obj.get("like_count") or 0),
            replies_count=int(reply_info.get("direct_reply_count") or len(comments)),
            verified=bool(main_user.get("is_verified")),
            media=_extract_media_from_post_obj(main_obj),
            comments=comments,
        )

    async def _fallback_dom_extract(
        self,
        page: Page,
        url: str,
        target_code: str,
        cfg: AppConfig,
    ) -> ThreadPost:
        data = await page.evaluate(
            """() => {
                const ogTitle = document.querySelector('meta[property="og:title"]')?.content || '';
                const ogDesc = document.querySelector('meta[property="og:description"]')?.content || '';
                const ogImg = document.querySelector('meta[property="og:image"]')?.content || '';
                const spans = Array.from(document.querySelectorAll('div[data-pressable-container="true"]'));
                const blocks = [];
                for (const el of spans) {
                    const text = (el.innerText || '').trim();
                    if (text.length > 5) {
                        const imgs = Array.from(el.querySelectorAll('img'))
                            .map(i => ({ src: i.src, alt: i.alt || '', w: i.naturalWidth || 0 }))
                            .filter(i => i.src && i.w >= 120);
                        blocks.push({ text, imgs });
                    }
                }
                return { ogTitle, ogDesc, ogImg, blocks: blocks.slice(0, 15) };
            }"""
        )

        match_author = re.search(r"@([A-Za-z0-9_.]+)", url)
        author = match_author.group(1) if match_author else "threads_user"
        main_text = (data.get("ogDesc") or "").strip()
        media: list[MediaItem] = []

        blocks = data.get("blocks") or []
        comments: list[ThreadComment] = []
        if blocks:
            if not main_text:
                main_text = blocks[0]["text"]
            for img in blocks[0].get("imgs") or []:
                media.append(MediaItem(url=img["src"]))
            for b in blocks[1:]:
                lines = [ln.strip() for ln in b["text"].splitlines() if ln.strip()]
                if len(lines) < 2:
                    continue
                c_author = lines[0].lstrip("@")
                c_body = " ".join(lines[1:])
                if len(c_body) >= cfg.scraper.min_comment_length and c_body != main_text:
                    comments.append(ThreadComment(author=c_author, text=c_body))
        elif data.get("ogImg"):
            media.append(MediaItem(url=data["ogImg"]))

        if not main_text:
            raise RuntimeError(
                f"Không trích xuất được nội dung từ {url}. Thử bấm 'Đăng nhập Threads' trước."
            )

        return ThreadPost(
            platform="threads",
            post_id=target_code,
            url=url,
            author=author,
            display_name=author,
            text=main_text,
            media=media,
            comments=comments[: cfg.scraper.max_comments],
        )
