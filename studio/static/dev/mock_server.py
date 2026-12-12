#!/usr/bin/env python3
"""Dev-only mock of the H3 Studio HTTP API (stdlib only).

Serves studio/static and fakes every endpoint the front end calls, with jobs that progress over time,
a Film Ajanı run that walks through its pipeline stages and a doctor report with one feature missing.
If ffmpeg is on PATH it renders small sample videos / audio so the players have something to play.

    python3 studio/static/dev/mock_server.py [--port 8191]
"""
import argparse
import json
import mimetypes
import os
import random
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent
CACHE = Path(tempfile.gettempdir()) / "h3s-mock-media"
LOCK = threading.Lock()
FILES = {}  # served name -> (content_type, bytes | Path)

# ------------------------------------------------------------------ media generation

PALETTE = {
    "portrait": ("#F5F6F7", "#C6CACF", "#141518"), "dress": ("#F6F7F8", "#E2E5E8", "#0B0C0E"),
    "necklace": ("#FFFFFF", "#E0E3E7", "#7E848C"), "heel": ("#F7F8F9", "#E1E4E8", "#16171A"),
    "studio": ("#F8F9FA", "#D8DBDF", "#B9BEC4"), "city": ("#111925", "#3E5C76", "#05070A"),
    "runway": ("#30333A", "#0B0C0D", "#E4E6E9"), "satin": ("#3E5C76", "#101721", "#5C7A96"),
    "street": ("#111925", "#22324A", "#E2E9F1"), "stair": ("#2B2F36", "#14161A", "#E8EEF4"),
    "shirt": ("#F3F4F5", "#DADDE1", "#3A4A5C"), "bag": ("#F4F4F2", "#DCDDD9", "#2A2B2F"),
}


def svg_art(art, w, h, label="", seed=0):
    a, b, c = PALETTE.get(art, PALETTE["studio"])
    rnd = random.Random(f"{art}{seed}")
    shapes = ""
    cx = w / 2
    if art in ("portrait", "runway", "stair"):
        s = min(w, h)
        shapes = (f'<ellipse cx="{cx}" cy="{h*0.36}" rx="{s*0.13}" ry="{s*0.17}" fill="{c}" opacity=".88"/>'
                  f'<path d="M{cx - s*0.36} {h} Q{cx} {h*0.5} {cx + s*0.36} {h} Z" fill="{c}" opacity=".9"/>')
    elif art in ("dress", "satin"):
        shapes = (f'<path d="M{cx - w*0.08} {h*0.12} L{cx + w*0.08} {h*0.12} L{cx + w*0.12} {h*0.4} '
                  f'L{cx + w*0.3} {h*0.92} L{cx - w*0.3} {h*0.92} L{cx - w*0.12} {h*0.4} Z" fill="{c}"/>')
    elif art == "necklace":
        shapes = (f'<path d="M{w*0.24} {h*0.12} Q{cx} {h*0.75} {w*0.76} {h*0.12}" stroke="{c}" stroke-width="{w*0.008}" fill="none"/>'
                  f'<circle cx="{cx}" cy="{h*0.47}" r="{w*0.05}" fill="{c}"/>')
    elif art == "heel":
        shapes = f'<path d="M{w*0.12} {h*0.7} Q{w*0.45} {h*0.62} {w*0.7} {h*0.28} L{w*0.86} {h*0.3} L{w*0.82} {h*0.74} L{w*0.78} {h*0.74} L{w*0.76} {h*0.46} Q{w*0.5} {h*0.8} {w*0.12} {h*0.76} Z" fill="{c}"/>'
    elif art in ("city", "street"):
        bars = "".join(f'<rect x="{i*w/14}" y="{h*(0.45+rnd.random()*0.3)}" width="{w/14-2}" height="{h}" fill="#05070A"/>' for i in range(14))
        shapes = f'<circle cx="{w*0.8}" cy="{h*0.18}" r="{min(w,h)*0.05}" fill="#E2E9F1"/>{bars}'
    elif art == "shirt":
        shapes = f'<path d="M{w*0.3} {h*0.2} L{w*0.42} {h*0.15} Q{cx} {h*0.24} {w*0.58} {h*0.15} L{w*0.7} {h*0.2} L{w*0.82} {h*0.4} L{w*0.72} {h*0.44} L{w*0.7} {h*0.85} L{w*0.3} {h*0.85} L{w*0.28} {h*0.44} L{w*0.18} {h*0.4} Z" fill="{c}"/>'
    elif art == "bag":
        shapes = f'<rect x="{w*0.25}" y="{h*0.4}" width="{w*0.5}" height="{h*0.38}" rx="{w*0.04}" fill="{c}"/><path d="M{w*0.36} {h*0.4} Q{cx} {h*0.12} {w*0.64} {h*0.4}" stroke="{c}" stroke-width="{w*0.02}" fill="none"/>'
    else:
        shapes = f'<ellipse cx="{cx}" cy="{h*0.25}" rx="{w*0.5}" ry="{h*0.3}" fill="#fff" opacity=".7"/>'
    txt = (f'<text x="{w*0.04}" y="{h*0.95}" font-family="monospace" font-size="{max(11, int(min(w, h)*0.035))}" '
           f'fill="#fff" opacity=".7">{label}</text>') if label else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            f'<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{a}"/>'
            f'<stop offset="1" stop-color="{b}"/></linearGradient></defs><rect width="100%" height="100%" fill="url(#g)"/>'
            f'{shapes}{txt}</svg>').encode()


def ffmpeg(args, out):
    if out.exists():
        return True
    if not shutil.which("ffmpeg"):
        return False
    try:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args, str(out)], check=True, timeout=60)
        return True
    except Exception as e:  # noqa: BLE001
        print("ffmpeg failed:", e)
        return False


