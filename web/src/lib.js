// Pure helpers shared by the ClipForge interface: engine API, time formats,
// caption grouping (mirrors clipforge/captions.py so the preview matches the
// render), the canvas compositor, and the in-browser demo scorer.

export const DEFAULT_ENGINE = 'http://127.0.0.1:8766';

export const ASPECT_RATIOS = [
  { id: '9:16', label: '9:16', desc: 'Portrait', width: 540, height: 960, ratio: 9 / 16 },
  { id: '16:9', label: '16:9', desc: 'Wide', width: 960, height: 540, ratio: 16 / 9 },
  { id: '1:1', label: '1:1', desc: 'Square', width: 720, height: 720, ratio: 1 },
];

export const CAPTION_STYLES = [
  { id: 'bold', name: 'Bold Pop', desc: 'Spoken word on an accent block' },
  { id: 'pill', name: 'Frosted Pill', desc: 'Clean dark subtitle bar' },
  { id: 'cinema', name: 'Cinema Sub', desc: 'Broadcast letterbox sub' },
  { id: 'clean', name: 'Minimal Type', desc: 'Floating crisp typography' },
];
const STYLE_ALIASES = { karaoke: 'bold', block: 'pill', minimal: 'clean' };
export const styleId = (s) => {
  const x = STYLE_ALIASES[s] || s;
  return CAPTION_STYLES.some((c) => c.id === x) ? x : 'bold';
};

export const ACCENT_SWATCHES = ['#FFFFFF', '#FF453A', '#F5C518', '#30D158', '#0A84FF', '#FF6B35', '#D4D4D8'];

export const WATERMARK_CORNERS = [
  { id: 'tl', label: 'Top L' },
  { id: 'tr', label: 'Top R' },
  { id: 'bl', label: 'Bot L' },
  { id: 'br', label: 'Bot R' },
];

export const REFRAMES = [
  { id: 'track', name: 'Speaker Track', desc: 'Follows the face that is talking' },
  { id: 'crop', name: 'Centre Crop', desc: 'Fixed crop, pan per clip' },
  { id: 'blur', name: 'Blur Fill', desc: 'Whole frame, blurred backdrop' },
];

export const LENGTH_PRESETS = [
  { label: '15–30s', min: 15, max: 30 },
  { label: '20–60s', min: 20, max: 60 },
  { label: '30–90s', min: 30, max: 90 },
  { label: '45–120s', min: 45, max: 120 },
];
export const COUNT_PRESETS = [3, 5, 8, 10, 12];

export const PROVIDERS = {
  gemini: { name: 'Gemini', model: 'gemini-2.5-flash', hint: 'AIza… key from aistudio.google.com' },
  openai: { name: 'OpenAI', model: 'gpt-4o-mini', hint: 'sk-… key from platform.openai.com' },
  openrouter: { name: 'OpenRouter', model: 'openai/gpt-4o-mini', hint: 'sk-or-… key from openrouter.ai' },
  groq: { name: 'Groq', model: 'llama-3.3-70b-versatile', hint: 'gsk_… key from console.groq.com' },
  custom: { name: 'Custom', model: '', hint: 'Any OpenAI-compatible /chat/completions endpoint' },
};

export const STAGES = [
  { id: 'download', title: 'Ingesting Source', detail: 'Downloading with yt-dlp, or reading your upload' },
  { id: 'audio', title: 'Extracting Audio', detail: '16 kHz mono track for speech recognition' },
  { id: 'transcribe', title: 'Transcribing Speech', detail: 'faster-whisper, word-level timestamps' },
  { id: 'moments', title: 'Finding Moments', detail: 'Sentence-aligned windows scored 0–100' },
  { id: 'ai', title: 'AI Rerank (optional)', detail: 'One bounded call with the top 12 excerpts' },
];

// --------------------------------------------------------------------------
// formatting
// --------------------------------------------------------------------------
export function formatTime(totalSeconds) {
  const sec = Math.max(0, Math.floor(Number(totalSeconds) || 0));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}
