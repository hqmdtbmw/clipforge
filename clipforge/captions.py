"""Caption building: word-by-word karaoke ASS (burned in by FFmpeg), SRT and
plain text. All times in the output are relative to the clip start."""
import re

from . import config

STYLE_DEFAULTS = {
    # words per caption group, base font size (px on the short side = 1080), uppercase
    "bold": {"group": 3, "size": 80, "upper": True, "chars": 22},     # Bold Pop
    "pill": {"group": 4, "size": 64, "upper": False, "chars": 28},    # Frosted Pill
    "cinema": {"group": 7, "size": 54, "upper": False, "chars": 40},  # Cinema Sub
    "clean": {"group": 5, "size": 62, "upper": False, "chars": 32},   # Minimal Type
}
# older style names (v1 / saved settings) keep working
ALIASES = {"karaoke": "bold", "block": "pill", "minimal": "clean"}
SIZES = {"sm": 0.84, "md": 1.0, "lg": 1.18}
POSITIONS = {"bottom": (2, 0.19), "center": (5, 0.0), "top": (8, 0.16)}
CORNERS = {"tl": 7, "tr": 9, "bl": 1, "br": 3}


def style_name(style):
    style = ALIASES.get(style, style)
    return style if style in STYLE_DEFAULTS else "bold"


def clean_word(w):
    return re.sub(r"[{}\\\n\r]", "", str(w)).strip()


def hex_to_ass(hex_color, default="&H0018C5F5"):
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", str(hex_color or ""))
    if not m:
        return default
    h = m.group(1)
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H00{b}{g}{r}".upper()


