"""Prompt side: reference collection, the H3 rewriter message, the three providers (local 9B in ComfyUI via
TextGenerate, Gemini, OpenAI-compatible) and the picture-prompt rewrite (now with every provider)."""
import base64
import io
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from PIL import Image, ImageOps

import core
import graphs
from core import UserError

SYSTEM_REF = (
    "You enhance prompts for reference-conditioned video and audio generation (Ref2VA). "
    "Infer reference roles from the user's prompt and supplied media. "
    "Preserve intent and explicit constraints while adding relevant visual and sound details. "
    "Follow the guide below and return only its six sections in order, "
    "with plain-text headers on separate lines and no Markdown fences.\n\n"
)
SYSTEM_BASE = (
    "You enhance prompts for video and audio generation ({task}). "
    "Preserve intent and explicit constraints while adding relevant visual and sound details. "
    "Follow the guide below. Return the alignment instruction line if the task has one, then only the three core "
    "sections integrated_multimodal_description, overall_soundscape and non_diegetic_music, "
    "with plain-text headers and no Markdown fences.\n\n"
)
# Audio rules H3 Studio adds to every rewrite (RESEARCH.md: soundscape field, end lines with a period, "silently")
AUDIO_RULES = (
    "Sound rules: always write a concrete overall_soundscape (ambience, room tone, materials, distance). "
    "End every spoken line with a period inside the quotes. When a character acts without speaking, say they do it "
    "silently. Keep dialogue in its original language.\n"
)
FALLBACK_GUIDE = ("Write the sections subject_definitions, summary, retention_analysis, detailed_description, "
                  "overall_soundscape, non_diegetic_music.")
CHINESE_NAME = {"image": "图片", "video": "视频", "audio": "音频"}
SKILL_NAMES = {
    "wushu_combat": "Dövüş sahnesi", "high_density_combat": "Yoğun aksiyon",
    "continuous_combat": "Uzun plan aksiyon", "cinematic_gunfight": "Sinematik çatışma",
    "ning_wenwu": "Dövüş ve dram", "drama_scene": "Dram sahnesi",
    "situational_drama": "Durum draması", "zhenzhen_pov": "POV anlatım",
}
BASE_SECTIONS = ("integrated_multimodal_description", "overall_soundscape", "non_diegetic_music")
REF_SECTIONS = ("subject_definitions", "summary", "retention_analysis", "detailed_description") + BASE_SECTIONS[1:]
DEFAULT_SOUNDSCAPE = "Natural ambient sound of the location, consistent with the visible action and materials."


# ---------------------------------------------------------------- references for a video request

def extend_source(req):
    if req.get("mode", "ref") != "ref":
        return None
    marked = [t for t in req.get("tray", []) if t.get("extend")]
    if len(marked) > 1:
        raise UserError("Aynı anda yalnız bir video uzatılabilir")
    if not marked:
        return None
    item = core.asset(marked[0]["id"])
    if item["kind"] != "video":
        raise UserError("Yalnız videolar uzatılabilir")
    return item


def extend_last_frame(cfg, src):
    """The source's last frame as a reference picture: the new clip continues from it."""
    name = f"h3s_last_{src['id']}.jpg"
    path = core.input_dir(cfg) / name
    if not path.exists():
        core.last_frame(core.LIBRARY / src["file"]).convert("RGB").save(path, quality=95)
    return {"id": f"last_{src['id']}", "name": "Uzatılan videonun son karesi", "kind": "image", "comfy_name": name,
            "path": str(path), "extend_frame": True}


