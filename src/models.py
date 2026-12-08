from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


@dataclass
class MediaItem:
    url: str
    media_type: Literal["image", "video_thumb"] = "image"
    local_path: Path | None = None
    ocr_text: str = ""
    read_ocr: bool = False


@dataclass
class ThreadComment:
    author: str
    text: str
    spoken_text: str | None = None
    display_name: str = ""
    avatar_url: str = ""
    avatar_path: Path | None = None
    likes: int = 0
    replies_count: int = 0
    verified: bool = False
    is_subreply: bool = False
    reply_to: str = ""
    media: list[MediaItem] = field(default_factory=list)


@dataclass
class ThreadPost:
    platform: str
    post_id: str
    url: str
    author: str
    text: str
    spoken_text: str | None = None
    display_name: str = ""
    avatar_url: str = ""
    avatar_path: Path | None = None
    likes: int = 0
    replies_count: int = 0
    verified: bool = False
    created_at: str = ""
    media: list[MediaItem] = field(default_factory=list)
    comments: list[ThreadComment] = field(default_factory=list)


@dataclass
class WordTiming:
    text: str
    start_sec: float
    end_sec: float


@dataclass
class VideoSegment:
    kind: Literal["post", "comment", "outro"]
    index: int
    spoken_text: str
    display_text: str
    audio_path: Path
    duration_sec: float
    card_paths: list[Path] = field(default_factory=list)
    word_timings: list[WordTiming] = field(default_factory=list)
    has_media: bool = False
