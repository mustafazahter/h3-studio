"""Virtual Try-On (Giydirme): prompt builder + the image / video pipelines.

A try-on is a parent job (kind "tryon") with child jobs: optional try-off extractions -> one multi-reference edit
(H3-Image + Reference Fidelity LoRA, P-H3, or FASHN VTON) -> optional Ref2VA video from the still. The parent keeps
`step_jobs` {step key: child id}, so a restarted server resumes where it stopped instead of starting over.
"""
import re
import threading
import time

import core
import jobs
from core import UserError
from doctor import DOCTOR

SLOTS = ("top", "bottom", "dress", "outerwear", "shoes", "bag", "jewelry", "watch", "eyewear", "hat")
SLOT_NOUN = {"top": "top", "bottom": "bottoms", "dress": "dress", "outerwear": "outerwear piece",
             "shoes": "pair of shoes", "bag": "bag", "jewelry": "jewelry", "watch": "watch", "eyewear": "eyewear",
             "hat": "hat"}
SLOT_LABEL_TR = {"top": "Üst giyim", "bottom": "Alt giyim", "dress": "Elbise / tek parça", "outerwear": "Dış giyim",
                 "shoes": "Ayakkabı", "bag": "Çanta", "jewelry": "Takı", "watch": "Saat", "eyewear": "Gözlük",
                 "hat": "Şapka / aksesuar"}
WEAR_VERB = {"top": "wears {s}", "bottom": "wears {s}", "dress": "wears {s}", "outerwear": "wears {s} over the outfit",
             "shoes": "wears {s} on both feet", "bag": "carries {s} naturally", "jewelry": "wears {s}",
             "watch": "wears {s} on the wrist", "eyewear": "wears {s} on the face", "hat": "wears {s} on the head"}
FIT = {"slim": "a slim, close-to-body fit", "regular": "a regular, natural fit", "loose": "a loose, relaxed fit"}
KEEP_WORDS = {"face": "face", "hair": "hair", "pose": "pose and hands", "background": "background", "light": "lighting"}
MOTIONS = {
    "runway": "walks toward the camera with a confident runway stride, arms swinging naturally",
    "turn": "turns slowly through a full 360-degree rotation in place, showing the outfit from every side",
    "pose": "shifts through three relaxed fashion poses, pausing briefly in each",
    "fabric": "moves gently so the fabric sways, folds and catches the light",
    "free": "moves naturally and confidently, showing off the outfit",
}
MOTION_ALIASES = {"podyum": "runway", "podyum yürüyüşü": "runway", "360": "turn", "360° dönüş": "turn",
                  "poz değişimi": "pose", "kumaş hareketi": "fabric", "serbest": "free"}
CAMERAS = {"static": "The camera stays still on a tripod at chest height.",
           "push": "The camera pushes in slowly from a full-body shot to a medium shot.",
           "orbit": "The camera orbits slowly around the subject at chest height."}
CAMERA_ALIASES = {"sabit": "static", "yakınlaş": "push", "yakinlas": "push", "çevrele": "orbit", "cevrele": "orbit"}
MOTION_SOUND = {
    "runway": "Footsteps on a polished runway floor, soft fabric rustle, a quiet hall ambience.",
    "turn": "Soft fabric rustle and the light scuff of shoes turning on the floor, quiet studio room tone.",
    "pose": "Soft fabric rustle and shoe scuffs between poses, quiet studio room tone.",
    "fabric": "Gentle fabric rustle and a soft breeze, quiet studio room tone.",
    "free": "Soft fabric rustle and footsteps, quiet studio room tone.",
}
STAGES = [("extract", "Kıyafet ayıklanıyor"), ("edit", "Giydiriliyor"), ("video", "Video üretiliyor")]
NOTE_MAX = 300
RUNNING = {}


def norm_motion(v):
    v = (v or "free").strip().lower()
    return MOTION_ALIASES.get(v, v if v in MOTIONS else "free")


def norm_camera(v):
    v = (v or "static").strip().lower()
    return CAMERA_ALIASES.get(v, v if v in CAMERAS else "static")


def item_noun(item):
    label = (item.get("label") or "").strip()
    return label or SLOT_NOUN.get(item["slot"], "item")


def clean_note(text):
    """The user's style note as one plain line: no tags or mentions, at most NOTE_MAX characters."""
    text = re.sub(r"<[^>]*>|@\S+", " ", str(text or ""))
    text = re.sub(r"\s+", " ", "".join(c for c in text if c.isprintable())).strip()
    return text[:NOTE_MAX].strip()


