"""H3 Studio MCP gateway: a remote MCP server (Streamable HTTP, JSON-RPC 2.0, protocol 2025-06-18) in front of the
studio, so an MCP client (Claude Code, Claude Desktop) can generate videos and pictures, run try-on and the film agent
and run ComfyUI workflows in the Colab session.

It is a separate small listener (default 127.0.0.1:8192) that exposes only:
    POST /mcp            JSON-RPC (plain JSON responses; GET and DELETE answer 405: no SSE stream, no sessions)
    GET  /dl?p=&e=&s=    result downloads: HMAC-signed short-lived links, or the bearer token
    GET  /healthz        {"ok": true}, nothing else (the Colab cell waits on it)
Everything else is 404, so a tunnel pointed here never reaches the studio UI / API on 8190. Every /mcp request needs
`Authorization: Bearer <token>`; the token is made on first start (secrets.token_urlsafe(32)) and kept in
DATA/mcp_token (never in the repo, never in config.json). The gateway does the work through the studio's local HTTP
API (H3STUDIO_URL, default http://127.0.0.1:8190), so the studio process stays the only writer of jobs and runs.

Run (same environment as the studio, H3STUDIO_DATA in particular):
    python3 studio/mcp_gateway.py [--port 8192] [--rotate]
Environment: H3STUDIO_MCP_PORT, H3STUDIO_MCP_HOST, H3STUDIO_URL, H3STUDIO_MCP_TOKEN_FILE, H3STUDIO_MCP_LINK_TTL,
H3STUDIO_MCP_PUBLIC_URL. Docs: docs/MCP.md.
"""
import argparse
import base64
import hashlib
import hmac
import http.client
import io
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import core  # noqa: E402

VERSION = "1.0"
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
PORT = int(os.environ.get("H3STUDIO_MCP_PORT", 8192))
HOST = os.environ.get("H3STUDIO_MCP_HOST", "127.0.0.1")
STUDIO = {"url": os.environ.get("H3STUDIO_URL", f"http://127.0.0.1:{core.PORT}").rstrip("/")}
TOKEN_PATH = Path(os.environ.get("H3STUDIO_MCP_TOKEN_FILE") or core.DATA / "mcp_token")
LINK_TTL = int(os.environ.get("H3STUDIO_MCP_LINK_TTL", 3600))
MAX_BODY = 48 * 1024 * 1024        # one JSON-RPC request (base64 uploads included)
MAX_B64_BYTES = 32 * 1024 * 1024   # upload_asset from base64, decoded
MAX_URL_BYTES = 300 * 1024 * 1024  # upload_asset from an https URL
MAX_WAIT = 50                      # seconds one tool call may wait (Cloudflare drops requests silent for 100 s)
REWRITE_WAIT = 40                  # generate_* with use_rewriter: answer with a task id after this long
PLAN_WAIT = 75                     # film_plan: the same
LINK_PREFIXES = ("/outputs/", "/library/", "/api/view?")
PENDING = ("queued", "running", "joining")
FILM_BUSY = ("planning", "running")


# ---------------------------------------------------------------- token and signed links

def load_token():
    try:
        tok = TOKEN_PATH.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return tok or None


def ensure_token(rotate=False):
    """The bearer token; made on first start (or on rotate). Never printed here."""
    tok = None if rotate else load_token()
    if tok:
        return tok
    tok = secrets.token_urlsafe(32)
    TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = TOKEN_PATH.with_name(TOKEN_PATH.name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(tok + "\n")
    tmp.replace(TOKEN_PATH)
    return tok


def bearer(headers):
    auth = (headers.get("Authorization") or "").strip()
    scheme, _, value = auth.partition(" ")
    return value.strip() if scheme.lower() == "bearer" else ""


def token_ok(given, token=None):
    token = token if token is not None else load_token()
    if not token or not given:
        return False
    return hmac.compare_digest(given.encode("utf-8"), token.encode("utf-8"))


def _link_key(token):
    return hmac.new(token.encode("utf-8"), b"h3studio-mcp-download-v1", hashlib.sha256).digest()


def _link_sig(token, path, exp):
    mac = hmac.new(_link_key(token), f"{path}\n{exp}".encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode().rstrip("=")


def sign_path(path, ttl=None, token=None):
    """'/dl?p=…&e=…&s=…' for a studio file path; valid for ttl seconds (rotating the token voids every link)."""
    token = token or GATEWAY.token
    exp = int(time.time() + (LINK_TTL if ttl is None else ttl))
    return "/dl?" + urllib.parse.urlencode({"p": path, "e": exp, "s": _link_sig(token, path, exp)})


def link_allowed(path):
    return bool(path) and path.startswith(LINK_PREFIXES) and ".." not in path.split("?")[0]


def check_link(path, exp, sig, token=None):
    """None when the signed link is valid, else a Turkish reason."""
    token = token or GATEWAY.token
    try:
        exp_i = int(exp)
    except (TypeError, ValueError):
        return "Geçersiz bağlantı"
    if not hmac.compare_digest(_link_sig(token, path, exp_i), sig or ""):
        return "Geçersiz bağlantı"
    if exp_i < time.time():
        return "Bağlantının süresi doldu; get_result ile yenisini al"
    return None


# ---------------------------------------------------------------- talking to the studio

class ToolError(Exception):
    """A problem reported back to the client as a tool result with isError (message in Turkish)."""


def studio(method, path, body=None, raw=None, headers=None, timeout=60):
    data = raw if raw is not None else (None if body is None else json.dumps(body).encode("utf-8"))
    h = {} if raw is not None else {"Content-Type": "application/json"}
    h.update(headers or {})
    req = urllib.request.Request(STUDIO["url"] + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read() or b"{}").get("error")
        except ValueError:
            msg = None
        raise ToolError(msg or f"H3 Studio HTTP {e.code}")
    except (urllib.error.URLError, OSError) as e:
        raise ToolError(f"H3 Studio sunucusuna ulaşılamadı ({getattr(e, 'reason', e)}); Colab ③ hücresi çalışıyor mu?")


def studio_bytes(path, limit=64 * 1024 * 1024):
    with urllib.request.urlopen(STUDIO["url"] + path, timeout=60) as r:
        return r.read(limit)


def all_jobs():
    return studio("GET", "/api/jobs")


def find_job(job_id):
    return next((j for j in all_jobs() if j["id"] == job_id), None)


# ---------------------------------------------------------------- background tasks (work longer than one request)

TASKS = {}
TASKS_LOCK = threading.Lock()


def background(kind, label, fn):
    """Run fn(task) in a thread; fn returns {"job_id"} or {"run_id"}. A task id stands in until then."""
    task = {"id": "task_" + secrets.token_hex(5), "kind": kind, "label": label, "status": "running",
            "created": time.time(), "event": threading.Event(), "cancelled": False}

    def go():
        try:
            task.update(fn(task) or {})
            task["status"] = "cancelled" if task["cancelled"] and not (task.get("job_id") or task.get("run_id")) \
                else "done"
        except Exception as e:
            task["status"], task["error"] = "error", str(e) if isinstance(e, ToolError) else f"{type(e).__name__}: {e}"
        finally:
            task["event"].set()
    with TASKS_LOCK:
        TASKS[task["id"]] = task
        for old in sorted(TASKS.values(), key=lambda t: t["created"])[:-200]:  # keep the latest 200
            TASKS.pop(old["id"], None)
    threading.Thread(target=go, daemon=True, name=task["id"]).start()
    return task


def task_view(task):
    out = {"task_id": task["id"], "kind": task["kind"], "status": task["status"], "stage": task["label"]}
    for k in ("job_id", "run_id", "error"):
        if task.get(k):
            out[k] = task[k]
    return out


# ---------------------------------------------------------------- shaping results

def iso(ts):
    return time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(ts)) if ts else None


def trunc(text, n=400):
    text = str(text or "")
    return text if len(text) <= n else text[: n - 1] + "…"


def prune(d):
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


def compact_job(job, ctx):
    status = job.get("status")
    prog = job.get("progress") or {}
    out = {"id": job["id"], "kind": job.get("kind"), "status": status,
           "task": job.get("task_label") or job.get("task"), "profile": job.get("profile"),
           "engine": job.get("engine"), "workflow": job.get("workflow"), "created": iso(job.get("created")),
           "prompt": trunc(job.get("prompt"), 300), "seconds": job.get("seconds"), "seed": job.get("seed"),
           "size": f"{job['width']}x{job['height']}" if job.get("width") else None,
           "error": job.get("error"), "warnings": job.get("warnings"), "children": job.get("children"),
           "parent": job.get("parent"), "cancelled": job.get("cancelled")}
    if status in PENDING:
        out.update(stage=prog.get("stage_label") or job.get("stage"), percent=prog.get("percent"),
                   eta_seconds=prog.get("eta"))
    if status == "done":
        out["outputs"] = [prune({"kind": o.get("kind"), "name": o.get("name"), "url": ctx.link(o.get("url"))})
                          for o in job.get("outputs") or [] if o.get("url")]
    return prune(out)


def compact_asset(a):
    return prune({"id": a["id"], "name": a.get("name"), "kind": a.get("kind"), "width": a.get("width"),
                  "height": a.get("height"), "duration": a.get("duration"), "has_audio": a.get("has_audio"),
                  "created": iso(a.get("created")), "from_job": a.get("from_job"), "folder": a.get("folder")})


def thumbnail(path, side=512):
    """A small JPEG (base64) of a studio picture or video file, or None."""
    try:
        from PIL import Image, ImageOps
        if path.startswith("/outputs/") and core.kind_of(path) == "video":
            local = core.OUTPUTS / urllib.parse.unquote(path[len("/outputs/"):])
            if not local.is_file():
                return None
            frames = core.video_frames(local, 1)[1]
            if not frames:
                return None
            im = frames[0][1]
        else:
            im = Image.open(io.BytesIO(studio_bytes(path)))
            im = ImageOps.exif_transpose(im)
        im = im.convert("RGB")
        im.thumbnail((side, side))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=80)
        return base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return None


