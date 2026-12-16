# End-to-end evidence

A real run of the full pipeline through the engine's HTTP API, using `tests/e2e_real_video.py`. All numbers come from `docs/evidence/e2e-report.json`, which the script writes.

## Setup

| | |
|---|---|
| Source | [President Kennedy's Speech at Rice University](https://www.youtube.com/watch?v=WZyRbnpGyzQ) (NASA Video, public domain), 18:15, 1280×720 with pillarbox bars |
| Machine | Windows 11 laptop, Intel i5-7300U (2 cores / 4 threads), 16 GB RAM, **CPU only** |
| Settings | Whisper `base`, language auto, 720p download, 5 clips, 20–60 s each, **no AI** |
| Date | 16 December 2026 |

## Timings

| Stage | Time | Notes |
|---|---|---|
| Download (yt-dlp) | 118.7 s | 441 MB, H.264 720p chosen over AV1 |
| Audio extraction | 3.9 s | 16 kHz mono WAV |
| Transcription | 557.9 s | 2,220 words, **≈0.51× real time** on this CPU; language detected `en` (p = 0.98) |
| Moment finding | 250.7 s | mostly scene detection on the full video (since made faster for long sources) |
| Render, 3 clips | 227.4 s | 75 s, 63 s and 85 s for 25–32 s clips, so **≈2.5–3× clip length** with blur fill |

## Candidates (no AI, heuristic scores)

10 non-overlapping candidates; the top 5 scoring at or above the bar of 60 were preselected.

| # | Score | Time | Unsure words | Auto title | Preselected |
|---|---|---|---|---|---|
| c4 | **80** | 08:56–09:21 | 2 | Why 35 Years Ago Fly Atlantic | yes |
| c2 | 72 | 02:18–02:44 | 4 | Know Little First 40 Years Except | yes |
| c10 | 71 | 17:30–18:02 | 4 | Many Years Ago Great British Explorer | yes |
| c5 | 64 | 09:58–10:29 | 4 | Last 24 Hours Seen Facilities Now | yes |
| c7 | 64 | 14:17–14:46 | 2 | Sure All Costs All Good Deal | yes |
| c8 | 64 | 15:17–15:55 | 3 | Now Know Benefits Await | |
| c9 | 64 | 16:11–16:45 | 1 | Re Entering Atmosphere Speeds 25 000 | |
| c1 | 62 | 00:59–01:21 | 2 | State Noted Strength Stand Need All | |
| c6 | 62 | 10:59–11:44 | 3 | Within Last 19 Months Least 45 | |
| c3 | 61 | 04:31–05:02 | 2 | William Bradford Speaking 1630 Founding Plymouth | |

The top pick is the most quoted part of the speech ("But why, some say, the moon? … Why, 35 years ago, fly the Atlantic? Why does Rice play Texas?"), which is a good sign for the heuristics. The **no-AI titles are keyword strings**, not headlines; edit them, or use *AI Rerank*, which writes real titles.

## Rendered clips

| Clip | Resolution | Codecs | Length | Size | Loudness | Container |
|---|---|---|---|---|---|---|
| 01 · c4 | 1080×1920 | H.264 / AAC | 25.27 s | 12.6 MB | mean −18.9 dB | faststart |
| 02 · c2 | 1080×1920 | H.264 / AAC | 25.45 s | 13.5 MB | mean −19.3 dB | faststart |
| 03 · c10 | 1080×1920 | H.264 / AAC | 31.92 s | 15.4 MB | mean −19.4 dB | faststart |

ZIP: 41.6 MB, 16 files (3 clips, 3 thumbnails, 3 `.srt`, 3 `.txt`, `schedule.csv`, `metadata.json`, `titles.txt`, `README.txt`).

A frame from clip 01, with the pillarbox bars removed before reframing and the spoken word highlighted:

![Captioned frame from clip 01](evidence/frame-01.jpg)

After the interface rebuild, the same job was rendered again with the new options: 1:1 (1080×1080), *Frosted Pill* captions, watermark, chapter tag, progress line, a manual clip, and the compiled cut (18.0 s, joined without re-encoding):

![1:1 clip with Frosted Pill captions and brand layers](evidence/square-pill-brand.jpg)

## What the captions got wrong

Average word confidence was 0.93. The mistakes were the usual kind for automatic speech recognition:

- **Names:** "President Pitzer" came out as "President **Pizzah**". This is what *find-and-replace* in the Captions tab is for.
- **Homophones:** "use a **cart** with wheels" came out as "a **cot** with wheels".
- **Low-confidence words** (shown amber in the editor) clustered on exactly those spots and on crowd noise between sentences.

ClipForge does not claim error-free captions. Check names and numbers before posting.

## What this run did not cover

- **AI mode** was not exercised with a real key in this run. Unit tests cover prompt building, excerpt size, JSON parsing, key scrubbing and the no-key fallback, but not a live provider response.
- **Speaker tracking** was checked on separate smoke renders. On this crowd-filled archive footage it tends to hold a steady, centred framing rather than follow the speaker precisely.
- **Docker** was not built on this machine (no Docker installed). CI builds and health-checks the image.
