from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from rich.console import Console

from src.config import AppConfig
from src.models import ThreadComment, ThreadPost, VideoSegment
from src.renderer.card_renderer import render_all_cards
from src.renderer.video_composer import compose_video
from src.scrapers import scrape_thread
from src.scrapers.base import slugify_id
from src.tts.edge_voice import generate_silence_wav, probe_audio_duration, synthesize_edge_tts
from src.tts.text_cleaner import clean_author_for_tts, clean_for_tts

console = Console()


def _safe_filename(post: ThreadPost) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    author = re.sub(r"[^a-zA-Z0-9_-]+", "", post.author)[:24] or "user"
    pid = slugify_id(post.post_id)[:24]
    return f"{post.platform}_{author}_{pid}_{stamp}.mp4"


def save_post_metadata(post: ThreadPost, work_dir: Path) -> None:
    def _serialize(obj: object) -> object:
        if isinstance(obj, Path):
            return str(obj)
        raise TypeError

    meta_path = work_dir / "post_data.json"
    meta_path.write_text(
        json.dumps(asdict(post), ensure_ascii=False, indent=2, default=_serialize),
        encoding="utf-8",
    )


def _build_comment_spoken_text(comment: ThreadComment, c_body: str, cfg: AppConfig) -> str:
    if not cfg.tts.announce_comment:
        return c_body

    use_label = cfg.tts.announce_label
    use_author = cfg.tts.announce_author
    if not use_label and not use_author:
        return c_body

    author_spoken = clean_author_for_tts(comment.display_name, comment.author)
    reply_to_spoken = clean_author_for_tts("", comment.reply_to) if comment.reply_to else ""

    if comment.is_subreply:
        if use_label and use_author:
            if reply_to_spoken:
                intro = cfg.tts.subreply_intro_template.format(
                    author=author_spoken,
                    reply_to=reply_to_spoken,
                )
            else:
                intro = f"Bình luận trả lời từ {author_spoken}:"
        elif use_label:
            intro = "Bình luận trả lời:"
        else:
            intro = f"{author_spoken} nói:"
    else:
        if use_label and use_author:
            intro = cfg.tts.comment_intro_template.format(author=author_spoken)
        elif use_label:
            intro = "Bình luận nổi bật:"
        else:
            intro = f"{author_spoken} nói:"

    return f"{intro} {c_body}".strip()


def get_post_work_dir(post: ThreadPost, cfg: AppConfig) -> Path:
    work_dir = cfg.resolve_path(cfg.paths.cache_dir) / slugify_id(f"{post.platform}_{post.post_id}")
    work_dir.mkdir(parents=True, exist_ok=True)
    return work_dir


