"""Job store, persistent state, worker queues, analysis and render pipelines.

Every state change is written atomically to data/jobs/<id>/job.json, and each
stage caches its output (source.*, audio.wav, transcript.json, scenes.json,
clips/*). On startup interrupted jobs are re-queued and resume from the last
finished stage, so a crash or restart never orphans a job.
"""
import csv
import io
import json
import os
import queue
import re
import shutil
import threading
import time
import traceback
import uuid
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from . import ai as ai_mod
from . import captions, config, media, reframe, scoring, transcribe
from .media import Cancelled, CancelToken, UserError

JOBS = {}
LOCK = threading.RLock()
TOKENS = {}
PENDING_AI = {}   # job id -> AI settings incl. key. Memory only, popped on use.
ANALYZE_Q = queue.Queue()
RENDER_Q = queue.Queue()
ID_RE = re.compile(r"^[a-f0-9]{12}$")

ACTIVE = ("queued", "downloading", "extracting", "transcribing", "analyzing")
STAGES = ("download", "audio", "transcribe", "moments", "ai")
WEIGHTS = {"download": 20, "audio": 5, "transcribe": 60, "moments": 10, "ai": 5}


def job_dir(job_id):
    if not ID_RE.match(job_id or ""):
        raise ValueError("bad job id")
    return config.JOBS_DIR / job_id


def now():
    return round(time.time(), 2)


# ------------------------------------------------------------ persistence --
def save(job):
    d = job_dir(job["id"])
    d.mkdir(parents=True, exist_ok=True)
    with LOCK:
        job["updated"] = now()
        data = json.dumps(job, indent=None, separators=(",", ":"))
    tmp = d / "job.json.tmp"
    tmp.write_text(data, "utf-8")
    os.replace(tmp, d / "job.json")


def update(job, **kw):
    with LOCK:
        if job.get("status") == "cancelled" and kw.get("status") in ACTIVE + ("ready",):
            return  # a cancel won the race; don't resurrect the job
        job.update(kw)
    save(job)


def set_stage(job, stage, status=None, progress=None, label=None):
    with LOCK:
        st = job["stages"].setdefault(stage, {"status": "pending", "progress": 0})
        if status:
            if status == "running" and st.get("status") != "running":
                st["t0"] = now()
            if status in ("done", "skipped") and st.get("t0"):
                st["seconds"] = round(now() - st["t0"], 1)
            st["status"] = status
        if progress is not None:
            st["progress"] = round(max(0.0, min(1.0, progress)) * 100, 1)
        if label is not None:
            st["label"] = label
        total = 0.0
        for name in STAGES:
            s = job["stages"].get(name, {})
            w = WEIGHTS[name]
            if s.get("status") in ("done", "skipped"):
                total += w
            elif s.get("status") == "running":
                total += w * s.get("progress", 0) / 100
        job["progress"] = round(total, 1)
    _throttled_save(job)


_last_save = {}


def _throttled_save(job, every=0.7):
    t = time.time()
    if t - _last_save.get(job["id"], 0) >= every:
        _last_save[job["id"]] = t
        save(job)


def new_job(source, options):
    jid = uuid.uuid4().hex[:12]
    job = {
        "id": jid, "created": now(), "updated": now(), "status": "queued",
        "progress": 0, "message": "Waiting in queue…", "error": None,
        "source": source, "options": options,
        "stages": {s: {"status": "pending", "progress": 0} for s in STAGES},
        "candidates": [], "transcript": None, "notice": None,
        "ai": {"used": False, "note": None, "usage": None},
        "render": None, "results": [], "zip": None, "timings": {},
    }
    with LOCK:
        JOBS[jid] = job
    save(job)
    return job


def public(job, words=True):
    with LOCK:
        j = json.loads(json.dumps(job))
    if not words:
        for c in j.get("candidates", []):
            c.pop("words", None)
    return j


