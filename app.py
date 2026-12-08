from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import threading
import uuid
import webbrowser
from pathlib import Path
from typing import Any

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.stderr and hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import socket
import uvicorn
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.config import AppConfig, load_config
from src.models import MediaItem, ThreadComment, ThreadPost
from src.ocr import extract_text_from_image
from src.paths import get_bundle_dir, get_data_dir
from src.pipeline import render_post_to_video
from src.renderer.video_composer import AUDIO_EXTS, VIDEO_EXTS
from src.scrapers import scrape_thread
from src.scrapers.threads import open_threads_login_session
from src.tts.text_cleaner import clean_for_tts

BUNDLE_DIR = get_bundle_dir()
DATA_DIR = get_data_dir()
UI_PATH = BUNDLE_DIR / "ui" / "index.html"
LOGOS_DIR = DATA_DIR / "assets" / "logos"
PREFS_PATH = DATA_DIR / "user_prefs.json"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}

LOGOS_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Tool Thread Video Studio")

JOBS: dict[str, dict[str, Any]] = {}


def _load_cfg() -> AppConfig:
    return load_config(DATA_DIR / "config.yaml")


def _load_prefs() -> dict[str, Any]:
    if PREFS_PATH.exists():
        try:
            return json.loads(PREFS_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _save_prefs(data: dict[str, Any]) -> None:
    PREFS_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _to_cache_url(local_path: Path | None, cfg: AppConfig) -> str | None:
    if not local_path:
        return None
    cache_root = cfg.resolve_path(cfg.paths.cache_dir)
    try:
        rel = local_path.resolve().relative_to(cache_root)
        return "/cache/" + rel.as_posix()
    except Exception:
        return None


def _list_assets(folder: Path, exts: set[str]) -> list[str]:
    if not folder.exists():
        return []
    return sorted(p.name for p in folder.iterdir() if p.is_file() and p.suffix.lower() in exts)


def _list_outputs(output_dir: Path) -> list[dict[str, Any]]:
    if not output_dir.exists():
        return []
    files = [p for p in output_dir.iterdir() if p.is_file() and p.suffix.lower() == ".mp4"]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return [
        {
            "name": p.name,
            "url": f"/output/{p.name}",
            "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
        }
        for p in files[:20]
    ]


class FetchRequest(BaseModel):
    url: str
    max_comments: int | None = None


class EditableMedia(BaseModel):
    url: str = ""
    local_path: str | None = None
    preview_url: str | None = None
    media_type: str = "image"
    enabled: bool = True
    ocr_text: str = ""
    read_ocr: bool = False


class EditableComment(BaseModel):
    author: str
    display_name: str = ""
    avatar_url: str = ""
    avatar_path: str | None = None
    text: str
    spoken_text: str | None = None
    likes: int = 0
    replies_count: int = 0
    verified: bool = False
    is_subreply: bool = False
    reply_to: str = ""
    enabled: bool = True
    media: list[EditableMedia] = Field(default_factory=list)


class RenderSettings(BaseModel):
    theme: str = "dark"
    include_subtitles: bool = True
    post_voice: str = "vi-VN-NamMinhNeural"
    post_rate: str = "+8%"
    comment_voice: str = "vi-VN-HoaiMyNeural"
    comment_rate: str = "+10%"
    announce_comment: bool = True
    announce_label: bool = True
    announce_author: bool = True
    comment_intro_template: str = "Bình luận nổi bật từ {author}:"
    subreply_intro_template: str = "{author} trả lời {reply_to}:"
    bg_mode: str = "random"
    bg_source_start: float = 0.0
    bg_clip_start: float | None = None
    bg_clip_end: float | None = None
    music_mode: str = "random"
    music_volume: float = 0.10
    music_source_start: float = 0.0
    music_clip_start: float | None = None
    music_clip_end: float | None = None
    background_dim: float = 0.35
    creator_tag: str = ""
    logo_file: str = ""
    show_watermark: bool = False
    watermark_corner: str = "top-right"
    outro_enabled: bool = False
    outro_text: str = "Mọi người thấy hay cho mình xin 1 follow và 1 tim nhé!"
    outro_voice: str = "vi-VN-NamMinhNeural"
    outro_rate: str = "+8%"
    segment_gap_sec: float = 0.28
    min_image_display_sec: float = 0.0
    show_image_card_info: bool = True
    read_image_comment: bool = True
    sfx_enabled: bool = True
    render_preset: str = "balanced_1080p"
    card_position: str = "center_up"
    subtitle_style: str = "white_bold"
    gemini_api_key: str = ""


class RenderRequest(BaseModel):
    platform: str = "threads"
    post_id: str = "custom"
    url: str = ""
    author: str
    display_name: str = ""
    avatar_url: str = ""
    avatar_path: str | None = None
    text: str
    spoken_text: str | None = None
    likes: int = 0
    replies_count: int = 0
    verified: bool = False
    media: list[EditableMedia] = Field(default_factory=list)
    comments: list[EditableComment] = Field(default_factory=list)
    settings: RenderSettings = Field(default_factory=RenderSettings)


@app.get("/", response_class=HTMLResponse)
async def index() -> FileResponse:
    return FileResponse(UI_PATH)


@app.get("/api/init")
async def api_init() -> dict[str, Any]:
    cfg = _load_cfg()
    prefs = _load_prefs()
    defaults = {
        "theme": cfg.video.theme,
        "include_subtitles": cfg.video.include_subtitles,
        "background_dim": cfg.video.background_dim,
        "music_volume": cfg.video.music_volume,
        "post_voice": cfg.tts.post_voice,
        "post_rate": cfg.tts.post_rate,
        "comment_voice": cfg.tts.comment_voice,
        "comment_rate": cfg.tts.comment_rate,
        "announce_comment": cfg.tts.announce_comment,
        "announce_label": cfg.tts.announce_label,
        "announce_author": cfg.tts.announce_author,
        "comment_intro_template": cfg.tts.comment_intro_template,
        "subreply_intro_template": cfg.tts.subreply_intro_template,
        "max_comments": cfg.scraper.max_comments,
        "creator_tag": "",
        "logo_file": "",
        "show_watermark": False,
        "watermark_corner": "top-right",
        "outro_enabled": False,
        "outro_text": "Mọi người thấy hay cho mình xin 1 follow và 1 tim nhé!",
        "outro_voice": cfg.tts.post_voice,
        "outro_rate": cfg.tts.post_rate,
        "segment_gap_sec": 0.28,
        "min_image_display_sec": 0.0,
        "show_image_card_info": True,
        "read_image_comment": True,
        "sfx_enabled": True,
        "render_preset": "balanced_1080p",
        "card_position": "center_up",
        "subtitle_style": "white_bold",
        "gemini_api_key": "",
        "bg_mode": "random",
        "bg_source_start": 0,
        "bg_clip_start": None,
        "bg_clip_end": None,
        "music_mode": "random",
        "music_source_start": 0,
        "music_clip_start": None,
        "music_clip_end": None,
    }
    defaults.update({k: v for k, v in prefs.items() if k in defaults})
    return {
        "config": defaults,
        "backgrounds": _list_assets(cfg.resolve_path(cfg.paths.backgrounds_dir), VIDEO_EXTS),
        "music": _list_assets(cfg.resolve_path(cfg.paths.music_dir), AUDIO_EXTS),
        "logos": _list_assets(LOGOS_DIR, IMAGE_EXTS),
        "outputs": _list_outputs(cfg.resolve_path(cfg.paths.output_dir)),
    }


class PreviewTTSRequest(BaseModel):
    text: str


class OCRRequest(BaseModel):
    local_path: str | None = None
    gemini_api_key: str = ""


@app.post("/api/preview-tts-text")
async def api_preview_tts_text(req: PreviewTTSRequest) -> dict[str, str]:
    return {"spoken_text": clean_for_tts(req.text)}


@app.post("/api/ocr")
async def api_ocr(req: OCRRequest) -> dict[str, str]:
    if not req.local_path:
        raise HTTPException(status_code=400, detail="Ảnh chưa được tải về máy.")
    try:
        text = await extract_text_from_image(Path(req.local_path), req.gemini_api_key)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Lỗi đọc chữ ảnh: {exc}") from exc
    return {"text": text}


@app.post("/api/save-prefs")
async def api_save_prefs(settings: RenderSettings) -> dict[str, Any]:
    data = settings.model_dump()
    _save_prefs(data)
    return {"saved": True, "message": "Đã lưu cài đặt & Cre của bạn!"}


@app.post("/api/fetch")
async def api_fetch(req: FetchRequest) -> dict[str, Any]:
    url = req.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="Vui lòng nhập link bài thread.")
    cfg = _load_cfg()
    if req.max_comments and req.max_comments > 0:
        cfg.scraper.max_comments = min(30, req.max_comments)

    try:
        post = await scrape_thread(url, cfg)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "platform": post.platform,
        "post_id": post.post_id,
        "url": post.url,
        "author": post.author,
        "display_name": post.display_name,
        "avatar_url": post.avatar_url,
        "avatar_path": str(post.avatar_path) if post.avatar_path else None,
        "avatar_preview": _to_cache_url(post.avatar_path, cfg),
        "text": post.text,
        "spoken_text": clean_for_tts(post.text),
        "likes": post.likes,
        "replies_count": post.replies_count,
        "verified": post.verified,
        "media": [
            {
                "url": m.url,
                "local_path": str(m.local_path) if m.local_path else None,
                "preview_url": _to_cache_url(m.local_path, cfg) or m.url,
                "media_type": m.media_type,
                "enabled": True,
                "ocr_text": "",
                "read_ocr": False,
            }
            for m in post.media
        ],
        "comments": [
            {
                "author": c.author,
                "display_name": c.display_name,
                "avatar_url": c.avatar_url,
                "avatar_path": str(c.avatar_path) if c.avatar_path else None,
                "avatar_preview": _to_cache_url(c.avatar_path, cfg),
                "text": c.text,
                "spoken_text": clean_for_tts(c.text),
                "likes": c.likes,
                "replies_count": c.replies_count,
                "verified": c.verified,
                "is_subreply": c.is_subreply,
                "reply_to": c.reply_to,
                "enabled": True,
                "media": [
                    {
                        "url": m.url,
                        "local_path": str(m.local_path) if m.local_path else None,
                        "preview_url": _to_cache_url(m.local_path, cfg) or m.url,
                        "media_type": m.media_type,
                        "enabled": True,
                        "ocr_text": "",
                        "read_ocr": False,
                    }
                    for m in c.media
                ],
            }
            for c in post.comments
        ],
    }


