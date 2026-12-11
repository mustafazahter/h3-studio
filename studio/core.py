"""Shared plumbing: paths, config + secrets, JSON storage, the ComfyUI client and the media library.

Python stdlib + PIL (+ av, imported lazily for video probing) only: this runs in ComfyUI's Python.
"""
import copy
import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
GUIDES = ROOT / "guides"
DATA = Path(os.environ.get("H3STUDIO_DATA") or ROOT / "data")
LIBRARY = DATA / "library"
OUTPUTS = DATA / "outputs"
FILM_DIR = DATA / "film"
CONFIG_PATH = DATA / "config.json"
JOBS_PATH = DATA / "jobs.json"
FOLDERS_PATH = LIBRARY / "folders.json"
STATS_PATH = DATA / "stats.json"
PROJECTS_PATH = DATA / "projects.json"
# API keys are kept apart from the settings, so settings can sync to Drive while keys stay local.
SECRETS_PATH = Path(os.environ.get("H3STUDIO_SECRETS") or DATA / "secrets.json")
PORT = int(os.environ.get("H3STUDIO_PORT", 8190))
COMFY_DIR = os.environ.get("H3STUDIO_COMFY_DIR", "")
FPS = 24

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".avi"}
AUDIO_EXT = {".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac"}
ASPECTS = {"16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1), "4:3": (4, 3), "3:4": (3, 4), "21:9": (21, 9)}
IMAGE_SIZES = {"1K": 1024, "1.3K": 1344, "1.6K": 1664, "2K": 2048, "2.7K": 2720}  # long side per size button
H3IMAGE_MAX_PIXELS = 4_200_000  # ~4 MP is what an L4 holds for H3-Image


class UserError(ValueError):
    """A problem the user can fix; its message is Turkish and goes to the UI as {"error": ...}."""


DEFAULT_CONFIG = {
    "comfy_url": os.environ.get("H3STUDIO_COMFY_URL", "http://127.0.0.1:8188"),
    "comfy_input_dir": str(Path(COMFY_DIR) / "input") if COMFY_DIR else str(DATA / "comfy_input"),
    "comfy_dir": COMFY_DIR,
    "guides": {
        "ref": str(GUIDES / "VIDEO_PROMPT_WRITING_GUIDE_ref_en.md"),
        "base": str(GUIDES / "VIDEO_PROMPT_WRITING_GUIDE_base_en.md"),
    },
    "skills_dir": "",
    "rewriter": {
        "model": "minimax_h3_rewriter_ref2va_qwen3.5_9b_w4a8.safetensors",
        "image_model": "",  # empty = the same local model with the picture spec as system prompt
        "thinking": False,
        "mtp": "auto",
        "max_length": 8192,
        "temperature": 0.7,
        "top_p": 0.8,
        "top_k": 20,
        "image_side": 768,
        "video_frames": 8,
        "provider": "local",  # local | gemini | openai
        "gemini": {"api_key": "", "model": "gemini-3.8-flash"},
        "openai": {"base_url": "", "api_key": "", "model": ""},
    },
    "video": {"profile": "quality", "audio_quality": "standard", "audio_post": False},
    # fast profile (Toybox graph): LoRA node ids in WF_fast.json; drama always on, action scaled by intensity
    "loras": {"drama": ["53", "400", "404"], "action": ["342", "344", "343"]},
    "lora_strengths": {},  # {node_id: strength} overrides from Ayarlar → LoRA grupları
    "intensity_multipliers": {"low": 0.6, "mid": 1.0, "high": 1.3},
    "extend": {"context_length": "22", "audio_context_length": 18, "tail_seconds": 3.0},
    "audio": {"aac_bitrate": "256k", "loudness_lufs": -14.0},
    "free_after_rewrite": False,
    # Film Ajanı planner: gemini / openai use the rewriter's keys (server side); local = TextGenerate
    "agent": {"provider": "gemini", "gemini_model": "", "openai_model": "", "temperature": 0.6, "max_seconds": 180},
    "image": {"engine": "auto", "steps_h3image": 6,
              "spec_ph3": str(GUIDES / "p_h3_image_spec.txt"), "spec_h3image": str(GUIDES / "h3_image_spec.txt")},
}
API_KEYS = (("rewriter", "gemini"), ("rewriter", "openai"))
# Machine paths / addresses: set only by whoever writes config.json (the Colab cell), never by a browser request.
SERVER_ONLY_KEYS = ("comfy_url", "comfy_input_dir", "comfy_dir", "guides", "skills_dir")
SERVER_ONLY_PREFIXES = {"image": "spec_"}

lock = threading.RLock()


def load_json(path, default):
    path = Path(path)
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return copy.deepcopy(default)


def save_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def deep_merge(base, extra):
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            deep_merge(base[k], v)
        else:
            base[k] = v
    return base


def load_config():
    saved = load_json(CONFIG_PATH, {})
    cfg = deep_merge(copy.deepcopy(DEFAULT_CONFIG), saved)
    if os.environ.get("H3STUDIO_COMFY_URL") and not saved.get("comfy_url"):
        cfg["comfy_url"] = os.environ["H3STUDIO_COMFY_URL"]
    secrets = load_json(SECRETS_PATH, {})
    for a, b in API_KEYS:
        if secrets.get(b):
            cfg[a][b]["api_key"] = secrets[b]
    return cfg


def public_config(cfg):
    """Config for the browser: API keys are never sent back, only whether one is stored."""
    out = copy.deepcopy(cfg)
    for a, b in API_KEYS:
        sect = out[a][b]
        sect["has_key"] = bool(sect.get("api_key"))
        sect["api_key"] = ""
    return out


def save_config(new):
    """An empty api_key from the form keeps the stored key; "__CLEAR__" removes it."""
    old = load_config()
    new = {k: copy.deepcopy(new[k]) for k in DEFAULT_CONFIG if k in new and k not in SERVER_ONLY_KEYS}
    for sect, prefix in SERVER_ONLY_PREFIXES.items():
        if isinstance(new.get(sect), dict):
            new[sect] = {k: v for k, v in new[sect].items() if not k.startswith(prefix)}
    secrets = {}
    for a, b in API_KEYS:
        sect = new.get(a, {}).get(b)
        if isinstance(sect, dict):
            sect.pop("has_key", None)
            key = sect.pop("api_key", "")
            key = "" if key == "__CLEAR__" else (key or "").strip() or old[a][b].get("api_key", "")
        else:
            key = old[a][b].get("api_key", "")
        if key:
            secrets[b] = key
    stored = deep_merge(load_json(CONFIG_PATH, {}), new)
    for a, b in API_KEYS:
        stored.get(a, {}).get(b, {}).pop("api_key", None)
    save_json(CONFIG_PATH, stored)
    if secrets or SECRETS_PATH.exists():
        save_json(SECRETS_PATH, secrets)


def input_dir(cfg):
    p = Path(cfg["comfy_input_dir"])
    p.mkdir(parents=True, exist_ok=True)
    return p


# ---------------------------------------------------------------- ComfyUI client

def comfy(cfg, path, payload=None, timeout=60):
    url = cfg["comfy_url"].rstrip("/") + path
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def queue_prompt(cfg, wf, client_id=""):
    try:
        return comfy(cfg, "/prompt", {"prompt": wf, "client_id": client_id})["prompt_id"]
    except urllib.error.HTTPError as e:
        raise RuntimeError("ComfyUI iş akışını reddetti: " + e.read().decode("utf-8", "replace")[:2000])
    except (urllib.error.URLError, OSError) as e:
        raise RuntimeError(f"ComfyUI'ye bağlanılamadı ({cfg['comfy_url']}): {getattr(e, 'reason', e)}")


def history_entry(cfg, prompt_id):
    return comfy(cfg, f"/history/{prompt_id}").get(prompt_id)


def execution_error(entry):
    for name, msg in entry.get("status", {}).get("messages", []):
        if name == "execution_error":
            return f"{msg.get('node_type')}: {msg.get('exception_message', '').strip()}"
    return "ComfyUI çalıştırma hatası"


def wait_prompt(cfg, prompt_id, timeout=1800, cancel=None):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if cancel and cancel():
            raise RuntimeError("Durduruldu")
        entry = history_entry(cfg, prompt_id)
        if entry:
            if entry.get("status", {}).get("status_str") == "error":
                raise RuntimeError(execution_error(entry))
            return entry
        time.sleep(1.0)
    raise RuntimeError("ComfyUI beklenirken zaman aşımı oldu")


def comfy_download(cfg, fileinfo, dest):
    q = urllib.parse.urlencode({"filename": fileinfo["filename"], "subfolder": fileinfo.get("subfolder", ""),
                                "type": fileinfo.get("type", "output")})
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(cfg["comfy_url"].rstrip("/") + "/view?" + q, timeout=600) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)
    return Path(dest)


