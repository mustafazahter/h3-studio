"""Film Ajanı: templates, planner prompts, contract checks and the resumable pipeline.

Stages: plan -> character_sheet -> keyframes -> storyboard_approval -> shots -> join_audio (all optional except
plan, shots, join). Every run lives in DATA/film/<run_id>.json; the worker reads and writes it after each step,
so a dropped runtime resumes from the last finished step (POST /api/film/start again).
"""
import copy
import json
import re
import threading
import time

import audio
import core
import jobs
import rewriter
from core import UserError
from doctor import DOCTOR

TEMPLATES = {
    "default": {"name": "Varsayılan", "max_seconds": 60,
                "description": "60 saniyeye kadar kısa film: bölümlere ayrılır, üretilir ve birleştirilir."},
    "shotlist": {"name": "Yönetmen shotlist'i", "max_seconds": 180,
                 "description": "Stil öneki + numaralı sahneler; her sahne ≤15 sn prompt'lara bölünür "
                                "(Karakterler → Sahne → CUT 1/2/3)."},
}
STAGES = [("plan", "Plan"), ("character_sheet", "Karakter sayfası"), ("keyframes", "Referans kareler"),
          ("storyboard_approval", "Storyboard onayı"), ("shots", "Video çekimleri"), ("join_audio", "Birleştirme / ses")]
SHOT_STATUS = {"waiting": "Bekliyor", "prompting": "Prompt hazırlanıyor", "frame": "Kare üretiliyor",
               "video": "Video üretiliyor", "done": "Tamam", "error": "Hata", "skipped": "Atlandı"}
DEFAULT_OPTIONS = {"keyframes": False, "storyboard": False, "keyframe_use": "first_frame", "character_sheet": False,
                   "transition": "auto", "music": "none", "dialogue": True, "audio_level": True, "rewrite": True,
                   "aspect": "16:9", "resolution": "720P", "intensity": "off", "profile": "", "image_engine": "auto",
                   "audio_quality": "", "audio_post": False}
CPS = 2.6  # spoken words per second a shot can carry
REF_ROLES = {"character": "a character", "location": "a location", "product": "a product or prop"}  # planner hints
STYLE_PREFIX_FILE = core.GUIDES / "shotlist_style_prefix.txt"
FILM_LOCK = threading.RLock()
RUNNING = {}
CANCEL = set()


def default_style_prefix():
    return STYLE_PREFIX_FILE.read_text(encoding="utf-8").strip() if STYLE_PREFIX_FILE.is_file() else ""


# ---------------------------------------------------------------- storage

def run_path(run_id):
    if not re.fullmatch(r"[0-9a-f]{6,32}", run_id or ""):
        raise UserError("Geçersiz film kimliği")
    return core.FILM_DIR / f"{run_id}.json"


def load_run(run_id):
    p = run_path(run_id)
    if not p.is_file():
        raise UserError("Film çalışması bulunamadı")
    return json.loads(p.read_text(encoding="utf-8"))


def save_run(run):
    with FILM_LOCK:
        run["updated"] = time.time()
        core.save_json(run_path(run["id"]), run)
    return run


def mutate(run_id, fn):
    with FILM_LOCK:
        run = load_run(run_id)
        fn(run)
        return save_run(run)


def log(run_id, text):
    mutate(run_id, lambda r: r.setdefault("log", []).append([round(time.time()), text]))


def list_runs():
    core.FILM_DIR.mkdir(parents=True, exist_ok=True)
    out = []
    for p in core.FILM_DIR.glob("*.json"):
        try:
            r = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
        out.append({k: r.get(k) for k in ("id", "created", "updated", "status", "template", "title", "seconds",
                                          "idea", "error")} | {"shots": len(r.get("shots", [])),
                                                               "done": sum(1 for s in r.get("shots", [])
                                                                           if s.get("status") == "done")})
    return sorted(out, key=lambda r: -(r.get("created") or 0))


def set_stage(run, stage, status):
    for s in run["stages"]:
        if s["id"] == stage:
            s["status"] = status


# ---------------------------------------------------------------- planner prompts

SHOTLIST_SYSTEM = """You are a top film director and cinematographer. Plan a {total}-second film for MiniMax H3, a model
that generates video and its sound together; every generation is one prompt of at most 15 seconds.
Reference pictures available: {labels}.

Return ONLY one JSON object, no commentary:
{{"title": "film title in the user's language",
  "logline": "one sentence in the user's language",
  {music_field}"characters": [{{"id": "C1", "name": "NAME", "ref": "Görsel1 or null",
                  "anchor": "short, specific, vivid look: age, hair, face details, wardrobe, props"}}],
  "scenes": [{{"number": 1, "description": "one line in the user's language: what happens",
              "location": "place, time of day, weather",
              {scene_music}"prompts": [{{"seconds": 15,
                           "characters": ["C1"],
                           "refs": ["Görsel1"],
                           "scene": "1-2 sentences of geo-spatial blocking: where each character is relative to the
                                     location and to each other, what is between them, where the light comes from",
                           "cuts": [{{"shot": "shot type, lens, height, movement (e.g. Wide static, 35mm, eye-level)",
                                     "action": "acting beat: gesture, eye-line, breath, micro-pause, what the camera and
                                                the light do",
                                     "dialogue": [{{"who": "C1", "line": "spoken line in its original language."}}]}}],
                           "audio": "diegetic ambient SFX and room tone for this prompt",
                           "end_state": "the last moment: where everyone is, pose, what they hold"}}]}}]}}

Rules:
- The prompts' seconds add up to exactly {total}. Every prompt is 5 to 15 seconds; a scene longer than 15 seconds
  is split into several prompts (they become 3a, 3b ...). Use 1-3 cuts per prompt and fill its whole duration.
- Carry continuity: characters keep wardrobe, wounds, wetness, props and emotional state from prompt to prompt;
  each prompt starts from the previous prompt's end_state.
- Write what a camera can see and a microphone can hear; no inner thoughts.
- {dialogue_rule}
- Audio is diegetic sound plus dialogue; {music_rule} No subtitles or on-screen text.
- refs only use the labels listed above; a character who appears in a prompt has their picture in its refs.
- Prompt text (scene, shot, action, audio, anchor) is English; dialogue stays in its original language and every
  line ends with a period."""