@app.post("/api/render")
async def api_render(req: RenderRequest) -> dict[str, str]:
    cfg = _load_cfg()
    s = req.settings
    cfg.video.theme = s.theme
    cfg.video.include_subtitles = s.include_subtitles
    cfg.video.music_volume = s.music_volume
    cfg.video.background_dim = s.background_dim
    cfg.tts.post_voice = s.post_voice
    cfg.tts.post_rate = s.post_rate
    cfg.tts.comment_voice = s.comment_voice
    cfg.tts.comment_rate = s.comment_rate
    cfg.tts.announce_comment = s.announce_comment
    cfg.tts.announce_label = s.announce_label
    cfg.tts.announce_author = s.announce_author
    cfg.tts.comment_intro_template = s.comment_intro_template or "Bình luận nổi bật từ {author}:"
    cfg.tts.subreply_intro_template = s.subreply_intro_template or "{author} trả lời {reply_to}:"

    def _to_path(p: str | None) -> Path | None:
        return Path(p) if p else None

    post = ThreadPost(
        platform=req.platform,
        post_id=req.post_id or "custom",
        url=req.url,
        author=req.author.strip() or "threads_user",
        display_name=req.display_name.strip() or req.author.strip() or "Threads User",
        avatar_url=req.avatar_url,
        avatar_path=_to_path(req.avatar_path),
        text=req.text.strip(),
        spoken_text=req.spoken_text,
        likes=req.likes,
        replies_count=req.replies_count,
        verified=req.verified,
        media=[
            MediaItem(
                url=m.url,
                media_type="video_thumb" if m.media_type == "video_thumb" else "image",
                local_path=_to_path(m.local_path),
                ocr_text=m.ocr_text,
                read_ocr=m.read_ocr,
            )
            for m in req.media
            if m.enabled
        ],
        comments=[
            ThreadComment(
                author=c.author.strip() or "user",
                display_name=c.display_name.strip() or c.author.strip() or "User",
                avatar_url=c.avatar_url,
                avatar_path=_to_path(c.avatar_path),
                text=c.text.strip(),
                spoken_text=c.spoken_text,
                likes=c.likes,
                replies_count=c.replies_count,
                verified=c.verified,
                is_subreply=c.is_subreply,
                reply_to=c.reply_to.strip(),
                media=[
                    MediaItem(
                        url=m.url,
                        media_type="video_thumb" if m.media_type == "video_thumb" else "image",
                        local_path=_to_path(m.local_path),
                        ocr_text=m.ocr_text,
                        read_ocr=m.read_ocr,
                    )
                    for m in c.media
                    if m.enabled
                ],
            )
            for c in req.comments
            if c.enabled and (c.text.strip() or any(m.enabled for m in c.media))
        ],
    )

    use_bg = s.bg_mode != "none"
    bg_override: Path | None = None
    if s.bg_mode not in {"random", "none"}:
        bg_override = cfg.resolve_path(cfg.paths.backgrounds_dir) / s.bg_mode

    use_music = s.music_mode != "none"
    music_override: Path | None = None
    if s.music_mode not in {"random", "none"}:
        music_override = cfg.resolve_path(cfg.paths.music_dir) / s.music_mode

    logo_path = (LOGOS_DIR / s.logo_file) if s.logo_file else None
    if logo_path and not logo_path.exists():
        logo_path = None

    job_id = uuid.uuid4().hex[:10]
    JOBS[job_id] = {
        "status": "running",
        "progress": 5,
        "message": "Đang chuẩn bị render...",
        "video_url": None,
        "filename": None,
    }

    def on_progress(pct: int, msg: str) -> None:
        JOBS[job_id]["progress"] = pct
        JOBS[job_id]["message"] = msg

    async def _runner() -> None:
        try:
            out_mp4 = await render_post_to_video(
                post,
                cfg,
                bg_video_override=bg_override,
                use_bg_video=use_bg,
                bg_source_start=s.bg_source_start,
                bg_clip_start=s.bg_clip_start,
                bg_clip_end=s.bg_clip_end,
                music_override=music_override,
                use_music=use_music,
                music_source_start=s.music_source_start,
                music_clip_start=s.music_clip_start,
                music_clip_end=s.music_clip_end,
                creator_tag=s.creator_tag,
                logo_path=logo_path,
                show_watermark=s.show_watermark,
                watermark_corner=s.watermark_corner,
                outro_enabled=s.outro_enabled,
                outro_text=s.outro_text,
                outro_voice=s.outro_voice,
                outro_rate=s.outro_rate,
                segment_gap_sec=s.segment_gap_sec,
                min_image_display_sec=s.min_image_display_sec,
                show_image_card_info=s.show_image_card_info,
                read_image_comment=s.read_image_comment,
                sfx_enabled=s.sfx_enabled,
                render_preset=s.render_preset,
                card_position=s.card_position,
                subtitle_style=s.subtitle_style,
                progress_cb=on_progress,
            )
            JOBS[job_id]["status"] = "done"
            JOBS[job_id]["progress"] = 100
            JOBS[job_id]["message"] = f"Xuất video thành công: {out_mp4.name}"
            JOBS[job_id]["filename"] = out_mp4.name
            JOBS[job_id]["video_url"] = f"/output/{out_mp4.name}"
        except Exception as exc:
            JOBS[job_id]["status"] = "error"
            JOBS[job_id]["message"] = f"Lỗi render: {exc}"

    asyncio.create_task(_runner())
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
async def api_job_status(job_id: str) -> dict[str, Any]:
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Không tìm thấy job.")
    return job


