from __future__ import annotations

import base64
import html
import mimetypes
from pathlib import Path

from playwright.async_api import async_playwright

from src.config import AppConfig
from src.models import ThreadPost


def _img_to_data_uri(path: Path | None) -> str | None:
    if not path or not path.exists() or path.stat().st_size == 0:
        return None
    mime, _ = mimetypes.guess_type(str(path))
    if not mime:
        mime = "image/jpeg"
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _fmt_count(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def _theme_vars(theme: str) -> dict[str, str]:
    if theme == "light":
        return {
            "card_bg": "rgba(255, 255, 255, 0.96)",
            "card_border": "rgba(15, 23, 42, 0.10)",
            "text_primary": "#0f172a",
            "text_secondary": "#64748b",
            "badge_bg": "linear-gradient(135deg, #111827, #334155)",
            "badge_text": "#ffffff",
            "comment_badge_bg": "linear-gradient(135deg, #f97316, #ec4899)",
            "subreply_badge_bg": "linear-gradient(135deg, #6366f1, #06b6d4)",
            "divider": "rgba(15, 23, 42, 0.08)",
            "media_bg": "#f1f5f9",
            "wm_bg": "rgba(255, 255, 255, 0.88)",
            "wm_text": "#0f172a",
        }
    return {
        "card_bg": "rgba(18, 20, 26, 0.94)",
        "card_border": "rgba(255, 255, 255, 0.14)",
        "text_primary": "#f8fafc",
        "text_secondary": "#94a3b8",
        "badge_bg": "linear-gradient(135deg, #27272a, #3f3f46)",
        "badge_text": "#f8fafc",
        "comment_badge_bg": "linear-gradient(135deg, #f97316, #db2777)",
        "subreply_badge_bg": "linear-gradient(135deg, #6366f1, #06b6d4)",
        "divider": "rgba(255, 255, 255, 0.10)",
        "media_bg": "#0f1116",
        "wm_bg": "rgba(15, 18, 26, 0.82)",
        "wm_text": "#f8fafc",
    }


VERIFIED_SVG = """
<svg width="22" height="22" viewBox="0 0 24 24" fill="none" style="flex-shrink:0;">
  <circle cx="12" cy="12" r="10" fill="#0095F6"/>
  <path d="M8.5 12.5L10.8 14.8L15.8 9.5" stroke="white" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
"""

HEART_SVG = """
<svg width="24" height="24" viewBox="0 0 24 24" fill="#ef4444">
  <path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z"/>
</svg>
"""

COMMENT_SVG = """
<svg width="23" height="23" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
  <path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/>
</svg>
"""


def _build_card_html(
    *,
    theme: str,
    badge_label: str,
    badge_kind: str,  # "post" | "comment" | "subreply"
    display_name: str,
    username: str,
    verified: bool,
    avatar_uri: str | None,
    body_text: str,
    media_uri: str | None,
    likes: int,
    replies: int | None,
    show_info_with_image: bool = True,
) -> str:
    v = _theme_vars(theme)
    safe_name = html.escape(display_name or username)
    safe_user = html.escape(username)
    safe_body = html.escape(body_text).replace("\n", "<br>")
    initial = html.escape((username[:1] or "T").upper())

    text_len = len(body_text)
    if media_uri:
        font_size = 28 if text_len < 180 else (24 if text_len < 360 else 21)
    else:
        font_size = 34 if text_len < 140 else (29 if text_len < 300 else 24)

    avatar_html = (
        f'<img class="avatar" src="{avatar_uri}" />'
        if avatar_uri
        else f'<div class="avatar avatar-fallback">{initial}</div>'
    )
    verified_html = VERIFIED_SVG if verified else ""
    if badge_kind == "subreply":
        badge_bg = v["subreply_badge_bg"]
    elif badge_kind == "comment":
        badge_bg = v["comment_badge_bg"]
    else:
        badge_bg = v["badge_bg"]

    media_html = (
        f'<div class="media-box"><img class="post-media" src="{media_uri}" /></div>'
        if media_uri
        else ""
    )
    replies_html = (
        f'<div class="stat">{COMMENT_SVG}<span>{_fmt_count(replies)}</span></div>'
        if replies is not None
        else ""
    )

    hide_chrome = (media_uri is not None) and (not show_info_with_image)
    author_block = (
        ""
        if hide_chrome
        else f"""
      <div class="author-row">
        {avatar_html}
        <div class="author-meta">
          <div class="name-line">
            <span>{safe_name}</span>
            {verified_html}
          </div>
          <div class="handle">@{safe_user}</div>
        </div>
      </div>
      <div class="body-text">{safe_body}</div>"""
    )
    footer_block = (
        ""
        if hide_chrome
        else f"""
      <div class="footer">
        <div class="stat">{HEART_SVG}<span>{_fmt_count(likes)}</span></div>
        {replies_html}
      </div>"""
    )

    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    background: transparent;
    font-family: "Segoe UI", "Inter", system-ui, -apple-system, sans-serif;
  }}
  .wrapper {{
    width: 960px;
    padding: 24px;
    background: transparent;
  }}
  .card {{
    background: {v["card_bg"]};
    border: 2px solid {v["card_border"]};
    border-radius: 32px;
    padding: 34px 36px;
    box-shadow: 0 22px 54px rgba(0, 0, 0, 0.48);
    color: {v["text_primary"]};
  }}
  .top-row {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 22px;
  }}
  .badge {{
    display: inline-flex;
    align-items: center;
    gap: 8px;
    padding: 8px 18px;
    border-radius: 999px;
    background: {badge_bg};
    color: {v["badge_text"]};
    font-size: 20px;
    font-weight: 700;
    letter-spacing: 0.4px;
  }}
  .author-row {{
    display: flex;
    align-items: center;
    gap: 18px;
    margin-bottom: 22px;
  }}
  .avatar {{
    width: 74px;
    height: 74px;
    border-radius: 50%;
    object-fit: cover;
    border: 2px solid {v["card_border"]};
    flex-shrink: 0;
  }}
  .avatar-fallback {{
    display: flex;
    align-items: center;
    justify-content: center;
    background: linear-gradient(135deg, #6366f1, #ec4899);
    color: white;
    font-size: 30px;
    font-weight: 800;
  }}
  .author-meta {{
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }}
  .name-line {{
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 28px;
    font-weight: 700;
    color: {v["text_primary"]};
  }}
  .handle {{
    font-size: 22px;
    color: {v["text_secondary"]};
  }}
  .body-text {{
    font-size: {font_size}px;
    line-height: 1.48;
    color: {v["text_primary"]};
    word-break: break-word;
    margin-bottom: 22px;
  }}
  .media-box {{
    width: 100%;
    border-radius: 22px;
    overflow: hidden;
    background: {v["media_bg"]};
    border: 1px solid {v["card_border"]};
    margin-bottom: 22px;
    display: flex;
    justify-content: center;
    align-items: center;
  }}
  .post-media {{
    width: 100%;
    max-height: 620px;
    object-fit: contain;
    display: block;
  }}
  .footer {{
    display: flex;
    align-items: center;
    gap: 28px;
    padding-top: 18px;
    border-top: 1.5px solid {v["divider"]};
    color: {v["text_secondary"]};
    font-size: 23px;
    font-weight: 600;
  }}
  .stat {{
    display: flex;
    align-items: center;
    gap: 9px;
  }}
</style>
</head>
<body>
  <div class="wrapper" id="capture">
    <div class="card">
      <div class="top-row">
        <div class="badge">{html.escape(badge_label)}</div>
      </div>
      {author_block}
      {media_html}
      {footer_block}
    </div>
  </div>
</body>
</html>"""


def _build_watermark_html(theme: str, creator_tag: str, logo_uri: str | None) -> str:
    v = _theme_vars(theme)
    safe_tag = html.escape(creator_tag.strip())
    logo_html = f'<img class="wm-logo" src="{logo_uri}" />' if logo_uri else ""
    text_html = f'<span class="wm-text">{safe_tag}</span>' if safe_tag else ""
    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    background: transparent;
    font-family: "Segoe UI", "Inter", system-ui, sans-serif;
  }}
  .wrap {{
    display: inline-block;
    padding: 8px;
    background: transparent;
  }}
  .pill {{
    display: inline-flex;
    align-items: center;
    gap: 12px;
    padding: 10px 18px;
    border-radius: 999px;
    background: {v["wm_bg"]};
    border: 1.5px solid {v["card_border"]};
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.35);
  }}
  .wm-logo {{
    width: 42px;
    height: 42px;
    border-radius: 50%;
    object-fit: cover;
  }}
  .wm-text {{
    color: {v["wm_text"]};
    font-size: 24px;
    font-weight: 700;
    letter-spacing: 0.2px;
  }}
</style>
</head>
<body>
  <div class="wrap" id="capture">
    <div class="pill">
      {logo_html}
      {text_html}
    </div>
  </div>
</body>
</html>"""


def _build_outro_html(
    theme: str,
    creator_tag: str,
    outro_text: str,
    logo_uri: str | None,
) -> str:
    v = _theme_vars(theme)
    safe_tag = html.escape(creator_tag.strip())
    safe_cta = html.escape(outro_text.strip()).replace("\n", "<br>")
    initial = html.escape((creator_tag.lstrip("@")[:1] or "C").upper())
    logo_html = (
        f'<img class="outro-logo" src="{logo_uri}" />'
        if logo_uri
        else f'<div class="outro-logo outro-fallback">{initial}</div>'
    )
    cre_html = (
        f'<div class="cre-pill">Cre: {safe_tag}</div>'
        if safe_tag
        else ""
    )
    cta_html = f'<div class="cta-text">{safe_cta}</div>' if safe_cta else ""
    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    background: transparent;
    font-family: "Segoe UI", "Inter", system-ui, sans-serif;
  }}
  .wrapper {{
    width: 920px;
    padding: 24px;
    background: transparent;
  }}
  .card {{
    background: {v["card_bg"]};
    border: 2px solid {v["card_border"]};
    border-radius: 34px;
    padding: 52px 42px;
    box-shadow: 0 24px 58px rgba(0, 0, 0, 0.52);
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
    gap: 24px;
    color: {v["text_primary"]};
  }}
  .outro-logo {{
    width: 148px;
    height: 148px;
    border-radius: 50%;
    object-fit: cover;
    border: 3px solid rgba(255, 255, 255, 0.22);
    box-shadow: 0 12px 30px rgba(99, 102, 241, 0.35);
  }}
  .outro-fallback {{
    display: flex;
    align-items: center;
    justify-content: center;
    background: linear-gradient(135deg, #6366f1, #ec4899);
    color: white;
    font-size: 58px;
    font-weight: 800;
  }}
  .cre-pill {{
    padding: 10px 24px;
    border-radius: 999px;
    background: linear-gradient(135deg, #6366f1, #ec4899);
    color: #fff;
    font-size: 26px;
    font-weight: 800;
  }}
  .cta-text {{
    font-size: 34px;
    font-weight: 700;
    line-height: 1.45;
    color: {v["text_primary"]};
  }}
</style>
</head>
<body>
  <div class="wrapper" id="capture">
    <div class="card">
      {logo_html}
      {cre_html}
      {cta_html}
    </div>
  </div>
</body>
</html>"""


async def _screenshot_html(page: any, html_content: str, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    await page.set_content(html_content, wait_until="load")
    loc = page.locator("#capture")
    await loc.screenshot(path=str(out_path), omit_background=True)
    return out_path


async def render_all_cards(
    post: ThreadPost,
    work_dir: Path,
    cfg: AppConfig,
    *,
    creator_tag: str = "",
    logo_path: Path | None = None,
    render_watermark: bool = False,
    render_outro: bool = False,
    outro_text: str = "",
    show_image_card_info: bool = True,
) -> tuple[list[Path], list[list[Path]], Path | None, Path | None]:
    """Render card bài chính, bình luận (kèm ảnh bình luận & sub-reply), watermark và outro."""
    cards_dir = work_dir / "cards"
    theme = cfg.video.theme

    post_cards: list[Path] = []
    comment_cards: list[list[Path]] = []
    watermark_png: Path | None = None
    outro_png: Path | None = None

    async with async_playwright() as pw:
        browser = None
        for channel in ("chrome", "msedge", None):
            try:
                kwargs = {"headless": True}
                if channel:
                    kwargs["channel"] = channel
                browser = await pw.chromium.launch(**kwargs)
                break
            except Exception:
                continue
        if browser is None:
            raise RuntimeError("Không thể khởi chạy trình duyệt để render card.")

        try:
            page = await browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=1)
            post_avatar = _img_to_data_uri(post.avatar_path)
            platform_label = "THREADS HOT" if post.platform == "threads" else f"{post.platform.upper()} HOT"

            post_media_paths = [m.local_path for m in post.media if m.local_path and m.local_path.exists()]
            if not post_media_paths:
                html_doc = _build_card_html(
                    theme=theme,
                    badge_label=platform_label,
                    badge_kind="post",
                    display_name=post.display_name,
                    username=post.author,
                    verified=post.verified,
                    avatar_uri=post_avatar,
                    body_text=post.text,
                    media_uri=None,
                    likes=post.likes,
                    replies=post.replies_count,
                )
                post_cards.append(await _screenshot_html(page, html_doc, cards_dir / "post_0.png"))
            else:
                for idx, mpath in enumerate(post_media_paths):
                    badge = (
                        platform_label
                        if len(post_media_paths) == 1
                        else f"{platform_label} • ẢNH {idx + 1}/{len(post_media_paths)}"
                    )
                    html_doc = _build_card_html(
                        theme=theme,
                        badge_label=badge,
                        badge_kind="post",
                        display_name=post.display_name,
                        username=post.author,
                        verified=post.verified,
                        avatar_uri=post_avatar,
                        body_text=post.text,
                        media_uri=_img_to_data_uri(mpath),
                        likes=post.likes,
                        replies=post.replies_count,
                        show_info_with_image=show_image_card_info,
                    )
                    post_cards.append(await _screenshot_html(page, html_doc, cards_dir / f"post_{idx}.png"))

            hot_counter = 0
            for c_idx, comment in enumerate(post.comments):
                c_avatar = _img_to_data_uri(comment.avatar_path)
                c_media_paths = [
                    m.local_path for m in comment.media if m.local_path and m.local_path.exists()
                ]
                if comment.is_subreply:
                    badge_kind = "subreply"
                    base_badge = f"↪ TRẢ LỜI @{comment.reply_to}" if comment.reply_to else "↪ TRẢ LỜI BÌNH LUẬN"
                else:
                    hot_counter += 1
                    badge_kind = "comment"
                    base_badge = f"🔥 BÌNH LUẬN HOT #{hot_counter}"

                c_paths: list[Path] = []
                if not c_media_paths:
                    html_doc = _build_card_html(
                        theme=theme,
                        badge_label=base_badge,
                        badge_kind=badge_kind,
                        display_name=comment.display_name,
                        username=comment.author,
                        verified=comment.verified,
                        avatar_uri=c_avatar,
                        body_text=comment.text,
                        media_uri=None,
                        likes=comment.likes,
                        replies=comment.replies_count if comment.replies_count > 0 else None,
                    )
                    c_paths.append(await _screenshot_html(page, html_doc, cards_dir / f"comment_{c_idx}.png"))
                else:
                    for m_idx, mpath in enumerate(c_media_paths):
                        badge = (
                            base_badge
                            if len(c_media_paths) == 1
                            else f"{base_badge} • ẢNH {m_idx + 1}/{len(c_media_paths)}"
                        )
                        html_doc = _build_card_html(
                            theme=theme,
                            badge_label=badge,
                            badge_kind=badge_kind,
                            display_name=comment.display_name,
                            username=comment.author,
                            verified=comment.verified,
                            avatar_uri=c_avatar,
                            body_text=comment.text,
                            media_uri=_img_to_data_uri(mpath),
                            likes=comment.likes,
                            replies=comment.replies_count if comment.replies_count > 0 else None,
                            show_info_with_image=show_image_card_info,
                        )
                        c_paths.append(
                            await _screenshot_html(page, html_doc, cards_dir / f"comment_{c_idx}_{m_idx}.png")
                        )
                comment_cards.append(c_paths)

            logo_uri = _img_to_data_uri(logo_path)
            if render_watermark and (creator_tag.strip() or logo_uri):
                wm_html = _build_watermark_html(theme, creator_tag, logo_uri)
                watermark_png = await _screenshot_html(page, wm_html, cards_dir / "watermark.png")

            if render_outro and (creator_tag.strip() or outro_text.strip() or logo_uri):
                outro_html = _build_outro_html(theme, creator_tag, outro_text, logo_uri)
                outro_png = await _screenshot_html(page, outro_html, cards_dir / "outro.png")
        finally:
            await browser.close()

    return post_cards, comment_cards, watermark_png, outro_png
