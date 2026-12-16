"""Paths, limits, persisted settings and tool discovery.

Settings never contain API keys: keys live only in the user's browser and are
sent per request.
"""
import json
import os
import shutil
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("CLIPFORGE_DATA", ROOT / "data")).resolve()
JOBS_DIR = DATA / "jobs"
SETTINGS_FILE = DATA / "settings.json"

HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8766"))
MAX_UPLOAD = int(os.environ.get("CLIPFORGE_MAX_UPLOAD_MB", "4096")) * 1024 * 1024
MAX_DURATION = int(os.environ.get("CLIPFORGE_MAX_DURATION_SEC", str(4 * 3600)))
MIN_FREE_BYTES = int(os.environ.get("CLIPFORGE_MIN_FREE_MB", "1024")) * 1024 * 1024
# Browser origins allowed to drive this engine besides itself and localhost.
ALLOWED_ORIGINS = {o.strip().rstrip("/") for o in os.environ.get(
    "CLIPFORGE_ALLOWED_ORIGINS", "https://hqmdtbmw.github.io").split(",")
    if o.strip()}

WHISPER_MODELS = ("tiny", "base", "small", "medium", "large-v3")
CAPTION_STYLES = ("bold", "pill", "cinema", "clean", "karaoke", "block", "minimal")
ASPECTS = {"9:16": (1080, 1920), "1:1": (1080, 1080), "16:9": (1920, 1080)}
REFRAMES = ("blur", "crop", "track")

DEFAULT_SETTINGS = {
    "whisper_model": os.environ.get("CLIPFORGE_WHISPER_MODEL", "base"),
    "language": "auto",
    "download_quality": 720,
    "count": 5,
    "min_sec": 20,
    "max_sec": 60,
    "caption_style": "karaoke",
    "reframe": "blur",
    "render_preset": "veryfast",
    "scene_detect": True,
    "aligner": "none",          # "whisperx" if installed (experimental)
    "posts_per_day": 1,
    "post_time": "18:00",
}

_settings_lock = threading.Lock()


def _clamp(v, lo, hi, default):
    try:
        return max(lo, min(hi, type(default)(v)))
    except (TypeError, ValueError):
        return default


def clean_settings(raw, base=None):
    """Whitelist + clamp. Unknown keys (including anything key-like) dropped."""
    s = dict(base or DEFAULT_SETTINGS)
    raw = raw or {}
    if raw.get("whisper_model") in WHISPER_MODELS:
        s["whisper_model"] = raw["whisper_model"]
    lang = str(raw.get("language", s["language"]) or "auto").strip().lower()
    s["language"] = lang if (lang == "auto" or (lang.isalpha() and len(lang) <= 3)) else "auto"
    if raw.get("download_quality") in (480, 720, 1080, "480", "720", "1080"):
        s["download_quality"] = int(raw["download_quality"])
    s["count"] = _clamp(raw.get("count", s["count"]), 1, 12, 5)
    s["min_sec"] = _clamp(raw.get("min_sec", s["min_sec"]), 5, 170, 20)
    s["max_sec"] = _clamp(raw.get("max_sec", s["max_sec"]), 10, 180, 60)
    if s["max_sec"] < s["min_sec"] + 5:
        s["max_sec"] = min(180, s["min_sec"] + 10)
    if raw.get("caption_style") in CAPTION_STYLES:
        s["caption_style"] = raw["caption_style"]
    if raw.get("reframe") in REFRAMES:
        s["reframe"] = raw["reframe"]
    if raw.get("render_preset") in ("veryfast", "faster", "medium", "slow"):
        s["render_preset"] = raw["render_preset"]
    if "scene_detect" in raw:
        s["scene_detect"] = bool(raw["scene_detect"])
    if raw.get("aligner") in ("none", "whisperx"):
        s["aligner"] = raw["aligner"]
    s["posts_per_day"] = _clamp(raw.get("posts_per_day", s["posts_per_day"]), 1, 6, 1)
    pt = str(raw.get("post_time", s["post_time"]))
    if len(pt) == 5 and pt[2] == ":" and pt[:2].isdigit() and pt[3:].isdigit() \
            and int(pt[:2]) < 24 and int(pt[3:]) < 60:
        s["post_time"] = pt
    return s


def load_settings():
    with _settings_lock:
        try:
            raw = json.loads(SETTINGS_FILE.read_text("utf-8"))
        except (OSError, ValueError):
            raw = {}
    return clean_settings(raw)


def save_settings(raw):
    s = clean_settings(raw, load_settings())
    with _settings_lock:
        DATA.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(s, indent=1), "utf-8")
        os.replace(tmp, SETTINGS_FILE)
    return s


# ------------------------------------------------------------- tools -------
def ffmpeg_bin():
    """System ffmpeg, else the static build shipped by imageio-ffmpeg."""
    p = os.environ.get("CLIPFORGE_FFMPEG") or shutil.which("ffmpeg")
    if p:
        return p
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def ffprobe_bin():
    return shutil.which("ffprobe")


def js_runtime():
    """yt-dlp needs a JS runtime for YouTube. Return (name, path) or None."""
    for name in ("deno", "node", "bun"):
        p = shutil.which(name)
        if p:
            return name, p
    return None


def caption_font():
    if os.environ.get("CLIPFORGE_FONT"):
        return os.environ["CLIPFORGE_FONT"]
    if sys.platform.startswith("win"):
        return "Arial"
    if sys.platform == "darwin":
        return "Helvetica Neue"
    return "DejaVu Sans"


def has_module(name):
    try:
        __import__(name)
        return True
    except Exception:
        return False


def disk_free(path=None):
    p = Path(path or DATA)
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return shutil.disk_usage(str(p)).free
    except OSError:
        return 0
