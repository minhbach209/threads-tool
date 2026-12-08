from __future__ import annotations

import asyncio
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from PIL import Image, ImageDraw

from src.config import load_config
from src.models import MediaItem, ThreadComment, ThreadPost, VideoSegment
from src.renderer.card_renderer import render_all_cards
from src.renderer.video_composer import compose_video
from src.tts.edge_voice import synthesize_edge_tts
from src.tts.text_cleaner import clean_author_for_tts, clean_for_tts


def _make_sample_image(path: Path, color: tuple[int, int, int], label: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (900, 620), color=color)
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 40, 860, 580], outline=(255, 255, 255), width=6)
    draw.text((80, 290), label, fill=(255, 255, 255))
    img.save(path)
    return path


async def run_smoke_test() -> Path:
    cfg = load_config("config.yaml")
    work_dir = cfg.resolve_path(cfg.paths.cache_dir) / "smoke_test"
    media_dir = work_dir / "media"

    sample_img = _make_sample_image(media_dir / "sample_post.png", (45, 72, 135), "Threads Sample Photo")

    post = ThreadPost(
        platform="threads",
        post_id="smoke_001",
        url="https://www.threads.net/@demo/post/smoke_001",
        author="minh.dev",
        display_name="Minh Developer",
        verified=True,
        text="Mọi người nghĩ sao về việc tự động làm video từ bài Thread hot kèm bình luận nổi bật?",
        likes=12400,
        replies_count=348,
        media=[MediaItem(url="local://sample", local_path=sample_img)],
        comments=[
            ThreadComment(
                author="linh.chill",
                display_name="Linh Chill",
                text="Ý tưởng này quá hay luôn, tách 2 giọng đọc bài và đọc bình luận nghe cuốn cực kỳ!",
                likes=2850,
            ),
            ThreadComment(
                author="tuan.creator",
                display_name="Tuấn Creator",
                text="Nhớ chèn thêm video nền gameplay ở dưới là giữ chân người xem tới hết clip.",
                likes=1420,
            ),
        ],
    )

    post_cards, comment_cards, _, _ = await render_all_cards(post, work_dir, cfg)
    assert len(post_cards) == 1 and post_cards[0].exists()
    assert len(comment_cards) == 2

    audio_dir = work_dir / "audio"
    segments: list[VideoSegment] = []

    p_audio, p_dur, p_timings = await synthesize_edge_tts(
        clean_for_tts(post.text),
        cfg.tts.post_voice,
        cfg.tts.post_rate,
        audio_dir / "post.mp3",
    )
    segments.append(
        VideoSegment(
            kind="post",
            index=0,
            spoken_text=post.text,
            display_text=post.text,
            audio_path=p_audio,
            duration_sec=p_dur,
            card_paths=post_cards,
            word_timings=p_timings,
        )
    )

    for idx, c in enumerate(post.comments):
        spoken = (
            f"{cfg.tts.comment_intro_template.format(author=clean_author_for_tts(c.display_name, c.author))} "
            f"{clean_for_tts(c.text)}"
        )
        c_audio, c_dur, c_timings = await synthesize_edge_tts(
            spoken,
            cfg.tts.comment_voice,
            cfg.tts.comment_rate,
            audio_dir / f"comment_{idx}.mp3",
        )
        segments.append(
            VideoSegment(
                kind="comment",
                index=idx + 1,
                spoken_text=spoken,
                display_text=c.text,
                audio_path=c_audio,
                duration_sec=c_dur,
                card_paths=comment_cards[idx],
                word_timings=c_timings,
            )
        )

    out_mp4 = cfg.resolve_path(cfg.paths.output_dir) / "smoke_test_output.mp4"
    compose_video(segments, work_dir, out_mp4, cfg)
    assert out_mp4.exists() and out_mp4.stat().st_size > 10_000
    return out_mp4


if __name__ == "__main__":
    result = asyncio.run(run_smoke_test())
    print(f"SMOKE TEST PASSED: {result} ({result.stat().st_size} bytes)")