def summary(job):
    with LOCK:
        res = job.get("results") or []
        src = job.get("source") or {}
        return {
            "id": job["id"], "created": job["created"], "updated": job.get("updated"),
            "status": job["status"], "progress": job.get("progress", 0),
            "message": job.get("message"),
            "title": src.get("title") or src.get("filename") or src.get("url") or "Untitled",
            "duration": src.get("duration"), "url": src.get("url"),
            "candidates": len(job.get("candidates") or []),
            "rendered": len(res),
            "thumb": res[0]["thumb"] if res else None,
        }


def list_jobs():
    with LOCK:
        jobs = sorted(JOBS.values(), key=lambda j: -j["created"])
        return [summary(j) for j in jobs]


def delete_job(job_id):
    d = job_dir(job_id)
    tok = TOKENS.get(job_id)
    if tok:
        tok.cancel()
    with LOCK:
        JOBS.pop(job_id, None)
        PENDING_AI.pop(job_id, None)
    for _ in range(10):
        try:
            if d.exists():
                shutil.rmtree(d)
            return True
        except OSError:
            time.sleep(0.5)  # a worker may still hold a file for a moment
    return not d.exists()


def cancel(job_id):
    job = JOBS.get(job_id)
    if not job:
        return False
    tok = TOKENS.get(job_id)
    if tok:
        tok.cancel()
    with LOCK:
        if job["status"] in ACTIVE:
            job.update(status="cancelled", message="Cancelled. Nothing was lost; you can start it again.")
        elif job["status"] == "rendering":
            job.update(status="ready" if job.get("candidates") else "cancelled",
                       message="Render cancelled. Finished clips were kept.")
            if job.get("render"):
                for c in job["render"]["clips"]:
                    if c["status"] in ("queued", "rendering"):
                        c["status"] = "cancelled"
    save(job)
    return True


def fail(job, e):
    if isinstance(e, Cancelled):
        return
    if isinstance(e, UserError):
        err = {"message": str(e), "hint": e.hint}
    elif isinstance(e, OSError) and getattr(e, "errno", None) == 28:
        err = {"message": "The disk is full.", "hint": "Free some disk space on the engine machine and retry."}
    else:
        traceback.print_exc()
        err = {"message": f"Something went wrong: {type(e).__name__}: {str(e)[:300]}",
               "hint": "Retry. If it keeps happening, check the engine console output."}
    update(job, status="error", error=err, message=err["message"])


# ---------------------------------------------------------------- workers --
def start_workers():
    for target in (_analyze_worker, _render_worker):
        threading.Thread(target=target, daemon=True).start()


def _analyze_worker():
    while True:
        jid = ANALYZE_Q.get()
        job = JOBS.get(jid)
        if not job or job["status"] not in ACTIVE:
            continue
        tok = TOKENS.setdefault(jid, CancelToken())
        try:
            analyze(job, tok)
        except Exception as e:
            if job["status"] != "cancelled":
                fail(job, e)
        finally:
            TOKENS.pop(jid, None)
            PENDING_AI.pop(jid, None)


def _render_worker():
    while True:
        jid = RENDER_Q.get()
        job = JOBS.get(jid)
        if not job or job["status"] != "rendering":
            continue
        tok = TOKENS.setdefault(jid, CancelToken())
        try:
            render(job, tok)
        except Exception as e:
            if job["status"] == "rendering":
                fail(job, e)
        finally:
            TOKENS.pop(jid, None)


def enqueue_analysis(job, ai_settings=None):
    if ai_settings and ai_settings.get("api_key"):
        PENDING_AI[job["id"]] = ai_settings
    TOKENS[job["id"]] = CancelToken()
    ANALYZE_Q.put(job["id"])


# --------------------------------------------------------------- analysis --
def find_source(d):
    files = [p for p in d.glob("source.*")
             if not p.name.endswith((".part", ".ytdl", ".tmp")) and ".part" not in p.name
             and not re.search(r"\.f\d+\.", p.name)]
    return max(files, key=lambda p: p.stat().st_size) if files else None


