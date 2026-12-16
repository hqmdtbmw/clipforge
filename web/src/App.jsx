import React, { useState, useEffect, useRef, useMemo, useCallback } from 'react';
import {
  Play, Pause, SkipBack, SkipForward, Scissors, Download, Upload, Link2, Check, ChevronUp, ChevronDown,
  Volume2, VolumeX, Film, X, Plus, Trash2, Key, FileText, ArrowLeft, Sliders, Loader2, AlertCircle,
  CheckCircle2, RefreshCw, Copy, RotateCcw, Square, Focus, Video, Type, Eye, Library, Settings,
  Server, Sparkles, Search, Package, CalendarClock, Terminal, Archive,
} from 'lucide-react';
import {
  ASPECT_RATIOS, CAPTION_STYLES, ACCENT_SWATCHES, WATERMARK_CORNERS, REFRAMES, LENGTH_PRESETS,
  COUNT_PRESETS, PROVIDERS, STAGES, DEFAULT_ENGINE, formatTime, formatPrecise, formatFileSize, timeAgo,
  clamp, parseVideoUrl, downloadTextFile, store, api, engineCandidates, uploadFile, relativeWords,
  captionGroups, groupWords, retimeText, buildSrt, srtText, vttText, detectFrameSubjectX, drawFrame,
  runDemo, styleId,
} from './lib.js';

/**
 * ClipForge interface. Layout and visual language follow the ClipForge
 * Workspace design; every screen talks to the local ClipForge engine
 * (clipforge/web.py) for download, transcription, scoring and rendering.
 */

const ACTIVE = ['queued', 'downloading', 'extracting', 'transcribing', 'analyzing'];
const BREAKDOWN = ['hook', 'coherence', 'emotion', 'value', 'payoff', 'pace', 'energy'];

// ----------------------------------------------------------------------------
// exact-pixel aspect monitor hook
// ----------------------------------------------------------------------------
function useFittedBox(containerRef, targetRatio, depsKey) {
  const [box, setBox] = useState({ width: 320, height: 568 });
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return undefined;
    const compute = () => {
      const rect = el.getBoundingClientRect();
      const availW = Math.max(120, rect.width - 32);
      const availH = Math.max(120, rect.height - 32);
      let w = availW;
      let h = w / targetRatio;
      if (h > availH) { h = availH; w = h * targetRatio; }
      setBox({ width: Math.floor(w), height: Math.floor(h) });
    };
    compute();
    const ro = new ResizeObserver(compute);
    ro.observe(el);
    return () => ro.disconnect();
  }, [containerRef, targetRatio, depsKey]);
  return box;
}

