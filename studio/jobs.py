"""Jobs: queue video / picture graphs, follow them over ComfyUI's websocket, finish them (lossless audio +
single mux, extension join) and estimate the time left. Parent jobs (try-on) have child jobs."""
import base64
import copy
import json
import os
import shutil
import socket
import struct
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import audio
import core
import graphs
import rewriter
from core import UserError
from doctor import DOCTOR

STAGE_LABELS = {
    "queued": "Sırada", "prepare": "Hazırlanıyor", "low": "Düşük çözünürlük", "high": "Yüksek çözünürlük",
    "sample": "Örnekleniyor", "audio_refine": "Ses arıtılıyor", "draw": "Çiziliyor",
    "decode": "Çözülüyor / kaydediliyor", "mux": "Ses birleştiriliyor", "join": "Uzatma birleştiriliyor",
    "rewrite": "Prompt hazırlanıyor", "children": "Alt işler sürüyor", "done": "Tamam", "error": "Hata",
}
TASK_LABELS = {"Ref2VA": "Ref2VA", "I2VA": "I2VA", "FL2VA": "FL2VA", "L2VA": "L2VA", "T2VA": "T2VA",
               "Edit": "Düzenle", "T2I": "T2I", "I2I": "Görselden görsel", "Tryon": "Giydirme", "Tryoff": "Ayıklama",
               "Workflow": "İş akışı"}
PENDING = ("queued", "running", "joining")
POLL_SECONDS = 3.0  # how often child-job waiters re-check (tests lower it)
# A queued prompt ComfyUI no longer knows (not in /queue, not in /history: ComfyUI restarted) fails after it was
# missing on two refreshes at least MISSING_GRACE seconds apart (guards the moment between queue and history).
MISSING_GRACE = 10.0
MISSING_ERROR = "ComfyUI yeniden başladı; işi tekrar başlat"
CANCELLED_ERROR = "İptal edildi"


# ---------------------------------------------------------------- progress monitor (stdlib websocket)