def analyze(job, tok):
    d = job_dir(job["id"])
    opts = job["options"]
    timings = job.setdefault("timings", {})
    if config.disk_free(d) < config.MIN_FREE_BYTES:
        raise UserError("The engine's disk is almost full.",
                        "Free at least 1 GB of disk space and retry.")
    media.require_ffmpeg()

    # 1. source --------------------------------------------------------------
    src = find_source(d)
    if src is None:
        if not job["source"].get("url"):
            raise UserError("The uploaded file is missing.", "Upload the video again.")
        update(job, status="downloading", message="Downloading video…")
        set_stage(job, "download", "running", 0)
        t = time.time()

        def info_cb(info):
            with LOCK:
                job["source"].update({k: v for k, v in info.items() if v})

        src = media.download(job["source"]["url"], d, opts["download_quality"], tok,
                             lambda f, label: set_stage(job, "download", progress=f, label=label),
                             info_cb)
        timings["download"] = round(time.time() - t, 1)
        set_stage(job, "download", "done", 1, label=f"{src.stat().st_size / 1e6:.0f} MB")
    else:
        set_stage(job, "download", "done" if job["source"].get("url") else "skipped", 1)
    tok.check()
    info = media.probe(src)
    with LOCK:
        job["source"].update(duration=round(info["duration"], 2), width=info["width"],
                             height=info["height"], has_video=info["has_video"],
                             has_audio=info["has_audio"], file=src.name)
    dur = info["duration"]
    if dur > config.MAX_DURATION:
        raise UserError(f"This video is {dur / 60:.0f} minutes; the limit is "
                        f"{config.MAX_DURATION // 60} minutes.",
                        "Trim it first or raise CLIPFORGE_MAX_DURATION_SEC.")
    if dur < max(8, opts["min_sec"]):
        raise UserError(f"This video is only {dur:.0f} seconds long — shorter than the "
                        f"minimum clip length ({opts['min_sec']} s).",
                        "Lower the minimum clip length or use a longer video.")

    # 2. audio ---------------------------------------------------------------
    wav = d / "audio.wav"
    if info["has_audio"]:
        if not wav.exists():
            update(job, status="extracting", message="Extracting 16 kHz mono audio…")
            set_stage(job, "audio", "running", 0)
            t = time.time()
            media.extract_audio(src, wav, dur, tok,
                                lambda f: set_stage(job, "audio", progress=f))
            timings["audio"] = round(time.time() - t, 1)
        set_stage(job, "audio", "done", 1)
    else:
        set_stage(job, "audio", "skipped", 1, label="no audio track")

    # 3. transcription -------------------------------------------------------
    tpath = d / "transcript.json"
    words, tmeta = [], {}
    if tpath.exists():
        cached = json.loads(tpath.read_text("utf-8"))
        if cached.get("meta", {}).get("model") == opts["whisper_model"]:
            words, tmeta = cached["words"], cached["meta"]
    if not words and info["has_audio"]:
        update(job, status="transcribing",
               message=f"Transcribing locally with Whisper {opts['whisper_model']}…")
        set_stage(job, "transcribe", "running", 0)
        t = time.time()
        words, tmeta = transcribe.transcribe(
            wav, dur, opts["whisper_model"], opts.get("language"), tok,
            lambda f, label: set_stage(job, "transcribe", progress=f, label=label))
        timings["transcribe"] = round(time.time() - t, 1)
        tmeta["seconds"] = timings["transcribe"]
        tmp = tpath.with_suffix(".tmp")
        tmp.write_text(json.dumps({"words": words, "meta": tmeta}), "utf-8")
        os.replace(tmp, tpath)
    set_stage(job, "transcribe", "done" if info["has_audio"] else "skipped", 1,
              label=f"{len(words)} words")
    tok.check()

    # 4. moments -------------------------------------------------------------
    update(job, status="analyzing", message="Finding the strongest moments…")
    set_stage(job, "moments", "running", 0)
    t = time.time()
    energies = media.audio_energies(wav) if wav.exists() else []
    scenes = []
    spath = d / "scenes.json"
    if info["has_video"] and opts.get("scene_detect", True):
        if spath.exists():
            scenes = json.loads(spath.read_text("utf-8"))
        else:
            set_stage(job, "moments", label="Detecting scene changes…")
            try:
                scenes = media.scene_changes(src, dur, tok,
                                             lambda f: set_stage(job, "moments", progress=0.8 * f))
                spath.write_text(json.dumps(scenes), "utf-8")
            except Cancelled:
                raise
            except Exception:
                scenes = []  # secondary signal only; never fail the job over it
    if info["has_video"] and "bars" not in job["source"]:
        set_stage(job, "moments", progress=0.82, label="Checking for black bars…")
        try:
            bars = media.detect_bars(src, dur, info["width"], info["height"], tok)
        except Cancelled:
            raise
        except Exception:
            bars = None
        with LOCK:
            job["source"]["bars"] = list(bars) if bars else None
    set_stage(job, "moments", progress=0.85, label="Scoring candidate windows…")
    speech = sum(w["end"] - w["start"] for w in words)
    notice = None
    if len(words) >= 40 and speech >= min(60.0, 0.05 * dur):
        cands = scoring.make_candidates(words, opts["min_sec"], opts["max_sec"],
                                        opts["count"], energies, scenes, dur)
        avg_p = sum(w["p"] for w in words) / len(words)
        if avg_p < 0.6:
            notice = ("Speech recognition confidence is low for this video "
                      f"({avg_p:.0%}). Check captions carefully, or re-run with a "
                      "bigger Whisper model in Settings.")
    else:
        if not info["has_video"]:
            raise UserError("No speech was found in this audio.",
                            "ClipForge finds moments from what people say. Try a video with talking.")
        cands = scoring.silent_candidates(dur, energies, scenes, opts["min_sec"],
                                          opts["max_sec"], opts["count"])
        notice = ("Little or no speech was found, so moments were picked by sound "
                  "level and scene changes instead. Clips will have no captions "
                  "unless you type them in the caption editor.")
    if not cands:
        raise UserError("No moments fit the chosen clip length.",
                        "Widen the min/max clip length and try again.")
    timings["moments"] = round(time.time() - t, 1)
    set_stage(job, "moments", "done", 1, label=f"{len(cands)} candidates")
    with LOCK:
        job["candidates"] = cands
        job["transcript"] = {**tmeta, "words": len(words),
                             "confidence": round(sum(w["p"] for w in words) / len(words), 3) if words else None}
        job["notice"] = notice
        job["scenes"] = len(scenes)

    # 5. optional AI ---------------------------------------------------------
    ai_settings = PENDING_AI.pop(job["id"], None)
    if ai_settings and any(c.get("text") for c in cands):
        update(job, message="One bounded AI re-rank call…")
        set_stage(job, "ai", "running", 0.3)
        t = time.time()
        usage, note, ok = ai_mod.rerank(cands, ai_settings)
        ai_settings.clear()
        timings["ai"] = round(time.time() - t, 1)
        scoring.preselect(cands, opts["count"])
        with LOCK:
            job["ai"] = {"used": ok, "note": note, "usage": usage,
                         "provider": None if not ok else "connected"}
        set_stage(job, "ai", "done", 1, label=note[:60])
    else:
        with LOCK:
            job["ai"] = {"used": False, "usage": None,
                         "note": "No AI connected: ranked by local heuristics (free, offline)."}
        set_stage(job, "ai", "skipped", 1)
    n_sel = sum(1 for c in cands if c["selected"])
    update(job, status="ready", progress=100, error=None,
           message=f"{len(cands)} candidate moments found; {n_sel} preselected.")


