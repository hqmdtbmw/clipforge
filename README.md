# ClipForge by MDTBMW

**One long video in. The interesting moments found, cut vertical, captioned
word by word, ready to download.**

Paste a video link (YouTube, Twitch, direct file…) or upload a file.
ClipForge downloads it, transcribes it locally with word-level timestamps,
scores the strongest short moments, lets you edit the captions, then renders
1080×1920 clips with burned-in karaoke captions, `.srt` files, thumbnails and
a ZIP with a `schedule.csv` for posting tools.

## Quick start (one command)

Requirements: Python 3.10+ and `ffmpeg`/`ffprobe` on your PATH.

```bash
./start.sh            # creates .venv, installs deps, serves on 127.0.0.1:8766
```

Then open <http://127.0.0.1:8766>. Or manually:

```bash
pip install -r requirements.txt
python3 server.py     # HOST / PORT env to change bind address
```

Docker:

```bash
docker build -t clipforge . && docker run -p 8766:8766 clipforge
```

The interface (`index.html`) is a single static file and can be hosted on
GitHub Pages (workflow included). Pages hosts the **interface only** —
downloading, transcribing and rendering run in your local engine, and the
page lets you connect to it by URL. There is also a paste-a-transcript demo
on the page that scores moments entirely in the browser.

## No AI required — AI optional, tiny token use

- **No key (default):** everything runs locally. faster-whisper transcribes
  with word timestamps; a heuristic scorer ranks moments (hook, coherence,
  emotion, value density, payoff, pace, audio energy); captions are
  generated from the transcript. Nothing is uploaded, nothing costs tokens.
- **With a key:** connect **Gemini, OpenAI, OpenRouter, Groq, or any
  OpenAI-compatible endpoint**. ClipForge makes exactly **one** bounded call:
  the top 12 candidate moments, each truncated to ~500 characters of
  transcript, asking for JSON scores/titles/hooks. That is a few hundred
  input tokens total, and the UI reports the token usage the provider
  returns. If the call fails for any reason, heuristic scores are kept.
  Your key stays in your browser, is sent only for that one call, and is
  never stored or logged by the engine.

## Caption accuracy — honest note

Captions come from local Whisper (`base` model by default; set
`CLIPFORGE_WHISPER_MODEL=small` or `medium` for better accuracy at more
RAM/time, `tiny` for speed). Each candidate shows its average word
confidence, and **every caption is editable in the UI before rendering**.
No tool can honestly promise 100% caption accuracy — check names, numbers
and brands before posting.

## How it works

```
link/upload ─► yt-dlp ─► ffmpeg 16k wav ─► faster-whisper (word timestamps)
  ─► sentence-aligned candidate windows ─► heuristic scoring (+ optional
  one AI re-rank) ─► you pick + edit ─► ffmpeg render 1080×1920
  (blur-pad or center-crop, ASS karaoke captions, loudnorm, faststart)
  ─► MP4 + JPG thumbnail + .srt + ZIP with schedule.csv
```

- Backend: Python **standard library only** (`http.server`), threaded jobs,
  no shell injection (argument lists), http(s) URL validation, upload size
  limit (`CLIPFORGE_MAX_UPLOAD_MB`, default 500), duration limit
  (`CLIPFORGE_MAX_DURATION_SEC`, default 7200).
- Jobs live in `data/jobs/<id>/` (gitignored).
- API: `GET /api/health`, `POST /api/jobs` (JSON `{url, options, ai?}` or
  multipart upload), `GET /api/jobs/<id>`, `POST /api/jobs/<id>/render`,
  `GET /api/jobs/<id>/clips/<file>`, `GET /api/jobs/<id>/zip`.

## Credits — methods that inspired ClipForge

ClipForge is an original implementation; no third-party code is copied.
It combines methods from open-source projects Daniel researched:

| Project | Method borrowed | Licence |
|---|---|---|
| [Claude Shorts](https://github.com/AgriciDaniel/claude-shorts) | AI segment scoring (hook/coherence/emotion/value/payoff), animated captions, boundary snapping | MIT |
| [ClipsAI](https://github.com/ClipsAI/clipsai) | transcript-based clip finding, speaker-aware vertical reframe idea | MIT |
| [OpenMontage](https://github.com/calesthio/OpenMontage) | "clip factory": many ranked shorts from one long source | AGPL-3.0 (method only) |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | video downloading | Unlicense |
| [Whisper](https://github.com/openai/whisper) / [WhisperX](https://github.com/m-bain/whisperX) / [faster-whisper](https://github.com/SYSTRAN/faster-whisper) | word-level transcription | MIT |
| [FFmpeg](https://ffmpeg.org) | cutting, reframing, caption burn-in, loudnorm | LGPL/GPL |
| Herk Edit Kit (method) | pause/mistake cleanup, caption polish | — |
| [Postiz](https://github.com/gitroomhq/postiz-app) | scheduling/posting — ClipForge only exports a `schedule.csv` for it; Postiz code is **never bundled** | AGPL-3.0 |

Only clip material you own or have permission to use.

## Roadmap

- Speaker-aware crop tracking (face detection) for multi-person videos
- Silence/pause tightening inside clips
- B-roll and hook-title overlays
- Batch mode: many links, one queue
- Direct Postiz API hand-off (separate service, your approval per clip)

## Licence

MIT © Daniel Innocent / MDTBMW. See [LICENSE](LICENSE).