class Monitor(threading.Thread):
    """Listens to ComfyUI's websocket; prompts are queued with this client id, so their events come here."""

    def __init__(self):
        super().__init__(daemon=True, name="monitor")
        self.client_id = "h3studio-" + uuid.uuid4().hex[:8]
        self.state = {}
        self.connected = False
        self.mutex = threading.Lock()

    def run(self):
        while True:
            try:
                self.listen(core.load_config()["comfy_url"])
            except Exception:
                pass
            self.connected = False
            time.sleep(3)

    def listen(self, comfy_url):
        u = urllib.parse.urlparse(comfy_url)
        host, port = u.hostname, u.port or (443 if u.scheme == "https" else 80)
        sock = socket.create_connection((host, port), timeout=30)
        if u.scheme == "https":
            import ssl
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        key = base64.b64encode(os.urandom(16)).decode()
        sock.sendall((f"GET {u.path.rstrip('/')}/ws?clientId={self.client_id} HTTP/1.1\r\nHost: {host}:{port}\r\n"
                      f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                      "Sec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = sock.recv(1024)
            if not chunk:
                raise ConnectionError("websocket handshake failed")
            head += chunk
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError("websocket refused")
        buf = head.split(b"\r\n\r\n", 1)[1]
        sock.settimeout(None)
        self.connected = True

        def read(n):
            nonlocal buf
            while len(buf) < n:
                chunk = sock.recv(65536)
                if not chunk:
                    raise ConnectionError("websocket closed")
                buf += chunk
            out, buf = buf[:n], buf[n:]
            return out

        while True:
            b1, b2 = read(2)
            opcode, length = b1 & 0x0F, b2 & 0x7F
            if length == 126:
                length = struct.unpack(">H", read(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", read(8))[0]
            mask = read(4) if b2 & 0x80 else None
            payload = read(length)
            if mask:
                payload = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
            if opcode == 8:
                raise ConnectionError("websocket closed")
            if opcode == 9:
                m = os.urandom(4)
                sock.sendall(bytes([0x8A, 0x80 | len(payload)]) + m + bytes(c ^ m[i % 4] for i, c in enumerate(payload)))
            elif opcode == 1:
                try:
                    self.handle(json.loads(payload))
                except Exception:
                    pass

    def handle(self, msg):
        kind, data = msg.get("type"), msg.get("data") or {}
        pid = data.get("prompt_id")
        if not pid:
            return
        now = time.time()
        with self.mutex:
            st = self.state.setdefault(pid, {"started": None, "node": None, "node_since": None, "steps": {},
                                             "max": {}, "nodes_seen": {}, "done": False})
            if kind == "execution_start":
                st["started"] = now
            elif kind == "executing":
                node = data.get("node")
                if st["node"] is not None and st["node_since"]:
                    st["nodes_seen"][st["node"]] = now - st["node_since"]
                st["node"], st["node_since"] = node, now
                if node is None:
                    st["done"] = True
            elif kind == "progress":
                node = str(data.get("node"))
                st["max"][node] = data.get("max", 0)
                seq = st["steps"].setdefault(node, [])
                if not seq or seq[-1][1] != data.get("value"):
                    seq.append((now, data.get("value")))
            elif kind in ("execution_success", "execution_error", "execution_interrupted"):
                st["done"] = True
                st["finished"] = now

    def snapshot(self, pid):
        with self.mutex:
            st = self.state.get(pid)
            return copy.deepcopy(st) if st else None


MONITOR = Monitor()
REFRESH_LOCK = threading.Lock()
MISSING = {}       # job id -> (first time seen missing, refreshes missing)
FINISHING = set()  # job ids whose finish_worker thread is alive

# Per-step seconds at REF_WORK (1344x768, 124 frames); learned per profile from finished jobs.
REF_WORK = 1344 * 768 * 124
# Defaults are Colab L4 measurements (design/RESEARCH.md): quality 83 s/step at 720p 10 s = 42.8 at REF_WORK.
DEFAULT_STATS = {"pre": 35.0, "post": 25.0, "rewrite": 25.0, "runs": 0, "img_pre": 20.0,
                 "step": {"quality": 42.8, "max": 42.8, "fast_low": 12.6, "fast_high": 33.2, "audio_refine": 40.0,
                          "h3image": 3.0, "ph3": 1.6, "fashn": 0.9}}


def load_stats():
    stats = core.load_json(core.STATS_PATH, {})
    merged = copy.deepcopy(DEFAULT_STATS)
    for k, v in stats.items():
        if k == "step" and isinstance(v, dict):
            merged["step"].update(v)
        else:
            merged[k] = v
    return merged


def work_scale(job):
    w = job.get("width", 1344) * job.get("height", 768) * (float(job.get("seconds", 5)) * core.FPS + 1)
    r = max(0.05, w / REF_WORK)
    return r, r ** 1.25


def plan_steps(job):
    """[(node, steps, stat_key, stage)] in execution order."""
    out = []
    kind = job.get("kind")
    if kind == "workflow":  # a ComfyUI workflow run as is: every sampler counts, generic pace
        return [(node, int(n), "workflow", "sample") for node, n in (job.get("sampler_steps") or {}).items()]
    if kind in ("image", "tryoff") or job.get("mode") == "image":
        eng = job.get("engine", "h3image")
        for node, n in (job.get("sampler_steps") or {}).items():
            out.append((node, int(n), eng, "draw"))
        return out
    profile = job.get("profile", "quality")
    for node, n in (job.get("sampler_steps") or {}).items():
        if node == graphs.AUDIO_REFINE:
            out.append((node, int(n), "audio_refine", "audio_refine"))
        elif profile == "fast":
            low = int(job.get("transition_step") or n // 2)
            out.append((node, low, "fast_low", "low"))
            out.append((node + "#high", int(n) - low, "fast_high", "high"))
        else:
            out.append((node, int(n), profile, "sample"))
    return out


def estimate(job, st, stats):
    """(stage, percent, eta seconds)."""
    image = job.get("mode") in ("image", "workflow")
    lin, att = (1.0, 1.0) if image else work_scale(job)
    plan = plan_steps(job)
    pre = (stats["img_pre"] if image else stats["pre"] * lin)
    post = 3.0 if image else stats["post"] * lin
    step_t = {key: stats["step"].get(key, 5.0) * (1.0 if image else att) for _, _, key, _ in plan}
    full = pre + sum(n * step_t[k] for _, n, k, _ in plan) + post
    if not st or not st.get("started"):
        return "queued", 0, full
    now = time.time()
    elapsed = now - st["started"]
    steps = st.get("steps") or {}
    # measured pace overrides the stats
    for node, n, key, _ in plan:
        seq = steps.get(node.split("#")[0]) or []
        durs = [seq[i][0] - seq[i - 1][0] for i in range(1, len(seq))]
        if durs:
            step_t[key] = sorted(durs)[len(durs) // 2]
    if not any(steps.get(node.split("#")[0]) for node, *_ in plan):
        sampled_nodes = {n.split("#")[0] for n, *_ in plan}
        if any(n in st.get("nodes_seen", {}) for n in sampled_nodes):
            return "decode", 97, max(2.0, post - (now - (st.get("node_since") or now)))
        remain = max(3.0, pre - elapsed) + sum(n * step_t[k] for _, n, k, _ in plan) + post
        return "prepare", max(1, min(30, int(100 * elapsed / (elapsed + remain)))), remain
    lows = {node: n for node, n, *_ in plan if not node.endswith("#high")}
    remain, stage = post, "decode"
    for node, n, key, stg in plan:
        base = node.split("#")[0]
        seq = steps.get(base) or []
        v = seq[-1][1] if seq else 0
        done = min(n, max(0, v - lows.get(base, 0))) if node.endswith("#high") else min(n, v)
        left = n - done
        remain += left * step_t[key]
        if left and stage == "decode":
            stage = stg
    percent = max(1, min(99, int(100 * elapsed / (elapsed + remain))))
    return stage, percent, remain


def learn(job, st):
    """Fold a finished job's pace into stats.json (moving average)."""
    if not st or not st.get("started"):
        return
    image = job.get("mode") == "image"
    lin, att = (1.0, 1.0) if image else work_scale(job)
    sample = {}
    first = None
    for node, n, key, _ in plan_steps(job):
        seq = (st.get("steps") or {}).get(node.split("#")[0]) or []
        if node.endswith("#high"):
            continue
        if len(seq) >= 3:
            durs = [seq[i][0] - seq[i - 1][0] for i in range(1, len(seq))]
            sample[key] = sorted(durs)[len(durs) // 2] / att
            first = seq[0][0] if first is None else min(first, seq[0][0])
    if first is None:
        return
    with core.lock:
        stats = load_stats()
        pre_key = "img_pre" if image else "pre"
        pre = max(0.0, first - st["started"]) / lin
        stats[pre_key] = round(stats[pre_key] * 0.6 + pre * 0.4, 3) if stats.get("runs") else round(pre, 3)
        for k, v in sample.items():
            old = stats["step"].get(k)
            stats["step"][k] = round(old * 0.6 + v * 0.4, 3) if old else round(v, 3)
        stats["runs"] = stats.get("runs", 0) + 1
        core.save_json(core.STATS_PATH, stats)


# ---------------------------------------------------------------- queueing

def queue(cfg, wf):
    return core.queue_prompt(cfg, wf, MONITOR.client_id)


def _common(req, kind, parent):
    return {"id": core.new_id(), "created": time.time(), "status": "queued", "kind": kind, "parent": parent,
            "children": [], "project": req.get("project") or None, "warnings": []}


def generate_video(cfg, req, parent=None, kind="video"):
    """Queue one H3 video job from a UI request (mode ref | frames | text)."""
    profile = req.get("profile") or cfg["video"].get("profile", "quality")
    if profile not in graphs.PROFILES:
        raise UserError("Bilinmeyen video profili")
    DOCTOR.require({"quality": "video_quality", "max": "video_max", "fast": "video_fast"}[profile])
    if not (req.get("prompt") or "").strip() and not req.get("final_prompt"):
        raise UserError("Önce bir açıklama yaz")
    try:
        seconds = float(req.get("seconds", 10))
    except (TypeError, ValueError):
        raise UserError("Süre geçersiz")
    if not 3 <= seconds <= 15:
        raise UserError("Süre 3 ile 15 saniye arasında olmalı")
    audio_quality = req.get("audio_quality") or cfg["video"].get("audio_quality", "standard")
    audio_post = bool(req.get("audio_post", cfg["video"].get("audio_post", False)))
    if audio_post:
        DOCTOR.require("audio_post")
    tagged, chosen, task, src = rewriter.collect(cfg, req, req.get("prompt") or "")
    final_text = req.get("final_prompt") or rewriter.raw_prompt(tagged, task, seconds, chosen, src)
    final_text = rewriter.ensure_soundscape(final_text, task)
    auto_size = None
    if src:
        auto_size = (src.get("width"), src.get("height"))
    elif chosen["image"] and chosen["image"][0].get("width"):  # first frame, or the first referenced picture
        first = chosen["image"][0]
        auto_size = (first.get("width"), first.get("height"))
    width, height = core.video_dims(req.get("aspect", "16:9"), req.get("resolution", "720P"), auto_size)
    job = _common(req, kind, parent)
    if req.get("mode", "ref") == "ref" and not core.MENTION_RE.search(req.get("prompt") or "") and \
            any(not t.get("extend") for t in req.get("tray") or []):
        job["warnings"].append("Referanslar prompt'ta anılmadı (@Görsel1 gibi); bu yüzden kullanılmadı")
    for kind_ in ("image", "video", "audio"):
        for item in chosen[kind_]:
            if not item.get("extend_frame"):
                core.ensure_input(cfg, item)
    extend = None
    if src:
        DOCTOR.require("video_extend")
        if not core.ffmpeg_exe():
            raise UserError("Video uzatma için ffmpeg gerekli")
        ext = cfg["extend"]
        tail_video = f"h3s_tail_{job['id']}.mp4"
        tail_audio = f"h3s_tail_{job['id']}.flac"
        inp = core.input_dir(cfg)
        audio.conform_video(core.media_path(src), inp / tail_video, width, height, tail=ext["tail_seconds"])
        lossless = audio.lossless_source(src, core.OUTPUTS, job["id"])
        audio.audio_tail(lossless, ext["tail_seconds"], inp / tail_audio)
        extend = {"video": tail_video, "audio": tail_audio, "context_length": str(ext["context_length"]),
                  "audio_context_length": int(ext["audio_context_length"])}
    refs = {"images": [i["comfy_name"] for i in chosen["image"]],
            "videos": [{"name": i["comfy_name"], "audio": bool(i.get("has_audio") and i.get("use_audio", True))}
                       for i in chosen["video"]],
            "audios": [i["comfy_name"] for i in chosen["audio"]]}
    frames = None
    if task in ("I2VA", "FL2VA", "L2VA"):
        frames = [i["comfy_name"] for i in chosen["image"]]
    wf, meta = graphs.build_video(
        DOCTOR.env(), profile=profile, task=task, prompt=final_text, width=width, height=height, seconds=seconds,
        seed=req.get("seed"), refs=refs, frames=frames, extend=extend, audio_quality=audio_quality,
        audio_post=audio_post, intensity=req.get("intensity", "off"), fast=bool(req.get("fast", True)),
        lora_strengths=cfg.get("lora_strengths"), intensity_multipliers=cfg.get("intensity_multipliers"),
        prefix=f"{graphs.PREFIX}/{job['id']}")
    if audio_quality == "high" and profile == "quality":
        job["warnings"].append("Kalite profilinde adım sayısı sabit (Pika 6 adım); Yüksek ses kalitesi yalnız Maksimum ve Hızlı profilde etkili")
    prompt_id = queue(cfg, wf)
    sampler_steps = {s: meta["steps"] for s in meta["samplers"] if s != graphs.AUDIO_REFINE}
    if meta["refine_steps"]:
        sampler_steps[graphs.AUDIO_REFINE] = meta["refine_steps"]
    job.update({
        "prompt_id": prompt_id, "mode": req.get("mode", "ref"), "task": task, "task_label": TASK_LABELS[task],
        "prompt": req.get("prompt", ""), "final_prompt": final_text, "seed": meta["seed"],
        "aspect": req.get("aspect", "16:9"), "resolution": req.get("resolution", "720P"), "width": width,
        "height": height, "seconds": seconds, "intensity": req.get("intensity", "off"), "skill": req.get("skill") or "",
        "tray": req.get("tray", []), "first_id": req.get("first_id"), "last_id": req.get("last_id"),
        "fast": bool(req.get("fast", True)), "profile": profile, "audio_quality": audio_quality,
        "audio_post": audio_post, "steps": meta["steps"], "transition_step": meta["transition_step"],
        "sampler_steps": sampler_steps, "length": meta["length"]})
    if src:
        job["extend"] = {"source_id": src["id"], "source_name": src["name"], "tail": extend["video"],
                         "tail_audio": extend["audio"], "has_audio": src.get("has_audio", False)}
    core.add_job(job)
    core.attach_to_project(job["project"], job=job["id"])
    return job


def image_engine(cfg, req):
    engine = req.get("engine") or cfg["image"].get("engine", "auto")
    if engine in (None, "", "auto"):
        engine = DOCTOR.default_image_engine()
    if engine not in ("h3image", "ph3"):
        raise UserError("Bilinmeyen görsel motoru")
    return engine


def queue_image_job(cfg, *, engine, prompt, final_prompt, refs, width, height, seed=None, fidelity=False,
                    i2i=None, req=None, parent=None, kind="image", task=None, extra=None):
    """Queue a picture graph; refs are library items (or dicts with comfy_name)."""
    req = req or {}
    DOCTOR.require(engine)
    if fidelity and not DOCTOR.feature("h3image_fidelity")["ok"]:
        fidelity = False
    job = _common(req, kind, parent)
    for item in refs:
        if item.get("id") and item.get("file"):
            core.ensure_input(cfg, item)
    names = [i.get("input_name") or i["comfy_name"] for i in refs]
    wf, meta = graphs.build_image(DOCTOR.env(), engine, prompt=final_prompt, width=width, height=height, refs=names,
                                  seed=seed, fidelity=fidelity, i2i=i2i,
                                  steps=int(cfg["image"].get("steps_h3image", 6)),
                                  prefix=f"{graphs.PREFIX}/{job['id']}")
    prompt_id = queue(cfg, wf)
    task = task or ("I2I" if i2i else "Edit" if refs else "T2I")
    job.update({"prompt_id": prompt_id, "mode": "image", "task": task, "task_label": TASK_LABELS.get(task, task),
                "prompt": prompt, "final_prompt": final_prompt, "seed": meta["seed"], "width": width, "height": height,
                "aspect": req.get("aspect", "auto"), "image_size": req.get("image_size", "2K"),
                "tray": req.get("tray", []), "refs": names, "engine": engine, "fidelity": bool(fidelity),
                "steps": meta["steps"], "sampler_steps": {graphs.IMAGE_SAMPLER: meta["steps"]}})
    job.update(extra or {})
    core.add_job(job)
    core.attach_to_project(job["project"], job=job["id"])
    return job


def generate_image(cfg, req, parent=None):
    if not (req.get("prompt") or "").strip():
        raise UserError("Önce bir açıklama yaz")
    engine = image_engine(cfg, req)
    tagged, refs = rewriter.image_refs(req, req["prompt"], engine)
    final_text = req.get("final_prompt") or tagged
    max_px = core.H3IMAGE_MAX_PIXELS if engine == "h3image" else None
    w, h = core.image_dims(req.get("aspect", "auto"), req.get("image_size", "2K"), refs, max_px)
    i2i = None
    if req.get("i2i") and refs and engine == "h3image":
        i2i = {"image": refs[0]["comfy_name"], "denoise": float(req.get("strength", 0.6))}
    return queue_image_job(cfg, engine=engine, prompt=req["prompt"], final_prompt=final_text, refs=refs, width=w,
                           height=h, seed=req.get("seed"), fidelity=bool(req.get("fidelity")), i2i=i2i, req=req,
                           parent=parent)


def queue_fashn_job(cfg, *, person, garments, seed=None, req=None, parent=None):
    DOCTOR.require("fashn")
    job = _common(req or {}, "image", parent)
    wf, meta = graphs.build_fashn(DOCTOR.env(), person=person, garments=garments, seed=seed,
                                  prefix=f"{graphs.PREFIX}/{job['id']}")
    prompt_id = queue(cfg, wf)
    job.update({"prompt_id": prompt_id, "mode": "image", "task": "Tryon", "task_label": TASK_LABELS["Tryon"],
                "prompt": "FASHN VTON", "final_prompt": "", "seed": meta["seed"], "engine": "fashn",
                "refs": [person] + [g["image"] for g in garments], "steps": meta["steps"],
                "sampler_steps": {s: 30 for s in meta["samplers"]}, "width": 0, "height": 0})
    core.add_job(job)
    return job


def queue_workflow(cfg, wf, *, job_id, name, prompt="", req=None, extra=None):
    """Queue a ComfyUI API graph as it is (studio/comfy_workflows.py applies the overrides first)."""
    job = _common(req or {}, "workflow", None)
    job["id"] = job_id
    steps = {nid: n["inputs"]["steps"] for nid, n in wf.items()
             if isinstance(n.get("inputs", {}).get("steps"), int) and not isinstance(n["inputs"]["steps"], bool)}
    prompt_id = queue(cfg, wf)
    job.update({"prompt_id": prompt_id, "mode": "workflow", "task": "Workflow", "task_label": TASK_LABELS["Workflow"],
                "workflow": name, "prompt": prompt, "final_prompt": "", "seed": None, "width": 0, "height": 0,
                "sampler_steps": steps})
    job.update(extra or {})
    core.add_job(job)
    core.attach_to_project(job["project"], job=job["id"])
    return job


# ---------------------------------------------------------------- results

def saved_file(entry, node, exts, keys=("images", "gifs", "videos", "video", "audio")):
    outputs = entry.get("outputs", {})
    ordered = ([outputs[node]] if node in outputs else []) + list(outputs.values())
    for node_out in ordered:
        for key in keys:
            for f in node_out.get(key, []) or []:
                if (isinstance(f, dict) and f.get("type", "output") == "output"
                        and str(f.get("filename", "")).lower().endswith(exts)):
                    return f
    return None


def saved_video(entry):
    return saved_file(entry, graphs.VIDEO_SAVE, (".mp4", ".webm", ".mkv", ".mov"))


def saved_audio(entry):
    return saved_file(entry, graphs.AUDIO_SAVE, (".flac", ".wav"), keys=("audio", "audios", "images"))


def saved_image(entry):
    return saved_file(entry, graphs.IMAGE_SAVE, (".png", ".jpg", ".jpeg", ".webp"), keys=("images",))


def saved_files(entry):
    """Every output file of a history entry (images, videos, audio), in node order, without duplicates."""
    out, seen = [], set()
    for node_out in (entry.get("outputs") or {}).values():
        for key in ("images", "gifs", "videos", "video", "audio", "audios"):
            for f in node_out.get(key, []) or []:
                if isinstance(f, dict) and f.get("filename") and f.get("type", "output") == "output":
                    k = (f.get("subfolder", ""), f["filename"])
                    if k not in seen:
                        seen.add(k)
                        out.append({"filename": f["filename"], "subfolder": f.get("subfolder", ""), "type": "output"})
    return out


def outputs_of(job):
    out = []
    for f in job.get("files") or []:  # workflow jobs: whatever the graph saved
        kind = core.kind_of(f["filename"]) or "file"
        out.append({"kind": kind, "url": core.view_url(f), "name": f["filename"]})
    if job.get("full_video"):
        out.append({"kind": "video", "url": "/outputs/" + job["full_video"], "name": job["full_video"]})
    elif job.get("video"):
        out.append({"kind": "video", "url": core.view_url(job["video"]), "name": job["video"]["filename"]})
    if job.get("audio_file"):
        out.append({"kind": "audio", "url": "/outputs/" + job["audio_file"], "name": job["audio_file"],
                    "lossless": True})
    if job.get("image"):
        out.append({"kind": "image", "url": core.view_url(job["image"]), "name": job["image"]["filename"]})
    return out


def finish_video(cfg, job):
    """Download the ComfyUI files, keep the FLAC, mux once (or join onto the extension source)."""
    core.OUTPUTS.mkdir(parents=True, exist_ok=True)
    jid = job["id"]
    update = {"status": "done", "finished": time.time()}
    warnings = list(job.get("warnings") or [])
    part = core.OUTPUTS / f"{jid}_part.mp4"
    core.comfy_download(cfg, job["video"], part)
    flac = None
    if job.get("audio"):
        flac = core.OUTPUTS / f"{jid}.flac"
        core.comfy_download(cfg, job["audio"], flac)
        update["audio_file"] = flac.name
    final = core.OUTPUTS / f"{jid}.mp4"
    bitrate = cfg["audio"].get("aac_bitrate", "256k")
    try:
        if job.get("extend"):
            src = core.asset(job["extend"]["source_id"])
            full_src = core.OUTPUTS / f"{jid}_src.mp4"
            audio.conform_video(core.media_path(src), full_src, job["width"], job["height"])
            src_audio = audio.lossless_source(src, core.OUTPUTS, jid)
            new_audio = flac or audio.extract_audio(part, core.OUTPUTS / f"{jid}_new.flac")
            full_flac = core.OUTPUTS / f"{jid}_full.flac"
            audio.join_av([(full_src, src_audio), (part, new_audio)], final, full_flac, job["width"],
                          job["height"], bitrate=bitrate)
            update["audio_file"] = full_flac.name
            update["part_audio"] = flac.name if flac else None
            full_src.unlink(missing_ok=True)
            for name in (job["extend"].get("tail"), job["extend"].get("tail_audio")):
                if name:
                    (Path(cfg["comfy_input_dir"]) / name).unlink(missing_ok=True)
        elif flac:
            audio.mux(part, flac, final, bitrate, lufs=cfg["audio"].get("loudness_lufs", -14.0))
        else:
            shutil.copyfile(part, final)
            warnings.append("Kayıpsız ses dosyası bulunamadı; ComfyUI'nin videosu kullanıldı")
        part.unlink(missing_ok=True)
    except audio.FFmpegError as e:
        if job.get("extend"):
            update["join_error"] = f"Uzatma birleştirilemedi: {e}"
        warnings.append(f"Ses birleştirilemedi, ComfyUI videosu kullanıldı: {e}")
        part.replace(final)
    update["full_video"] = final.name
    update["warnings"] = warnings
    return update


def finish_worker(cfg, job):
    jid = job["id"]
    try:
        try:
            update = finish_video(cfg, job)
        except Exception as e:
            update = {"status": "error", "error": f"Sonuç kaydedilemedi: {e}"}
        job = core.update_job(jid, **update)
        if job:
            core.update_job(jid, outputs=outputs_of(job))
    finally:
        FINISHING.discard(jid)


def start_finish(cfg, job):
    """Run finish_worker for a job already saved as "joining" (once per job at a time)."""
    if job["id"] in FINISHING:
        return
    FINISHING.add(job["id"])
    threading.Thread(target=finish_worker, args=(cfg, job), daemon=True).start()


def resume_joining(cfg):
    """After a server restart: finish "joining" jobs again from ComfyUI's saved files (an error if they are gone)."""
    with REFRESH_LOCK:
        for job in core.load_jobs():
            if job["status"] == "joining" and job.get("video"):
                start_finish(cfg, job)
            elif job["status"] == "joining":
                core.update_job(job["id"], status="error", error="Sonuç kaydedilemedi: ComfyUI dosyası bulunamadı",
                                finished=time.time())


def refresh_jobs(cfg):
    with REFRESH_LOCK:
        return _refresh_jobs(cfg)


def _refresh_jobs(cfg):
    jobs = core.load_jobs()
    pending = [j for j in jobs if j["status"] in ("queued", "running") and j.get("prompt_id")]
    changed = {}
    to_finish = []
    if pending:
        try:
            q = core.comfy(cfg, "/queue", timeout=10)
        except Exception:
            q = None
        if q is not None:
            running = {item[1] for item in q.get("queue_running", [])}
            waiting = {item[1] for item in q.get("queue_pending", [])}
            now = time.time()
            for job in pending:
                try:
                    entry = core.history_entry(cfg, job["prompt_id"])
                    known = True
                except Exception:
                    entry, known = None, False
                upd = {}
                if entry or not known or job["prompt_id"] in running or job["prompt_id"] in waiting:
                    MISSING.pop(job["id"], None)
                else:
                    first, seen = MISSING.get(job["id"], (now, 0))
                    MISSING[job["id"]] = (first, seen + 1)
                    if seen + 1 >= 2 and now - first >= MISSING_GRACE:
                        MISSING.pop(job["id"], None)
                        upd = {"status": "error", "error": MISSING_ERROR, "finished": now}
                if entry:
                    st = MONITOR.snapshot(job["prompt_id"])
                    if entry.get("status", {}).get("status_str") == "error":
                        upd = {"status": "error", "error": core.execution_error(entry), "finished": time.time()}
                    elif job.get("kind") == "workflow":
                        files = saved_files(entry)
                        upd = {"files": files, "finished": time.time(), "status": "done"}
                        if not files:
                            upd["warnings"] = list(job.get("warnings") or []) + ["İş akışı bir dosya kaydetmedi"]
                    elif job.get("mode") == "image":
                        learn(job, st)
                        img = saved_image(entry)
                        upd = {"image": img, "finished": time.time(), "status": "done" if img else "error"}
                        if not img:
                            upd["error"] = "ComfyUI görsel kaydetmedi"
                    else:
                        learn(job, st)
                        vid = saved_video(entry)
                        if not vid:
                            upd = {"status": "error", "error": "ComfyUI video kaydetmedi", "finished": time.time()}
                        else:
                            upd = {"video": vid, "audio": saved_audio(entry), "status": "joining"}
                            to_finish.append(dict(job, **upd))
                elif not upd and job["prompt_id"] in running and job["status"] != "running":
                    upd = {"status": "running"}
                if upd:
                    changed[job["id"]] = upd
    if changed:
        with core.lock:
            stored = core.load_jobs()
            for j in stored:
                if j["id"] in changed:
                    j.update(changed[j["id"]])
                    if j["status"] in ("done", "error"):
                        j["outputs"] = outputs_of(j)
            core.save_json(core.JOBS_PATH, stored)
            jobs = stored
    for job in to_finish:  # only now: "joining" is saved, so the finished result is never overwritten by it
        start_finish(cfg, job)
    stats = load_stats()
    by_id = {j["id"]: j for j in jobs}
    for job in jobs:
        decorate(job, stats, by_id)
    return jobs


def decorate(job, stats, by_id):
    """Add the live progress fields: progress {stage, stage_label, percent, eta, live}, stage, eta."""
    status = job["status"]
    if status in ("queued", "running") and job.get("prompt_id"):
        stage, percent, eta = estimate(job, MONITOR.snapshot(job["prompt_id"]), stats)
    elif status == "joining":
        stage, percent, eta = ("join" if job.get("extend") else "mux"), 99, 8
    elif status in ("queued", "running"):  # parent job: children carry the work
        kids = [by_id[c] for c in job.get("children", []) if c in by_id]
        active = next((k for k in kids if k["status"] in PENDING), None)
        if active:
            if active.get("prompt_id"):
                stage, percent, eta = estimate(active, MONITOR.snapshot(active["prompt_id"]), stats)
            else:
                stage, percent, eta = "children", 50, None
        else:
            stage, percent, eta = job.get("stage_code") or "prepare", 5, None
        total = max(1, job.get("planned_children", len(kids)) or 1)
        done = sum(1 for k in kids if k["status"] == "done")
        percent = int(min(99, 100 * (done + percent / 100) / total))
    else:
        job.pop("progress", None)
        job["stage"] = STAGE_LABELS["done" if status == "done" else "error"] if status in ("done", "error") else status
        job["eta"] = None
        return job
    label = job.get("stage_text") if job.get("kind") == "tryon" and job.get("stage_text") else STAGE_LABELS.get(stage, stage)
    job["progress"] = {"stage": stage, "stage_label": label, "percent": percent,
                       "eta": round(eta) if eta is not None else None, "live": MONITOR.connected}
    job["stage"], job["eta"] = label, job["progress"]["eta"]
    return job


def wait_job(cfg, job_id, cancel=None, poll=None):
    while True:
        if cancel and cancel():
            raise RuntimeError("Durduruldu")
        job = next((j for j in refresh_jobs(cfg) if j["id"] == job_id), None)
        if job is None:
            raise RuntimeError("İş bulunamadı (silinmiş olabilir)")
        if job["status"] == "error":
            raise RuntimeError(job.get("error") or "Üretim başarısız")
        if job["status"] == "done":
            return job
        time.sleep(poll or POLL_SECONDS)


def _comfy_post(cfg, path, payload):
    """POST to ComfyUI ignoring the reply body (/queue delete and /interrupt answer with an empty body)."""
    req = urllib.request.Request(cfg["comfy_url"].rstrip("/") + path, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        r.read()


def cancel_job(cfg, job_id):
    """Cancel a queued / running job and its unfinished children: drop the prompt from ComfyUI's queue, interrupt it
    when it is the one running, and mark the job "error" with CANCELLED_ERROR (cancelled: true)."""
    with REFRESH_LOCK:
        job = core.get_job(job_id)
        if not job:
            raise UserError("İş bulunamadı")
        if job["status"] in ("done", "error"):
            return job
        if job["status"] == "joining":
            raise UserError("İş bitmek üzere (ses birleştiriliyor); artık iptal edilemez")
        targets = [job] + [c for c in (core.get_job(cid) for cid in job.get("children", []))
                           if c and c["status"] in ("queued", "running")]
        try:
            q = core.comfy(cfg, "/queue", timeout=10)
            running = {item[1] for item in q.get("queue_running", [])}
        except Exception:
            running = set()
        now = time.time()
        for j in targets:
            pid = j.get("prompt_id")
            if pid:
                try:
                    _comfy_post(cfg, "/queue", {"delete": [pid]})
                except Exception:
                    pass
                if pid in running:
                    try:
                        _comfy_post(cfg, "/interrupt", {"prompt_id": pid})
                    except Exception:
                        pass
            core.update_job(j["id"], status="error", error=CANCELLED_ERROR, cancelled=True, finished=now)
        return core.get_job(job_id)


def delete_job(job_id):
    with core.lock:
        jobs = core.load_jobs()
        drop = {job_id}
        drop.update(next((j.get("children", []) for j in jobs if j["id"] == job_id), []))
        core.save_json(core.JOBS_PATH, [j for j in jobs if j["id"] not in drop])


def add_output_to_library(cfg, job_id, folder=None):
    job = core.get_job(job_id)
    if not job or job.get("status") != "done":
        raise UserError("Bu iş henüz tamamlanmadı")
    known = next((i for i in core.library_index() if i.get("from_job") == job_id), None)
    if known:
        if folder and known.get("folder") != folder:
            core.move_assets([known["id"]], folder)
        return known
    if job.get("kind") == "tryon":
        last = job.get("result_job")
        if not last:
            raise UserError("Giydirme sonucu bulunamadı")
        return add_output_to_library(cfg, last, folder)
    if job.get("image"):
        tmp = core.OUTPUTS / f"_lib_{job_id}.png"
        core.comfy_download(cfg, job["image"], tmp)
        body = tmp.read_bytes()
        tmp.unlink(missing_ok=True)
        return core.add_asset(cfg, job["image"]["filename"], body, folder, extra={"from_job": job_id})
    if job.get("full_video") and (core.OUTPUTS / job["full_video"]).is_file():
        path = core.OUTPUTS / job["full_video"]
        flac = core.OUTPUTS / job["audio_file"] if job.get("audio_file") else None
        return core.add_asset(cfg, f"h3studio_{job_id}.mp4", path.read_bytes(), folder,
                              extra={"from_job": job_id}, sidecars={"audio_lossless": flac})
    if job.get("video"):
        tmp = core.OUTPUTS / f"_lib_{job_id}.mp4"
        core.comfy_download(cfg, job["video"], tmp)
        body = tmp.read_bytes()
        tmp.unlink(missing_ok=True)
        return core.add_asset(cfg, job["video"]["filename"], body, folder, extra={"from_job": job_id})
    raise UserError("Bu işin kaydedilecek bir çıktısı yok")