export function formatPrecise(t) {
  const v = Math.max(0, Number(t) || 0);
  const m = Math.floor(v / 60);
  return `${m}:${(v - m * 60).toFixed(2).padStart(5, '0')}`;
}
export function formatFileSize(bytes) {
  if (!bytes || bytes <= 0) return '0 MB';
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(2)} GB`;
  const mb = bytes / (1024 * 1024);
  return mb >= 1 ? `${mb.toFixed(1)} MB` : `${Math.round(bytes / 1024)} KB`;
}
export function timeAgo(ts) {
  const d = Date.now() / 1000 - ts;
  if (d < 60) return 'just now';
  if (d < 3600) return `${Math.floor(d / 60)} min ago`;
  if (d < 86400) return `${Math.floor(d / 3600)} h ago`;
  return `${Math.floor(d / 86400)} d ago`;
}
function srtTime(t, sep = ',') {
  const ms = Math.max(0, Math.round((Number(t) || 0) * 1000));
  const h = Math.floor(ms / 3600000);
  const m = Math.floor((ms % 3600000) / 60000);
  const s = Math.floor((ms % 60000) / 1000);
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}${sep}${String(ms % 1000).padStart(3, '0')}`;
}
export const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

export function parseVideoUrl(url) {
  const clean = (url || '').trim();
  if (!clean) return { platform: null, id: null, thumb: null, url: '' };
  const yt = clean.match(/(?:youtube\.com\/(?:watch\?v=|shorts\/|embed\/|live\/)|youtu\.be\/)([a-zA-Z0-9_-]{11})/);
  if (yt) return { platform: 'YouTube', id: yt[1], thumb: `https://i.ytimg.com/vi/${yt[1]}/hqdefault.jpg`, url: clean };
  const named = [
    [/instagram\.com\//i, 'Instagram'], [/tiktok\.com\//i, 'TikTok'], [/(twitter\.com|x\.com)\//i, 'X'],
    [/vimeo\.com\//i, 'Vimeo'], [/twitch\.tv\//i, 'Twitch'], [/\.(mp4|webm|mov|mkv)(\?.*)?$/i, 'Direct file'],
  ];
  for (const [re, name] of named) if (re.test(clean)) return { platform: name, id: null, thumb: null, url: clean };
  if (/^https?:\/\/\S+\.\S+/i.test(clean)) return { platform: 'Web Video', id: null, thumb: null, url: clean };
  return { platform: null, id: null, thumb: null, url: clean };
}

export function downloadTextFile(content, filename, mime = 'text/plain;charset=utf-8') {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 3000);
}

export const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } },
  del(k) { try { localStorage.removeItem(k); } catch { /* ignore */ } },
};

// --------------------------------------------------------------------------
// engine API
// --------------------------------------------------------------------------
export async function api(base, path, opts = {}) {
  const ctl = new AbortController();
  const tm = setTimeout(() => ctl.abort(), opts.timeout || 20000);
  let r;
  try {
    r = await fetch(base + path, {
      method: opts.method || (opts.body ? 'POST' : 'GET'),
      headers: opts.body ? { 'Content-Type': 'application/json' } : {},
      body: opts.body ? JSON.stringify(opts.body) : undefined,
      signal: ctl.signal,
    });
  } catch (e) {
    const err = new Error(e.name === 'AbortError' ? 'The engine took too long to answer.' : "Can't reach the ClipForge engine.");
    err.offline = true;
    throw err;
  } finally {
    clearTimeout(tm);
  }
  let data = {};
  try { data = await r.json(); } catch { /* empty body */ }
  if (!r.ok) {
    const e = new Error(data.error || `Engine error (HTTP ${r.status})`);
    e.hint = data.hint;
    e.status = r.status;
    throw e;
  }
  return data;
}

export function engineCandidates() {
  const list = [];
  const saved = store.get('cf_engine', null);
  if (saved) list.push(saved);
  if (location.protocol.startsWith('http') && !/github\.io$/.test(location.hostname) && location.port !== '5173') {
    list.push(location.origin);
  }
  list.push(DEFAULT_ENGINE);
  return [...new Set(list)];
}

