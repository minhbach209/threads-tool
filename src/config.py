from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from src.paths import get_data_dir


@dataclass
class VideoConfig:
    width: int = 1080
    height: int = 1920
    fps: int = 30
    theme: str = "dark"
    background_dim: float = 0.35
    music_volume: float = 0.10
    include_subtitles: bool = True


@dataclass
class TTSConfig:
    post_voice: str = "vi-VN-NamMinhNeural"
    post_rate: str = "+8%"
    comment_voice: str = "vi-VN-HoaiMyNeural"
    comment_rate: str = "+10%"
    announce_comment: bool = True
    announce_label: bool = True
    announce_author: bool = True
    comment_intro_template: str = "Bình luận nổi bật từ {author}:"
    subreply_intro_template: str = "{author} trả lời {reply_to}:"


@dataclass
class ScraperConfig:
    max_comments: int = 12
    min_comment_length: int = 8
    sort_comments_by: str = "likes"
    headless: bool = True
    timeout_seconds: int = 35


@dataclass
class PathsConfig:
    links_file: Path = Path("links.txt")
    backgrounds_dir: Path = Path("backgrounds")
    music_dir: Path = Path("music")
    output_dir: Path = Path("output")
    cache_dir: Path = Path("cache")
    browser_profile_dir: Path = Path(".browser_profile")


@dataclass
class AppConfig:
    video: VideoConfig = field(default_factory=VideoConfig)
    tts: TTSConfig = field(default_factory=TTSConfig)
    scraper: ScraperConfig = field(default_factory=ScraperConfig)
    paths: PathsConfig = field(default_factory=PathsConfig)
    base_dir: Path = Path(".")

    def resolve_path(self, p: Path) -> Path:
        return p if p.is_absolute() else (self.base_dir / p).resolve()


def _merge_dataclass(cls: type[Any], data: dict[str, Any] | None) -> Any:
    if not data:
        return cls()
    valid_fields = cls.__dataclass_fields__
    filtered = {k: v for k, v in data.items() if k in valid_fields}
    return cls(**filtered)


def load_config(config_path: Path | str | None = None) -> AppConfig:
    if config_path is None:
        path = (get_data_dir() / "config.yaml").resolve()
    else:
        p = Path(config_path)
        path = p.resolve() if p.is_absolute() else (get_data_dir() / p).resolve()
    base_dir = path.parent
    raw: dict[str, Any] = {}
    if path.exists():
        with path.open("r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}

    paths_raw = dict(raw.get("paths") or {})
    for key in list(paths_raw):
        paths_raw[key] = Path(paths_raw[key])

    cfg = AppConfig(
        video=_merge_dataclass(VideoConfig, raw.get("video")),
        tts=_merge_dataclass(TTSConfig, raw.get("tts")),
        scraper=_merge_dataclass(ScraperConfig, raw.get("scraper")),
        paths=_merge_dataclass(PathsConfig, paths_raw),
        base_dir=base_dir,
    )

    for folder in (
        cfg.paths.backgrounds_dir,
        cfg.paths.music_dir,
        cfg.paths.output_dir,
        cfg.paths.cache_dir,
    ):
        cfg.resolve_path(folder).mkdir(parents=True, exist_ok=True)

    return cfg