def view_url(fileinfo):
    if not fileinfo:
        return None
    return "/api/view?" + urllib.parse.urlencode({"filename": fileinfo["filename"],
                                                  "subfolder": fileinfo.get("subfolder", ""),
                                                  "type": fileinfo.get("type", "output")})


def ffmpeg_exe():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        return None


# ---------------------------------------------------------------- media probing (av is imported lazily)

def probe_video(path):
    import av
    with av.open(str(path)) as c:
        stream = c.streams.video[0]
        duration = float(stream.duration * stream.time_base) if stream.duration else float(c.duration or 0) / av.time_base
        fps = float(stream.average_rate or 0)
        return duration, fps, len(c.streams.audio) > 0, stream.codec_context.width, stream.codec_context.height


def video_frames(path, count):
    """Sample frames uniformly; returns (duration, [(timestamp, PIL.Image)])."""
    import av
    duration, fps, *_ = probe_video(path)
    last = max(0.0, duration - max(0.1, 1 / fps if fps > 0 else 0.1))
    if fps > 0:
        count = max(1, min(count, round(duration * fps)))
    stamps = [round(last * i / (count - 1), 6) for i in range(count)] if count > 1 else [0.0]
    out = []
    with av.open(str(path)) as c:
        stream = c.streams.video[0]
        for ts in stamps:
            c.seek(int(ts / stream.time_base), stream=stream, backward=True)
            frame = None
            for f in c.decode(stream):
                frame = f
                if f.time is not None and f.time >= ts:
                    break
            if frame is not None:
                out.append((ts, frame.to_image()))
    return duration, out