/** Upload with real byte progress (fetch can't report upload progress). */
export function uploadFile(base, file, onProgress, signalRef) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    if (signalRef) signalRef.current = () => xhr.abort();
    xhr.open('POST', `${base}/api/upload`);
    xhr.setRequestHeader('X-Filename', encodeURIComponent(file.name));
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText); } catch { /* ignore */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else { const e = new Error(data.error || `Upload failed (HTTP ${xhr.status})`); e.hint = data.hint; reject(e); }
    };
    xhr.onerror = () => reject(Object.assign(new Error("Upload failed: can't reach the engine."), { offline: true }));
    xhr.onabort = () => reject(Object.assign(new Error('Upload cancelled.'), { name: 'AbortError' }));
    xhr.send(file);
  });
}

// --------------------------------------------------------------------------
// captions (same grouping rules as the engine's ASS writer)
// --------------------------------------------------------------------------
export const STYLE_DEFAULTS = {
  bold: { group: 3, size: 80, upper: true, chars: 22 },
  pill: { group: 4, size: 64, upper: false, chars: 28 },
  cinema: { group: 7, size: 54, upper: false, chars: 40 },
  clean: { group: 5, size: 62, upper: false, chars: 32 },
};
export const SIZE_MULT = { sm: 0.84, md: 1, lg: 1.18 };
const ENDS = /[.!?,;:]$/;

export function groupWords(words, maxWords, maxChars, gap = 0.6) {
  const groups = [];
  let cur = [];
  words.forEach((w, i) => {
    cur.push(w);
    const len = cur.reduce((a, x) => a + x.w.length + 1, 0);
    const nxt = words[i + 1];
    if (cur.length >= maxWords || len >= maxChars || ENDS.test(w.w) || !nxt || nxt.start - w.end > gap) {
      groups.push(cur);
      cur = [];
    }
  });
  if (cur.length) groups.push(cur);
  return groups;
}

/** Clip-relative, monotonic words for a window (absolute input times). */
export function relativeWords(words, start, end) {
  const out = [];
  let last = 0;
  for (const w of words || []) {
    const txt = String(w.w || '').replace(/[{}\\\n\r]/g, '').trim();
    if (!txt) continue;
    let s = w.start - start;
    let e = w.end - start;
    if (s >= end - start || e <= 0) continue;
    s = Math.max(s, 0, last);
    e = Math.min(Math.max(e, s + 0.06), end - start);
    if (e <= s) continue;
    out.push({ w: txt, start: s, end: e, p: w.p ?? 1 });
    last = s;
  }
  return out;
}

/** Caption groups with display end times, as the engine writes them. */
export function captionGroups(relWords, style) {
  const st = STYLE_DEFAULTS[styleId(style)];
  const groups = groupWords(relWords, st.group, st.chars);
  return groups.map((g, gi) => {
    let end = g[g.length - 1].end + 0.15;
    if (gi + 1 < groups.length) end = Math.max(g[g.length - 1].start + 0.05, Math.min(end, groups[gi + 1][0].start));
    return { words: g, start: g[0].start, end };
  });
}

/** Retime free text over [start, end], weighted by word length. */
export function retimeText(text, start, end) {
  const toks = text.split(/\s+/).filter(Boolean);
  if (!toks.length) return [];
  const weights = toks.map((t) => Math.max(2, t.length));
  const total = weights.reduce((a, b) => a + b, 0);
  let t = start;
  return toks.map((tok, i) => {
    const span = ((end - start) * weights[i]) / total;
    const w = { w: tok, start: +t.toFixed(3), end: +(t + span).toFixed(3), p: 1 };
    t += span;
    return w;
  });
}

