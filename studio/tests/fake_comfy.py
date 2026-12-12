"""A fake ComfyUI (plus fake Gemini / OpenAI endpoints) for tests: no GPU, no models.

OBJECT_INFO lists every node class H3 Studio emits with its input names and output types, taken from the node
sources (see studio/graphs.py header). /prompt validates the graph against it like ComfyUI would (unknown class,
unknown input, dangling link, missing required input) and "runs" it instantly: save nodes report files that
/view serves (real PNG / MP4 / FLAC when ffmpeg is available).
"""
import io
import json
import re
import shutil
import subprocess
import tempfile
import threading
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image


def spec(required=(), optional=(), outputs=("*",), prefixes=()):
    return {"required": list(required), "optional": list(optional), "outputs": list(outputs),
            "prefixes": list(prefixes)}


SAMPLING = ("sampling_mode.",)
NODES = {
    # core loaders / sampling
    "UNETLoader": spec(["unet_name", "weight_dtype"], outputs=["MODEL"]),
    "CLIPLoader": spec(["clip_name", "type"], ["device"], outputs=["CLIP"]),
    "VAELoader": spec(["vae_name"], outputs=["VAE"]),
    "LoraLoaderModelOnly": spec(["model", "lora_name", "strength_model"], outputs=["MODEL"]),
    "LoraLoaderBypassModelOnly": spec(["model", "lora_name", "strength_model"], outputs=["MODEL"]),
    "BasicGuider": spec(["model", "conditioning"], outputs=["GUIDER"]),
    "RandomNoise": spec(["noise_seed"], outputs=["NOISE"]),
    "KSamplerSelect": spec(["sampler_name"], outputs=["SAMPLER"]),
    "ManualSigmas": spec(["sigmas"], outputs=["SIGMAS"]),
    "BasicScheduler": spec(["model", "scheduler", "steps", "denoise"], outputs=["SIGMAS"]),
    "SamplerCustomAdvanced": spec(["noise", "guider", "sampler", "sigmas", "latent_image"], outputs=["LATENT", "LATENT"]),
    "KSampler": spec(["model", "seed", "steps", "cfg", "sampler_name", "scheduler", "positive", "negative",
                      "latent_image", "denoise"], outputs=["LATENT"]),
    "ConditioningZeroOut": spec(["conditioning"], outputs=["CONDITIONING"]),
    "VAEDecode": spec(["samples", "vae"], outputs=["IMAGE"]),
    "VAEEncode": spec(["pixels", "vae"], outputs=["LATENT"]),
    "VAEDecodeAudio": spec(["samples", "vae"], outputs=["AUDIO"]),
    "LoadImage": spec(["image"], outputs=["IMAGE", "MASK"]),
    "LoadVideo": spec(["file"], outputs=["VIDEO"]),
    "LoadAudio": spec(["audio"], outputs=["AUDIO"]),
    "GetVideoComponents": spec(["video"], outputs=["IMAGE", "AUDIO", "FLOAT", "INT", "STRING"]),
    "CreateVideo": spec(["images", "fps"], ["audio", "bit_depth", "color_space", "chroma_subsampling", "codec"],
                        outputs=["VIDEO"]),
    "SaveVideo": spec(["video", "filename_prefix", "format"], prefixes=["format."], outputs=["VIDEO"]),
    "SaveImage": spec(["images", "filename_prefix"], outputs=[]),
    "SaveAudio": spec(["audio", "filename_prefix"], outputs=["AUDIO"]),
    "SaveAudioAdvanced": spec(["audio", "filename_prefix", "format"], prefixes=["format."], outputs=["AUDIO"]),
    "ImageScale": spec(["image", "upscale_method", "width", "height", "crop"], outputs=["IMAGE"]),
    "ImageBatch": spec(["image1", "image2"], outputs=["IMAGE"]),
    "PreviewAny": spec(["source"], outputs=["STRING"]),
    "PrimitiveFloat": spec(["value"], outputs=["FLOAT"]),
    "ComfyMathExpression": spec(["expression"], prefixes=["values."], outputs=["FLOAT", "INT", "BOOLEAN"]),
    "TextGenerate": spec(["clip", "prompt", "max_length", "sampling_mode"],
                         ["image", "video", "audio", "thinking", "use_default_template", "mtp", "system_prompt",
                          "model_state"], prefixes=SAMPLING, outputs=["STRING", "STRING", "*"]),
    "TextGenerateV2": spec(["clip", "prompt", "max_length", "sampling_mode"],
                           ["thinking", "use_default_template", "mtp", "system_prompt", "model_state"],
                           prefixes=SAMPLING + ("images.", "videos.", "audios."), outputs=["STRING", "STRING", "*"]),
    # MiniMax H3 (comfy_extras/nodes_minimax_h3.py)
    "MiniMaxH3ReferenceToVideo": spec(["clip", "prompt", "width", "height", "length", "ref_image_size"],
                                      ["vae", "audio_vae"],
                                      prefixes=["ref_images.ref_image_", "ref_videos.ref_video_",
                                                "ref_video_audios.ref_video_audio_", "ref_audios.ref_audio_"],
                                      outputs=["CONDITIONING", "LATENT"]),
    "MiniMaxH3ImageToVideo": spec(["clip", "vae", "prompt", "width", "height", "length"], ["first_frame", "last_frame"],
                                  outputs=["CONDITIONING", "LATENT"]),
    "MiniMaxH3SigmaShift": spec(["model", "shift_video", "shift_audio"], outputs=["MODEL"]),
    "MiniMaxH3ImageConditioning": spec(["clip", "prompt", "width", "height"], ["vae"], prefixes=["images.image_"],
                                       outputs=["CONDITIONING", "LATENT"]),
    "PH3ImageConditioning": spec(["clip", "prompt", "width", "height"], ["vae"], prefixes=["images.image_"],
                                 outputs=["CONDITIONING", "LATENT"]),
    # fast profile (Toybox graph)
    "ModelAttentionBackend": spec(["model", "attention"], outputs=["MODEL"]),
    "BlockSparseAttention": spec(["model", "selection", "start_percent", "end_percent", "dense_blocks", "min_tokens",
                                  "extra_tokens", "sink_conditioning", "verbose"], prefixes=["selection."],
                                 outputs=["MODEL"]),
    "SelfLiftH3Sampler": spec(["model", "positive", "negative", "vae", "latent_image", "sampler", "sigmas", "seed",
                               "cfg", "transition_step", "lowres_scale", "rho", "w_min", "w_max", "upscaler_model"],
                              ["model_hires", "highres_tiling", "upscaler_unload"], outputs=["LATENT"]),
    "MiniMaxH3SemanticBridgeConfigT8": spec(["model_name", "enabled", "alpha", "magnitude_match", "token_scope",
                                             "device", "chunk_tokens"], outputs=["T8_SEMANTIC_BRIDGE", "STRING"]),
    "MiniMaxH3SemanticBridgeApplyT8": spec(["conditioning", "semantic_bridge"], outputs=["CONDITIONING", "STRING"]),
    # H3 Motion Context
    "MiniMaxH3MotionContext": spec(["conditioning", "vae", "latent", "context_length", "audio_context_length", "hold",
                                    "geiru_drop", "sound_release"],
                                   ["context_frames", "context_latent", "audio_vae", "context_audio"],
                                   outputs=["CONDITIONING", "INT", "LATENT", "INT"]),
    "MiniMaxH3MotionContextTrim": spec(["images", "trim_frames"], ["audio", "fps", "level_first_frame", "match_tail",
                                                                   "geiru_drop", "last_clip"],
                                      outputs=["IMAGE", "AUDIO"]),
    # FASHN VTON
    "FashnVtonLoader": spec(["model"], outputs=["FASHN_VTON_PIPELINE"]),
    "FashnVtonInference": spec(["pipeline", "person_image", "garment_image", "garment_photo_type", "category",
                                "skip_cfg_last_n_steps", "segmentation_free", "steps", "cfg", "seed",
                                "keep_model_loaded", "pose_source", "parser_backend"],
                               ["person_pose_keypoints", "garment_pose_keypoints", "person_segmentation_image",
                                "garment_segmentation_image"], outputs=["IMAGE"]),
    # audio post
    "EgregoraAudioUpscaler": spec(["audio", "lowpass_input", "output_sr"], outputs=["AUDIO"]),
    "Egregora_DeepFilterNet_Denoise": spec(["audio", "dfn_model", "device", "use_postfilter", "limit_ceiling",
                                            "stereo_mode", "frame_ms", "strength", "mix_curve", "adaptive_vad_source",
                                            "adaptive_mode", "adaptive_amount", "vad_threshold", "vad_smooth_ms",
                                            "post_gain_db", "ceiling"], outputs=["AUDIO"]),
    "H3AudioRefineSampler": spec(["model", "positive", "negative", "latent", "seed", "steps", "cfg", "sampler_name",
                                  "scheduler", "audio_denoise"], ["video_denoise"], outputs=["LATENT"]),
}