class ErrorBoundary extends React.Component {
  constructor(props) { super(props); this.state = { error: null }; }
  static getDerivedStateFromError(error) { return { error }; }
  render() {
    if (this.state.error) {
      return (
        <div className="h-screen w-screen bg-[#09090B] text-zinc-100 flex items-center justify-center p-6">
          <div className="max-w-sm w-full rounded-[28px] bg-[#121214] border border-white/10 p-6 text-center space-y-4">
            <AlertCircle className="w-8 h-8 text-red-400 mx-auto" />
            <h2 className="text-base font-bold">Something broke in the interface</h2>
            <p className="text-xs text-zinc-400">{this.state.error.message}. Your jobs are safe on the engine.</p>
            <button onClick={() => this.setState({ error: null })} className="w-full h-11 rounded-2xl bg-white text-black font-bold text-sm">
              Reload Studio
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

const Label = ({ children, right }) => (
  <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
    <span>{children}</span>
    {right}
  </div>
);

function Seg({ options, value, onChange, cols, mono }) {
  return (
    <div className={`grid gap-1 p-1 rounded-xl bg-[#18181C] border border-white/[0.06]`} style={{ gridTemplateColumns: `repeat(${cols || options.length}, minmax(0, 1fr))` }}>
      {options.map((o) => (
        <button
          key={o.id}
          onClick={() => onChange(o.id)}
          className={`py-1.5 rounded-lg text-[11px] font-semibold transition ${mono ? 'font-mono' : ''} ${
            value === o.id ? 'bg-white text-black' : 'text-zinc-400 hover:text-white'
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

// ----------------------------------------------------------------------------
// main workspace
// ----------------------------------------------------------------------------
function ClipForgeWorkspace() {
  // 'home' | 'analyzing' | 'studio' | 'export' | 'library' | 'settings' | 'connect'
  const [flow, setFlow] = useState('home');
  const [studioTab, setStudioTab] = useState('clips');

  // engine
  const [engine, setEngine] = useState({ base: DEFAULT_ENGINE, online: null, health: null });
  const [engineDraft, setEngineDraft] = useState('');
  const engineRef = useRef(engine);
  engineRef.current = engine;

  // AI provider: the key lives only in this browser and is sent per request
  const [ai, setAi] = useState(() => {
    let a = null;
    try { a = JSON.parse(sessionStorage.getItem('cf_ai') || 'null'); } catch { /* ignore */ }
    return a || store.get('cf_ai', null) || { provider: 'gemini', key: '', model: '', base: '', remember: false };
  });
  const [showKeyModal, setShowKeyModal] = useState(false);
  const [keyDraft, setKeyDraft] = useState(ai);
  const [testingKey, setTestingKey] = useState(false);
  const [keyStatus, setKeyStatus] = useState(null);
  const [usage, setUsage] = useState(() => store.get('cf_usage', { calls: 0, tokens: 0 }));

  // home
  const [urlInput, setUrlInput] = useState('');
  const [uploadedFile, setUploadedFile] = useState(null);
  const [isDragging, setIsDragging] = useState(false);
  const [lengthIdx, setLengthIdx] = useState(1);
  const [customMode, setCustomMode] = useState(false);
  const [customLen, setCustomLen] = useState({ min: 20, max: 60 });
  const [clipCount, setClipCount] = useState(5);
  const [aspectId, setAspectId] = useState('9:16');
  const [reframe, setReframe] = useState('track');

  // job + processing
  const [job, setJob] = useState(null);
  const [uploadPct, setUploadPct] = useState(null);
  const [pipelineElapsed, setPipelineElapsed] = useState(0);
  const [localError, setLocalError] = useState(null);
  const uploadAbortRef = useRef(null);
  const [library, setLibrary] = useState(null);
  const [confirmDelete, setConfirmDelete] = useState(null);
  const [settingsDraft, setSettingsDraft] = useState(null);

  // studio
  const [project, setProject] = useState(null); // {jobId, title, demo, bars, duration}
  const [transcript, setTranscript] = useState([]);
  const [clips, setClips] = useState([]);
  const [captionEdits, setCaptionEdits] = useState({});
  const [editingClipId, setEditingClipId] = useState(null);
  const [selectedWord, setSelectedWord] = useState(null); // {lineId, idx}
  const [findText, setFindText] = useState('');
  const [replaceText, setReplaceText] = useState('');
  const [aiBusy, setAiBusy] = useState(false);

  // playback
  const [isPlaying, setIsPlaying] = useState(false);
  const [isMuted, setIsMuted] = useState(false);
  const [activeClipIdx, setActiveClipIdx] = useState(0);
  const [displayTime, setDisplayTime] = useState(0);
  const [liveFocusX, setLiveFocusX] = useState(0.5);
  const [showFocusGuide, setShowFocusGuide] = useState(false);

  const [brand, setBrand] = useState(() => store.get('cf_brand', {
    name: '@yourbrand', color: '#FF453A', watermarkPos: 'tr', showWatermark: false, showChapterTag: false, showProgressBar: true,
  }));
  const [captionConfig, setCaptionConfig] = useState(() => store.get('cf_captions', {
    enabled: true, style: 'bold', position: 'bottom', size: 'md',
  }));
  const [compileCut, setCompileCut] = useState(false);
  const [toast, setToast] = useState(null);

  const stageContainerRef = useRef(null);
  const canvasRef = useRef(null);
  const videoRef = useRef(null);
  const fileInputRef = useRef(null);
  const trackerCanvasRef = useRef(null);
  const prevLumaRef = useRef(null);
  const smoothFocusRef = useRef(0.5);
  const lastTrackTsRef = useRef(0);
  const playheadRef = useRef({ clipIdx: 0, localTime: 0, lastTs: 0, lastUiSync: 0 });
  const liveStateRef = useRef({});

  useEffect(() => store.set('cf_brand', brand), [brand]);
  useEffect(() => store.set('cf_captions', captionConfig), [captionConfig]);

  // derived
  const urlPreview = useMemo(() => parseVideoUrl(urlInput), [urlInput]);
  const aspectSpec = useMemo(() => ASPECT_RATIOS.find((a) => a.id === aspectId) || ASPECT_RATIOS[0], [aspectId]);
  const enabledClips = useMemo(() => clips.filter((c) => c.enabled), [clips]);
  const totalCompiledSec = useMemo(() => enabledClips.reduce((a, c) => a + Math.max(1, c.endSec - c.startSec), 0), [enabledClips]);
  const currentClip = enabledClips[activeClipIdx] || enabledClips[0] || null;
  const currentClipDuration = currentClip ? Math.max(1, currentClip.endSec - currentClip.startSec) : 1;
  const lengthRange = customMode ? customLen : LENGTH_PRESETS[lengthIdx];
  const hasVideo = Boolean(project && !project.demo && project.jobId);
  const sourceUrl = hasVideo ? `${engine.base}/api/jobs/${project.jobId}/source` : null;
  const highlight = brand.color;

  const clipWordsAbs = useCallback((clip) => {
    const ed = captionEdits[clip.id];
    if (ed) return ed.flatMap((l) => l.words);
    return transcript.filter((w) => w.end > clip.startSec && w.start < clip.endSec);
  }, [captionEdits, transcript]);

  const relWordsByClip = useMemo(() => {
    const m = {};
    enabledClips.forEach((c) => { m[c.id] = relativeWords(clipWordsAbs(c), c.startSec, c.endSec); });
    return m;
  }, [enabledClips, clipWordsAbs]);

  const compiledElapsedSec = useMemo(() => {
    let acc = 0;
    for (let i = 0; i < activeClipIdx; i++) if (enabledClips[i]) acc += Math.max(1, enabledClips[i].endSec - enabledClips[i].startSec);
    return acc + displayTime;
  }, [enabledClips, activeClipIdx, displayTime]);

  const monitorBox = useFittedBox(stageContainerRef, aspectSpec.ratio, `${flow}-${aspectId}`);

  liveStateRef.current = {
    isPlaying, isMuted, flow, enabledClips, hasVideo, aspectSpec, reframe, showFocusGuide, brand,
    captionConfig, relWordsByClip, videoTitle: project?.title || '', bars: project?.bars || null,
  };

  const notify = useCallback((text, type = 'ok') => setToast({ text, type, id: Date.now() }), []);
  useEffect(() => {
    if (!toast) return undefined;
    const t = setTimeout(() => setToast(null), 3600);
    return () => clearTimeout(t);
  }, [toast]);

  // --------------------------------------------------------------------------
  // engine connection
  // --------------------------------------------------------------------------
  const connect = useCallback(async (addr) => {
    const list = addr ? [addr.replace(/\/+$/, '')] : engineCandidates();
    for (const base of list) {
      try {
        const health = await api(base, '/api/health', { timeout: 4000 });
        if (addr) store.set('cf_engine', base);
        setEngine({ base, online: true, health });
        setSettingsDraft(health.settings);
        return true;
      } catch { /* try next */ }
    }
    setEngine((e) => ({ ...e, base: list[list.length - 1], online: false, health: null }));
    return false;
  }, []);

  useEffect(() => { connect(); }, [connect]);
  useEffect(() => {
    if (engine.online !== false) return undefined;
    const id = setInterval(() => connect(), 8000);
    return () => clearInterval(id);
  }, [engine.online, connect]);

  const aiPayload = useCallback(() => {
    if (!ai.key) return null;
    const p = PROVIDERS[ai.provider] || PROVIDERS.custom;
    return { provider: ai.provider, api_key: ai.key, model: ai.model || p.model, base_url: ai.base || '' };
  }, [ai]);

  const recordUsage = useCallback((u) => {
    if (!u) return;
    setUsage((prev) => {
      const next = { calls: prev.calls + 1, tokens: prev.tokens + (u.total_tokens || (u.prompt_tokens || 0) + (u.completion_tokens || 0)) };
      store.set('cf_usage', next);
      return next;
    });
  }, []);

  // --------------------------------------------------------------------------
  // job polling
  // --------------------------------------------------------------------------
  const jobId = job?.id;
  const jobStatus = job?.status;
  useEffect(() => {
    if (!jobId || !(ACTIVE.includes(jobStatus) || jobStatus === 'rendering')) return undefined;
    let alive = true;
    const id = setInterval(async () => {
      try {
        const j = await api(engineRef.current.base, `/api/jobs/${jobId}`);
        if (alive) setJob(j);
      } catch (e) {
        if (alive && e.status === 404) setJob(null);
      }
    }, 1000);
    return () => { alive = false; clearInterval(id); };
  }, [jobId, jobStatus]);

  // elapsed clock on the processing card
  useEffect(() => {
    if (flow !== 'analyzing' || !job || !ACTIVE.includes(job.status)) return undefined;
    const id = setInterval(() => setPipelineElapsed(Date.now() / 1000 - job.created), 250);
    return () => clearInterval(id);
  }, [flow, job]);

  // analysis finished -> open the studio
  const openStudio = useCallback(async (j) => {
    const base = engineRef.current.base;
    let words = [];
    try { words = (await api(base, `/api/jobs/${j.id}/transcript`, { timeout: 30000 })).words || []; } catch { /* silent footage */ }
    const cands = j.candidates || [];
    const prev = store.get(`cf_edit_${j.id}`, null);
    let list = cands.map((c) => ({
      id: c.id, title: c.title, score: c.score, heuristic: c.heuristic_score, startSec: c.start, endSec: c.end,
      origStart: c.start, origEnd: c.end, breakdown: c.breakdown || {}, reason: c.reason || '', text: c.text || '',
      confidence: c.confidence, lowConf: c.low_confidence_words || 0, enabled: Boolean(c.selected),
      belowBar: c.below_bar, focusX: 0.5, description: c.description || '', hashtags: c.hashtags || '', manual: false,
    }));
    let edits = {};
    if (prev && Array.isArray(prev.clips)) {
      const byId = Object.fromEntries(list.map((c) => [c.id, c]));
      const restored = prev.clips.map((p) => (byId[p.id] ? { ...byId[p.id], ...p, score: byId[p.id].score, breakdown: byId[p.id].breakdown } : p.manual ? p : null)).filter(Boolean);
      const seen = new Set(restored.map((c) => c.id));
      list = [...restored, ...list.filter((c) => !seen.has(c.id))];
      edits = prev.edits || {};
    } else {
      list.sort((a, b) => Number(b.enabled) - Number(a.enabled) || b.score - a.score);
    }
    setTranscript(words);
    setClips(list);
    setCaptionEdits(edits);
    setProject({ jobId: j.id, title: j.source?.title || j.source?.filename || 'Untitled', demo: false, bars: j.source?.bars || null, duration: j.source?.duration || 0 });
    playheadRef.current = { clipIdx: 0, localTime: 0, lastTs: performance.now(), lastUiSync: 0 };
    setActiveClipIdx(0);
    setDisplayTime(0);
    setEditingClipId(null);
    setStudioTab('clips');
    setIsPlaying(false);
    setFlow(j.status === 'done' || j.status === 'rendering' ? 'export' : 'studio');
    if (j.notice) notify(j.notice);
    else if (j.ai?.note) notify(j.ai.note, j.ai.used ? 'ok' : 'info');
  }, [notify]);

  useEffect(() => {
    if (flow === 'analyzing' && job && job.status === 'ready') {
      if (job.ai?.usage) recordUsage(job.ai.usage);
      api(engine.base, `/api/jobs/${job.id}`).then(openStudio).catch(() => openStudio(job));
    }
  }, [flow, job, engine.base, openStudio, recordUsage]);

  // remember studio edits per job (titles, trims, order, captions)
  useEffect(() => {
    if (!project || project.demo || !clips.length) return undefined;
    const t = setTimeout(() => store.set(`cf_edit_${project.jobId}`, {
      clips: clips.map(({ id, title, startSec, endSec, enabled, focusX, description, hashtags, manual }) => ({ id, title, startSec, endSec, enabled, focusX, description, hashtags, manual })),
      edits: captionEdits,
    }), 400);
    return () => clearTimeout(t);
  }, [project, clips, captionEdits]);

  // --------------------------------------------------------------------------
  // start a job
  // --------------------------------------------------------------------------
  const loadLocalFile = (file) => {
    if (!file) return;
    const okType = file.type.startsWith('video/') || file.type.startsWith('audio/') || /\.(mp4|mov|mkv|webm|m4v|avi|mp3|m4a|wav)$/i.test(file.name);
    if (!okType) { notify('Please choose a video file (MP4, MOV, MKV, WebM)', 'err'); return; }
    setUploadedFile({ file, name: file.name, size: file.size });
    setUrlInput('');
    notify(`Loaded ${file.name}`);
  };

  const runPipeline = async () => {
    const cleanUrl = urlInput.trim();
    if (!cleanUrl && !uploadedFile) { notify('Paste a video link or drop a video file first', 'err'); return; }
    if (!engine.online) { setFlow('connect'); return; }
    setLocalError(null);
    setJob(null);
    setPipelineElapsed(0);
    setFlow('analyzing');
    const options = { count: clipCount, min_sec: lengthRange.min, max_sec: lengthRange.max, reframe };
    try {
      let body;
      if (uploadedFile) {
        setUploadPct(0);
        const up = await uploadFile(engine.base, uploadedFile.file, setUploadPct, uploadAbortRef);
        setUploadPct(null);
        body = { upload: up.upload, filename: uploadedFile.name, options, ai: aiPayload() };
      } else {
        body = { url: cleanUrl, options, ai: aiPayload() };
      }
      const r = await api(engine.base, '/api/jobs', { body });
      setJob(await api(engine.base, `/api/jobs/${r.id}`));
    } catch (e) {
      setUploadPct(null);
      if (e.name === 'AbortError') { setFlow('home'); return; }
      setLocalError({ message: e.message, hint: e.hint });
      if (e.offline) setEngine((x) => ({ ...x, online: false }));
    }
  };

  const handleCancelPipeline = async () => {
    if (uploadAbortRef.current && uploadPct != null) uploadAbortRef.current();
    if (job && ACTIVE.includes(job.status)) {
      try { await api(engine.base, `/api/jobs/${job.id}/cancel`, { body: {} }); } catch { /* engine gone */ }
    }
    setJob(null);
    setLocalError(null);
    setFlow('home');
  };

  const handleRetry = async () => {
    if (!job) { runPipeline(); return; }
    try {
      await api(engine.base, `/api/jobs/${job.id}/retry`, { body: { ai: aiPayload() } });
      setJob(await api(engine.base, `/api/jobs/${job.id}`));
    } catch (e) { notify(e.message, 'err'); }
  };

  const openSample = () => {
    const { words, picked } = runDemo();
    setTranscript(words);
    setCaptionEdits({});
    setClips(picked.map((p, i) => ({
      id: `demo${i}`, title: ['Why People Never Finish', 'Lost Forty Thousand Dollars', 'Small Daily Action Wins', 'The Whole Secret'][i] || `Moment ${i + 1}`,
      score: p.score, heuristic: p.score, startSec: p.s, endSec: p.e, origStart: p.s, origEnd: p.e, breakdown: p.parts,
      reason: p.reasons.join(' '), text: p.w.map((w) => w.w).join(' '), confidence: 1, lowConf: 0, enabled: true,
      focusX: 0.5, description: '', hashtags: '', manual: false,
    })));
    setProject({ jobId: null, title: 'In-browser demo (sample transcript)', demo: true, bars: null, duration: words[words.length - 1].end });
    playheadRef.current = { clipIdx: 0, localTime: 0, lastTs: performance.now(), lastUiSync: 0 };
    setActiveClipIdx(0);
    setDisplayTime(0);
    setStudioTab('clips');
    setFlow('studio');
    setIsPlaying(true);
    notify('Demo: the real scorer on a sample transcript. Connect the engine to clip real videos.');
  };

  const openJobFromLibrary = async (summary) => {
    try {
      const j = await api(engine.base, `/api/jobs/${summary.id}`);
      setJob(j);
      if (ACTIVE.includes(j.status) || ((j.status === 'error' || j.status === 'cancelled') && !(j.candidates || []).length)) {
        setLocalError(null);
        setFlow('analyzing');
      } else if ((j.candidates || []).length) {
        await openStudio(j);
      } else {
        notify('This job has no moments yet.', 'err');
      }
    } catch (e) { notify(e.message, 'err'); }
  };

  // --------------------------------------------------------------------------
  // playback
  // --------------------------------------------------------------------------
  const togglePlayPause = useCallback(() => setIsPlaying((p) => !p), []);
  const toggleMute = useCallback(() => setIsMuted((m) => !m), []);

  useEffect(() => { if (videoRef.current) videoRef.current.muted = isMuted; }, [isMuted]);
  useEffect(() => {
    const v = videoRef.current;
    if ((flow !== 'studio' && flow !== 'export') || !hasVideo || !v) return;
    if (isPlaying) {
      const clip = liveStateRef.current.enabledClips[playheadRef.current.clipIdx];
      if (clip && (v.currentTime < clip.startSec - 0.5 || v.currentTime > clip.endSec)) {
        try { v.currentTime = clip.startSec + playheadRef.current.localTime; } catch { /* not loaded */ }
      }
      v.play().catch(() => { v.muted = true; setIsMuted(true); v.play().catch(() => {}); });
    } else v.pause();
  }, [isPlaying, flow, hasVideo]);

  useEffect(() => {
    if (enabledClips.length === 0) { setActiveClipIdx(0); setIsPlaying(false); }
    else if (activeClipIdx >= enabledClips.length) {
      const c = enabledClips.length - 1;
      setActiveClipIdx(c);
      playheadRef.current.clipIdx = c;
      playheadRef.current.localTime = 0;
    }
  }, [enabledClips.length, activeClipIdx]);

  const seekWithinClip = useCallback((localSec, keepPlaying = null) => {
    const target = enabledClips[activeClipIdx];
    if (!target) return;
    const dur = Math.max(1, target.endSec - target.startSec);
    const t = clamp(Number(localSec) || 0, 0, dur - 0.05);
    playheadRef.current.clipIdx = activeClipIdx;
    playheadRef.current.localTime = t;
    playheadRef.current.lastTs = performance.now();
    setDisplayTime(t);
    if (keepPlaying === true) setIsPlaying(true);
    else if (keepPlaying === false) setIsPlaying(false);
    if (hasVideo && videoRef.current) { try { videoRef.current.currentTime = target.startSec + t; } catch { /* ignore */ } }
  }, [enabledClips, activeClipIdx, hasVideo]);

  const jumpToClip = useCallback((idx, autoPlay = true) => {
    const target = enabledClips[idx];
    if (!target) return;
    playheadRef.current = { ...playheadRef.current, clipIdx: idx, localTime: 0, lastTs: performance.now() };
    setActiveClipIdx(idx);
    setDisplayTime(0);
    smoothFocusRef.current = target.focusX ?? 0.5;
    setLiveFocusX(smoothFocusRef.current);
    if (hasVideo && videoRef.current) { try { videoRef.current.currentTime = target.startSec; } catch { /* ignore */ } }
    setIsPlaying(autoPlay);
  }, [enabledClips, hasVideo]);

  useEffect(() => {
    if ((flow !== 'studio' && flow !== 'export') || showKeyModal) return undefined;
    const onKeyDown = (e) => {
      const tag = e.target?.tagName?.toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
      if (e.code === 'Space') { e.preventDefault(); togglePlayPause(); }
      else if (e.code === 'ArrowRight' && enabledClips.length) { e.preventDefault(); jumpToClip((activeClipIdx + 1) % enabledClips.length, true); }
      else if (e.code === 'ArrowLeft' && enabledClips.length) { e.preventDefault(); jumpToClip((activeClipIdx - 1 + enabledClips.length) % enabledClips.length, true); }
      else if (e.key === 'm' || e.key === 'M') toggleMute();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [flow, showKeyModal, enabledClips.length, activeClipIdx, jumpToClip, togglePlayPause, toggleMute]);

  // single playhead + preview tracker + canvas compositor
  useEffect(() => {
    if (flow !== 'studio' && flow !== 'export') return undefined;
    let rafId = 0;
    playheadRef.current.lastTs = performance.now();
    if (!trackerCanvasRef.current) {
      const tc = document.createElement('canvas');
      tc.width = 64;
      tc.height = 36;
      trackerCanvasRef.current = tc;
    }
    const trackerCtx = trackerCanvasRef.current.getContext('2d', { willReadFrequently: true });
    const loop = (now) => {
      const st = liveStateRef.current;
      const ph = playheadRef.current;
      const dt = Math.min(0.1, Math.max(0, (now - ph.lastTs) / 1000));
      ph.lastTs = now;
      const v = videoRef.current;
      if (st.enabledClips.length > 0) {
        if (ph.clipIdx >= st.enabledClips.length) ph.clipIdx = 0;
        const clip = st.enabledClips[ph.clipIdx];
        const clipDur = Math.max(1, clip.endSec - clip.startSec);
        const advance = () => {
          const nextIdx = (ph.clipIdx + 1) % st.enabledClips.length;
          ph.clipIdx = nextIdx;
          ph.localTime = 0;
          setActiveClipIdx(nextIdx);
          setDisplayTime(0);
          smoothFocusRef.current = st.enabledClips[nextIdx].focusX ?? 0.5;
          if (st.hasVideo && v) { try { v.currentTime = st.enabledClips[nextIdx].startSec; } catch { /* ignore */ } }
        };
        if (st.isPlaying) {
          if (st.hasVideo && v && v.readyState >= 2) {
            const t = v.currentTime;
            if (t < clip.startSec - 0.6 || t > clip.endSec + 1.5) { try { v.currentTime = clip.startSec + ph.localTime; } catch { /* ignore */ } }
            else if (t >= clip.endSec || v.ended) advance();
            else ph.localTime = Math.max(0, t - clip.startSec);
          } else if (!st.hasVideo) {
            ph.localTime += dt;
            if (ph.localTime >= clipDur) advance();
          }
        }
        let targetFocus = clip.focusX ?? 0.5;
        if (st.reframe === 'track' && st.hasVideo && v && v.readyState >= 2 && now - lastTrackTsRef.current > 140) {
          lastTrackTsRef.current = now;
          targetFocus = detectFrameSubjectX(v, trackerCtx, prevLumaRef, smoothFocusRef.current);
          smoothFocusRef.current += (targetFocus - smoothFocusRef.current) * 0.12;
        } else if (st.reframe !== 'track') {
          smoothFocusRef.current = targetFocus;
        }
        if (now - ph.lastUiSync > 70) {
          ph.lastUiSync = now;
          setDisplayTime(ph.localTime);
          setLiveFocusX(Number(smoothFocusRef.current.toFixed(3)));
        }
        const canvas = canvasRef.current;
        if (canvas) {
          if (canvas.width !== st.aspectSpec.width || canvas.height !== st.aspectSpec.height) {
            canvas.width = st.aspectSpec.width;
            canvas.height = st.aspectSpec.height;
          }
          drawFrame({
            ctx: canvas.getContext('2d'), width: canvas.width, height: canvas.height,
            videoEl: st.hasVideo ? v : null, bars: st.bars, reframe: st.reframe, focusX: smoothFocusRef.current,
            showFocusGuide: st.showFocusGuide && st.reframe === 'track' && st.flow === 'studio',
            clip, clipIndex: ph.clipIdx, totalClips: st.enabledClips.length, localTime: ph.localTime,
            words: st.relWordsByClip[clip.id] || [], brand: st.brand, captionConfig: st.captionConfig, videoTitle: st.videoTitle,
          });
        }
      } else if (canvasRef.current) {
        const c = canvasRef.current.getContext('2d');
        c.fillStyle = '#000';
        c.fillRect(0, 0, canvasRef.current.width, canvasRef.current.height);
      }
      rafId = requestAnimationFrame(loop);
    };
    rafId = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(rafId);
  }, [flow]);

  // --------------------------------------------------------------------------
  // clip + caption mutations
  // --------------------------------------------------------------------------
  const toggleClip = (id) => setClips((prev) => prev.map((c) => (c.id === id ? { ...c, enabled: !c.enabled } : c)));
  const moveClip = (idx, dir) => setClips((prev) => {
    const next = [...prev];
    const t = idx + dir;
    if (t < 0 || t >= next.length) return prev;
    [next[idx], next[t]] = [next[t], next[idx]];
    return next;
  });
  const deleteClip = (id) => {
    setClips((prev) => prev.filter((c) => c.id !== id));
    setCaptionEdits((e) => { const n = { ...e }; delete n[id]; return n; });
    if (editingClipId === id) setEditingClipId(null);
  };
  const updateClip = (id, patch) => setClips((prev) => prev.map((c) => (c.id === id ? { ...c, ...patch } : c)));
  const setTrim = (clip, field, raw) => {
    const v = Number(raw);
    if (!Number.isFinite(v)) return;
    const max = project?.duration || 1e9;
    if (field === 'startSec') updateClip(clip.id, { startSec: +clamp(v, 0, clip.endSec - 2).toFixed(2) });
    else updateClip(clip.id, { endSec: +clamp(v, clip.startSec + 2, Math.min(max, clip.startSec + 180)).toFixed(2) });
  };

  const handleAddManualClip = () => {
    const ref = currentClip || clips[clips.length - 1];
    const maxD = project?.duration || 60;
    const startSec = +clamp(ref ? ref.endSec + 2 : 0, 0, Math.max(0, maxD - 10)).toFixed(2);
    const endSec = +Math.min(maxD, startSec + 30).toFixed(2);
    const id = `m${Date.now() % 1000000}`;
    setClips((prev) => [...prev, {
      id, title: `Custom Clip ${prev.length + 1}`, score: null, startSec, endSec, origStart: startSec, origEnd: endSec,
      breakdown: {}, reason: 'Added by hand.', text: '', confidence: null, lowConf: 0, enabled: true, focusX: 0.5,
      description: '', hashtags: '', manual: true,
    }]);
    setEditingClipId(id);
    notify('Added a custom clip: set its start and end');
  };

  const handleAiRerank = async () => {
    if (!project || project.demo) { notify('AI rerank needs the engine and a real job', 'err'); return; }
    if (!ai.key) { openKeyModal(); return; }
    setAiBusy(true);
    try {
      const r = await api(engine.base, `/api/jobs/${project.jobId}/ai`, { body: aiPayload(), timeout: 90000 });
      recordUsage(r.usage);
      const byId = Object.fromEntries((r.job.candidates || []).map((c) => [c.id, c]));
      setClips((prev) => prev.map((c) => {
        const n = byId[c.id];
        return n ? { ...c, score: n.score, reason: n.reason || c.reason, title: c.title === c.autoTitle ? n.title : n.title || c.title, description: n.description || c.description, hashtags: n.hashtags || c.hashtags } : c;
      }).sort((a, b) => Number(b.enabled) - Number(a.enabled) || (b.score ?? -1) - (a.score ?? -1)));
      const tk = r.usage ? (r.usage.total_tokens || 0) : 0;
      notify(r.ok ? `AI reranked the top moments · ${tk} tokens` : r.note, r.ok ? 'ok' : 'err');
    } catch (e) {
      notify(e.message, 'err');
    } finally {
      setAiBusy(false);
    }
  };

  // caption editor lines (stable ids so typing never jumps between inputs)
  const editorLines = useMemo(() => {
    if (!currentClip) return [];
    const ed = captionEdits[currentClip.id];
    if (ed) return ed;
    const abs = transcript.filter((w) => w.end > currentClip.startSec && w.start < currentClip.endSec);
    return groupWords(abs, 7, 42, 0.9).map((g, i) => ({ id: `l${i}`, words: g }));
  }, [currentClip, captionEdits, transcript]);

  const commitLines = (clipId, lines) => setCaptionEdits((e) => ({ ...e, [clipId]: lines }));
  const updateLineText = (line, text) => {
    const toks = text.split(/\s+/).filter(Boolean);
    const old = line.words;
    let words;
    if (toks.length === old.length) words = old.map((w, i) => ({ ...w, w: toks[i], p: toks[i] === w.w ? w.p : 1 }));
    else {
      const s = old.length ? old[0].start : currentClip.startSec + displayTime;
      const e = old.length ? old[old.length - 1].end : s + Math.max(1, toks.length * 0.35);
      words = retimeText(text, s, e);
      // keep the trailing space while typing a new word
      if (text.endsWith(' ') && words.length) words[words.length - 1] = { ...words[words.length - 1] };
    }
    commitLines(currentClip.id, editorLines.map((l) => (l.id === line.id ? { ...l, words, draft: text } : l)));
  };
  const removeLine = (line) => commitLines(currentClip.id, editorLines.filter((l) => l.id !== line.id));
  const addLine = () => {
    const last = editorLines[editorLines.length - 1];
    const s = last && last.words.length ? last.words[last.words.length - 1].end + 0.05 : currentClip.startSec + displayTime;
    const e = Math.min(currentClip.endSec, s + 1.6);
    if (e - s < 0.3) { notify('No room after the last line: extend the clip end first', 'err'); return; }
    commitLines(currentClip.id, [...editorLines, { id: `l${Date.now()}`, words: retimeText('New caption line', s, e) }]);
  };
  const setWordTime = (line, idx, field, val) => {
    const v = Number(val);
    if (!Number.isFinite(v)) return;
    const words = line.words.map((w, i) => {
      if (i !== idx) return w;
      const n = { ...w, [field]: +v.toFixed(3) };
      if (n.end <= n.start) n.end = +(n.start + 0.05).toFixed(3);
      return n;
    });
    commitLines(currentClip.id, editorLines.map((l) => (l.id === line.id ? { ...l, words } : l)));
  };
  const resetCaptions = () => setCaptionEdits((e) => { const n = { ...e }; delete n[currentClip.id]; return n; });
  const replaceAll = () => {
    const f = findText.trim();
    if (!f) return;
    const re = new RegExp(`^(\\W*)${f.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(\\W*)$`, 'i');
    let count = 0;
    const next = { ...captionEdits };
    clips.forEach((c) => {
      const lines = next[c.id] || groupWords(transcript.filter((w) => w.end > c.startSec && w.start < c.endSec), 7, 42, 0.9).map((g, i) => ({ id: `l${i}`, words: g }));
      let changed = false;
      const out = lines.map((l) => ({
        ...l,
        draft: undefined,
        words: l.words.map((w) => {
          const m = re.exec(w.w);
          if (!m) return w;
          count += 1;
          changed = true;
          return { ...w, w: `${m[1]}${replaceText.trim()}${m[2]}`, p: 1 };
        }),
      }));
      if (changed) next[c.id] = out;
    });
    setCaptionEdits(next);
    notify(count ? `Replaced ${count} × “${f}”` : `“${f}” not found in any clip`, count ? 'ok' : 'err');
  };

  const activeLineId = useMemo(() => {
    if (!currentClip) return null;
    const t = currentClip.startSec + displayTime;
    const l = editorLines.find((x) => x.words.length && t >= x.words[0].start - 0.05 && t <= x.words[x.words.length - 1].end + 0.1);
    return l ? l.id : null;
  }, [editorLines, currentClip, displayTime]);

  const srtCues = useCallback(() => buildSrt(enabledClips.map((c) => ({ start: c.startSec, end: c.endSec, words: clipWordsAbs(c) }))), [enabledClips, clipWordsAbs]);

  // --------------------------------------------------------------------------
  // render
  // --------------------------------------------------------------------------
  const renderRequest = () => ({
    picks: enabledClips.map((c) => ({
      id: c.id, title: c.title, start: c.startSec, end: c.endSec, focus: c.focusX ?? 0.5,
      description: c.description, hashtags: c.hashtags,
      ...(captionEdits[c.id] ? { words: clipWordsAbs(c) } : {}),
    })),
    style: { caption_style: styleId(captionConfig.style), size: captionConfig.size, position: captionConfig.position, highlight, captions: captionConfig.enabled },
    brand: { name: brand.name, color: brand.color, corner: brand.watermarkPos, watermark: brand.showWatermark, chapter_tag: brand.showChapterTag, progress: brand.showProgressBar },
    reframe, aspect: aspectId, compile: compileCut,
  });

  const handleStartRender = async () => {
    if (!project || project.demo) { setFlow('connect'); return; }
    if (!enabledClips.length) { notify('Select at least one clip first', 'err'); return; }
    if (enabledClips.length > 12) { notify('Render at most 12 clips at a time', 'err'); return; }
    setIsPlaying(false);
    try {
      await api(engine.base, `/api/jobs/${project.jobId}/render`, { body: renderRequest() });
      setJob(await api(engine.base, `/api/jobs/${project.jobId}`));
      notify(`Rendering ${enabledClips.length} clips on the engine`);
    } catch (e) { notify(e.hint ? `${e.message} ${e.hint}` : e.message, 'err'); }
  };
  const handleCancelRender = async () => {
    try { await api(engine.base, `/api/jobs/${project.jobId}/cancel`, { body: {} }); notify('Render cancelled; finished clips are kept'); } catch (e) { notify(e.message, 'err'); }
    try { setJob(await api(engine.base, `/api/jobs/${project.jobId}`)); } catch { /* ignore */ }
  };
  // load the job when opening export for a real project
  useEffect(() => {
    if (flow === 'export' && project && !project.demo && (!job || job.id !== project.jobId)) {
      api(engine.base, `/api/jobs/${project.jobId}`).then(setJob).catch(() => {});
    }
  }, [flow, project, job, engine.base]);

  const fileUrl = (name, dl) => `${engine.base}/api/jobs/${project?.jobId}/files/${encodeURIComponent(name)}${dl ? '?dl=1' : ''}`;
  const rendering = job && project && job.id === project.jobId && job.status === 'rendering';
  const results = job && project && job.id === project.jobId ? job.results || [] : [];

  const scheduleRows = useMemo(() => {
    const s = engine.health?.settings || {};
    const [hh, mm] = String(s.post_time || '18:00').split(':').map(Number);
    const ppd = s.posts_per_day || 1;
    const first = new Date();
    first.setDate(first.getDate() + 1);
    first.setHours(hh, mm, 0, 0);
    const list = results.length ? results : enabledClips.map((c, i) => ({ n: i + 1, title: c.title, duration: c.endSec - c.startSec, score: c.score, hashtags: c.hashtags }));
    return list.map((r, k) => {
      const d = new Date(first.getTime() + k * (24 / ppd) * 3600 * 1000);
      const p = (x) => String(x).padStart(2, '0');
      return { at: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`, ...r };
    });
  }, [results, enabledClips, engine.health]);
  const scheduleCsv = useMemo(() => {
    const q = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    return ['post_at,platforms,file,title,hashtags,score,duration_sec']
      .concat(scheduleRows.map((r) => [r.at, 'tiktok,youtube_shorts,instagram_reels', r.file ? `clips/${r.file}` : '', r.title, r.hashtags || '', r.score ?? '', (+r.duration || 0).toFixed(1)].map(q).join(',')))
      .join('\n');
  }, [scheduleRows]);

  // --------------------------------------------------------------------------
  // library + settings
  // --------------------------------------------------------------------------
  const loadLibrary = useCallback(async () => {
    try { setLibrary((await api(engineRef.current.base, '/api/jobs')).jobs); } catch (e) { setLibrary([]); if (e.offline) setEngine((x) => ({ ...x, online: false })); }
  }, []);
  useEffect(() => { if (flow === 'library' && engine.online) loadLibrary(); }, [flow, engine.online, loadLibrary]);
  useEffect(() => {
    if (flow !== 'library' || !library || !library.some((j) => ACTIVE.includes(j.status) || j.status === 'rendering')) return undefined;
    const id = setInterval(loadLibrary, 2000);
    return () => clearInterval(id);
  }, [flow, library, loadLibrary]);

  const deleteJob = async (id) => {
    try {
      await api(engine.base, `/api/jobs/${id}/delete`, { body: {} });
      store.del(`cf_edit_${id}`);
      if (project?.jobId === id) { setProject(null); setClips([]); }
      notify('Job deleted');
      loadLibrary();
    } catch (e) { notify(e.message, 'err'); }
    setConfirmDelete(null);
  };

  const saveSettings = async () => {
    try {
      const s = await api(engine.base, '/api/settings', { body: settingsDraft });
      setSettingsDraft(s);
      setEngine((e) => ({ ...e, health: { ...e.health, settings: s } }));
      notify('Engine defaults saved');
    } catch (e) { notify(e.message, 'err'); }
  };

  // --------------------------------------------------------------------------
  // AI key modal
  // --------------------------------------------------------------------------
  const openKeyModal = () => { setKeyDraft(ai); setKeyStatus(null); setShowKeyModal(true); };
  const persistAi = (a) => {
    setAi(a);
    store.del('cf_ai');
    try { sessionStorage.removeItem('cf_ai'); } catch { /* ignore */ }
    if (a.remember) store.set('cf_ai', a);
    else {
      try { sessionStorage.setItem('cf_ai', JSON.stringify(a)); } catch { /* ignore */ }
      store.set('cf_ai', { ...a, key: '' });
    }
  };
  const handleSaveOrTestKey = async (shouldTest) => {
    const clean = { ...keyDraft, key: (keyDraft.key || '').trim(), model: (keyDraft.model || '').trim(), base: (keyDraft.base || '').trim() };
    if (!shouldTest) {
      persistAi(clean);
      setShowKeyModal(false);
      notify(clean.key ? `${PROVIDERS[clean.provider].name} key saved in this browser` : 'AI off: local scoring only (free, offline)');
      return;
    }
    if (!engine.online) { setKeyStatus({ ok: false, text: 'The key test runs through your engine. Start the engine first.' }); return; }
    if (!clean.key) { setKeyStatus({ ok: false, text: 'Paste a key to test.' }); return; }
    setTestingKey(true);
    setKeyStatus(null);
    try {
      const p = PROVIDERS[clean.provider];
      const r = await api(engine.base, '/api/ai/test', { body: { provider: clean.provider, api_key: clean.key, model: clean.model || p.model, base_url: clean.base }, timeout: 30000 });
      recordUsage(r.usage);
      persistAi(clean);
      setKeyStatus({ ok: true, text: `Connected to ${p.name} · test used ${r.usage?.total_tokens ?? '?'} tokens` });
    } catch (e) {
      setKeyStatus({ ok: false, text: e.hint ? `${e.message} ${e.hint}` : e.message });
    } finally {
      setTestingKey(false);
    }
  };

  // --------------------------------------------------------------------------
  // live monitor (studio + export)
  // --------------------------------------------------------------------------
  const renderLiveMonitor = (compact = false) => (
    <div ref={stageContainerRef} className="flex-1 min-h-0 w-full flex items-center justify-center relative overflow-hidden">
      {!compact && (
        <div className="absolute top-3 left-3 z-20 flex items-center gap-2 flex-wrap">
          <div className="flex items-center p-1 rounded-xl bg-black/80 backdrop-blur-md border border-white/10 text-[11px] font-semibold">
            {REFRAMES.map((r) => (
              <button key={r.id} onClick={() => setReframe(r.id)} title={r.desc}
                className={`px-3 py-1.5 rounded-lg transition ${reframe === r.id ? 'bg-white text-black' : 'text-zinc-400 hover:text-white'}`}>
                {r.name}
              </button>
            ))}
          </div>
          {reframe === 'track' && aspectId !== '16:9' && (
            <button onClick={() => setShowFocusGuide((g) => !g)}
              className={`h-8 px-2.5 rounded-xl backdrop-blur-md border text-[11px] font-mono transition flex items-center gap-1.5 ${
                showFocusGuide ? 'bg-white text-black border-white' : 'bg-black/80 border-emerald-500/40 text-emerald-300'}`}>
              <Focus className="w-3.5 h-3.5" />
              <span>Subject · {Math.round(liveFocusX * 100)}%</span>
            </button>
          )}
        </div>
      )}
      <div className="absolute top-3 right-3 z-20 flex items-center gap-2">
        {isMuted && hasVideo && (
          <button onClick={toggleMute} className="h-8 px-3 rounded-xl bg-white hover:bg-zinc-200 text-black text-[11px] font-bold flex items-center gap-1.5 shadow-lg transition active:scale-95">
            <VolumeX className="w-3.5 h-3.5" />
            <span>Unmute Sound</span>
          </button>
        )}
        {project?.demo && (
          <span className="h-8 px-3 rounded-xl bg-black/80 border border-white/15 text-zinc-300 text-[11px] font-semibold flex items-center">Demo · no video</span>
        )}
      </div>
      <div className="relative rounded-2xl overflow-hidden bg-black border border-white/[0.14] shadow-2xl shrink-0" style={{ width: `${monitorBox.width}px`, height: `${monitorBox.height}px` }}>
        <div onClick={togglePlayPause} className="relative w-full h-full cursor-pointer group">
          <canvas ref={canvasRef} className="w-full h-full block" />
          {!isPlaying && (
            <div className="absolute inset-0 flex items-center justify-center bg-black/20">
              <div className="w-14 h-14 rounded-full bg-black/75 border border-white/25 backdrop-blur-md flex items-center justify-center text-white shadow-2xl group-hover:scale-105 transition">
                <Play className="w-6 h-6 fill-current ml-0.5" />
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );

  const transportButtons = (small) => (
    <>
      <button onClick={() => enabledClips.length && jumpToClip((activeClipIdx - 1 + enabledClips.length) % enabledClips.length, true)}
        className={`${small ? 'w-8 h-8' : 'w-9 h-9'} rounded-xl bg-[#1A1A1E] border border-white/[0.08] hover:border-white/20 flex items-center justify-center text-zinc-300 transition active:scale-95 shrink-0`} title="Previous clip (←)">
        <SkipBack className="w-3.5 h-3.5" />
      </button>
      <button onClick={togglePlayPause} disabled={!enabledClips.length}
        className={`${small ? 'w-9 h-9 rounded-xl' : 'w-11 h-11 rounded-2xl'} bg-white hover:bg-zinc-200 text-black flex items-center justify-center transition active:scale-95 disabled:opacity-40 shrink-0`} title="Play / Pause (Space)">
        {isPlaying ? <Pause className="w-4 h-4 fill-current" /> : <Play className="w-4 h-4 fill-current ml-0.5" />}
      </button>
      <button onClick={() => enabledClips.length && jumpToClip((activeClipIdx + 1) % enabledClips.length, true)}
        className={`${small ? 'w-8 h-8' : 'w-9 h-9'} rounded-xl bg-[#1A1A1E] border border-white/[0.08] hover:border-white/20 flex items-center justify-center text-zinc-300 transition active:scale-95 shrink-0`} title="Next clip (→)">
        <SkipForward className="w-3.5 h-3.5" />
      </button>
      <button onClick={toggleMute}
        className={`${small ? 'w-8 h-8' : 'w-9 h-9'} rounded-xl border flex items-center justify-center transition active:scale-95 shrink-0 ${
          isMuted ? 'bg-red-500/15 border-red-500/35 text-red-300' : 'bg-[#1A1A1E] border-white/[0.08] hover:border-white/20 text-zinc-200'}`} title="Mute / Unmute (M)">
        {isMuted ? <VolumeX className="w-3.5 h-3.5" /> : <Volume2 className="w-3.5 h-3.5" />}
      </button>
    </>
  );

  const goBack = () => {
    setIsPlaying(false);
    if (flow === 'export') setFlow('studio');
    else if (flow === 'analyzing') handleCancelPipeline();
    else setFlow('home');
  };

  const engineDot = engine.online ? 'bg-emerald-400' : engine.online === false ? 'bg-red-400' : 'bg-zinc-500';

  // --------------------------------------------------------------------------
  return (
    <div className="h-screen w-screen overflow-hidden bg-[#09090B] text-[#F4F4F6] flex flex-col select-none antialiased" style={{ fontFamily: 'Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif' }}>
      {hasVideo && sourceUrl && (
        <video
          key={sourceUrl}
          ref={videoRef}
          src={sourceUrl}
          crossOrigin="anonymous"
          playsInline
          preload="auto"
          muted={isMuted}
          onLoadedData={() => {
            const first = liveStateRef.current.enabledClips[playheadRef.current.clipIdx];
            if (videoRef.current && first) { try { videoRef.current.currentTime = first.startSec + (playheadRef.current.localTime || 0); } catch { /* ignore */ } }
          }}
          className="fixed top-0 left-0 w-[2px] h-[2px] opacity-0 pointer-events-none -z-10"
        />
      )}
      <input ref={fileInputRef} type="file" accept="video/*,audio/*,.mkv,.mov" className="hidden"
        onChange={(e) => { const f = e.target.files?.[0]; if (f) loadLocalFile(f); e.target.value = ''; }} />

      {/* ================================================================ HEADER */}
      <header className="shrink-0 h-14 px-4 sm:px-6 flex items-center justify-between border-b border-white/[0.08]">
        <div className="flex items-center gap-3 min-w-0">
          {flow !== 'home' && (
            <button onClick={goBack} title="Back" className="w-9 h-9 rounded-xl bg-[#151518] border border-white/[0.08] hover:border-white/20 flex items-center justify-center transition active:scale-95 shrink-0">
              <ArrowLeft className="w-4 h-4 text-zinc-300" />
            </button>
          )}
          <button onClick={() => { setIsPlaying(false); setFlow('home'); }} className="flex items-center gap-2.5 shrink-0">
            <span className="w-2.5 h-2.5 rounded-full bg-[#FF453A]" />
            <span className="font-bold tracking-[-0.03em] text-sm uppercase">ClipForge</span>
          </button>
          {project && (flow === 'studio' || flow === 'export') && (
            <>
              <span className="text-zinc-700">/</span>
              <span className="text-xs text-zinc-400 font-medium truncate max-w-[160px] sm:max-w-[280px]">{project.title}</span>
            </>
          )}
        </div>

        {(flow === 'studio' || flow === 'export') && (
          <div className="hidden md:flex items-center gap-1 p-1 rounded-xl bg-[#131316] border border-white/[0.07]">
            <button onClick={() => setFlow('studio')} className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold transition ${flow === 'studio' ? 'bg-white text-black' : 'text-zinc-400 hover:text-white'}`}>
              1. Review &amp; Edit
            </button>
            <button onClick={() => setFlow('export')} className={`px-3.5 py-1.5 rounded-lg text-xs font-semibold transition ${flow === 'export' ? 'bg-white text-black' : 'text-zinc-400 hover:text-white'}`}>
              2. Render &amp; Export ({formatTime(totalCompiledSec)})
            </button>
          </div>
        )}

        <div className="flex items-center gap-2 shrink-0">
          <button onClick={() => setFlow(engine.online ? 'settings' : 'connect')} title={engine.online ? `Engine at ${engine.base}` : 'Engine not connected'}
            className="h-9 px-3 rounded-xl bg-[#151518] border border-white/[0.08] hover:border-white/20 flex items-center gap-2 text-xs font-medium text-zinc-200 transition active:scale-95">
            <span className={`w-1.5 h-1.5 rounded-full ${engineDot}`} />
            <Server className="w-3.5 h-3.5 text-zinc-400" />
            <span className="hidden lg:inline">{engine.online ? 'Engine' : engine.online === false ? 'Offline' : 'Checking'}</span>
          </button>
          <button onClick={() => setFlow('library')} title="Library" className="h-9 px-3 rounded-xl bg-[#151518] border border-white/[0.08] hover:border-white/20 flex items-center gap-2 text-xs font-medium text-zinc-200 transition active:scale-95">
            <Library className="w-3.5 h-3.5 text-zinc-400" />
            <span className="hidden lg:inline">Library</span>
          </button>
          <button onClick={openKeyModal} className="h-9 px-3.5 rounded-xl bg-[#151518] border border-white/[0.08] hover:border-white/20 flex items-center gap-2 text-xs font-medium text-zinc-200 transition active:scale-95">
            <span className={`w-1.5 h-1.5 rounded-full ${ai.key ? 'bg-emerald-400' : 'bg-zinc-500'}`} />
            <Key className="w-3.5 h-3.5 text-zinc-400" />
            <span className="hidden sm:inline">{ai.key ? `${PROVIDERS[ai.provider]?.name} AI` : 'AI Optional'}</span>
          </button>
          {flow === 'studio' && (
            <button onClick={() => setFlow('export')} className="h-9 px-4 rounded-xl bg-white hover:bg-zinc-200 text-black text-xs font-bold flex items-center gap-1.5 transition active:scale-95">
              <Download className="w-3.5 h-3.5" />
              <span>Export</span>
            </button>
          )}
          <button onClick={() => setFlow('settings')} title="Settings" className="w-9 h-9 rounded-xl bg-[#151518] border border-white/[0.08] hover:border-white/20 flex items-center justify-center transition active:scale-95">
            <Settings className="w-3.5 h-3.5 text-zinc-400" />
          </button>
        </div>
      </header>

      {/* ================================================================ HOME */}
      {flow === 'home' && (
        <main className="flex-1 flex items-center justify-center p-5 overflow-y-auto">
          <div className="w-full max-w-[660px] flex flex-col gap-5 py-4">
            <div className="space-y-2 text-center">
              <h1 className="text-3xl sm:text-[42px] font-bold tracking-[-0.04em] leading-[1.08] text-white">Clip, caption &amp; export the best moments.</h1>
              <p className="text-sm text-zinc-400 max-w-md mx-auto">
                Paste a YouTube, TikTok, Instagram, X or Vimeo link—or drop a video file. ClipForge transcribes it on your machine,
                scores every moment and renders captioned clips. No AI key needed.
              </p>
            </div>

            {engine.online === false && (
              <div className="rounded-2xl bg-[#18181D] border border-white/12 p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="flex items-start gap-2.5">
                  <Server className="w-4 h-4 text-zinc-300 shrink-0 mt-0.5" />
                  <div className="text-xs text-zinc-300 leading-relaxed">
                    <span className="font-bold text-white">Engine not connected.</span> Clipping runs on your computer. Start the engine with one command, or try the in-browser demo.
                  </div>
                </div>
                <button onClick={() => setFlow('connect')} className="shrink-0 h-9 px-3.5 rounded-xl bg-white hover:bg-zinc-200 text-black text-xs font-bold flex items-center justify-center gap-1.5 transition">
                  <Terminal className="w-3.5 h-3.5" />
                  <span>Connect Engine</span>
                </button>
              </div>
            )}

            <div
              onDragOver={(e) => { e.preventDefault(); setIsDragging(true); }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={(e) => { e.preventDefault(); setIsDragging(false); const f = e.dataTransfer.files?.[0]; if (f) loadLocalFile(f); }}
              className={`rounded-[28px] bg-[#121215] border p-4 sm:p-5 space-y-4 shadow-2xl transition ${isDragging ? 'border-white bg-[#17171B]' : 'border-white/[0.09]'}`}
            >
              <div className="flex items-center gap-2 p-2 rounded-2xl bg-[#1A1A1E] border border-white/[0.08] focus-within:border-white/30 transition">
                <div className="pl-2.5 text-zinc-500 shrink-0"><Link2 className="w-4 h-4" /></div>
                <input
                  type="text" value={urlInput}
                  onChange={(e) => { setUrlInput(e.target.value); if (e.target.value && uploadedFile) setUploadedFile(null); }}
                  onKeyDown={(e) => { if (e.key === 'Enter') runPipeline(); }}
                  placeholder="Paste YouTube, TikTok, Instagram, X or Vimeo link..."
                  className="flex-1 bg-transparent outline-none text-sm text-white placeholder:text-zinc-500 py-2 min-w-0 select-text"
                />
                {urlInput && (
                  <button onClick={() => setUrlInput('')} className="p-2 rounded-xl text-zinc-500 hover:text-white transition" title="Clear link"><X className="w-4 h-4" /></button>
                )}
                <button onClick={() => fileInputRef.current?.click()} className="shrink-0 h-10 px-3.5 rounded-xl bg-[#25252B] hover:bg-[#2F2F37] border border-white/[0.08] text-xs font-semibold text-zinc-200 flex items-center gap-1.5 transition active:scale-95">
                  <Upload className="w-3.5 h-3.5" />
                  <span className="hidden sm:inline">Upload</span>
                </button>
              </div>

              {uploadedFile ? (
                <div className="flex items-center justify-between gap-3 px-3.5 py-2.5 rounded-2xl bg-[#18181D] border border-white/[0.08]">
                  <div className="flex items-center gap-3 min-w-0">
                    <div className="w-10 h-10 rounded-xl bg-white/10 flex items-center justify-center shrink-0"><Film className="w-4 h-4 text-white" /></div>
                    <div className="min-w-0">
                      <div className="text-xs font-semibold text-white truncate">{uploadedFile.name}</div>
                      <div className="font-mono text-[11px] text-zinc-400">
                        Local file · {formatFileSize(uploadedFile.size)}
                        {engine.health && uploadedFile.size > engine.health.max_upload_mb * 1048576 ? ` · over the ${engine.health.max_upload_mb} MB limit` : ''}
                      </div>
                    </div>
                  </div>
                  <button onClick={() => setUploadedFile(null)} className="p-1.5 rounded-lg text-zinc-400 hover:text-white hover:bg-white/5" title="Remove file"><X className="w-4 h-4" /></button>
                </div>
              ) : urlPreview.platform ? (
                <div className="flex items-center justify-between gap-3 px-3.5 py-2.5 rounded-2xl bg-[#18181D] border border-white/[0.08]">
                  <div className="flex items-center gap-3 min-w-0">
                    {urlPreview.thumb ? (
                      <img src={urlPreview.thumb} alt="" className="w-14 h-9 rounded-lg object-cover border border-white/10 shrink-0" />
                    ) : (
                      <div className="w-10 h-9 rounded-lg bg-white/10 flex items-center justify-center shrink-0"><Video className="w-4 h-4 text-zinc-300" /></div>
                    )}
                    <div className="min-w-0">
                      <div className="text-xs font-semibold text-white flex items-center gap-2">
                        <span>{urlPreview.platform} link</span>
                        {urlPreview.id && <span className="font-mono text-[10px] text-zinc-400 px-1.5 py-0.5 rounded bg-black/40">{urlPreview.id}</span>}
                      </div>
                      <div className="text-[11px] text-zinc-400 truncate">{urlPreview.url}</div>
                    </div>
                  </div>
                  <span className="shrink-0 text-[10px] font-mono uppercase tracking-wider text-emerald-400">Ready</span>
                </div>
              ) : null}

              <div className="space-y-2">
                <Label right={<span className="font-mono text-zinc-300">{lengthRange.min}–{lengthRange.max}s each</span>}>Clip Length</Label>
                <div className="grid grid-cols-5 gap-1.5">
                  {LENGTH_PRESETS.map((p, i) => (
                    <button key={p.label} onClick={() => { setCustomMode(false); setLengthIdx(i); }}
                      className={`h-10 rounded-xl font-mono text-xs font-bold transition ${!customMode && lengthIdx === i ? 'bg-white text-black' : 'bg-[#1A1A1F] text-zinc-400 hover:text-white border border-white/[0.06]'}`}>
                      {p.label}
                    </button>
                  ))}
                  <button onClick={() => setCustomMode(true)}
                    className={`h-10 rounded-xl text-xs font-bold transition ${customMode ? 'bg-white text-black' : 'bg-[#1A1A1F] text-zinc-400 hover:text-white border border-white/[0.06]'}`}>
                    Custom
                  </button>
                </div>
                {customMode && (
                  <div className="flex items-center gap-2 pt-1">
                    <input type="number" min="5" max="170" value={customLen.min}
                      onChange={(e) => setCustomLen((c) => ({ ...c, min: clamp(Number(e.target.value) || 5, 5, c.max - 5) }))}
                      className="w-20 h-10 px-3 rounded-xl bg-[#1A1A1F] border border-white/15 font-mono text-xs text-white outline-none" />
                    <span className="text-xs text-zinc-400">to</span>
                    <input type="number" min="10" max="180" value={customLen.max}
                      onChange={(e) => setCustomLen((c) => ({ ...c, max: clamp(Number(e.target.value) || 60, c.min + 5, 180) }))}
                      className="w-20 h-10 px-3 rounded-xl bg-[#1A1A1F] border border-white/15 font-mono text-xs text-white outline-none" />
                    <span className="text-xs text-zinc-400">seconds per clip</span>
                  </div>
                )}
              </div>

              <div className="space-y-2">
                <Label right={<span className="font-mono text-zinc-300">top {clipCount} preselected</span>}>Clips</Label>
                <div className="grid grid-cols-5 gap-1.5">
                  {COUNT_PRESETS.map((n) => (
                    <button key={n} onClick={() => setClipCount(n)}
                      className={`h-10 rounded-xl font-mono text-xs font-bold transition ${clipCount === n ? 'bg-white text-black' : 'bg-[#1A1A1F] text-zinc-400 hover:text-white border border-white/[0.06]'}`}>
                      {n}
                    </button>
                  ))}
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <div className="grid grid-cols-3 gap-1.5 p-1 rounded-2xl bg-[#18181D] border border-white/[0.06]">
                  {ASPECT_RATIOS.map((ar) => (
                    <button key={ar.id} onClick={() => setAspectId(ar.id)} className={`py-2 rounded-xl text-center transition ${aspectId === ar.id ? 'bg-white text-black' : 'text-zinc-400 hover:text-white'}`}>
                      <div className="font-mono text-xs font-bold">{ar.label}</div>
                      <div className="text-[10px] opacity-75">{ar.desc}</div>
                    </button>
                  ))}
                </div>
                <button onClick={() => setReframe((r) => (r === 'track' ? 'blur' : 'track'))}
                  className={`px-4 py-2.5 rounded-2xl border flex items-center justify-between text-left transition ${reframe === 'track' ? 'bg-[#18181D] border-emerald-500/35 text-white' : 'bg-[#18181D] border-white/[0.06] text-zinc-400'}`}>
                  <div className="flex items-center gap-2.5">
                    <Focus className={`w-4 h-4 ${reframe === 'track' ? 'text-emerald-400' : 'text-zinc-500'}`} />
                    <div>
                      <div className="text-xs font-bold">Auto-Focus Speaker</div>
                      <div className="text-[10px] text-zinc-400">{reframe === 'track' ? 'Face tracking crop' : 'Off: blurred fill keeps the whole frame'}</div>
                    </div>
                  </div>
                  <span className={`px-2 py-0.5 rounded-lg font-mono text-[10px] font-bold ${reframe === 'track' ? 'bg-emerald-500/20 text-emerald-300' : 'bg-white/5 text-zinc-500'}`}>
                    {reframe === 'track' ? 'ON' : 'OFF'}
                  </span>
                </button>
              </div>

              <div className="flex flex-col sm:flex-row gap-2.5 pt-1">
                <button onClick={runPipeline} className="flex-1 h-12 rounded-2xl bg-white hover:bg-zinc-200 text-black font-bold text-sm flex items-center justify-center gap-2 transition active:scale-[0.99]">
                  <Scissors className="w-4 h-4" />
                  <span>Find the Best Moments</span>
                </button>
                <button onClick={openSample} className="sm:w-40 h-12 rounded-2xl bg-[#1C1C22] hover:bg-[#25252D] border border-white/[0.09] text-xs font-semibold text-zinc-200 flex items-center justify-center gap-1.5 transition active:scale-[0.99]">
                  <Play className="w-3.5 h-3.5 fill-current" />
                  <span>Live Demo</span>
                </button>
              </div>
            </div>

            <div className="flex items-center justify-center gap-5 text-[11px] font-mono text-zinc-500 flex-wrap">
              <span>{ai.key ? `${PROVIDERS[ai.provider]?.name.toUpperCase()} · 1 CALL / JOB` : 'NO AI · LOCAL SCORING'}</span>
              <span>·</span>
              <span>WHISPER WORD TIMESTAMPS</span>
              <span>·</span>
              <span>1080×1920 H.264</span>
            </div>
          </div>
        </main>
      )}

      {/* ================================================================ PROCESSING */}
      {flow === 'analyzing' && (() => {
        const err = localError || (job && job.status === 'error' ? job.error || { message: job.message } : null);
        const cancelled = job?.status === 'cancelled';
        const stages = job?.stages || {};
        const runningIdx = STAGES.findIndex((s) => stages[s.id]?.status === 'running');
        return (
          <main className="flex-1 flex items-center justify-center p-5 overflow-y-auto">
            <div className="w-full max-w-md rounded-[28px] bg-[#121215] border border-white/[0.09] p-6 space-y-5 shadow-2xl">
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <h2 className="text-base font-bold text-white">{err ? 'Pipeline Paused' : cancelled ? 'Cancelled' : uploadPct != null ? 'Uploading Video' : 'Analyzing Source Video'}</h2>
                  <p className="text-xs text-zinc-400 mt-0.5 truncate max-w-[280px]">{job?.source?.title || uploadedFile?.name || urlInput || 'Preparing'}</p>
                </div>
                <div className="text-right shrink-0">
                  <div className="font-mono text-sm font-bold text-white tabular-nums">{uploadPct != null ? Math.round(uploadPct * 100) : Math.round(job?.progress || 0)}%</div>
                  <div className="font-mono text-[11px] text-zinc-500 tabular-nums">{formatTime(pipelineElapsed)}</div>
                </div>
              </div>
              <div className="w-full h-1.5 rounded-full bg-white/10 overflow-hidden">
                <div className="h-full bg-white transition-all duration-300" style={{ width: `${uploadPct != null ? uploadPct * 100 : job?.progress || 0}%` }} />
              </div>

              <div className="space-y-2.5">
                {STAGES.map((st, i) => {
                  const s = stages[st.id] || {};
                  const isUpload = st.id === 'download' && (uploadPct != null || job?.source?.type === 'upload');
                  const done = s.status === 'done' || (isUpload && uploadPct == null && job && s.status !== 'running' && s.status !== 'pending');
                  const skipped = s.status === 'skipped';
                  const current = s.status === 'running' || (st.id === 'download' && uploadPct != null);
                  const pct = st.id === 'download' && uploadPct != null ? uploadPct * 100 : s.progress || 0;
                  const failed = err && runningIdx === i;
                  return (
                    <div key={st.id} className={`flex items-center gap-3 p-3 rounded-2xl border transition ${
                      failed ? 'bg-red-500/10 border-red-500/30' : current ? 'bg-[#1B1B20] border-white/25' : done ? 'bg-[#16161A] border-emerald-500/20' : 'bg-[#131316] border-white/[0.05] opacity-45'}`}>
                      <div className="w-7 h-7 rounded-xl bg-black/40 flex items-center justify-center shrink-0">
                        {failed ? <AlertCircle className="w-4 h-4 text-red-400" /> : done ? <Check className="w-4 h-4 text-emerald-400" />
                          : skipped ? <span className="font-mono text-[10px] text-zinc-500">–</span>
                            : current && !err ? <Loader2 className="w-4 h-4 text-white animate-spin" /> : <span className="font-mono text-[11px] text-zinc-500">{i + 1}</span>}
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-semibold text-white">{isUpload ? 'Uploading Source' : st.title}</span>
                          {(current || done) && <span className="font-mono text-[10px] text-zinc-400 tabular-nums">{done ? (s.seconds != null ? `${s.seconds}s` : 'done') : `${Math.round(pct)}%`}</span>}
                        </div>
                        <div className="text-[11px] text-zinc-400 truncate">
                          {current && s.label ? s.label : done && s.label ? s.label : skipped ? (st.id === 'ai' ? 'No key: local heuristics only' : 'Skipped') : st.detail}
                        </div>
                        {current && !err && (
                          <div className="mt-1.5 w-full h-1 rounded-full bg-white/10 overflow-hidden">
                            <div className="h-full bg-white/80 transition-all duration-300" style={{ width: `${pct}%` }} />
                          </div>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
              {job?.message && !err && <p className="text-[11px] text-zinc-500 leading-relaxed">{job.message}</p>}

              {err || cancelled ? (
                <div className="space-y-3">
                  {err && (
                    <div className="rounded-2xl bg-red-500/10 border border-red-500/25 p-3.5 flex items-start gap-2.5 text-xs text-red-200">
                      <AlertCircle className="w-4 h-4 text-red-400 shrink-0 mt-0.5" />
                      <span className="leading-relaxed">{err.message}{err.hint ? <span className="block text-red-200/70 mt-1">{err.hint}</span> : null}</span>
                    </div>
                  )}
                  <div className="grid grid-cols-2 gap-2">
                    <button onClick={handleRetry} className="h-11 rounded-2xl bg-white hover:bg-zinc-200 text-black text-xs font-bold flex items-center justify-center gap-1.5">
                      <RotateCcw className="w-3.5 h-3.5" /><span>Retry</span>
                    </button>
                    <button onClick={() => { setJob(null); setLocalError(null); setFlow('home'); }} className="h-11 rounded-2xl bg-[#1C1C22] hover:bg-[#25252D] border border-white/10 text-xs font-semibold text-white flex items-center justify-center gap-1.5">
                      <ArrowLeft className="w-3.5 h-3.5" /><span>New Source</span>
                    </button>
                  </div>
                  {localError && !engine.online && (
                    <button onClick={() => setFlow('connect')} className="w-full h-11 rounded-2xl bg-[#18181D] hover:bg-[#222229] border border-white/[0.08] text-xs font-semibold text-zinc-200 transition">Connect Engine</button>
                  )}
                </div>
              ) : (
                <button onClick={handleCancelPipeline} className="w-full h-11 rounded-2xl bg-[#1B1B20] hover:bg-[#24242B] border border-white/[0.08] text-xs font-semibold text-zinc-300 transition">Cancel</button>
              )}
              <p className="text-[10px] text-zinc-600 text-center">Progress is measured by the engine. You can close this tab; the job keeps running and appears in the Library.</p>
            </div>
          </main>
        );
      })()}

      {/* ================================================================ STUDIO */}
      {flow === 'studio' && (
        <main className="flex-1 min-h-0 p-3 sm:p-4 grid grid-cols-1 lg:grid-cols-12 gap-3 sm:gap-4 overflow-y-auto lg:overflow-hidden">
          <section className="lg:col-span-7 min-h-[560px] lg:min-h-0 rounded-[28px] bg-[#111114] border border-white/[0.08] p-3 sm:p-4 flex flex-col gap-3 overflow-hidden">
            {renderLiveMonitor(false)}
            <div className="shrink-0 space-y-2.5 pt-1 border-t border-white/[0.06]">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 min-w-0">
                  {transportButtons(false)}
                  <div className="min-w-0 pl-1.5">
                    <div className="text-xs font-semibold text-white truncate">{currentClip ? currentClip.title : 'No selected clips'}</div>
                    <div className="font-mono text-[11px] tabular-nums text-zinc-400">
                      Clip {String(enabledClips.length ? activeClipIdx + 1 : 0).padStart(2, '0')}/{String(enabledClips.length).padStart(2, '0')} · {formatTime(displayTime)} / {formatTime(currentClipDuration)} · Total {formatTime(compiledElapsedSec)}/{formatTime(totalCompiledSec)}
                    </div>
                  </div>
                </div>
                <div className="hidden sm:flex items-center gap-1 p-1 rounded-xl bg-[#18181C] border border-white/[0.06]">
                  {ASPECT_RATIOS.map((ar) => (
                    <button key={ar.id} onClick={() => setAspectId(ar.id)} className={`px-2.5 py-1 rounded-lg font-mono text-[11px] font-semibold transition ${aspectId === ar.id ? 'bg-white text-black' : 'text-zinc-400 hover:text-white'}`}>{ar.label}</button>
                  ))}
                </div>
              </div>
              {currentClip && (
                <div className="flex items-center gap-3">
                  <span className="font-mono text-[10px] text-zinc-500 tabular-nums w-10 shrink-0">{formatTime(currentClip.startSec + displayTime)}</span>
                  <input type="range" min={0} max={currentClipDuration} step={0.05} value={Math.min(currentClipDuration, displayTime)}
                    onChange={(e) => seekWithinClip(Number(e.target.value))} className="flex-1 h-1.5 accent-white cursor-pointer" />
                  <span className="font-mono text-[10px] text-zinc-500 tabular-nums w-10 text-right shrink-0">{formatTime(currentClip.endSec)}</span>
                </div>
              )}
              <div className="flex items-center gap-1.5 h-8 w-full">
                {enabledClips.length === 0 ? (
                  <div className="w-full h-full rounded-xl bg-[#18181C] flex items-center justify-center text-xs text-zinc-500">Tick clips on the right to build your set</div>
                ) : enabledClips.map((c, idx) => {
                  const dur = Math.max(1, c.endSec - c.startSec);
                  const isCur = idx === activeClipIdx;
                  const fill = isCur ? Math.min(100, (displayTime / dur) * 100) : idx < activeClipIdx ? 100 : 0;
                  return (
                    <button key={c.id} onClick={() => jumpToClip(idx, true)} style={{ flexGrow: dur }} title={`${c.title} (${formatTime(dur)})`}
                      className={`relative h-full min-w-[26px] rounded-xl overflow-hidden border transition ${isCur ? 'border-white/50 bg-[#232329]' : 'border-white/[0.08] bg-[#18181D] hover:border-white/25'}`}>
                      <div className="absolute inset-y-0 left-0 opacity-90 transition-all duration-75" style={{ width: `${fill}%`, backgroundColor: brand.color }} />
                      <span className="relative z-10 font-mono text-[10px] font-bold px-2 truncate block text-white mix-blend-difference">{String(idx + 1).padStart(2, '0')}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          </section>

          <aside className="lg:col-span-5 min-h-[560px] lg:min-h-0 rounded-[28px] bg-[#111114] border border-white/[0.08] flex flex-col overflow-hidden">
            <div className="shrink-0 p-3 border-b border-white/[0.07]">
              <div className="grid grid-cols-3 gap-1 p-1 rounded-2xl bg-[#18181C] border border-white/[0.05]">
                <button onClick={() => setStudioTab('clips')} className={`py-2 rounded-xl text-xs font-semibold transition ${studioTab === 'clips' ? 'bg-white text-black' : 'text-zinc-400 hover:text-white'}`}>Moments ({enabledClips.length}/{clips.length})</button>
                <button onClick={() => setStudioTab('captions')} className={`py-2 rounded-xl text-xs font-semibold flex items-center justify-center gap-1.5 transition ${studioTab === 'captions' ? 'bg-white text-black' : 'text-zinc-400 hover:text-white'}`}>
                  <Type className="w-3.5 h-3.5" /><span>Captions</span>
                </button>
                <button onClick={() => setStudioTab('style')} className={`py-2 rounded-xl text-xs font-semibold transition ${studioTab === 'style' ? 'bg-white text-black' : 'text-zinc-400 hover:text-white'}`}>Brand &amp; Style</button>
              </div>
            </div>

            {/* ---------------- MOMENTS */}
            {studioTab === 'clips' && (
              <div className="flex-1 min-h-0 flex flex-col p-3.5 gap-3 overflow-hidden">
                <div className="flex-1 min-h-0 overflow-y-auto no-scrollbar space-y-2">
                  {clips.map((clip, idx) => {
                    const activePlaying = clip.enabled && currentClip && currentClip.id === clip.id;
                    const editing = editingClipId === clip.id;
                    const trimmed = clip.startSec !== clip.origStart || clip.endSec !== clip.origEnd;
                    return (
                      <div key={clip.id} className={`rounded-2xl border p-3 transition ${activePlaying ? 'bg-[#1C1C21] border-white/30' : clip.enabled ? 'bg-[#16161A] border-white/[0.07] hover:border-white/15' : 'bg-[#131316] border-white/[0.04] opacity-60'}`}>
                        <div className="flex items-center justify-between gap-2">
                          <div onClick={() => { if (!clip.enabled) toggleClip(clip.id); const i = enabledClips.findIndex((e) => e.id === clip.id); if (i >= 0) jumpToClip(i, true); }} className="flex-1 min-w-0 cursor-pointer">
                            <div className="flex items-center gap-2 font-mono text-[11px] tabular-nums text-zinc-400 flex-wrap">
                              {clip.score != null ? (
                                <span className={`px-1.5 py-0.5 rounded-md font-bold ${clip.score >= 70 ? 'bg-emerald-500/20 text-emerald-300' : clip.score >= 60 ? 'bg-white/10 text-white' : 'bg-white/5 text-zinc-400'}`}>{clip.score}</span>
                              ) : <span className="px-1.5 py-0.5 rounded-md bg-white/5 text-zinc-400">manual</span>}
                              <span className="text-white font-bold">{formatTime(clip.startSec)}–{formatTime(clip.endSec)}</span>
                              <span>·</span>
                              <span>{Math.round(clip.endSec - clip.startSec)}s</span>
                              {clip.confidence != null && <><span>·</span><span title="Average speech-recognition confidence">{Math.round(clip.confidence * 100)}% conf</span></>}
                              {clip.lowConf > 0 && <span className="text-amber-300" title="Words the recogniser was unsure about">{clip.lowConf} unsure</span>}
                              {captionEdits[clip.id] && <span className="text-sky-300">edited</span>}
                            </div>
                            <div className="text-xs font-semibold text-zinc-100 truncate mt-0.5">{clip.title}</div>
                          </div>
                          <div className="flex items-center gap-0.5 shrink-0">
                            <button onClick={() => { if (!clip.enabled) toggleClip(clip.id); setTimeout(() => { const i = clips.filter((c) => c.enabled || c.id === clip.id).findIndex((e) => e.id === clip.id); if (i >= 0) jumpToClip(i, false); }, 0); setStudioTab('captions'); }}
                              className="p-1.5 rounded-lg text-zinc-400 hover:text-white hover:bg-white/5 transition" title="Edit captions"><Type className="w-3.5 h-3.5" /></button>
                            <button onClick={() => setEditingClipId(editing ? null : clip.id)} className={`p-1.5 rounded-lg transition ${editing ? 'bg-white text-black' : 'text-zinc-400 hover:text-white hover:bg-white/5'}`} title="Details, trim & pan"><Sliders className="w-3.5 h-3.5" /></button>
                            <button onClick={() => moveClip(idx, -1)} disabled={idx === 0} className="p-1.5 rounded-lg text-zinc-400 hover:text-white hover:bg-white/5 disabled:opacity-25 transition" title="Move up"><ChevronUp className="w-3.5 h-3.5" /></button>
                            <button onClick={() => moveClip(idx, 1)} disabled={idx === clips.length - 1} className="p-1.5 rounded-lg text-zinc-400 hover:text-white hover:bg-white/5 disabled:opacity-25 transition" title="Move down"><ChevronDown className="w-3.5 h-3.5" /></button>
                            <button onClick={() => toggleClip(clip.id)} className={`ml-0.5 w-6 h-6 rounded-lg flex items-center justify-center border transition ${clip.enabled ? 'bg-white border-white text-black' : 'bg-transparent border-white/20 text-transparent hover:border-white/40'}`} title={clip.enabled ? 'Deselect' : 'Select for render'}>
                              <Check className="w-3.5 h-3.5 stroke-[3]" />
                            </button>
                          </div>
                        </div>

                        {editing && (
                          <div className="mt-3 pt-3 border-t border-white/[0.08] space-y-2.5">
                            {clip.score != null && (
                              <div className="space-y-1.5">
                                <div className="grid grid-cols-7 gap-1">
                                  {BREAKDOWN.map((k) => (
                                    <div key={k} className="text-center" title={`${k}: ${clip.breakdown[k] ?? '–'}/100`}>
                                      <div className="h-10 rounded-md bg-[#0D0D0F] border border-white/[0.06] flex items-end overflow-hidden">
                                        <div className="w-full" style={{ height: `${clip.breakdown[k] || 0}%`, backgroundColor: brand.color, opacity: 0.85 }} />
                                      </div>
                                      <div className="text-[9px] text-zinc-500 mt-0.5 capitalize truncate">{k}</div>
                                      <div className="font-mono text-[10px] text-zinc-300">{clip.breakdown[k] ?? '–'}</div>
                                    </div>
                                  ))}
                                </div>
                                {clip.reason && <p className="text-[11px] text-zinc-400 leading-snug">{clip.reason}{clip.heuristic != null && clip.heuristic !== clip.score ? ` Heuristic ${clip.heuristic}, AI-adjusted ${clip.score}.` : ''}</p>}
                                {clip.belowBar && <p className="text-[11px] text-amber-300/90">Below the quality bar (60). Shown so you have options; check it before posting.</p>}
                              </div>
                            )}
                            {clip.text && <p className="text-[11px] text-zinc-500 leading-snug line-clamp-3 select-text">“{clip.text}”</p>}
                            <label className="block text-[11px] text-zinc-400">Title
                              <input type="text" value={clip.title} maxLength={90} onChange={(e) => updateClip(clip.id, { title: e.target.value })}
                                className="mt-1 w-full px-2.5 py-1.5 rounded-xl bg-[#0D0D0F] border border-white/10 text-xs text-white outline-none select-text" />
                            </label>
                            <div className="grid grid-cols-2 gap-2">
                              <label className="text-[11px] text-zinc-400">Start (sec)
                                <input type="number" step="0.1" min="0" value={clip.startSec} onChange={(e) => setTrim(clip, 'startSec', e.target.value)}
                                  className="mt-1 w-full px-2.5 py-1.5 rounded-xl bg-[#0D0D0F] border border-white/10 font-mono text-xs text-white outline-none" />
                              </label>
                              <label className="text-[11px] text-zinc-400">End (sec)
                                <input type="number" step="0.1" value={clip.endSec} onChange={(e) => setTrim(clip, 'endSec', e.target.value)}
                                  className="mt-1 w-full px-2.5 py-1.5 rounded-xl bg-[#0D0D0F] border border-white/10 font-mono text-xs text-white outline-none" />
                              </label>
                            </div>
                            <div className="grid grid-cols-4 gap-1.5">
                              {[['Start −1s', 'startSec', -1], ['Start +1s', 'startSec', 1], ['End −1s', 'endSec', -1], ['End +1s', 'endSec', 1]].map(([l, f, d]) => (
                                <button key={l} onClick={() => setTrim(clip, f, clip[f] + d)} className="h-7 rounded-lg bg-[#18181C] border border-white/[0.06] text-[10px] font-mono text-zinc-300 hover:text-white">{l}</button>
                              ))}
                            </div>
                            {reframe === 'crop' && (
                              <label className="block text-[11px] text-zinc-400">
                                <div className="flex items-center justify-between mb-1"><span>Crop Pan (Left ↔ Right)</span><span className="font-mono text-white">{Math.round((clip.focusX ?? 0.5) * 100)}%</span></div>
                                <input type="range" min="0" max="1" step="0.02" value={clip.focusX ?? 0.5}
                                  onChange={(e) => { const v = Number(e.target.value); updateClip(clip.id, { focusX: v }); smoothFocusRef.current = v; setLiveFocusX(v); }} className="w-full accent-white cursor-pointer" />
                              </label>
                            )}
                            <label className="block text-[11px] text-zinc-400">Description (for posting)
                              <textarea rows={2} value={clip.description} maxLength={500} onChange={(e) => updateClip(clip.id, { description: e.target.value })}
                                className="mt-1 w-full px-2.5 py-1.5 rounded-xl bg-[#0D0D0F] border border-white/10 text-xs text-white outline-none resize-none select-text" />
                            </label>
                            <label className="block text-[11px] text-zinc-400">Hashtags
                              <input type="text" value={clip.hashtags} placeholder="#shorts #podcast" onChange={(e) => updateClip(clip.id, { hashtags: e.target.value })}
                                className="mt-1 w-full px-2.5 py-1.5 rounded-xl bg-[#0D0D0F] border border-white/10 text-xs text-white outline-none select-text" />
                            </label>
                            <div className="flex items-center justify-between pt-0.5">
                              {clip.manual ? (
                                <button onClick={() => deleteClip(clip.id)} className="text-[11px] text-red-400 hover:text-red-300 flex items-center gap-1 font-medium"><Trash2 className="w-3.5 h-3.5" /> Delete</button>
                              ) : trimmed ? (
                                <button onClick={() => updateClip(clip.id, { startSec: clip.origStart, endSec: clip.origEnd })} className="text-[11px] text-zinc-400 hover:text-white flex items-center gap-1 font-medium"><RotateCcw className="w-3.5 h-3.5" /> Reset trim</button>
                              ) : <span />}
                              <button onClick={() => { setEditingClipId(null); if (!clip.enabled) toggleClip(clip.id); setTimeout(() => { const i = clips.filter((c) => c.enabled || c.id === clip.id).findIndex((e) => e.id === clip.id); if (i >= 0) jumpToClip(i, true); }, 0); }}
                                className="px-3.5 py-1.5 rounded-xl bg-white text-black text-xs font-bold">Apply &amp; Play</button>
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
                <div className="shrink-0 grid grid-cols-2 gap-2">
                  <button onClick={handleAiRerank} disabled={aiBusy}
                    className="h-11 rounded-2xl bg-[#1A1A1F] hover:bg-[#232329] border border-white/[0.08] text-xs font-semibold text-zinc-200 flex items-center justify-center gap-1.5 transition disabled:opacity-50"
                    title="One bounded AI call: top 12 excerpts, a few hundred tokens">
                    {aiBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />}
                    <span>{aiBusy ? 'Reranking...' : ai.key ? 'AI Rerank' : 'AI Rerank (add key)'}</span>
                  </button>
                  <button onClick={handleAddManualClip} className="h-11 rounded-2xl bg-[#1A1A1F] hover:bg-[#232329] border border-white/[0.08] text-xs font-semibold text-zinc-200 flex items-center justify-center gap-1.5 transition">
                    <Scissors className="w-3.5 h-3.5" /><span>Manual Clip</span>
                  </button>
                </div>
              </div>
            )}

            {/* ---------------- CAPTIONS */}
            {studioTab === 'captions' && (
              <div className="flex-1 min-h-0 flex flex-col p-3.5 gap-3 overflow-hidden">
                <div className="shrink-0 flex items-center justify-between gap-2">
                  <select value={activeClipIdx} onChange={(e) => jumpToClip(Number(e.target.value), false)}
                    className="flex-1 min-w-0 h-10 px-3 rounded-xl bg-[#18181C] border border-white/[0.08] text-xs font-semibold text-white outline-none truncate">
                    {enabledClips.map((c, i) => <option key={c.id} value={i}>{String(i + 1).padStart(2, '0')} · {c.title} ({formatTime(c.startSec)}–{formatTime(c.endSec)})</option>)}
                  </select>
                  <button onClick={() => setCaptionConfig((c) => ({ ...c, enabled: !c.enabled }))}
                    className={`shrink-0 h-10 px-3 rounded-xl text-xs font-bold transition ${captionConfig.enabled ? 'bg-white text-black' : 'bg-[#1D1D22] text-zinc-400'}`}>
                    {captionConfig.enabled ? 'CC ON' : 'CC OFF'}
                  </button>
                </div>
                <div className="shrink-0 flex items-center gap-1.5">
                  <div className="flex-1 flex items-center gap-1.5 h-9 px-2.5 rounded-xl bg-[#0D0D10] border border-white/[0.08]">
                    <Search className="w-3.5 h-3.5 text-zinc-500 shrink-0" />
                    <input value={findText} onChange={(e) => setFindText(e.target.value)} placeholder="Misheard word" className="w-full bg-transparent outline-none text-xs text-white select-text" />
                  </div>
                  <input value={replaceText} onChange={(e) => setReplaceText(e.target.value)} placeholder="Correct spelling" className="flex-1 h-9 px-2.5 rounded-xl bg-[#0D0D10] border border-white/[0.08] outline-none text-xs text-white select-text" />
                  <button onClick={replaceAll} className="h-9 px-3 rounded-xl bg-[#1A1A1F] border border-white/[0.08] text-[11px] font-semibold text-zinc-200 hover:text-white shrink-0">Replace all</button>
                </div>

                {currentClip ? (
                  <div className="flex-1 min-h-0 overflow-y-auto no-scrollbar space-y-2">
                    {editorLines.length === 0 && (
                      <div className="rounded-2xl border border-white/[0.07] bg-[#151519] p-4 text-xs text-zinc-400 leading-relaxed">
                        No speech was recognised in this clip. Add caption lines by hand, or leave captions off.
                      </div>
                    )}
                    {editorLines.map((line) => {
                      const isNow = line.id === activeLineId;
                      const s = line.words[0]?.start ?? currentClip.startSec;
                      const e = line.words[line.words.length - 1]?.end ?? s;
                      const unsure = line.words.filter((w) => (w.p ?? 1) < 0.6);
                      return (
                        <div key={line.id} className={`rounded-2xl border p-2.5 space-y-2 transition ${isNow ? 'bg-[#1D1D23] border-white/35' : 'bg-[#151519] border-white/[0.07] hover:border-white/15'}`}>
                          <div className="flex items-center justify-between gap-2">
                            <button onClick={() => seekWithinClip(s - currentClip.startSec + 0.02, true)}
                              className="flex items-center gap-1.5 font-mono text-[10px] font-semibold px-2 py-0.5 rounded-lg bg-[#0D0D10] border border-white/[0.08] text-zinc-300 hover:text-white hover:border-white/25 transition" title="Play from this line">
                              <Play className="w-2.5 h-2.5 fill-current" />
                              <span>{formatPrecise(s - currentClip.startSec)} → {formatPrecise(e - currentClip.startSec)}</span>
                            </button>
                            <div className="flex items-center gap-1.5">
                              {unsure.length > 0 && <span className="text-[10px] font-mono text-amber-300" title="Low recogniser confidence: check these">{unsure.length} unsure</span>}
                              {isNow && <span className="text-[10px] font-mono uppercase tracking-wider text-emerald-400">Live</span>}
                              <button onClick={() => removeLine(line)} className="p-1 rounded-lg text-zinc-500 hover:text-red-400 hover:bg-white/5 transition" title="Delete line"><Trash2 className="w-3.5 h-3.5" /></button>
                            </div>
                          </div>
                          <input type="text" value={line.draft ?? line.words.map((w) => w.w).join(' ')}
                            onFocus={() => seekWithinClip(s - currentClip.startSec + 0.02, false)}
                            onChange={(ev) => updateLineText(line, ev.target.value)}
                            onBlur={() => line.draft != null && commitLines(currentClip.id, editorLines.map((l) => (l.id === line.id ? { ...l, draft: undefined } : l)))}
                            className="w-full h-9 px-3 rounded-xl bg-[#0D0D10] border border-white/[0.08] focus:border-white/35 text-xs font-medium text-white outline-none select-text" />
                          <div className="flex flex-wrap gap-1">
                            {line.words.map((w, i) => {
                              const sel = selectedWord && selectedWord.lineId === line.id && selectedWord.idx === i;
                              return (
                                <button key={i} onClick={() => { setSelectedWord(sel ? null : { lineId: line.id, idx: i }); seekWithinClip(w.start - currentClip.startSec + 0.01, false); }}
                                  className={`px-1.5 py-0.5 rounded-md text-[10px] font-mono border transition ${sel ? 'bg-white text-black border-white' : (w.p ?? 1) < 0.6 ? 'border-amber-400/40 text-amber-200 bg-amber-400/10' : 'border-white/[0.06] text-zinc-400 hover:text-white'}`}
                                  title={`${formatPrecise(w.start - currentClip.startSec)}–${formatPrecise(w.end - currentClip.startSec)} · confidence ${Math.round((w.p ?? 1) * 100)}%`}>
                                  {w.w}
                                </button>
                              );
                            })}
                          </div>
                          {selectedWord && selectedWord.lineId === line.id && line.words[selectedWord.idx] && (() => {
                            const w = line.words[selectedWord.idx];
                            return (
                              <div className="grid grid-cols-2 gap-2 pt-1">
                                {['start', 'end'].map((f) => (
                                  <label key={f} className="text-[10px] text-zinc-400 capitalize">{f} (clip time, s)
                                    <div className="mt-1 flex items-center gap-1">
                                      <button onClick={() => setWordTime(line, selectedWord.idx, f, w[f] - 0.05)} className="h-7 w-7 rounded-lg bg-[#18181C] border border-white/[0.06] text-zinc-300">−</button>
                                      <input type="number" step="0.01" value={(w[f] - currentClip.startSec).toFixed(2)}
                                        onChange={(ev) => setWordTime(line, selectedWord.idx, f, Number(ev.target.value) + currentClip.startSec)}
                                        className="flex-1 min-w-0 h-7 px-2 rounded-lg bg-[#0D0D10] border border-white/10 font-mono text-[11px] text-white outline-none" />
                                      <button onClick={() => setWordTime(line, selectedWord.idx, f, w[f] + 0.05)} className="h-7 w-7 rounded-lg bg-[#18181C] border border-white/[0.06] text-zinc-300">+</button>
                                    </div>
                                  </label>
                                ))}
                              </div>
                            );
                          })()}
                        </div>
                      );
                    })}
                    <p className="text-[10px] text-zinc-600 leading-relaxed px-1">
                      Captions come from automatic speech recognition. Names, numbers and jargon are the usual mistakes—amber words are ones the recogniser was unsure about. Typing a different number of words re-spreads that line's timing.
                    </p>
                  </div>
                ) : (
                  <div className="flex-1 flex items-center justify-center text-xs text-zinc-500">Select a clip to edit its captions</div>
                )}

                {currentClip && (
                  <div className="shrink-0 flex gap-2">
                    <button onClick={addLine} className="flex-1 h-11 rounded-2xl bg-white hover:bg-zinc-200 text-black text-xs font-bold flex items-center justify-center gap-1.5 transition">
                      <Plus className="w-3.5 h-3.5" /><span>Add Caption Line</span>
                    </button>
                    {captionEdits[currentClip.id] && (
                      <button onClick={resetCaptions} title="Back to the transcript" className="h-11 px-3 rounded-2xl bg-[#1A1A1F] hover:bg-[#232329] border border-white/[0.08] text-xs font-semibold text-zinc-200 flex items-center justify-center gap-1.5 transition">
                        <RotateCcw className="w-3.5 h-3.5" />
                      </button>
                    )}
                    <button onClick={() => { downloadTextFile(srtText(srtCues()), 'clipforge-captions.srt'); notify('Downloaded .SRT'); }}
                      className="h-11 px-4 rounded-2xl bg-[#1A1A1F] hover:bg-[#232329] border border-white/[0.08] text-xs font-semibold text-zinc-200 flex items-center justify-center gap-1.5 transition">
                      <FileText className="w-3.5 h-3.5" /><span>.SRT</span>
                    </button>
                  </div>
                )}
              </div>
            )}

            {/* ---------------- BRAND & STYLE */}
            {studioTab === 'style' && (
              <div className="flex-1 min-h-0 overflow-y-auto no-scrollbar p-3.5 space-y-4">
                <div className="space-y-2">
                  <Label right={
                    <button onClick={() => setCaptionConfig((c) => ({ ...c, enabled: !c.enabled }))}
                      className={`px-2.5 py-0.5 rounded-lg text-[10px] font-mono font-bold ${captionConfig.enabled ? 'bg-emerald-500/20 text-emerald-300' : 'bg-white/5 text-zinc-500'}`}>
                      {captionConfig.enabled ? 'ENABLED' : 'HIDDEN'}
                    </button>
                  }>Caption Style</Label>
                  <div className="grid grid-cols-2 gap-2">
                    {CAPTION_STYLES.map((st) => (
                      <button key={st.id} onClick={() => setCaptionConfig((c) => ({ ...c, style: st.id }))}
                        className={`p-3 rounded-2xl border text-left transition ${styleId(captionConfig.style) === st.id ? 'bg-white text-black border-white' : 'bg-[#18181C] text-zinc-200 border-white/[0.06] hover:border-white/20'}`}>
                        <div className="text-xs font-bold">{st.name}</div>
                        <div className="text-[10px] opacity-70 mt-0.5">{st.desc}</div>
                      </button>
                    ))}
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-2.5">
                  <div className="space-y-1.5">
                    <Label>Position</Label>
                    <Seg options={['top', 'center', 'bottom'].map((p) => ({ id: p, label: p[0].toUpperCase() + p.slice(1) }))} value={captionConfig.position} onChange={(p) => setCaptionConfig((c) => ({ ...c, position: p }))} />
                  </div>
                  <div className="space-y-1.5">
                    <Label>Size</Label>
                    <Seg mono options={[{ id: 'sm', label: 'S' }, { id: 'md', label: 'M' }, { id: 'lg', label: 'L' }]} value={captionConfig.size} onChange={(s) => setCaptionConfig((c) => ({ ...c, size: s }))} />
                  </div>
                </div>
                <div className="space-y-2">
                  <Label>Highlight &amp; Accent Colour</Label>
                  <div className="flex items-center gap-2 flex-wrap">
                    {ACCENT_SWATCHES.map((hex) => (
                      <button key={hex} onClick={() => setBrand((b) => ({ ...b, color: hex }))} style={{ backgroundColor: hex }} title={hex}
                        className={`w-8 h-8 rounded-xl border-2 transition ${brand.color.toUpperCase() === hex ? 'border-white scale-110' : 'border-transparent opacity-75 hover:opacity-100'}`} />
                    ))}
                    <label className="h-8 px-2 rounded-xl bg-[#18181C] border border-white/[0.08] flex items-center gap-1.5 text-[11px] font-mono text-zinc-300 cursor-pointer">
                      <input type="color" value={brand.color} onChange={(e) => setBrand((b) => ({ ...b, color: e.target.value.toUpperCase() }))} className="w-5 h-5 bg-transparent border-0 p-0 cursor-pointer" />
                      {brand.color.toUpperCase()}
                    </label>
                  </div>
                </div>
                <div className="space-y-2">
                  <Label>Reframe</Label>
                  <div className="grid grid-cols-3 gap-2">
                    {REFRAMES.map((r) => (
                      <button key={r.id} onClick={() => setReframe(r.id)} className={`p-2.5 rounded-2xl border text-left transition ${reframe === r.id ? 'bg-white text-black border-white' : 'bg-[#18181C] text-zinc-200 border-white/[0.06] hover:border-white/20'}`}>
                        <div className="text-[11px] font-bold">{r.name}</div>
                        <div className="text-[10px] opacity-70 mt-0.5 leading-snug">{r.desc}</div>
                      </button>
                    ))}
                  </div>
                  {reframe === 'track' && <p className="text-[10px] text-zinc-500 leading-relaxed">The preview follows motion and skin tones. The render uses OpenCV face detection with a steady, dead-zone camera; on crowd or archive footage it may hold a centre-ish framing.</p>}
                </div>
                <div className="space-y-2">
                  <Label>Brand Identity</Label>
                  <input type="text" value={brand.name} maxLength={32} onChange={(e) => setBrand((b) => ({ ...b, name: e.target.value }))} placeholder="@yourbrand"
                    className="w-full h-10 px-3 rounded-xl bg-[#18181C] border border-white/[0.08] focus:border-white/30 text-xs font-semibold text-white outline-none select-text" />
                </div>
                <div className="space-y-2">
                  <Label>Watermark Position &amp; Layers</Label>
                  <div className="grid grid-cols-4 gap-1.5">
                    {WATERMARK_CORNERS.map((c) => (
                      <button key={c.id} onClick={() => setBrand((b) => ({ ...b, watermarkPos: c.id }))}
                        className={`h-9 rounded-xl text-xs font-semibold transition ${brand.watermarkPos === c.id ? 'bg-white text-black' : 'bg-[#18181C] text-zinc-400 hover:text-white border border-white/[0.06]'}`}>{c.label}</button>
                    ))}
                  </div>
                  <div className="grid grid-cols-3 gap-1.5 pt-1">
                    {[{ key: 'showWatermark', label: 'Watermark' }, { key: 'showChapterTag', label: 'Chapters' }, { key: 'showProgressBar', label: 'Progress' }].map((o) => (
                      <button key={o.key} onClick={() => setBrand((b) => ({ ...b, [o.key]: !b[o.key] }))}
                        className={`h-9 rounded-xl text-xs font-semibold border transition ${brand[o.key] ? 'bg-white/10 border-white/25 text-white' : 'bg-[#151519] border-white/[0.05] text-zinc-500'}`}>{o.label}</button>
                    ))}
                  </div>
                  <p className="text-[10px] text-zinc-500">All layers are burned into the rendered MP4 exactly as previewed.</p>
                </div>
              </div>
            )}
          </aside>
        </main>
      )}

      {/* ================================================================ EXPORT */}
      {flow === 'export' && (
        <main className="flex-1 min-h-0 p-3 sm:p-4 grid grid-cols-1 lg:grid-cols-12 gap-3 sm:gap-4 overflow-y-auto lg:overflow-hidden">
          <section className="lg:col-span-5 min-h-[520px] lg:min-h-0 rounded-[28px] bg-[#111114] border border-white/[0.08] p-3.5 flex flex-col gap-3 overflow-hidden">
            <div className="shrink-0 flex items-center justify-between">
              <div className="flex items-center gap-2 text-xs font-bold text-white"><Eye className="w-3.5 h-3.5 text-emerald-400" /><span>Pre-Render Preview</span></div>
              <span className="font-mono text-[11px] text-zinc-400">{aspectId} · {enabledClips.length} clips</span>
            </div>
            {renderLiveMonitor(true)}
            <div className="shrink-0 flex items-center justify-between gap-2 pt-2 border-t border-white/[0.06]">
              <div className="flex items-center gap-1.5">{transportButtons(true)}</div>
              <div className="text-right min-w-0">
                <div className="text-[11px] font-semibold text-white truncate max-w-[180px]">{currentClip?.title || 'Ready'}</div>
                <div className="font-mono text-[10px] text-zinc-400">Clip {activeClipIdx + 1}/{enabledClips.length} · {formatTime(compiledElapsedSec)}/{formatTime(totalCompiledSec)}</div>
              </div>
            </div>
          </section>

          <section className="lg:col-span-7 min-h-0 rounded-[28px] bg-[#121215] border border-white/[0.09] p-5 flex flex-col gap-4 overflow-y-auto no-scrollbar">
            <div className="flex items-center justify-between gap-3">
              <div>
                <h2 className="text-lg font-bold text-white tracking-tight">Render Clips</h2>
                <p className="text-xs text-zinc-400 mt-0.5">
                  {enabledClips.length} clips · {formatTime(totalCompiledSec)} · {REFRAMES.find((r) => r.id === reframe)?.name} · {aspectId === '9:16' ? '1080×1920' : aspectId === '1:1' ? '1080×1080' : '1920×1080'} H.264/AAC
                </p>
              </div>
              <button onClick={() => { setStudioTab('captions'); setFlow('studio'); }} className="h-9 px-3.5 rounded-xl bg-[#1A1A1F] hover:bg-[#23232A] border border-white/[0.08] text-xs font-semibold text-zinc-200 flex items-center gap-1.5 transition">
                <Type className="w-3.5 h-3.5" /><span>Edit Captions</span>
              </button>
            </div>

            {project?.demo ? (
              <div className="rounded-2xl bg-[#18181D] border border-white/12 p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="flex items-start gap-2.5">
                  <Server className="w-4 h-4 text-zinc-300 shrink-0 mt-0.5" />
                  <div className="text-xs text-zinc-300 leading-relaxed"><span className="font-bold text-white">This is the demo.</span> Rendering MP4s runs on the ClipForge engine on your computer. Captions for the demo can still be downloaded below.</div>
                </div>
                <button onClick={() => setFlow('connect')} className="shrink-0 h-9 px-3.5 rounded-xl bg-white hover:bg-zinc-200 text-black text-xs font-bold flex items-center justify-center gap-1.5 transition"><Terminal className="w-3.5 h-3.5" /><span>Connect Engine</span></button>
              </div>
            ) : !engine.online ? (
              <div className="rounded-2xl bg-red-500/10 border border-red-500/25 p-3.5 flex items-center gap-2.5 text-xs text-red-200"><AlertCircle className="w-4 h-4 text-red-400 shrink-0" /><span>The engine is offline. Start it again to render; your edits are kept in this browser.</span></div>
            ) : null}

            {rendering && job.render && (
              <div className="rounded-2xl bg-[#18181D] border border-white/15 p-3.5 space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-white truncate pr-4">{job.message}</span>
                  <span className="font-mono text-sm font-bold text-white tabular-nums">{Math.round(job.progress)}%</span>
                </div>
                <div className="w-full h-2 rounded-full bg-white/10 overflow-hidden"><div className="h-full bg-white transition-all duration-300" style={{ width: `${job.progress}%` }} /></div>
                <div className="space-y-1.5 pt-1">
                  {job.render.clips.map((c) => (
                    <div key={c.id} className="flex items-center gap-2.5 text-[11px]">
                      <span className="w-5 font-mono text-zinc-500">{String(c.n).padStart(2, '0')}</span>
                      <span className="flex-1 truncate text-zinc-300">{c.title}{c.label ? ` · ${c.label}` : ''}</span>
                      <div className="w-24 h-1 rounded-full bg-white/10 overflow-hidden"><div className={`h-full ${c.status === 'done' ? 'bg-emerald-400' : 'bg-white'}`} style={{ width: `${c.progress}%` }} /></div>
                      <span className="w-12 text-right font-mono text-zinc-400">{c.status === 'done' ? 'done' : c.status === 'rendering' ? `${Math.round(c.progress)}%` : 'queued'}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
            {job && project && job.id === project.jobId && job.status === 'error' && job.error && (
              <div className="rounded-2xl bg-red-500/10 border border-red-500/25 p-3.5 flex items-start gap-2.5 text-xs text-red-200">
                <AlertCircle className="w-4 h-4 text-red-400 shrink-0 mt-0.5" /><span>{job.error.message}{job.error.hint ? <span className="block text-red-200/70 mt-1">{job.error.hint}</span> : null}</span>
              </div>
            )}

            {!project?.demo && (
              <button onClick={() => setCompileCut((v) => !v)} className={`px-4 py-2.5 rounded-2xl border flex items-center justify-between text-left transition ${compileCut ? 'bg-[#18181D] border-emerald-500/35 text-white' : 'bg-[#18181D] border-white/[0.06] text-zinc-400'}`}>
                <div className="flex items-center gap-2.5">
                  <Film className={`w-4 h-4 ${compileCut ? 'text-emerald-400' : 'text-zinc-500'}`} />
                  <div><div className="text-xs font-bold">Also join into one compiled video</div><div className="text-[10px] text-zinc-400">Back-to-back cut of the selected clips, in your order</div></div>
                </div>
                <span className={`px-2 py-0.5 rounded-lg font-mono text-[10px] font-bold ${compileCut ? 'bg-emerald-500/20 text-emerald-300' : 'bg-white/5 text-zinc-500'}`}>{compileCut ? 'ON' : 'OFF'}</span>
              </button>
            )}

            {rendering ? (
              <button onClick={handleCancelRender} className="w-full h-12 shrink-0 rounded-2xl bg-[#1E1E24] hover:bg-[#282830] border border-white/15 text-white font-bold text-sm flex items-center justify-center gap-2 transition">
                <Square className="w-4 h-4 fill-current" /><span>Cancel Render</span>
              </button>
            ) : (
              <button onClick={handleStartRender} disabled={!enabledClips.length || (!project?.demo && !engine.online)}
                className="w-full h-12 shrink-0 rounded-2xl bg-white hover:bg-zinc-200 text-black disabled:opacity-40 font-bold text-sm flex items-center justify-center gap-2 transition active:scale-[0.99]">
                <Download className="w-4 h-4" />
                <span>{project?.demo ? 'Connect the Engine to Render' : results.length ? `Render ${enabledClips.length} Clips Again` : `Render ${enabledClips.length} Clips`}</span>
              </button>
            )}

            {results.length > 0 && !rendering && (
              <div className="space-y-2.5">
                <div className="flex items-center justify-between">
                  <Label>Results</Label>
                  {job.zip && (
                    <a href={`${engine.base}/api/jobs/${project.jobId}/zip`} className="h-9 px-3.5 rounded-xl bg-white hover:bg-zinc-200 text-black text-xs font-bold flex items-center gap-1.5 transition">
                      <Package className="w-3.5 h-3.5" /><span>Download ZIP</span>
                    </a>
                  )}
                </div>
                {job.compiled && (
                  <div className="rounded-2xl bg-emerald-500/10 border border-emerald-500/25 p-3 flex items-center justify-between gap-3">
                    <div className="flex items-center gap-3 min-w-0">
                      <CheckCircle2 className="w-5 h-5 text-emerald-400 shrink-0" />
                      <div className="min-w-0"><div className="text-xs font-bold text-white truncate">Compiled cut · {job.compiled.file}</div><div className="text-[11px] text-emerald-300/80 font-mono">{job.compiled.width}×{job.compiled.height} · {formatTime(job.compiled.duration)} · {formatFileSize(job.compiled.size)}</div></div>
                    </div>
                    <a href={fileUrl(job.compiled.file, true)} download className="shrink-0 px-3.5 py-2 rounded-xl bg-white text-black text-xs font-bold hover:bg-zinc-200 transition">MP4</a>
                  </div>
                )}
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
                  {results.map((r) => (
                    <div key={r.file} className="rounded-2xl bg-[#16161A] border border-white/[0.07] overflow-hidden flex flex-col">
                      <video src={fileUrl(r.file)} poster={fileUrl(r.thumb)} controls preload="none" playsInline className="w-full bg-black" style={{ aspectRatio: `${r.width} / ${r.height}` }} />
                      <div className="p-2.5 space-y-1.5 flex-1 flex flex-col">
                        <div className="text-[11px] font-semibold text-white leading-snug line-clamp-2">{String(r.n).padStart(2, '0')} · {r.title}</div>
                        <div className="font-mono text-[10px] text-zinc-500">{r.width}×{r.height} · {r.duration.toFixed(1)}s · {formatFileSize(r.size)}{r.score != null ? ` · ${r.score}` : ''}</div>
                        {r.reframe_note && <div className="text-[10px] text-amber-300/90 leading-snug">{r.reframe_note}</div>}
                        <div className="grid grid-cols-3 gap-1 pt-1 mt-auto">
                          <a href={fileUrl(r.file, true)} download className="h-7 rounded-lg bg-white text-black text-[10px] font-bold flex items-center justify-center">MP4</a>
                          <a href={fileUrl(r.srt, true)} download className="h-7 rounded-lg bg-[#1D1D23] border border-white/[0.08] text-zinc-200 text-[10px] font-semibold flex items-center justify-center">SRT</a>
                          <a href={fileUrl(r.txt, true)} download className="h-7 rounded-lg bg-[#1D1D23] border border-white/[0.08] text-zinc-200 text-[10px] font-semibold flex items-center justify-center">TXT</a>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="grid grid-cols-2 gap-2 shrink-0">
              <button onClick={() => { downloadTextFile(srtText(srtCues()), 'clipforge-captions.srt'); notify('Downloaded .SRT'); }}
                className="h-10 rounded-xl bg-[#19191E] hover:bg-[#23232A] border border-white/[0.08] text-xs font-semibold text-zinc-200 flex items-center justify-center gap-1.5 transition">
                <FileText className="w-3.5 h-3.5 text-zinc-400" /><span>All captions .SRT</span>
              </button>
              <button onClick={() => { downloadTextFile(vttText(srtCues()), 'clipforge-captions.vtt'); notify('Downloaded .VTT'); }}
                className="h-10 rounded-xl bg-[#19191E] hover:bg-[#23232A] border border-white/[0.08] text-xs font-semibold text-zinc-200 flex items-center justify-center gap-1.5 transition">
                <FileText className="w-3.5 h-3.5 text-zinc-400" /><span>All captions .VTT</span>
              </button>
            </div>

            <div className="space-y-2 shrink-0">
              <Label right={<span className="text-[10px] font-mono text-zinc-500 normal-case">{engine.health?.settings?.posts_per_day || 1}/day at {engine.health?.settings?.post_time || '18:00'} · change in Settings</span>}>
                <span className="flex items-center gap-1.5"><CalendarClock className="w-3.5 h-3.5" />Posting Schedule</span>
              </Label>
              <div className="rounded-2xl bg-[#0B0B0D] border border-white/[0.07] overflow-hidden">
                {scheduleRows.slice(0, 12).map((r, i) => (
                  <div key={i} className="flex items-center gap-3 px-3 py-2 border-b border-white/[0.05] last:border-0 text-[11px]">
                    <span className="font-mono text-zinc-400 w-32 shrink-0">{r.at}</span>
                    <span className="flex-1 truncate text-zinc-200">{r.title}</span>
                    <span className="font-mono text-zinc-500">{formatTime(r.duration)}</span>
                  </div>
                ))}
                {!scheduleRows.length && <div className="px-3 py-3 text-[11px] text-zinc-500">Select clips to plan posts.</div>}
              </div>
              <div className="grid grid-cols-2 gap-2">
                <button onClick={async () => { try { await navigator.clipboard.writeText(scheduleCsv); notify('Schedule CSV copied'); } catch { notify('Clipboard unavailable', 'err'); } }}
                  className="h-10 rounded-xl bg-white hover:bg-zinc-200 text-black text-xs font-bold flex items-center justify-center gap-1.5 transition"><Copy className="w-3.5 h-3.5" /><span>Copy CSV</span></button>
                <button onClick={() => { downloadTextFile(scheduleCsv, 'schedule.csv', 'text/csv;charset=utf-8'); notify('Downloaded schedule.csv'); }}
                  className="h-10 rounded-xl bg-[#19191E] hover:bg-[#23232A] border border-white/[0.08] text-xs font-semibold text-zinc-200 flex items-center justify-center gap-1.5 transition"><Download className="w-3.5 h-3.5 text-zinc-400" /><span>Download .CSV</span></button>
              </div>
              <p className="text-[10px] text-zinc-500 leading-relaxed">The ZIP holds every clip, thumbnails, .srt/.txt captions, titles and this schedule. ClipForge doesn't post for you: import the CSV into Postiz or your scheduler of choice.</p>
            </div>
          </section>
        </main>
      )}

      {/* ================================================================ LIBRARY */}
      {flow === 'library' && (
        <main className="flex-1 min-h-0 p-4 sm:p-6 overflow-y-auto">
          <div className="max-w-4xl mx-auto space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-lg font-bold text-white tracking-tight">Library</h2>
                <p className="text-xs text-zinc-400 mt-0.5">Jobs saved by your engine. They survive restarts; interrupted work resumes.</p>
              </div>
              <button onClick={loadLibrary} disabled={!engine.online} className="h-9 px-3.5 rounded-xl bg-[#1A1A1F] hover:bg-[#23232A] border border-white/[0.08] text-xs font-semibold text-zinc-200 flex items-center gap-1.5 transition disabled:opacity-40">
                <RefreshCw className="w-3.5 h-3.5" /><span>Refresh</span>
              </button>
            </div>
            {!engine.online ? (
              <div className="rounded-[28px] bg-[#121215] border border-white/[0.09] p-8 text-center space-y-3">
                <Server className="w-6 h-6 text-zinc-500 mx-auto" />
                <p className="text-sm text-zinc-300">Your library lives on the engine. Connect it to see your jobs.</p>
                <button onClick={() => setFlow('connect')} className="h-10 px-4 rounded-xl bg-white text-black text-xs font-bold">Connect Engine</button>
              </div>
            ) : library === null ? (
              <div className="flex items-center justify-center py-16"><Loader2 className="w-5 h-5 text-zinc-500 animate-spin" /></div>
            ) : library.length === 0 ? (
              <div className="rounded-[28px] bg-[#121215] border border-white/[0.09] p-8 text-center space-y-3">
                <Archive className="w-6 h-6 text-zinc-500 mx-auto" />
                <p className="text-sm text-zinc-300">No jobs yet.</p>
                <button onClick={() => setFlow('home')} className="h-10 px-4 rounded-xl bg-white text-black text-xs font-bold">Clip a Video</button>
              </div>
            ) : (
              <div className="space-y-2">
                {library.map((j) => {
                  const active = ACTIVE.includes(j.status) || j.status === 'rendering';
                  const badge = { done: 'bg-emerald-500/20 text-emerald-300', ready: 'bg-white/10 text-white', error: 'bg-red-500/15 text-red-300', cancelled: 'bg-white/5 text-zinc-400' }[j.status] || 'bg-sky-500/15 text-sky-300';
                  return (
                    <div key={j.id} className="rounded-2xl bg-[#121215] border border-white/[0.08] hover:border-white/15 p-3 flex items-center gap-3 transition">
                      <div className="w-12 h-[84px] sm:w-14 sm:h-[100px] rounded-xl bg-[#1A1A1F] overflow-hidden shrink-0 flex items-center justify-center">
                        {j.thumb ? <img src={`${engine.base}/api/jobs/${j.id}/files/${encodeURIComponent(j.thumb)}`} alt="" className="w-full h-full object-cover" /> : <Film className="w-4 h-4 text-zinc-600" />}
                      </div>
                      <div className="flex-1 min-w-0 space-y-1">
                        <div className="text-sm font-semibold text-white truncate">{j.title}</div>
                        <div className="flex items-center gap-2 flex-wrap font-mono text-[11px] text-zinc-400">
                          <span className={`px-1.5 py-0.5 rounded-md uppercase text-[10px] font-bold ${badge}`}>{j.status}</span>
                          {j.duration ? <span>{formatTime(j.duration)} source</span> : null}
                          <span>{j.candidates} moments</span>
                          <span>{j.rendered} rendered</span>
                          <span>{timeAgo(j.created)}</span>
                        </div>
                        {active && (
                          <div className="flex items-center gap-2">
                            <div className="flex-1 h-1 rounded-full bg-white/10 overflow-hidden max-w-xs"><div className="h-full bg-white" style={{ width: `${j.progress}%` }} /></div>
                            <span className="text-[10px] text-zinc-500 truncate">{j.message}</span>
                          </div>
                        )}
                        {j.status === 'error' && <div className="text-[11px] text-red-300/80 truncate">{j.message}</div>}
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <button onClick={() => openJobFromLibrary(j)} className="h-9 px-3.5 rounded-xl bg-white hover:bg-zinc-200 text-black text-xs font-bold transition">Open</button>
                        <button onClick={() => setConfirmDelete(j)} className="h-9 w-9 rounded-xl bg-[#1C1C22] hover:bg-red-500/20 border border-white/[0.08] text-zinc-400 hover:text-red-300 flex items-center justify-center transition" title="Delete job"><Trash2 className="w-3.5 h-3.5" /></button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </main>
      )}

      {/* ================================================================ SETTINGS */}
      {flow === 'settings' && (
        <main className="flex-1 min-h-0 p-4 sm:p-6 overflow-y-auto">
          <div className="max-w-3xl mx-auto space-y-4">
            <div>
              <h2 className="text-lg font-bold text-white tracking-tight">Settings</h2>
              <p className="text-xs text-zinc-400 mt-0.5">Engine defaults are stored on the engine. AI keys stay in this browser only.</p>
            </div>
            <div className="rounded-[28px] bg-[#121215] border border-white/[0.09] p-5 space-y-3">
              <Label right={<span className={`font-mono normal-case ${engine.online ? 'text-emerald-400' : 'text-red-400'}`}>{engine.online ? 'connected' : 'offline'}</span>}>Engine</Label>
              <div className="flex gap-2">
                <input value={engineDraft || engine.base} onChange={(e) => setEngineDraft(e.target.value)} className="flex-1 h-10 px-3 rounded-xl bg-[#18181C] border border-white/[0.08] font-mono text-xs text-white outline-none select-text" />
                <button onClick={async () => { const ok = await connect(engineDraft || engine.base); notify(ok ? 'Engine connected' : "Can't reach that engine", ok ? 'ok' : 'err'); }} className="h-10 px-4 rounded-xl bg-white text-black text-xs font-bold">Connect</button>
              </div>
              {engine.health && (
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                  {[
                    ['FFmpeg', engine.health.ffmpeg ? engine.health.ffmpeg_source : 'missing'],
                    ['yt-dlp', engine.health.yt_dlp || 'missing'],
                    ['Whisper', engine.health.faster_whisper || 'missing'],
                    ['JS runtime', engine.health.js_runtime || 'none'],
                    ['Face tracking', engine.health.face_tracking ? 'OpenCV' : 'off'],
                    ['Free disk', `${engine.health.disk_free_gb} GB`],
                    ['Upload limit', `${engine.health.max_upload_mb} MB`],
                    ['Version', engine.health.version],
                  ].map(([k, v]) => (
                    <div key={k} className="rounded-xl bg-[#18181D] border border-white/[0.06] p-2.5">
                      <div className="text-[10px] text-zinc-500">{k}</div>
                      <div className="font-mono text-xs text-white truncate">{String(v)}</div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {engine.online && settingsDraft && (
              <div className="rounded-[28px] bg-[#121215] border border-white/[0.09] p-5 space-y-4">
                <Label>Engine Defaults</Label>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {[
                    ['whisper_model', 'Speech model', [['tiny', 'tiny · fastest'], ['base', 'base · balanced'], ['small', 'small · more accurate'], ['medium', 'medium · slow on CPU'], ['large-v3', 'large-v3 · slowest']]],
                    ['download_quality', 'Download quality', [[480, '480p'], [720, '720p'], [1080, '1080p']]],
                    ['render_preset', 'Encoder speed', [['veryfast', 'veryfast'], ['faster', 'faster'], ['medium', 'medium · smaller files']]],
                    ['reframe', 'Default reframe', REFRAMES.map((r) => [r.id, r.name])],
                    ['caption_style', 'Default caption style', CAPTION_STYLES.map((c) => [c.id, c.name])],
                    ['posts_per_day', 'Posts per day', [[1, '1'], [2, '2'], [3, '3'], [4, '4']]],
                  ].map(([key, label, opts]) => (
                    <label key={key} className="text-[11px] text-zinc-400">{label}
                      <select value={key === 'caption_style' ? styleId(settingsDraft[key]) : settingsDraft[key]}
                        onChange={(e) => setSettingsDraft((s) => ({ ...s, [key]: typeof opts[0][0] === 'number' ? Number(e.target.value) : e.target.value }))}
                        className="mt-1 w-full h-10 px-3 rounded-xl bg-[#18181C] border border-white/[0.08] text-xs text-white outline-none">
                        {opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                      </select>
                    </label>
                  ))}
                  <label className="text-[11px] text-zinc-400">Language
                    <input value={settingsDraft.language} onChange={(e) => setSettingsDraft((s) => ({ ...s, language: e.target.value }))} placeholder="auto, en, es, de…"
                      className="mt-1 w-full h-10 px-3 rounded-xl bg-[#18181C] border border-white/[0.08] text-xs text-white outline-none select-text" />
                  </label>
                  <label className="text-[11px] text-zinc-400">First post time
                    <input type="time" value={settingsDraft.post_time} onChange={(e) => setSettingsDraft((s) => ({ ...s, post_time: e.target.value }))}
                      className="mt-1 w-full h-10 px-3 rounded-xl bg-[#18181C] border border-white/[0.08] text-xs text-white outline-none" />
                  </label>
                </div>
                <button onClick={() => setSettingsDraft((s) => ({ ...s, scene_detect: !s.scene_detect }))}
                  className={`w-full px-4 py-2.5 rounded-2xl border flex items-center justify-between text-left transition ${settingsDraft.scene_detect ? 'bg-[#18181D] border-emerald-500/35 text-white' : 'bg-[#18181D] border-white/[0.06] text-zinc-400'}`}>
                  <div><div className="text-xs font-bold">Scene-change detection</div><div className="text-[10px] text-zinc-400">Helps clips start on a cut and scores footage with little speech</div></div>
                  <span className={`px-2 py-0.5 rounded-lg font-mono text-[10px] font-bold ${settingsDraft.scene_detect ? 'bg-emerald-500/20 text-emerald-300' : 'bg-white/5 text-zinc-500'}`}>{settingsDraft.scene_detect ? 'ON' : 'OFF'}</span>
                </button>
                <button onClick={saveSettings} className="w-full h-11 rounded-2xl bg-white hover:bg-zinc-200 text-black text-xs font-bold transition">Save Engine Defaults</button>
              </div>
            )}

            <div className="rounded-[28px] bg-[#121215] border border-white/[0.09] p-5 space-y-3">
              <Label right={<span className="font-mono normal-case text-zinc-300">{usage.calls} calls · {usage.tokens.toLocaleString()} tokens</span>}>AI (optional)</Label>
              <p className="text-xs text-zinc-400 leading-relaxed">
                Without AI, moments are ranked by local heuristics—free and offline. With a key, each job makes exactly one call with short excerpts of the top 12 candidates
                (typically 1,000–2,000 tokens) to rerank them and write titles. If the call fails, ClipForge keeps the local ranking and tells you.
              </p>
              <button onClick={openKeyModal} className="h-10 px-4 rounded-xl bg-white text-black text-xs font-bold flex items-center gap-1.5"><Key className="w-3.5 h-3.5" />{ai.key ? `Manage ${PROVIDERS[ai.provider]?.name} key` : 'Add a key'}</button>
              <button onClick={() => { setUsage({ calls: 0, tokens: 0 }); store.set('cf_usage', { calls: 0, tokens: 0 }); }} className="text-[11px] text-zinc-500 hover:text-white underline underline-offset-4 block">Reset usage counter</button>
            </div>
          </div>
        </main>
      )}

      {/* ================================================================ CONNECT */}
      {flow === 'connect' && (
        <main className="flex-1 min-h-0 p-4 sm:p-6 overflow-y-auto flex items-start sm:items-center justify-center">
          <div className="w-full max-w-xl rounded-[28px] bg-[#121215] border border-white/[0.09] p-6 space-y-5 shadow-2xl">
            <div className="flex items-start gap-3">
              <div className="w-10 h-10 rounded-xl bg-white/10 flex items-center justify-center shrink-0"><Server className="w-5 h-5 text-white" /></div>
              <div>
                <h2 className="text-base font-bold text-white">{engine.online ? 'Engine connected' : 'Connect the ClipForge engine'}</h2>
                <p className="text-xs text-zinc-400 mt-1 leading-relaxed">
                  Downloading, transcribing and rendering video needs FFmpeg, yt-dlp and a speech model—work a browser tab can't do.
                  The engine runs on your own computer (CPU is fine) and this page talks to it at <span className="font-mono text-zinc-200">{engine.base}</span>.
                </p>
              </div>
            </div>
            <div className="space-y-2">
              {[
                ['Windows', 'git clone https://github.com/hqmdtbmw/clipforge && cd clipforge && start.bat'],
                ['macOS / Linux', 'git clone https://github.com/hqmdtbmw/clipforge && cd clipforge && ./start.sh'],
                ['Docker', 'docker build -t clipforge . && docker run --rm -p 127.0.0.1:8766:8766 -v clipforge-data:/app/data clipforge'],
              ].map(([k, cmd]) => (
                <div key={k} className="rounded-2xl bg-[#0B0B0D] border border-white/[0.07] p-3 space-y-1.5">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-semibold text-zinc-300">{k}</span>
                    <button onClick={async () => { try { await navigator.clipboard.writeText(cmd); notify('Command copied'); } catch { notify('Clipboard unavailable', 'err'); } }} className="text-[10px] text-zinc-500 hover:text-white flex items-center gap-1"><Copy className="w-3 h-3" />Copy</button>
                  </div>
                  <pre className="font-mono text-[10px] text-zinc-400 whitespace-pre-wrap break-all select-text">{cmd}</pre>
                </div>
              ))}
              <p className="text-[10px] text-zinc-500 leading-relaxed">The first start installs Python packages and downloads the speech model (about 150 MB). Then open <span className="font-mono">http://127.0.0.1:8766</span>, or keep using this page.</p>
              {location.hostname.endsWith('github.io') && (
                <p className="text-[10px] text-amber-300/90 leading-relaxed">Engine already running? Your browser may be blocking this public page from reaching your computer. In Chrome or Edge, allow <span className="font-semibold">local network access</span> when asked (or via the site-settings icon in the address bar), then press Retry. Simplest: open <a href="http://127.0.0.1:8766" className="underline font-mono">http://127.0.0.1:8766</a>, the same interface served by the engine.</p>
              )}
            </div>
            <div className="flex gap-2">
              <input value={engineDraft || engine.base} onChange={(e) => setEngineDraft(e.target.value)} className="flex-1 h-11 px-3 rounded-2xl bg-[#18181C] border border-white/[0.08] font-mono text-xs text-white outline-none select-text" />
              <button onClick={async () => { const ok = await connect(engineDraft || engine.base); notify(ok ? 'Engine connected' : 'Still no engine at that address', ok ? 'ok' : 'err'); if (ok) setFlow('home'); }}
                className="h-11 px-4 rounded-2xl bg-white hover:bg-zinc-200 text-black text-xs font-bold flex items-center gap-1.5"><RefreshCw className="w-3.5 h-3.5" />Retry</button>
            </div>
            <button onClick={openSample} className="w-full h-11 rounded-2xl bg-[#18181D] hover:bg-[#222229] border border-white/[0.08] text-xs font-semibold text-zinc-200 flex items-center justify-center gap-1.5 transition">
              <Play className="w-3.5 h-3.5 fill-current" /><span>Try the in-browser demo instead</span>
            </button>
            <p className="text-[10px] text-zinc-600 leading-relaxed">
              Why no hosted engine? Transcribing and encoding video costs real CPU time per user, and downloading from platforms on someone else's behalf runs into their terms.
              A public server would need paid compute, abuse limits and accounts. Run it locally, or host your own copy with the Dockerfile.
            </p>
          </div>
        </main>
      )}

      {/* ================================================================ AI KEY MODAL */}
      {showKeyModal && (
        <div className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4" onMouseDown={(e) => { if (e.target === e.currentTarget) setShowKeyModal(false); }}>
          <div className="w-full max-w-md rounded-[28px] bg-[#121215] border border-white/[0.1] p-6 space-y-5 shadow-2xl">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-base font-bold text-white">AI Provider (optional)</h3>
                <p className="text-xs text-zinc-400 mt-0.5">One call per job · top 12 excerpts · ~1–2k tokens</p>
              </div>
              <button onClick={() => setShowKeyModal(false)} className="p-2 rounded-xl text-zinc-400 hover:text-white hover:bg-white/5"><X className="w-4 h-4" /></button>
            </div>
            <div className="grid grid-cols-5 gap-1 p-1 rounded-2xl bg-[#18181C] border border-white/[0.05]">
              {Object.entries(PROVIDERS).map(([id, p]) => (
                <button key={id} onClick={() => setKeyDraft((d) => ({ ...d, provider: id, model: '' }))}
                  className={`py-2 rounded-xl text-[11px] font-semibold transition ${keyDraft.provider === id ? 'bg-white text-black' : 'text-zinc-400 hover:text-white'}`}>{p.name}</button>
              ))}
            </div>
            <div className="space-y-2.5">
              <input type="password" autoComplete="off" value={keyDraft.key || ''} onChange={(e) => setKeyDraft((d) => ({ ...d, key: e.target.value }))}
                placeholder={PROVIDERS[keyDraft.provider]?.hint}
                className="w-full h-12 px-4 rounded-2xl bg-[#1A1A1F] border border-white/[0.08] focus:border-white/30 text-sm text-white outline-none font-mono select-text" />
              <div className="grid grid-cols-2 gap-2">
                <input value={keyDraft.model || ''} onChange={(e) => setKeyDraft((d) => ({ ...d, model: e.target.value }))} placeholder={PROVIDERS[keyDraft.provider]?.model || 'model name'}
                  className="h-10 px-3 rounded-xl bg-[#1A1A1F] border border-white/[0.08] text-xs text-white outline-none font-mono select-text" />
                {keyDraft.provider === 'custom' ? (
                  <input value={keyDraft.base || ''} onChange={(e) => setKeyDraft((d) => ({ ...d, base: e.target.value }))} placeholder="https://host/v1"
                    className="h-10 px-3 rounded-xl bg-[#1A1A1F] border border-white/[0.08] text-xs text-white outline-none font-mono select-text" />
                ) : (
                  <button onClick={() => setKeyDraft((d) => ({ ...d, remember: !d.remember }))}
                    className={`h-10 rounded-xl border text-[11px] font-semibold transition ${keyDraft.remember ? 'bg-white/10 border-white/25 text-white' : 'bg-[#151519] border-white/[0.05] text-zinc-500'}`}>
                    {keyDraft.remember ? 'Remember on this device' : 'Forget when tab closes'}
                  </button>
                )}
              </div>
              {keyDraft.key && (
                <button onClick={() => { setKeyDraft((d) => ({ ...d, key: '' })); setKeyStatus(null); }} className="text-[11px] text-zinc-400 hover:text-white underline underline-offset-4">Clear key and use local scoring only</button>
              )}
              {keyStatus && (
                <div className={`flex items-start gap-2 text-xs px-3 py-2 rounded-xl border ${keyStatus.ok ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/20' : 'bg-red-500/10 text-red-300 border-red-500/20'}`}>
                  {keyStatus.ok ? <CheckCircle2 className="w-3.5 h-3.5 shrink-0 mt-0.5" /> : <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-0.5" />}
                  <span className="leading-snug">{keyStatus.text}</span>
                </div>
              )}
              <p className="text-[10px] text-zinc-500 leading-relaxed">The key is kept in this browser and sent with each request to your own engine, which passes it to the provider. The engine never stores or logs it.</p>
            </div>
            <div className="grid grid-cols-2 gap-2 text-center">
              <div className="rounded-2xl bg-[#18181D] border border-white/[0.06] p-3"><div className="font-mono text-base font-bold text-white">{usage.calls}</div><div className="text-[11px] text-zinc-500">AI Calls</div></div>
              <div className="rounded-2xl bg-[#18181D] border border-white/[0.06] p-3"><div className="font-mono text-base font-bold text-white">{usage.tokens.toLocaleString()}</div><div className="text-[11px] text-zinc-500">Tokens Used</div></div>
            </div>
            <div className="flex gap-2">
              <button onClick={() => handleSaveOrTestKey(true)} disabled={testingKey}
                className="flex-1 h-11 rounded-2xl bg-[#1D1D23] hover:bg-[#26262E] border border-white/10 text-xs font-semibold text-white flex items-center justify-center gap-1.5 transition">
                {testingKey ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <span>Test &amp; Connect</span>}
              </button>
              <button onClick={() => handleSaveOrTestKey(false)} className="flex-1 h-11 rounded-2xl bg-white hover:bg-zinc-200 text-black text-xs font-bold transition">{keyDraft.key ? 'Save Key' : 'Use Without AI'}</button>
            </div>
          </div>
        </div>
      )}

      {/* ================================================================ DELETE CONFIRM */}
      {confirmDelete && (
        <div className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="w-full max-w-sm rounded-[28px] bg-[#121215] border border-white/[0.1] p-6 space-y-4 shadow-2xl">
            <h3 className="text-base font-bold text-white">Delete this job?</h3>
            <p className="text-xs text-zinc-400 leading-relaxed">“{confirmDelete.title}” and its downloaded source, transcript and {confirmDelete.rendered} rendered clips will be removed from the engine. This can't be undone.</p>
            <div className="grid grid-cols-2 gap-2">
              <button onClick={() => setConfirmDelete(null)} className="h-11 rounded-2xl bg-[#1D1D23] border border-white/10 text-xs font-semibold text-white">Keep</button>
              <button onClick={() => deleteJob(confirmDelete.id)} className="h-11 rounded-2xl bg-red-500 hover:bg-red-400 text-white text-xs font-bold">Delete</button>
            </div>
          </div>
        </div>
      )}

      {toast && (
        <div className="fixed bottom-5 left-1/2 -translate-x-1/2 z-50 max-w-[92vw]">
          <div className={`flex items-center gap-2 px-4 py-2.5 rounded-2xl border shadow-2xl text-xs font-semibold ${toast.type === 'err' ? 'bg-[#1D1214] border-red-500/30 text-red-200' : 'bg-[#16161B] border-white/15 text-white'}`}>
            {toast.type === 'err' ? <AlertCircle className="w-3.5 h-3.5 text-red-400 shrink-0" /> : <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 shrink-0" />}
            <span>{toast.text}</span>
          </div>
        </div>
      )}
    </div>
  );
}

export default function App() {
  return (
    <ErrorBoundary>
      <ClipForgeWorkspace />
    </ErrorBoundary>
  );
}