def run_ai(job, ai_settings):
    """Re-rank an analysed job later (one call per click)."""
    cands = job.get("candidates") or []
    usage, note, ok = ai_mod.rerank(cands, ai_settings)
    ai_settings.clear()
    if ok:
        scoring.preselect(cands, job["options"]["count"])
    with LOCK:
        job["ai"] = {"used": ok, "note": note, "usage": usage}
    save(job)
    return ok, note, usage


# ----------------------------------------------------------------- render --
def safe_name(s, fallback="clip"):
    s = re.sub(r"[^A-Za-z0-9 _-]", "", s or "").strip()
    s = re.sub(r"[\s_]+", "-", s)[:40].strip("-")
    return s or fallback


def clean_render_request(job, payload):
    cands = {c["id"]: c for c in job.get("candidates") or []}
    dur = (job.get("source") or {}).get("duration") or 1e9
    picks = []
    for p in (payload.get("picks") or [])[:12]:
        c = cands.get(p.get("id"))
        if not c and re.fullmatch(r"m\d{1,6}", str(p.get("id") or "")):
            try:  # a manual clip the user added in the studio
                c = {"id": p["id"], "start": float(p["start"]), "end": float(p["end"]),
                     "title": "Custom clip", "score": None}
            except (TypeError, ValueError, KeyError):
                c = None
        if not c:
            continue
        try:
            start = float(p.get("start", c["start"]))
            end = float(p.get("end", c["end"]))
        except (TypeError, ValueError):
            start, end = c["start"], c["end"]
        start = max(0.0, min(start, dur - 1))
        end = max(start + 2.0, min(end, dur, start + 180))
        try:
            focus = max(0.0, min(1.0, float(p.get("focus", 0.5))))
        except (TypeError, ValueError):
            focus = 0.5
        words = p.get("words")
        words = captions.validate_words(words, start, end) if isinstance(words, list) else None
        picks.append({
            "id": c["id"],
            "title": str(p.get("title") or c["title"])[:90],
            "description": str(p.get("description") or c.get("description") or "")[:500],
            "hashtags": " ".join(re.findall(r"#\w+", str(p.get("hashtags") or c.get("hashtags") or "")))[:200],
            "start": round(start, 3), "end": round(end, 3), "words": words, "focus": focus,
            "score": c["score"],
        })
    style = payload.get("style") or {}
    size = style.get("size")
    size = captions.SIZES.get(size) if isinstance(size, str) else size
    try:
        size = max(0.6, min(1.6, float(size or 1.0)))
    except (TypeError, ValueError):
        size = 1.0
    st = {
        "caption_style": captions.style_name(style.get("caption_style") or job["options"]["caption_style"]),
        "size": size,
        "position": style.get("position") if style.get("position") in captions.POSITIONS else "bottom",
        "highlight": style.get("highlight") if re.fullmatch(r"#[0-9a-fA-F]{6}", str(style.get("highlight") or "")) else "#F5C518",
        "captions": style.get("captions", True) is not False,
    }
    b = payload.get("brand") if isinstance(payload.get("brand"), dict) else {}
    brand = {
        "name": captions.clean_word(str(b.get("name") or ""))[:32],
        "color": b.get("color") if re.fullmatch(r"#[0-9a-fA-F]{6}", str(b.get("color") or "")) else st["highlight"],
        "corner": b.get("corner") if b.get("corner") in captions.CORNERS else "tr",
        "watermark": bool(b.get("watermark")),
        "chapter_tag": bool(b.get("chapter_tag")),
        "progress": bool(b.get("progress")),
    }
    rf = payload.get("reframe") if payload.get("reframe") in config.REFRAMES else job["options"]["reframe"]
    aspect = payload.get("aspect") if payload.get("aspect") in config.ASPECTS else "9:16"
    return {"picks": picks, "style": st, "reframe": rf, "aspect": aspect, "brand": brand,
            "compile": bool(payload.get("compile")) and len(picks) > 1,
            "preset": job["options"].get("render_preset", "veryfast")}