def last_frame(path):
    import av
    frame = None
    with av.open(str(path)) as c:
        stream = c.streams.video[0]
        duration = probe_video(path)[0]
        c.seek(int(max(0.0, duration - 1.5) / stream.time_base), stream=stream, backward=True)
        for f in c.decode(stream):
            frame = f
    if frame is None:
        raise UserError("Uzatılacak videonun son karesi okunamadı")
    return frame.to_image()


def probe_audio_duration(path):
    try:
        import av
        with av.open(str(path)) as c:
            return float(c.duration or 0) / av.time_base
    except Exception:
        return None


# ---------------------------------------------------------------- library

def library_index():
    return load_json(LIBRARY / "library.json", [])


def save_library(index):
    save_json(LIBRARY / "library.json", index)


def kind_of(filename):
    ext = Path(filename).suffix.lower()
    return "image" if ext in IMAGE_EXT else "video" if ext in VIDEO_EXT else "audio" if ext in AUDIO_EXT else None


def add_asset(cfg, filename, body, folder=None, extra=None, sidecars=None):
    """Store a file in the library (and a copy in ComfyUI's input folder). sidecars: {key: Path} files kept next
    to the asset, e.g. {"audio_lossless": <flac>} so an extension can continue from lossless sound."""
    ext = Path(filename).suffix.lower()
    kind = kind_of(filename)
    if kind is None:
        raise UserError(f"Desteklenmeyen dosya biçimi: {ext or filename}")
    asset_id = uuid.uuid4().hex[:10]
    LIBRARY.mkdir(parents=True, exist_ok=True)
    stored = LIBRARY / f"{asset_id}{ext}"
    stored.write_bytes(body)
    item = {"id": asset_id, "name": Path(filename).name, "kind": kind, "file": stored.name,
            "comfy_name": f"h3s_{asset_id}{ext}", "created": time.time(), "folder": folder or None,
            "size": len(body)}
    thumb = LIBRARY / f"{asset_id}_thumb.jpg"
    try:
        if kind == "image":
            with Image.open(stored) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                item["width"], item["height"] = im.size
                im.thumbnail((360, 360))
                im.save(thumb, quality=85)
            item["thumb"] = thumb.name
        elif kind == "video":
            duration, fps, has_audio, w, h = probe_video(stored)
            item.update(duration=round(duration, 2), fps=round(fps, 2), has_audio=has_audio, width=w, height=h)
            frames = video_frames(stored, 1)[1]
            if frames:
                im = frames[0][1].convert("RGB")
                im.thumbnail((360, 360))
                im.save(thumb, quality=85)
                item["thumb"] = thumb.name
        elif kind == "audio":
            d = probe_audio_duration(stored)
            if d:
                item["duration"] = round(d, 2)
    except ImportError:
        pass  # no av here: the asset still works, it just has no thumbnail / duration
    except Exception as e:
        if kind == "image":
            stored.unlink(missing_ok=True)
            raise UserError(f"Görsel okunamadı: {e}")
    for key, src in (sidecars or {}).items():
        if src and Path(src).is_file():
            dest = LIBRARY / f"{asset_id}_{key}{Path(src).suffix}"
            shutil.copyfile(src, dest)
            item[key] = dest.name
    item.update(extra or {})
    shutil.copyfile(stored, input_dir(cfg) / item["comfy_name"])
    with lock:
        index = library_index()
        index.insert(0, item)
        save_library(index)
    return item