def collect(cfg, req, text):
    """Resolve a video request into (tagged_text, chosen media, task, extend source)."""
    mode = req.get("mode", "ref")
    if mode == "ref":
        tagged, chosen = core.resolve_mentions(text, req.get("tray", []))
        if len(chosen["image"]) > 9 or len(chosen["video"]) > 3 or len(chosen["audio"]) > 3:
            raise UserError("Referans sınırı: en fazla 9 görsel, 3 video, 3 ses")
        src = extend_source(req)
        if src:
            chosen["image"].append(extend_last_frame(cfg, src))
        if not src and not any(chosen.values()):  # nothing referenced: a plain text-to-video
            return tagged, chosen, "T2VA", None
        return tagged, chosen, "Ref2VA", src
    chosen = {"image": [], "video": [], "audio": []}
    if mode == "frames":
        first, last = req.get("first_id"), req.get("last_id")
        if not first and not last:
            raise UserError("İlk / son kare modunda en az bir kare gerekli")
        for asset_id in (first, last):
            if asset_id:
                item = core.asset(asset_id)
                if item["kind"] != "image":
                    raise UserError("İlk ve son kare görsel olmalı")
                chosen["image"].append(item)
        task = "FL2VA" if first and last else "I2VA" if first else "L2VA"
        return text, chosen, task, None
    if mode != "text":
        raise UserError("Bilinmeyen mod")
    return text, chosen, "T2VA", None


# ---------------------------------------------------------------- prompt formatting

def alignment_line(task, duration, last_shot=1):
    end = f"{duration:.2f}"
    if task == "I2VA":
        return "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced."
    if task == "FL2VA":
        return ("How the reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the "
                f"0.00-second mark of the target video; Picture 2 (from Shot {last_shot}) aligns with the "
                f"{end}-second mark of the target video.")
    if task == "L2VA":
        return ("How the reference pictures align with the target video — <Picture 1> (from "
                f"[Shot {last_shot}]) aligns with the {end}-second mark of the target video.")
    return ""


def polish_dialogue(text):
    """Spoken lines end with a period (H3 clips the last syllable of an unterminated line)."""
    def fix(m):
        inner = m.group(2).rstrip()
        if inner and inner[-1] not in ".!?…。！？":
            inner += "."
        return m.group(1) + inner + m.group(3)
    return re.sub(r'(["“«])([^"”»\n]{2,400}?)(["”»])', fix, text)


def ensure_soundscape(text, task):
    """Every final prompt carries an overall_soundscape section."""
    if re.search(r"^\s*overall_soundscape\s*:", text, flags=re.M):
        return re.sub(r"^(\s*overall_soundscape\s*:\s*)(N/?A|none)?\s*$",
                      lambda m: m.group(1) + DEFAULT_SOUNDSCAPE, text, flags=re.M | re.I)
    return text.rstrip() + "\n\noverall_soundscape: " + DEFAULT_SOUNDSCAPE


def normalize_base(text, task, duration):
    """Bring the rewriter's answer into the base guide's format (the 9B was trained on Ref2VA and sometimes
    answers with the six Ref2VA sections for T2VA/I2VA/FL2VA/L2VA)."""
    text = re.sub(r"^```\w*\n|\n```$", "", text.strip())
    keys = "|".join(REF_SECTIONS + BASE_SECTIONS[:1])
    parts = {}
    for m in re.finditer(rf"^\s*({keys})\s*:\s*(.*?)(?=^\s*(?:{keys})\s*:|\Z)", text, flags=re.S | re.M):
        parts[m.group(1)] = m.group(2).strip()
    body = parts.get("integrated_multimodal_description") or parts.get("detailed_description")
    if not body:
        body = text
        for line in text.splitlines():
            if line.startswith(("How the reference pictures", "For the target video")):
                body = text.replace(line, "", 1).strip()
    subjects = {}
    for m in re.finditer(r"<Subject (\d+)>\s+is\s+(.+)", parts.get("subject_definitions", "")):
        subjects[m.group(1)] = m.group(2).split(",")[0].strip().rstrip(".")
    body = re.sub(r"<Subject (\d+)>", lambda m: subjects.get(m.group(1), "the character"), body)
    shots = [int(n) for n in re.findall(r"\[Shot (\d+)\]", body)]
    out = []
    head = alignment_line(task, duration, max(shots) if shots else 1)
    if head:
        out += [head, ""]
    out.append("integrated_multimodal_description: " + body)
    out.append("\noverall_soundscape: " + (parts.get("overall_soundscape") or DEFAULT_SOUNDSCAPE))
    out.append("\nnon_diegetic_music: " + (parts.get("non_diegetic_music") or "N/A"))
    return "\n".join(out)


