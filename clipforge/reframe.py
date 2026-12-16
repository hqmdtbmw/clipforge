"""Reframing filters for FFmpeg (to 9:16, 1:1 or 16:9).

blur  : whole frame centred over a blurred, darkened fill (never cuts anyone off)
crop  : centre crop
track : speaker-following crop. Faces are detected a few times a second with
        OpenCV; when several people are on screen the one whose mouth region
        moves most is treated as the speaker. A dead-zone camera only moves
        when the subject leaves the middle of the frame, and moves with short
        eased pans, like a camera operator (method after ClipsAI's
        speaker-following reframe; original implementation).
"""
from pathlib import Path


def base_filter(mode, src_w, src_h, track_expr=None, bars=None, out_w=1080, out_h=1920,
                focus=0.5):
    """Video filter chain ending in an out_w x out_h frame labelled [v0].
    bars: (w, h, x, y) picture area inside black bars, removed first.
    focus: horizontal position (0..1) of the crop window in crop mode."""
    pre = "[0:v]"
    if bars:
        bw, bh, bx, by = bars
        pre = f"[0:v]crop={bw}:{bh}:{bx}:{by},"
        src_w, src_h = bw, bh
    W, H = int(out_w), int(out_h)
    target = W / H
    src_ratio = (src_w / src_h) if src_w and src_h else 16 / 9
    f = min(1.0, max(0.0, float(focus if focus is not None else 0.5)))
    fill = (f"scale={W}:{H}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H}:x='(iw-ow)*{f:.3f}':y='(ih-oh)/2',setsar=1[v0]")
    if abs(src_ratio - target) < 0.03 or (src_ratio < target and mode != "blur"):
        return pre + fill  # same shape (or narrower): just fill the frame
    if mode == "crop" or (mode == "track" and not track_expr):
        return pre + fill
    if mode == "track":
        return (pre + f"crop=w='ih*{W}/{H}':h=ih:x='{track_expr}':y=0,"
                f"scale={W}:{H},setsar=1[v0]")
    bw_, bh_ = max(2, W // 4 // 2 * 2), max(2, H // 4 // 2 * 2)
    return (pre + "split=2[a][b];"
            f"[a]scale={bw_}:{bh_}:force_original_aspect_ratio=increase,crop={bw_}:{bh_},"
            f"boxblur=20:2,eq=brightness=-0.22:saturation=0.8,scale={W}:{H}[bg];"
            f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];"
            "[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v0]")


def _cascades():
    import cv2
    base = Path(getattr(cv2, "data", None).haarcascades) if getattr(cv2, "data", None) else None
    out = []
    for name in ("haarcascade_frontalface_default.xml", "haarcascade_profileface.xml"):
        if base and (base / name).exists():
            c = cv2.CascadeClassifier(str(base / name))
            if not c.empty():
                out.append(c)
    return out


def track_faces(src, start, end, sample_fps=3.0, token=None):
    """Return ([(t_rel, x_center_fraction)], note). Empty list -> no faces."""
    try:
        import cv2
    except ImportError:
        return [], "OpenCV not installed; used centre crop."
    cascades = _cascades()
    if not cascades:
        return [], "OpenCV face models missing; used centre crop."
    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        return [], "Could not open video for face tracking; used centre crop."
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000)
    step = max(1, int(round(fps / sample_fps)))
    frame_i = 0
    samples = []
    prev = {}  # rough face slot -> previous mouth patch
    while True:
        if token and token.cancelled:
            break
        ok = cap.grab()
        if not ok:
            break
        t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
        if t > end:
            break
        frame_i += 1
        if frame_i % step:
            continue
        ok, frame = cap.retrieve()
        if not ok:
            continue
        h, w = frame.shape[:2]
        scale = 480.0 / w
        small = cv2.resize(frame, (480, int(h * scale)))
        gray = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
        faces = []
        for c in cascades:
            found = c.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5,
                                       minSize=(int(small.shape[0] * 0.08),) * 2)
            faces.extend(list(found))
            if len(faces):
                break
        best, best_score = None, 0.0
        for (fx, fy, fw, fh) in faces:
            slot = int((fx + fw / 2) / 48)
            mouth = gray[fy + int(fh * 0.62): fy + fh, fx + int(fw * 0.2): fx + int(fw * 0.8)]
            activity = 0.0
            if mouth.size:
                mouth = cv2.resize(mouth, (24, 12))
                if slot in prev:
                    activity = float(abs(mouth.astype("int16") - prev[slot]).mean())
                prev[slot] = mouth.astype("int16")
            # size matters, but a moving mouth matters more: that's the speaker
            score = float(fw * fh) * (1.0 + activity / 3.0)
            if score > best_score:
                best, best_score = float(fx + fw / 2) / 480.0, score
        if best is not None:
            samples.append((t - start, best))
    cap.release()
    if len(samples) < 2:
        return [], "No faces found; used centre crop."
    return samples, f"Speaker tracked across {len(samples)} sampled frames."


def to_picture(samples, full_w, bars):
    """Convert full-frame x fractions to fractions of the de-barred picture."""
    if not bars:
        return samples
    bw, _, bx, _ = bars
    return [(t, min(1.0, max(0.0, (x * full_w - bx) / bw))) for t, x in samples]


def camera_path(samples, src_w, src_h, deadzone=0.12, min_hold=0.8, ratio=9 / 16):
    """Dead-zone camera: list of (t, x_left_px) keyframes for the crop."""
    crop_w = min(src_w, src_h * ratio)
    half = crop_w / 2 / src_w  # crop half-width as a fraction of source width

    def clamp(xc):
        return min(1 - half, max(half, xc))

    # rolling median (~1.7 s at 3 fps) kills single-frame false detections
    xs = [x for _, x in samples]
    smooth = []
    for i in range(len(xs)):
        win = sorted(xs[max(0, i - 2): i + 3])
        smooth.append(win[len(win) // 2])
    samples = [(t, x) for (t, _), x in zip(samples, smooth)]
    head = sorted(x for t, x in samples if t <= samples[0][0] + 2.0)
    cam = clamp(head[len(head) // 2])
    keys = [(0.0, cam)]
    pending, since = None, None
    for t, xc in samples[1:]:
        target = clamp(xc)
        if abs(target - cam) > deadzone * (crop_w / src_w):
            if pending is None or abs(target - pending) > 0.05:
                pending, since = target, t
            elif t - since >= min_hold:
                keys.append((since, cam))      # hold until the move starts
                cam = pending
                keys.append((since + 0.35, cam))  # short eased pan
                pending = None
        else:
            pending = None
    keys = [(t, round(x * src_w - crop_w / 2)) for t, x in keys]
    # dedupe and cap complexity of the ffmpeg expression
    out = []
    for k in keys:
        if not out or k[0] - out[-1][0] > 0.05:
            out.append(k)
    return out[:60]


def track_expression(keys):
    """Piecewise-linear x(t) as an FFmpeg expression. It is used inside
    single quotes in the filtergraph, so commas need no escaping."""
    if not keys:
        return None
    if len(keys) == 1:
        return str(max(0, keys[0][1]))
    expr = str(max(0, keys[-1][1]))
    for (t0, x0), (t1, x1) in reversed(list(zip(keys, keys[1:]))):
        x0, x1 = max(0, x0), max(0, x1)
        seg = (f"{x0}+({x1}-{x0})*(t-{t0:.2f})/{max(0.01, t1 - t0):.2f}"
               if x0 != x1 else str(x0))
        expr = f"if(lt(t,{t1:.2f}),{seg},{expr})"
    return expr