def delete_asset(cfg, asset_id):
    with lock:
        index = library_index()
        item = next((i for i in index if i["id"] == asset_id), None)
        if item is None:
            return
        index.remove(item)
        save_library(index)
    for name in (item["file"], item.get("thumb"), item.get("audio_lossless")):
        if name:
            (LIBRARY / name).unlink(missing_ok=True)
    (Path(cfg["comfy_input_dir"]) / item["comfy_name"]).unlink(missing_ok=True)


def update_asset(asset_id, **fields):
    with lock:
        index = library_index()
        for i in index:
            if i["id"] == asset_id:
                i.update(fields)
        save_library(index)


def folder_action(b):
    """Create / rename / delete a library folder. Deleting a folder moves its assets back to the top level."""
    with lock:
        folders = load_json(FOLDERS_PATH, [])
        act = b.get("action")
        if act == "create":
            name = (b.get("name") or "").strip() or "Yeni klasör"
            folders.append({"id": uuid.uuid4().hex[:8], "name": name[:40], "created": time.time()})
        elif act == "rename":
            for f in folders:
                if f["id"] == b.get("id"):
                    f["name"] = ((b.get("name") or "").strip() or f["name"])[:40]
        elif act == "delete":
            folders = [f for f in folders if f["id"] != b.get("id")]
            index = library_index()
            for item in index:
                if item.get("folder") == b.get("id"):
                    item["folder"] = None
            save_library(index)
        else:
            raise UserError("Bilinmeyen klasör işlemi")
        save_json(FOLDERS_PATH, folders)
        return folders


def create_folder(name):
    return folder_action({"action": "create", "name": name})[-1]["id"]


