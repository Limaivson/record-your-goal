import os
import tempfile
from typing import Any, Dict, List
import yaml


DEFAULT_CONFIG_PATH = "config.yaml"


def _resolve_buffer_dir(configured_dir: str) -> str:
    """Use /dev/shm on Linux when available, otherwise fall back to OS temp dir."""
    if configured_dir.startswith("/dev/shm") and not os.path.isdir("/dev/shm"):
        return os.path.join(tempfile.gettempdir(), "record_your_goal")
    return configured_dir


def load_config(path: str = DEFAULT_CONFIG_PATH) -> Dict[str, Any]:
    """Load and normalize configuration from config.yaml."""
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"Arquivo de configuração '{path}' não encontrado."
        )

    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    rec = data.setdefault("recording", {})
    rec.setdefault("duration_seconds", 60)
    rec.setdefault("segment_duration", 2)
    rec["buffer_dir"] = _resolve_buffer_dir(
        rec.get("buffer_dir", "/dev/shm/record_your_goal")
    )
    rec.setdefault("output_dir", "lances")
    rec.setdefault("thumbnails_dir", "thumbnails")
    rec.setdefault("assets_dir", "assets")
    rec.setdefault("retention_days", 30)
    rec.setdefault("enable_editing", False)
    rec.setdefault("resize_during_save", False)
    rec.setdefault("ffmpeg_path", "ffmpeg")

    cameras = [c for c in data.get("cameras", []) if c.get("enabled", True)]
    cam_count = data.get("camera_count")
    if isinstance(cam_count, int) and cam_count >= 0:
        cameras = cameras[:cam_count]
    data["active_cameras"] = cameras

    triggers = data.setdefault("triggers", {})
    triggers.setdefault("signal_file", "trigger.signal")
    serial_cfg = triggers.setdefault("serial", {})
    serial_cfg.setdefault("enabled", True)
    serial_cfg.setdefault("port", "/dev/ttyUSB0")
    serial_cfg.setdefault("baudrate", 9600)

    buttons: List[Dict[str, Any]] = [
        b for b in triggers.get("buttons", []) if b.get("enabled", True)
    ]
    btn_count = triggers.get("button_count")
    if isinstance(btn_count, int) and btn_count >= 0:
        buttons = buttons[:btn_count]
    triggers["active_buttons"] = buttons

    server = data.setdefault("server", {})
    server.setdefault("host", "0.0.0.0")
    server.setdefault("port", 8000)
    server.setdefault("chunk_size_kb", 1024)

    return data
