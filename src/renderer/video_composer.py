from __future__ import annotations

import os
import random
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from src.config import AppConfig
from src.models import VideoSegment, WordTiming
from src.tts.edge_voice import generate_pop_wav, get_ffmpeg_exe

_BELOW_NORMAL_PRIORITY = 0x00004000
_SUBPROC_FLAGS = (
    (getattr(subprocess, "CREATE_NO_WINDOW", 0) | _BELOW_NORMAL_PRIORITY)
    if os.name == "nt"
    else 0
)

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg"}


@dataclass
class TimelineSlot:
    card_path: Path
    start_sec: float
    end_sec: float


def _to_pcm_wav(ffmpeg: str, src: Path, dst_wav: Path) -> bytes:
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(src),
            "-ar",
            "44100",
            "-ac",
            "2",
            "-f",
            "s16le",
            "-acodec",
            "pcm_s16le",
            str(dst_wav),
        ],
        check=True,
        capture_output=True,
        creationflags=_SUBPROC_FLAGS,
    )
    return dst_wav.read_bytes()


def _silence_bytes(seconds: float, sample_rate: int = 44100, channels: int = 2) -> bytes:
    num_frames = int(seconds * sample_rate)
    return b"\x00" * (num_frames * channels * 2)


def _pcm_duration(byte_len: int, sample_rate: int = 44100, channels: int = 2) -> float:
    return byte_len / (sample_rate * channels * 2)


def _format_ass_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _build_ass_subtitles(
    word_events: list[WordTiming],
    out_ass_path: Path,
    width: int,
    height: int,
    subtitle_style: str = "white_bold",
) -> None:
    scale = width / 1080.0
    if subtitle_style == "yellow_tiktok":
        font_sz = int(60 * scale)
        primary_col = "&H0000E5FF"
    elif subtitle_style == "compact":
        font_sz = int(44 * scale)
        primary_col = "&H00FFFFFF"
    else:
        font_sz = int(54 * scale)
        primary_col = "&H00FFFFFF"

    margin_v = int(190 * scale)
    margin_lr = int(70 * scale)

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 1

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Segoe UI,{font_sz},{primary_col},&H0000D7FF,&H00101014,&H80000000,-1,0,0,0,100,100,0,0,1,4,2,2,{margin_lr},{margin_lr},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    expanded: list[WordTiming] = []
    for wt in word_events:
        parts = wt.text.split()
        if len(parts) <= 1:
            expanded.append(wt)
        else:
            span = max(0.2, wt.end_sec - wt.start_sec)
            total_chars = sum(len(p) for p in parts) or 1
            cursor = wt.start_sec
            for p in parts:
                part_dur = span * (len(p) / total_chars)
                expanded.append(WordTiming(text=p, start_sec=cursor, end_sec=cursor + part_dur))
                cursor += part_dur

    chunks: list[tuple[float, float, str]] = []
    buf: list[WordTiming] = []
    for wt in expanded:
        buf.append(wt)
        char_count = sum(len(w.text) + 1 for w in buf)
        if len(buf) >= 5 or char_count >= 34:
            chunks.append((buf[0].start_sec, buf[-1].end_sec, " ".join(w.text for w in buf)))
            buf = []
    if buf:
        chunks.append((buf[0].start_sec, buf[-1].end_sec, " ".join(w.text for w in buf)))

    lines = [header]
    for idx, (st, en, txt) in enumerate(chunks):
        if idx + 1 < len(chunks) and en > chunks[idx + 1][0]:
            en = chunks[idx + 1][0]
        if en - st < 0.25:
            en = st + 0.25
        clean_txt = txt.replace("{", "(").replace("}", ")")
        lines.append(
            f"Dialogue: 0,{_format_ass_time(st)},{_format_ass_time(en)},Default,,0,0,0,,{clean_txt}"
        )

    out_ass_path.write_text("\n".join(lines), encoding="utf-8")


def _pick_random_file(folder: Path, exts: set[str]) -> Path | None:
    if not folder.exists():
        return None
    files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in exts]
    return random.choice(files) if files else None