def move_assets(ids, folder):
    with lock:
        if folder and folder not in {f["id"] for f in load_json(FOLDERS_PATH, [])}:
            raise UserError("Klasör bulunamadı")
        index = library_index()
        for item in index:
            if item["id"] in ids:
                item["folder"] = folder or None
        save_library(index)
        return index


def asset(asset_id):
    item = next((i for i in library_index() if i["id"] == asset_id), None)
    if item is None:
        raise UserError("Bu dosya artık kütüphanede yok")
    return item


def media_path(item):
    return Path(item["path"]) if item.get("path") else LIBRARY / item["file"]


def ensure_input(cfg, item):
    """Make sure the asset's copy is in ComfyUI's input folder (a fresh runtime starts with it empty)."""
    dest = input_dir(cfg) / item["comfy_name"]
    src = media_path(item)
    if not dest.exists() and src.exists():
        shutil.copyfile(src, dest)
    return item["comfy_name"]


def restore_inputs(cfg):
    inp = Path(cfg["comfy_input_dir"])
    if not inp.is_dir():
        return 0
    restored = 0
    for item in library_index():
        dest, src = inp / item["comfy_name"], LIBRARY / item["file"]
        if not dest.exists() and src.exists():
            shutil.copyfile(src, dest)
            restored += 1
    return restored


def resized_input(cfg, item, long_side, tag):
    """A copy of an image asset in ComfyUI's input with its long side scaled to long_side (jewelry refs at 2048)."""
    name = f"h3s_{tag}_{item['id']}_{long_side}.png"
    dest = input_dir(cfg) / name
    if not dest.exists():
        with Image.open(media_path(item)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            scale = long_side / max(im.size)
            im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.LANCZOS)
            im.save(dest)
    return name


# ---------------------------------------------------------------- references and sizes

# @Görsel1 / @Video1 / @Ses1 (Turkish UI), @Image1 / @Audio1, and Toybox's @圖片1 / @影片1 / @音訊1
MENTION_RE = re.compile(r"@(Görsel|Gorsel|Resim|Image|Picture|圖片|图片|Video|影片|视频|Ses|Audio|音訊|音频)\s?(\d+)",
                        re.IGNORECASE)
MENTION_KIND = {"görsel": "image", "gorsel": "image", "resim": "image", "image": "image", "picture": "image",
                "圖片": "image", "图片": "image",
                "video": "video", "影片": "video", "视频": "video", "ses": "audio", "audio": "audio", "音訊": "audio",
                "音频": "audio"}
LABEL = {"image": "Picture", "video": "Video", "audio": "Audio"}
TR_LABEL = {"image": "Görsel", "video": "Video", "audio": "Ses"}


def mention_kind(word):
    return MENTION_KIND.get(word.lower(), MENTION_KIND.get(word))


def resolve_mentions(text, tray):
    """Map @GörselN mentions (N = position among tray items of that kind) to compact H3 tags <Picture k>.

    The extension source video is not a reference, so it is skipped when numbering. Only mentioned assets are
    used, numbered by first mention. Returns (text_with_tags, {"image": [...], "video": [...], "audio": [...]})."""
    index = {i["id"]: i for i in library_index()}
    by_kind = {"image": [], "video": [], "audio": []}
    for entry in tray:
        item = index.get(entry["id"])
        if item and not entry.get("extend"):
            by_kind[item["kind"]].append(dict(item, use_audio=entry.get("use_audio", True)))
    chosen = {"image": [], "video": [], "audio": []}
    assigned = {}

    def repl(m):
        kind = mention_kind(m.group(1))
        n = int(m.group(2))
        pool = by_kind[kind]
        if not 1 <= n <= len(pool):
            raise UserError(f"Referans bulunamadı: {m.group(0)}")
        key = (kind, n)
        if key not in assigned:
            chosen[kind].append(pool[n - 1])
            assigned[key] = len(chosen[kind])
        return f"<{LABEL[kind]} {assigned[key]}>"

    return MENTION_RE.sub(repl, text), chosen