def start_render(job, payload):
    req = clean_render_request(job, payload)
    if not req["picks"]:
        raise UserError("Select at least one moment to render.")
    with LOCK:
        job["render"] = {
            "request": req, "started": now(),
            "clips": [{"id": p["id"], "n": i + 1, "title": p["title"], "status": "queued",
                       "progress": 0} for i, p in enumerate(req["picks"])],
        }
        job.update(status="rendering", progress=0, error=None,
                   message=f"Rendering {len(req['picks'])} clips…", results=[], zip=None, compiled=None)
    save(job)
    TOKENS[job["id"]] = CancelToken()
    RENDER_Q.put(job["id"])


def words_for(job, pick):
    if pick.get("words") is not None:
        return pick["words"]
    tpath = job_dir(job["id"]) / "transcript.json"
    if tpath.exists():
        words = json.loads(tpath.read_text("utf-8"))["words"]
        return [w for w in words if w["end"] > pick["start"] and w["start"] < pick["end"]]
    c = next((c for c in job["candidates"] if c["id"] == pick["id"]), {})
    return c.get("words", [])


def render(job, tok):
    d = job_dir(job["id"])
    out = d / "clips"
    out.mkdir(exist_ok=True)
    src = find_source(d)
    if not src:
        raise UserError("The source video is missing, so clips can't be rendered.",
                        "Start a new job with the same link or file.")
    exe = media.require_ffmpeg()
    req = job["render"]["request"]
    info = job["source"]
    has_audio = info.get("has_audio", True)
    t_all = time.time()
    results = []
    n = len(req["picks"])
    for i, pick in enumerate(req["picks"]):
        tok.check()
        slot = job["render"]["clips"][i]
        base = f"{i + 1:02d}-{safe_name(pick['title'])}"
        mp4 = out / f"{base}.mp4"
        if slot["status"] == "done" and mp4.exists() and slot.get("result"):
            results.append(slot["result"])  # resumed after restart: keep it
            continue
        if config.disk_free(d) < 300 * 1024 * 1024:
            raise UserError("The disk filled up while rendering.",
                            "Free some disk space and press Render again; finished clips are kept.")
        with LOCK:
            slot.update(status="rendering", progress=0)
        update(job, message=f"Rendering clip {i + 1} of {n}: {pick['title']}")
        t = time.time()
        start, end = pick["start"], pick["end"]
        dur = round(end - start, 3)
        words = words_for(job, pick)
        st = req["style"]
        ass_name = f"{base}.ass"
        ow, oh = config.ASPECTS[req.get("aspect", "9:16")]
        brand = dict(req.get("brand") or {})
        brand["chapter"] = f"{i + 1:02d}/{n:02d}  {pick['title']}"
        (out / ass_name).write_text(captions.build_ass(
            words if st["captions"] else [], start, end, st["caption_style"],
            st["size"], st["position"], st["highlight"], width=ow, height=oh,
            brand=brand), "utf-8")
        (out / f"{base}.srt").write_text(captions.build_srt(words, start, end), "utf-8")
        txt = captions.plain_text([w for w in words if start <= w["start"] < end])
        (out / f"{base}.txt").write_text(
            f"{pick['title']}\n\n{txt}\n" + (f"\n{pick['description']}\n" if pick["description"] else "")
            + (f"\n{pick['hashtags']}\n" if pick["hashtags"] else ""), "utf-8")

        note = None
        track_expr = None
        if req["reframe"] == "track" and info.get("has_video"):
            with LOCK:
                slot["label"] = "Tracking speaker…"
            samples, note = reframe.track_faces(src, start, end, token=tok)
            if samples:
                bars = info.get("bars")
                pw, ph = (bars[0], bars[1]) if bars else (info["width"], info["height"])
                keys = reframe.camera_path(reframe.to_picture(samples, info["width"], bars), pw, ph,
                                           ratio=ow / oh)
                track_expr = reframe.track_expression(keys)
        vf = reframe.base_filter(req["reframe"], info.get("width"), info.get("height"), track_expr,
                                 tuple(info["bars"]) if info.get("bars") else None,
                                 out_w=ow, out_h=oh, focus=pick.get("focus", 0.5))
        fo = max(0.0, dur - 0.25)
        vf += (f";[v0]ass={ass_name}:fontsdir=fonts,fade=t=in:st=0:d=0.2,"
               f"fade=t=out:st={fo:.2f}:d=0.25,format=yuv420p[v]")
        cmd = [exe, "-y", "-v", "error", "-nostats", "-progress", "pipe:1",
               "-ss", f"{start:.3f}", "-i", str(src)]
        if not has_audio:
            cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        if not info.get("has_video"):
            raise UserError("This source has no video track, so vertical clips can't be made.",
                            "Use a video file.")
        cmd += ["-t", f"{dur:.3f}", "-filter_complex", vf, "-map", "[v]",
                "-map", "0:a:0" if has_audio else "1:a:0"]
        if has_audio:
            cmd += ["-af", f"loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=in:st=0:d=0.15,"
                           f"afade=t=out:st={max(0.0, dur - 0.3):.2f}:d=0.3,aresample=48000"]
        cmd += ["-c:v", "libx264", "-preset", req["preset"], "-crf", "20",
                "-profile:v", "high", "-r", "30", "-g", "60",
                "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
                "-movflags", "+faststart", "-shortest", f"{base}.part.mp4"]
        (out / "fonts").mkdir(exist_ok=True)

        def prog(f, slot=slot):
            with LOCK:
                slot["progress"] = round(f * 100, 1)
                done = sum(1 for c in job["render"]["clips"] if c["status"] == "done")
                job["progress"] = round(100 * (done + f) / n, 1)
            _throttled_save(job)
        media.run(cmd, token=tok, on_line=media.ffmpeg_progress(dur, prog), cwd=str(out))
        os.replace(out / f"{base}.part.mp4", mp4)
        media.run([exe, "-y", "-v", "error", "-ss", f"{min(dur * 0.3, 3):.2f}", "-i", str(mp4),
                   "-frames:v", "1", "-vf", "scale=540:-2", "-q:v", "3", f"{base}.jpg"],
                  token=tok, cwd=str(out))
        p = media.probe(mp4)
        res = {"id": pick["id"], "n": i + 1, "title": pick["title"],
               "description": pick["description"], "hashtags": pick["hashtags"],
               "score": pick["score"], "start": start, "end": end,
               "file": mp4.name, "thumb": f"{base}.jpg", "srt": f"{base}.srt",
               "txt": f"{base}.txt", "duration": round(p["duration"], 2),
               "width": p["width"], "height": p["height"],
               "size": mp4.stat().st_size, "seconds": round(time.time() - t, 1),
               "reframe_note": note}
        results.append(res)
        with LOCK:
            slot.update(status="done", progress=100, result=res, label=None)
            job["results"] = list(results)
        save(job)
    compiled = None
    if req.get("compile") and len(results) > 1:
        update(job, message="Joining clips into one compiled video…")
        compiled = compile_cut(job, results, tok)
        job["compiled"] = compiled
    update(job, message="Packaging ZIP…")
    zname = build_zip(job, results, compiled)
    job["timings"]["render"] = round(time.time() - t_all, 1)
    update(job, status="done", progress=100, zip=zname,
           message=f"{len(results)} clips ready.")