def raw_prompt(text, task, duration, chosen, src):
    """Final prompt when the rewriter is off: alignment line, extension note, soundscape guaranteed."""
    if task == "Ref2VA":
        if src:
            k = len(chosen["image"])
            text += f"\n<Picture {k}> is the last frame of the previous clip; the video continues directly from it."
        return ensure_soundscape(polish_dialogue(text), task)
    head = alignment_line(task, duration)
    return ensure_soundscape(polish_dialogue((head + "\n\n" if head else "") + text), task)


def finalize(text, task, duration):
    text = re.sub(r"^```\w*\n|\n```$", "", text.strip())
    if task != "Ref2VA":
        text = normalize_base(text, task, duration)
    return ensure_soundscape(polish_dialogue(text), task)


# ---------------------------------------------------------------- the H3 rewriter message

def load_skills(cfg):
    skills = []
    base = Path(cfg.get("skills_dir") or "")
    if cfg.get("skills_dir") and base.is_dir():
        for d in sorted(base.iterdir()):
            if (d / "SKILL.md").is_file():
                skills.append({"id": d.name, "title": SKILL_NAMES.get(d.name, d.name)})
    return skills


def skill_text(cfg, skill_id):
    if not skill_id or not cfg.get("skills_dir"):
        return ""
    path = Path(cfg["skills_dir"]) / skill_id / "SKILL.md"
    if path.parent.parent != Path(cfg["skills_dir"]) or not path.is_file():
        raise UserError(f"Yönetmen becerisi bulunamadı: {skill_id}")
    return re.sub(r"^---\n.*?\n---\n", "", path.read_text(encoding="utf-8"), flags=re.S).strip()


def guide_text(cfg, key):
    path = Path(cfg["guides"][key])
    if path.is_file():
        return path.read_text(encoding="utf-8")
    return FALLBACK_GUIDE  # Colab downloads the official guides into studio/guides/


def pad_square(im, side):
    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((side, side))
    canvas = Image.new("RGB", (side, side), "white")
    canvas.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    return canvas


def rewrite_message(cfg, tagged_text, chosen, task, duration, skill_id, src, extra=""):
    """(system text, user parts); parts = [("text", str) | ("image", PIL.Image)]."""
    rw = cfg["rewriter"]
    side = int(rw["image_side"])
    names = ({"Subject": "主体", "Picture": "图片", "Video": "视频", "Audio": "音频"}
             if re.search(r"[㐀-鿿]", tagged_text) else
             {"Subject": "subject ", "Picture": "image ", "Video": "video ", "Audio": "audio "})
    original = re.sub(r"<(Subject|Picture|Video|Audio)\s+(\d+)>", lambda m: names[m[1]] + m[2], tagged_text.strip())
    text = f"Target video duration: {duration:.6f} seconds.\n"
    if task == "Ref2VA":
        if chosen["image"]:
            text += "Inspect the reference images labeled <Picture N> and use them according to the user's instructions.\n"
        if src:
            k = len(chosen["image"])
            text += (f"<Picture {k}> is the last frame of the previous clip. The target video is its direct continuation: "
                     f"it starts exactly from <Picture {k}> and carries the same scene, characters and motion forward.\n")
        if chosen["video"]:
            text += "Video frames are sparse samples of their labeled <Video N>; timestamps refer to source time, not target cuts.\n"
        if chosen["audio"]:
            text += ("The user has also provided reference audio, but you do not know its actual content and should not guess. "
                     "Enhance the prompt according to the user's instructions.\n")
    else:
        text += f"Task: {task}.\n"
        if task == "I2VA":
            text += "<Picture 1> is the actual first frame of the video at 0.00 seconds.\n"
        elif task == "FL2VA":
            text += f"<Picture 1> is the first frame at 0.00 seconds and <Picture 2> is the last frame at {duration:.2f} seconds.\n"
        elif task == "L2VA":
            text += f"<Picture 1> is the final frame of the video at {duration:.2f} seconds.\n"
    text += ("Choose shots that best express the original intent. "
             "Allocate shot durations and cut timing within the target duration according to content and pacing. "
             "Respect explicit shot requests, reference constraints and the guide's transition rules.\n")
    text += AUDIO_RULES + (extra or "")
    skill = skill_text(cfg, skill_id)
    if skill:
        text += ("Directing method for choreography and shot planning only; it never changes the guide's "
                 f"output format, reference labels, dialogue or duration:\n{skill}\n")
    text += f"Original prompt:\n{original}\n"
    parts = []
    for kind in ("image", "video", "audio"):
        for i, item in enumerate(chosen[kind], start=1):
            label = f"<{core.LABEL[kind]} {i}>"
            text += f"{CHINESE_NAME[kind]}{i} / reference {kind} {i}: {label}."
            if kind == "image":
                with Image.open(core.media_path(item)) as im:
                    parts += [("text", text), ("image", pad_square(im, side))]
                text = ""
            elif kind == "video":
                try:
                    src_duration, frames = core.video_frames(core.media_path(item), int(rw["video_frames"]))
                except ImportError:
                    src_duration, frames = item.get("duration", 0), []
                text += f"{label} duration: {src_duration:.6f}s. Frames follow in source order."
                for ts, im in frames:
                    text += f"{label} frame near source time {ts:.6f}s."
                    parts += [("text", text), ("image", pad_square(im, side))]
                    text = ""
    if text:
        parts.append(("text", text))
    if task == "Ref2VA":
        system = SYSTEM_REF + guide_text(cfg, "ref")
    else:
        system = SYSTEM_BASE.format(task=task) + guide_text(cfg, "base")
    return system.strip(), parts