def gpu_info():
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--query-gpu=name,memory.used,memory.total,utilization.gpu",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5).stdout
        name, used, total, util = [x.strip() for x in out.splitlines()[0].split(",")]
        return {"name": name, "memory_used_mb": int(used), "memory_total_mb": int(total), "utilization": int(util)}
    except Exception:
        return None


# ---------------------------------------------------------------- input validation (the subset of JSON Schema used)

TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}


def check(schema, value, where="arguments"):
    t = schema.get("type")
    if t:
        ok = isinstance(value, TYPES[t]) and not (t in ("integer", "number") and isinstance(value, bool))
        if not ok:
            raise ToolError(f"{where}: {t} olmalı")
    if "enum" in schema and value not in schema["enum"]:
        raise ToolError(f"{where}: şunlardan biri olmalı: {', '.join(map(str, schema['enum']))}")
    if t in ("integer", "number"):
        if "minimum" in schema and value < schema["minimum"]:
            raise ToolError(f"{where}: en az {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            raise ToolError(f"{where}: en çok {schema['maximum']}")
    if t == "string":
        if len(value) > schema.get("maxLength", 1 << 30):
            raise ToolError(f"{where}: en çok {schema['maxLength']} karakter")
        if schema.get("minLength") and len(value.strip()) < schema["minLength"]:
            raise ToolError(f"{where}: boş olamaz")
    if t == "array":
        if len(value) > schema.get("maxItems", 1 << 30):
            raise ToolError(f"{where}: en çok {schema['maxItems']} öğe")
        for i, v in enumerate(value):
            check(schema.get("items", {}), v, f"{where}[{i}]")
    if t == "object" and "properties" in schema:
        props = schema["properties"]
        for k in schema.get("required", []):
            if k not in value:
                raise ToolError(f"{where}: '{k}' gerekli")
        if schema.get("additionalProperties") is False:
            extra = sorted(set(value) - set(props))
            if extra:
                raise ToolError(f"{where}: bilinmeyen alan: {', '.join(extra)}")
        for k, v in value.items():
            if k in props:
                check(props[k], v, f"{where}.{k}" if where != "arguments" else k)


# ---------------------------------------------------------------- tools

ASSET_ID = {"type": "string", "maxLength": 64, "description": "Asset id from upload_asset / list_assets"}
ASSET_IDS = {"type": "array", "items": ASSET_ID, "maxItems": 16}
ASPECTS = ["auto", "16:9", "9:16", "1:1", "4:3", "3:4", "21:9"]
RESOLUTIONS = ["480P", "720P", "1080P"]
PROFILES = ["quality", "max", "fast"]
IMAGE_SIZES = list(core.IMAGE_SIZES)
SLOTS = ["top", "bottom", "dress", "outerwear", "shoes", "bag", "jewelry", "watch", "eyewear", "hat"]
WAIT = {"type": "integer", "minimum": 0, "maximum": MAX_WAIT,
        "description": f"Wait up to this many seconds (max {MAX_WAIT}) for the job to finish before answering / "
                       "En fazla bu kadar saniye bekle"}
TOOLS = {}


def tool(name, title, description, properties=None, required=(), read_only=False, destructive=False):
    schema = {"type": "object", "properties": properties or {}, "additionalProperties": False}
    if required:
        schema["required"] = list(required)

    def deco(fn):
        TOOLS[name] = {"name": name, "title": title, "description": description, "inputSchema": schema,
                       "annotations": {"title": title, "readOnlyHint": read_only, "destructiveHint": destructive,
                                       "openWorldHint": False}, "fn": fn}
        return fn
    return deco


class Ctx:
    """Per request: builds absolute signed download links from the public address the client used."""

    def __init__(self, base):
        self.base = base

    def link(self, path):
        if not path:
            return None
        if path.startswith("/api/view") and not path.startswith("/api/view?"):
            return None
        return self.base + sign_path(path) if link_allowed(path) else None


@tool("status", "Status / Durum",
      "Health of the H3 Studio Colab session: ComfyUI connection, which features are installed (video profiles, "
      "H3-Image, P-H3, FASHN try-on, extension, audio post), GPU, job queue, and the option values the other tools "
      "accept. Call this first. / Oturumun durumu: kurulu özellikler, GPU, kuyruk ve seçenekler.", read_only=True)
def t_status(args, ctx):
    doctor = studio("GET", "/api/doctor")
    cfg = studio("GET", "/api/config")
    jobs = all_jobs()
    feats = {k: prune({"ok": v.get("ok"), "missing": (v.get("missing") or [])[:4]})
             for k, v in (doctor.get("features") or {}).items()}
    return prune({
        "comfy_connected": doctor.get("comfy"), "features": feats,
        "image_engine_default": doctor.get("image_engine_default"),
        "queue": {"queued": sum(j["status"] == "queued" for j in jobs),
                  "running": sum(j["status"] in ("running", "joining") for j in jobs)},
        "gpu": gpu_info(), "studio_version": cfg.get("version"),
        "default_video_profile": (cfg.get("config") or {}).get("video", {}).get("profile"),
        "options": {"video_profiles": [p["id"] for p in cfg.get("profiles", [])], "aspects": ASPECTS,
                    "resolutions": RESOLUTIONS, "image_sizes": cfg.get("image_sizes"),
                    "tryon_slots": [s["id"] for s in (cfg.get("tryon") or {}).get("slots", [])],
                    "tryon_motions": (cfg.get("tryon") or {}).get("motions"),
                    "tryon_cameras": (cfg.get("tryon") or {}).get("cameras"),
                    "film_templates": [t["id"] for t in cfg.get("film_templates", [])]},
        "notes": "One L4 GPU: jobs run one at a time. Results: job_status → get_result (links expire in "
                 f"{LINK_TTL // 60} min). Disclose AI-generated content (MiniMax H3 license)."})


def _video_body(args):
    refs = args.get("references") or []
    first, last = args.get("first_frame"), args.get("last_frame")
    mode = args.get("mode") or ("frames" if (first or last) else "ref" if (refs or args.get("extend_video")) else "text")
    prompt = args["prompt"].strip()
    if mode == "ref" and refs and not core.MENTION_RE.search(prompt):
        raise ToolError("Referansları prompt içinde an: @Image1, @Image2 … (görseller), @Video1, @Audio1 — her tür kendi "
                        "sırasıyla numaralanır. / Mention references in the prompt as @Image1, @Video1, @Audio1 "
                        "(numbered per kind in the order given); unmentioned references are not used.")
    if mode != "ref" and (refs or args.get("extend_video")):
        raise ToolError("references / extend_video yalnız mode=ref ile kullanılır")
    if mode == "frames" and not (first or last):
        raise ToolError("mode=frames için first_frame veya last_frame gerekli")
    tray = [{"id": a} for a in refs]
    if args.get("extend_video"):
        tray.append({"id": args["extend_video"], "extend": True})
    body = {"mode": mode, "prompt": prompt, "tray": tray, "seconds": args.get("seconds", 10),
            "resolution": args.get("resolution", "720P"),
            "aspect": args.get("aspect") or ("auto" if (refs or first or last or args.get("extend_video")) else "16:9")}
    for k in ("profile", "seed", "audio_quality", "project"):
        if args.get(k) is not None:
            body[k] = args[k]
    if mode == "frames":
        body.update(first_id=first, last_id=last)
    return body


def _submit_with_rewriter(kind, body, ctx, rewrite_body=None):
    """Improve the prompt with the studio's rewriter, then queue; the rewriter can take minutes, so this runs in
    the background and answers with a task id when the job is not queued within REWRITE_WAIT seconds."""
    def work(task):
        task["label"] = "Prompt iyileştiriliyor / improving the prompt"
        res = studio("POST", "/api/rewrite", rewrite_body or body, timeout=900)
        if task["cancelled"]:
            return {}
        job = studio("POST", "/api/generate", dict(body, final_prompt=res["prompt"]), timeout=300)
        task["label"] = "Kuyruğa alındı / queued"
        return {"job_id": job["id"]}
    task = background(kind, "Prompt iyileştiriliyor / improving the prompt", work)
    task["event"].wait(REWRITE_WAIT)
    if task.get("job_id"):
        return {"job": compact_job(find_job(task["job_id"]) or {"id": task["job_id"]}, ctx)}
    if task["status"] == "error":
        raise ToolError(task["error"])
    return {"task": task_view(task),
            "next": "job_status(job_id=<task_id>, wait_seconds=50) ile izle; iş kuyruğa girince gerçek iş kimliği gelir"}


@tool("generate_video", "Generate video / Video üret",
      "Queue a MiniMax H3 video with audio and return its job id at once (a 10 s 720p clip takes several minutes on "
      "the L4). Modes: text (text only), ref (reference assets; mention them in the prompt as @Image1, @Video1, "
      "@Audio1, numbered per kind in the order given), frames (first_frame and/or last_frame). extend_video continues "
      "a video asset. Profiles: quality (default, clean audio), max (slow, best audio), fast (drafts). "
      "Then call job_status with wait_seconds, and get_result. / H3 video+ses işini kuyruğa alır, iş kimliğini "
      "hemen döndürür.",
      {"prompt": {"type": "string", "minLength": 1, "maxLength": 8000,
                  "description": "What happens, camera, sound and spoken lines (end spoken lines with a period)"},
       "mode": {"type": "string", "enum": ["text", "ref", "frames"],
                "description": "Default: ref when references/extend_video given, frames when first/last frame given, "
                               "else text"},
       "references": {**ASSET_IDS, "description": "Reference assets (≤ 9 images, 3 videos, 3 audio) for mode ref"},
       "first_frame": ASSET_ID, "last_frame": ASSET_ID,
       "extend_video": {**ASSET_ID, "description": "A video asset to continue (mode ref)"},
       "seconds": {"type": "number", "minimum": 3, "maximum": 15, "description": "Length, default 10"},
       "resolution": {"type": "string", "enum": RESOLUTIONS, "description": "Short side, default 720P"},
       "aspect": {"type": "string", "enum": ASPECTS,
                  "description": "Default 16:9; auto follows the first referenced picture / frame"},
       "profile": {"type": "string", "enum": PROFILES},
       "audio_quality": {"type": "string", "enum": ["standard", "high"]},
       "seed": {"type": "integer", "minimum": 0},
       "use_rewriter": {"type": "boolean", "description": "Improve the prompt with the studio's prompt rewriter first "
                                                          "(slower; default false)"},
       "project": {"type": "string", "maxLength": 64}},
      required=["prompt"])
def t_generate_video(args, ctx):
    body = _video_body(args)
    if args.get("use_rewriter"):
        return _submit_with_rewriter("video", body, ctx)
    job = studio("POST", "/api/generate", body, timeout=300)
    return {"job": compact_job(job, ctx), "next": "job_status(job_id, wait_seconds=50) → get_result"}


@tool("generate_image", "Generate image / Görsel üret",
      "Queue a picture with H3-Image (best, up to 16 references) or P-H3 (fast, up to 8) and return the job id. "
      "With references and no @Image mention every reference is used in order and Picture 1 is the one edited; "
      "mention them as @Image1 … to pick. / Görsel üretir veya referansları düzenler.",
      {"prompt": {"type": "string", "minLength": 1, "maxLength": 8000},
       "engine": {"type": "string", "enum": ["auto", "h3image", "ph3"]},
       "references": ASSET_IDS,
       "size": {"type": "string", "enum": IMAGE_SIZES, "description": "Long side, default 2K"},
       "aspect": {"type": "string", "enum": ASPECTS, "description": "Default auto (first reference, else 1:1)"},
       "image_to_image_strength": {"type": "number", "minimum": 0.05, "maximum": 1,
                                   "description": "H3-Image only: redraw the first reference with this denoise"},
       "seed": {"type": "integer", "minimum": 0},
       "use_rewriter": {"type": "boolean", "description": "Improve the prompt first (default false)"},
       "project": {"type": "string", "maxLength": 64}},
      required=["prompt"])
def t_generate_image(args, ctx):
    body = {"mode": "image", "prompt": args["prompt"].strip(), "tray": [{"id": a} for a in args.get("references") or []],
            "image_size": args.get("size", "2K"), "aspect": args.get("aspect", "auto")}
    for k in ("engine", "seed", "project"):
        if args.get(k) is not None:
            body[k] = args[k]
    if args.get("image_to_image_strength") is not None:
        body.update(i2i=True, strength=args["image_to_image_strength"])
    if args.get("use_rewriter"):
        return _submit_with_rewriter("image", body, ctx)
    job = studio("POST", "/api/generate", body, timeout=300)
    return {"job": compact_job(job, ctx), "next": "job_status(job_id, wait_seconds=50) → get_result"}


@tool("tryon", "Virtual try-on / Giydirme",
      "Dress a person picture in garments and accessories (one picture per item) and return the parent job id; "
      "output image, or video (the try-on still animated with Ref2VA). Items: slot + asset (several items may share a slot, e.g. a necklace and earrings, ≤ 15 in all; P-H3 ≤ 7); kind 'worn' when the "
      "item photo shows it on someone (extract_worn isolates it first). / Kişi görseline kıyafet giydirir.",
      {"person": {**ASSET_ID, "description": "Picture of the person"},
       "items": {"type": "array", "maxItems": 15, "items": {
           "type": "object", "additionalProperties": False, "required": ["slot", "asset"],
           "properties": {"slot": {"type": "string", "enum": SLOTS}, "asset": ASSET_ID,
                          "kind": {"type": "string", "enum": ["product", "worn"]},
                          "label": {"type": "string", "maxLength": 80,
                                    "description": "Short English noun, e.g. 'black satin slip dress'"}}}},
       "output": {"type": "string", "enum": ["image", "video"]},
       "engine": {"type": "string", "enum": ["auto", "h3image", "ph3", "fashn"]},
       "keep": {"type": "array", "items": {"type": "string", "enum": ["face", "hair", "pose", "background", "light"]}},
       "fit": {"type": "string", "enum": ["slim", "regular", "loose"]},
       "extract_worn": {"type": "boolean"},
       "size": {"type": "string", "enum": IMAGE_SIZES},
       "note": {"type": "string", "maxLength": 300, "description": "Style note appended to the edit prompt"},
       "seed": {"type": "integer", "minimum": 0},
       "seconds": {"type": "number", "minimum": 3, "maximum": 15, "description": "Video only, default 8"},
       "motion": {"type": "string", "enum": ["runway", "turn", "pose", "fabric", "free"]},
       "camera": {"type": "string", "enum": ["static", "push", "orbit"]},
       "resolution": {"type": "string", "enum": RESOLUTIONS},
       "aspect": {"type": "string", "enum": ASPECTS},
       "profile": {"type": "string", "enum": PROFILES},
       "project": {"type": "string", "maxLength": 64}},
      required=["person", "items"])
def t_tryon(args, ctx):
    body = {"model": args["person"], "output": args.get("output", "image"),
            "items": [prune({"slot": i["slot"], "id": i["asset"], "kind": i.get("kind", "product"),
                             "label": i.get("label")}) for i in args["items"]]}
    for k in ("engine", "keep", "fit", "extract_worn", "size", "note", "seed", "seconds", "motion", "camera",
              "resolution", "aspect", "profile", "project"):
        if args.get(k) is not None:
            body[k] = args[k]
    job = studio("POST", "/api/tryon", body, timeout=120)
    return {"job": compact_job(job, ctx), "next": "job_status(job_id, wait_seconds=50) → get_result"}


def _filename(name, ctype=None):
    name = re.sub(r"[^\w.\- ]+", "_", Path(str(name or "")).name).strip(" .")[:120] or "upload"
    if not Path(name).suffix and ctype:
        ext = mimetypes.guess_extension(ctype.split(";")[0].strip())
        if ext:
            name += ext
    if core.kind_of(name) is None:
        raise ToolError("Desteklenmeyen dosya türü: görsel (png, jpg, webp), video (mp4, mov, webm) veya ses "
                        "(wav, mp3, flac) olmalı; filename uzantısını ver")
    return name


class _PinnedHTTPS(http.client.HTTPSConnection):
    """HTTPS to an address resolved (and checked) beforehand, so DNS cannot point the request elsewhere later."""

    def __init__(self, host, port, ip, timeout):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def _public_ip(host, port):
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise ToolError(f"Adres çözülemedi: {host}")
    ips = []
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        mapped = getattr(ip, "ipv4_mapped", None)
        if not ip.is_global or (mapped and not mapped.is_global):
            raise ToolError("Yerel veya özel ağ adreslerinden indirme yapılamaz")
        ips.append(str(ip))
    return ips[0]


def fetch_url(url, max_bytes=MAX_URL_BYTES, deadline=85):
    """GET an https URL on the public internet (no local / private addresses, ≤ 3 redirects, size-capped)."""
    t_end = time.time() + deadline
    for _ in range(4):
        u = urllib.parse.urlparse(url)
        if u.scheme != "https" or not u.hostname:
            raise ToolError("Yalnız https:// adresleri indirilebilir")
        port = u.port or 443
        conn = _PinnedHTTPS(u.hostname, port, _public_ip(u.hostname, port), timeout=30)
        try:
            conn.request("GET", (u.path or "/") + (f"?{u.query}" if u.query else ""),
                         headers={"User-Agent": f"H3Studio-MCP/{VERSION}", "Accept": "*/*"})
            r = conn.getresponse()
            if r.status in (301, 302, 303, 307, 308) and r.getheader("Location"):
                url = urllib.parse.urljoin(url, r.getheader("Location"))
                continue
            if r.status != 200:
                raise ToolError(f"İndirilemedi: HTTP {r.status}")
            size = r.getheader("Content-Length")
            if size and size.isdigit() and int(size) > max_bytes:
                raise ToolError(f"Dosya çok büyük (en fazla {max_bytes // (1024 * 1024)} MB)")
            buf = bytearray()
            while True:
                if time.time() > t_end:
                    raise ToolError("İndirme çok uzun sürdü")
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                buf += chunk
                if len(buf) > max_bytes:
                    raise ToolError(f"Dosya çok büyük (en fazla {max_bytes // (1024 * 1024)} MB)")
            disp = r.getheader("Content-Disposition") or ""
            m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', disp)
            name = urllib.parse.unquote(m.group(1)) if m else urllib.parse.unquote(Path(u.path).name)
            return bytes(buf), r.getheader("Content-Type"), name
        except (OSError, http.client.HTTPException) as e:
            raise ToolError(f"İndirilemedi: {type(e).__name__}: {e}")
        finally:
            conn.close()
    raise ToolError("Çok fazla yönlendirme")


@tool("upload_asset", "Upload asset / Dosya yükle",
      "Add a picture, video or audio file to the studio library from a public https URL or from base64 data "
      f"(≤ {MAX_B64_BYTES // (1024 * 1024)} MB; URLs ≤ {MAX_URL_BYTES // (1024 * 1024)} MB) and return its asset id "
      "for references, frames, try-on and workflows. / Kütüphaneye dosya ekler, asset id döndürür.",
      {"url": {"type": "string", "maxLength": 4000, "description": "https:// address of the file"},
       "data_base64": {"type": "string", "description": "File content, base64"},
       "filename": {"type": "string", "maxLength": 200,
                    "description": "Name with extension (needed with data_base64), e.g. person.jpg"}})
def t_upload_asset(args, ctx):
    if bool(args.get("url")) == bool(args.get("data_base64")):
        raise ToolError("url veya data_base64 alanlarından tam olarak birini ver")
    if args.get("url"):
        body, ctype, name = fetch_url(args["url"])
        name = _filename(args.get("filename") or name, ctype)
    else:
        raw = args["data_base64"]
        if len(raw) > MAX_B64_BYTES * 4 // 3 + 8:
            raise ToolError(f"Dosya çok büyük (en fazla {MAX_B64_BYTES // (1024 * 1024)} MB); url kullan")
        try:
            body = base64.b64decode(re.sub(r"^data:[^,]*,", "", raw), validate=False)
        except (ValueError, TypeError):
            raise ToolError("data_base64 geçerli base64 değil")
        if not body:
            raise ToolError("Dosya boş")
        name = _filename(args.get("filename"))
    item = studio("POST", "/api/upload", raw=body, headers={"X-Filename": urllib.parse.quote(name)}, timeout=300)
    return {"asset": compact_asset(item)}


@tool("list_assets", "List assets / Kütüphane",
      "List library assets (newest first) with ids, kind and size. / Kütüphanedeki dosyaları listeler.",
      {"kind": {"type": "string", "enum": ["image", "video", "audio"]},
       "search": {"type": "string", "maxLength": 100, "description": "Part of the file name"},
       "limit": {"type": "integer", "minimum": 1, "maximum": 200, "description": "Default 50"}}, read_only=True)
def t_list_assets(args, ctx):
    items = studio("GET", "/api/library")
    if args.get("kind"):
        items = [i for i in items if i.get("kind") == args["kind"]]
    if args.get("search"):
        s = args["search"].lower()
        items = [i for i in items if s in (i.get("name") or "").lower()]
    limit = args.get("limit", 50)
    return {"total": len(items), "assets": [compact_asset(i) for i in items[:limit]]}


def _wait_job(job_id, seconds, ctx):
    t_end = time.time() + min(seconds or 0, MAX_WAIT)
    if job_id.startswith("task_"):
        task = TASKS.get(job_id)
        if not task:
            raise ToolError("Görev bulunamadı (ağ geçidi yeniden başlamış olabilir); list_jobs ile bak")
        task["event"].wait(max(0, t_end - time.time()))
        if not task.get("job_id"):
            return {"task": task_view(task)}
        job_id = task["job_id"]
    while True:
        job = find_job(job_id)
        if job is None:
            raise ToolError("İş bulunamadı")
        left = t_end - time.time()
        if job["status"] not in PENDING or left <= 0:
            return {"job": compact_job(job, ctx)}
        time.sleep(min(2.0, left))


@tool("job_status", "Job status / İş durumu",
      "Status, stage, percent and ETA of a job (or of a task id from a rewriter / film_plan call). With "
      f"wait_seconds it waits up to {MAX_WAIT} s for the job to finish; call again while it runs. Finished jobs "
      "carry download links. / İşin durumu; wait_seconds ile bitmesini bekler.",
      {"job_id": {"type": "string", "maxLength": 64}, "wait_seconds": WAIT}, required=["job_id"], read_only=True)
def t_job_status(args, ctx):
    return _wait_job(args["job_id"], args.get("wait_seconds", 0), ctx)


@tool("list_jobs", "List jobs / İşler",
      "Recent jobs (newest first). status: active (queued/running), done, error or all. / Son işler.",
      {"status": {"type": "string", "enum": ["all", "active", "done", "error"]},
       "limit": {"type": "integer", "minimum": 1, "maximum": 100, "description": "Default 20"}}, read_only=True)
def t_list_jobs(args, ctx):
    jobs = [j for j in all_jobs() if not j.get("parent")]
    st = args.get("status", "all")
    if st == "active":
        jobs = [j for j in jobs if j["status"] in PENDING]
    elif st in ("done", "error"):
        jobs = [j for j in jobs if j["status"] == st]
    out = {"jobs": [compact_job(j, ctx) for j in jobs[: args.get("limit", 20)]]}
    tasks = [task_view(t) for t in list(TASKS.values()) if t["status"] == "running"]
    if tasks:
        out["pending_tasks"] = tasks
    return out


@tool("get_result", "Get result / Sonucu al",
      f"Download links (valid {LINK_TTL // 60} min, no header needed) and small JPEG previews of a finished job's "
      "files. / Bitmiş işin indirme bağlantıları ve küçük önizlemesi.",
      {"job_id": {"type": "string", "maxLength": 64},
       "previews": {"type": "boolean", "description": "Attach JPEG previews (default true)"}},
      required=["job_id"], read_only=True)
def t_get_result(args, ctx):
    job_id = args["job_id"]
    if job_id.startswith("task_"):
        task = TASKS.get(job_id)
        if not task or not task.get("job_id"):
            raise ToolError("Bu görev henüz bir iş başlatmadı; job_status ile bekle")
        job_id = task["job_id"]
    job = find_job(job_id)
    if job is None:
        raise ToolError("İş bulunamadı")
    if job["status"] != "done":
        raise ToolError(f"İş henüz bitmedi (durum: {job['status']}); job_status(wait_seconds=50) ile bekle"
                        if job["status"] in PENDING else f"İş başarısız: {job.get('error') or job['status']}")
    data = {"job": compact_job(job, ctx)}
    images = []
    if args.get("previews", True):
        for o in job.get("outputs") or []:
            if o.get("kind") in ("image", "video") and o.get("url") and len(images) < 4:
                b64 = thumbnail(o["url"])
                if b64:
                    images.append(b64)
    return data, images


@tool("cancel_job", "Cancel job / İşi iptal et",
      "Cancel a queued or running job (removes it from ComfyUI's queue, interrupts it if it is running; children of "
      "a try-on are cancelled too) or a pending task. Film runs: use film_stop. / İşi iptal eder.",
      {"job_id": {"type": "string", "maxLength": 64}}, required=["job_id"], destructive=True)
def t_cancel_job(args, ctx):
    job_id = args["job_id"]
    if job_id.startswith("task_"):
        task = TASKS.get(job_id)
        if not task:
            raise ToolError("Görev bulunamadı")
        task["cancelled"] = True
        if not task.get("job_id"):
            return {"task": task_view(task), "note": "İş kuyruğa alınmadan iptal edildi"}
        job_id = task["job_id"]
    job = studio("POST", "/api/jobs/cancel", {"id": job_id})
    return {"job": compact_job(job, ctx)}


def compact_run(run, ctx, library=None):
    lib = {i["id"]: i for i in library or []}

    def asset_link(aid):
        a = lib.get(aid)
        return ctx.link("/library/" + a["file"]) if a else None
    shots = []
    for s in run.get("shots") or []:
        frame, video = s.get("frame") or {}, s.get("video") or {}
        shots.append(prune({"id": s["id"], "scene": s.get("scene"), "seconds": s.get("seconds"),
                            "status": s.get("status_label") or s.get("status"), "text": trunc(s.get("text"), 500),
                            "frame": prune({"approved": frame.get("approved"), "url": asset_link(frame.get("asset"))
                                            or ctx.link(frame.get("thumb"))}) if frame else None,
                            "video": ctx.link(video.get("url")) if video.get("asset") else None}))
    final = run.get("final") or {}
    hints = {"planned": "film_start(run_id) ile üretimi başlat",
             "waiting_approval": "Kareleri incele; film_approve(run_id[, shot]) ile onayla",
             "running": "film_status(run_id, wait_seconds=50) ile izle",
             "done": "final.video bağlantısından indir", "stopped": "film_start ile kaldığı yerden sürdür",
             "error": "film_start ile kaldığı yerden yeniden dene"}
    return prune({"run_id": run["id"], "status": run.get("status"), "title": run.get("title"),
                  "template": run.get("template"), "seconds": run.get("seconds"), "idea": trunc(run.get("idea"), 300),
                  "error": run.get("error"),
                  "stages": [f"{s['label']}: {s['status']}" for s in run.get("stages") or []],
                  "shots": shots,
                  "final": prune({"video": ctx.link(final.get("url")), "audio": ctx.link(final.get("audio_url"))}),
                  "log": [t for _, t in (run.get("log") or [])[-5:]], "next": hints.get(run.get("status"))})


def _run(run_id, ctx):
    run = studio("GET", "/api/film/run?" + urllib.parse.urlencode({"id": run_id}))
    need_lib = any((s.get("frame") or {}).get("asset") for s in run.get("shots") or [])
    return compact_run(run, ctx, studio("GET", "/api/library") if need_lib else None)


FILM_OPTIONS = {"type": "object", "additionalProperties": False, "properties": {
    "keyframes": {"type": "boolean", "description": "Make a key frame per shot first"},
    "storyboard": {"type": "boolean", "description": "Pause for approval of the key frames (film_approve)"},
    "keyframe_use": {"type": "string", "enum": ["first_frame", "reference"]},
    "character_sheet": {"type": "boolean"},
    "transition": {"type": "string", "enum": ["auto", "cut", "extend"]},
    "music": {"type": "string", "enum": ["none", "per_scene", "whole_film"]},
    "dialogue": {"type": "boolean"}, "audio_level": {"type": "boolean"}, "rewrite": {"type": "boolean"},
    "aspect": {"type": "string", "enum": ASPECTS[1:]}, "resolution": {"type": "string", "enum": RESOLUTIONS},
    "profile": {"type": "string", "enum": PROFILES},
    "image_engine": {"type": "string", "enum": ["auto", "h3image", "ph3"]}}}


@tool("film_plan", "Film agent: plan / Film planı",
      "Plan a multi-shot film from an idea with the Film Agent (planner LLM: gemini, openai or local). Returns the "
      "plan (shots with their prompts) and a run id, or a task id when planning takes longer than ~75 s. Review it, "
      "then film_start. / Fikirden çok çekimli film planı.",
      {"idea": {"type": "string", "minLength": 1, "maxLength": 6000},
       "template": {"type": "string", "enum": ["default", "shotlist"],
                    "description": "default (≤ 60 s) or shotlist (director's shotlist, ≤ 180 s)"},
       "seconds": {"type": "integer", "minimum": 10, "maximum": 180, "description": "Total length, default 30"},
       "references": {"type": "array", "maxItems": 16, "items": {
           "type": "object", "additionalProperties": False, "required": ["asset"],
           "properties": {"asset": ASSET_ID,
                          "role": {"type": "string", "enum": ["character", "location", "product"]}}}},
       "planner": {"type": "string", "enum": ["gemini", "openai", "local"]},
       "options": FILM_OPTIONS,
       "style_prefix": {"type": "string", "maxLength": 4000, "description": "shotlist template only"},
       "project": {"type": "string", "maxLength": 64}},
      required=["idea"])
def t_film_plan(args, ctx):
    body = {"idea": args["idea"], "template": args.get("template", "default"), "seconds": args.get("seconds", 30),
            "tray": [prune({"id": r["asset"], "role": r.get("role")}) for r in args.get("references") or []],
            "options": args.get("options") or {}}
    for k in ("planner", "style_prefix", "project"):
        if args.get(k):
            body[k] = args[k]

    def work(task):
        run = studio("POST", "/api/film/plan", body, timeout=1800)
        return {"run_id": run["id"]}
    task = background("film_plan", "Film planlanıyor / planning", work)
    task["event"].wait(PLAN_WAIT)
    if task.get("run_id"):
        return _run(task["run_id"], ctx)
    if task["status"] == "error":
        raise ToolError(task["error"])
    return {"task": task_view(task), "next": "film_status(run_id=<task_id>, wait_seconds=50) ile bekle"}


@tool("film_start", "Film agent: start / Filmi başlat",
      "Start (or resume after stop / error) producing a planned film. / Planlanan filmi üretmeye başlar.",
      {"run_id": {"type": "string", "maxLength": 64}}, required=["run_id"])
def t_film_start(args, ctx):
    studio("POST", "/api/film/start", {"run_id": args["run_id"]})
    return _run(args["run_id"], ctx)


@tool("film_approve", "Film agent: approve frames / Kareleri onayla",
      "Approve (or reject with approve=false) the storyboard key frame of one shot, or of every framed shot when "
      "shot is omitted; the film continues when all are approved. / Storyboard karelerini onaylar.",
      {"run_id": {"type": "string", "maxLength": 64}, "shot": {"type": "string", "maxLength": 16},
       "approve": {"type": "boolean"}}, required=["run_id"])
def t_film_approve(args, ctx):
    body = {"run_id": args["run_id"], "approve": args.get("approve", True)}
    if args.get("shot"):
        body["shot"] = args["shot"]
    studio("POST", "/api/film/approve", body)
    return _run(args["run_id"], ctx)


@tool("film_status", "Film agent: status / Film durumu",
      f"Status of a film run: stages, shots, frames and final video links. wait_seconds (≤ {MAX_WAIT}) waits "
      "while it plans or runs. Also accepts the task id from film_plan. / Film çalışmasının durumu.",
      {"run_id": {"type": "string", "maxLength": 64}, "wait_seconds": WAIT}, required=["run_id"], read_only=True)
def t_film_status(args, ctx):
    run_id = args["run_id"]
    t_end = time.time() + min(args.get("wait_seconds", 0), MAX_WAIT)
    if run_id.startswith("task_"):
        task = TASKS.get(run_id)
        if not task:
            raise ToolError("Görev bulunamadı (ağ geçidi yeniden başlamış olabilir)")
        task["event"].wait(max(0, t_end - time.time()))
        if task["status"] == "error":
            raise ToolError(task["error"])
        if not task.get("run_id"):
            return {"task": task_view(task)}
        run_id = task["run_id"]
    while True:
        run = studio("GET", "/api/film/run?" + urllib.parse.urlencode({"id": run_id}))
        left = t_end - time.time()
        if run.get("status") not in FILM_BUSY or left <= 0:
            return _run(run_id, ctx)
        time.sleep(min(2.0, left))


@tool("film_stop", "Film agent: stop / Filmi durdur",
      "Stop a running film after the current step (film_start resumes it). / Filmi durdurur.",
      {"run_id": {"type": "string", "maxLength": 64}}, required=["run_id"], destructive=True)
def t_film_stop(args, ctx):
    studio("POST", "/api/film/stop", {"run_id": args["run_id"]})
    return _run(args["run_id"], ctx)


@tool("list_workflows", "List ComfyUI workflows / İş akışları",
      "The ready-made ComfyUI workflows (workflows/api) with a short note and what run_workflow can override "
      "(prompt nodes, seed nodes, LoadImage / LoadVideo / LoadAudio nodes). Give name for one workflow's full note "
      "and node list. / Hazır ComfyUI iş akışları.",
      {"name": {"type": "string", "maxLength": 80}}, read_only=True)
def t_list_workflows(args, ctx):
    items = studio("GET", "/api/workflows")
    if args.get("name"):
        wf = next((w for w in items if w["name"] == args["name"]), None)
        if not wf:
            raise ToolError(f"İş akışı bulunamadı: {args['name']}")
        return wf
    return {"workflows": [{"name": w["name"], "title": w["title"], "inputs": w["inputs"]} for w in items]}


@tool("run_workflow", "Run ComfyUI workflow / İş akışı çalıştır",
      "Run a workflow from list_workflows by name, or a raw ComfyUI API-format graph ({node_id: {class_type, "
      "inputs}}), with simple overrides: prompt (replaces the positive prompt text), seed, images / videos / audios "
      "(asset ids fed to the LoadImage / LoadVideo / LoadAudio nodes in graph order) and inputs "
      "({node_id: {input: value}}). Returns a job id; every file the graph saves becomes a result. / ComfyUI iş "
      "akışını çalıştırır.",
      {"name": {"type": "string", "maxLength": 80},
       "graph": {"type": "object", "description": "ComfyUI API-format graph (Export (API))"},
       "prompt": {"type": "string", "maxLength": 8000}, "seed": {"type": "integer", "minimum": 0},
       "images": ASSET_IDS, "videos": ASSET_IDS, "audios": ASSET_IDS,
       "inputs": {"type": "object", "description": "{node_id: {input_name: value}}"},
       "project": {"type": "string", "maxLength": 64}})
def t_run_workflow(args, ctx):
    if bool(args.get("name")) == bool(args.get("graph")):
        raise ToolError("name veya graph alanlarından tam olarak birini ver")
    job = studio("POST", "/api/workflows/run", args, headers={"Authorization": f"Bearer {GATEWAY.token}"},
                 timeout=120)
    return {"job": compact_job(job, ctx), "overrides": job.get("overrides"),
            "next": "job_status(job_id, wait_seconds=50) → get_result"}


INSTRUCTIONS = (
    "H3 Studio runs MiniMax H3 (video with audio), H3-Image / P-H3 (pictures), virtual try-on, a Film Agent and "
    "ComfyUI workflows on one Colab L4 GPU. Start with status. Inputs are library assets: upload_asset (https URL "
    "or base64) gives an asset id. generate_video / generate_image / tryon / run_workflow return a job id at once; "
    f"poll job_status with wait_seconds ({MAX_WAIT} max) until done, then get_result for download links "
    f"(valid {LINK_TTL // 60} min) and previews. In video ref mode mention references as @Image1, @Video1, @Audio1. "
    "Jobs run one at a time; a 10 s 720p video takes minutes. Output must be disclosed as AI-generated "
    "(MiniMax H3 license). Error messages are in Turkish.")


# ---------------------------------------------------------------- JSON-RPC

def rpc_error(rid, code, message):
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def call_tool(params, ctx):
    name = params.get("name")
    spec = TOOLS.get(name)
    if spec is None:
        return None
    args = params.get("arguments") or {}
    try:
        if not isinstance(args, dict):
            raise ToolError("arguments bir nesne olmalı")
        check(spec["inputSchema"], args)
        out = spec["fn"](args, ctx)
        data, images = out if isinstance(out, tuple) else (out, [])
        content = [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=1)}]
        content += [{"type": "image", "data": b, "mimeType": "image/jpeg"} for b in images]
        log(f"tool {name}: ok")
        return {"content": content, "isError": False}
    except ToolError as e:
        log(f"tool {name}: {e}")
        return {"content": [{"type": "text", "text": str(e)}], "isError": True}
    except Exception as e:
        log(f"tool {name}: {type(e).__name__}: {e}")
        return {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}], "isError": True}