def object_info(classes=None):
    out = {}
    for name, s in NODES.items():
        if classes is not None and name not in classes:
            continue
        out[name] = {"input": {"required": {k: ["*", {}] for k in s["required"]},
                               "optional": {k: ["*", {}] for k in s["optional"]}},
                     "output": s["outputs"], "output_name": s["outputs"], "name": name}
    if "CLIPLoader" in out:
        out["CLIPLoader"]["input"]["required"]["clip_name"] = [
            ["minimax_h3_rewriter_ref2va_qwen3.5_9b_w4a8.safetensors", "qwen3vl_32b_minimax_h3_int8_convrot.safetensors"]]
    return out


def validate(graph, nodes=None):
    """ComfyUI-like checks; returns a list of problems (empty = valid)."""
    nodes = NODES if nodes is None else nodes
    problems = []
    for nid, node in graph.items():
        cls = node.get("class_type")
        if cls not in nodes:
            problems.append(f"{nid}: unknown class {cls}")
            continue
        s = nodes[cls]
        allowed = set(s["required"]) | set(s["optional"])
        for key, val in node["inputs"].items():
            if key not in allowed and not any(key.startswith(p) for p in s["prefixes"]):
                problems.append(f"{nid} ({cls}): unknown input {key}")
            if isinstance(val, list) and len(val) == 2 and isinstance(val[0], str):
                src = graph.get(val[0])
                if src is None:
                    problems.append(f"{nid} ({cls}).{key}: link to missing node {val[0]}")
                else:
                    outs = nodes.get(src["class_type"], {}).get("outputs")
                    if outs is not None and (not isinstance(val[1], int) or val[1] >= len(outs)):
                        problems.append(f"{nid} ({cls}).{key}: link to missing output {val}")
        for key in s["required"]:
            if key not in node["inputs"]:
                problems.append(f"{nid} ({cls}): missing required input {key}")
    return problems


