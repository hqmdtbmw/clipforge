#!/usr/bin/env python3
"""ClipForge by MDTBMW — turn one long video into captioned vertical clips.

Stdlib-only HTTP server. Pipeline: yt-dlp (or upload) -> ffmpeg audio ->
faster-whisper word timestamps -> heuristic moment scoring -> optional ONE
bounded AI re-ranking call -> ffmpeg render (1080x1920, ASS karaoke captions).

Works fully without AI. API keys are received per-request, used once, and
never stored or logged.
"""
import array
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "jobs"
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8766"))
WHISPER_MODEL = os.environ.get("CLIPFORGE_WHISPER_MODEL", "base")
MAX_UPLOAD = int(os.environ.get("CLIPFORGE_MAX_UPLOAD_MB", "500")) * 1024 * 1024
MAX_DURATION = int(os.environ.get("CLIPFORGE_MAX_DURATION_SEC", "7200"))

JOBS = {}
LOCK = threading.Lock()
WHISPER_LOCK = threading.Lock()  # one transcription at a time (RAM-friendly)
_whisper = None

# ---------------------------------------------------------------- scoring ---
HOOK_WORDS = {"why", "how", "never", "always", "secret", "truth", "mistake",
              "stop", "listen", "imagine", "nobody", "everybody", "first",
              "biggest", "worst", "best", "free", "money", "warning"}
EMOTION_WORDS = {"love", "hate", "fear", "afraid", "amazing", "incredible",
                 "powerful", "pain", "joy", "angry", "beautiful", "hard",
                 "believe", "faith", "dream", "proud", "shame", "hope",
                 "strong", "weak", "die", "live", "heart", "soul"}
PAYOFF_WORDS = {"because", "therefore", "so", "remember", "finally",
                "result", "means", "promise", "always", "never", "start",
                "finish", "now", "today", "responsibility", "story"}
STOP = set("the a an and or but if then else of at by for with about into "
           "through after over between out against during without before "
           "under around among is are was were be been being have has had "
           "do does did will would shall should can could may might must "
           "i you he she it we they me him her us them my your his its our "
           "their this that these those am as to in on".split())


def _words_of(text):
    return re.findall(r"[a-z0-9']+", text.lower())


def score_window(words, energy=0.5):
    """Heuristic 0-100 score with breakdown for one candidate window.

    words: [{w,start,end,p}]; energy: 0-1 normalised audio energy.
    """
    if not words:
        return 0, {}
    text = " ".join(w["w"] for w in words)
    toks = _words_of(text)
    dur = max(0.1, words[-1]["end"] - words[0]["start"])
    first = _words_of(" ".join(w["w"] for w in words[:8]))
    last = _words_of(" ".join(w["w"] for w in words[-10:]))

    hook = 30.0
    if "?" in " ".join(w["w"] for w in words[:12]):
        hook += 30
    if any(t.isdigit() for t in first):
        hook += 20
    hook += 12 * sum(1 for t in first if t in HOOK_WORDS)
    if first and first[0] in HOOK_WORDS:
        hook += 10

    content = [t for t in toks if t not in STOP]
    value = min(100.0, (len(content) / dur) * 42)  # ~2.4 content w/s = 100
    emotion = min(100.0, 25 + 18 * sum(1 for t in toks if t in EMOTION_WORDS))
    payoff = min(100.0, 30 + 16 * sum(1 for t in last if t in PAYOFF_WORDS))
    if text.rstrip().endswith((".", "!", "?")):
        payoff += 10

    wps = len(toks) / dur
    pace = max(0.0, 100 - abs(wps - 2.6) * 45)  # sweet spot ~2.6 words/sec
    conf = sum(w.get("p", 0.8) for w in words) / len(words)
    coherence = min(100.0, 35 + conf * 55 + (10 if len(toks) >= 25 else 0))
    energy_s = min(100.0, energy * 130)

    parts = {"hook": round(min(100, hook)), "coherence": round(coherence),
             "emotion": round(emotion), "value": round(value),
             "payoff": round(min(100, payoff)), "pace": round(pace),
             "energy": round(energy_s)}
    total = (parts["hook"] * .24 + parts["coherence"] * .16 +
             parts["emotion"] * .14 + parts["value"] * .18 +
             parts["payoff"] * .14 + parts["pace"] * .07 +
             parts["energy"] * .07)
    return round(total), parts


