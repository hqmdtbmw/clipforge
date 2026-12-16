"""Heuristic moment finder (no AI needed).

Method after Claude Shorts: sentence-aligned candidate windows, each scored
0-100 on hook, coherence (standalone sense), emotion, value, payoff, pace and
energy; cuts snap to word/sentence boundaries; 8-12 non-overlapping
candidates are kept and anything under the bar (60) is not preselected.
"""
import re

BAR = 60

HOOK_WORDS = {
    "why", "how", "what", "never", "always", "secret", "truth", "mistake",
    "stop", "listen", "imagine", "nobody", "everybody", "everyone", "first",
    "biggest", "worst", "best", "free", "money", "warning", "wrong", "real",
    "actually", "crazy", "insane", "important", "problem", "question",
    "here's", "heres", "reason", "lie", "lied", "surprised", "shocked",
    "remember", "story", "happened", "tell", "know", "only", "nothing",
    "everything", "must", "need", "hate", "love", "die", "dead", "killed",
}
EMOTION_WORDS = {
    "love", "hate", "fear", "afraid", "scared", "amazing", "incredible",
    "powerful", "pain", "painful", "joy", "angry", "anger", "beautiful",
    "hard", "believe", "faith", "dream", "proud", "shame", "hope", "strong",
    "weak", "die", "died", "death", "live", "alive", "heart", "soul", "cry",
    "cried", "laugh", "laughed", "happy", "sad", "crazy", "insane", "wow",
    "terrible", "horrible", "brilliant", "perfect", "never", "dangerous",
    "risk", "fight", "war", "win", "won", "lose", "lost", "failed", "fail",
    "success", "free", "freedom", "hurt", "broke", "broken", "shocking",
    "unbelievable", "huge", "massive", "epic", "challenge", "brave", "great",
}
PAYOFF_WORDS = {
    "because", "therefore", "so", "remember", "finally", "result", "means",
    "promise", "lesson", "point", "answer", "that's", "thats", "why",
    "realized", "learned", "key", "truth", "matters", "important", "now",
    "today", "change", "changed", "decided", "won", "together", "ever",
}
FILLERS = {"um", "uh", "erm", "hmm", "uhm", "mm", "ah", "like"}
FILLER_PHRASES = ("you know", "i mean", "kind of", "sort of")
# Openers that usually depend on earlier context (hurts standalone sense).
DANGLING = {"and", "but", "so", "because", "or", "which", "that", "then",
            "also", "it", "this", "he", "she", "they", "him", "her", "them",
            "those", "these", "there", "anyway", "yeah", "yes", "no", "okay",
            "ok", "well", "right"}
STOP = set(
    "the a an and or but if then else of at by for with about into through "
    "after over between out against during without before under around "
    "among is are was were be been being have has had do does did will would "
    "shall should can could may might must i you he she it we they me him "
    "her us them my your his its our their this that these those am as to "
    "in on so just not no yes yeah okay ok um uh like really very there here "
    "what when where who which s t don didn it's i'm that's".split())


def tokens(text):
    return re.findall(r"[a-z0-9']+", text.lower())


def _join(words):
    return " ".join(w["w"] for w in words).strip()


def _ends_sentence(text):
    return text.rstrip().rstrip('"\'').endswith((".", "!", "?"))