def _watermark_xy(corner: str, scale: float) -> str:
    pad_x = int(36 * scale)
    pad_y = int(60 * scale)
    if corner == "top-left":
        return f"{pad_x}:{pad_y}"
    if corner == "bottom-left":
        return f"{pad_x}:H-h-{pad_y}"
    if corner == "bottom-right":
        return f"W-w-{pad_x}:H-h-{pad_y}"
    return f"W-w-{pad_x}:{pad_y}"


def _card_overlay_xy(card_position: str, height: int) -> str:
    if card_position == "top":
        return f"(W-w)/2:{int(height * 0.10)}"
    if card_position == "center":
        return "(W-w)/2:(H-h)/2"
    return f"(W-w)/2:(H-h)/2-{int(70 * (height / 1920.0))}"


def _prescale_png(src_png: Path, max_w: int, max_h: int, out_dir: Path, name: str) -> Path:
    """Scale sẵn ảnh PNG 1 lần bằng Pillow để FFmpeg không phải scale lại trên mọi frame."""
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / name
    with Image.open(src_png) as im:
        im = im.convert("RGBA")
        iw, ih = im.size
        ratio = min(max_w / max(1, iw), max_h / max(1, ih), 1.0)
        if ratio < 0.999 or iw != int(iw * ratio):
            nw = max(2, int(iw * ratio) & ~1)
            nh = max(2, int(ih * ratio) & ~1)
            im = im.resize((nw, nh), Image.Resampling.LANCZOS)
        im.save(dst, format="PNG")
    return dst


