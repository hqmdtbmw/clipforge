"""Optional AI: exactly ONE bounded call per job.

Only the top 12 candidates are sent, each as a short excerpt (opening ~22
words + closing ~10 words), so the prompt is a few hundred tokens. The model
re-ranks, retitles and explains each pick in one line, and suggests a short
description + hashtags. Any failure -> heuristic ranking is kept.

The API key is passed in per request, used for this one call and dropped. It
is never written to disk or logs, and is scrubbed from any error text.
"""
import json
import re
import socket
import urllib.error
import urllib.request

PROVIDERS = {
    "gemini": ("https://generativelanguage.googleapis.com/v1beta", "gemini-2.5-flash"),
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini"),
    "openrouter": ("https://openrouter.ai/api/v1", "openai/gpt-4o-mini"),
    "groq": ("https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
    "custom": ("", ""),
}
MAX_OUT_TOKENS = 900


class AIError(Exception):
    pass


def resolve(ai):
    provider = str(ai.get("provider") or "gemini").lower()
    if provider not in PROVIDERS:
        provider = "custom"
    base, model = PROVIDERS[provider]
    base = str(ai.get("base_url") or base).strip().rstrip("/")
    model = str(ai.get("model") or model).strip()
    key = str(ai.get("api_key") or "").strip()
    if base and not re.match(r"^https?://", base):
        raise AIError("The custom base URL must start with http:// or https://")
    return provider, base, model, key


def excerpt(text, head=22, tail=10):
    toks = text.split()
    if len(toks) <= head + tail + 3:
        return text
    return " ".join(toks[:head]) + " â€¦ " + " ".join(toks[-tail:])


def build_prompt(cands):
    listing = "\n".join(
        f'{c["id"]}|{c.get("duration", 0):.0f}s|{excerpt(c["text"])}' for c in cands)
    return (
        "Rank these short-video clip candidates (id|length|transcript excerpt) "
        "for TikTok/Shorts/Reels: hook strength, standalone sense, emotion, "
        "value, payoff. Reply with JSON only, no prose: "
        '{"c":[{"i":"c1","s":0-100,"t":"punchy title <=7 words",'
        '"w":"why it works, one line","d":"post description <=20 words",'
        '"h":"#tag1 #tag2 #tag3"}]}\n' + listing)


def _post(url, body, headers, timeout=45):
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def call(ai, prompt, max_tokens=MAX_OUT_TOKENS):
    """Returns (text, usage). Raises AIError with a key-free message."""
    provider, base, model, key = resolve(ai)
    if not key:
        raise AIError("No API key provided.")
    if not base or not model:
        raise AIError("Set a base URL and model for the custom provider.")
    try:
        if provider == "gemini":
            gen = {"temperature": 0.2, "maxOutputTokens": max_tokens,
                   "responseMimeType": "application/json"}
            if "2.5" in model and "pro" not in model:
                gen["thinkingConfig"] = {"thinkingBudget": 0}  # no hidden token spend
            data = _post(f"{base}/models/{model}:generateContent",
                         {"contents": [{"parts": [{"text": prompt}]}],
                          "generationConfig": gen},
                         {"x-goog-api-key": key})
            cand = (data.get("candidates") or [{}])[0]
            text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []))
            u = data.get("usageMetadata", {})
            usage = {"prompt_tokens": u.get("promptTokenCount"),
                     "output_tokens": u.get("candidatesTokenCount"),
                     "total_tokens": u.get("totalTokenCount")}
        else:
            headers = {"Authorization": f"Bearer {key}"}
            if provider == "openrouter":
                headers["X-Title"] = "ClipForge"
            data = _post(f"{base}/chat/completions",
                         {"model": model, "temperature": 0.2, "max_tokens": max_tokens,
                          "messages": [{"role": "user", "content": prompt}]}, headers)
            text = data["choices"][0]["message"]["content"] or ""
            u = data.get("usage") or {}
            usage = {"prompt_tokens": u.get("prompt_tokens"),
                     "output_tokens": u.get("completion_tokens"),
                     "total_tokens": u.get("total_tokens")}
        return text, usage
    except urllib.error.HTTPError as e:
        code = e.code
        detail = ""
        try:
            d = json.loads(e.read().decode("utf-8", "replace"))
            if isinstance(d, list) and d:
                d = d[0]
            if isinstance(d, dict):
                err = d.get("error")
                detail = err.get("message", "") if isinstance(err, dict) else (err or d.get("message") or "")
        except Exception:
            pass
        detail = scrub(str(detail or ""), key)[:160]
        if code in (401, 403):
            raise AIError(f"The provider rejected the API key (HTTP {code}). {detail}".strip())
        if code == 404:
            raise AIError(f"Model or endpoint not found (HTTP 404): check the model name '{model}'. {detail}".strip())
        if code == 429:
            raise AIError(f"Rate limit or quota reached (HTTP 429). {detail}".strip())
        raise AIError(f"Provider error HTTP {code}. {detail}".strip())
    except (urllib.error.URLError, socket.timeout, TimeoutError) as e:
        raise AIError(f"Could not reach the provider ({scrub(str(getattr(e, 'reason', e)), key)[:120]}).")
    except (KeyError, IndexError, ValueError, TypeError):
        raise AIError("The provider returned an unexpected response.")


def scrub(text, key):
    if key:
        text = text.replace(key, "[key]")
    return re.sub(r"(key=)[^&\s]+", r"\1[key]", text)


def parse_json(text):
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise AIError("The model did not return JSON.")
    try:
        return json.loads(m.group(0))
    except ValueError:
        raise AIError("The model returned malformed JSON.")


def rerank(candidates, ai):
    """Mutates candidates. Returns (usage|None, note, ok)."""
    with_text = [c for c in candidates if c.get("text")]
    top = sorted(with_text, key=lambda c: -c["heuristic_score"])[:12]
    if not top:
        return None, "No speech to send to AI; heuristic ranking kept.", False
    try:
        text, usage = call(ai, build_prompt(top))
        parsed = parse_json(text)
        items = parsed.get("c") or parsed.get("clips") or []
        by_id = {c["id"]: c for c in candidates}
        n = 0
        for it in items:
            c = by_id.get(str(it.get("i") or it.get("id")))
            s = it.get("s", it.get("score"))
            if not c or not isinstance(s, (int, float)):
                continue
            c["ai_score"] = int(max(0, min(100, round(s))))
            # blend: AI judgement leads, heuristic keeps it grounded
            c["score"] = int(round(0.7 * c["ai_score"] + 0.3 * c["heuristic_score"]))
            if it.get("t"):
                c["title"] = str(it["t"]).strip()[:80]
            if it.get("w"):
                c["reason"] = str(it["w"]).strip()[:160]
            if it.get("d"):
                c["description"] = str(it["d"]).strip()[:240]
            if it.get("h"):
                tags = re.findall(r"#\w+", str(it["h"]))[:6]
                c["hashtags"] = " ".join(tags)
            n += 1
        if not n:
            raise AIError("The model's answer didn't match any candidate.")
        tok = (usage or {}).get("total_tokens") or (
            ((usage or {}).get("prompt_tokens") or 0) + ((usage or {}).get("output_tokens") or 0))
        return usage, f"AI re-ranked {n} candidates in one call ({tok or 'unknown'} tokens).", True
    except AIError as e:
        return None, f"AI step skipped: {e} Heuristic ranking kept.", False


def ping(ai):
    text, usage = call(ai, 'Reply with JSON {"ok":true}', max_tokens=20)
    return {"ok": True, "usage": usage, "reply": text[:60]}