def segment_sentences(words):
    """Group word dicts into sentences (punctuation or >0.8s gap)."""
    sents, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        gap = (words[i + 1]["start"] - w["end"]) if i + 1 < len(words) else 9
        if w["w"].rstrip().endswith((".", "!", "?")) or gap > 0.8:
            sents.append(cur)
            cur = []
    if cur:
        sents.append(cur)
    return [s for s in sents if s]


def make_candidates(words, min_sec, max_sec, count, energies=None):
    """Sentence-aligned candidate windows, scored, non-overlapping top pool."""
    sents = segment_sentences(words)
    windows = []
    for i in range(len(sents)):
        cur = []
        for j in range(i, len(sents)):
            cur = cur + sents[j]
            dur = cur[-1]["end"] - cur[0]["start"]
            if dur > max_sec:
                break
            if dur >= min_sec:
                windows.append(list(cur))
    if not windows and words:  # very short video: whole thing / word chunks
        step = max(5, int(max_sec))
        t = words[0]["start"]
        while t < words[-1]["end"]:
            chunk = [w for w in words if t <= w["start"] < t + step]
            if len(chunk) >= 5:
                windows.append(chunk)
            t += step
    scored = []
    for win in windows:
        start, end = win[0]["start"], win[-1]["end"]
        energy = 0.5
        if energies:
            vals = [v for (a, b, v) in energies if b > start and a < end]
            if vals:
                energy = sum(vals) / len(vals)
        score, parts = score_window(win, energy)
        scored.append({"start": round(start, 2), "end": round(end, 2),
                       "duration": round(end - start, 2), "score": score,
                       "breakdown": parts,
                       "text": " ".join(w["w"] for w in win).strip(),
                       "confidence": round(
                           sum(w.get("p", .8) for w in win) / len(win), 3),
                       "words": win})
    scored.sort(key=lambda c: -c["score"])
    pool_size = max(count, min(12, count * 2))
    picked = []
    for c in scored:
        if any(c["start"] < p["end"] and p["start"] < c["end"]
               for p in picked):
            continue
        picked.append(c)
        if len(picked) >= pool_size:
            break
    picked.sort(key=lambda c: c["start"])
    for i, c in enumerate(picked):
        c["id"] = f"c{i+1}"
        c["title"] = auto_title(c["text"])
        c["selected"] = c["score"] >= sorted(
            (p["score"] for p in picked), reverse=True)[min(count, len(picked)) - 1] \
            if picked else False
    # ensure exactly <=count preselected (highest scores)
    ranked = sorted(picked, key=lambda c: -c["score"])
    for i, c in enumerate(ranked):
        c["selected"] = i < count
    return picked


def auto_title(text):
    toks = [t for t in _words_of(text) if t not in STOP][:6]
    return " ".join(t.capitalize() for t in toks) or "Clip"