def compile_cut(job, results, tok):
    """Join rendered clips (identical encode settings) into one MP4 without
    re-encoding."""
    out = job_dir(job["id"]) / "clips"
    lst = out / "concat.txt"
    lst.write_text("".join(f"file '{r['file']}'\n" for r in results), "utf-8")
    name = "00-compiled.mp4"
    media.run([media.require_ffmpeg(), "-y", "-v", "error", "-f", "concat", "-safe", "0",
               "-i", "concat.txt", "-c", "copy", "-movflags", "+faststart", "00-compiled.part.mp4"],
              token=tok, cwd=str(out))
    os.replace(out / "00-compiled.part.mp4", out / name)
    lst.unlink(missing_ok=True)
    p = media.probe(out / name)
    return {"file": name, "duration": round(p["duration"], 2), "width": p["width"],
            "height": p["height"], "size": (out / name).stat().st_size}


def schedule_rows(job, results):
    opts = job["options"]
    hh, mm = map(int, opts.get("post_time", "18:00").split(":"))
    ppd = opts.get("posts_per_day", 1)
    first = (datetime.now() + timedelta(days=1)).replace(hour=hh, minute=mm, second=0, microsecond=0)
    gap = timedelta(hours=24 / ppd)
    rows = []
    for k, r in enumerate(results):
        when = first + gap * k
        rows.append({"post_at": when.strftime("%Y-%m-%d %H:%M"),
                     "platforms": "tiktok,youtube_shorts,instagram_reels",
                     "file": f"clips/{r['file']}", "title": r["title"],
                     "description": r.get("description") or r["title"],
                     "hashtags": r.get("hashtags") or "", "score": r["score"],
                     "duration_sec": r["duration"]})
    return rows