def score_window(words, energy=0.5, scene_rate=0.0, energy_var=0.0):
    """Heuristic 0-100 score with breakdown for one candidate window.

    words: [{w,start,end,p}]; energy: 0-1 mean loudness; energy_var: 0-1
    loudness variation; scene_rate: cuts per minute (secondary visual signal).
    Returns (total, parts, reasons).
    """
    if not words:
        return 0, {}, []
    text = _join(words)
    toks = tokens(text)
    if not toks:
        return 0, {}, []
    dur = max(0.5, words[-1]["end"] - words[0]["start"])
    t0 = words[0]["start"]
    opening = [w for w in words if w["start"] - t0 <= 3.5] or words[:8]
    open_text = _join(opening)
    first = tokens(open_text)
    last = tokens(_join(words[-12:]))
    reasons = []

    # -- hook: what the viewer hears in the first ~3 seconds
    hook = 28.0
    first_sentence = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0]
    if "?" in first_sentence[:160]:
        hook += 28
        reasons.append("opens with a question")
    if any(t.isdigit() for t in first):
        hook += 14
        reasons.append("number in the opening")
    hk = sum(1 for t in first if t in HOOK_WORDS)
    hook += min(30, 10 * hk)
    if first and first[0] in HOOK_WORDS:
        hook += 8
    if first and first[0] in ("you", "your", "imagine", "listen", "stop", "here's", "heres"):
        hook += 10
        reasons.append("speaks straight to the viewer")
    if first and first[0] in DANGLING:
        hook -= 12

    # -- coherence: standalone sense
    conf = sum(w.get("p", 0.8) for w in words) / len(words)
    coherence = 30 + conf * 40
    if first and first[0] not in DANGLING:
        coherence += 14
    else:
        reasons.append("starts mid-thought")
    if _ends_sentence(text):
        coherence += 10
    if len(toks) >= 30:
        coherence += 6
    pronoun_open = sum(1 for t in first[:4] if t in ("he", "she", "they", "it", "this", "that", "him", "them"))
    coherence -= 6 * pronoun_open

    # -- emotion
    emo_hits = sum(1 for t in toks if t in EMOTION_WORDS)
    emotion = 22 + min(60, 300 * emo_hits / max(25, len(toks)))
    if "!" in text:
        emotion += 8
    if emo_hits >= 4:
        reasons.append("emotionally charged")

    # -- value: information density, specifics
    content = [t for t in toks if t not in STOP and len(t) > 2]
    value = min(85.0, (len(content) / dur) * 38)
    digits = sum(1 for t in toks if any(c.isdigit() for c in t))
    value += min(15, digits * 5)
    if digits >= 2:
        reasons.append("concrete numbers")

    # -- payoff: lands on a conclusion
    payoff = 30.0 + min(36, 12 * sum(1 for t in last if t in PAYOFF_WORDS))
    if _ends_sentence(text):
        payoff += 16
        reasons.append("ends on a complete sentence")
    if text.rstrip().endswith("?"):
        payoff -= 8  # cliff-hanger question is weaker than an answer
    if re.search(r"\b(so|that's why|the point is|the lesson|remember)\b", " ".join(last)):
        payoff += 10

    # -- pace: words/sec sweet spot and filler density
    wps = len(toks) / dur
    pace = max(0.0, 100 - abs(wps - 2.7) * 40)
    low = text.lower()
    fillers = sum(1 for t in toks if t in FILLERS) + sum(low.count(p) for p in FILLER_PHRASES)
    pace -= min(40, 160 * fillers / max(20, len(toks)))
    gaps = [b["start"] - a["end"] for a, b in zip(words, words[1:])]
    long_gaps = sum(1 for g in gaps if g > 1.2)
    pace -= 6 * long_gaps
    if fillers >= 4:
        reasons.append("some filler words")

    # -- energy: loudness, dynamics, and (secondary) visual cuts
    energy_s = 100 * (0.55 * energy + 0.3 * min(1.0, energy_var * 3) +
                      0.15 * min(1.0, scene_rate / 12))
    if energy > 0.7:
        reasons.append("high vocal energy")

    parts = {k: int(round(max(0, min(100, v)))) for k, v in (
        ("hook", hook), ("coherence", coherence), ("emotion", emotion),
        ("value", value), ("payoff", payoff), ("pace", pace),
        ("energy", energy_s))}
    total = (parts["hook"] * .24 + parts["coherence"] * .18 +
             parts["emotion"] * .12 + parts["value"] * .16 +
             parts["payoff"] * .15 + parts["pace"] * .08 +
             parts["energy"] * .07)
    # calibrate so typical good talk lands ~60-85 and filler < 50
    total = max(0, min(100, (total - 35) * 1.25 + 35))
    return int(round(total)), parts, reasons


