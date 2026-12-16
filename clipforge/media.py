"""FFmpeg / yt-dlp plumbing: cancellable subprocesses with real progress,
probing without ffprobe, audio extraction, energy and scene signals, and
URL downloads with plain-language errors."""
import json
import re
import subprocess
import threading
import wave
from pathlib import Path

from . import config


class UserError(Exception):
    """An error whose message is safe and useful to show the user as-is."""

    def __init__(self, message, hint=""):
        super().__init__(message)
        self.hint = hint


class Cancelled(Exception):
    pass


class CancelToken:
    def __init__(self):
        self.event = threading.Event()
        self.procs = set()
        self._lock = threading.Lock()

    def cancel(self):
        self.event.set()
        with self._lock:
            for p in list(self.procs):
                try:
                    p.kill()
                except OSError:
                    pass

    @property
    def cancelled(self):
        return self.event.is_set()

    def check(self):
        if self.event.is_set():
            raise Cancelled()


def require_ffmpeg():
    exe = config.ffmpeg_bin()
    if not exe:
        raise UserError("FFmpeg is not installed.",
                        "Install FFmpeg (https://ffmpeg.org/download.html) or "
                        "run `pip install imageio-ffmpeg`, then restart the engine.")
    return exe


def run(cmd, token=None, timeout=None, on_line=None, cwd=None):
    """Run a command, stream merged output lines to on_line, kill on cancel.
    Returns the last output lines. Raises RuntimeError on failure."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, cwd=cwd, text=True,
                            encoding="utf-8", errors="replace", bufsize=1)
    if token:
        with token._lock:
            token.procs.add(proc)
    tail = []
    timer = None
    if timeout:
        timer = threading.Timer(timeout, proc.kill)
        timer.start()
    try:
        for line in proc.stdout:
            line = line.rstrip()
            tail.append(line)
            if len(tail) > 60:
                tail.pop(0)
            if on_line:
                on_line(line)
        proc.wait()
    finally:
        if timer:
            timer.cancel()
        if token:
            with token._lock:
                token.procs.discard(proc)
    if token and token.cancelled:
        raise Cancelled()
    if proc.returncode != 0:
        msg = "\n".join(l for l in tail if l and "=" not in l[:24])[-700:]
        raise RuntimeError(msg or f"command failed ({proc.returncode})")
    return tail


# ------------------------------------------------------------- probe -------
_DUR_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_VID_RE = re.compile(r"Stream #.*?Video:.*?(\d{2,5})x(\d{2,5})")


def probe(path):
    """Return {duration, width, height, has_video, has_audio}."""
    fp = config.ffprobe_bin()
    if fp:
        out = subprocess.run(
            [fp, "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,width,height", "-of", "json",
             str(path)], capture_output=True, text=True, timeout=120)
        if out.returncode == 0:
            data = json.loads(out.stdout or "{}")
            streams = data.get("streams", [])
            v = next((s for s in streams if s.get("codec_type") == "video"), {})
            return {"duration": float(data.get("format", {}).get("duration") or 0),
                    "width": int(v.get("width") or 0),
                    "height": int(v.get("height") or 0),
                    "has_video": bool(v),
                    "has_audio": any(s.get("codec_type") == "audio" for s in streams)}
    exe = require_ffmpeg()
    out = subprocess.run([exe, "-hide_banner", "-i", str(path)],
                         capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=120)
    txt = out.stderr
    m = _DUR_RE.search(txt)
    if not m:
        raise UserError("This file could not be read as video or audio.",
                        "Check that the upload is a real video (MP4, MOV, MKV, WebM).")
    dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    vm = None
    for line in txt.splitlines():
        if "Video:" in line and "attached pic" not in line:
            vm = _VID_RE.search(line)
            if vm:
                break
    return {"duration": dur,
            "width": int(vm.group(1)) if vm else 0,
            "height": int(vm.group(2)) if vm else 0,
            "has_video": bool(vm),
            "has_audio": "Audio:" in txt}


def ffmpeg_progress(total_sec, cb):
    """on_line handler for `-progress pipe:1` output -> cb(fraction)."""
    def handle(line):
        if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
            try:
                us = int(line.split("=", 1)[1])
            except ValueError:
                return
            if total_sec > 0:
                cb(max(0.0, min(1.0, us / 1e6 / total_sec)))
    return handle


def extract_audio(src, wav, duration, token, cb):
    exe = require_ffmpeg()
    tmp = Path(str(wav) + ".part.wav")
    run([exe, "-y", "-v", "error", "-nostats", "-progress", "pipe:1",
         "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
         str(tmp)], token=token, on_line=ffmpeg_progress(duration, cb))
    tmp.replace(wav)


def load_wav(wav_path):
    import numpy as np
    with wave.open(str(wav_path), "rb") as wf:
        raw = wf.readframes(wf.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def audio_energies(wav_path, hop=0.5):
    """[(start, end, 0..1)] loudness per hop seconds, normalised to the 95th
    percentile so one loud spike does not flatten everything else."""
    try:
        import numpy as np
        a = load_wav(wav_path)
    except Exception:
        return []
    n = int(16000 * hop)
    if len(a) < n:
        return []
    frames = a[: len(a) // n * n].reshape(-1, n)
    rms = np.sqrt((frames ** 2).mean(axis=1) + 1e-12)
    db = 20 * np.log10(rms)
    lo, hi = np.percentile(db, 10), np.percentile(db, 95)
    norm = np.clip((db - lo) / max(1e-6, hi - lo), 0, 1)
    return [(i * hop, (i + 1) * hop, float(v)) for i, v in enumerate(norm)]


def scene_changes(src, duration, token, cb, threshold=0.3):
    """Timestamps of hard cuts, from a cheap low-res pass. Long videos decode
    keyframes only (encoders put keyframes on cuts), ~10x faster on a CPU."""
    exe = require_ffmpeg()
    times = []
    pts = re.compile(r"pts_time:(\d+(?:\.\d+)?)")
    keyframes_only = duration > 600

    def on_line(line):
        m = pts.search(line)
        if m and "Parsed_showinfo" in line:
            times.append(float(m.group(1)))
        elif line.startswith("out_time_us="):
            ffmpeg_progress(duration, cb)(line)
    run([exe, "-hide_banner", "-nostats", "-progress", "pipe:1", "-an",
         "-skip_frame", "nokey" if keyframes_only else "default",
         "-i", str(src), "-vf",
         ("scale=160:-2," if keyframes_only else "fps=2,scale=160:-2,")
         + f"select='gt(scene\\,{threshold})',showinfo",
         "-f", "null", "-"], token=token, on_line=on_line)
    return times


def detect_bars(src, duration, width, height, token=None):
    """Find letterbox/pillarbox black bars by sampling a few spots with
    cropdetect. Returns (w, h, x, y) of the real picture, or None."""
    exe = require_ffmpeg()
    if not width or not height:
        return None
    boxes = []
    pat = re.compile(r"crop=(\d+):(\d+):(\d+):(\d+)")
    for frac in (0.2, 0.45, 0.7, 0.9):
        t = max(0.0, duration * frac)
        found = []
        try:
            run([exe, "-hide_banner", "-nostats", "-ss", f"{t:.2f}", "-i", str(src), "-t", "2",
                 "-vf", "cropdetect=limit=24:round=2:reset=0", "-an", "-f", "null", "-"],
                token=token, timeout=120,
                on_line=lambda l: found.append(pat.search(l)) if "crop=" in l else None)
        except Cancelled:
            raise
        except Exception:
            continue
        found = [m for m in found if m]
        if found:
            boxes.append(tuple(int(v) for v in found[-1].groups()))
    if not boxes:
        return None
    # union of samples: never crop away picture that is dark in one spot
    x0 = min(b[2] for b in boxes)
    y0 = min(b[3] for b in boxes)
    x1 = max(b[2] + b[0] for b in boxes)
    y1 = max(b[3] + b[1] for b in boxes)
    w, h = x1 - x0, y1 - y0
    if w < width * 0.5 or h < height * 0.5:
        return None  # mostly dark footage, don't trust it
    if w >= width * 0.96 and h >= height * 0.96:
        return None  # no meaningful bars
    return (w - w % 2, h - h % 2, x0, y0)


# ---------------------------------------------------------- download -------
def _friendly_download_error(msg):
    m = msg.lower()
    rules = [
        (("private video", "this video is private"),
         "This video is private.", "Ask the owner to make it public or unlisted, or upload the file instead."),
        (("confirm your age", "age-restricted", "age restricted", "inappropriate for some users"),
         "This video is age-restricted, so it can't be downloaded without signing in.",
         "Download it yourself and upload the file instead."),
        (("not a bot", "sign in to confirm"),
         "The site asked for a sign-in / bot check and refused the download.",
         "Try again later, update yt-dlp (`pip install -U yt-dlp[default]`), or upload the file."),
        (("unsupported url",),
         "That link isn't a supported video page.",
         "Paste the video's own page link (not a channel, search or playlist page), or upload the file."),
        (("video unavailable", "removed", "does not exist", "404"),
         "That video is unavailable or was removed.", "Check the link in your browser."),
        (("not available in your country", "geo", "blocked it in your country"),
         "This video is blocked in the engine's country.", "Upload the file instead."),
        (("live event", "is live", "premieres in"),
         "Live streams and premieres can't be clipped until they've finished.",
         "Wait for the recording to be available."),
        (("members-only", "join this channel", "premium"),
         "This video is members-only or paid.", "Upload a file you have rights to instead."),
        (("http error 403",),
         "The site refused the download (HTTP 403).",
         "Update yt-dlp with `pip install -U yt-dlp[default]` and make sure Node or Deno is installed; or upload the file."),
        (("timed out", "connection", "getaddrinfo", "network is unreachable"),
         "The engine couldn't reach the site.", "Check the engine machine's internet connection and retry."),
        (("no space left",),
         "The disk is full.", "Free some disk space on the engine machine and retry."),
    ]
    for keys, text, hint in rules:
        if any(k in m for k in keys):
            return UserError(text, hint)
    clean = re.sub(r"\x1b\[[0-9;]*m", "", msg).replace("ERROR: ", "").strip()
    return UserError(f"Download failed: {clean[:240]}",
                     "Check the link, or download the video yourself and upload the file.")


def download(url, dest_dir, quality, token, cb, info_cb=None):
    """Download one video with yt-dlp. cb(fraction, label). Returns path."""
    try:
        import yt_dlp
    except ImportError:
        raise UserError("yt-dlp is not installed.", "Run `pip install yt-dlp[default]`.")
    ffmpeg = require_ffmpeg()
    dest_dir = Path(dest_dir)
    state = {"done": 0, "n": 1}

    def hook(d):
        if token.cancelled:
            raise Cancelled()
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            frac = (d.get("downloaded_bytes") or 0) / total if total else 0
            overall = (state["done"] + min(1.0, frac)) / state["n"]
            speed = d.get("speed")
            label = f"{(d.get('downloaded_bytes') or 0) / 1e6:.0f} / {total / 1e6:.0f} MB" if total else ""
            if speed:
                label += f" at {speed / 1e6:.1f} MB/s"
            cb(overall, label)
        elif d.get("status") == "finished":
            state["done"] = min(state["n"], state["done"] + 1)

    q = int(quality)
    opts = {
        "format": (f"bv*[height<={q}][ext=mp4]+ba[ext=m4a]/bv*[height<={q}]+ba/"
                   f"b[height<={q}]/bv*+ba/b"),
        # prefer H.264: AV1/VP9 decode is several times slower on laptop CPUs
        "format_sort": [f"res:{q}", "vcodec:h264", "acodec:m4a"],
        "merge_output_format": "mp4",
        "outtmpl": str(dest_dir / "source.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "progress_hooks": [hook],
        "ffmpeg_location": ffmpeg,
        "socket_timeout": 30,
        "retries": 3,
        "fragment_retries": 3,
        "restrictfilenames": True,
        "logger": _QuietLogger(),
    }
    rt = config.js_runtime()
    if rt:
        opts["js_runtimes"] = {rt[0]: {"path": rt[1]}}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if info.get("_type") in ("playlist", "multi_video") and info.get("entries"):
                raise UserError("That link is a playlist or channel.",
                                "Paste a single video's link. Playlists are off by default.")
            if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
                raise UserError("Live streams can't be clipped while live.",
                                "Wait until the stream's recording is available.")
            dur = info.get("duration") or 0
            if dur and dur > config.MAX_DURATION:
                raise UserError(
                    f"This video is {dur / 60:.0f} minutes; the engine limit is "
                    f"{config.MAX_DURATION // 60} minutes.",
                    "Raise CLIPFORGE_MAX_DURATION_SEC or trim the video first.")
            size = info.get("filesize") or info.get("filesize_approx") or 0
            if size and size * 2 > config.disk_free(dest_dir):
                raise UserError("Not enough free disk space for this video.",
                                "Free some disk space on the engine machine and retry.")
            state["n"] = len(info.get("requested_formats") or []) or 1
            if info_cb:
                info_cb({"title": info.get("title"), "duration": dur,
                         "uploader": info.get("uploader"),
                         "thumbnail": info.get("thumbnail"),
                         "webpage_url": info.get("webpage_url")})
            ydl.process_info(info)
    except (UserError, Cancelled):
        raise
    except Exception as e:  # yt_dlp.utils.DownloadError and friends
        if token.cancelled:
            raise Cancelled()
        raise _friendly_download_error(str(e))
    files = [p for p in dest_dir.glob("source.*")
             if p.suffix not in (".part", ".ytdl") and ".part" not in p.name
             and not re.search(r"\.f\d+\.", p.name)]
    if not files:
        raise UserError("The download finished but produced no video file.",
                        "Try again, or upload the file instead.")
    return max(files, key=lambda p: p.stat().st_size)


class _QuietLogger:
    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        pass
