from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_bundle_dir() -> Path:
    if is_frozen() and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def get_data_dir() -> Path:
    if is_frozen():
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
        data_dir = base / "ThreadVideoStudio"
        data_dir.mkdir(parents=True, exist_ok=True)
        bundle_cfg = get_bundle_dir() / "config.yaml"
        target_cfg = data_dir / "config.yaml"
        if bundle_cfg.exists() and not target_cfg.exists():
            shutil.copy2(bundle_cfg, target_cfg)
        return data_dir
    return Path(__file__).resolve().parent.parent