export function buildSrt(clips) {
  // clips: [{start,end,words(absolute)}] -> one SRT, clips placed back to back
  const out = [];
  let offset = 0;
  clips.forEach((c) => {
    const rel = relativeWords(c.words, c.start, c.end);
    const groups = groupWords(rel, 7, 42, 0.9);
    groups.forEach((g, gi) => {
      let end = g[g.length - 1].end;
      if (gi + 1 < groups.length) end = Math.max(g[g.length - 1].start + 0.05, Math.min(end, groups[gi + 1][0].start));
      out.push({ s: offset + g[0].start, e: offset + end, text: g.map((w) => w.w).join(' ') });
    });
    offset += c.end - c.start;
  });
  return out;
}
export const srtText = (cues) => cues.map((c, i) => `${i + 1}\n${srtTime(c.s)} --> ${srtTime(c.e)}\n${c.text}\n`).join('\n');
export const vttText = (cues) => `WEBVTT\n\n${cues.map((c) => `${srtTime(c.s, '.')} --> ${srtTime(c.e, '.')}\n${c.text}\n`).join('\n')}`;

// --------------------------------------------------------------------------
// subject tracker for the live preview (the engine does its own, better,
// OpenCV face tracking at render time)
// --------------------------------------------------------------------------
export function detectFrameSubjectX(videoEl, trackerCtx, prevLumaRef, anchorX = 0.5) {
  if (!videoEl || videoEl.readyState < 2 || !videoEl.videoWidth) return anchorX;
  const W = 64;
  const H = 36;
  try {
    trackerCtx.drawImage(videoEl, 0, 0, W, H);
    const { data } = trackerCtx.getImageData(0, 0, W, H);
    const prev = prevLumaRef.current;
    const curr = new Uint8Array(W * H);
    let wx = 0;
    let tw = 0;
    for (let y = 2; y < Math.floor(H * 0.78); y++) {
      for (let x = 2; x < W - 2; x++) {
        const idx = y * W + x;
        const p = idx * 4;
        const r = data[p];
        const g = data[p + 1];
        const b = data[p + 2];
        const luma = (r * 77 + g * 150 + b * 29) >> 8;
        curr[idx] = luma;
        const cb = 128 - 0.168736 * r - 0.331264 * g + 0.5 * b;
        const cr = 128 + 0.5 * r - 0.418688 * g - 0.081312 * b;
        const skin = cb >= 77 && cb <= 127 && cr >= 133 && cr <= 175 && luma > 35;
        const motion = prev ? Math.abs(luma - prev[idx]) : 0;
        const m = motion > 14 ? Math.min(40, motion) / 14 : 0;
        const w = (skin ? 2.8 : 0) + m * 1.4;
        if (w > 0) { wx += (x / W) * w; tw += w; }
      }
    }
    prevLumaRef.current = curr;
    if (tw > 18) return clamp((wx / tw) * 0.78 + anchorX * 0.22, 0.08, 0.92);
    return anchorX;
  } catch {
    return anchorX; // cross-origin frame: keep the anchor
  }
}

// --------------------------------------------------------------------------
// canvas compositor: draws what the engine will render (crop / track / blur,
// caption style, watermark, chapter tag, progress line)
// --------------------------------------------------------------------------
function contrastText(hex) {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex || '');
  if (!m) return '#FFFFFF';
  const n = parseInt(m[1], 16);
  const lum = 0.299 * (n >> 16) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255);
  return lum > 150 ? '#111212' : '#FFFFFF';
}