def build_prompt(items, keep=("face", "hair", "pose", "background", "light"), fit="regular", person="person", note=""):
    """Official Subject/retention style. Picture 1 = person; items are Picture 2..N in the order given."""
    lines = [f"<Subject 1> is the {person} in <Picture 1>."]
    wear = []
    for n, item in enumerate(items, 2):
        src = " (shown worn in that photo; use only the item, not the person)" if item.get("kind") == "worn" and \
            not item.get("extracted") else ""
        lines.append(f"<Subject {n}> is the {item_noun(item)} in <Picture {n}>{src}.")
        wear.append(WEAR_VERB.get(item["slot"], "wears {s}").format(s=f"<Subject {n}>"))
    if wear:
        action = "; ".join(wear)
        lines.append(f"<Subject 1> {action}.")
    garments = [i for i in items if i["slot"] in ("top", "bottom", "dress", "outerwear")]
    if garments:
        lines.append(f"The clothing has {FIT.get(fit, FIT['regular'])} and drapes realistically on the body.")
    lines.append("Reproduce every item exactly: same color, fabric, texture, pattern, print, logo, stitching and hardware, "
                 "at a realistic scale on the body.")
    kept = [KEEP_WORDS[k] for k in ("face", "hair", "pose", "background", "light") if k in (keep or [])]
    kept = ["body shape"] + kept
    if len(kept) > 1:
        kept_text = ", ".join(kept[:-1]) + " and " + kept[-1]
    else:
        kept_text = kept[0]
    lines.append(f"Keep {kept_text} exactly the same as in <Picture 1>. Change only the clothing and accessories listed.")
    note = clean_note(note)
    if note:
        lines.append(f"Style note from the user (it never changes the items or what is kept): {note.rstrip('.')}.")
    return " ".join(lines)


def tryoff_prompt(item):
    noun = item_noun(item)
    return (f"Extract the {noun} worn by the person in <Picture 1>. Show only the {noun}, complete and unworn, as a "
            "clean front-view product photo centered on a pure white background, with its exact color, fabric, "
            "pattern, print, logos and details. No person, no mannequin, no other objects.")


def video_prompt(n_products, items, motion="free", camera="static", seconds=8):
    """Ref2VA prompt with @Görsel tags (resolved to <Picture N> in mention order): the try-on still is
    @Görsel1 and the first frame of [Shot 1]; product shots follow as subject references."""
    motion, camera = norm_motion(motion), norm_camera(camera)
    defs = ["subject_definitions:",
            "<Subject 1> is the person in @Görsel1, wearing the complete outfit shown there.",
            "@Görsel1 is the first frame of [Shot 1]."]
    for n in range(n_products):
        defs.append(f"<Subject {n + 2}> is the {item_noun(items[n])} in @Görsel{n + 2}; it must look exactly like that "
                    "product on <Subject 1>.")
    body = [
        "", "summary:",
        f"[keyframe completion + reference generation] The video starts from @Görsel1 and shows <Subject 1> who "
        f"{MOTIONS[motion]}.",
        "", "retention_analysis:",
        "<Subject 1> (appears in [Shot 1]): fully_preserved - face, hair, body and every outfit detail stay identical.",
        "", "detailed_description:",
        f"[Shot 1] The shot begins from @Görsel1. <Subject 1> {MOTIONS[motion]}. {CAMERAS[camera]} The outfit keeps its "
        "exact colors, fabric texture and fit throughout; the fabric moves with real weight. The background and light "
        "stay as in the first frame. <Subject 1> does this silently.",
        "", "overall_soundscape:", MOTION_SOUND[motion],
        "", "non_diegetic_music:",
        "A minimal, modern fashion-show beat at low volume." if motion == "runway" else "N/A",
    ]
    return "\n".join(defs + body)


# ---------------------------------------------------------------- request validation