@app.post("/api/upload/{kind}")
async def api_upload(kind: str, file: UploadFile = File(...)) -> dict[str, Any]:
    cfg = _load_cfg()
    if kind == "background":
        dest_dir = cfg.resolve_path(cfg.paths.backgrounds_dir)
        allowed = VIDEO_EXTS
    elif kind == "music":
        dest_dir = cfg.resolve_path(cfg.paths.music_dir)
        allowed = AUDIO_EXTS
    elif kind == "logo":
        dest_dir = LOGOS_DIR
        allowed = IMAGE_EXTS
    else:
        raise HTTPException(status_code=400, detail="Loại upload không hợp lệ.")

    filename = Path(file.filename or "upload").name
    if Path(filename).suffix.lower() not in allowed:
        raise HTTPException(status_code=400, detail=f"Định dạng file không hỗ trợ: {filename}")

    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / filename
    with dest_path.open("wb") as out:
        shutil.copyfileobj(file.file, out)

    return {"filename": filename, "files": _list_assets(dest_dir, allowed)}


@app.post("/api/open-output")
async def api_open_output() -> dict[str, str]:
    cfg = _load_cfg()
    out_dir = cfg.resolve_path(cfg.paths.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        os.startfile(str(out_dir))
    return {"path": str(out_dir)}


@app.post("/api/login-threads")
async def api_login_threads() -> dict[str, str]:
    cfg = _load_cfg()
    asyncio.create_task(open_threads_login_session(cfg))
    return {"message": "Đã mở trình duyệt để bạn đăng nhập Threads."}


@app.post("/api/install-deps")
async def api_install_deps() -> dict[str, Any]:
    if getattr(sys, "frozen", False):
        return {"ok": True, "message": "Bản đóng gói .exe đã tích hợp sẵn toàn bộ tài nguyên."}
    req_file = BUNDLE_DIR / "requirements.txt"
    if not req_file.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy requirements.txt")

    def _run_install() -> tuple[int, str]:
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-r", str(req_file)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
        return proc.returncode, (proc.stderr or proc.stdout or "")[-500:]

    code, out = await asyncio.to_thread(_run_install)
    if code != 0:
        raise HTTPException(status_code=500, detail=f"Cài đặt lỗi: {out}")
    return {"ok": True, "message": "Đã cài đặt/cập nhật đầy đủ toàn bộ gói tài nguyên!"}


cfg_boot = _load_cfg()
app.mount(
    "/output",
    StaticFiles(directory=str(cfg_boot.resolve_path(cfg_boot.paths.output_dir))),
    name="output",
)
app.mount(
    "/cache",
    StaticFiles(directory=str(cfg_boot.resolve_path(cfg_boot.paths.cache_dir))),
    name="cache",
)
app.mount(
    "/logos",
    StaticFiles(directory=str(LOGOS_DIR)),
    name="logos",
)


def _open_app_window(url: str) -> None:
    chrome_paths = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for exe in chrome_paths:
        if Path(exe).exists():
            try:
                subprocess.Popen([exe, f"--app={url}", "--window-size=1420,920"])
                return
            except Exception:
                pass
    webbrowser.open(url)


def _pick_port(preferred: int = 8765) -> int:
    for port in range(preferred, preferred + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return preferred


if __name__ == "__main__":
    host = "127.0.0.1"
    port = _pick_port(8765)
    url = f"http://{host}:{port}"
    threading.Timer(1.2, _open_app_window, args=(url,)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning", log_config=None)
