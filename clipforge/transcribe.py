"""Local transcription with faster-whisper (CPU, int8) and word timestamps.
Optional WhisperX forced alignment when it is installed (experimental)."""
import threading

from . import config
from .media import Cancelled, UserError, load_wav

_models = {}
_lock = threading.Lock()          # one transcription at a time (RAM-friendly)
_load_lock = threading.Lock()


def get_model(name):
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise UserError("faster-whisper is not installed.",
                        "Run `pip install -r requirements.txt` and restart the engine.")
    with _load_lock:
        if name not in _models:
            _models.clear()  # keep only one model in RAM
            try:
                _models[name] = WhisperModel(name, device="cpu", compute_type="int8")
            except Exception as e:
                raise UserError(
                    f"Could not load the Whisper '{name}' model ({type(e).__name__}).",
                    "The first run downloads the model (base is ~150 MB): check the "
                    "internet connection and disk space, or pick a smaller model in Settings.")
        return _models[name]


def transcribe(wav_path, duration, model_name, language, token, cb):
    """cb(fraction, label). Returns (words, info dict)."""
    audio = load_wav(wav_path)
    with _lock:
        token.check()
        cb(0.0, f"Loading Whisper {model_name}…")
        model = get_model(model_name)
        segments, info = model.transcribe(
            audio, word_timestamps=True, vad_filter=True, beam_size=5,
            condition_on_previous_text=False,
            language=None if language in (None, "", "auto") else language)
        words, segs = [], []
        for seg in segments:
            if token.cancelled:
                raise Cancelled()
            segs.append({"start": seg.start, "end": seg.end, "text": seg.text})
            for w in (seg.words or []):
                txt = w.word.strip()
                if txt:
                    words.append({"w": txt, "start": round(w.start, 3),
                                  "end": round(w.end, 3),
                                  "p": round(float(w.probability), 3)})
            if duration:
                cb(min(1.0, seg.end / duration),
                   f"{len(words)} words · {seg.end / 60:.1f} of {duration / 60:.1f} min")
    meta = {"language": getattr(info, "language", None),
            "language_probability": round(float(getattr(info, "language_probability", 0) or 0), 3),
            "model": model_name, "aligned": False}
    if config.load_settings().get("aligner") == "whisperx" and words:
        try:
            words = align_whisperx(audio, segs, meta["language"])
            meta["aligned"] = True
        except Exception as e:  # experimental: never fail the job over it
            meta["align_note"] = f"WhisperX alignment skipped ({type(e).__name__})."
    return words, meta


def align_whisperx(audio, segs, language):
    """EXPERIMENTAL. Tighter word timings via WhisperX forced alignment.
    Needs `pip install whisperx` (pulls in PyTorch, ~2 GB). Not verified in CI."""
    import whisperx
    model_a, metadata = whisperx.load_align_model(language_code=language or "en", device="cpu")
    res = whisperx.align(segs, model_a, metadata, audio, "cpu", return_char_alignments=False)
    out = []
    for w in res.get("word_segments", []):
        if "start" in w and "end" in w and str(w.get("word", "")).strip():
            out.append({"w": w["word"].strip(), "start": round(w["start"], 3),
                        "end": round(w["end"], 3), "p": round(float(w.get("score", 0.8)), 3)})
    if not out:
        raise ValueError("empty alignment")
    return out