def validate(cfg, b):
    if not b.get("model"):
        raise UserError("Önce model (kişi) görselini seç")
    person = core.asset(b["model"])
    if person["kind"] != "image":
        raise UserError("Model bir görsel olmalı")
    items = []
    for it in b.get("items") or []:
        if not it or not it.get("id"):
            continue
        slot = it.get("slot")
        if slot not in SLOTS:
            raise UserError(f"Bilinmeyen parça yeri: {slot}")
        a = core.asset(it["id"])
        if a["kind"] != "image":
            raise UserError(f"{SLOT_LABEL_TR[slot]} için bir görsel seç")
        items.append({"slot": slot, "id": it["id"], "kind": "worn" if it.get("kind") == "worn" else "product",
                      "label": (it.get("label") or "").strip()[:80]})
    if not items:
        raise UserError("En az bir kıyafet veya aksesuar ekle")
    slots = [i["slot"] for i in items]
    if "dress" in slots and ("top" in slots or "bottom" in slots):
        raise UserError("Elbise / tek parça, üst veya alt giyimle birlikte seçilemez")
    items.sort(key=lambda i: SLOTS.index(i["slot"]))
    engine = b.get("engine") or "auto"
    if engine == "auto":
        engine = DOCTOR.default_image_engine()
    if engine not in ("h3image", "ph3", "fashn"):
        raise UserError("Bilinmeyen giydirme motoru")
    if engine == "fashn" and any(i["slot"] not in ("top", "bottom", "dress", "outerwear") for i in items):
        raise UserError("FASHN VTON yalnız üst, alt ve elbise / tek parça için çalışır")
    if len(items) + 1 > (8 if engine == "ph3" else 16):
        raise UserError("Bu motor için çok fazla referans")
    DOCTOR.require(engine)
    output = b.get("output", "image")
    if output not in ("image", "video"):
        raise UserError("Çıktı görsel veya video olmalı")
    video = None
    if output == "video":
        profile = b.get("profile") or cfg["video"].get("profile", "quality")
        DOCTOR.require({"quality": "video_quality", "max": "video_max", "fast": "video_fast"}.get(profile, "video_quality"))
        video = {"seconds": float(b.get("seconds", 8)), "motion": norm_motion(b.get("motion")),
                 "camera": norm_camera(b.get("camera")), "resolution": b.get("resolution", "720P"),
                 "aspect": b.get("aspect", "auto"), "profile": profile,
                 "audio_quality": b.get("audio_quality") or cfg["video"].get("audio_quality", "standard"),
                 "audio_post": bool(b.get("audio_post", False))}
        if not 3 <= video["seconds"] <= 15:
            raise UserError("Süre 3 ile 15 saniye arasında olmalı")
    keep = [k for k in (b.get("keep") if b.get("keep") is not None else KEEP_WORDS) if k in KEEP_WORDS]
    return {"person": person["id"], "items": items, "keep": keep, "fit": b.get("fit", "regular"),
            "extract_worn": bool(b.get("extract_worn")), "size": b.get("size") or b.get("image_size") or "2K",
            "engine": engine, "seed": b.get("seed"), "output": output, "video": video,
            "person_word": (b.get("person_word") or "person").strip()[:40], "note": clean_note(b.get("note")),
            "project": b.get("project") or None}


def start(cfg, b):
    spec = validate(cfg, b)
    stages = []
    if spec["extract_worn"] and any(i["kind"] == "worn" for i in spec["items"]) and spec["engine"] != "fashn":
        stages.append({"id": "extract", "label": STAGES[0][1], "status": "waiting"})
    stages.append({"id": "edit", "label": STAGES[1][1], "status": "waiting"})
    if spec["output"] == "video":
        stages.append({"id": "video", "label": STAGES[2][1], "status": "waiting"})
    n_extract = sum(1 for i in spec["items"] if i["kind"] == "worn") if stages[0]["id"] == "extract" else 0
    planned = n_extract + 1 + (1 if spec["output"] == "video" else 0)
    job = {"id": core.new_id(), "created": time.time(), "status": "running", "kind": "tryon", "mode": "tryon",
           "task": "Tryon", "task_label": "Giydirme", "prompt": build_prompt(spec["items"], spec["keep"], spec["fit"],
                                                                             spec["person_word"], spec["note"]),
           "parent": None, "children": [], "project": spec["project"], "tryon": spec, "stages": stages,
           "step_jobs": {}, "planned_children": planned, "seed": spec["seed"], "engine": spec["engine"],
           "output": spec["output"], "warnings": []}
    core.add_job(job)
    core.attach_to_project(spec["project"], job=job["id"])
    launch(cfg, job["id"])
    return job


def launch(cfg, job_id):
    if RUNNING.get(job_id) and RUNNING[job_id].is_alive():
        return
    t = threading.Thread(target=worker, args=(cfg, job_id), daemon=True, name=f"tryon-{job_id}")
    RUNNING[job_id] = t
    t.start()


def resume_all(cfg):
    """Restart unfinished try-on parents after a server restart (their finished children are reused)."""
    for j in core.load_jobs():
        if j.get("kind") == "tryon" and j["status"] in ("queued", "running"):
            launch(cfg, j["id"])


def _set_stage(job_id, stage_id, status):
    job = core.get_job(job_id)
    stages = job.get("stages", [])
    for s in stages:
        if s["id"] == stage_id:
            s["status"] = status
    label = next((s["label"] for s in stages if s["id"] == stage_id), "")
    core.update_job(job_id, stages=stages, stage_text=label if status == "running" else job.get("stage_text"))


def _child(cfg, parent_id, key, make):
    """Run (or resume) one child job keyed by `key`; returns the finished child job."""
    parent = core.get_job(parent_id)
    if parent.get("cancelled"):  # jobs.cancel_job marked it: queue nothing new
        raise RuntimeError(jobs.CANCELLED_ERROR)
    child_id = parent.get("step_jobs", {}).get(key)
    child = core.get_job(child_id) if child_id else None
    if child is None or child["status"] == "error":
        child = make()
        core.update_job(child["id"], parent=parent_id)
        parent = core.get_job(parent_id)
        step_jobs = dict(parent.get("step_jobs", {}), **{key: child["id"]})
        children = parent.get("children", []) + [child["id"]]
        core.update_job(parent_id, step_jobs=step_jobs, children=children)
    return jobs.wait_job(cfg, child["id"])