def ass_time(t):
    cs = int(round(max(0.0, t) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def srt_time(t):
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def relative_words(words, clip_start, clip_end=None):
    """Clip-relative, cleaned, monotonic words inside the clip window."""
    out = []
    last_end = 0.0
    for w in words:
        txt = clean_word(w.get("w", ""))
        if not txt:
            continue
        s = float(w["start"]) - clip_start
        e = float(w["end"]) - clip_start
        if clip_end is not None and s >= clip_end - clip_start:
            continue
        if e <= 0:
            continue
        s = max(s, 0.0, last_end)
        e = max(e, s + 0.06)
        if clip_end is not None:
            e = min(e, clip_end - clip_start)
            if e <= s:
                continue
        out.append({"w": txt, "start": s, "end": e, "p": w.get("p", 1.0)})
        last_end = s
    return out


def group_words(words, max_words, max_chars, gap=0.6):
    groups, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        text_len = sum(len(x["w"]) + 1 for x in cur)
        nxt = words[i + 1] if i + 1 < len(words) else None
        brk = (len(cur) >= max_words or text_len >= max_chars or
               w["w"].endswith((".", "!", "?", ",", ";", ":")) or
               nxt is None or nxt["start"] - w["end"] > gap)
        if brk:
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups


def _contrast(hex_color):
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", str(hex_color or ""))
    if not m:
        return "&H00FFFFFF"
    h = m.group(1)
    lum = 0.299 * int(h[0:2], 16) + 0.587 * int(h[2:4], 16) + 0.114 * int(h[4:6], 16)
    return "&H00121211" if lum > 150 else "&H00FFFFFF"


def build_ass(words, clip_start, clip_end=None, style="bold", size_scale=1.0,
              position="bottom", highlight="#F5C518", font=None, width=1080, height=1920,
              brand=None):
    """Active-word captions: one event per word, the spoken word picked out in
    the highlight colour. brand (optional) adds a watermark handle, a chapter
    tag and a progress line, all drawn by libass in the same pass."""
    style = style_name(style)
    st = STYLE_DEFAULTS[style]
    W, H = int(width), int(height)
    k = min(W, H) / 1080
    size = int(round(st["size"] * k * max(0.6, min(1.6, float(size_scale or 1)))))
    align, mv = POSITIONS.get(position, POSITIONS["bottom"])
    margin_v = int(round(mv * H))
    hl = hex_to_ass(highlight)
    font = font or config.caption_font()
    ml = int(70 * k)
    if style == "bold":
        style_line = (f"Style: Cap,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,"
                      f"&H00000000,-1,0,0,0,100,100,0,0,1,{max(3, int(7 * k))},0,{align},{ml},{ml},{margin_v},1")
    elif style == "pill":
        style_line = (f"Style: Cap,{font},{size},&H00FFFFFF,&H00FFFFFF,&H2A0E0C0C,"
                      f"&H2A0E0C0C,-1,0,0,0,100,100,0,0,3,{max(8, int(22 * k))},0,{align},{ml},{ml},{margin_v},1")
    elif style == "cinema":
        style_line = (f"Style: Cap,{font},{size},&H00FFFFFF,&H00FFFFFF,&H10000000,"
                      f"&H10000000,0,0,0,0,100,100,0,0,3,{max(6, int(14 * k))},0,{align},{ml},{ml},{margin_v},1")
    else:  # clean
        style_line = (f"Style: Cap,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,"
                      f"&H64000000,-1,0,0,0,100,100,0,0,1,{max(1, int(2 * k))},{max(2, int(4 * k))},{align},{ml},{ml},{margin_v},1")
    bsize = max(16, int(34 * k))
    brand_line = (f"Style: Brand,{font},{bsize},&H00FFFFFF,&H00FFFFFF,&H330C0A0A,"
                  f"&H330C0A0A,-1,0,0,0,100,100,0,0,3,{max(6, int(14 * k))},0,9,{int(48 * k)},{int(48 * k)},{int(48 * k)},1")
    header = (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\n"
        "WrapStyle: 0\nScaledBorderAndShadow: yes\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
        "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding\n" + style_line + "\n" + brand_line + "\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n")
    rel = relative_words(words, clip_start, clip_end)
    lines = []
    groups = group_words(rel, st["group"], st["chars"])
    for gi, grp in enumerate(groups):
        texts = [w["w"].upper() if st["upper"] else w["w"] for w in grp]
        g_end = grp[-1]["end"] + 0.15
        if gi + 1 < len(groups):  # never overlap the next group (libass would stack them)
            g_end = max(grp[-1]["start"] + 0.05, min(g_end, groups[gi + 1][0]["start"]))
        for j, w in enumerate(grp):
            s = w["start"] if j else grp[0]["start"]
            e = grp[j + 1]["start"] if j + 1 < len(grp) else g_end
            if e <= s:
                continue
            parts = []
            for i2, t in enumerate(texts):
                if i2 != j:
                    parts.append(t)
                elif style == "bold":  # word sits on a highlight-coloured block
                    parts.append("{\\c" + _contrast(highlight) + "&\\3c" + hl
                                 + "&\\bord" + str(max(8, int(16 * k))) + "\\fscx108\\fscy108}" + t + "{\\r}")
                else:
                    parts.append("{\\c" + hl + "&}" + t + "{\\r}")
            lines.append(f"Dialogue: 0,{ass_time(s)},{ass_time(e)},Cap,,0,0,0,,"
                         + " ".join(parts))
    if brand:
        lines += brand_events(brand, W, H, k, clip_end - clip_start if clip_end else None)
    return header + "\n".join(lines) + "\n"


def brand_events(brand, W, H, k, dur):
    """Watermark, chapter tag and progress line as ASS events."""
    out = []
    if not dur or dur <= 0:
        return out
    t0, t1 = ass_time(0), ass_time(dur + 1)
    corner = brand.get("corner") if brand.get("corner") in CORNERS else "tr"
    name = clean_word(brand.get("name") or "")[:32]
    if brand.get("watermark") and name:
        out.append(f"Dialogue: 2,{t0},{t1},Brand,,0,0,0,,{{\\an{CORNERS[corner]}}}{name}")
    chapter = clean_word(brand.get("chapter") or "")[:44]
    if brand.get("chapter_tag") and chapter:
        an = 9 if corner == "tl" else 7
        out.append(f"Dialogue: 2,{t0},{t1},Brand,,0,0,0,,{{\\an{an}\\fs{max(14, int(28 * k))}}}{chapter}")
    if brand.get("progress"):
        bar_h = max(4, int(round(H * 0.008)))
        col = hex_to_ass(brand.get("color") or "#F5C518")
        shape = f"m 0 0 l {W} 0 {W} {bar_h} 0 {bar_h}"
        out.append(f"Dialogue: 1,{t0},{t1},Brand,,0,0,0,,{{\\an7\\pos(0,{H - bar_h})\\bord0\\shad0"
                   f"\\c&HFFFFFF&\\alpha&HDB&\\p1}}{shape}")
        out.append(f"Dialogue: 2,{t0},{t1},Brand,,0,0,0,,{{\\an7\\pos(0,{H - bar_h})\\bord0\\shad0"
                   f"\\c{col}&\\fscx0\\t(0,{int(dur * 1000)},\\fscx100)\\p1}}{shape}")
    return out


def build_srt(words, clip_start, clip_end=None, max_words=7, max_chars=42):
    rel = relative_words(words, clip_start, clip_end)
    out = []
    groups = group_words(rel, max_words, max_chars, gap=0.9)
    for gi, grp in enumerate(groups):
        end = grp[-1]["end"]
        if gi + 1 < len(groups):
            end = max(grp[-1]["start"] + 0.05, min(end, groups[gi + 1][0]["start"]))
        out.append(f"{len(out) + 1}\n{srt_time(grp[0]['start'])} --> "
                   f"{srt_time(end)}\n" + " ".join(w["w"] for w in grp) + "\n")
    return "\n".join(out)


def plain_text(words):
    return re.sub(r"\s+([,.!?;:])", r"\1", " ".join(clean_word(w["w"]) for w in words)).strip()


def retime_words(text, start, end):
    """Free text -> words spread over [start, end], weighted by length.
    Used when a caption was rewritten wholesale without timings."""
    toks = text.split()
    if not toks:
        return []
    weights = [max(2, len(t)) for t in toks]
    total = sum(weights)
    out, t = [], start
    for tok, wgt in zip(toks, weights):
        span = (end - start) * wgt / total
        out.append({"w": tok, "start": round(t, 3), "end": round(t + span, 3), "p": 1.0})
        t += span
    return out


def validate_words(raw, start, end, limit=3000):
    """Sanitise edited words from the browser: text cleaned and capped, times
    clamped to the clip, order made monotonic."""
    out = []
    if not isinstance(raw, list):
        return out
    for w in raw[:limit]:
        if not isinstance(w, dict):
            continue
        txt = clean_word(w.get("w", ""))[:40]
        if not txt:
            continue
        try:
            s = float(w.get("start"))
            e = float(w.get("end"))
        except (TypeError, ValueError):
            continue
        s = max(start, min(end - 0.04, s))
        e = max(s + 0.04, min(end, e))
        p = w.get("p", 1.0)
        out.append({"w": txt, "start": round(s, 3), "end": round(e, 3),
                    "p": float(p) if isinstance(p, (int, float)) else 1.0})
    out.sort(key=lambda w: w["start"])
    return out
