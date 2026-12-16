"""HTTP API + static interface (standard library only).

Security: binds to 127.0.0.1 by default; Host header checked against DNS
rebinding; CORS only for the engine itself, localhost and configured origins
(default: the GitHub Pages interface); uploads streamed to disk with a size
cap and disk-space check; file names never come from the client path;
request bodies and API keys are never logged.
"""
import json
import mimetypes
import re
import shutil
import sys
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__, ai as ai_mod, config, jobs
from .media import UserError

UPLOADS = config.DATA / "uploads"
UPLOAD_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi", ".mp3", ".m4a", ".wav", ".flac", ".ogg"}
JSON_LIMIT = 8 * 1024 * 1024
LOOPBACK = {"127.0.0.1", "localhost", "::1", "[::1]"}


def health():
    import importlib.metadata as md

    def ver(pkg):
        try:
            return md.version(pkg)
        except Exception:
            return None
    ff = config.ffmpeg_bin()
    rt = config.js_runtime()
    cv_ok = False
    try:
        from . import reframe
        cv_ok = bool(reframe._cascades())
    except Exception:
        pass
    return {
        "ok": True, "app": "ClipForge", "version": __version__,
        "ffmpeg": bool(ff), "ffmpeg_source": ("system" if ff and shutil.which("ffmpeg") else
                                              "imageio-ffmpeg" if ff else None),
        "yt_dlp": ver("yt-dlp"), "faster_whisper": ver("faster-whisper"),
        "js_runtime": rt[0] if rt else None,
        "face_tracking": cv_ok, "whisperx": config.has_module("whisperx"),
        "disk_free_gb": round(config.disk_free() / 1e9, 1),
        "max_upload_mb": config.MAX_UPLOAD // (1024 * 1024),
        "max_duration_min": config.MAX_DURATION // 60,
        "queue": {"analysis": jobs.ANALYZE_Q.qsize(), "render": jobs.RENDER_Q.qsize()},
        "ai_required": False, "python": sys.version.split()[0],
        "settings": config.load_settings(),
    }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ClipForge"
    sys_version = ""

    def log_message(self, fmt, *args):
        pass  # never log request lines (query strings) or bodies

    # ------------------------------------------------------------ helpers --
    def origin_allowed(self):
        origin = self.headers.get("Origin")
        if not origin:
            return None, True
        o = origin.rstrip("/")
        host = urllib.parse.urlparse(o).hostname or ""
        if o in config.ALLOWED_ORIGINS or host in LOOPBACK:
            return o, True
        own = f"http://{self.headers.get('Host', '')}"
        if o == own:
            return o, True
        return o, False

    def host_ok(self):
        if config.HOST not in ("127.0.0.1", "localhost", "::1"):
            return True
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        return host in ("127.0.0.1", "localhost", "::1")

    def cors(self):
        o, ok = self.origin_allowed()
        if o and ok:
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Expose-Headers", "Content-Range, Content-Length, Accept-Ranges")

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.cors()
        self.end_headers()
        self.wfile.write(body)

    def err(self, code, message, hint=""):
        return self.send_json({"error": message, "hint": hint}, code)

    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > JSON_LIMIT:
            raise UserError("Request too large.")
        raw = self.rfile.read(n) if n else b""
        try:
            return json.loads(raw or b"{}")
        except ValueError:
            raise UserError("Malformed JSON request.")

    def guard(self):
        if not self.host_ok():
            self.err(403, "Host not allowed.")
            return False
        _, ok = self.origin_allowed()
        if not ok:
            self.err(403, "This website is not allowed to use the engine.",
                     "Add its address to CLIPFORGE_ALLOWED_ORIGINS on the engine machine.")
            return False
        return True

    # -------------------------------------------------------------- verbs --
    def do_OPTIONS(self):
        self.send_response(204)
        o, ok = self.origin_allowed()
        if o and ok:
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Filename, Range")
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        if not self.guard():
            return
        try:
            self.route_get(urllib.parse.urlparse(self.path).path)
        except UserError as e:
            self.err(400, str(e), e.hint)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            self.err(500, f"Engine error: {type(e).__name__}")

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        if not self.guard():
            return
        path = urllib.parse.urlparse(self.path).path
        try:
            self.route_post(path)
        except UserError as e:
            self.err(400, str(e), e.hint)
        except ai_mod.AIError as e:
            self.err(400, str(e))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            self.err(500, f"Engine error: {type(e).__name__}: {str(e)[:200]}")

    def do_DELETE(self):
        if not self.guard():
            return
        m = re.fullmatch(r"/api/jobs/([a-f0-9]{12})", urllib.parse.urlparse(self.path).path)
        if not m or m.group(1) not in jobs.JOBS:
            return self.err(404, "Job not found.")
        ok = jobs.delete_job(m.group(1))
        return self.send_json({"ok": ok})

    # ------------------------------------------------------------- routes --
    def route_get(self, path):
        if path in ("/", "/index.html"):
            return self.serve_file(config.ROOT / "index.html", inline=True)
        if path == "/favicon.ico":
            return self.err(404, "none")
        if path == "/api/health":
            return self.send_json(health())
        if path == "/api/settings":
            return self.send_json(config.load_settings())
        if path == "/api/jobs":
            return self.send_json({"jobs": jobs.list_jobs()})
        m = re.fullmatch(r"/api/jobs/([a-f0-9]{12})(/.*)?", path)
        if not m:
            return self.err(404, "Not found.")
        job = jobs.JOBS.get(m.group(1))
        if not job:
            return self.err(404, "Job not found.", "It may have been deleted.")
        sub = m.group(2) or ""
        d = jobs.job_dir(job["id"])
        if sub == "":
            return self.send_json(jobs.public(job, words=False))
        if sub == "/full":
            return self.send_json(jobs.public(job, words=True))
        if sub == "/transcript":
            f = d / "transcript.json"
            return self.serve_file(f) if f.exists() else self.err(404, "No transcript yet.")
        if sub == "/source":
            src = jobs.find_source(d)
            return self.serve_file(src, inline=True) if src else self.err(404, "Source not available.")
        if sub == "/zip":
            if not job.get("zip"):
                return self.err(404, "No ZIP yet. Render clips first.")
            return self.serve_file(d / Path(job["zip"]).name)
        m2 = re.fullmatch(r"/files/([A-Za-z0-9_.-]+)", sub)
        if m2:
            name = Path(m2.group(1)).name
            if name.startswith(".") or not re.search(r"\.(mp4|jpg|srt|txt)$", name):
                return self.err(404, "File not found.")
            f = d / "clips" / name
            dl = "dl=1" in (urllib.parse.urlparse(self.path).query or "")
            return self.serve_file(f, inline=name.endswith((".mp4", ".jpg")) and not dl)
        return self.err(404, "Not found.")

    def route_post(self, path):
        if path == "/api/upload":
            return self.handle_upload()
        if path == "/api/settings":
            return self.send_json(config.save_settings(self.read_json()))
        if path == "/api/ai/test":
            body = self.read_json()
            try:
                return self.send_json(ai_mod.ping(body))
            finally:
                body.clear()
        if path == "/api/jobs":
            return self.create_job(self.read_json())
        m = re.fullmatch(r"/api/jobs/([a-f0-9]{12})/(render|cancel|ai|delete|retry)", path)
        if not m:
            return self.err(404, "Not found.")
        job = jobs.JOBS.get(m.group(1))
        if not job:
            return self.err(404, "Job not found.")
        action = m.group(2)
        if action == "cancel":
            return self.send_json({"ok": jobs.cancel(job["id"])})
        if action == "delete":
            return self.send_json({"ok": jobs.delete_job(job["id"])})
        if action == "retry":
            if job["status"] not in ("error", "cancelled"):
                return self.err(409, "Only failed or cancelled jobs can be retried.")
            body = self.read_json()
            jobs.update(job, status="queued", error=None, message="Retrying…")
            for s in job["stages"].values():
                if s.get("status") not in ("done", "skipped"):
                    s.update(status="pending", progress=0)
            jobs.enqueue_analysis(job, body.get("ai"))
            return self.send_json({"ok": True})
        if action == "ai":
            body = self.read_json()
            if job["status"] not in ("ready", "done"):
                return self.err(409, "Wait until moments are found.")
            ok, note, usage = jobs.run_ai(job, body)
            return self.send_json({"ok": ok, "note": note, "usage": usage,
                                   "job": jobs.public(job, words=False)})
        if action == "render":
            if job["status"] not in ("ready", "done", "error") or not job.get("candidates"):
                return self.err(409, "This job isn't ready to render.",
                                "Wait for moment finding to finish.")
            jobs.start_render(job, self.read_json())
            return self.send_json({"ok": True})

    def create_job(self, body):
        opts = config.clean_settings(body.get("options") or {}, config.load_settings())
        ai = body.get("ai") if isinstance(body.get("ai"), dict) else None
        up = str(body.get("upload") or "")
        if up:
            m = re.fullmatch(r"([a-f0-9]{16})(\.[a-z0-9]{2,4})", up)
            f = UPLOADS / up if m else None
            if not f or not f.exists():
                return self.err(400, "Upload not found.", "Upload the file again.")
            source = {"type": "upload", "filename": str(body.get("filename") or "upload")[:120],
                      "title": Path(str(body.get("filename") or "upload")).stem[:120]}
            job = jobs.new_job(source, opts)
            dest = jobs.job_dir(job["id"]) / f"source{m.group(2)}"
            shutil.move(str(f), str(dest))
        else:
            url = str(body.get("url") or "").strip()
            p = urllib.parse.urlparse(url)
            if p.scheme not in ("http", "https") or not p.netloc or len(url) > 2000:
                return self.err(400, "That doesn't look like a video link.",
                                "Paste a full link starting with https://, or upload a file.")
            host = (p.hostname or "").lower()
            if host in LOOPBACK or host.startswith(("10.", "192.168.", "169.254.")) or host.endswith(".local"):
                return self.err(400, "Links to private network addresses aren't allowed.",
                                "Upload the file instead.")
            job = jobs.new_job({"type": "url", "url": url}, opts)
        jobs.enqueue_analysis(job, ai)
        return self.send_json({"id": job["id"]}, 201)

    def handle_upload(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        name = urllib.parse.unquote(self.headers.get("X-Filename") or "upload.mp4")
        ext = Path(name).suffix.lower()
        if ext not in UPLOAD_EXT:
            return self.err(400, f"Files of type '{ext or 'unknown'}' aren't supported.",
                            "Upload MP4, MOV, MKV, WebM, or an audio file.")
        if n <= 0:
            return self.err(411, "Empty upload.")
        if n > config.MAX_UPLOAD:
            return self.err(413, f"That file is {n / 1e9:.1f} GB; the limit is "
                                 f"{config.MAX_UPLOAD / 1e9:.1f} GB.",
                            "Trim or compress it first, or raise CLIPFORGE_MAX_UPLOAD_MB.")
        if config.disk_free() < n * 3 + config.MIN_FREE_BYTES:
            return self.err(507, "Not enough free disk space for this upload.",
                            "Free some space on the engine machine (needs about 3x the file size).")
        UPLOADS.mkdir(parents=True, exist_ok=True)
        uid = uuid.uuid4().hex[:16] + ext
        tmp = UPLOADS / (uid + ".part")
        left = n
        try:
            with open(tmp, "wb") as f:
                while left > 0:
                    chunk = self.rfile.read(min(1 << 20, left))
                    if not chunk:
                        raise ConnectionError("upload interrupted")
                    f.write(chunk)
                    left -= len(chunk)
            tmp.replace(UPLOADS / uid)
        except Exception:
            tmp.unlink(missing_ok=True)
            return self.err(400, "The upload was interrupted.", "Try again.")
        return self.send_json({"upload": uid, "size": n}, 201)

    # ------------------------------------------------------- file serving --
    def serve_file(self, f, inline=False):
        f = Path(f)
        if not f.exists() or not f.is_file():
            return self.err(404, "File not found.")
        size = f.stat().st_size
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if f.suffix in (".srt", ".txt"):
            ctype = "text/plain; charset=utf-8"
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        partial = False
        if rng:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", rng.strip())
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    start = max(0, size - int(m.group(2)))
                end = min(end, size - 1)
                if start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.cors()
                    self.end_headers()
                    return
                partial = True
        length = end - start + 1
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if not inline:
            self.send_header("Content-Disposition", f'attachment; filename="{f.name}"')
        if f.name == "index.html":
            self.send_header("Cache-Control", "no-cache")
        self.cors()
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(f, "rb") as fh:
            fh.seek(start)
            left = length
            while left > 0:
                chunk = fh.read(min(1 << 20, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def cleanup_uploads(max_age=6 * 3600):
    if not UPLOADS.exists():
        return
    for f in UPLOADS.iterdir():
        try:
            if time.time() - f.stat().st_mtime > max_age:
                f.unlink()
        except OSError:
            pass


def main():
    config.DATA.mkdir(parents=True, exist_ok=True)
    cleanup_uploads()
    resumed = jobs.load_all()
    jobs.start_workers()
    h = health()
    print(f"ClipForge {__version__} -> http://{config.HOST}:{config.PORT}")
    print(f"  ffmpeg: {h['ffmpeg_source'] or 'MISSING'} | yt-dlp: {h['yt_dlp'] or 'MISSING'} | "
          f"faster-whisper: {h['faster_whisper'] or 'MISSING'} | JS runtime: {h['js_runtime'] or 'none'} | "
          f"face tracking: {'yes' if h['face_tracking'] else 'no'}")
    if resumed:
        print(f"  resumed {resumed} interrupted job(s)")
    if not h["ffmpeg"]:
        print("  WARNING: FFmpeg not found. Install it or `pip install imageio-ffmpeg`.")
    if not h["js_runtime"]:
        print("  NOTE: no Node/Deno found; YouTube downloads may fail. Install Node.js or Deno.")
    try:
        Server((config.HOST, config.PORT), Handler).serve_forever()
    except OSError as e:
        print(f"Could not start on {config.HOST}:{config.PORT}: {e}. Is it already running? "
              "Set PORT to use another port.")
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nStopped. Interrupted jobs will resume next start.")