export function drawFrame({
  ctx, width, height, videoEl, bars, reframe = 'blur', focusX = 0.5, showFocusGuide = false,
  clip, clipIndex = 0, totalClips = 1, localTime = 0, words = [], brand, captionConfig, videoTitle,
}) {
  const W = width;
  const H = height;
  const k = Math.min(W, H) / 1080;
  ctx.save();
  ctx.fillStyle = '#000';
  ctx.fillRect(0, 0, W, H);

  const ready = videoEl && videoEl.readyState >= 2 && videoEl.videoWidth > 0;
  if (ready) {
    let [sx, sy, sw, sh] = [0, 0, videoEl.videoWidth, videoEl.videoHeight];
    if (bars && bars.length === 4) [sw, sh, sx, sy] = bars;
    const srcRatio = sw / sh;
    const target = W / H;
    const cover = Math.max(W / sw, H / sh);
    const dw = sw * cover;
    const dh = sh * cover;
    if (reframe === 'blur' && srcRatio > target + 0.03) {
      ctx.filter = 'blur(14px) brightness(0.78) saturate(0.8)';
      ctx.drawImage(videoEl, sx, sy, sw, sh, (W - dw) / 2, (H - dh) / 2, dw, dh);
      ctx.filter = 'none';
      const fit = Math.min(W / sw, H / sh);
      ctx.drawImage(videoEl, sx, sy, sw, sh, (W - sw * fit) / 2, (H - sh * fit) / 2, sw * fit, sh * fit);
    } else {
      const over = Math.max(0, dw - W);
      const f = clamp(Number(focusX) || 0.5, 0, 1);
      const offset = reframe === 'track' ? clamp(f * dw - W / 2, 0, over) : over * f;
      ctx.drawImage(videoEl, sx, sy, sw, sh, -offset, (H - dh) / 2, dw, dh);
    }
  } else {
    // no video yet (demo, or still loading): studio monitor
    ctx.fillStyle = '#0B0B0D';
    ctx.fillRect(0, 0, W, H);
    ctx.strokeStyle = 'rgba(255,255,255,0.035)';
    ctx.lineWidth = 1;
    const step = Math.round(Math.min(W, H) / 10);
    for (let x = step; x < W; x += step) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke(); }
    for (let y = step; y < H; y += step) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); }
    const t = localTime + clipIndex * 3.1;
    const bars2 = 44;
    const meterW = Math.min(W * 0.64, 540);
    const startX = (W - meterW) / 2;
    const cy = H * 0.44;
    const gap = meterW / bars2;
    const bw = Math.max(3, gap * 0.44);
    for (let i = 0; i < bars2; i++) {
      const env = Math.sin((i / (bars2 - 1)) * Math.PI);
      const level = (0.16 + 0.48 * Math.abs(Math.sin(t * 4.4 + i * 0.44)) + 0.32 * Math.abs(Math.cos(t * 2.2 - i * 0.27))) * env;
      const bh = Math.max(6, level * Math.min(W, H) * 0.16);
      ctx.fillStyle = i % 8 === 0 ? brand.color : 'rgba(255,255,255,0.38)';
      ctx.fillRect(startX + i * gap, cy - bh / 2, bw, bh);
    }
    ctx.fillStyle = 'rgba(255,255,255,0.5)';
    ctx.font = `600 ${Math.round(Math.min(W, H) * 0.022)}px ui-monospace, Menlo, monospace`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(`${(videoTitle || 'STUDIO MONITOR').toUpperCase().slice(0, 34)}  ·  TC ${formatTime((clip?.startSec || 0) + localTime)}`, W / 2, cy - Math.min(W, H) * 0.13);
  }

  if (showFocusGuide) {
    const boxW = Math.round(W * 0.44);
    const boxH = Math.round(H * 0.28);
    const bx = (W - boxW) / 2;
    const by = H * 0.22;
    const c = 18;
    ctx.strokeStyle = 'rgba(48, 209, 88, 0.85)';
    ctx.lineWidth = 2.5;
    [[bx, by, 1, 1], [bx + boxW, by, -1, 1], [bx, by + boxH, 1, -1], [bx + boxW, by + boxH, -1, -1]].forEach(([cx, cy, dx, dy]) => {
      ctx.beginPath(); ctx.moveTo(cx, cy + dy * c); ctx.lineTo(cx, cy); ctx.lineTo(cx + dx * c, cy); ctx.stroke();
    });
  }

  const dur = clip ? Math.max(0.1, clip.endSec - clip.startSec) : 1;
  const font = 'Inter, Arial, Helvetica, sans-serif';
  const boxed = (text, size, corner) => {
    ctx.font = `700 ${size}px ${font}`;
    const pad = 14 * k;
    const m = 48 * k;
    const tw = ctx.measureText(text).width;
    const bw = tw + pad * 2;
    const bh = size * 1.2 + pad * 2;
    const x = corner.endsWith('l') ? m : W - m - bw;
    const y = corner.startsWith('t') ? m : H - m - bh - Math.max(4, H * 0.008);
    ctx.fillStyle = 'rgba(10,10,12,0.8)';
    ctx.fillRect(x, y, bw, bh);
    ctx.fillStyle = '#FFFFFF';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(text, x + pad, y + bh / 2 + 1);
  };
  if (brand.showChapterTag && clip) {
    boxed(`${String(clipIndex + 1).padStart(2, '0')}/${String(totalClips).padStart(2, '0')}  ${clip.title}`.slice(0, 44), Math.max(12, 28 * k), brand.watermarkPos === 'tl' ? 'tr' : 'tl');
  }
  if (brand.showWatermark && brand.name) boxed(brand.name.slice(0, 32), Math.max(14, 34 * k), brand.watermarkPos);

  // captions
  if (captionConfig.enabled && clip && words.length) {
    const style = styleId(captionConfig.style);
    const st = STYLE_DEFAULTS[style];
    const groups = captionGroups(words, style);
    const g = groups.find((x) => localTime >= x.start && localTime < x.end);
    if (g) {
      let active = g.words.findIndex((w, i) => localTime >= w.start && (i + 1 >= g.words.length || localTime < g.words[i + 1].start));
      if (active < 0) active = 0;
      const fs = Math.round(st.size * k * (SIZE_MULT[captionConfig.size] || 1));
      const weight = style === 'cinema' ? 600 : 800;
      ctx.font = `${weight} ${fs}px ${font}`;
      ctx.textBaseline = 'middle';
      ctx.textAlign = 'center';
      const maxW = W - 140 * k;
      const space = ctx.measureText(' ').width;
      const items = g.words.map((w, idx) => {
        const text = st.upper ? w.w.toUpperCase() : w.w;
        return { text, idx, width: ctx.measureText(text).width };
      });
      const lines = [];
      let row = [];
      let rowW = 0;
      items.forEach((it) => {
        if (row.length && rowW + space + it.width > maxW) { lines.push(row); row = [it]; rowW = it.width; }
        else { rowW += (row.length ? space : 0) + it.width; row.push(it); }
      });
      if (row.length) lines.push(row);
      const lineH = fs * 1.25;
      const blockH = lines.length * lineH;
      let top;
      if (captionConfig.position === 'top') top = H * 0.16;
      else if (captionConfig.position === 'center') top = H / 2 - blockH / 2;
      else top = H - H * 0.19 - blockH;
      const widths = lines.map((ln) => ln.reduce((a, w) => a + w.width, 0) + (ln.length - 1) * space);
      if (style === 'pill' || style === 'cinema') {
        const pad = (style === 'pill' ? 22 : 14) * k;
        ctx.fillStyle = style === 'pill' ? 'rgba(12,12,14,0.84)' : 'rgba(0,0,0,0.94)';
        lines.forEach((ln, li) => {
          ctx.fillRect(W / 2 - widths[li] / 2 - pad, top + li * lineH - pad / 2, widths[li] + pad * 2, lineH + pad);
        });
      }
      lines.forEach((ln, li) => {
        let x = W / 2 - widths[li] / 2;
        const y = top + li * lineH + lineH / 2;
        ln.forEach((it) => {
          const isActive = it.idx === active;
          const mid = x + it.width / 2;
          ctx.save();
          if (style === 'bold') {
            ctx.lineJoin = 'round';
            if (isActive) {
              const p = 16 * k;
              ctx.translate(mid, y);
              ctx.scale(1.08, 1.08);
              ctx.fillStyle = brand.color;
              ctx.fillRect(-it.width / 2 - p, -fs * 0.55 - p / 2, it.width + p * 2, fs * 1.1 + p);
              ctx.fillStyle = contrastText(brand.color);
              ctx.fillText(it.text, 0, 2);
            } else {
              ctx.lineWidth = Math.max(3, 14 * k);
              ctx.strokeStyle = '#000';
              ctx.strokeText(it.text, mid, y + 2);
              ctx.fillStyle = '#FFFFFF';
              ctx.fillText(it.text, mid, y + 2);
            }
          } else {
            if (style === 'clean') { ctx.shadowColor = 'rgba(0,0,0,0.9)'; ctx.shadowBlur = 10 * k; ctx.shadowOffsetY = 3 * k; }
            ctx.fillStyle = isActive ? brand.color : '#FFFFFF';
            ctx.fillText(it.text, mid, y + 2);
          }
          ctx.restore();
          x += it.width + space;
        });
      });
    }
  }

  if (brand.showProgressBar && clip) {
    const bh = Math.max(3, Math.round(H * 0.008));
    ctx.fillStyle = 'rgba(255,255,255,0.14)';
    ctx.fillRect(0, H - bh, W, bh);
    ctx.fillStyle = brand.color;
    ctx.fillRect(0, H - bh, W * clamp(localTime / dur, 0, 1), bh);
  }
  ctx.restore();
}