def handle(msg, ctx):
    """One JSON-RPC message -> a response dict, or None for notifications and responses."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return rpc_error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid Request")
    if "method" not in msg:
        return None  # a response to a server request; this server sends none
    method, rid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    notification = "id" not in msg
    if not isinstance(method, str) or not isinstance(params, dict):
        return None if notification else rpc_error(rid, -32600, "Invalid Request")
    if notification:
        return None
    if method == "initialize":
        asked = params.get("protocolVersion")
        return {"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "h3-studio", "title": "H3 Studio", "version": VERSION},
            "instructions": INSTRUCTIONS}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "tools/list":
        tools = [{k: v for k, v in t.items() if k != "fn"} for t in TOOLS.values()]
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": tools}}
    if method == "tools/call":
        res = call_tool(params, ctx)
        if res is None:
            return rpc_error(rid, -32602, f"Unknown tool: {params.get('name')}")
        return {"jsonrpc": "2.0", "id": rid, "result": res}
    return rpc_error(rid, -32601, f"Method not found: {method}")


def log(text):
    print(time.strftime("%H:%M:%S"), text, flush=True)


# ---------------------------------------------------------------- HTTP

HOST_RE = re.compile(r"[A-Za-z0-9.\-]+(:\d{1,5})?|\[[0-9A-Fa-f:.]+\](:\d{1,5})?")


class Gateway:
    token = None


GATEWAY = Gateway()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "H3StudioMCP/" + VERSION
    sys_version = ""

    def log_message(self, fmt, *args):
        pass  # request lines carry signed links: keep them out of the log

    def send_json(self, data, code=200, extra=None):
        body = b"" if data is None else json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        if data is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def path_only(self):
        return urllib.parse.urlparse(self.path).path

    def authorized(self):
        return token_ok(bearer(self.headers), GATEWAY.token)

    def unauthorized(self):
        self.close_connection = True
        return self.send_json({"error": "Yetkisiz: Authorization: Bearer <anahtar> gerekli"}, 401,
                              {"WWW-Authenticate": 'Bearer realm="h3-studio"', "Connection": "close"})

    def host(self):
        for h in ("X-Forwarded-Host", "Host"):
            v = (self.headers.get(h) or "").split(",")[0].strip()
            if v and HOST_RE.fullmatch(v):
                return v
        return f"127.0.0.1:{self.server.server_address[1]}"

    def base_url(self):
        if os.environ.get("H3STUDIO_MCP_PUBLIC_URL"):
            return os.environ["H3STUDIO_MCP_PUBLIC_URL"].rstrip("/")
        proto = (self.headers.get("X-Forwarded-Proto") or "http").split(",")[0].strip().lower()
        return f"{'https' if proto == 'https' else 'http'}://{self.host()}"

    def origin_ok(self):
        """DNS-rebinding guard from the MCP spec: a browser Origin must be this server's own host."""
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        netloc = urllib.parse.urlparse(origin).netloc.lower()
        hosts = {(self.headers.get(h) or "").split(",")[0].strip().lower() for h in ("Host", "X-Forwarded-Host")}
        return bool(netloc) and netloc in hosts - {""}

    def drain(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        if 0 < n <= MAX_BODY:
            self.rfile.read(n)
        elif n:
            self.close_connection = True

    def do_GET(self):
        p = self.path_only()
        if p == "/healthz":
            return self.send_json({"ok": True})
        if p == "/mcp":
            if not self.authorized():
                return self.unauthorized()
            return self.send_json({"error": "SSE akışı yok; POST kullan"}, 405, {"Allow": "POST"})
        if p == "/dl":
            return self.download()
        return self.send_json({"error": "Bulunamadı"}, 404)

    def do_DELETE(self):
        if self.path_only() != "/mcp":
            return self.send_json({"error": "Bulunamadı"}, 404)
        if not self.authorized():
            return self.unauthorized()
        return self.send_json({"error": "Oturum yok"}, 405, {"Allow": "POST"})

    def do_POST(self):
        if self.path_only() != "/mcp":
            self.drain()
            return self.send_json({"error": "Bulunamadı"}, 404)
        if not self.authorized():
            return self.unauthorized()
        if not self.origin_ok():
            self.drain()
            return self.send_json({"error": "Başka bir siteden gelen istek reddedildi"}, 403)
        version = self.headers.get("MCP-Protocol-Version")
        if version and version not in PROTOCOL_VERSIONS:
            self.drain()
            return self.send_json(rpc_error(None, -32600, f"Unsupported MCP-Protocol-Version: {version}"), 400)
        n = int(self.headers.get("Content-Length", 0) or 0)
        if n > MAX_BODY:
            self.close_connection = True
            return self.send_json(rpc_error(None, -32600, "Request too large"), 413)
        raw = self.rfile.read(n) if n else b""
        try:
            msg = json.loads(raw)
        except ValueError:
            return self.send_json(rpc_error(None, -32700, "Parse error"), 400)
        ctx = Ctx(self.base_url())
        if isinstance(msg, list):
            if not msg:
                return self.send_json(rpc_error(None, -32600, "Invalid Request"), 400)
            out = [r for r in (handle(m, ctx) for m in msg) if r is not None]
            return self.send_json(out, 200) if out else self.send_json(None, 202)
        res = handle(msg, ctx)
        return self.send_json(res, 200) if res is not None else self.send_json(None, 202)

    def download(self):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
        path = q.get("p", "")
        if not link_allowed(path):
            return self.send_json({"error": "Bulunamadı"}, 404)
        if q.get("s"):
            why = check_link(path, q.get("e"), q.get("s"), GATEWAY.token)
            if why:
                return self.send_json({"error": why}, 403)
        elif not self.authorized():
            return self.unauthorized()
        headers = {"Range": self.headers["Range"]} if self.headers.get("Range") else {}
        req = urllib.request.Request(STUDIO["url"] + path, headers=headers)
        try:
            r = urllib.request.urlopen(req, timeout=600)
        except urllib.error.HTTPError as e:
            return self.send_json({"error": f"Dosya alınamadı (HTTP {e.code})"}, 404 if e.code == 404 else 502)
        except (urllib.error.URLError, OSError):
            return self.send_json({"error": "H3 Studio sunucusuna ulaşılamadı"}, 502)
        with r:
            self.send_response(r.status)
            for h in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
                if r.headers.get(h):
                    self.send_header(h, r.headers[h])
            name = Path(urllib.parse.unquote(path.split("?")[0])).name
            if path.startswith("/api/view?"):
                name = dict(urllib.parse.parse_qsl(path.split("?", 1)[1])).get("filename", name)
            safe = re.sub(r"[^\w.\-]+", "_", name)[:120] or "file"
            self.send_header("Content-Disposition", f'inline; filename="{safe}"')
            self.send_header("Cache-Control", "private, no-store")
            if not r.headers.get("Content-Length"):
                self.close_connection = True
            self.end_headers()
            shutil.copyfileobj(r, self.wfile, 1 << 20)


def make_server(port=None, host=None, studio_url=None, rotate=False):
    GATEWAY.token = ensure_token(rotate=rotate)
    if studio_url:
        STUDIO["url"] = studio_url.rstrip("/")
    ThreadingHTTPServer.allow_reuse_address = os.name != "nt"
    ThreadingHTTPServer.daemon_threads = True
    return ThreadingHTTPServer((host or HOST, PORT if port is None else port), Handler)


def main():
    ap = argparse.ArgumentParser(description="H3 Studio MCP gateway (remote MCP over Streamable HTTP)")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--host", default=HOST)
    ap.add_argument("--studio", default=STUDIO["url"], help="studio base URL (default %(default)s)")
    ap.add_argument("--rotate", action="store_true", help="make a new token (old links and clients stop working)")
    a = ap.parse_args()
    httpd = make_server(a.port, a.host, a.studio, rotate=a.rotate or os.environ.get("H3STUDIO_MCP_ROTATE") == "1")
    log(f"H3 Studio MCP gateway on http://{a.host}:{httpd.server_address[1]}/mcp → studio {STUDIO['url']} "
        f"(token file: {TOKEN_PATH})")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