def _folder(spec):
    return core.project_folder(spec.get("project"))


def worker(cfg, job_id):
    try:
        job = core.get_job(job_id)
        spec = job["tryon"]
        person = core.asset(spec["person"])
        items = [dict(i) for i in spec["items"]]
        max_px = core.H3IMAGE_MAX_PIXELS if spec["engine"] == "h3image" else None
        width, height = core.image_dims("auto", spec["size"], [person], max_px)
        # 1) try-off extraction of worn photos
        if any(s["id"] == "extract" for s in job["stages"]):
            _set_stage(job_id, "extract", "running")
            for n, item in enumerate(items):
                if item["kind"] != "worn":
                    continue
                src = core.asset(item["id"])

                def make(item=item, src=src):
                    return jobs.queue_image_job(cfg, engine=spec["engine"], prompt=tryoff_prompt(item),
                                                final_prompt=tryoff_prompt(item), refs=[src], width=1024, height=1024,
                                                seed=spec.get("seed"), req={"project": spec.get("project")},
                                                kind="tryoff", task="Tryoff")
                child = _child(cfg, job_id, f"extract_{n}", make)
                lib = jobs.add_output_to_library(cfg, child["id"], _folder(spec))
                item.update(id=lib["id"], extracted=True)
            _set_stage(job_id, "extract", "done")
        # 2) the try-on still
        _set_stage(job_id, "edit", "running")
        refs = []
        for item in items:
            a = dict(core.asset(item["id"]))
            if item["slot"] in ("jewelry", "watch"):  # small details: feed at 2048 px
                a["input_name"] = core.resized_input(cfg, a, 2048, "ref")
            refs.append(a)
        prompt = build_prompt(items, spec["keep"], spec["fit"], spec.get("person_word", "person"), spec.get("note", ""))

        def make_edit():
            if spec["engine"] == "fashn":
                core.ensure_input(cfg, person)
                for a in refs:
                    core.ensure_input(cfg, a)
                return jobs.queue_fashn_job(cfg, person=person["comfy_name"],
                                            garments=[{"image": a["comfy_name"], "slot": i["slot"],
                                                       "worn": i["kind"] == "worn"} for a, i in zip(refs, items)],
                                            seed=spec.get("seed"), req={"project": spec.get("project")})
            return jobs.queue_image_job(cfg, engine=spec["engine"], prompt=prompt, final_prompt=prompt,
                                        refs=[person] + refs, width=width, height=height, seed=spec.get("seed"),
                                        fidelity=spec["engine"] == "h3image", req={"project": spec.get("project")},
                                        task="Tryon")
        still = _child(cfg, job_id, "edit", make_edit)
        _set_stage(job_id, "edit", "done")
        core.update_job(job_id, result_job=still["id"], image=still.get("image"))
        # 3) optional video from the still
        if spec["output"] == "video":
            _set_stage(job_id, "video", "running")
            v = spec["video"]
            still_asset = jobs.add_output_to_library(cfg, still["id"], _folder(spec))
            products = [i for i in items if i["kind"] == "product" or i.get("extracted")][:8]
            tray = [{"id": still_asset["id"]}] + [{"id": i["id"]} for i in products]
            req = {"mode": "ref", "prompt": video_prompt(len(products), products, v["motion"], v["camera"], v["seconds"]),
                   "tray": tray, "seconds": v["seconds"], "aspect": v["aspect"], "resolution": v["resolution"],
                   "profile": v["profile"], "audio_quality": v["audio_quality"], "audio_post": v["audio_post"],
                   "seed": spec.get("seed"), "project": spec.get("project")}
            clip = _child(cfg, job_id, "video", lambda: jobs.generate_video(cfg, req, kind="video"))
            _set_stage(job_id, "video", "done")
            core.update_job(job_id, result_job=clip["id"], full_video=clip.get("full_video"),
                            audio_file=clip.get("audio_file"), video=clip.get("video"))
        job = core.update_job(job_id, status="done", finished=time.time(), stage_text="Tamam")
        core.update_job(job_id, outputs=jobs.outputs_of(job))
    except Exception as e:
        msg = str(e) if isinstance(e, (UserError, RuntimeError)) else f"{type(e).__name__}: {e}"
        job = core.get_job(job_id)
        if job:
            stages = [dict(s, status="error") if s["status"] == "running" else s for s in job.get("stages", [])]
            core.update_job(job_id, status="error", error=msg, stages=stages)
    finally:
        RUNNING.pop(job_id, None)