// --------------------------------------------------------------------------
// in-browser demo: a JS port of the engine's heuristic scorer, run on a
// sample transcript. No video, no upload, no network.
// --------------------------------------------------------------------------
export const SAMPLE_TRANSCRIPT = "Why do most people never finish what they start? It's not laziness. Here's the truth nobody tells you: motivation shows up after you start, not before. I failed three times and lost forty thousand dollars before my first business worked. So what changed? I stopped waiting to feel ready. And um, yeah, we were kind of just talking about stuff that day, I guess it was fine. Anyway, then we went home after that and it was okay. Listen, if you remember one thing from this, remember this: small daily action beats big occasional effort, every single time. That's why the people who win aren't the most talented. They're the ones who didn't stop. Imagine where you'd be in a year if you did one hard thing every day. That is the whole secret. It's simple, but it's not easy, and that's exactly why it works.";

const set = (s) => new Set(s.split(' '));
const HOOK = set("why how what never always secret truth mistake stop listen imagine nobody everybody everyone first biggest worst best free money warning wrong real actually crazy insane important problem question here's heres reason lie lied surprised shocked remember story happened tell know only nothing everything must need hate love die dead killed");
const EMO = set('love hate fear afraid scared amazing incredible powerful pain painful joy angry anger beautiful hard believe faith dream proud shame hope strong weak die died death live alive heart soul cry cried laugh laughed happy sad crazy insane wow terrible horrible brilliant perfect never dangerous risk fight war win won lose lost failed fail success free freedom hurt broke broken shocking unbelievable huge massive epic challenge brave great');
const PAY = set("because therefore so remember finally result means promise lesson point answer that's thats why realized learned key truth matters important now today change changed decided won together ever");
const FILL = set('um uh erm hmm uhm mm ah like');
const DANG = set('and but so because or which that then also it this he she they him her them those these there anyway yeah yes no okay ok well right');
const STOP = set("the a an and or but if then else of at by for with about into through after over between out against during without before under around among is are was were be been being have has had do does did will would shall should can could may might must i you he she it we they me him her us them my your his its our their this that these those am as to in on so just not no yes yeah okay ok um uh like really very there here what when where who which s t don didn it's i'm that's");
const toks = (t) => t.toLowerCase().match(/[a-z0-9']+/g) || [];
const ends = (t) => /[.!?]["']?$/.test(t.trim());

function demoScore(words) {
  const text = words.map((w) => w.w).join(' ');
  const tk = toks(text);
  if (!tk.length) return null;
  const dur = Math.max(0.5, words[words.length - 1].end - words[0].start);
  const t0 = words[0].start;
  const first = toks(words.filter((w) => w.start - t0 <= 3.5).map((w) => w.w).join(' '));
  const last = toks(words.slice(-12).map((w) => w.w).join(' '));
  const reasons = [];
  let hook = 28;
  if (text.split(/(?<=[.!?])\s/)[0].slice(0, 160).includes('?')) { hook += 28; reasons.push('Opens with a question.'); }
  if (first.some((t) => /^\d+$/.test(t))) hook += 14;
  hook += Math.min(30, 10 * first.filter((t) => HOOK.has(t)).length);
  if (first[0] && HOOK.has(first[0])) hook += 8;
  if (first[0] && ['you', 'your', 'imagine', 'listen', 'stop', "here's", 'heres'].includes(first[0])) { hook += 10; reasons.push('Speaks straight to the viewer.'); }
  if (first[0] && DANG.has(first[0])) hook -= 12;
  let coh = 68;
  if (first[0] && !DANG.has(first[0])) coh += 14; else reasons.push('Starts mid-thought.');
  if (ends(text)) coh += 10;
  if (tk.length >= 30) coh += 6;
  const emoHits = tk.filter((t) => EMO.has(t)).length;
  let emo = 22 + Math.min(60, (300 * emoHits) / Math.max(25, tk.length));
  if (text.includes('!')) emo += 8;
  const content = tk.filter((t) => !STOP.has(t) && t.length > 2);
  const val = Math.min(85, (content.length / dur) * 38) + Math.min(15, tk.filter((t) => /\d/.test(t)).length * 5);
  let pay = 30 + Math.min(36, 12 * last.filter((t) => PAY.has(t)).length);
  if (ends(text)) { pay += 16; reasons.push('Ends on a complete sentence.'); }
  if (/\b(so|that's why|the point is|the lesson|remember)\b/.test(last.join(' '))) pay += 10;
  const wps = tk.length / dur;
  let pace = Math.max(0, 100 - Math.abs(wps - 2.7) * 40);
  const low = text.toLowerCase();
  const fl = tk.filter((t) => FILL.has(t)).length + ['you know', 'i mean', 'kind of', 'sort of'].reduce((a, p) => a + low.split(p).length - 1, 0);
  pace -= Math.min(40, (160 * fl) / Math.max(20, tk.length));
  if (fl >= 4) reasons.push('Some filler words.');
  const P = (v) => Math.round(clamp(v, 0, 100));
  const parts = { hook: P(hook), coherence: P(coh), emotion: P(emo), value: P(val), payoff: P(pay), pace: P(pace), energy: 50 };
  let tot = parts.hook * 0.24 + parts.coherence * 0.18 + parts.emotion * 0.12 + parts.value * 0.16 + parts.payoff * 0.15 + parts.pace * 0.08 + parts.energy * 0.07;
  tot = clamp((tot - 35) * 1.25 + 35, 0, 100);
  return { score: Math.round(tot), parts, reasons };
}

export function runDemo(text = SAMPLE_TRANSCRIPT, minS = 12, maxS = 40, count = 4) {
  const raw = text.replace(/\s+/g, ' ').trim().split(' ').filter(Boolean);
  const words = raw.map((w, i) => ({ w, start: +(i / 2.6).toFixed(2), end: +(i / 2.6 + 0.34).toFixed(2), p: 1 }));
  const sents = [];
  let cur = [];
  words.forEach((w) => { cur.push(w); if (ends(w.w) || cur.length >= 60) { sents.push(cur); cur = []; } });
  if (cur.length) sents.push(cur);
  const wins = [];
  for (let i = 0; i < sents.length; i++) {
    let c = [];
    for (let j = i; j < sents.length; j++) {
      c = c.concat(sents[j]);
      const d = c[c.length - 1].end - c[0].start;
      if (d > maxS) break;
      if (d >= minS) wins.push(c);
    }
  }
  const scored = wins.map((w) => ({ w, ...demoScore(w) })).filter((x) => x.score != null).sort((a, b) => b.score - a.score);
  const picked = [];
  for (const c of scored) {
    const s = c.w[0].start;
    const e = c.w[c.w.length - 1].end;
    if (picked.some((p) => s < p.e + 1 && p.s < e + 1)) continue;
    picked.push({ ...c, s, e });
    if (picked.length >= count) break;
  }
  picked.sort((a, b) => a.s - b.s);
  return { words, picked };
}