def segment_sentences(words, gap=0.8, max_words=60):
    """Group word dicts into sentences (terminal punctuation, a pause > gap,
    or a hard cap so unpunctuated speech still splits)."""
    sents, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = (words[i + 1]["start"] - w["end"]) if i + 1 < len(words) else 9
        if _ends_sentence(w["w"]) or nxt > gap or len(cur) >= max_words:
            sents.append(cur)
            cur = []
    if cur:
        sents.append(cur)
    return [s for s in sents if s]


def _mean_in(series, start, end):
    vals = [v for (a, b, v) in series if b > start and a < end]
    return sum(vals) / len(vals) if vals else None


def make_candidates(words, min_sec, max_sec, count, energies=None, scenes=None,
                    duration=None):
    """Sentence-aligned candidate windows -> scored, non-overlapping pool of
    8-12 (or fewer if the video is short). Top `count` at/above BAR are
    preselected."""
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
                windows.append((i, j, list(cur)))
    if not windows and words:  # short or oddly punctuated: fixed word chunks
        step = max(5.0, float(max_sec))
        t = words[0]["start"]
        while t < words[-1]["end"]:
            chunk = [w for w in words if t <= w["start"] < t + step]
            if len(chunk) >= 5:
                windows.append((None, None, chunk))
            t += step
    scored = []
    scenes = scenes or []
    for si, sj, win in windows:
        start, end = win[0]["start"], win[-1]["end"]
        energy, var = 0.5, 0.0
        if energies:
            vals = [v for (a, b, v) in energies if b > start and a < end]
            if vals:
                energy = sum(vals) / len(vals)
                var = (sum((v - energy) ** 2 for v in vals) / len(vals)) ** 0.5
        cuts = sum(1 for s in scenes if start <= s < end)
        scene_rate = cuts / max(0.25, (end - start) / 60)
        score, parts, reasons = score_window(win, energy, scene_rate, var)
        scored.append({"start": start, "end": end, "score": score,
                       "breakdown": parts, "reasons": reasons, "words": win})
    scored.sort(key=lambda c: (-c["score"], c["start"]))
    pool_size = max(count, min(12, max(8, count * 2)))
    picked = []
    for c in scored:
        if any(c["start"] < p["end"] + 1.0 and p["start"] < c["end"] + 1.0
               for p in picked):
            continue
        picked.append(c)
        if len(picked) >= pool_size:
            break
    picked.sort(key=lambda c: c["start"])
    out = []
    for i, c in enumerate(picked):
        out.append(finalize_candidate(c, i, words, duration))
    preselect(out, count)
    return out


def finalize_candidate(c, i, all_words, duration=None):
    win = c["words"]
    # snap cut points to word boundaries with a little breathing room that
    # never swallows a neighbouring word
    idx0 = next((k for k, w in enumerate(all_words) if w is win[0]), None)
    prev_end = all_words[idx0 - 1]["end"] if idx0 else -1.0
    idx1 = next((k for k, w in enumerate(all_words) if w is win[-1]), None)
    next_start = (all_words[idx1 + 1]["start"]
                  if idx1 is not None and idx1 + 1 < len(all_words) else None)
    start = max(prev_end + 0.02, win[0]["start"] - 0.2, 0.0)
    end = win[-1]["end"] + 0.45
    if next_start is not None:
        end = min(end, max(win[-1]["end"] + 0.05, next_start - 0.02))
    if duration:
        end = min(end, duration)
    conf = sum(w.get("p", .8) for w in win) / len(win)
    low = sum(1 for w in win if w.get("p", 1) < 0.5)
    text = _join(win)
    return {
        "id": f"c{i + 1}",
        "start": round(start, 2), "end": round(end, 2),
        "duration": round(end - start, 2),
        "score": c["score"], "heuristic_score": c["score"],
        "breakdown": c["breakdown"],
        "reason": explain(c["score"], c.get("reasons", [])),
        "text": text,
        "confidence": round(conf, 3),
        "low_confidence_words": low,
        "title": auto_title(text),
        "words": win,
        "selected": False,
        "below_bar": c["score"] < BAR,
    }