# ---------------------------------------------------------------- providers

def jpeg_b64(im):
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode()


def rewrite_local(cfg, system, parts, model=None, env=None):
    """ComfyUI TextGenerate with the quantized H3 rewriter: Qwen chat text + vision images."""
    rw = cfg["rewriter"]
    inp = core.input_dir(cfg)
    tag = uuid.uuid4().hex[:8]
    names = []
    body = ""
    for kind, p in parts:
        if kind == "text":
            body += p
        else:
            name = f"h3s_rw_{tag}_{len(names)}.jpg"
            p.convert("RGB").save(inp / name, quality=92)
            names.append(name)
            body += graphs.VISION
    if env is None:
        from doctor import DOCTOR
        env = DOCTOR.env()
    wf, _ = graphs.build_textgen(env, system=system, parts_text=body, image_names=names, rw=rw,
                                 model=model or rw.get("model"))
    try:
        entry = core.wait_prompt(cfg, core.queue_prompt(cfg, wf), timeout=1200)
    finally:
        for name in names:
            (inp / name).unlink(missing_ok=True)
    if cfg.get("free_after_rewrite"):
        try:
            core.comfy(cfg, "/free", {"unload_models": True, "free_memory": True})
        except Exception:
            pass
    out = entry.get("outputs", {}).get(graphs.TEXTGEN_OUT, {}).get("text", [])
    text = "".join(out if isinstance(out, list) else [str(out)]).strip()
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def http_json(url, payload=None, headers=None, timeout=600, retries=2):
    """JSON request; transient 500/502/503 are retried."""
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET",
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (500, 502, 503) and retries > 0:
            time.sleep(3)
            return http_json(url, payload, headers, timeout, retries - 1)
        detail = e.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(detail)
            if isinstance(parsed, list) and parsed:
                parsed = parsed[0]
            err = parsed.get("error", detail)
            detail = err.get("message", err) if isinstance(err, dict) else err
        except (ValueError, AttributeError):
            pass
        raise RuntimeError(f"HTTP {e.code}: {str(detail)[:600]}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Uç noktaya bağlanılamadı: {e.reason}")


GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"