def build_zip(job, results, compiled=None):
    d = job_dir(job["id"])
    out = d / "clips"
    title = (job.get("source") or {}).get("title") or "clipforge"
    zname = f"clipforge-{safe_name(title, 'clips')[:30]}-{job['id'][:6]}.zip"
    tmp = d / (zname + ".tmp")
    rows = schedule_rows(job, results)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()) if rows else ["post_at"])
    w.writeheader()
    w.writerows(rows)
    meta = {"source": {k: job["source"].get(k) for k in ("title", "url", "duration", "filename")},
            "generated": datetime.now().isoformat(timespec="seconds"),
            "transcript": job.get("transcript"), "ai": job.get("ai", {}).get("note"),
            "clips": [{k: r.get(k) for k in ("n", "title", "description", "hashtags", "score",
                                             "start", "end", "duration", "file", "srt", "txt")}
                      for r in results]}
    with zipfile.ZipFile(tmp, "w") as z:
        for r in results:
            z.write(out / r["file"], f"clips/{r['file']}", zipfile.ZIP_STORED)
            z.write(out / r["thumb"], f"thumbnails/{r['thumb']}", zipfile.ZIP_STORED)
            z.write(out / r["srt"], f"captions/{r['srt']}", zipfile.ZIP_DEFLATED)
            z.write(out / r["txt"], f"captions/{r['txt']}", zipfile.ZIP_DEFLATED)
        if compiled:
            z.write(out / compiled["file"], compiled["file"], zipfile.ZIP_STORED)
        z.writestr("schedule.csv", buf.getvalue(), zipfile.ZIP_DEFLATED)
        z.writestr("metadata.json", json.dumps(meta, indent=2), zipfile.ZIP_DEFLATED)
        z.writestr("titles.txt", "\n".join(f"{r['n']:02d}. {r['title']}" for r in results) + "\n",
                   zipfile.ZIP_DEFLATED)
        z.writestr("README.txt", (
            "Made with ClipForge.\n\nclips/       H.264/AAC MP4s (1080x1920 unless another aspect was chosen), captions burned in\n"
            "captions/    .srt subtitle files and .txt transcripts (title, text, description, hashtags)\n"
            "thumbnails/  one JPG per clip\nschedule.csv suggested posting plan (Postiz-style columns)\n"
            "metadata.json scores, timings and source\n\nCaptions come from automatic speech "
            "recognition. Check names and numbers before posting.\n"), zipfile.ZIP_DEFLATED)
    os.replace(tmp, d / zname)
    for old in d.glob("clipforge-*.zip"):
        if old.name != zname:
            old.unlink(missing_ok=True)
    return zname