DEFAULT_SYSTEM = """You are a short-film director. Plan a {total}-second short film from the user's instruction and
reference pictures (labels: {labels}), split into {n} segments; each segment is one video generation of 5 to 15
seconds and the segments play back to back.

Return ONLY one JSON object, no commentary:
{{"title": "title in the user's language",
  "logline": "one sentence in the user's language",
  {music_field}"bible": {{"characters": [{{"ref": "Görsel1", "name": "NAME", "look": "appearance and wardrobe, one sentence"}}],
            "location": "main location, time and light, one sentence",
            "style": "visual style, one sentence"}},
  "segments": [{{"seconds": 10,
                "refs": ["Görsel1"],
                "action": "what visibly happens: who is where, the concrete action, how the camera moves",
                "dialogue": [{{"who": "NAME", "line": "spoken line in its original language."}}],
                "sound": "ambient sound and effects",
                {seg_music}"end_state": "the last moment of this segment: where everyone is, pose, what they hold"}}]}}

Rules:
- One segment does one thing; segment k starts from segment k-1's end_state; the last segment resolves the story.
- {dialogue_rule}
- refs only use the labels above; a character who appears in a segment has their picture in its refs.
- The seconds of all segments add up to exactly {total}.
- Write visible, filmable things in English (dialogue stays in its original language); no inner thoughts.
- Sound is ambient effects plus dialogue; {music_rule} No subtitles."""

REVISE = """Below is the current plan JSON of this film. The user wants this change: {message}

Change only what the user asked for and keep everything else word for word. Return the complete revised JSON in
the same format with the same total of {total} seconds.

Current plan:
{plan}"""


def music_rule(opt):
    return {"none": "no music at all (non_diegetic_music is none).",
            "per_scene": "each scene may carry a short music description in \"music\" that fits its mood.",
            "whole_film": "one piece of music runs under the whole film: describe it once in \"music\"."}.get(
        opt, "no music at all.")