def audio_energies(wav_path):
    """Per-second normalised RMS energy from a 16k mono 16-bit wav."""
    try:
        with wave.open(str(wav_path), "rb") as wf:
            rate, n = wf.getframerate(), wf.getnframes()
            raw = wf.readframes(n)
        samples = array.array("h")
        samples.frombytes(raw[:len(raw) // 2 * 2])
        out, peak = [], 1.0
        per = rate
        rms_list = []
        for i in range(0, len(samples), per):
            chunk = samples[i:i + per]
            if not chunk:
                break
            rms = math.sqrt(sum(s * s for s in chunk) / len(chunk))
            rms_list.append(rms)
            peak = max(peak, rms)
        for i, rms in enumerate(rms_list):
            out.append((float(i), float(i + 1), min(1.0, rms / peak)))
        return out
    except Exception:
        return []


# ------------------------------------------------------------------- AI -----
AI_DEFAULTS = {
    "gemini": ("https://generativelanguage.googleapis.com/v1beta",
               "gemini-2.0-flash"),
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini"),
    "openrouter": ("https://openrouter.ai/api/v1", "openai/gpt-4o-mini"),
    "groq": ("https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
    "custom": ("", ""),
}


def ai_rerank(candidates, ai):
    """ONE bounded call: top 12 candidates, ~500 chars each. Returns
    (usage_dict_or_None, note). Mutates candidate score/title in place."""
    provider = (ai.get("provider") or "gemini").lower()
    key = ai.get("api_key") or ""
    base, model = AI_DEFAULTS.get(provider, AI_DEFAULTS["custom"])
    base = (ai.get("base_url") or base).rstrip("/")
    model = ai.get("model") or model
    if not key or not base or not model:
        return None, "AI settings incomplete; heuristic scores kept."
    top = sorted(candidates, key=lambda c: -c["score"])[:12]
    listing = "\n".join(
        f'{c["id"]} [{c["start"]:.0f}s-{c["end"]:.0f}s] {c["text"][:500]}'
        for c in top)
    prompt = (
        "You rank short-video clip candidates from a transcript. Score each "
        "0-100 for viral short-form potential (hook, standalone sense, "
        "emotion, value, payoff). Reply ONLY with JSON: "
        '{"clips":[{"id":"c1","score":80,"title":"short title",'
        '"hook":"one-line hook"}]}\n\n' + listing)
    try:
        if provider == "gemini":
            url = f"{base}/models/{model}:generateContent"
            body = {"contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.2,
                                         "maxOutputTokens": 900}}
            req = urllib.request.Request(
                url, data=json.dumps(body).encode(),
                headers={"Content-Type": "application/json",
                         "x-goog-api-key": key})
            with urllib.request.urlopen(req, timeout=45) as r:
                data = json.load(r)
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            u = data.get("usageMetadata", {})
            usage = {"prompt_tokens": u.get("promptTokenCount"),
                     "output_tokens": u.get("candidatesTokenCount")}
        else:
            body = {"model": model, "temperature": 0.2, "max_tokens": 900,
                    "messages": [{"role": "user", "content": prompt}]}
            req = urllib.request.Request(
                f"{base}/chat/completions", data=json.dumps(body).encode(),
                headers={"Content-Type": "application/json",
                         "Authorization": f"Bearer {key}"})
            with urllib.request.urlopen(req, timeout=45) as r:
                data = json.load(r)
            text = data["choices"][0]["message"]["content"]
            u = data.get("usage", {})
            usage = {"prompt_tokens": u.get("prompt_tokens"),
                     "output_tokens": u.get("completion_tokens")}
        m = re.search(r"\{.*\}", text, re.S)
        parsed = json.loads(m.group(0))
        by_id = {c["id"]: c for c in candidates}
        for item in parsed.get("clips", []):
            c = by_id.get(item.get("id"))
            if c and isinstance(item.get("score"), (int, float)):
                c["heuristic_score"] = c["score"]
                c["score"] = max(0, min(100, round(item["score"])))
                if item.get("title"):
                    c["title"] = str(item["title"])[:80]
                if item.get("hook"):
                    c["hook"] = str(item["hook"])[:140]
        return usage, f"AI re-ranked {len(top)} candidates in one call."
    except Exception as e:  # graceful fallback, never leak the key
        return None, f"AI re-rank failed ({type(e).__name__}); heuristic scores kept."


# -------------------------------------------------------------- pipeline ----
def run(cmd, timeout=1800):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout or "command failed")[-600:])
    return p.stdout


def probe_duration(path):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "json", str(path)], timeout=60)
    return float(json.loads(out)["format"]["duration"])


def get_whisper():
    global _whisper
    if _whisper is None:
        from faster_whisper import WhisperModel
        _whisper = WhisperModel(WHISPER_MODEL, device="cpu",
                                compute_type="int8")
    return _whisper