async def render_post_to_video(
    post: ThreadPost,
    cfg: AppConfig,
    *,
    bg_video_override: Path | None = None,
    use_bg_video: bool = True,
    bg_source_start: float = 0.0,
    bg_clip_start: float | None = None,
    bg_clip_end: float | None = None,
    music_override: Path | None = None,
    use_music: bool = True,
    music_source_start: float = 0.0,
    music_clip_start: float | None = None,
    music_clip_end: float | None = None,
    creator_tag: str = "",
    logo_path: Path | None = None,
    show_watermark: bool = False,
    watermark_corner: str = "top-right",
    outro_enabled: bool = False,
    outro_text: str = "",
    outro_voice: str = "",
    outro_rate: str = "",
    segment_gap_sec: float = 0.28,
    min_image_display_sec: float = 0.0,
    show_image_card_info: bool = True,
    read_image_comment: bool = True,
    sfx_enabled: bool = True,
    render_preset: str = "balanced_1080p",
    card_position: str = "center_up",
    subtitle_style: str = "white_bold",
    progress_cb: Callable[[int, str], None] | None = None,
) -> Path:
    def notify(pct: int, msg: str) -> None:
        if progress_cb:
            progress_cb(pct, msg)

    work_dir = get_post_work_dir(post, cfg)
    save_post_metadata(post, work_dir)

    notify(20, "Đang render card bài viết, bình luận, logo & outro...")
    post_cards, comment_cards, watermark_png, outro_png = await render_all_cards(
        post,
        work_dir,
        cfg,
        creator_tag=creator_tag,
        logo_path=logo_path,
        render_watermark=show_watermark,
        render_outro=outro_enabled,
        outro_text=outro_text,
        show_image_card_info=show_image_card_info,
    )

    notify(42, "Đang tạo giọng đọc AI (Edge-TTS)...")
    audio_dir = work_dir / "audio"
    segments: list[VideoSegment] = []

    post_spoken = (
        clean_for_tts(post.spoken_text)
        if (post.spoken_text is not None and post.spoken_text.strip())
        else clean_for_tts(post.text)
    )
    post_ocr_parts = [clean_for_tts(m.ocr_text) for m in post.media if m.read_ocr and m.ocr_text.strip()]
    if post_ocr_parts:
        ocr_joined = ". ".join(post_ocr_parts)
        post_spoken = f"{post_spoken}. {ocr_joined}".strip(" .") if post_spoken else ocr_joined
    if not post_spoken:
        post_spoken = f"Bài viết từ {clean_author_for_tts(post.display_name, post.author)}"
    post_audio, post_dur, post_timings = await synthesize_edge_tts(
        text=post_spoken,
        voice=cfg.tts.post_voice,
        rate=cfg.tts.post_rate,
        out_audio_path=audio_dir / "post.mp3",
    )
    post_has_media = any(m.local_path and m.local_path.exists() for m in post.media)
    segments.append(
        VideoSegment(
            kind="post",
            index=0,
            spoken_text=post_spoken,
            display_text=post.text,
            audio_path=post_audio,
            duration_sec=post_dur,
            card_paths=post_cards,
            word_timings=post_timings,
            has_media=post_has_media,
        )
    )

    total_comments = max(1, len(post.comments))
    for idx, comment in enumerate(post.comments):
        c_has_media = any(m.local_path and m.local_path.exists() for m in comment.media)
        raw_speech = (
            comment.spoken_text
            if (comment.spoken_text is not None and comment.spoken_text.strip())
            else comment.text
        )
        c_body = clean_for_tts(raw_speech)
        c_ocr_parts = [clean_for_tts(m.ocr_text) for m in comment.media if m.read_ocr and m.ocr_text.strip()]
        if c_ocr_parts:
            ocr_joined = ". ".join(c_ocr_parts)
            c_body = f"{c_body}. {ocr_joined}".strip(" .") if c_body else ocr_joined
        if not c_body and not c_has_media:
            continue

        pct = 42 + int(25 * (idx + 1) / total_comments)
        if c_has_media and not read_image_comment:
            notify(pct, f"Đang tạo khoảng chiếu ảnh bình luận #{idx + 1}...")
            sil_dur = max(2.5, (min_image_display_sec or 3.0) * len(comment_cards[idx]))
            c_audio = generate_silence_wav(audio_dir / f"comment_{idx}_silent.wav", sil_dur)
            c_dur = probe_audio_duration(c_audio) or sil_dur
            segments.append(
                VideoSegment(
                    kind="comment",
                    index=idx + 1,
                    spoken_text="",
                    display_text=comment.text,
                    audio_path=c_audio,
                    duration_sec=c_dur,
                    card_paths=comment_cards[idx],
                    word_timings=[],
                    has_media=True,
                )
            )
            continue

        if not c_body:
            c_body = "Xem bình luận hình ảnh."
        c_spoken = _build_comment_spoken_text(comment, c_body, cfg)

        # Nếu là bình luận trả lời lại (sub-reply), đổi sang giọng đối đáp cho tự nhiên
        voice_to_use = (
            cfg.tts.post_voice
            if (comment.is_subreply and cfg.tts.post_voice != cfg.tts.comment_voice)
            else cfg.tts.comment_voice
        )
        rate_to_use = cfg.tts.post_rate if comment.is_subreply else cfg.tts.comment_rate

        notify(pct, f"Đang tạo giọng đọc bình luận #{idx + 1}...")
        c_audio, c_dur, c_timings = await synthesize_edge_tts(
            text=c_spoken,
            voice=voice_to_use,
            rate=rate_to_use,
            out_audio_path=audio_dir / f"comment_{idx}.mp3",
        )
        segments.append(
            VideoSegment(
                kind="comment",
                index=idx + 1,
                spoken_text=c_spoken,
                display_text=comment.text,
                audio_path=c_audio,
                duration_sec=c_dur,
                card_paths=comment_cards[idx],
                word_timings=c_timings,
                has_media=c_has_media,
            )
        )

    watermark_end_sec: float | None = None
    if outro_enabled and outro_png is not None:
        pre_outro_est = 0.18 + sum(s.duration_sec + 0.28 + (0.17 if i > 0 else 0.0) for i, s in enumerate(segments))
        outro_spoken = clean_for_tts(outro_text)
        if not outro_spoken and creator_tag.strip():
            outro_spoken = f"Cảm ơn các bạn đã xem video từ {clean_author_for_tts('', creator_tag)}."
        if outro_spoken:
            notify(70, "Đang tạo giọng đọc Outro cuối clip...")
            o_audio, o_dur, o_timings = await synthesize_edge_tts(
                text=outro_spoken,
                voice=outro_voice or cfg.tts.post_voice,
                rate=outro_rate or cfg.tts.post_rate,
                out_audio_path=audio_dir / "outro.mp3",
            )
            segments.append(
                VideoSegment(
                    kind="outro",
                    index=len(segments),
                    spoken_text=outro_spoken,
                    display_text=outro_text,
                    audio_path=o_audio,
                    duration_sec=o_dur,
                    card_paths=[outro_png],
                    word_timings=o_timings,
                )
            )
            watermark_end_sec = pre_outro_est

    notify(75, "Đang ghép video nền 9:16, logo, phụ đề & âm thanh (FFmpeg)...")
    output_mp4 = cfg.resolve_path(cfg.paths.output_dir) / _safe_filename(post)
    compose_video(
        segments,
        work_dir,
        output_mp4,
        cfg,
        bg_video_override=bg_video_override,
        use_bg_video=use_bg_video,
        bg_source_start=bg_source_start,
        bg_clip_start=bg_clip_start,
        bg_clip_end=bg_clip_end,
        music_override=music_override,
        use_music=use_music,
        music_source_start=music_source_start,
        music_clip_start=music_clip_start,
        music_clip_end=music_clip_end,
        watermark_path=watermark_png,
        watermark_corner=watermark_corner,
        watermark_end_sec=watermark_end_sec,
        segment_gap_sec=segment_gap_sec,
        min_image_display_sec=min_image_display_sec,
        sfx_enabled=sfx_enabled,
        render_preset=render_preset,
        card_position=card_position,
        subtitle_style=subtitle_style,
    )
    notify(100, f"Hoàn tất! Đã xuất {output_mp4.name}")
    return output_mp4


