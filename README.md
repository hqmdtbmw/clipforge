# ClipForge

**One long video in. The moments worth posting found, cut to 9:16, captioned word by word, ready to download.**

Paste a link (YouTube, Twitch, Vimeo, direct MP4 — anything [yt-dlp](https://github.com/yt-dlp/yt-dlp) supports) or upload a file. ClipForge downloads it, transcribes it **on your machine** with word-level timestamps, scores the strongest moments, lets you review and edit everything, then renders 1080×1920 clips (or 1:1 / 16:9) with burned-in word-by-word captions and optional brand layers, `.srt`/`.txt` captions, thumbnails and a posting `schedule.csv`.

- **Works with no AI and no cost.** Local Whisper + heuristics. Nothing leaves your machine except the video download itself.
- **Smarter with a key, cheaply.** Gemini, OpenAI, OpenRouter, Groq or any OpenAI-compatible endpoint: exactly **one** bounded call per job.
- **Honest.** Real progress percentages, a confidence score on every caption, every caption editable, clear errors that say what to do next.

Interface: <https://hqmdtbmw.github.io/clipforge/> (connects to your engine) · Engine: this repo.

---

## Quick start

You need **Python 3.10+**. FFmpeg is optional (a static build is installed automatically via `imageio-ffmpeg` if you don't have one). For YouTube, also install **Node.js** or **Deno** (yt-dlp needs a JavaScript runtime for YouTube now).

```bash
git clone https://github.com/hqmdtbmw/clipforge && cd clipforge
./start.sh          # macOS / Linux
start.bat           # Windows
```

That creates `.venv`, installs everything, and serves the app at **<http://127.0.0.1:8766>**. Open it, paste a link, press *Find the best moments*.

Docker (CPU only):

```bash
docker build -t clipforge .
docker run --rm -p 127.0.0.1:8766:8766 -v clipforge-data:/app/data clipforge
```

The first job downloads the Whisper model once (`base` ≈ 150 MB).

### Using the hosted interface

<https://hqmdtbmw.github.io/clipforge/> is the same interface served from GitHub Pages. It looks for an engine at `http://127.0.0.1:8766` (change it on the Connect screen). Recent Chrome and Edge versions ask before a public site may talk to `localhost` (*Local Network Access*); choose **Allow**, or simply use <http://127.0.0.1:8766>, which serves the same interface with no cross-site step. If none answers it shows a Connect screen with the start command, plus an in-browser demo of the moment finder you can try on any pasted transcript.

**Why the public site can't clip by itself:** downloading, transcribing and rendering need a real server with CPU time per user (about real-time transcription and 1–3× clip length per render on a laptop CPU), large disk, and an IP that video sites don't block. GitHub Pages only serves static files. Hosting a shared engine would mean paying for compute per user, handling abuse and copyright requests, and fighting YouTube's bot checks on datacenter IPs. What it would take: a VPS or container host (Fly.io, Railway, a €5–20/month VM) running the Docker image behind HTTPS, with authentication, a job quota per user, and `CLIPFORGE_ALLOWED_ORIGINS` set to the Pages domain. Until then the engine runs on your machine, free.

---

## Screens

The interface is a React + Tailwind app built on the ClipForge Workspace design (`web/`), compiled to one self-contained `index.html` that both the engine and GitHub Pages serve.

| Screen | What you do |
|---|---|
| **Home** | Paste a link or drop a file; pick clip length, number of clips, aspect (9:16 / 16:9 / 1:1) and speaker auto-focus. *Live Demo* opens the studio on a sample transcript, in the browser. |
| **Processing** | One card per engine stage (download or upload, audio, transcription, moments, AI) with the engine's real percentages, stage timings and labels (MB downloaded, words found). Cancel any time; close the tab and the job keeps running. Errors show the plain-language reason, a hint, and Retry. |
| **Studio · Moments** | Every candidate: score 0–100, 7-part breakdown (hook, coherence, emotion, value, payoff, pace, energy), why it was picked, times, transcript excerpt, recognition confidence and unsure-word count. Edit title, description, hashtags; trim start/end; select, reorder; add a manual clip; *AI Rerank* (one call). The monitor plays the real source segment with the reframe and captions drawn as they will render. |
| **Studio · Captions** | Line-by-line editor synced to the playhead: edit text, click a word to set its start/end (±50 ms), amber = words Whisper was unsure about, add/delete lines, find-and-replace misheard names across all clips, export SRT. |
| **Studio · Brand & Style** | Caption style (Bold Pop / Frosted Pill / Cinema Sub / Minimal Type), position, size, highlight colour; reframe (speaker track / centre crop with per-clip pan / blur fill); watermark handle and corner, chapter tag, progress line. Everything is burned into the MP4 exactly as previewed. |
| **Render & Export** | Pre-render preview, per-clip render progress, cancel, results gallery (play, MP4/SRT/TXT per clip), ZIP of everything, optional compiled cut of all clips, combined SRT/VTT, posting schedule with CSV copy/download. |
| **Library** | Every job on the engine with status, live progress, moments and rendered counts; open or delete (with confirmation). |
| **Settings** | Engine address and health (FFmpeg, yt-dlp, Whisper, JS runtime, face tracking, disk), engine defaults (speech model, language, quality, encoder speed, reframe, caption style, posting schedule, scene detection), AI provider and token counter. |
| **Connect** | Shown when no engine answers: start commands, address field and retry, why there is no public engine, and the in-browser demo. |
| **AI modal** | Gemini / OpenAI / OpenRouter / Groq / custom OpenAI-compatible; model, key, remember-or-forget, *Test & Connect*, calls and tokens used. |

Rebuilding the interface: `cd web && npm install && npm run build` (writes `../index.html`). `npm run dev` serves it with hot reload on port 5173 and talks to the engine on 8766.

---

## How it works

```
link ─► yt-dlp (≤720p H.264 preferred, playlists off) ┐
file ─► streamed upload (size + disk checks) ─────────┴► source.mp4
  ─► ffmpeg: 16 kHz mono wav                       (progress %)
  ─► faster-whisper (CPU int8, VAD, word timestamps) (progress = audio minutes done)
  ─► signals: loudness per 0.5 s, scene cuts, black-bar detection
  ─► sentence-aligned windows (min–max length) ─► heuristic score 0–100 + breakdown
  ─► 8–12 non-overlapping candidates; top N ≥ 60 preselected
  ─► [optional] ONE AI call: re-rank, retitle, one-line why, description, hashtags
  ─► you review / trim / edit captions
  ─► ffmpeg render: reframe ─► ASS captions + brand layers ─► fades ─► loudnorm −14 LUFS
     ─► 1080×1920 (or 1080×1080 / 1920×1080) H.264 + AAC, +faststart, thumbnail
  ─► [optional] compiled cut: all clips joined without re-encoding
  ─► ZIP: clips/, captions/*.srt + *.txt, thumbnails/, titles.txt, metadata.json, schedule.csv
```

### Moment scoring (no AI)

Method after [Claude Shorts](https://github.com/AgriciDaniel/claude-shorts), re-implemented as plain software. Each window is built from whole sentences (so cuts land on sentence and word boundaries, with a small breathing gap that never swallows a neighbouring word) and scored on:

| Part | Signals |
|---|---|
| **Hook** (24%) | question in the first sentence, numbers and hook words in the first ~3 s, talking straight to the viewer; penalty for opening mid-thought ("and…", "so…", "he…") |
| **Coherence** (18%) | standalone sense: no dangling opener, ends on a full sentence, recognition confidence |
| **Value** (16%) | content-word density, concrete numbers |
| **Payoff** (15%) | lands on a conclusion ("so…", "that's why…", "remember…"), complete final sentence |
| **Emotion** (12%) | emotional vocabulary, exclamations |
| **Pace** (8%) | words/second near 2.7, filler words ("um", "you know"), long silences |
| **Energy** (7%) | vocal loudness and dynamics, plus scene-cut rate as a secondary visual signal |

Anything under **60** is shown but not preselected. Footage with little or no speech falls back to loudness + scene-change moments with a clear notice (captions can be typed in).

### AI mode and token use

With a key, ClipForge sends **one** request per job (or per click of *Re-rank with AI*): the top 12 candidates, each reduced to its first ~22 and last ~10 words, plus a ~70-word instruction. That is typically **400–700 input tokens** and ≤ 900 output tokens. The model returns a score, a title, a one-line reason, a short description and hashtags per clip; ClipForge blends the AI score 70/30 with the heuristic score so the ranking stays grounded. Token counts reported by the provider are shown on the Moments screen. If the call fails for any reason (bad key, quota, timeout, malformed answer) the heuristic ranking is kept and the reason is shown. Gemini 2.5 Flash is called with thinking disabled so no hidden reasoning tokens are billed.

**Keys:** stored only in your browser (session-only unless you tick *Remember*), sent with the single request that needs them, held in engine memory for that call and then cleared. They are never written to disk, never logged, and scrubbed from any error message.

### Captions — honest accuracy

Captions come from automatic speech recognition. **No speech system is 100% accurate**, and ClipForge never claims to be. What it does instead:

- shows the average word confidence for every clip, and underlines each word Whisper was unsure about;
- makes every word editable (text and timing) before rendering, with find-and-replace for names;
- lets you trade speed for accuracy: `tiny` → `base` (default) → `small` → `medium` → `large-v3`. Bigger models fix more mistakes and are much slower on CPU;
- with AI connected, titles and descriptions are rewritten, but the burned-in captions are always your (editable) transcript — the AI never invents captions.

Measured on a real 18-minute speech (see [docs/EVIDENCE.md](docs/EVIDENCE.md)): average word confidence 0.93, and the errors were exactly the usual kind—a surname ("Pitzer" → "Pizzah") and a homophone ("cart" → "cot").

Optional **WhisperX** forced alignment (`pip install whisperx`, then set `"aligner": "whisperx"` in `data/settings.json`) can tighten word timings. It pulls in PyTorch (~2 GB) and is **experimental: not verified in this repo's tests.**

### Reframing

- **Blur fill**: the whole frame centred over a blurred, darkened fill. Nobody gets cut off.
- **Centre crop**: fills the frame; the pan slider moves the crop left or right per clip.
- **Speaker track**: OpenCV face detection ~3×/s; with several faces, the one whose mouth region moves most is treated as the speaker. A dead-zone "camera operator" only moves when the subject leaves the middle, with short eased pans. Method inspired by ClipsAI's speaker-following reframe; original code. Falls back to centre crop when no face is found.
- Letterbox/pillarbox black bars are detected (`cropdetect`) and removed before any reframe.

### Reliability

- Every job's state lives in `data/jobs/<id>/job.json`, written atomically. Each stage caches its output (`source.*`, `audio.wav`, `transcript.json`, `scenes.json`, `clips/`).
- On start-up, interrupted jobs are re-queued and resume from the last finished stage; an interrupted render keeps finished clips and continues with the rest. Nothing is orphaned.
- One analysis and one render run at a time (RAM-friendly on a laptop); others queue.
- Errors are translated into plain language with a next step: private / age-restricted / members-only / removed / geo-blocked / live videos, bot checks, unsupported links, playlists, no speech, too long, disk full, FFmpeg missing, API key rejected, quota reached.

### Security

- Binds to `127.0.0.1` by default; the `Host` header is checked to stop DNS-rebinding attacks.
- CORS is allowed only for the engine itself, localhost, and `CLIPFORGE_ALLOWED_ORIGINS` (default: the GitHub Pages interface). Private-network preflight is answered for that origin only.
- Uploads are streamed to disk with a size cap (`CLIPFORGE_MAX_UPLOAD_MB`, default 4096) and a free-space check; file types are allow-listed.
- No path traversal: job ids are validated hex, served file names are regex-checked basenames, links to private network addresses are refused.
- Subprocesses are argument lists (no shell). Request lines and bodies are never logged.

### Configuration (environment)

| Variable | Default | |
|---|---|---|
| `HOST` / `PORT` | `127.0.0.1` / `8766` | bind address |
| `CLIPFORGE_DATA` | `./data` | jobs, uploads, settings |
| `CLIPFORGE_ALLOWED_ORIGINS` | `https://hqmdtbmw.github.io` | comma-separated extra browser origins |
| `CLIPFORGE_MAX_UPLOAD_MB` | `4096` | upload cap |
| `CLIPFORGE_MAX_DURATION_SEC` | `14400` | longest source accepted |
| `CLIPFORGE_WHISPER_MODEL` | `base` | default model (also in Settings) |
| `CLIPFORGE_FFMPEG` | auto | path to a specific ffmpeg |
| `CLIPFORGE_FONT` | Arial / Helvetica Neue / DejaVu Sans | caption font |

### API

`GET /api/health` · `GET|POST /api/settings` · `GET /api/jobs` · `POST /api/upload` (raw body, `X-Filename`) · `POST /api/jobs` (`{url | upload, options, ai?}`) · `GET /api/jobs/<id>` (`/full`, `/transcript`, `/source` with Range, `/files/<name>`, `/zip`) · `POST /api/jobs/<id>/render|cancel|retry|ai` · `DELETE /api/jobs/<id>` · `POST /api/ai/test`.

---

## Tests and evidence

```bash
python -m unittest discover -v tests                       # 40 unit tests: scoring, captions, reframe, safety
python tests/e2e_real_video.py --url <long video link>     # full pipeline through the HTTP API
```

The end-to-end script downloads (or uploads) a real video, waits for transcription and moment finding, renders the top clips, verifies every clip is 1080×1920 H.264/AAC with sound and the right length, checks the ZIP, grabs a captioned frame per clip and writes `docs/evidence/e2e-report.json`. See **[docs/EVIDENCE.md](docs/EVIDENCE.md)** for the latest real run.

CI (`.github/workflows/ci.yml`) runs the unit tests, rebuilds the interface from `web/` and checks it is one self-contained page, and builds and health-checks the Docker image.

---

## Credits and licences

ClipForge's own code is MIT-licensed and original. It **depends on** some projects and **learned methods from** others:

| Project | Role in ClipForge | Licence | How it's used |
|---|---|---|---|
| [Claude Shorts](https://github.com/AgriciDaniel/claude-shorts) | the core method: word-level transcript → scored candidates (hook, standalone sense, emotion, value, payoff), drop under 60, snap to boundaries, karaoke captions | MIT | method re-implemented; no code copied |
| [OpenMontage](https://github.com/calesthio/OpenMontage) | the "clip factory" idea: many ranked shorts from one long source, staged pipeline with job handling | AGPL-3.0 | **studied only; no code in ClipForge.** Never vendor it into the core |
| [ClipsAI](https://github.com/ClipsAI/clipsai) | transcript-based clip finding, speaker-following 16:9 → 9:16 reframe | MIT | method re-implemented; no code copied |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | downloading | Unlicense | dependency |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) | local transcription, word timestamps, CPU int8 | MIT | dependency |
| [OpenAI Whisper](https://github.com/openai/whisper) | the model family | MIT | models via faster-whisper |
| [WhisperX](https://github.com/m-bain/whisperX) | forced alignment | BSD-2-Clause | optional, experimental adapter |
| [Postiz](https://github.com/gitroomhq/postiz-app) | scheduling / posting | AGPL-3.0 | **not bundled.** ClipForge exports a Postiz-style `schedule.csv`; see below |
| [FFmpeg](https://ffmpeg.org) | decoding, reframing, captions (libass), loudness, encoding | LGPL/GPL | external binary (system or `imageio-ffmpeg`) |
| [OpenCV](https://opencv.org) | face detection for speaker tracking | Apache-2.0 | dependency |
| [React](https://react.dev), [Vite](https://vitejs.dev), [Tailwind CSS](https://tailwindcss.com) | interface framework and build | MIT | dependencies, bundled into `index.html` |
| [Lucide](https://lucide.dev) | interface icons | ISC | dependency, bundled into `index.html` |

**Postiz integration point.** Because Postiz is AGPL, ClipForge never includes its code. The ZIP's `schedule.csv` (`post_at, platforms, file, title, description, hashtags, score, duration_sec`) and `metadata.json` are designed to be imported by a self-hosted Postiz or any scheduler. A direct push to a user's own Postiz instance via its public API is on the roadmap as a separate, opt-in service that runs only with your approval per clip.

Only clip material you own or have permission to use.

## Roadmap

- Push to your own Postiz instance (separate opt-in service, approval per clip)
- Diarisation-aware speaker tracking (WhisperX speakers ↔ faces) for multi-person podcasts
- Pause/filler tightening inside clips; hook-title overlay; B-roll
- Batch mode: many links in one queue
- Optional GPU path (CUDA / Apple Metal) for faster transcription and rendering
- Hosted engine with accounts and quotas, if there's demand

## Licence

MIT © Daniel Innocent / MDTBMW. See [LICENSE](LICENSE).