def load_wav_array(wav_path):
    """16k mono 16-bit wav -> float32 numpy array (avoids PyAV decoding,
    whose API varies across versions)."""
    import numpy as np
    with wave.open(str(wav_path), "rb") as wf:
        raw = wf.readframes(wf.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe(wav_path):
    with WHISPER_LOCK:
        model = get_whisper()
        segments, info = model.transcribe(
            load_wav_array(wav_path), word_timestamps=True, vad_filter=True,
            beam_size=5)
        words = []
        for seg in segments:
            for w in (seg.words or []):
                words.append({"w": w.word.strip(), "start": round(w.start, 3),
                              "end": round(w.end, 3),
                              "p": round(float(w.probability), 3)})
    return words, getattr(info, "language", None), \
        round(float(getattr(info, "language_probability", 0) or 0), 3)


def set_job(job, **kw):
    with LOCK:
        job.update(kw)
    save_job(job)


def save_job(job):
    d = DATA / job["id"]
    d.mkdir(parents=True, exist_ok=True)
    public = {k: v for k, v in job.items() if k not in ("ai",)}
    (d / "job.json").write_text(json.dumps(public, indent=1), "utf-8")


def process_job(job):
    d = DATA / job["id"]
    d.mkdir(parents=True, exist_ok=True)
    opts = job["options"]
    try:
        if job.get("url"):
            set_job(job, status="downloading", progress=10,
                    message="Downloading video with yt-dlp…")
            ytdlp = [shutil.which("yt-dlp")] if shutil.which("yt-dlp") \
                else [sys.executable, "-m", "yt_dlp"]
            extra = ["--no-check-certificates"] if os.environ.get(
                "CLIPFORGE_YTDLP_INSECURE") == "1" else []
            run(ytdlp + extra + ["--no-playlist", "--no-warnings",
                 "-f", "bv*[height<=720]+ba/b[height<=720]/b",
                 "--merge-output-format", "mp4",
                 "-o", str(d / "source.%(ext)s"), job["url"]], timeout=1200)
            srcs = sorted(d.glob("source.*"))
            if not srcs:
                raise RuntimeError("Download produced no file.")
            src = srcs[0]
        else:
            src = d / job["source_file"]
        dur = probe_duration(src)
        if dur > MAX_DURATION:
            raise RuntimeError(f"Video is {dur/60:.0f} min; limit is "
                               f"{MAX_DURATION//60} min.")
        set_job(job, status="transcribing", progress=30, duration=round(dur, 1),
                message="Extracting audio…")
        run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn",
             "-ar", "16000", "-ac", "1", str(d / "audio.wav")], timeout=600)
        set_job(job, progress=40,
                message=f"Transcribing locally (Whisper {WHISPER_MODEL}, "
                        "word timestamps)…")
        words, lang, lang_p = transcribe(d / "audio.wav")
        if len(words) < 10:
            raise RuntimeError("Almost no speech found. ClipForge finds "
                               "moments from speech; try a talking video.")
        set_job(job, progress=75, language=lang, language_probability=lang_p,
                word_count=len(words), message="Scoring moments…")
        energies = audio_energies(d / "audio.wav")
        cands = make_candidates(words, opts["min_sec"], opts["max_sec"],
                                opts["count"], energies)
        if not cands:
            raise RuntimeError("No candidate moments in that length range.")
        note = "Heuristic scoring (no AI connected)."
        usage = None
        if job.get("ai"):
            set_job(job, progress=85, message="One bounded AI re-rank call…")
            usage, note = ai_rerank(cands, job["ai"])
            job.pop("ai", None)  # key discarded immediately after use
            ranked = sorted(cands, key=lambda c: -c["score"])
            for i, c in enumerate(ranked):
                c["selected"] = i < opts["count"]
        set_job(job, status="ready", progress=100, candidates=cands,
                ai_note=note, ai_usage=usage,
                message=f"{len(cands)} candidate moments found. "
                        "Edit captions, pick clips, render.")
    except Exception as e:
        job.pop("ai", None)
        set_job(job, status="error", progress=100,
                message=f"{type(e).__name__}: {e}"[:500])


# ---------------------------------------------------------------- render ----
def ass_time(t):
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def srt_time(t):
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((s % 1) * 1000):03d}"


def retime_words(text, start, end):
    """Edited caption text -> words spread proportionally over the clip."""
    toks = text.split()
    if not toks:
        return []
    weights = [max(2, len(t)) for t in toks]
    total = sum(weights)
    out, t = [], start
    for tok, wgt in zip(toks, weights):
        span = (end - start) * wgt / total
        out.append({"w": tok, "start": round(t, 3),
                    "end": round(t + span, 3), "p": 1.0})
        t += span
    return out


def build_ass(words, clip_start, style):
    """ASS captions. bold = karaoke word highlight; clean = lines;
    minimal = smaller lines. Times relative to clip start."""
    size = {"bold": 68, "clean": 56, "minimal": 44}.get(style, 68)
    margin_v = {"bold": 300, "clean": 240, "minimal": 180}.get(style, 300)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,DejaVu Sans,{size},&H0018C5F5,&H00FFFFFF,&H00111212,&H00000000,-1,0,0,0,100,100,0,0,1,6,0,2,60,60,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    rel = [{"w": w["w"], "start": max(0, w["start"] - clip_start),
            "end": max(0.05, w["end"] - clip_start)} for w in words]
    lines = []
    per = 3 if style == "bold" else 6
    for i in range(0, len(rel), per):
        grp = rel[i:i + per]
        start, end = grp[0]["start"], grp[-1]["end"] + 0.12
        if style == "bold":
            text = "".join(
                "{\\k%d}%s " % (max(1, round((w["end"] - w["start"]) * 100)),
                                w["w"].replace("{", "").replace("}", ""))
                for w in grp).strip()
        else:
            text = " ".join(w["w"] for w in grp)
        lines.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},"
                     f"Cap,,0,0,0,,{text}")
    return header + "\n".join(lines) + "\n"


