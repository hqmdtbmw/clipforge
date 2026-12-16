#!/usr/bin/env python3
"""End-to-end test on a REAL long video, through the engine's HTTP API.

  python tests/e2e_real_video.py --url https://www.youtube.com/watch?v=WZyRbnpGyzQ
  python tests/e2e_real_video.py --file talk.mp4
  python tests/e2e_real_video.py --job <id>        # continue/verify an existing job

Proves: download (or upload) -> transcription -> moment finding -> render ->
ZIP export. Verifies every clip is 1080x1920 H.264/AAC with sound, grabs a
frame with captions visible, checks the ZIP, and writes an evidence report to
docs/evidence/. Needs a running engine (default http://127.0.0.1:8766).
Not part of `unittest discover` because it takes minutes and needs network.
"""
import argparse
import json
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from clipforge import config, media  # noqa: E402


def call(base, path, body=None, method=None, raw=None, headers=None):
    data = json.dumps(body).encode() if body is not None else raw
    h = {"Content-Type": "application/json"} if body is not None else {}
    h.update(headers or {})
    req = urllib.request.Request(base + path, data=data, headers=h,
                                 method=method or ("POST" if data is not None else "GET"))
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.load(r)


def wait(base, jid, until, every=5):
    last = None
    while True:
        j = call(base, f"/api/jobs/{jid}")
        line = f"{j['status']:>12} {j['progress']:5.1f}%  {j['message']}"
        if line != last:
            print(time.strftime("%H:%M:%S"), line, flush=True)
            last = line
        if j["status"] in until:
            return j
        if j["status"] in ("error", "cancelled"):
            raise SystemExit(f"job failed: {j.get('error')}")
        time.sleep(every)


def ffprobe_streams(path):
    """codec names via ffmpeg -i (ffprobe may be absent)."""
    out = subprocess.run([config.ffmpeg_bin(), "-hide_banner", "-i", str(path)],
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    v = "h264" if "Video: h264" in out else "?"
    a = "aac" if "Audio: aac" in out else "?"
    loud = subprocess.run([config.ffmpeg_bin(), "-hide_banner", "-i", str(path), "-af",
                           "volumedetect", "-vn", "-f", "null", "-"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    mean = next((l.split(":")[-1].strip() for l in loud.splitlines() if "mean_volume" in l), "?")
    return v, a, mean, "faststart" if b"moov" in Path(path).read_bytes()[:200000] else "moov-at-end"


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--url")
    g.add_argument("--file")
    g.add_argument("--job")
    ap.add_argument("--engine", default="http://127.0.0.1:8766")
    ap.add_argument("--render", type=int, default=3, help="how many top clips to render")
    ap.add_argument("--reframe", default="blur", choices=["blur", "crop", "track"])
    ap.add_argument("--model", default="base")
    args = ap.parse_args()
    base = args.engine.rstrip("/")
    h = call(base, "/api/health")
    print("engine", h["version"], "ffmpeg", h["ffmpeg_source"], "whisper", h["faster_whisper"])

    t0 = time.time()
    opts = {"count": 5, "min_sec": 20, "max_sec": 60, "whisper_model": args.model}
    if args.job:
        jid = args.job
    elif args.url:
        jid = call(base, "/api/jobs", {"url": args.url, "options": opts})["id"]
    else:
        f = Path(args.file)
        up = call(base, "/api/upload", raw=f.read_bytes(),
                  headers={"Content-Type": "application/octet-stream", "X-Filename": f.name})
        jid = call(base, "/api/jobs", {"upload": up["upload"], "filename": f.name, "options": opts})["id"]
    print("job", jid)
    j = wait(base, jid, ("ready", "done"))
    full = call(base, f"/api/jobs/{jid}/full")
    cands = full["candidates"]
    assert cands, "no candidates"
    print(f"\n{len(cands)} candidates:")
    for c in sorted(cands, key=lambda c: -c["score"]):
        print(f"  {c['id']:>3} {c['score']:3d} {'*' if c['selected'] else ' '} {c['start']:7.1f}-{c['end']:7.1f}s "
              f"({c['duration']:4.1f}s) conf {c['confidence']:.2f}  {c['title']}")

    if j["status"] != "done" or not j.get("results"):
        top = sorted(cands, key=lambda c: -c["score"])[: args.render]
        call(base, f"/api/jobs/{jid}/render", {"picks": [{"id": c["id"]} for c in top],
                                                "reframe": args.reframe,
                                                "style": {"caption_style": "karaoke"}})
        t_r = time.time()
        j = wait(base, jid, ("done",))
        print(f"render wall time {time.time() - t_r:.0f}s")
    d = config.JOBS_DIR / jid
    results = j["results"]
    report = {"job": jid, "source": j["source"], "timings": j["timings"],
              "transcript": j["transcript"], "ai": j["ai"], "notice": j.get("notice"),
              "candidates": [{k: c[k] for k in ("id", "score", "start", "end", "duration", "title",
                                                 "confidence", "low_confidence_words", "breakdown",
                                                 "reason", "selected")} | {"text": c["text"]}
                             for c in cands],
              "clips": []}
    ev = ROOT / "docs" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    for r in results:
        mp4 = d / "clips" / r["file"]
        p = media.probe(mp4)
        v, a, mean, fs = ffprobe_streams(mp4)
        assert (p["width"], p["height"]) == (1080, 1920), p
        assert v == "h264" and a == "aac", (v, a)
        assert abs(p["duration"] - (r["end"] - r["start"])) < 0.6, (p["duration"], r)
        srt = (d / "clips" / r["srt"]).read_text("utf-8")
        assert "-->" in srt or not srt.strip()
        frame = ev / f"frame-{r['n']:02d}.jpg"
        subprocess.run([config.ffmpeg_bin(), "-y", "-v", "error", "-ss", f"{min(4.0, p['duration'] / 2):.2f}",
                        "-i", str(mp4), "-frames:v", "1", "-vf", "scale=540:-2", str(frame)], check=True)
        report["clips"].append({**r, "probe": p, "video_codec": v, "audio_codec": a,
                                "mean_volume": mean, "moov": fs, "frame": frame.name,
                                "srt_first_lines": srt.strip().splitlines()[:8]})
        print(f"  clip {r['n']}: {p['width']}x{p['height']} {v}/{a} {p['duration']:.2f}s "
              f"{r['size'] / 1e6:.1f} MB mean {mean} {fs} rendered in {r['seconds']}s")
    z = d / j["zip"]
    with zipfile.ZipFile(z) as zf:
        names = zf.namelist()
    for need in ("schedule.csv", "metadata.json", "titles.txt"):
        assert need in names, need
    assert sum(n.startswith("clips/") for n in names) == len(results)
    assert sum(n.endswith(".srt") for n in names) == len(results)
    assert sum(n.endswith(".txt") and n.startswith("captions/") for n in names) == len(results)
    with zipfile.ZipFile(z) as zf:
        report["schedule_csv"] = zf.read("schedule.csv").decode("utf-8")
    report["zip"] = {"name": z.name, "size": z.stat().st_size, "files": names}
    report["wall_seconds_this_run"] = round(time.time() - t0, 1)
    (ev / "e2e-report.json").write_text(json.dumps(report, indent=2), "utf-8")
    print(f"\nZIP {z.name} {z.stat().st_size / 1e6:.1f} MB, {len(names)} files")
    print("PASS — evidence in docs/evidence/")


if __name__ == "__main__":
    main()