def compose_video(
    segments: list[VideoSegment],
    work_dir: Path,
    output_mp4: Path,
    cfg: AppConfig,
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
    watermark_path: Path | None = None,
    watermark_corner: str = "top-right",
    watermark_end_sec: float | None = None,
    segment_gap_sec: float = 0.28,
    min_image_display_sec: float = 0.0,
    sfx_enabled: bool = True,
    render_preset: str = "balanced_1080p",
    card_position: str = "center_up",
    subtitle_style: str = "white_bold",
) -> Path:
    ffmpeg = get_ffmpeg_exe()
    pcm_dir = work_dir / "pcm"
    pcm_dir.mkdir(parents=True, exist_ok=True)
    scaled_dir = work_dir / "cards_scaled"

    pop_pcm = b""
    if sfx_enabled:
        pop_wav = generate_pop_wav(work_dir / "pop.wav")
        pop_pcm = _to_pcm_wav(ffmpeg, pop_wav, pcm_dir / "pop.raw")

    gap_pcm = _silence_bytes(max(0.05, segment_gap_sec))
    intro_pad = _silence_bytes(0.18)

    master_pcm = bytearray(intro_pad)
    timeline_slots: list[TimelineSlot] = []
    shifted_words: list[WordTiming] = []

    if render_preset == "fast_720p":
        w, h, fps = 720, 1280, 24
        x264_preset, x264_crf = "superfast", "22"
    elif render_preset == "high_1080p":
        w, h, fps = cfg.video.width, cfg.video.height, cfg.video.fps
        x264_preset, x264_crf = "medium", "18"
    else:
        w, h, fps = cfg.video.width, cfg.video.height, cfg.video.fps
        x264_preset, x264_crf = "veryfast", "21"

    scale_factor = w / 1080.0
    max_card_w = int(w - 50 * scale_factor)
    max_card_h = int(h - 430 * scale_factor)

    for seg_idx, seg in enumerate(segments):
        if seg_idx > 0 and sfx_enabled and pop_pcm:
            master_pcm.extend(pop_pcm)
            master_pcm.extend(_silence_bytes(0.08))

        seg_start = _pcm_duration(len(master_pcm))
        seg_pcm = _to_pcm_wav(ffmpeg, seg.audio_path, pcm_dir / f"seg_{seg_idx}.raw")
        master_pcm.extend(seg_pcm)

        if seg.has_media and min_image_display_sec > 0 and len(seg.card_paths) > 0:
            target_dur = min_image_display_sec * len(seg.card_paths)
            cur_dur = _pcm_duration(len(seg_pcm))
            if cur_dur < target_dur:
                master_pcm.extend(_silence_bytes(target_dur - cur_dur))

        master_pcm.extend(gap_pcm)
        seg_end = _pcm_duration(len(master_pcm))

        for wt in seg.word_timings:
            shifted_words.append(
                WordTiming(
                    text=wt.text,
                    start_sec=seg_start + wt.start_sec,
                    end_sec=seg_start + wt.end_sec,
                )
            )

        cards = seg.card_paths
        if len(cards) == 1:
            sc = _prescale_png(cards[0], max_card_w, max_card_h, scaled_dir, f"slot_{seg_idx}_0.png")
            timeline_slots.append(TimelineSlot(card_path=sc, start_sec=seg_start, end_sec=seg_end))
        elif len(cards) > 1:
            slice_dur = (seg_end - seg_start) / len(cards)
            for i, cpath in enumerate(cards):
                sc = _prescale_png(cpath, max_card_w, max_card_h, scaled_dir, f"slot_{seg_idx}_{i}.png")
                timeline_slots.append(
                    TimelineSlot(
                        card_path=sc,
                        start_sec=seg_start + i * slice_dur,
                        end_sec=seg_start + (i + 1) * slice_dur,
                    )
                )

    total_duration = _pcm_duration(len(master_pcm))
    voice_wav = work_dir / "voice_master.wav"
    with wave.open(str(voice_wav), "w") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(bytes(master_pcm))

    ass_file = work_dir / "subtitles.ass"
    has_subs = cfg.video.include_subtitles and len(shifted_words) > 0
    if has_subs:
        _build_ass_subtitles(shifted_words, ass_file, w, h, subtitle_style=subtitle_style)

    if not use_bg_video:
        bg_video = None
    elif bg_video_override and bg_video_override.exists():
        bg_video = bg_video_override
    else:
        bg_video = _pick_random_file(cfg.resolve_path(cfg.paths.backgrounds_dir), VIDEO_EXTS)

    if not use_music:
        bg_music = None
    elif music_override and music_override.exists():
        bg_music = music_override
    else:
        bg_music = _pick_random_file(cfg.resolve_path(cfg.paths.music_dir), AUDIO_EXTS)

    dim = max(0.0, min(0.85, cfg.video.background_dim))
    has_bg_window = (bg_clip_start is not None and bg_clip_start > 0) or (
        bg_clip_end is not None and bg_clip_end > 0
    )

    cmd: list[str] = [ffmpeg, "-y"]
    if bg_video:
        if bg_source_start and bg_source_start > 0:
            cmd.extend(["-ss", f"{bg_source_start:.3f}"])
        cmd.extend(["-stream_loop", "-1", "-i", str(bg_video)])
    else:
        cmd.extend(["-f", "lavfi", "-i", f"color=c=#0d1017:s={w}x{h}:r={fps}"])

    cmd.extend(["-i", str(voice_wav)])
    next_input_idx = 2

    dark_base_idx: int | None = None
    if bg_video and has_bg_window:
        cmd.extend(["-f", "lavfi", "-i", f"color=c=#0d1017:s={w}x{h}:r={fps}"])
        dark_base_idx = next_input_idx
        next_input_idx += 1

    music_input_idx: int | None = None
    if bg_music:
        if music_source_start and music_source_start > 0:
            cmd.extend(["-ss", f"{music_source_start:.3f}"])
        cmd.extend(["-stream_loop", "-1", "-i", str(bg_music)])
        music_input_idx = next_input_idx
        next_input_idx += 1

    wm_input_idx: int | None = None
    if watermark_path and watermark_path.exists():
        wm_scaled = _prescale_png(
            watermark_path, int(440 * scale_factor), int(100 * scale_factor), scaled_dir, "wm.png"
        )
        cmd.extend(["-framerate", "2", "-loop", "1", "-t", f"{total_duration:.3f}", "-i", str(wm_scaled)])
        wm_input_idx = next_input_idx
        next_input_idx += 1

    slot_input_indices: list[tuple[int, TimelineSlot]] = []
    for slot in timeline_slots:
        cmd.extend(["-framerate", "2", "-loop", "1", "-t", f"{total_duration:.3f}", "-i", str(slot.card_path)])
        slot_input_indices.append((next_input_idx, slot))
        next_input_idx += 1

    filter_parts: list[str] = []
    if bg_video and has_bg_window and dark_base_idx is not None:
        b_start = max(0.0, float(bg_clip_start or 0.0))
        b_end = float(bg_clip_end) if (bg_clip_end is not None and bg_clip_end > b_start) else total_duration
        filter_parts.append(
            f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
            f"fps={fps},eq=brightness=-{dim * 0.45:.2f}:saturation=0.95[bgclip];"
            f"[{dark_base_idx}:v]fps={fps}[bgdark];"
            f"[bgdark][bgclip]overlay=0:0:enable='between(t,{b_start:.3f},{b_end:.3f})'[bg0]"
        )
    elif bg_video:
        filter_parts.append(
            f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
            f"fps={fps},eq=brightness=-{dim * 0.45:.2f}:saturation=0.95[bg0]"
        )
    else:
        filter_parts.append(f"[0:v]fps={fps}[bg0]")

    last_v = "bg0"
    overlay_xy = _card_overlay_xy(card_position, h)
    for idx, (inp_idx, slot) in enumerate(slot_input_indices):
        out_v = f"v{idx + 1}"
        filter_parts.append(
            f"[{last_v}][{inp_idx}:v]overlay={overlay_xy}:"
            f"enable='between(t,{slot.start_sec:.3f},{slot.end_sec:.3f})'[{out_v}]"
        )
        last_v = out_v

    if wm_input_idx is not None:
        xy = _watermark_xy(watermark_corner, scale_factor)
        wm_enable = (
            f":enable='between(t,0,{watermark_end_sec:.3f})'"
            if watermark_end_sec is not None and watermark_end_sec > 0
            else ""
        )
        filter_parts.append(f"[{last_v}][{wm_input_idx}:v]overlay={xy}{wm_enable}[vwm]")
        last_v = "vwm"

    if has_subs:
        filter_parts.append(f"[{last_v}]ass=subtitles.ass[vfinal]")
        last_v = "vfinal"

    if music_input_idx is not None:
        mvol = max(0.0, min(0.5, cfg.video.music_volume))
        has_m_window = (music_clip_start is not None and music_clip_start > 0) or (
            music_clip_end is not None and music_clip_end > 0
        )
        if has_m_window:
            m_start = max(0.0, float(music_clip_start or 0.0))
            m_end = (
                float(music_clip_end)
                if (music_clip_end is not None and music_clip_end > m_start)
                else total_duration
            )
            filter_parts.append(
                f"[{music_input_idx}:a]volume='if(between(t,{m_start:.3f},{m_end:.3f}),{mvol:.3f},0)':eval=frame[bgm];"
                f"[1:a][bgm]amix=inputs=2:duration=first:dropout_transition=2[afinal]"
            )
        else:
            filter_parts.append(
                f"[{music_input_idx}:a]volume={mvol:.3f}[bgm];"
                f"[1:a][bgm]amix=inputs=2:duration=first:dropout_transition=2[afinal]"
            )
        audio_map = "[afinal]"
    else:
        audio_map = "1:a"

    cpu_threads = max(2, (os.cpu_count() or 4) - 1)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd.extend(
        [
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            f"[{last_v}]",
            "-map",
            audio_map,
            "-t",
            f"{total_duration:.3f}",
            "-threads",
            str(cpu_threads),
            "-c:v",
            "libx264",
            "-preset",
            x264_preset,
            "-crf",
            x264_crf,
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-movflags",
            "+faststart",
            str(output_mp4),
        ]
    )

    proc = subprocess.run(
        cmd,
        cwd=str(work_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
        creationflags=_SUBPROC_FLAGS,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg render lỗi:\n{proc.stderr[-1500:]}")

    return output_mp4
