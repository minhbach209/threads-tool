from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from rich.console import Console

from src.config import load_config
from src.pipeline import process_batch
from src.scrapers.threads import open_threads_login_session

console = Console()


def _read_links_file(path: Path) -> list[str]:
    if not path.exists():
        return []
    urls: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        urls.append(line)
    return urls


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Tool tự động biến link bài Thread hot + bình luận thành video dọc 9:16"
    )
    parser.add_argument(
        "urls",
        nargs="*",
        help="Một hoặc nhiều link bài Thread. Nếu bỏ trống sẽ đọc từ file links.txt",
    )
    parser.add_argument(
        "-c",
        "--config",
        default="config.yaml",
        help="Đường dẫn tới file cấu hình YAML (mặc định: config.yaml)",
    )
    parser.add_argument(
        "-f",
        "--file",
        help="File chứa danh sách link (mỗi dòng 1 link)",
    )
    parser.add_argument(
        "--login",
        action="store_true",
        help="Mở trình duyệt để đăng nhập Threads (lưu session cho các lần chạy sau)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Chỉ cào dữ liệu + tải ảnh + lưu JSON để kiểm tra, chưa render video",
    )
    return parser.parse_args()


async def async_main() -> int:
    args = parse_args()
    cfg = load_config(args.config)

    if args.login:
        await open_threads_login_session(cfg)
        return 0

    urls: list[str] = list(args.urls)
    if args.file:
        urls.extend(_read_links_file(Path(args.file)))
    elif not urls:
        links_path = cfg.resolve_path(cfg.paths.links_file)
        urls = _read_links_file(links_path)

    if not urls:
        console.print(
            "[yellow]Chưa có link nào![/yellow] Hãy dán link vào [bold]links.txt[/bold] "
            "hoặc chạy:\n  [cyan]python main.py \"https://www.threads.net/@.../post/...\"[/cyan]"
        )
        return 1

    outputs = await process_batch(urls, cfg, dry_run=args.dry_run)
    if not args.dry_run:
        console.print(f"\n[bold green]Hoàn tất {len(outputs)}/{len(urls)} video![/bold green]")
    return 0


def main() -> None:
    raise SystemExit(asyncio.run(async_main()))


if __name__ == "__main__":
    main()