def planner_system(run):
    opts = run["options"]
    labels = [f"Görsel{i}" for i in range(1, len(run["images"]) + 1)]
    total = int(run["seconds"])
    dialogue_rule = ("Dialogue is allowed; a prompt carries at most about seconds x 2.5 spoken words; it can also be"
                     " silent." if opts.get("dialogue", True) else
                     "No dialogue at all: every dialogue array is empty and characters act silently.")
    if run["template"] == "shotlist":
        return SHOTLIST_SYSTEM.format(
            total=total, labels=", ".join(labels) or "(none)", dialogue_rule=dialogue_rule,
            music_rule=music_rule(opts.get("music")),
            music_field='"music": "one music description for the whole film", ' if opts.get("music") == "whole_film" else "",
            scene_music='"music": "music for this scene or empty", ' if opts.get("music") == "per_scene" else "")
    n = max(1, -(-total // 15))
    return DEFAULT_SYSTEM.format(
        total=total, labels=", ".join(labels) or "(none)", n=n, dialogue_rule=dialogue_rule,
        music_rule=music_rule(opts.get("music")),
        music_field='"music": "one music description for the whole film", ' if opts.get("music") == "whole_film" else "",
        seg_music='"music": "music for this segment or empty", ' if opts.get("music") == "per_scene" else "")


def parse_json(text):
    text = re.sub(r"^```\w*\n|\n```$", "", (text or "").strip())
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        return None
    for candidate in (m.group(0), re.sub(r",\s*([}\]])", r"\1", m.group(0))):
        try:
            return json.loads(candidate)
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------- contract checks

def _num(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def words(text):
    return len(re.findall(r"\w+", text or ""))


MUSIC_FALLBACK = "a restrained cinematic instrumental score that follows the mood of the film"


def check_music(plan, music, errors, fixes, final):
    """whole_film needs one music description; ask the planner once, then fall back so the option is never lost."""
    if music != "whole_film" or not isinstance(plan, dict) or str(plan.get("music") or "").strip():
        return
    if final:
        plan["music"] = MUSIC_FALLBACK
        fixes.append("Müzik tarifi yoktu → genel bir film müziği yazıldı")
    else:
        errors.append("\"music\" alanı eksik: tüm film için tek bir müzik tarifi yaz")


def check_shotlist(plan, labels, total, dialogue=True, music="none", final=False):
    """Mechanical slips are fixed here; content problems are returned for one correction round."""
    errors, fixes = [], []
    scenes = plan.get("scenes") if isinstance(plan, dict) else None
    if not isinstance(scenes, list) or not scenes:
        return plan, ["\"scenes\" dizisi yok"], fixes
    chars = {c.get("id") for c in plan.get("characters") or [] if isinstance(c, dict)}
    prompts = []
    for si, sc in enumerate(scenes, 1):
        if not isinstance(sc, dict) or not isinstance(sc.get("prompts"), list) or not sc["prompts"]:
            errors.append(f"Sahne {si}: prompts dizisi yok")
            continue
        sc["number"] = si
        for p in sc["prompts"]:
            if not isinstance(p, dict):
                errors.append(f"Sahne {si}: prompt nesne değil")
                continue
            sec = _num(p.get("seconds"), 0)
            if not 5 <= sec <= 15:
                fixes.append(f"Sahne {si}: {sec:g} sn → 5–15 aralığına çekildi")
                sec = min(15.0, max(5.0, sec or 10.0))
            p["seconds"] = sec
            p["refs"] = [r for r in p.get("refs") or [] if isinstance(r, str) and r.strip()]  # small planners emit [null]
            bad = [r for r in p["refs"] if r not in labels]
            if bad:
                errors.append(f"Sahne {si}: refs olmayan etiket kullanıyor {bad} (yalnız {labels})")
            p["refs"] = [r for r in p.get("refs") or [] if r in labels]
            if not str(p.get("scene", "")).strip():
                errors.append(f"Sahne {si}: 'scene' (konumlandırma) boş")
            cuts = p.get("cuts")
            if not isinstance(cuts, list) or not cuts:
                errors.append(f"Sahne {si}: en az bir CUT gerekli")
                p["cuts"] = []
            for c in p["cuts"]:
                if not isinstance(c, dict) or len(str(c.get("action", ""))) < 12:
                    errors.append(f"Sahne {si}: bir CUT'ın action'ı çok kısa")
                if not dialogue and isinstance(c, dict):
                    c["dialogue"] = []
            spoken = sum(words(d.get("line")) for c in p["cuts"] if isinstance(c, dict)
                         for d in c.get("dialogue") or [] if isinstance(d, dict))
            if spoken > sec * CPS * 1.3:
                errors.append(f"Sahne {si}: {spoken} kelime diyalog {sec:g} sn için fazla (en fazla ~{int(sec * CPS)})")
            unknown = [c for c in p.get("characters") or [] if chars and c not in chars]
            if unknown:
                fixes.append(f"Sahne {si}: bilinmeyen karakter {unknown} çıkarıldı")
                p["characters"] = [c for c in p.get("characters") or [] if c in chars]
            prompts.append(p)
    secs = [p["seconds"] for p in prompts]
    if secs and abs(sum(secs) - total) > 0.5:
        scale = total / sum(secs)
        for p in prompts[:-1]:
            p["seconds"] = float(min(15, max(5, round(p["seconds"] * scale))))
        prompts[-1]["seconds"] = float(min(15, max(5, total - sum(p["seconds"] for p in prompts[:-1]))))
        fixes.append(f"Toplam {sum(secs):g} sn → {sum(p['seconds'] for p in prompts):g} sn olarak ölçeklendi")
    check_music(plan, music, errors, fixes, final)
    return plan, errors, fixes


def check_default(plan, labels, total, dialogue=True, music="none", final=False):
    errors, fixes = [], []
    segs = plan.get("segments") if isinstance(plan, dict) else None
    if not isinstance(segs, list) or not segs:
        return plan, ["\"segments\" dizisi yok"], fixes
    for k, seg in enumerate(segs, 1):
        if not isinstance(seg, dict):
            errors.append(f"Bölüm {k} nesne değil")
            continue
        sec = _num(seg.get("seconds"), 0)
        if not 5 <= sec <= 15:
            fixes.append(f"Bölüm {k}: {sec:g} sn → 5–15 aralığına çekildi")
            sec = min(15.0, max(5.0, sec or 8.0))
        seg["seconds"] = sec
        seg["refs"] = [r for r in seg.get("refs") or [] if isinstance(r, str) and r.strip()]
        bad = [r for r in seg["refs"] if r not in labels]
        if bad:
            errors.append(f"Bölüm {k}: refs olmayan etiket kullanıyor {bad} (yalnız {labels})")
        seg["refs"] = [r for r in seg.get("refs") or [] if r in labels]
        if len(str(seg.get("action", ""))) < 15:
            errors.append(f"Bölüm {k}: action çok kısa; görünen somut hareketi ve kamerayı yaz")
        if not str(seg.get("end_state", "")).strip():
            errors.append(f"Bölüm {k}: end_state eksik (sonraki bölüm buradan başlar)")
        if not dialogue:
            seg["dialogue"] = []
        spoken = sum(words(d.get("line")) for d in seg.get("dialogue") or [] if isinstance(d, dict))
        if spoken > sec * CPS * 1.3:
            errors.append(f"Bölüm {k}: {spoken} kelime diyalog {sec:g} sn için fazla")
    secs = [s["seconds"] for s in segs if isinstance(s, dict)]
    if secs and abs(sum(secs) - total) > 0.5:
        scale = total / sum(secs)
        for s in segs[:-1]:
            s["seconds"] = float(min(15, max(5, round(s["seconds"] * scale))))
        segs[-1]["seconds"] = float(min(15, max(5, total - sum(s["seconds"] for s in segs[:-1]))))
        fixes.append(f"Toplam {sum(secs):g} sn → {sum(s['seconds'] for s in segs):g} sn olarak ölçeklendi")
    check_music(plan, music, errors, fixes, final)
    return plan, errors, fixes


def default_to_shotlist(plan):
    """The default template's segments, in the shared scenes -> prompts -> cuts shape."""
    bible = plan.get("bible") or {}
    chars = [{"id": f"C{i}", "name": c.get("name", ""), "ref": c.get("ref"), "anchor": c.get("look", "")}
             for i, c in enumerate(bible.get("characters") or [], 1) if isinstance(c, dict)]
    by_name = {c["name"]: c["id"] for c in chars}
    by_ref = {c["ref"]: c["id"] for c in chars if c.get("ref")}
    scenes = []
    for k, seg in enumerate(plan.get("segments") or [], 1):
        dialogue = [{"who": by_name.get(d.get("who"), d.get("who")), "line": d.get("line", "")}
                    for d in seg.get("dialogue") or [] if isinstance(d, dict)]
        scenes.append({"number": k, "description": str(seg.get("action", ""))[:120], "location": bible.get("location", ""),
                       "music": str(seg.get("music") or ""),
                       "prompts": [{"seconds": seg["seconds"], "refs": seg.get("refs", []),
                                    "characters": [by_ref[r] for r in seg.get("refs", []) if r in by_ref],
                                    "scene": bible.get("location", ""),
                                    "cuts": [{"shot": "", "action": seg.get("action", ""), "dialogue": dialogue}],
                                    "audio": seg.get("sound", ""), "end_state": seg.get("end_state", "")}]})
    return {"title": plan.get("title", ""), "logline": plan.get("logline", ""), "characters": chars,
            "style": bible.get("style", ""), "music": str(plan.get("music") or ""), "scenes": scenes, "source": "default"}


def flatten(plan):
    """[{id: "1" | "3a", scene, index, prompt}] in playback order."""
    out = []
    for sc in plan.get("scenes", []):
        ps = sc.get("prompts", [])
        for i, p in enumerate(ps):
            sid = str(sc["number"]) if len(ps) == 1 else f"{sc['number']}{chr(ord('a') + i)}"
            out.append({"id": sid, "scene": sc["number"], "index": i, "prompt": p})
    return out


# ---------------------------------------------------------------- rendering prompts

def _char(plan, cid):
    return next((c for c in plan.get("characters", []) if c.get("id") == cid or c.get("name") == cid), None)


def _name(plan, cid):
    c = _char(plan, cid)
    return (c.get("name") if c else None) or str(cid or "")


def render_prompt(run, shot_id, tags=True, extra_refs=None):
    """One planned prompt -> the H3 prompt (style prefix, Characters, Scene, CUTs, soundscape, music).

    tags=True writes @GörselN mentions (Ref2VA resolves them to <Picture N>); False writes plain names (I2VA).
    extra_refs: [(label, role)] extra pictures appended to the tray, e.g. ("Görsel5", "the character sheet")."""
    plan = run["plan"]
    flat = flatten(plan)
    item = next((s for s in flat if s["id"] == shot_id), None)
    if item is None:
        raise UserError(f"Çekim bulunamadı: {shot_id}")
    p = item["prompt"]
    scene = next(sc for sc in plan["scenes"] if sc["number"] == item["scene"])
    lines = []
    prefix = (run.get("style_prefix") or "").strip() if run["template"] == "shotlist" else (plan.get("style") or "")
    if prefix:
        lines += [prefix, ""]
    lines.append("Characters:")
    used = p.get("characters") or [c["id"] for c in plan.get("characters", []) if c.get("ref") in (p.get("refs") or [])]
    for cid in used:
        c = _char(plan, cid)
        if not c:
            continue
        ref = f" (@{c['ref']})" if tags and c.get("ref") in (p.get("refs") or []) else ""
        lines.append(f"{c.get('name', cid).upper()}{ref} — {c.get('anchor', '')}".rstrip(" —"))
    for r in p.get("refs") or []:
        if tags and not any((_char(plan, cid) or {}).get("ref") == r for cid in used):
            lines.append(f"Reference: @{r}.")
    for label, role in extra_refs or []:
        lines.append(f"@{label} is {role}." if tags else f"Use {role}.")
    idx = flat.index(item)
    prev = flat[idx - 1] if idx else None
    lines += ["", "Scene:", f"{scene.get('location', '')}. {p.get('scene', '')}".strip(". ").strip() + "."]
    if prev and prev["prompt"].get("end_state"):
        lines.append(f"It continues directly from: {prev['prompt']['end_state']}")
    for n, cut in enumerate(p.get("cuts", []), 1):
        head = f"CUT {n}" + (f" — {cut.get('shot')}" if cut.get("shot") else "") + ":"
        body = str(cut.get("action", "")).strip()
        talk = [f'{_name(plan, d.get("who")).upper()} says: "{d.get("line", "").strip()}"'
                for d in cut.get("dialogue") or [] if isinstance(d, dict) and d.get("line")]
        if not talk and run["options"].get("dialogue", True) is False:
            body += " Everyone acts silently."
        lines += ["", head, " ".join([body] + talk)]
    if p.get("end_state"):
        lines += ["", f"The shot ends on: {p['end_state']}"]
    music = ""
    opt = run["options"].get("music", "none")
    if opt == "per_scene":
        music = scene.get("music") or ""
    elif opt == "whole_film":
        music = plan.get("music") or ""
        if music:
            music += " (the same piece continues from the previous shot)"
    lines += ["", "overall_soundscape: " + (p.get("audio") or rewriter.DEFAULT_SOUNDSCAPE),
              "", "non_diegetic_music: " + (music or "N/A")]
    return rewriter.polish_dialogue("\n".join(lines))


def keyframe_prompt(run, shot_id):
    plan = run["plan"]
    item = next(s for s in flatten(plan) if s["id"] == shot_id)
    p = item["prompt"]
    scene = next(sc for sc in plan["scenes"] if sc["number"] == item["scene"])
    cut = (p.get("cuts") or [{}])[0]
    chars = "; ".join(f"{_name(plan, c)}: {(_char(plan, c) or {}).get('anchor', '')}" for c in p.get("characters") or [])
    style = "Photorealistic film still, natural light, physical cine lens, shallow depth of field."
    return (f"{style} The first frame of a shot: {cut.get('shot') or 'cinematic framing'}. "
            f"{scene.get('location', '')}. {p.get('scene', '')} {cut.get('action', '')} "
            f"Characters: {chars}. Keep every character's face, hair and wardrobe exactly as in the reference pictures. "
            "No text, no subtitles.").strip()


def character_sheet_prompt(run):
    plan = run["plan"]
    names = ", ".join(f"{c.get('name')} ({c.get('anchor', '')})" for c in plan.get("characters", []))
    return ("A clean character reference sheet on a neutral light-grey background. For each character: a front view, "
            "a three-quarter view and a side view, full body, standing, same scale, evenly lit. Keep faces, hair, "
            f"body and wardrobe exactly as in the reference pictures. Characters: {names}. No text, no labels.")


# ---------------------------------------------------------------- API

def options_of(b):
    opts = dict(DEFAULT_OPTIONS)
    opts.update({k: v for k, v in (b.get("options") or {}).items() if k in DEFAULT_OPTIONS})
    for k in ("aspect", "resolution", "intensity"):
        if b.get(k):
            opts[k] = b[k]
    if opts["keyframe_use"] not in ("first_frame", "reference"):
        opts["keyframe_use"] = "first_frame"
    if opts["transition"] not in ("cut", "extend", "auto"):
        opts["transition"] = "auto"
    if opts["music"] not in ("none", "per_scene", "whole_film"):
        opts["music"] = "none"
    if not opts["keyframes"]:
        opts["storyboard"] = False
    return opts


def plan(cfg, b):
    template = b.get("template", "default")
    if template not in TEMPLATES:
        raise UserError("Bilinmeyen planlama şablonu")
    idea = (b.get("idea") or "").strip()
    if not idea:
        raise UserError("Bir fikir veya senaryo yaz")
    try:
        seconds = int(float(b.get("seconds", 30)))
    except (TypeError, ValueError):
        raise UserError("Toplam süre geçersiz")
    limit = min(TEMPLATES[template]["max_seconds"], int(cfg["agent"].get("max_seconds", 180)))
    if not 10 <= seconds <= limit:
        raise UserError(f"Toplam süre 10 ile {limit} saniye arasında olmalı")
    images, roles = [], []
    for t in b.get("tray") or []:
        aid = t["id"] if isinstance(t, dict) else t
        a = core.asset(aid)
        if a["kind"] == "image":
            images.append(aid)
            role = t.get("role") if isinstance(t, dict) else None
            roles.append(role if role in REF_ROLES else None)
    planner = b.get("planner") or cfg["agent"].get("provider", "gemini")
    if planner not in ("gemini", "openai", "local"):
        raise UserError("Bilinmeyen planlayıcı")
    run_id = core.new_id(10)
    run = {"id": run_id, "created": time.time(), "status": "planning", "template": template, "idea": idea,
           "images": images, "roles": roles, "tray": [{"id": i} for i in images], "seconds": seconds, "planner": planner,
           "options": options_of(b), "project": b.get("project") or None,
           "style_prefix": (b.get("style_prefix") or default_style_prefix()) if template == "shotlist" else "",
           "stages": [{"id": s, "label": label, "status": "waiting"} for s, label in STAGES], "shots": [],
           "log": [], "plan": None, "title": ""}
    save_run(run)
    core.attach_to_project(run["project"], run=run_id)
    try:
        run = _do_plan(cfg, run)
    except Exception as e:
        msg = str(e)
        mutate(run_id, lambda r: r.update(status="error", error=msg))
        raise RuntimeError(f"Plan oluşturulamadı: {msg}")
    return run


def _planner_call(cfg, run, parts):
    model = cfg["agent"].get(f"{run['planner']}_model") or None
    return rewriter.chat(cfg, run["planner"], planner_system(run), parts, max_tokens=8192,
                         knobs={"temperature": float(cfg["agent"].get("temperature", 0.6)), "top_p": 0.9},
                         model=model if run["planner"] != "local" else None)


def _ref_parts(run):
    from PIL import Image, ImageOps
    parts = []
    roles = run.get("roles") or []
    for i, aid in enumerate(run["images"], 1):
        role = REF_ROLES.get(roles[i - 1]) if i <= len(roles) else None
        with Image.open(core.media_path(core.asset(aid))) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((512, 512))
            parts += [("text", f"Görsel{i}" + (f" (the user marked it as {role}):" if role else ":")), ("image", im)]
    return parts


def _do_plan(cfg, run, revise=None):
    labels = [f"Görsel{i}" for i in range(1, len(run["images"]) + 1)]
    total = int(run["seconds"])
    check = check_shotlist if run["template"] == "shotlist" else check_default
    dialogue = run["options"].get("dialogue", True)
    music = run["options"].get("music", "none")
    parts = _ref_parts(run)
    if revise:
        source = run.get("raw_plan") or run["plan"]
        parts.append(("text", REVISE.format(message=revise, total=total,
                                            plan=json.dumps(source, ensure_ascii=False, indent=1))))
    else:
        parts.append(("text", f"Instruction / script:\n{run['idea']}"))
    t0 = time.time()
    raw = _planner_call(cfg, run, parts)
    data = parse_json(raw)
    errors = ["Çıktı geçerli JSON değil"] if data is None else check(copy.deepcopy(data), labels, total, dialogue, music)[1]
    rounds = 1
    if errors:
        log(run["id"], "Plan kontrolden geçmedi, düzeltmeye gönderildi: " + "; ".join(errors))
        fix = parts + [("text", "Your previous output:\n" + raw[:8000] + "\n\nIt has these problems; fix only them "
                        "and return the complete JSON:\n- " + "\n- ".join(errors))]
        raw2 = _planner_call(cfg, run, fix)
        data2 = parse_json(raw2)
        rounds = 2
        if data2 is not None:
            data, raw = data2, raw2
    if data is None:
        raise RuntimeError("Planlayıcı geçerli JSON döndürmedi: " + raw[:300])
    data, errors, fixes = check(data, labels, total, dialogue, music, final=True)
    unified = data if run["template"] == "shotlist" else default_to_shotlist(data)
    meta = {"seconds": round(time.time() - t0, 1), "rounds": rounds, "errors": errors, "fixes": fixes}
    return apply_plan(run, data, unified, meta)


def apply_plan(run, raw_plan, unified, meta):
    """Store a checked plan; shots whose prompt did not change keep their frame and video."""
    old = {s["id"]: s for s in run.get("shots", [])}
    shots = []
    prev_changed = False  # the shot before this one gets a new clip, so an extension of the old clip is stale
    for s in flatten(unified):
        prev = old.get(s["id"])
        keep = prev and prev.get("prompt_data") == s["prompt"]
        if keep and prev_changed and (prev.get("video") or {}).get("extended"):
            prev = dict(prev, video=None, status="waiting", status_label=SHOT_STATUS["waiting"])
            prev.pop("transition", None)
            changed = True
        else:
            changed = not keep
        prev_changed = changed
        shots.append(prev if keep else {"id": s["id"], "scene": s["scene"], "seconds": s["prompt"]["seconds"],
                                        "prompt_data": s["prompt"], "status": "waiting",
                                        "status_label": SHOT_STATUS["waiting"], "frame": None, "video": None})
    total = sum(s["seconds"] for s in shots)

    def fn(r):
        r.update(plan=unified, raw_plan=raw_plan, plan_meta=meta, shots=shots, status="planned",
                 title=unified.get("title") or r.get("title", ""), total_planned=total, error=None, final=None)
        set_stage(r, "plan", "done")
        for st in r["stages"]:
            if st["id"] != "plan":
                st["status"] = "waiting"
        for sh in r["shots"]:
            sh["text"] = render_prompt(r, sh["id"])
        r.setdefault("log", []).append([round(time.time()), f"Plan hazır ({meta['seconds']} sn, {meta['rounds']} tur)"
                                        + (f"; uyarılar: {'; '.join(meta['errors'])}" if meta["errors"] else "")])
    return mutate(run["id"], fn)


def revise(cfg, b):
    run = load_run(b.get("run_id") or b.get("id"))
    text = (b.get("text") or b.get("message") or "").strip()
    if not text:
        raise UserError("Ne değişsin? Tek cümleyle yaz")
    if run["id"] in RUNNING and RUNNING[run["id"]].is_alive():
        raise UserError("Film üretiliyor; önce durdur, sonra düzelt")
    if not run.get("plan"):
        raise UserError("Henüz düzeltilecek bir plan yok")
    log(run["id"], f"Düzeltme: {text}")
    return _do_plan(cfg, run, revise=text)


def start(cfg, b):
    run = load_run(b.get("run_id") or b.get("id"))
    if not run.get("plan"):
        raise UserError("Önce planı oluştur")
    if run["id"] in RUNNING and RUNNING[run["id"]].is_alive():
        return run
    profile = run["options"].get("profile") or cfg["video"].get("profile", "quality")
    DOCTOR.require({"quality": "video_quality", "max": "video_max", "fast": "video_fast"}.get(profile, "video_quality"))
    if run["options"].get("keyframes") or run["options"].get("character_sheet"):
        engine = run["options"].get("image_engine") or "auto"
        DOCTOR.require(DOCTOR.default_image_engine() if engine == "auto" else engine)
    if not run.get("folder"):
        folder = core.project_folder(run.get("project")) or core.create_folder("Film: " + (run.get("title") or run["idea"])[:30])
        run = mutate(run["id"], lambda r: r.update(folder=folder))
    run = mutate(run["id"], lambda r: r.update(status="running", error=None))
    launch(cfg, run["id"])
    return run


def stop(b):
    run_id = b.get("run_id") or b.get("id")
    load_run(run_id)
    CANCEL.add(run_id)
    return mutate(run_id, lambda r: r.update(status="stopped") if r["status"] in ("running", "waiting_approval",
                                                                                    "planning") else None)


def fail_planning():
    """At server start: a run still "planning" lost its planner call with the old process."""
    for r in list_runs():
        if r["status"] == "planning":
            mutate(r["id"], lambda run: (run.update(status="error", error="Planlama yarıda kaldı"),
                                         set_stage(run, "plan", "error")))


def approve(cfg, b):
    run_id, shot = b.get("run_id"), b.get("shot")
    ok = bool(b.get("approve", True))

    def fn(r):
        if shot is None:  # no shot given: every shot that already has a frame
            framed = [s for s in r["shots"] if (s.get("frame") or {}).get("asset")]
            if not framed:
                raise UserError("Henüz onaylanacak kare yok")
            for s in framed:
                s["frame"]["approved"] = ok
            return
        sh = next((s for s in r["shots"] if s["id"] == str(shot)), None)
        if not sh or not sh.get("frame") or not sh["frame"].get("asset"):
            raise UserError("Bu çekimin henüz karesi yok")
        sh["frame"]["approved"] = ok
    run = mutate(run_id, fn)
    if run["status"] == "waiting_approval" and all((s.get("frame") or {}).get("approved") for s in run["shots"]):
        run = mutate(run_id, lambda r: (set_stage(r, "storyboard_approval", "done"), r.update(status="running")))
        launch(cfg, run_id)
    return run


def regen_frame(cfg, b):
    run_id, shot_id = b.get("run_id"), str(b.get("shot"))
    run = load_run(run_id)
    if not run["options"].get("keyframes"):
        raise UserError("Bu filmde referans kareler kapalı")
    if any(s.get("video") for s in run["shots"] if s["id"] == shot_id):
        raise UserError("Bu çekimin videosu üretildi; kare artık değiştirilemez")
    if run["id"] in RUNNING and RUNNING[run["id"]].is_alive() and run["status"] != "waiting_approval":
        raise UserError("Film üretiliyor; kare yenilemek için önce durdur")

    def fn(r):
        sh = next((s for s in r["shots"] if s["id"] == shot_id), None)
        if not sh:
            raise UserError("Çekim bulunamadı")
        sh["frame"] = None
        sh["status"], sh["status_label"] = "frame", SHOT_STATUS["frame"]
        if r["status"] in ("done", "planned", "stopped", "error", "waiting_approval"):
            r["status"] = "running" if r["status"] == "waiting_approval" else r["status"]
    run = mutate(run_id, fn)
    if run["status"] == "running":
        launch(cfg, run_id)
    return run


def launch(cfg, run_id):
    if RUNNING.get(run_id) and RUNNING[run_id].is_alive():
        return
    CANCEL.discard(run_id)
    t = threading.Thread(target=worker, args=(cfg, run_id), daemon=True, name=f"film-{run_id}")
    RUNNING[run_id] = t
    t.start()


def resume_all(cfg):
    for r in list_runs():
        if r["status"] == "running":
            launch(cfg, r["id"])


# ---------------------------------------------------------------- the pipeline

def _cancelled(run_id):
    return run_id in CANCEL


def _shot_update(run_id, shot_id, **fields):
    def fn(r):
        for s in r["shots"]:
            if s["id"] == shot_id:
                s.update(fields)
                if "status" in fields:
                    s["status_label"] = SHOT_STATUS.get(fields["status"], fields["status"])
    return mutate(run_id, fn)


def _engine(run):
    e = run["options"].get("image_engine") or "auto"
    return DOCTOR.default_image_engine() if e == "auto" else e


def _wait(cfg, run_id, job_id):
    return jobs.wait_job(cfg, job_id, cancel=lambda: _cancelled(run_id))


def _image_job(cfg, run, prompt, refs):
    engine = _engine(run)
    refs = refs[: (8 if engine == "ph3" else 16)]
    aspect = run["options"].get("aspect", "16:9")
    max_px = core.H3IMAGE_MAX_PIXELS if engine == "h3image" else None
    w, h = core.image_dims(aspect if aspect != "auto" else "16:9", "2K", refs, max_px)
    return jobs.queue_image_job(cfg, engine=engine, prompt=prompt, final_prompt=prompt, refs=refs, width=w, height=h,
                                fidelity=engine == "h3image", req={"project": run.get("project")}, kind="film_shot",
                                task="Edit" if refs else "T2I")


def transition_of(run, i):
    """How shot i joins shot i-1: "extend" (Motion Context) or "cut"."""
    if i == 0:
        return "cut"
    t = run["options"].get("transition", "auto")
    if t == "auto":
        return "extend" if run["shots"][i]["scene"] == run["shots"][i - 1]["scene"] else "cut"
    return t


def worker(cfg, run_id):
    try:
        run = load_run(run_id)
        opts = run["options"]
        tray_images = [core.asset(a) for a in run["images"]]
        # 1) character sheet
        sheet = None
        if opts.get("character_sheet"):
            if not (run.get("character_sheet") or {}).get("asset"):
                mutate(run_id, lambda r: set_stage(r, "character_sheet", "running"))
                stored = (run.get("character_sheet") or {}).get("job")
                old_job = core.get_job(stored) if stored else None
                if old_job is None or old_job["status"] == "error":  # unknown or failed: queue a new sheet
                    job = _image_job(cfg, run, character_sheet_prompt(run), tray_images)
                    mutate(run_id, lambda r: r.update(character_sheet={"job": job["id"]}))
                else:
                    job = old_job
                job = _wait(cfg, run_id, job["id"])
                item = jobs.add_output_to_library(cfg, job["id"], run.get("folder"))
                run = mutate(run_id, lambda r: (r.update(character_sheet={"job": job["id"], "asset": item["id"]}),
                                                set_stage(r, "character_sheet", "done")))
            sheet = core.asset(run["character_sheet"]["asset"])
        else:
            mutate(run_id, lambda r: set_stage(r, "character_sheet", "skipped"))
        # 2) keyframes
        if opts.get("keyframes"):
            mutate(run_id, lambda r: set_stage(r, "keyframes", "running"))
            for sh in load_run(run_id)["shots"]:
                if (sh.get("frame") or {}).get("asset") or sh.get("video"):
                    continue
                if _cancelled(run_id):
                    raise RuntimeError("Durduruldu")
                p = sh["prompt_data"]
                refs = ([sheet] if sheet else []) + [tray_images[int(r[6:]) - 1] for r in p.get("refs") or []
                                                     if r[6:].isdigit() and int(r[6:]) <= len(tray_images)]
                _shot_update(run_id, sh["id"], status="frame")
                job = _image_job(cfg, run, keyframe_prompt(run, sh["id"]), refs)
                _shot_update(run_id, sh["id"], frame={"job": job["id"], "approved": False})
                job = _wait(cfg, run_id, job["id"])
                item = jobs.add_output_to_library(cfg, job["id"], run.get("folder"))
                _shot_update(run_id, sh["id"], status="waiting",
                             frame={"job": job["id"], "asset": item["id"], "approved": not opts.get("storyboard"),
                                    "thumb": "/library/" + item.get("thumb", item["file"])})
            mutate(run_id, lambda r: set_stage(r, "keyframes", "done"))
            run = load_run(run_id)
            if opts.get("storyboard") and not all((s.get("frame") or {}).get("approved") for s in run["shots"]):
                mutate(run_id, lambda r: (set_stage(r, "storyboard_approval", "running"),
                                          r.update(status="waiting_approval")))
                log(run_id, "Storyboard onayı bekleniyor")
                return
            mutate(run_id, lambda r: set_stage(r, "storyboard_approval", "done" if opts.get("storyboard") else "skipped"))
        else:
            mutate(run_id, lambda r: (set_stage(r, "keyframes", "skipped"), set_stage(r, "storyboard_approval", "skipped")))
        # 3) shots
        mutate(run_id, lambda r: set_stage(r, "shots", "running"))
        run = load_run(run_id)
        for i, sh in enumerate(run["shots"]):
            if sh.get("status") == "done" and sh.get("video"):
                continue
            if _cancelled(run_id):
                raise RuntimeError("Durduruldu")
            run = load_run(run_id)
            _shoot(cfg, run, i, tray_images, sheet)
        mutate(run_id, lambda r: set_stage(r, "shots", "done"))
        # 4) join + audio
        _join(cfg, run_id)
        mutate(run_id, lambda r: r.update(status="done", finished=time.time()))
        log(run_id, "Film tamamlandı")
    except Exception as e:
        msg = str(e) if isinstance(e, (UserError, RuntimeError)) else f"{type(e).__name__}: {e}"
        stopped = _cancelled(run_id)

        def fn(r):
            r["status"] = "stopped" if stopped else "error"
            r["error"] = None if stopped else msg
            for st in r["stages"]:
                if st["status"] == "running":
                    st["status"] = "waiting" if stopped else "error"
            for s in r["shots"]:
                if s.get("status") in ("prompting", "frame", "video"):
                    s["status"], s["status_label"] = "waiting", SHOT_STATUS["waiting"]
        mutate(run_id, fn)
        log(run_id, "Durduruldu" if stopped else f"Hata: {msg}")
    finally:
        CANCEL.discard(run_id)
        RUNNING.pop(run_id, None)


def _shoot(cfg, run, i, tray_images, sheet):
    opts = run["options"]
    sh = run["shots"][i]
    prev = run["shots"][i - 1] if i else None
    transition = transition_of(run, i)
    frame = (sh.get("frame") or {}).get("asset")
    use_frames = bool(frame) and opts.get("keyframe_use") == "first_frame" and transition != "extend"
    tray = [{"id": a["id"]} for a in tray_images]
    extra = []
    if sheet:
        tray.append({"id": sheet["id"]})
        extra.append((f"Görsel{len(tray)}", "the character sheet showing every character's appearance"))
    if frame and not use_frames:
        tray.append({"id": frame})
        extra.append((f"Görsel{len(tray)}", "the key frame of this shot: match its composition, light and characters"))
    if transition == "extend" and prev and (prev.get("video") or {}).get("asset"):
        tray.append({"id": prev["video"]["asset"], "extend": True})
    else:
        transition = "cut"
    _shot_update(run["id"], sh["id"], status="prompting", transition=transition)
    text = render_prompt(run, sh["id"], tags=not use_frames, extra_refs=extra if not use_frames else None)
    profile = opts.get("profile") or cfg["video"].get("profile", "quality")
    req = {"mode": "frames" if use_frames else "ref", "prompt": text, "tray": tray, "seconds": sh["seconds"],
           "aspect": opts.get("aspect", "16:9"), "resolution": opts.get("resolution", "720P"),
           "intensity": opts.get("intensity", "off"), "profile": profile,
           "audio_quality": opts.get("audio_quality") or cfg["video"].get("audio_quality", "standard"),
           "audio_post": bool(opts.get("audio_post")), "project": run.get("project")}
    if use_frames:
        req["first_id"] = frame
    if opts.get("rewrite", True):
        try:
            req["final_prompt"] = rewriter.rewrite(cfg, req)["prompt"]
        except Exception as e:  # the plan text is already a complete prompt
            log(run["id"], f"{sh['id']}: prompt iyileştirme atlandı ({e})")
    _shot_update(run["id"], sh["id"], status="video", final_prompt=req.get("final_prompt") or text)
    job = jobs.generate_video(cfg, req, kind="film_shot")
    _shot_update(run["id"], sh["id"], video={"job": job["id"]})
    job = _wait(cfg, run["id"], job["id"])
    item = jobs.add_output_to_library(cfg, job["id"], run.get("folder"))
    _shot_update(run["id"], sh["id"], status="done",
                 video={"job": job["id"], "asset": item["id"], "url": "/outputs/" + (job.get("full_video") or ""),
                        "extended": transition == "extend"})


def _join(cfg, run_id):
    run = mutate(run_id, lambda r: set_stage(r, "join_audio", "running"))
    groups = []
    for i, sh in enumerate(run["shots"]):
        v = sh.get("video") or {}
        if not v.get("asset"):
            continue
        if v.get("extended") and groups:
            groups[-1] = v["asset"]  # the extension already contains the previous clip
        else:
            groups.append(v["asset"])
    if not groups:
        raise RuntimeError("Birleştirilecek çekim yok")
    items = [core.asset(a) for a in groups]
    if len(items) == 1 and not run["options"].get("audio_level"):
        final = {"asset": items[0]["id"], "url": "/library/" + items[0]["file"]}
    else:
        if not core.ffmpeg_exe():
            raise RuntimeError("Birleştirme için ffmpeg gerekli")
        core.OUTPUTS.mkdir(parents=True, exist_ok=True)
        clips = [(core.media_path(it), audio.lossless_source(it, core.OUTPUTS, f"film_{run_id}_{n}"))
                 for n, it in enumerate(items)]
        mp4, flac = core.OUTPUTS / f"film_{run_id}.mp4", core.OUTPUTS / f"film_{run_id}.flac"
        w, h = items[0].get("width"), items[0].get("height")
        lufs = float(cfg["audio"].get("loudness_lufs", -14.0)) if run["options"].get("audio_level") else None
        audio.join_av(clips, mp4, flac, w, h, lufs=lufs, bitrate=cfg["audio"].get("aac_bitrate", "256k"))
        item = core.add_asset(cfg, f"film_{(run.get('title') or run_id)[:40]}.mp4", mp4.read_bytes(), run.get("folder"),
                              extra={"from_film": run_id}, sidecars={"audio_lossless": flac})
        final = {"asset": item["id"], "url": "/outputs/" + mp4.name, "audio_url": "/outputs/" + flac.name}
    mutate(run_id, lambda r: (r.update(final=final), set_stage(r, "join_audio", "done")))