def rewrite_gemini(gm, rw, system, parts, max_tokens=None):
    if not gm.get("api_key"):
        raise UserError("Gemini API anahtarı girilmemiş (Ayarlar → Prompt iyileştirme sağlayıcısı)")
    model = (gm.get("model") or "gemini-3.8-flash").strip()
    contents = [{"text": p} if kind == "text" else {"inline_data": {"mime_type": "image/jpeg", "data": jpeg_b64(p)}}
                for kind, p in parts]
    payload = {"contents": [{"role": "user", "parts": contents}],
               "generationConfig": {"temperature": float(rw["temperature"]), "topP": float(rw["top_p"]),
                                    "maxOutputTokens": int(max_tokens or rw["max_length"])}}
    if system:
        payload["system_instruction"] = {"parts": [{"text": system}]}
    out = http_json(f"{GEMINI_BASE}/models/{urllib.parse.quote(model)}:generateContent", payload,
                    {"x-goog-api-key": gm["api_key"]})
    try:
        return "".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"] if not p.get("thought")).strip()
    except (KeyError, IndexError):
        raise RuntimeError("Gemini içerik döndürmedi: " + json.dumps(out, ensure_ascii=False)[:400])


def openai_url(base):
    base = (base or "").strip().rstrip("/")
    if not base:
        raise UserError("OpenAI uyumlu uç nokta adresi girilmemiş (Ayarlar)")
    return base if base.endswith("/chat/completions") else base + "/chat/completions"