def build_media():
    CACHE.mkdir(parents=True, exist_ok=True)
    vids = {
        "clip_land.mp4": ["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=4", "-f", "lavfi", "-i", "sine=frequency=330:duration=4",
                          "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest"],
        "clip_port.mp4": ["-f", "lavfi", "-i", "testsrc2=size=360x640:rate=24:duration=4", "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                          "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest"],
        "city.wav": ["-f", "lavfi", "-i", "anoisesrc=d=6:c=pink:a=0.08"],
    }
    for name, args in vids.items():
        if ffmpeg(args, CACHE / name):
            FILES[name] = (mimetypes.guess_type(name)[0] or "application/octet-stream", CACHE / name)


def reg_svg(name, art, w, h, label="", seed=0):
    FILES[name] = ("image/svg+xml", svg_art(art, w, h, label, seed))


# ------------------------------------------------------------------ state

NOW = time.time()
FOLDERS = [{"id": "f1", "name": "Aralık çekimi", "created": NOW - 86400 * 3}, {"id": "f2", "name": "Eski denemeler", "created": NOW - 86400 * 9}]
LIB = []


def add_lib(name, kind, art, w=None, h=None, duration=None, size=0, folder=None, video_src=None, age=0):
    aid = uuid.uuid4().hex[:10]
    item = {"id": aid, "name": name, "kind": kind, "created": NOW - age, "folder": folder, "size": size}
    if kind == "image":
        item["file"] = f"{aid}.svg"
        reg_svg(item["file"], art, w // 4, h // 4, "", aid)
        item.update(width=w, height=h)
    elif kind == "video":
        item["file"] = f"{aid}.mp4"
        item["thumb"] = f"{aid}_thumb.svg"
        reg_svg(item["thumb"], art, 320, 400, "", aid)
        src = FILES.get(video_src or "clip_port.mp4")
        if src:
            FILES[item["file"]] = src
        item.update(width=w, height=h, duration=duration, has_audio=True)
    else:
        item["file"] = f"{aid}.wav"
        if "city.wav" in FILES:
            FILES[item["file"]] = FILES["city.wav"]
        item.update(duration=duration)
    LIB.append(item)
    return item


def seed_library():
    add_lib("model_ayse.jpg", "image", "portrait", 2048, 2732, size=1_880_000, folder="f1", age=4000)
    add_lib("elbise_saten_siyah.png", "image", "dress", 1600, 2000, size=2_500_000, folder="f1", age=3900)
    add_lib("kolye_ince_zincir.png", "image", "necklace", 1200, 1200, size=940_000, folder="f1", age=3800)
    add_lib("ayakkabi_stiletto.png", "image", "heel", 1400, 1400, size=1_150_000, folder="f1", age=3700)
    add_lib("studio_bg.jpg", "image", "studio", 3840, 2160, size=3_300_000, age=3600)
    add_lib("podyum_yuruyus.mp4", "video", "runway", 1080, 1920, duration=8, size=14_200_000, age=3500)
    add_lib("ambiyans_sehir.wav", "audio", "wave", duration=30, size=5_200_000, age=3400)
    add_lib("sahne_01.mp4", "video", "city", 1920, 1080, duration=10, size=22_000_000, video_src="clip_land.mp4", age=3300)
    add_lib("gomlek_ipek.png", "image", "shirt", 1500, 1500, size=1_300_000, folder="f2", age=90000)
    add_lib("canta_deri_mini.png", "image", "bag", 1500, 1500, size=1_100_000, folder="f2", age=90000)


JOBS = []
SAMPLE_V = "@Görsel1 gece İstanbul'da bir çatı katında, rüzgârda saçları uçuşuyor; kamera yavaşça etrafında dönüyor; uzaktan şehir uğultusu ve hafif piyano."
SAMPLE_G = "@Görsel1'deki saten elbisenin kesimini ve parlaklığını koru; fonu gece mavisi bir stüdyoya çevir, üstten yumuşak ışık, ince film greni."


def new_job(**kw):
    j = {"id": uuid.uuid4().hex[:12], "created": time.time(), "status": "queued", "seed": random.randint(10**6, 10**9)}
    j.update(kw)
    j.setdefault("start", j["created"] + 1)
    j.setdefault("total", 30)
    return j


def out_image(j, art):
    name = f"out_{j['id']}.svg"
    reg_svg(name, art, 384, int(384 * j.get("height", 2048) / max(1, j.get("width", 1536))), f"seed {j['seed']}", j["id"])
    return {"filename": name, "subfolder": "", "type": "output"}


def seed_jobs():
    now = time.time()
    JOBS.extend([
        new_job(mode="ref", kind="video", task="Ref2VA", prompt=SAMPLE_V, width=720, height=1280, seconds=10, aspect="9:16", resolution="720P",
                intensity="mid", profile="quality", start=now - 25, total=140, created=now - 30, tray=[]),
        new_job(mode="image", kind="image", task="Edit", engine="h3image", prompt=SAMPLE_G, width=1536, height=2048, image_size="2K", aspect="3:4",
                start=now + 110, total=35, created=now - 5, tray=[], art="satin"),
        new_job(mode="ref", kind="video", task="Ref2VA", prompt="Podyumda yürüyen model, flaş patlamaları, kalabalık uğultusu.", width=720, height=1280,
                seconds=8, aspect="9:16", resolution="720P", profile="quality", start=now - 900, total=100, created=now - 1000, src="clip_port.mp4"),
        new_job(mode="image", kind="image", task="Edit", engine="h3image", prompt=SAMPLE_G, width=1536, height=2048, image_size="2K", aspect="3:4",
                start=now - 1400, total=30, created=now - 1500, art="satin"),
        new_job(mode="image", kind="image", task="T2I", engine="ph3", prompt="Beyaz stüdyoda ince zincir kolye, makro çekim, yumuşak üst ışık.",
                width=1664, height=1664, image_size="1.6K", aspect="1:1", start=now - 2500, total=20, created=now - 2600, art="necklace"),
        new_job(mode="frames", kind="video", task="FL2VA", prompt="Stüdyodan yakın plana akan geçiş, kumaş hışırtısı.", width=1280, height=720,
                seconds=6, aspect="16:9", resolution="720P", profile="fast", start=now - 4000, total=70, created=now - 4100, src="clip_land.mp4"),
        new_job(mode="ref", kind="video", task="Ref2VA", prompt="Yağmurlu sokakta taksi bekleyen kadın.", width=720, height=1280, seconds=10,
                aspect="9:16", resolution="1080P", status_force="error", error="ComfyUI: CUDA out of memory (1080P · 15 sn L4 için fazla). Çözünürlüğü düşür.",
                start=now - 5000, total=10, created=now - 5100),
    ])
    # a finished try-on parent with one child
    parent = new_job(kind="tryon", mode="tryon", task="Tryon", task_label="Giydirme", output="image", prompt="model_ayse + elbise_saten_siyah, kolye_ince_zincir",
                     width=1536, height=2048, start=now - 3000, total=50, created=now - 3100, art="dress")
    child = new_job(kind="image", mode="image", task="Edit", parent=parent["id"], prompt=parent["prompt"], width=1536, height=2048,
                    start=now - 3000, total=50, created=now - 3100, art="dress")
    parent["children"] = [child["id"]]
    JOBS.extend([parent, child])


STAGE_LABELS = {
    "queued": "Sırada", "prepare": "Hazırlanıyor", "low": "Düşük çözünürlük", "high": "Yüksek çözünürlük",
    "sample": "Örnekleniyor", "audio_refine": "Ses arıtılıyor", "draw": "Çiziliyor",
    "decode": "Çözülüyor / kaydediliyor", "mux": "Ses birleştiriliyor", "join": "Uzatma birleştiriliyor"}
STAGES_I = ["prepare", "draw", "decode"]


def job_view(j):
    """Public job dict with time-derived status/progress."""
    now = time.time()
    out = {k: v for k, v in j.items() if k not in ("start", "total", "art", "src", "status_force")}
    if j.get("status_force"):
        out["status"] = j["status_force"]
        return out
    if j.get("deleted"):
        return None
    el = now - j["start"]
    if el < 0:
        out.update(status="queued", progress={"stage": "queued", "stage_label": STAGE_LABELS["queued"], "percent": 0, "eta": round(j["total"] - el), "live": True})
        out.update(stage=STAGE_LABELS["queued"], eta=out["progress"]["eta"])
        return out
    if el < j["total"]:
        f = el / j["total"]
        if j.get("kind") == "tryon":
            steps = [("edit", "Giydiriliyor")] + ([("video", "Video üretiliyor")] if j.get("output") == "video" else [])
            cur = min(len(steps) - 1, int(f * len(steps)))
            out["stages"] = [{"id": k, "label": l, "status": "done" if i < cur else "running" if i == cur else "waiting"} for i, (k, l) in enumerate(steps)]
            st, label = ("draw" if cur == 0 else "sample"), steps[cur][1]
        else:
            stages = STAGES_I if j.get("kind") == "image" or j.get("mode") == "image" else (["prepare", "low", "high", "decode"] if j.get("profile") == "fast" else ["prepare", "sample", "decode", "mux"])
            st = stages[min(len(stages) - 1, int(f * len(stages)))]
            label = STAGE_LABELS.get(st, st)
        out.update(status="joining" if st == "mux" else "running",
                   progress={"stage": st, "stage_label": label, "percent": int(f * 100), "eta": round(j["total"] - el), "live": True})
        out.update(stage=label, eta=out["progress"]["eta"])
        return out
    out["status"] = "done"
    out["stage"], out["eta"] = "Tamam", None
    out["finished"] = j["start"] + j["total"]
    if j.get("kind") == "tryon" and j.get("output") == "video" or (j.get("mode") != "image" and j.get("kind") not in ("image", "tryon")):
        src = j.get("src") or ("clip_land.mp4" if (j.get("width", 0) > j.get("height", 0)) else "clip_port.mp4")
        name = f"full_{j['id']}.mp4"
        if src in FILES:
            FILES[name] = FILES[src]
        out["full_video"] = name
        thumb = f"thumb_{j['id']}.svg"
        reg_svg(thumb, "city" if j.get("width", 0) > j.get("height", 0) else "runway", 160, 240, "", j["id"])
        out["outputs"] = [{"kind": "video", "url": "/outputs/" + name, "name": name}]
    else:
        out["image"] = out_image(j, j.get("art") or random.Random(j["id"]).choice(["satin", "dress", "portrait", "necklace"]))
        out["outputs"] = [{"kind": "image", "url": f"/api/view?filename={out['image']['filename']}&type=output", "name": out["image"]["filename"]}]
    return out


def jobs_list():
    res = []
    for j in JOBS:
        v = job_view(j)
        if v:
            res.append(v)
    return sorted(res, key=lambda x: -x["created"])


# ------------------------------------------------------------------ film runs
# Same shape as studio/film.py: stages [{id, label, status}], plan = scenes -> prompts -> cuts,
# per-shot state in shots[] {id, scene, seconds, prompt_data, status, status_label, frame, video, text}.

RUNS = []
STAGES = [("plan", "Plan"), ("character_sheet", "Karakter sayfası"), ("keyframes", "Referans kareler"),
          ("storyboard_approval", "Storyboard onayı"), ("shots", "Video çekimleri"), ("join_audio", "Birleştirme / ses")]
SHOT_STATUS = {"waiting": "Bekliyor", "prompting": "Prompt hazırlanıyor", "frame": "Kare üretiliyor",
               "video": "Video üretiliyor", "done": "Tamam", "error": "Hata", "skipped": "Atlandı"}
DEFAULT_OPTIONS = {"keyframes": False, "storyboard": False, "keyframe_use": "first_frame", "character_sheet": False,
                   "transition": "auto", "music": "none", "dialogue": True, "audio_level": True, "rewrite": True,
                   "aspect": "16:9", "resolution": "720P", "intensity": "off", "profile": "", "image_engine": "auto",
                   "audio_quality": "", "audio_post": False}
STYLE_PREFIX = ("Style: Photorealistic cinema, natural contre-jour light, physical cine lens (35 / 50 / 85 mm), "
                "subtle 35mm grain, restrained grade, no on-screen text.")


def cut(shot, action, line=None):
    return {"shot": shot, "action": action, "dialogue": [{"who": "C1", "line": line}] if line else []}


def make_plan(template, idea, seconds):
    chars = [{"id": "C1", "name": "AYŞE", "ref": "Görsel1", "anchor": "late 20s, shoulder-length dark hair, black satin slip dress, thin chain necklace"},
             {"id": "C2", "name": "TAKSİCİ", "ref": None, "anchor": "60s, grey moustache, wool cap"}]
    if template == "default":
        n = max(2, min(4, round(seconds / 10)))
        beats = ["Çatı katı", "Telefon", "Merdivenler", "Sokak"]
        each = round(seconds / n)
        scenes = [{"number": i + 1, "description": f"{beats[i]}: geniş plan, ortam sesi, yumuşak ışık", "location": "Karaköy, gece",
                   "prompts": [{"seconds": each, "characters": ["C1"], "refs": ["Görsel1"], "scene": "Karaköy rooftop at night.",
                                "cuts": [cut("", f"{beats[i]} — Ayşe moves through the night city, the camera follows at shoulder height.")],
                                "audio": "city hum, wind", "end_state": "She pauses."}]} for i in range(n)]
        return {"title": (idea[:40] or "Kısa film"), "logline": idea[:80], "characters": chars[:1], "scenes": scenes, "source": "default"}
    scenes = [
        {"number": 1, "description": "Çatı katı, gece", "location": "Karaköy rooftop terrace, night, cold wind from the left", "prompts": [
            {"seconds": 12, "characters": ["C1"], "refs": ["Görsel1"],
             "scene": "Ayşe at the railing, back to camera; Galata skyline frame-left, cold wind lifts her hair.",
             "cuts": [cut("Wide static, 24mm, eye-level", "She stands still, shoulders rising with one slow breath."),
                      cut("Medium, 50mm, handheld", "She turns her head toward the city, eyes glassy, jaw set."),
                      cut("Close-up, 85mm, rack focus", "Her lips part; the focus slides to the city lights behind her.", "Hoşça kal.")],
             "audio": "wind gusts, distant ferry horn, city hum", "end_state": "She turns toward the stair door."}]},
        {"number": 2, "description": "Merdiven boşluğu ve sokak", "location": "concrete stairwell, then a wet cobblestone street", "prompts": [
            {"seconds": 10, "characters": ["C1"], "refs": ["Görsel1"],
             "scene": "Narrow stairwell under a single cold fluorescent tube; she descends toward camera.",
             "cuts": [cut("Reverse, 35mm, steadicam pulling back", "She hurries down, phone in her right hand.", "Geliyorum, beş dakika."),
                      cut("Insert, 100mm macro", "The phone screen lights her fingers as she types.")],
             "audio": "footsteps echo, buzzing tube", "end_state": "She pushes the street door open."},
            {"seconds": 8, "characters": ["C1", "C2"], "refs": ["Görsel1"],
             "scene": "Wet street; a taxi idles frame-left, neon reflections on the cobbles.",
             "cuts": [cut("Wide, 28mm, crane down", "She steps out frame-right and walks to the taxi."),
                      cut("Over-the-shoulder, 50mm", "The driver nods; she gets in without looking back.")],
             "audio": "rain drip, idling engine, distant ferry horn", "end_state": "The taxi pulls away."}]},
    ]
    return {"title": "Veda — gece İstanbul", "logline": "Ayşe şehre veda eder.", "characters": chars, "scenes": scenes}


def flatten(plan):
    out = []
    for sc in plan["scenes"]:
        ps = sc["prompts"]
        for k, p in enumerate(ps):
            out.append({"id": str(sc["number"]) + ("abcdefgh"[k] if len(ps) > 1 else ""), "scene": sc["number"], "prompt": p})
    return out


def render_prompt(r, p):
    names = {c["id"]: c for c in r["plan"]["characters"]}
    chars = "\n".join(f"{names[c]['name']} — {names[c]['anchor']}" for c in p["characters"] if c in names)
    cuts = "\n".join(f"CUT {i + 1}: {c['shot']}. {c['action']}" + "".join(f' {names.get(d["who"], {}).get("name", "")}: "{d["line"]}"' for d in c["dialogue"])
                     for i, c in enumerate(p["cuts"]))
    return f"{r.get('style_prefix') or STYLE_PREFIX}\n\nCharacters:\n{chars}\n\nScene: {p['scene']}\n{cuts}\n\nAudio: {p['audio']}"


def apply_plan(r, plan):
    r["plan"] = plan
    r["title"] = plan["title"]
    r["shots"] = [{"id": s["id"], "scene": s["scene"], "seconds": s["prompt"]["seconds"], "prompt_data": s["prompt"],
                   "status": "waiting", "status_label": SHOT_STATUS["waiting"], "frame": None, "video": None}
                  for s in flatten(plan)]
    for sh in r["shots"]:
        sh["text"] = render_prompt(r, sh["prompt_data"])
    set_stages(r, plan="done")


def set_stages(r, **kw):
    for st in r["stages"]:
        if st["id"] in kw:
            st["status"] = kw[st["id"]]


def set_shot(sh, status):
    sh["status"], sh["status_label"] = status, SHOT_STATUS[status]


def phases_of(r):
    o, n = r["options"], len(r["shots"])
    ph = []
    if o.get("character_sheet"):
        ph.append(("character_sheet", 4))
    if o.get("keyframes"):
        ph.append(("keyframes", 2 * n))
    if o.get("storyboard") and o.get("keyframes"):
        ph.append(("storyboard_approval", None))
    ph += [("shots", 5 * n), ("join_audio", 4)]
    return ph


ARTS = ["city", "stair", "street", "runway", "studio", "portrait"]


def make_frame(r, k, sh, approved):
    sh["v"] = sh.get("v", 0) + 1
    name = f"frame_{r['id']}_{sh['id']}_{sh['v']}.svg"
    reg_svg(name, ARTS[(k + sh['v']) % len(ARTS)], 320, 180, f"{sh['id']}", name)
    FILES["lib_" + name] = FILES[name]
    sh["frame"] = {"job": uuid.uuid4().hex[:12], "asset": uuid.uuid4().hex[:10], "approved": approved, "thumb": f"/library/lib_{name}"}


def advance(r):
    """Time-driven stand-in for film.worker."""
    if r["status"] not in ("running", "waiting_approval"):
        return
    now, ph, shots, opts = time.time(), phases_of(r), r["shots"], r["options"]
    while r["phase"] < len(ph):
        name, dur = ph[r["phase"]]
        if dur is None:
            if all((s.get("frame") or {}).get("approved") for s in shots):
                set_stages(r, storyboard_approval="done")
                r["clock"], r["phase"], r["status"] = now, r["phase"] + 1, "running"
                r["log"].append([round(now), "Storyboard onaylandı"])
                continue
            r["status"] = "waiting_approval"
            set_stages(r, storyboard_approval="running")
            return
        if now - r["clock"] >= dur:
            if name == "keyframes":
                for k, sh in enumerate(shots):
                    if not sh.get("frame"):
                        make_frame(r, k, sh, not opts.get("storyboard"))
                    set_shot(sh, "waiting")
            if name == "shots":
                for sh in shots:
                    set_shot(sh, "done")
                    sh["video"] = sh.get("video") or {"job": uuid.uuid4().hex[:12], "asset": uuid.uuid4().hex[:10], "url": "/outputs/clip_land.mp4", "extended": False}
            set_stages(r, **{name: "done"})
            r["clock"] += dur
            r["phase"] += 1
            r["log"].append([round(now), f"{dict(STAGES)[name]} tamamlandı"])
            continue
        set_stages(r, **{name: "running"})
        el = now - r["clock"]
        if name == "keyframes":
            for k, sh in enumerate(shots):
                if k < el / 2 and not sh.get("frame"):
                    make_frame(r, k, sh, not opts.get("storyboard"))
                    set_shot(sh, "waiting")
                elif not sh.get("frame"):
                    set_shot(sh, "frame" if k <= el / 2 + 1 else "waiting")
        if name == "shots":
            cur = int(el / 5)
            for k, sh in enumerate(shots):
                if k < cur:
                    set_shot(sh, "done")
                    sh["video"] = sh.get("video") or {"job": uuid.uuid4().hex[:12], "asset": uuid.uuid4().hex[:10], "url": "/outputs/clip_land.mp4", "extended": False}
                elif k == cur:
                    set_shot(sh, "prompting" if el % 5 < 1 else "video")
                else:
                    set_shot(sh, "waiting")
        return
    r["status"] = "done"
    r["final"] = {"asset": "film" + r["id"], "url": "/outputs/clip_land.mp4", "audio_url": "/outputs/city.wav"} if "clip_land.mp4" in FILES else None
    r["log"].append([round(now), "Film tamamlandı"])


def run_view(r):
    advance(r)
    return {k: v for k, v in r.items() if k not in ("phase", "clock")}


def run_summary(r):
    advance(r)
    return {k: r.get(k) for k in ("id", "created", "updated", "status", "template", "title", "seconds", "idea", "error")} | {
        "shots": len(r["shots"]), "done": sum(1 for s in r["shots"] if s["status"] == "done")}


def new_run(b, status="planned"):
    opts = dict(DEFAULT_OPTIONS)
    opts.update({k: v for k, v in (b.get("options") or {}).items() if k in DEFAULT_OPTIONS})
    for k in ("aspect", "resolution", "intensity"):
        if b.get(k):
            opts[k] = b[k]
    if not opts["keyframes"]:
        opts["storyboard"] = False
    r = {"id": uuid.uuid4().hex[:10], "created": time.time(), "status": status, "template": b.get("template", "shotlist"),
         "idea": b.get("idea", ""), "images": [t["id"] for t in b.get("tray") or []], "seconds": int(b.get("seconds") or 30),
         "planner": b.get("planner", "gemini"), "options": opts, "project": b.get("project"),
         "style_prefix": (b.get("style_prefix") or STYLE_PREFIX) if b.get("template", "shotlist") == "shotlist" else "",
         "stages": [{"id": k, "label": l, "status": "waiting"} for k, l in STAGES], "shots": [], "log": [], "plan": None,
         "title": "", "phase": 0, "clock": time.time(), "final": None, "error": None,
         "plan_meta": {"seconds": 0.8, "rounds": 1, "errors": [], "fixes": []}}
    apply_plan(r, make_plan(r["template"], r["idea"], r["seconds"]))
    r["log"].append([round(time.time()), "Plan hazır (0.8 sn, 1 tur)"])
    return r


def seed_runs():
    r = new_run({"template": "shotlist", "idea": "Ayşe, gece İstanbul'da bir çatı katında şehre veda eder…", "seconds": 30,
                 "options": {"keyframes": True}}, status="done")
    r["created"] = NOW - 7200
    for k, sh in enumerate(r["shots"]):
        make_frame(r, k, sh, True)
        set_shot(sh, "done")
        sh["video"] = {"job": "x", "asset": "y", "url": "/outputs/clip_land.mp4", "extended": False}
    set_stages(r, keyframes="done", storyboard_approval="skipped", character_sheet="skipped", shots="done", join_audio="done")
    r["phase"] = 99
    r["final"] = {"asset": "film1", "url": "/outputs/clip_land.mp4", "audio_url": "/outputs/city.wav"} if "clip_land.mp4" in FILES else None
    r["log"].append([round(NOW - 7000), "Film tamamlandı"])
    RUNS.append(r)


PROJECTS = [
    {"id": "p1", "name": "Aralık lookbook", "type": "Lookbook", "folder": "f1", "jobs": [], "runs": ["run1"], "created": NOW - 86400 * 3},
    {"id": "p2", "name": "Gece Vardiyası", "type": "Dizi", "folder": "f2", "jobs": [], "runs": [], "created": NOW - 86400 * 9},
]

CONFIG = {
    "comfy_url": "http://127.0.0.1:8188",
    "rewriter": {"provider": "local", "model": "minimax_h3_rewriter_ref2va_qwen3.5_9b_w4a8.safetensors", "mtp": "auto", "max_length": 2048, "thinking": False,
                 "temperature": 0.7, "top_p": 0.8, "image_side": 768, "gemini": {"model": "gemini-2.5-flash", "has_key": False},
                 "openai": {"base_url": "https://openrouter.ai/api/v1", "model": "qwen/qwen3-vl-32b-instruct", "has_key": True}},
    "storage": {"save_outputs_drive": True, "models_drive": False, "keys_drive": False, "data_dir": "Drive'ım/H3Studio"},
}
SKILLS = [{"id": "wushu_combat", "title": "Dövüş sahnesi"}, {"id": "high_density_combat", "title": "Yoğun aksiyon"},
          {"id": "continuous_combat", "title": "Uzun plan aksiyon"}, {"id": "cinematic_gunfight", "title": "Sinematik çatışma"},
          {"id": "drama_scene", "title": "Dram sahnesi"}, {"id": "situational_drama", "title": "Durum draması"}, {"id": "zhenzhen_pov", "title": "POV anlatım"}]
LORA_NODES = [
    {"id": "53", "name": "pika_h3_flex_ref2va_v1_bf16.safetensors", "strength": 1.0, "group": "drama"},
    {"id": "400", "name": "MysticXXX_MMH3-V2.safetensors", "strength": 0.35, "group": "drama"},
    {"id": "404", "name": "turbo_v4.safetensors", "strength": 1.0, "group": "drama"},
    {"id": "342", "name": "H3_Combat_V2.safetensors", "strength": 0.65, "group": "action"},
    {"id": "344", "name": "Motion_Repair.safetensors", "strength": 0.35, "group": "action"},
    {"id": "343", "name": "H3_SPEED_slider.safetensors", "strength": 2.0, "group": "action"},
]
def feat(label, hint, ok=True, missing=()):
    return {"ok": ok, "missing": list(missing), "label": label, "hint": hint}


# OpenRouter catalogue sample for the Ayarlar model picker: (id, name, context, $/1M in, $/1M out, vision)
OR_MODELS = [{"id": i, "name": n, "context_length": c, "prompt": pi, "completion": po, "vision": v} for i, n, c, pi, po, v in [
    ("anthropic/claude-sonnet-4.5", "Anthropic: Claude Sonnet 4.5", 1000000, 3.0, 15.0, True),
    ("deepseek/deepseek-chat-v3.1", "DeepSeek: DeepSeek V3.1", 163840, 0.2, 0.8, False),
    ("deepseek/deepseek-chat-v3.1:free", "DeepSeek: DeepSeek V3.1 (free)", 163840, 0.0, 0.0, False),
    ("google/gemini-2.5-flash", "Google: Gemini 2.5 Flash", 1048576, 0.3, 2.5, True),
    ("google/gemini-2.5-flash-lite", "Google: Gemini 2.5 Flash Lite", 1048576, 0.1, 0.4, True),
    ("google/gemma-3-27b-it:free", "Google: Gemma 3 27B (free)", 96000, 0.0, 0.0, True),
    ("meta-llama/llama-4-maverick", "Meta: Llama 4 Maverick", 1048576, 0.15, 0.6, True),
    ("mistralai/mistral-small-3.2-24b-instruct", "Mistral: Mistral Small 3.2 24B", 131072, 0.05, 0.1, True),
    ("moonshotai/kimi-k2", "MoonshotAI: Kimi K2", 131072, 0.14, 2.49, False),
    ("openai/gpt-4.1-mini", "OpenAI: GPT-4.1 Mini", 1047576, 0.4, 1.6, True),
    ("openai/gpt-5-mini", "OpenAI: GPT-5 Mini", 400000, 0.25, 2.0, True),
    ("openrouter/auto", "Auto Router", 2000000, None, None, True),
    ("qwen/qwen3-235b-a22b-2507", "Qwen: Qwen3 235B A22B Instruct 2507", 262144, 0.078, 0.312, False),
    ("qwen/qwen3-vl-32b-instruct", "Qwen: Qwen3 VL 32B Instruct", 262144, 0.104, 0.416, True),
    ("qwen/qwen3-vl-8b-instruct", "Qwen: Qwen3 VL 8B Instruct", 131072, 0.035, 0.138, True),
    ("x-ai/grok-4-fast", "xAI: Grok 4 Fast", 2000000, 0.2, 0.5, True),
    ("z-ai/glm-4.6", "Z.AI: GLM 4.6", 202752, 0.4, 1.75, False),
]]
DOCTOR = {"comfy": True, "checked": time.time(), "error": "", "ffmpeg": True, "image_engine_default": "h3image",
          "gpu": {"name": "L4", "vram_total": 24, "vram_used": 17.8}, "features": {
    "video_quality": feat("Video (Kalite profili)", "Colab ② hücresinde VIDEO_KALITE işaretle"),
    "video_max": feat("Video (Maksimum profili)", "Colab ② hücresinde VIDEO_KALITE işaretle"),
    "video_fast": feat("Video (Hızlı profil)", "Colab ② hücresinde VIDEO_HIZLI işaretle"),
    "video_extend": feat("Video uzatma", "Colab ② hücresinde VIDEO_KALITE işaretle"),
    "h3image": feat("H3-Image", "Colab ② hücresinde H3_IMAGE işaretle"),
    "h3image_fidelity": feat("H3-Image referans sadakati", "Colab ② hücresinde H3_IMAGE işaretle"),
    "ph3": feat("P-H3", "Colab ② hücresinde P_H3 işaretle"),
    "fashn": feat("FASHN VTON", "Colab ② hücresinde FASHN_VTON işaretle", False, ["FashnVTON düğümü", "fashn_vton_v1.5.safetensors"]),
    "audio_post": feat("Ses iyileştirme", "Colab ② hücresinde SES_IYILESTIRME işaretle"),
    "audio_refine": feat("Ses arıtma", "Colab ① hücresinde ses arıtma eklentisini işaretle"),
    "ffmpeg": feat("ffmpeg", "ffmpeg kurulu olmalı"),
    "rewriter_local": feat("Yerel prompt iyileştirici", "Colab ② hücresinde REWRITER işaretle"),
    "tryon": feat("Giydirme", "Giydirme için H3-Image, P-H3 veya FASHN VTON gerekli")}}

IMPROVED_V = """subject_definitions: [Picture 1] woman, late 20s, shoulder-length dark hair, black satin slip dress, thin chain necklace
scene: night, Istanbul rooftop terrace, Bosphorus and city lights soft in the background, steady wind lifting her hair
camera: slow 180° orbit at chest height, 35mm lens, shallow depth of field, smooth gimbal motion
lighting: cool moonlight key, city bokeh as rim light, gentle specular highlights on satin
overall_soundscape: distant city hum, soft wind gusts, sparse solo piano; she stays silent."""
IMPROVED_G = """<Picture 1> black satin slip dress, original cut, seams and drape preserved.
Keep the garment silhouette and satin sheen identical; change only the backdrop and light.
Scene: seamless night-blue studio sweep, soft gradient falloff, faint haze.
Lighting: large overhead softbox, cool rim light from camera left, crisp specular on satin.
Finish: subtle 35mm film grain, neutral blacks, no text, no watermark."""


# ------------------------------------------------------------------ HTTP

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        if os.environ.get("MOCK_LOG"):
            super().log_message(fmt, *args)

    def send_json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def err(self, msg):
        self.send_json({"error": msg}, 400)

    def send_blob(self, ctype, data):
        if isinstance(data, Path):
            data = data.read_bytes()
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            a, _, b = rng[6:].partition("-")
            a = int(a or 0)
            b = int(b) if b else len(data) - 1
            chunk = data[a:b + 1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {a}-{a + len(chunk) - 1}/{len(data)}")
            data = chunk
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body_json(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def serve_name(self, name):
        f = FILES.get(name)
        if not f:
            return self.send_error(404)
        return self.send_blob(*f)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(url.query))
        p = url.path
        if p in ("/", "/index.html"):
            return self.send_blob("text/html; charset=utf-8", (STATIC / "index.html").read_bytes())
        if p.startswith("/static/"):
            f = (STATIC / p[len("/static/"):]).resolve()
            if STATIC not in f.parents or not f.is_file():
                return self.send_error(404)
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            if f.suffix == ".js":
                ctype = "text/javascript; charset=utf-8"
            return self.send_blob(ctype, f.read_bytes())
        if p.startswith("/library/") or p.startswith("/outputs/"):
            return self.serve_name(urllib.parse.unquote(p.split("/", 2)[2]))
        if p == "/api/view":
            return self.serve_name(q.get("filename", ""))
        if p == "/api/llm/models":
            if q.get("provider") != "openrouter":
                return self.err("Model listesi yalnız OpenRouter için alınabilir")
            time.sleep(0.4)
            return self.send_json({"provider": "openrouter", "fetched": time.time(), "cached": False, "models": OR_MODELS})
        with LOCK:
            if p == "/api/library":
                return self.send_json(LIB)
            if p == "/api/folders":
                return self.send_json(FOLDERS)
            if p == "/api/jobs":
                return self.send_json(jobs_list())
            if p == "/api/config":
                return self.send_json({"config": CONFIG, "skills": SKILLS, "aspects": ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"],
                                       "image_sizes": ["1K", "1.3K", "1.6K", "2K", "2.7K"], "lora_nodes": LORA_NODES, "rewrite_seconds": 3,
                                       "profiles": [{"id": "quality", "name": "Kalite"}, {"id": "max", "name": "Maksimum (yavaş)"}, {"id": "fast", "name": "Hızlı"}],
                                       "film_templates": [{"id": "default", "name": "Varsayılan", "max_seconds": 60}, {"id": "shotlist", "name": "Yönetmen shotlist'i", "max_seconds": 180}],
                                       "film_stages": [{"id": k, "label": l} for k, l in STAGES], "film_options": DEFAULT_OPTIONS,
                                       "style_prefix": STYLE_PREFIX, "data_dir": "/content/drive/MyDrive/H3Studio", "version": "1.0"})
            if p == "/api/models":
                return self.send_json(["minimax_h3_rewriter_ref2va_qwen3.5_9b_w4a8.safetensors", "minimax_h3_rewriter_qwen3.5_9b_bf16.safetensors"])
            if p == "/api/doctor":
                return self.send_json(DOCTOR)
            if p == "/api/film/runs":
                return self.send_json([run_summary(r) for r in sorted(RUNS, key=lambda x: -x["created"])])
            if p == "/api/film/run":
                r = next((x for x in RUNS if x["id"] == q.get("id")), None)
                return self.send_json(run_view(r)) if r else self.err("Çalışma bulunamadı")
            if p == "/api/projects":
                return self.send_json(PROJECTS)
        self.send_error(404)

    def do_POST(self):
        p = urllib.parse.urlparse(self.path).path
        if p == "/api/upload":
            name = urllib.parse.unquote(self.headers.get("X-Filename", "upload"))
            folder = urllib.parse.unquote(self.headers.get("X-Folder", "")) or None
            body = self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))
            ext = Path(name).suffix.lower()
            kind = "image" if ext in (".png", ".jpg", ".jpeg", ".webp", ".svg") else "video" if ext in (".mp4", ".mov", ".webm") else "audio" if ext in (".wav", ".mp3", ".flac") else None
            if not kind:
                return self.err(f"Desteklenmeyen dosya türü: {ext}")
            aid = uuid.uuid4().hex[:10]
            FILES[f"{aid}{ext}"] = (mimetypes.guess_type(name)[0] or "application/octet-stream", body)
            item = {"id": aid, "name": name, "kind": kind, "file": f"{aid}{ext}", "created": time.time(), "folder": folder, "size": len(body)}
            with LOCK:
                LIB.insert(0, item)
            return self.send_json(item)
        if p == "/api/rewrite":
            b = self.body_json()
            if not (b.get("prompt") or "").strip():
                return self.err("Önce bir prompt yaz")
            time.sleep(1.2)
            image = b.get("mode") == "image"
            return self.send_json({"prompt": IMPROVED_G if image else IMPROVED_V, "task": ("Edit" if b.get("tray") else "T2I") if image else
                                   {"ref": "Ref2VA", "frames": "I2VA", "text": "T2VA"}.get(b.get("mode"), "Ref2VA"),
                                   "seconds_used": 1.2, "provider": CONFIG["rewriter"]["provider"]})
        if p == "/api/rewriter/test":
            b = self.body_json()
            time.sleep(0.6)
            if b.get("provider") == "gemini" and not (b.get("conf") or {}).get("api_key") and not CONFIG["rewriter"]["gemini"]["has_key"]:
                return self.err("Gemini API anahtarı yok")
            return self.send_json({"ok": True, "reply": "OK", "ms": 412, "models": ["gemini-2.5-flash", "gemini-2.5-pro"] if b.get("provider") == "gemini" else ["qwen/qwen3-vl-32b-instruct", "openai/gpt-5-mini"]})
        with LOCK:
            b = self.body_json()
            if p == "/api/library/delete":
                LIB[:] = [i for i in LIB if i["id"] != b.get("id")]
                return self.send_json({"ok": True})
            if p == "/api/library/move":
                for i in LIB:
                    if i["id"] in b.get("ids", []):
                        i["folder"] = b.get("folder") or None
                return self.send_json(LIB)
            if p == "/api/folders":
                act = b.get("action")
                if act == "create":
                    FOLDERS.append({"id": uuid.uuid4().hex[:8], "name": (b.get("name") or "Yeni klasör")[:40], "created": time.time()})
                elif act == "rename":
                    for f in FOLDERS:
                        if f["id"] == b.get("id"):
                            f["name"] = b.get("name") or f["name"]
                elif act == "delete":
                    FOLDERS[:] = [f for f in FOLDERS if f["id"] != b.get("id")]
                    for i in LIB:
                        if i.get("folder") == b.get("id"):
                            i["folder"] = None
                else:
                    return self.err("Bilinmeyen klasör işlemi")
                return self.send_json(FOLDERS)
            if p == "/api/library/from_job":
                j = next((x for x in jobs_list() if x["id"] == b.get("id")), None)
                if not j or j["status"] != "done":
                    return self.err("Bu işin tamamlanmış bir çıktısı yok")
                known = next((i for i in LIB if i.get("from_job") == j["id"]), None)
                if known:
                    return self.send_json(known)
                aid = uuid.uuid4().hex[:10]
                if j.get("image"):
                    FILES[f"{aid}.svg"] = FILES[j["image"]["filename"]]
                    item = {"id": aid, "name": f"h3_{j['seed']}.png", "kind": "image", "file": f"{aid}.svg", "width": j.get("width"), "height": j.get("height")}
                else:
                    FILES[f"{aid}.mp4"] = FILES.get(j["full_video"], ("video/mp4", b""))
                    item = {"id": aid, "name": f"h3_{j['seed']}.mp4", "kind": "video", "file": f"{aid}.mp4", "width": j.get("width"), "height": j.get("height"),
                            "duration": j.get("seconds"), "thumb": None}
                item.update(created=time.time(), folder=b.get("folder"), from_job=j["id"], size=0)
                LIB.insert(0, item)
                return self.send_json(item)
            if p == "/api/jobs/delete":
                for j in JOBS:
                    if j["id"] == b.get("id") or j.get("parent") == b.get("id"):
                        j["deleted"] = True
                JOBS[:] = [j for j in JOBS if not j.get("deleted")]
                return self.send_json({"ok": True})
            if p == "/api/generate":
                if not (b.get("prompt") or "").strip():
                    return self.err("Önce bir prompt yaz")
                busy = max([j["start"] + j["total"] for j in JOBS if j.get("start")] + [time.time()])
                if b.get("mode") == "image":
                    j = new_job(mode="image", kind="image", task="Edit" if b.get("tray") else "T2I", engine=b.get("engine"), prompt=b["prompt"],
                                final_prompt=b.get("final_prompt") or b["prompt"], width=1536, height=2048, image_size=b.get("image_size"), aspect=b.get("aspect"),
                                tray=b.get("tray", []), start=busy + 0.5, total=14, project=b.get("project"))
                else:
                    task = {"ref": "Ref2VA", "text": "T2VA"}.get(b.get("mode"), "FL2VA" if b.get("first_id") and b.get("last_id") else "I2VA")
                    w, h = (1280, 720) if b.get("aspect") in ("16:9", "21:9", "4:3") else (720, 1280)
                    j = new_job(mode=b.get("mode"), kind="video", task=task, prompt=b["prompt"], final_prompt=b.get("final_prompt") or b["prompt"],
                                width=w, height=h, seconds=b.get("seconds"), aspect=b.get("aspect"), resolution=b.get("resolution"),
                                intensity=b.get("intensity"), skill=b.get("skill"), profile=b.get("profile"), tray=b.get("tray", []),
                                first_id=b.get("first_id"), last_id=b.get("last_id"), extend=any(t.get("extend") for t in b.get("tray", [])),
                                start=busy + 0.5, total=24, project=b.get("project"))
                if b.get("seed"):
                    j["seed"] = b["seed"]
                JOBS.append(j)
                if b.get("project"):
                    for pr in PROJECTS:
                        if pr["id"] == b["project"]:
                            pr["jobs"].append(j["id"])
                return self.send_json(job_view(j))
            if p == "/api/tryon":
                if not b.get("model"):
                    return self.err("Model görseli gerekli")
                if not b.get("items"):
                    return self.err("En az bir ürün gerekli")
                if b.get("engine") == "fashn":
                    return self.err("FASHN VTON kurulu değil — Colab ① hücresinde “FASHN VTON” seçeneğini işaretle.")
                start = max([j["start"] + j["total"] for j in JOBS if j.get("start")] + [time.time()]) + 0.5
                video = b.get("output") == "video"
                names = [next((i["name"] for i in LIB if i["id"] == it["id"]), "?").rsplit(".", 1)[0] for it in b["items"]]
                model = next((i["name"] for i in LIB if i["id"] == b["model"]), "model").rsplit(".", 1)[0]
                parent = new_job(kind="tryon", mode="tryon", task="Tryon", task_label="Giydirme", output=b.get("output"), prompt=f"{model} + {', '.join(names)}" + (f" — {b['note']}" if b.get("note") else ""),
                                 width=1536, height=2048, seconds=b.get("seconds") if video else None, model=b["model"], items=b["items"],
                                 note=b.get("note"), start=start, total=30 if video else 16, art="dress", project=b.get("project"))
                child = new_job(kind="image", mode="image", task="Edit", parent=parent["id"], prompt=parent["prompt"], width=1536, height=2048,
                                start=start, total=16, art="dress")
                parent["children"] = [child["id"]]
                JOBS.extend([parent, child])
                if video:
                    vchild = new_job(kind="video", mode="ref", task="Ref2VA", parent=parent["id"], prompt=parent["prompt"], width=720, height=1280,
                                     seconds=b.get("seconds"), start=start + 16, total=14)
                    parent["children"].append(vchild["id"])
                    JOBS.append(vchild)
                return self.send_json(job_view(parent))
            if p == "/api/film/plan":
                if not (b.get("idea") or "").strip():
                    return self.err("Bir fikir veya senaryo yaz")
                time.sleep(0.8)
                r = new_run(b)
                RUNS.insert(0, r)
                return self.send_json(run_view(r))
            r = next((x for x in RUNS if x["id"] == (b.get("run_id") or b.get("id"))), None)
            if p.startswith("/api/film/") and not r:
                return self.err("Film çalışması bulunamadı")
            if p == "/api/film/start":
                if r["status"] in ("running", "waiting_approval"):
                    return self.send_json(run_view(r))
                r.update(status="running", phase=0, clock=time.time(), final=None, error=None)
                for st in r["stages"]:
                    if st["id"] != "plan":
                        st["status"] = "skipped" if (st["id"] == "character_sheet" and not r["options"]["character_sheet"]) or \
                            (st["id"] in ("keyframes", "storyboard_approval") and not r["options"]["keyframes"]) or \
                            (st["id"] == "storyboard_approval" and not r["options"]["storyboard"]) else "waiting"
                for sh in r["shots"]:
                    set_shot(sh, "waiting")
                    sh["frame"] = sh["video"] = None
                return self.send_json(run_view(r))
            if p == "/api/film/stop":
                if r["status"] in ("running", "waiting_approval"):
                    advance(r)
                    r["status"] = "stopped"
                    for st in r["stages"]:
                        if st["status"] == "running":
                            st["status"] = "waiting"
                    for sh in r["shots"]:
                        if sh["status"] in ("prompting", "frame", "video"):
                            set_shot(sh, "waiting")
                    r["log"].append([round(time.time()), "Durduruldu"])
                return self.send_json(run_view(r))
            if p == "/api/film/approve":
                sh = next((x for x in r["shots"] if x["id"] == str(b.get("shot"))), None)
                if not sh or not sh.get("frame"):
                    return self.err("Bu çekimin henüz karesi yok")
                sh["frame"]["approved"] = bool(b.get("approve", True))
                return self.send_json(run_view(r))
            if p == "/api/film/regen_frame":
                if not r["options"].get("keyframes"):
                    return self.err("Bu filmde referans kareler kapalı")
                k, sh = next(((k, x) for k, x in enumerate(r["shots"]) if x["id"] == str(b.get("shot"))), (0, None))
                if not sh:
                    return self.err("Çekim bulunamadı")
                if sh.get("video"):
                    return self.err("Bu çekimin videosu üretildi; kare artık değiştirilemez")
                make_frame(r, k, sh, False)
                return self.send_json(run_view(r))
            if p == "/api/film/revise":
                text = (b.get("text") or "").strip()
                if not text:
                    return self.err("Ne değişsin? Tek cümleyle yaz")
                if r["status"] in ("running", "waiting_approval"):
                    return self.err("Film üretiliyor; önce durdur, sonra düzelt")
                r["log"].append([round(time.time()), f"Düzeltme: {text}"])
                last = r["shots"][-1]
                last["prompt_data"] = dict(last["prompt_data"], scene=last["prompt_data"]["scene"] + f" (revize: {text[:60]})")
                last["text"] = render_prompt(r, last["prompt_data"])
                r["status"] = "planned"
                r["log"].append([round(time.time()), "Plan hazır (0.6 sn, 1 tur)"])
                return self.send_json(run_view(r))
            if p == "/api/projects":
                act = b.get("action")
                if act == "create":
                    fid = uuid.uuid4().hex[:8]
                    FOLDERS.append({"id": fid, "name": b.get("name") or "Proje", "created": time.time()})
                    pr = {"id": uuid.uuid4().hex[:8], "name": b.get("name") or "Adsız proje", "folder": fid, "jobs": [], "runs": [], "created": time.time()}
                    PROJECTS.append(pr)
                    return self.send_json(pr)
                if act == "rename":
                    for pr in PROJECTS:
                        if pr["id"] == b.get("id"):
                            pr["name"] = b.get("name") or pr["name"]
                    return self.send_json(PROJECTS)
                if act == "delete":
                    PROJECTS[:] = [x for x in PROJECTS if x["id"] != b.get("id")]
                    return self.send_json(PROJECTS)
                return self.err("Bilinmeyen proje işlemi")
            if p == "/api/config":
                for k, v in b.items():
                    if k == "rewriter":
                        for kk, vv in v.items():
                            if kk in ("gemini", "openai"):
                                key = vv.pop("api_key", "")
                                CONFIG["rewriter"][kk].update(vv)
                                if key == "__CLEAR__":
                                    CONFIG["rewriter"][kk]["has_key"] = False
                                elif key:
                                    CONFIG["rewriter"][kk]["has_key"] = True
                            else:
                                CONFIG["rewriter"][kk] = vv
                    elif k == "lora_strengths":
                        for it in LORA_NODES:
                            if it["id"] in v:
                                it["strength"] = float(v[it["id"]])
                    elif k == "storage":
                        CONFIG["storage"].update(v)
                    else:
                        CONFIG[k] = v
                return self.send_json({"ok": True})
        self.send_error(404)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8191)
    ap.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args()
    build_media()
    seed_library()
    seed_jobs()
    seed_runs()
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"H3 Studio mock on http://{a.host}:{a.port}/  (ffmpeg media: {'yes' if 'clip_land.mp4' in FILES else 'no'})", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