async def process_link(url: str, cfg: AppConfig, dry_run: bool = False) -> Path | None:
    console.print(f"\n[bold cyan]▶ Đang xử lý link:[/bold cyan] {url}")

    console.print("  [yellow]1/4[/yellow] Đang lấy nội dung bài, ảnh và bình luận hot...")
    post = await scrape_thread(url, cfg)

    work_dir = get_post_work_dir(post, cfg)
    save_post_metadata(post, work_dir)

    console.print(
        f"      ✓ Tác giả: [bold]@{post.author}[/bold] | "
        f"Ảnh: {len(post.media)} | Bình luận hot: {len(post.comments)}"
    )
    if dry_run:
        console.print(
            f"  [green]Dry-run hoàn tất.[/green] Đã lưu dữ liệu tại: {work_dir / 'post_data.json'}"
        )
        return None

    console.print("  [yellow]2-4/4[/yellow] Đang render card, tạo giọng đọc & dựng video 9:16...")
    output_mp4 = await render_post_to_video(post, cfg)
    console.print(f"  [bold green]✓ Xong![/bold green] Video đã xuất: {output_mp4}")
    return output_mp4


async def process_batch(urls: list[str], cfg: AppConfig, dry_run: bool = False) -> list[Path]:
    results: list[Path] = []
    for i, url in enumerate(urls, start=1):
        console.print(f"\n[bold magenta]=== [{i}/{len(urls)}] ===[/bold magenta]")
        try:
            out = await process_link(url, cfg, dry_run=dry_run)
            if out:
                results.append(out)
        except Exception as exc:
            console.print(f"[bold red]✗ Lỗi với link {url}:[/bold red] {exc}")
    return results