def rewrite_openai(oa, rw, system, parts, max_tokens=None):
    content = [{"type": "text", "text": p} if kind == "text" else
               {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + jpeg_b64(p)}} for kind, p in parts]
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": content}]
    payload = {"model": (oa.get("model") or "").strip() or "default", "messages": messages,
               "temperature": float(rw["temperature"]), "top_p": float(rw["top_p"]),
               "max_tokens": int(max_tokens or rw["max_length"])}
    headers = {"Authorization": "Bearer " + oa["api_key"]} if oa.get("api_key") else {}
    out = http_json(openai_url(oa.get("base_url")), payload, headers)
    try:
        text = out["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise RuntimeError("Uç nokta içerik döndürmedi: " + json.dumps(out, ensure_ascii=False)[:400])
    if isinstance(text, list):
        text = "".join(c.get("text", "") for c in text)
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()


def chat(cfg, provider, system, parts, max_tokens=None, knobs=None, model=None):
    """One call to the chosen provider. knobs override temperature / top_p."""
    rw = dict(cfg["rewriter"], **(knobs or {}))
    if provider == "gemini":
        gm = dict(cfg["rewriter"]["gemini"])
        if model:
            gm["model"] = model
        return rewrite_gemini(gm, rw, system, parts, max_tokens)
    if provider == "openai":
        oa = dict(cfg["rewriter"]["openai"])
        if model:
            oa["model"] = model
        return rewrite_openai(oa, rw, system, parts, max_tokens)
    from doctor import DOCTOR
    DOCTOR.require("rewriter_local")
    cfg2 = dict(cfg, rewriter=dict(rw, max_length=int(max_tokens or rw["max_length"])))
    return rewrite_local(cfg2, system, parts, model=model)


def record_rewrite_time(seconds):
    with core.lock:
        stats = core.load_json(core.STATS_PATH, {})
        stats["rewrite"] = round(stats.get("rewrite", seconds) * 0.6 + seconds * 0.4, 1)
        core.save_json(core.STATS_PATH, stats)


def rewrite(cfg, req, extra=""):
    """Video prompt improve: returns {"prompt", "seconds_used", "task", "provider"}."""
    if not (req.get("prompt") or "").strip():
        raise UserError("Önce bir açıklama yaz")
    tagged, chosen, task, src = collect(cfg, req, req["prompt"])
    duration = float(req.get("seconds", 10))
    system, parts = rewrite_message(cfg, tagged, chosen, task, duration, req.get("skill"), src, extra)
    provider = req.get("provider") or cfg["rewriter"].get("provider", "local")
    t0 = time.time()
    text = chat(cfg, provider, system, parts)
    if not text:
        raise RuntimeError("Prompt iyileştirici boş yanıt döndürdü")
    text = finalize(text, task, duration)
    used = round(time.time() - t0, 1)
    record_rewrite_time(used)
    return {"prompt": text, "seconds_used": used, "task": task, "provider": provider}


# ---------------------------------------------------------------- pictures

def image_refs(req, text, engine):
    """Reference pictures for the picture engines and the prompt with @GörselN turned into <Picture N>.
    Without any @ mention every tray picture is used, in order (Picture 1 = the one edited)."""
    index = {i["id"]: i for i in core.library_index()}
    tray = [t for t in req.get("tray", []) if index.get(t["id"], {}).get("kind") == "image"]
    if core.MENTION_RE.search(text):
        tagged, chosen = core.resolve_mentions(text, tray)
        refs = chosen["image"]
    else:
        tagged, refs = text, [index[t["id"]] for t in tray]
    limit = 8 if engine == "ph3" else 16
    if len(refs) > limit:
        raise UserError(f"{'P-H3' if engine == 'ph3' else 'H3-Image'} en fazla {limit} referans görsel alır "
                        "(1. görsel düzenlenen görsel)")
    return tagged, refs


def image_spec(cfg, engine):
    key = "spec_ph3" if engine == "ph3" else "spec_h3image"
    path = Path(cfg["image"].get(key) or "")
    if not path.is_file():
        path = core.GUIDES / ("p_h3_image_spec.txt" if engine == "ph3" else "h3_image_spec.txt")
    return path.read_text(encoding="utf-8")


def rewrite_image_prompt(cfg, tagged, refs, engine, provider=None):
    """Picture prompt improve with local (TextGenerate + picture spec), Gemini or OpenAI-compatible."""
    rw = cfg["rewriter"]
    provider = provider or rw.get("provider", "local")
    system = image_spec(cfg, engine) + "\n\nReturn only the final rewritten prompt, nothing else."
    parts = [("text", f"User input: {tagged}\nNumber of input images: {len(refs)}\n")]
    for i, item in enumerate(refs, 1):
        with Image.open(core.media_path(item)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((int(rw["image_side"]),) * 2)  # keep its real shape: the spec reads the ratio off it
            parts += [("text", f"<Picture {i}>:"), ("image", im)]
    out = chat(cfg, provider, system, parts, max_tokens=2048, model=(rw.get("image_model") or None)
               if provider == "local" else None)
    out = re.sub(r"^```\w*\n|\n```$", "", out.strip())
    m = re.search(r"\{.*\}", out, flags=re.S)
    if m:
        try:
            data = json.loads(m.group(0))
            out = str(data.get("rewritten_prompt") or data.get("expanded_caption") or data.get("prompt") or out).strip()
        except ValueError:
            pass
    if not out:
        raise RuntimeError("Prompt iyileştirici boş yanıt döndürdü")
    return out


def rewrite_image(cfg, b, engine):
    t0 = time.time()
    tagged, refs = image_refs(b, b.get("prompt", ""), engine)
    if not tagged.strip():
        raise UserError("Önce bir açıklama yaz")
    provider = b.get("provider") or cfg["rewriter"].get("provider", "local")
    text = rewrite_image_prompt(cfg, tagged, refs, engine, provider)
    used = round(time.time() - t0, 1)
    return {"prompt": text, "task": "Edit" if refs else "T2I", "seconds_used": used, "provider": provider,
            "engine": engine}


def test_rewriter(cfg, body):
    """Ayarlar → Doğrula: a tiny call to the chosen endpoint, plus its model list when it offers one."""
    provider = body.get("provider")
    if provider not in ("gemini", "openai"):
        raise UserError("Yerel model için doğrulama gerekmez")
    conf = dict(cfg["rewriter"].get(provider, {}))
    given = {k: v for k, v in (body.get("conf") or {}).items() if v not in ("", None)}
    if provider == "openai" and given.get("base_url") and not given.get("api_key") and \
            (not conf.get("base_url") or openai_url(given["base_url"]) != openai_url(conf["base_url"])):
        conf["api_key"] = ""  # the stored key only goes to the stored endpoint, never to a new address
    conf.update(given)
    rw = dict(cfg["rewriter"], temperature=0.2, top_p=0.9)
    ping = [("text", "Reply with the single word OK.")]
    t0 = time.time()
    models = []
    if provider == "gemini":
        reply = rewrite_gemini(conf, rw, "", ping, max_tokens=512)
        try:
            listed = http_json(f"{GEMINI_BASE}/models?pageSize=200", headers={"x-goog-api-key": conf["api_key"]}, timeout=30)
            models = [m["name"].split("/", 1)[-1] for m in listed.get("models", [])
                      if "generateContent" in m.get("supportedGenerationMethods", []) and "gemini" in m["name"]]
        except Exception:
            pass
    else:
        reply = rewrite_openai(conf, rw, "", ping, max_tokens=512)
        try:
            base = openai_url(conf.get("base_url")).rsplit("/chat/completions", 1)[0]
            headers = {"Authorization": "Bearer " + conf["api_key"]} if conf.get("api_key") else {}
            models = [m["id"] for m in http_json(base + "/models", headers=headers, timeout=20).get("data", [])]
        except Exception:
            pass
    return {"ok": True, "reply": reply[:80], "ms": int((time.time() - t0) * 1000), "models": models}


# ---------------------------------------------------------------- OpenRouter model list (Ayarlar model picker)

OPENROUTER_BASE = "https://openrouter.ai/api/v1"
MODELS_TTL = 600  # seconds the OpenRouter list is kept in memory
_models_cache = {}  # provider -> {"t": fetched epoch, "models": [...]}
_models_lock = threading.Lock()


def is_openrouter(url):
    host = (urllib.parse.urlparse((url or "").strip()).hostname or "").lower()
    return host == "openrouter.ai" or host.endswith(".openrouter.ai")


def _per_million(value):
    """OpenRouter prices are USD per token as strings: "0" = free, "-1" or missing = unknown (None)."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v < 0:
        return None
    return round(v * 1_000_000, 6)


def _compact_model(m):
    arch = m.get("architecture") or {}
    ins = [str(x).lower() for x in arch.get("input_modalities") or []]
    if not ins and arch.get("modality"):  # older shape: "text+image->text"
        ins = arch["modality"].split("->", 1)[0].lower().split("+")
    outs = [str(x).lower() for x in arch.get("output_modalities") or []]
    price = m.get("pricing") or {}
    ctx = m.get("context_length") or (m.get("top_provider") or {}).get("context_length")
    return {"id": m["id"], "name": m.get("name") or m["id"], "context_length": int(ctx) if ctx else None,
            "prompt": _per_million(price.get("prompt")), "completion": _per_million(price.get("completion")),
            "vision": "image" in ins, "text_out": not outs or "text" in outs}


def llm_models(cfg, provider, refresh=False):
    """GET /api/llm/models: the OpenRouter catalogue for the Ayarlar model picker, cached for MODELS_TTL.
    Prices are USD per 1M tokens (None = unknown). The stored OpenAI-compatible key is sent only when it belongs
    to OpenRouter, and never leaves the server."""
    if provider != "openrouter":
        raise UserError("Model listesi yalnız OpenRouter için alınabilir")
    now = time.time()
    with _models_lock:
        hit = _models_cache.get(provider)
        if hit and not refresh and now - hit["t"] < MODELS_TTL:
            return {"provider": provider, "fetched": hit["t"], "cached": True, "models": hit["models"]}
    oa = cfg["rewriter"].get("openai") or {}
    headers = {"Authorization": "Bearer " + oa["api_key"]} \
        if oa.get("api_key") and is_openrouter(oa.get("base_url")) else {}
    try:
        data = http_json(OPENROUTER_BASE + "/models", headers=headers, timeout=20, retries=1).get("data") or []
        models = []
        for m in data:
            if isinstance(m, dict) and m.get("id"):
                item = _compact_model(m)
                if item.pop("text_out"):
                    models.append(item)
    except (RuntimeError, ValueError, OSError, AttributeError, TypeError) as e:
        if hit:  # an older list beats none
            return {"provider": provider, "fetched": hit["t"], "cached": True, "stale": True, "models": hit["models"]}
        raise UserError(f"OpenRouter model listesi alınamadı — internet bağlantısını kontrol et ({e})")
    models.sort(key=lambda x: x["id"])
    with _models_lock:
        _models_cache[provider] = {"t": now, "models": models}
    return {"provider": provider, "fetched": now, "cached": False, "models": models}