def round32(x):
    return max(32, int(round(x / 32)) * 32)


def video_dims(aspect, resolution, auto_size=None):
    """Short side from 480P/720P/1080P; aspect "auto" follows auto_size (first picture / extension source)."""
    try:
        short = int(str(resolution).rstrip("pP"))
    except ValueError:
        short = 720
    if aspect == "auto" and auto_size and auto_size[0] and auto_size[1]:
        a, b = auto_size
        a = min(max(a, b * 9 / 21), b * 21 / 9)  # keep odd pictures within 21:9 .. 9:21
    else:
        a, b = ASPECTS.get(aspect, (16, 9))
    w, h = (short * a / b, short) if a >= b else (short, short * b / a)
    return round32(w), round32(h)


def image_dims(aspect, size_key, refs, max_pixels=None):
    long_side = IMAGE_SIZES.get(size_key, 1344)
    if aspect == "auto":
        a, b = (refs[0]["width"], refs[0]["height"]) if refs and refs[0].get("width") else (1, 1)
    else:
        a, b = ASPECTS.get(aspect, (1, 1))
    w, h = (long_side, long_side * b / a) if a >= b else (long_side * a / b, long_side)
    if max_pixels and w * h > max_pixels:
        s = (max_pixels / (w * h)) ** 0.5
        w, h = w * s, h * s
    return round32(w), round32(h)


# ---------------------------------------------------------------- jobs store

def load_jobs():
    return load_json(JOBS_PATH, [])


def add_job(job):
    with lock:
        jobs = load_jobs()
        jobs.insert(0, job)
        save_json(JOBS_PATH, jobs)
    return job


def get_job(job_id):
    return next((j for j in load_jobs() if j["id"] == job_id), None)


def update_job(job_id, **fields):
    with lock:
        jobs = load_jobs()
        out = None
        for j in jobs:
            if j["id"] == job_id:
                j.update(fields)
                out = dict(j)
        save_json(JOBS_PATH, jobs)
    return out


def new_id(n=12):
    return uuid.uuid4().hex[:n]


# ---------------------------------------------------------------- projects (minimal)

def projects():
    return load_json(PROJECTS_PATH, [])


def project_action(b):
    """create {name} / rename {id, name} / delete {id} / add {id, job?, run?}."""
    with lock:
        items = projects()
        act = b.get("action", "create")
        if act == "create":
            name = (b.get("name") or "").strip()[:60] or "Yeni proje"
            p = {"id": new_id(8), "name": name, "folder": create_folder(name), "jobs": [], "film_runs": [],
                 "created": time.time()}
            items.insert(0, p)
        elif act == "rename":
            p = next((p for p in items if p["id"] == b.get("id")), None)
            if not p:
                raise UserError("Proje bulunamadı")
            p["name"] = (b.get("name") or "").strip()[:60] or p["name"]
            folders = load_json(FOLDERS_PATH, [])
            for f in folders:
                if f["id"] == p.get("folder"):
                    f["name"] = p["name"][:40]
            save_json(FOLDERS_PATH, folders)
        elif act == "delete":
            items = [p for p in items if p["id"] != b.get("id")]
        elif act == "add":
            p = next((p for p in items if p["id"] == b.get("id")), None)
            if not p:
                raise UserError("Proje bulunamadı")
            if b.get("job") and b["job"] not in p["jobs"]:
                p["jobs"].append(b["job"])
            if b.get("run") and b["run"] not in p["film_runs"]:
                p["film_runs"].append(b["run"])
        else:
            raise UserError("Bilinmeyen proje işlemi")
        save_json(PROJECTS_PATH, items)
        return items


def attach_to_project(project_id, job=None, run=None):
    if not project_id:
        return
    try:
        project_action({"action": "add", "id": project_id, "job": job, "run": run})
    except UserError:
        pass


def project_folder(project_id):
    p = next((p for p in projects() if p["id"] == project_id), None) if project_id else None
    return p.get("folder") if p else None