# ------------------------------------------------------------------------------------------ media

def make_media(dirpath):
    d = Path(dirpath)
    d.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 48), (120, 80, 200)).save(d / "img.png")
    ff = shutil.which("ffmpeg")
    if ff:
        subprocess.run([ff, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=128x72:rate=24",
                        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=32000", "-t", "1.5", "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(d / "vid.mp4")], check=True)
        subprocess.run([ff, "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        "sine=frequency=330:sample_rate=32000", "-t", "1.5", "-ac", "2", "-c:a", "flac",
                        str(d / "aud.flac")], check=True)
    else:
        (d / "vid.mp4").write_bytes(b"\x00" * 64)
        (d / "aud.flac").write_bytes(b"fLaC" + b"\x00" * 60)
    return d


# ------------------------------------------------------------------------------------------ server

class FakeComfy:
    def __init__(self):
        self.media = make_media(tempfile.mkdtemp(prefix="fakecomfy_"))
        self.nodes = dict(NODES)
        self.models = {}          # folder -> [files]
        self.prompts = {}         # prompt_id -> graph
        self.history = {}
        self.queued = []          # graphs in order
        self.textgen_reply = lambda graph: "A refined prompt."
        self.chat_reply = lambda payload: "OK"
        self.chat_calls = []
        self.fail_next = None     # an error message for the next /prompt
        self.down = False
        self.hold = False         # True: /prompt keeps prompts pending (in /queue, no history) until released
        self.held = {}            # prompt_id -> graph, pending
        self.interrupts = []      # /interrupt bodies
        self.httpd = None

    def install(self, roles=None):
        """Mark model files installed (all roles of graphs.MODELS by default)."""
        import graphs
        for role, s in graphs.MODELS.items():
            if roles is None or role in roles:
                self.models.setdefault(s["folder"], []).append(s["candidates"][0]["file"])

    @property
    def url(self):
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def start(self):
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, data, code=200):
                body = json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if fake.down:
                    self.send_response(503)
                    self.end_headers()
                    return
                u = urllib.parse.urlparse(self.path)
                if u.path == "/object_info":
                    return self._json(object_info(set(fake.nodes)))
                if u.path.startswith("/object_info/"):
                    name = u.path.rsplit("/", 1)[1]
                    return self._json({name: object_info({name}).get(name, {})})
                if u.path.startswith("/models/"):
                    folder = urllib.parse.unquote(u.path[len("/models/"):])
                    if folder not in fake.models and folder not in ("diffusion_models", "loras", "vae", "text_encoders",
                                                                     "latent_upscale_models", "semantic_bridge"):
                        return self._json({"error": "not found"}, 404)
                    return self._json(fake.models.get(folder, []))
                if u.path.startswith("/history/"):
                    pid = u.path.rsplit("/", 1)[1]
                    return self._json({pid: fake.history[pid]} if pid in fake.history else {})
                if u.path == "/queue":
                    return self._json({"queue_running": [],
                                       "queue_pending": [[n, pid, g, {}, []] for n, (pid, g) in
                                                         enumerate(list(fake.held.items()))]})
                if u.path == "/view":
                    q = dict(urllib.parse.parse_qsl(u.query))
                    name = q.get("filename", "")
                    src = fake.media / ("vid.mp4" if name.endswith(".mp4") else
                                        "aud.flac" if name.endswith(".flac") else "img.png")
                    data = src.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                self._json({"error": "nf"}, 404)

            def do_POST(self):
                if fake.down:
                    self.send_response(503)
                    self.end_headers()
                    return
                n = int(self.headers.get("Content-Length", 0) or 0)
                payload = json.loads(self.rfile.read(n) or b"{}")
                u = urllib.parse.urlparse(self.path)
                if u.path == "/prompt":
                    graph = payload["prompt"]
                    problems = validate(graph, fake.nodes)
                    if problems or fake.fail_next:
                        msg = fake.fail_next or "; ".join(problems)
                        fake.fail_next = None
                        return self._json({"error": {"message": msg}, "node_errors": problems}, 400)
                    pid = uuid.uuid4().hex
                    fake.prompts[pid] = graph
                    fake.queued.append(graph)
                    if fake.hold:
                        fake.held[pid] = graph
                    else:
                        fake.history[pid] = fake.run(graph, pid)
                    return self._json({"prompt_id": pid, "number": len(fake.queued)})
                if u.path == "/queue":
                    for pid in payload.get("delete", []):
                        fake.held.pop(pid, None)
                    self.send_response(200)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if u.path == "/interrupt":
                    fake.interrupts.append(payload)
                    self.send_response(200)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if u.path == "/free":
                    return self._json({})
                if u.path.endswith("/chat/completions"):
                    fake.chat_calls.append(("openai", payload))
                    return self._json({"choices": [{"message": {"content": fake.chat_reply(payload)}}]})
                if ":generateContent" in u.path:
                    fake.chat_calls.append(("gemini", payload))
                    return self._json({"candidates": [{"content": {"parts": [{"text": fake.chat_reply(payload)}]}}]})
                self._json({"error": "nf"}, 404)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def run(self, graph, pid):
        outputs = {}
        for nid, node in graph.items():
            cls = node["class_type"]
            prefix = str(node["inputs"].get("filename_prefix", "out")).replace("/", "_")
            if cls == "SaveVideo":
                outputs[nid] = {"images": [{"filename": prefix + "_00001.mp4", "subfolder": "", "type": "output"}],
                                "animated": [True]}
            elif cls in ("SaveAudio", "SaveAudioAdvanced"):
                outputs[nid] = {"audio": [{"filename": prefix + "_00001.flac", "subfolder": "", "type": "output"}]}
            elif cls == "SaveImage":
                outputs[nid] = {"images": [{"filename": prefix + "_00001.png", "subfolder": "", "type": "output"}]}
            elif cls == "PreviewAny":
                outputs[nid] = {"text": [self.textgen_reply(graph)]}
            elif cls == "LoadVideo":
                outputs[nid] = {"images": [{"filename": node["inputs"]["file"], "subfolder": "", "type": "input"}]}
        return {"prompt": [0, pid, graph, {}, []], "outputs": outputs,
                "status": {"status_str": "success", "completed": True, "messages": []}}

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()


def png_bytes(size=(96, 128), color=(200, 180, 160)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def last_graph_of(fake, cls):
    for g in reversed(fake.queued):
        if any(n["class_type"] == cls for n in g.values()):
            return g
    return None


def find(graph, cls):
    return [(k, n) for k, n in graph.items() if n["class_type"] == cls]


def text_of(payload):
    """All text sent in an OpenAI / Gemini payload."""
    return re.sub(r"\s+", " ", json.dumps(payload, ensure_ascii=False))