def build_srt(words, clip_start):
    rel = [{"w": w["w"], "start": max(0, w["start"] - clip_start),
            "end": max(0.05, w["end"] - clip_start)} for w in words]
    out = []
    for i in range(0, len(rel), 6):
        grp = rel[i:i + 6]
        out.append(f"{len(out)+1}\n{srt_time(grp[0]['start'])} --> "
                   f"{srt_time(grp[-1]['end'])}\n"
                   + " ".join(w["w"] for w in grp) + "\n")
    return "\n".join(out)


def safe_name(s, fallback="clip"):
    s = re.sub(r"[^A-Za-z0-9 _-]", "", s or "").strip()
    s = re.sub(r"\s+", "-", s)[:48].strip("-")
    return s or fallback


def render_job(job, picks, style, reframe):
    d = DATA / job["id"]
    src = next(iter(sorted(d.glob("source.*"))), None) or d / job["source_file"]
    out_dir = d / "clips"
    out_dir.mkdir(exist_ok=True)
    rendered = []
    try:
        for n, pick in enumerate(picks, 1):
            cand = next(c for c in job["candidates"] if c["id"] == pick["id"])
            title = pick.get("title") or cand["title"]
            text = (pick.get("text") or "").strip()
            words = cand["words"]
            if text and text != cand["text"]:
                words = retime_words(text, cand["start"], cand["end"])
            base = f"{n:02d}-{safe_name(title)}"
            ass_path = out_dir / f"{base}.ass"
            ass_path.write_text(build_ass(words, cand["start"], style), "utf-8")
            (out_dir / f"{base}.srt").write_text(
                build_srt(words, cand["start"]), "utf-8")
            (out_dir / f"{base}.txt").write_text(
                f"{title}\n\n{text or cand['text']}\n", "utf-8")
            dur = cand["end"] - cand["start"]
            ass_esc = str(ass_path).replace("\\", "/").replace(":", "\\:")
            if reframe == "crop":
                vf = ("scale=1080:1920:force_original_aspect_ratio=increase,"
                      f"crop=1080:1920,ass='{ass_esc}'")
            else:  # blur-pad
                vf = ("split[a][b];"
                      "[a]scale=1080:1920:force_original_aspect_ratio=increase,"
                      "crop=1080:1920,gblur=sigma=42,eq=brightness=-0.18[bg];"
                      "[b]scale=1080:-2[fg];"
                      f"[bg][fg]overlay=(W-w)/2:(H-h)/2,ass='{ass_esc}'")
            fade_out = max(0.0, dur - 0.2)
            run(["ffmpeg", "-y", "-v", "error",
                 "-ss", str(cand["start"]), "-i", str(src),
                 "-t", str(dur), "-filter_complex", vf,
                 "-af", f"loudnorm=I=-14:TP=-1.5:LRA=11,"
                        f"afade=t=in:st=0:d=0.15,"
                        f"afade=t=out:st={fade_out:.2f}:d=0.2",
                 "-c:v", "libx264", "-preset", "medium", "-crf", "19",
                 "-pix_fmt", "yuv420p", "-r", "30",
                 "-c:a", "aac", "-b:a", "160k",
                 "-movflags", "+faststart", str(out_dir / f"{base}.mp4")],
                timeout=900)
            run(["ffmpeg", "-y", "-v", "error", "-ss", "0.5",
                 "-i", str(out_dir / f"{base}.mp4"), "-frames:v", "1",
                 "-q:v", "3", str(out_dir / f"{base}.jpg")], timeout=120)
            rendered.append({"id": cand["id"], "title": title,
                             "file": f"{base}.mp4", "thumb": f"{base}.jpg",
                             "srt": f"{base}.srt", "duration": cand["duration"],
                             "score": cand["score"]})
            set_job(job, progress=round(100 * n / len(picks)),
                    message=f"Rendered {n}/{len(picks)} clips…")
        # ZIP: clips + captions + Postiz-style schedule.csv
        zip_path = d / "clipforge-clips.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for r in rendered:
                for f in (r["file"], r["srt"],
                          r["file"].replace(".mp4", ".txt")):
                    z.write(out_dir / f, f)
            rows = ["file,title,caption,platforms,post_at"]
            for r in rendered:
                cap = (out_dir / r["file"].replace(".mp4", ".txt")) \
                    .read_text("utf-8").split("\n\n", 1)[-1].strip()
                rows.append('"{f}","{t}","{c}","tiktok,youtube,instagram",'
                            .format(f=r["file"],
                                    t=r["title"].replace('"', "'"),
                                    c=cap.replace('"', "'").replace("\n", " ")))
            z.writestr("schedule.csv", "\n".join(rows) + "\n")
        set_job(job, status="done", progress=100, rendered=rendered,
                message=f"{len(rendered)} clips ready to download.")
    except Exception as e:
        set_job(job, status="error", progress=100,
                message=f"Render failed: {type(e).__name__}: {e}"[:500])