def preselect(cands, count):
    ranked = sorted(cands, key=lambda c: -c["score"])
    for i, c in enumerate(ranked):
        c["below_bar"] = c["score"] < BAR
        c["selected"] = i < count and not c["below_bar"]
    if not any(c["selected"] for c in cands) and ranked:
        ranked[0]["selected"] = True  # never leave the user with nothing


def explain(score, reasons):
    good = [r for r in reasons if r not in ("starts mid-thought", "some filler words")]
    bad = [r for r in reasons if r in ("starts mid-thought", "some filler words")]
    parts = good[:2] + bad[:1]
    if not parts:
        return "Steady, self-contained passage." if score >= BAR else "Weak hook; kept as a backup."
    s = ", ".join(parts)
    return s[0].upper() + s[1:] + "."


def auto_title(text):
    first = re.split(r"(?<=[.!?])\s", text.strip(), maxsplit=1)[0]
    toks = [t for t in re.findall(r"[A-Za-z0-9']+", first)]
    content = [t for t in toks if t.lower() not in STOP][:6]
    if len(content) < 3:
        content = [t for t in re.findall(r"[A-Za-z0-9']+", text)
                   if t.lower() not in STOP][:6]
    return " ".join(t[:1].upper() + t[1:] for t in content) or "Clip"


def silent_candidates(duration, energies, scenes, min_sec, max_sec, count):
    """Fallback for footage with little/no speech: windows starting at scene
    cuts (or every max_sec), scored by loudness, dynamics and cut rate."""
    target = (min_sec + max_sec) / 2
    starts = sorted(set([0.0] + [s for s in (scenes or []) if s < duration - min_sec]))
    if len(starts) < 3:
        t, starts = 0.0, []
        while t < duration - min_sec:
            starts.append(t)
            t += target / 2
    wins = []
    for s in starts:
        e = min(duration, s + target)
        if e - s < min_sec:
            continue
        en = _mean_in(energies or [], s, e)
        vals = [v for (a, b, v) in (energies or []) if b > s and a < e]
        var = 0.0
        if vals:
            m = sum(vals) / len(vals)
            var = (sum((v - m) ** 2 for v in vals) / len(vals)) ** 0.5
        cuts = sum(1 for x in (scenes or []) if s <= x < e)
        rate = cuts / max(0.25, (e - s) / 60)
        energy = 100 * (0.5 * (en if en is not None else 0.4) +
                        0.3 * min(1.0, var * 3) + 0.2 * min(1.0, rate / 12))
        score = int(round(min(100, energy)))
        wins.append({"start": s, "end": e, "score": score,
                     "breakdown": {"hook": 0, "coherence": 0, "emotion": 0,
                                   "value": 0, "payoff": 0, "pace": 0,
                                   "energy": score}})
    wins.sort(key=lambda c: -c["score"])
    picked = []
    for c in wins:
        if any(c["start"] < p["end"] and p["start"] < c["end"] for p in picked):
            continue
        picked.append(c)
        if len(picked) >= max(count, 8):
            break
    picked.sort(key=lambda c: c["start"])
    out = []
    for i, c in enumerate(picked):
        out.append({
            "id": f"c{i + 1}", "start": round(c["start"], 2),
            "end": round(c["end"], 2), "duration": round(c["end"] - c["start"], 2),
            "score": c["score"], "heuristic_score": c["score"],
            "breakdown": c["breakdown"],
            "reason": "Picked by sound and scene changes (little or no speech here).",
            "text": "", "confidence": 0.0, "low_confidence_words": 0,
            "title": f"Moment {i + 1}", "words": [], "selected": False,
            "below_bar": False,
        })
    ranked = sorted(out, key=lambda c: -c["score"])
    for i, c in enumerate(ranked):
        c["selected"] = i < count
    return out