# --------------------------------------------------------------- recovery --
def load_all():
    config.JOBS_DIR.mkdir(parents=True, exist_ok=True)
    resumed = []
    for f in sorted(config.JOBS_DIR.glob("*/job.json")):
        try:
            job = json.loads(f.read_text("utf-8"))
            if not ID_RE.match(job.get("id", "")):
                continue
        except (OSError, ValueError):
            continue
        st = job.get("status")
        if st in ACTIVE:
            job.update(status="queued", message="Resuming after restart…")
            if job.get("stages", {}).get("ai", {}).get("status") in ("pending", "running"):
                job["ai"] = {"used": False, "usage": None,
                             "note": "AI step skipped after a restart (keys are never stored). "
                                     "You can re-run AI from the review screen."}
            resumed.append(("analyze", job))
        elif st == "rendering":
            if job.get("render", {}).get("request"):
                for c in job["render"]["clips"]:
                    if c["status"] == "rendering":
                        c.update(status="queued", progress=0)
                job["message"] = "Resuming render after restart…"
                resumed.append(("render", job))
            else:
                job.update(status="ready", message="Render interrupted by restart; press Render again.")
        JOBS[job["id"]] = job
        save(job)
    for kind, job in resumed:
        TOKENS[job["id"]] = CancelToken()
        (ANALYZE_Q if kind == "analyze" else RENDER_Q).put(job["id"])
    return len(resumed)
