from __future__ import annotations

import asyncio
import math
import os
import struct
import subprocess
import wave
from pathlib import Path

import edge_tts
import imageio_ffmpeg
from gtts import gTTS

from src.models import WordTiming

_SUBPROC_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def get_ffmpeg_exe() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def probe_audio_duration(audio_path: Path) -> float:
    ffmpeg = get_ffmpeg_exe()
    proc = subprocess.run(
        [ffmpeg, "-i", str(audio_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
        creationflags=_SUBPROC_FLAGS,
    )
    for line in proc.stderr.splitlines():
        if "Duration:" in line:
            part = line.split("Duration:", 1)[1].split(",", 1)[0].strip()
            h, m, s = part.split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
    return 0.0


def generate_pop_wav(out_path: Path) -> Path:
    """Tạo tiếng 'pop' chuyển cảnh nhẹ bằng Python thuần."""
    if out_path.exists():
        return out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sample_rate = 44100
    duration = 0.09
    num_samples = int(sample_rate * duration)
    with wave.open(str(out_path), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(num_samples):
            t = i / sample_rate
            freq = 520 + 680 * (t / duration)
            env = math.sin(math.pi * (t / duration)) * math.exp(-12 * t)
            sample = int(0.32 * 32767 * env * math.sin(2 * math.pi * freq * t))
            frames.extend(struct.pack("<h", max(-32767, min(32767, sample))))
        wf.writeframes(bytes(frames))
    return out_path


def generate_silence_wav(out_path: Path, duration_sec: float) -> Path:
    """Tạo file WAV im lặng theo đúng thời lượng (dùng khi chiếu ảnh không đọc chữ)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sample_rate = 44100
    num_frames = max(1, int(max(0.5, duration_sec) * sample_rate))
    with wave.open(str(out_path), "w") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00" * (num_frames * 4))
    return out_path


def _parse_rate_multiplier(rate: str) -> float:
    raw = (rate or "+0%").strip().rstrip("%")
    try:
        pct = float(raw)
    except ValueError:
        pct = 0.0
    return max(0.55, min(1.85, 1.0 + pct / 100.0))


def _estimate_word_timings(text: str, duration: float) -> list[WordTiming]:
    words = text.split()
    if not words or duration <= 0:
        return []
    total_chars = sum(len(w) for w in words) or 1
    cursor = 0.05
    usable = max(0.3, duration - 0.1)
    out: list[WordTiming] = []
    for w in words:
        span = usable * (len(w) / total_chars)
        out.append(WordTiming(text=w, start_sec=cursor, end_sec=cursor + span))
        cursor += span
    return out


def _synthesize_gtts_sync(text: str, out_audio_path: Path, rate: str = "+8%") -> None:
    tmp_path = out_audio_path.with_suffix(".gtts_raw.mp3")
    tts = gTTS(text=text, lang="vi", slow=False)
    tts.save(str(tmp_path))

    # Nhịp gốc gTTS hơi chậm hơn Edge-TTS một chút (~8%), nhân với hệ số tốc độ người dùng chọn
    tempo = max(0.55, min(1.90, 1.08 * _parse_rate_multiplier(rate)))
    if abs(tempo - 1.0) > 0.02:
        ffmpeg = get_ffmpeg_exe()
        proc = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-i",
                str(tmp_path),
                "-filter:a",
                f"atempo={tempo:.3f}",
                str(out_audio_path),
            ],
            capture_output=True,
            creationflags=_SUBPROC_FLAGS,
        )
        if proc.returncode == 0 and out_audio_path.exists():
            tmp_path.unlink(missing_ok=True)
            return
    tmp_path.replace(out_audio_path)


async def synthesize_edge_tts(
    text: str,
    voice: str,
    rate: str,
    out_audio_path: Path,
) -> tuple[Path, float, list[WordTiming]]:
    """Tạo file MP3 bằng Edge-TTS (hoặc gTTS trực tiếp); tự dự phòng sang gTTS khớp tốc độ."""
    out_audio_path.parent.mkdir(parents=True, exist_ok=True)
    spoken = text.strip() or "..."

    timings: list[WordTiming] = []
    audio_chunks = bytearray()

    if voice.lower() != "gtts":
        for attempt, boundary_mode in enumerate(("WordBoundary", "SentenceBoundary")):
            timings = []
            audio_chunks = bytearray()
            try:
                communicate = edge_tts.Communicate(
                    spoken,
                    voice=voice,
                    rate=rate,
                    boundary=boundary_mode,
                )
                async for chunk in communicate.stream():
                    ctype = chunk.get("type")
                    if ctype == "audio":
                        audio_chunks.extend(chunk["data"])
                    elif ctype in ("WordBoundary", "SentenceBoundary"):
                        start = chunk["offset"] / 10_000_000.0
                        dur = chunk["duration"] / 10_000_000.0
                        word_text = (chunk.get("text") or "").strip()
                        if word_text:
                            timings.append(
                                WordTiming(text=word_text, start_sec=start, end_sec=start + dur)
                            )
                if audio_chunks:
                    break
            except Exception:
                await asyncio.sleep(0.4 * (attempt + 1))

    if audio_chunks:
        out_audio_path.write_bytes(bytes(audio_chunks))
    else:
        await asyncio.to_thread(_synthesize_gtts_sync, spoken, out_audio_path, rate)

    duration = probe_audio_duration(out_audio_path)
    if duration <= 0 and timings:
        duration = timings[-1].end_sec + 0.15
    if duration <= 0:
        duration = 2.0
    if not timings:
        timings = _estimate_word_timings(spoken, duration)

    return out_audio_path, duration, timings