# ------------------------------------------------------------------ HTTP ----
def health():
    def has(mod):
        try:
            __import__(mod)
            return True
        except Exception:
            return False
    return {"ok": True, "app": "ClipForge by MDTBMW",
            "ffmpeg": bool(shutil.which("ffmpeg")),
            "ffprobe": bool(shutil.which("ffprobe")),
            "yt_dlp": has("yt_dlp"), "faster_whisper": has("faster_whisper"),
            "whisper_model": WHISPER_MODEL, "ai_required": False}


def clean_options(o):
    o = o or {}
    def clamp(v, lo, hi, default):
        try:
            return max(lo, min(hi, type(default)(v)))
        except Exception:
            return default
    return {"count": clamp(o.get("count"), 1, 12, 5),
            "min_sec": clamp(o.get("min_sec"), 5, 120, 20),
            "max_sec": clamp(o.get("max_sec"), 10, 180, 60)}


def parse_multipart(body, content_type):
    """Minimal multipart parser: returns (fields dict, files dict)."""
    m = re.search(r"boundary=(.+)$", content_type)
    if not m:
        raise ValueError("bad multipart")
    boundary = m.group(1).strip().strip('"').encode()
    fields, files = {}, {}
    for part in body.split(b"--" + boundary):
        if b"\r\n\r\n" not in part:
            continue
        head, data = part.split(b"\r\n\r\n", 1)
        data = data.rstrip(b"\r\n-")
        name_m = re.search(rb'name="([^"]+)"', head)
        if not name_m:
            continue
        name = name_m.group(1).decode()
        file_m = re.search(rb'filename="([^"]*)"', head)
        if file_m and file_m.group(1):
            files[name] = (file_m.group(1).decode(errors="replace"), data)
        else:
            fields[name] = data.decode(errors="replace")
    return fields, files


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # quiet; never log bodies/keys
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            f = ROOT / "index.html"
            if f.exists():
                body = f.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_json({"error": "index.html missing"}, 404)
            return
        if path == "/api/health":
            return self.send_json(health())
        m = re.fullmatch(r"/api/jobs/([a-f0-9]+)", path)
        if m:
            job = JOBS.get(m.group(1))
            if not job:
                return self.send_json({"error": "job not found"}, 404)
            return self.send_json({k: v for k, v in job.items()
                                   if k != "ai"})
        m = re.fullmatch(r"/api/jobs/([a-f0-9]+)/clips/([^/]+)", path)
        if m:
            return self.serve_file(DATA / m.group(1) / "clips" /
                                   Path(urllib.parse.unquote(m.group(2))).name)
        m = re.fullmatch(r"/api/jobs/([a-f0-9]+)/zip", path)
        if m:
            return self.serve_file(DATA / m.group(1) / "clipforge-clips.zip")
        return self.send_json({"error": "not found"}, 404)

    def serve_file(self, f):
        if not f.exists() or not f.is_file():
            return self.send_json({"error": "file not found"}, 404)
        types = {".mp4": "video/mp4", ".jpg": "image/jpeg",
                 ".zip": "application/zip", ".srt": "text/plain",
                 ".txt": "text/plain"}
        body = f.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type",
                         types.get(f.suffix.lower(), "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        if f.suffix.lower() in (".zip", ".srt", ".txt"):
            self.send_header("Content-Disposition",
                             f'attachment; filename="{f.name}"')
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_UPLOAD:
            return self.send_json(
                {"error": f"Upload too large (limit {MAX_UPLOAD//1024//1024} MB)"},
                413)
        body = self.rfile.read(length) if length else b""
        try:
            if path == "/api/jobs":
                return self.create_job(body)
            m = re.fullmatch(r"/api/jobs/([a-f0-9]+)/render", path)
            if m:
                return self.start_render(m.group(1), body)
            return self.send_json({"error": "not found"}, 404)
        except Exception as e:
            return self.send_json({"error": f"{type(e).__name__}: {e}"[:400]},
                                  400)

    def create_job(self, body):
        ctype = self.headers.get("Content-Type", "")
        job = {"id": uuid.uuid4().hex[:12], "status": "queued", "progress": 0,
               "message": "Queued…", "created": int(time.time()),
               "candidates": [], "rendered": []}
        if "multipart/form-data" in ctype:
            fields, files = parse_multipart(body, ctype)
            if "file" not in files:
                return self.send_json({"error": "no file uploaded"}, 400)
            fname, data = files["file"]
            ext = Path(fname).suffix.lower()
            if ext not in (".mp4", ".mov", ".mkv", ".webm", ".m4a",
                           ".mp3", ".wav"):
                return self.send_json({"error": f"unsupported file type {ext}"},
                                      400)
            d = DATA / job["id"]
            d.mkdir(parents=True, exist_ok=True)
            (d / f"source{ext}").write_bytes(data)
            job["source_file"] = f"source{ext}"
            job["options"] = clean_options(
                json.loads(fields.get("options") or "{}"))
            if fields.get("ai"):
                job["ai"] = json.loads(fields["ai"])
        else:
            payload = json.loads(body or b"{}")
            url = (payload.get("url") or "").strip()
            parsed = urllib.parse.urlparse(url)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                return self.send_json(
                    {"error": "Paste a valid http(s) video link, or upload a file."},
                    400)
            job["url"] = url
            job["options"] = clean_options(payload.get("options"))
            if payload.get("ai"):
                job["ai"] = payload["ai"]
        if job["options"]["max_sec"] <= job["options"]["min_sec"]:
            job["options"]["max_sec"] = job["options"]["min_sec"] + 10
        with LOCK:
            JOBS[job["id"]] = job
        save_job(job)
        threading.Thread(target=process_job, args=(job,), daemon=True).start()
        return self.send_json({"id": job["id"]}, 201)

    def start_render(self, job_id, body):
        job = JOBS.get(job_id)
        if not job or job.get("status") not in ("ready", "done"):
            return self.send_json({"error": "job not ready to render"}, 409)
        payload = json.loads(body or b"{}")
        picks = payload.get("picks") or []
        valid = {c["id"] for c in job["candidates"]}
        picks = [p for p in picks if p.get("id") in valid][:12]
        if not picks:
            return self.send_json({"error": "select at least one clip"}, 400)
        style = payload.get("style") if payload.get("style") in (
            "bold", "clean", "minimal") else "bold"
        reframe = payload.get("reframe") if payload.get("reframe") in (
            "blur", "crop") else "blur"
        set_job(job, status="rendering", progress=0, message="Rendering…")
        threading.Thread(target=render_job,
                         args=(job, picks, style, reframe),
                         daemon=True).start()
        return self.send_json({"ok": True})


def load_jobs():
    """Reload persisted jobs so a restart does not lose finished analysis."""
    for f in sorted(DATA.glob("*/job.json")):
        try:
            job = json.loads(f.read_text("utf-8"))
        except Exception:
            continue
        if job.get("status") in ("queued", "downloading", "transcribing",
                                 "rendering"):
            if job.get("candidates"):
                job.update(status="ready", progress=100,
                           message="Recovered after restart. "
                                   "Pick clips and render.")
            else:
                job.update(status="error", progress=100,
                           message="Interrupted by a restart before "
                                   "analysis finished; submit again.")
        JOBS[job["id"]] = job


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    load_jobs()
    h = health()
    print(f"ClipForge by MDTBMW -> http://{HOST}:{PORT}")
    print(f"ffmpeg={h['ffmpeg']} yt-dlp={h['yt_dlp']} "
          f"faster-whisper={h['faster_whisper']} model={WHISPER_MODEL}")
    if not h["ffmpeg"]:
        print("WARNING: ffmpeg not found on PATH; rendering will fail.")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
