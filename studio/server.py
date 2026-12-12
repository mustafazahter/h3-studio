"""H3 Studio — web studio for MiniMax H3 (video + audio) and H3 image models, next to a running ComfyUI.

Run with ComfyUI's Python (stdlib + PIL + av):
    H3STUDIO_DATA=/path/to/data python3 studio/server.py
then open http://127.0.0.1:8190

Environment: H3STUDIO_PORT, H3STUDIO_DATA, H3STUDIO_SECRETS, H3STUDIO_COMFY_DIR, H3STUDIO_COMFY_URL, H3STUDIO_HOST.
The HTTP API is documented in docs/ARCHITECTURE.md.
"""
import json
import mimetypes
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import audio  # noqa: E402
import comfy_workflows  # noqa: E402
import core  # noqa: E402
import film  # noqa: E402
import graphs  # noqa: E402
import jobs  # noqa: E402
import rewriter  # noqa: E402
import tryon  # noqa: E402
from core import UserError  # noqa: E402
from doctor import DOCTOR  # noqa: E402

PROFILE_INFO = [{"id": k, "name": v["name"]} for k, v in graphs.PROFILES.items()]


def config_payload(cfg):
    stats = jobs.load_stats()
    loras = graphs.fast_lora_nodes()
    for lo in loras:
        if lo["id"] in (cfg.get("lora_strengths") or {}):
            lo["strength"] = float(cfg["lora_strengths"][lo["id"]])
    return {"config": core.public_config(cfg), "skills": rewriter.load_skills(cfg), "aspects": list(core.ASPECTS),
            "image_sizes": list(core.IMAGE_SIZES), "lora_nodes": loras, "rewrite_seconds": stats.get("rewrite", 25),
            "eta": {"pre": stats.get("pre"), "post": stats.get("post"), "step": stats.get("step")},
            "profiles": PROFILE_INFO, "film_templates": [{"id": k, **v} for k, v in film.TEMPLATES.items()],
            "film_stages": [{"id": s, "label": label} for s, label in film.STAGES],
            "film_options": film.DEFAULT_OPTIONS, "style_prefix": film.default_style_prefix(),
            "tryon": {"slots": [{"id": s, "label": tryon.SLOT_LABEL_TR[s]} for s in tryon.SLOTS],
                      "motions": list(tryon.MOTIONS), "cameras": list(tryon.CAMERAS)},
            "data_dir": str(core.DATA), "version": "1.0"}


def safe_child(base, rel):
    base = Path(base).resolve()
    path = (base / urllib.parse.unquote(rel)).resolve()
    if base not in path.parents:
        raise UserError("Geçersiz yol")
    return path


TRUSTED_ORIGIN_SUFFIXES = (".googleusercontent.com", ".colab.dev", ".colab.research.google.com",
                           "colab.research.google.com", ".trycloudflare.com")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def send_json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path):
        path = Path(path)
        if not path.is_file():
            return self.send_json({"error": "Dosya bulunamadı"}, 404)
        size = path.stat().st_size
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if path.suffix == ".flac":
            ctype = "audio/flac"
        start, end = 0, size - 1
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            a, _, b = rng[6:].split(",")[0].partition("-")
            try:
                if a:
                    start = int(a)
                    end = int(b) if b else size - 1
                else:
                    start = max(0, size - int(b))
                end = min(end, size - 1)
            except ValueError:
                start, end = 0, size - 1
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 20, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def foreign_origin(self):
        """True when the browser says the request comes from another site (CSRF): Origin must match Host.
        Requests without Origin (curl, the Colab cell, tests) pass; proxies that rewrite Host may send
        X-Forwarded-Host, which counts too."""
        origin = self.headers.get("Origin")
        if origin is None:
            return False
        netloc = urllib.parse.urlparse(origin).netloc.lower()
        hosts = {(self.headers.get(h) or "").split(",")[0].strip().lower() for h in ("Host", "X-Forwarded-Host")}
        if netloc and netloc in hosts - {""}:
            return False
        # Colab's port proxy and the Cloudflare tunnel may rewrite Host; their own origins are trusted.
        host = netloc.split(":")[0]
        return not (host in ("localhost", "127.0.0.1") or host.endswith(TRUSTED_ORIGIN_SUFFIXES))

    def body_json(self):
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise UserError("İstek gövdesi application/json olmalı")
        n = int(self.headers.get("Content-Length", 0) or 0)
        raw = self.rfile.read(n) if n else b""
        try:
            return json.loads(raw or b"{}")
        except ValueError:
            raise UserError("İstek gövdesi geçerli JSON değil")

    def query(self):
        return dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))

    # ------------------------------------------------------------------ GET
    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        p = url.path
        try:
            cfg = core.load_config()
            if p in ("/", "/index.html"):
                index = core.STATIC / "index.html"
                if not index.is_file():
                    return self.send_json({"error": "Arayüz dosyaları (studio/static) bulunamadı"}, 404)
                return self.send_file(index)
            if p.startswith("/static/"):
                return self.send_file(safe_child(core.STATIC, p[len("/static/"):]))
            if p.startswith("/library/"):
                return self.send_file(safe_child(core.LIBRARY, p[len("/library/"):]))
            if p.startswith("/outputs/"):
                return self.send_file(safe_child(core.OUTPUTS, p[len("/outputs/"):]))
            if p == "/api/config":
                return self.send_json(config_payload(cfg))
            if p == "/api/doctor":
                if self.query().get("refresh"):
                    return self.send_json(DOCTOR.refresh(cfg))
                DOCTOR.ensure_fresh()
                return self.send_json(DOCTOR.report())
            if p == "/api/folders":
                return self.send_json(core.load_json(core.FOLDERS_PATH, []))
            if p == "/api/library":
                return self.send_json(core.library_index())
            if p == "/api/jobs":
                return self.send_json(jobs.refresh_jobs(cfg))
            if p == "/api/models":
                info = core.comfy(cfg, "/object_info/CLIPLoader")
                names = info["CLIPLoader"]["input"]["required"]["clip_name"][0]
                return self.send_json([n for n in names if "qwen3.5" in n.lower() or "rewriter" in n.lower()])
            if p == "/api/llm/models":
                q = self.query()
                return self.send_json(rewriter.llm_models(cfg, q.get("provider", ""), refresh=bool(q.get("refresh"))))
            if p == "/api/view":
                q = urllib.parse.urlencode(self.query())
                with urllib.request.urlopen(cfg["comfy_url"].rstrip("/") + "/view?" + q, timeout=600) as r:
                    data = r.read()
                    ctype = r.headers.get("Content-Type", "application/octet-stream")
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                return self.wfile.write(data)
            if p == "/api/film/runs":
                return self.send_json(film.list_runs())
            if p == "/api/film/run":
                return self.send_json(film.load_run(self.query().get("id", "")))
            if p == "/api/projects":
                return self.send_json(core.projects())
            if p == "/api/workflows":
                return self.send_json(comfy_workflows.list_workflows())
            return self.send_json({"error": "Bulunamadı"}, 404)
        except UserError as e:
            return self.send_json({"error": str(e)}, 400)
        except Exception as e:
            return self.send_json({"error": f"{type(e).__name__}: {e}"}, 500)

    # ------------------------------------------------------------------ POST
    def do_POST(self):
        p = urllib.parse.urlparse(self.path).path
        if self.foreign_origin():
            n = int(self.headers.get("Content-Length", 0) or 0)
            if n:
                self.rfile.read(n)
            return self.send_json({"error": "Başka bir siteden gelen istek reddedildi"}, 403)
        try:
            cfg = core.load_config()
            if p == "/api/upload":
                name = urllib.parse.unquote(self.headers.get("X-Filename", "upload"))
                body = self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))
                folder = urllib.parse.unquote(self.headers.get("X-Folder", "")) or None
                return self.send_json(core.add_asset(cfg, name, body, folder))
            b = self.body_json()
            if p == "/api/library/delete":
                core.delete_asset(cfg, b["id"])
                return self.send_json({"ok": True})
            if p == "/api/library/from_job":
                return self.send_json(jobs.add_output_to_library(cfg, b["id"], b.get("folder")))
            if p == "/api/folders":
                return self.send_json(core.folder_action(b))
            if p == "/api/library/move":
                return self.send_json(core.move_assets(b.get("ids", []), b.get("folder")))
            if p == "/api/rewriter/test":
                return self.send_json(rewriter.test_rewriter(cfg, b))
            if p == "/api/rewrite":
                if b.get("mode") == "image":
                    return self.send_json(rewriter.rewrite_image(cfg, b, jobs.image_engine(cfg, b)))
                return self.send_json(rewriter.rewrite(cfg, b))
            if p == "/api/generate":
                if b.get("mode") == "image":
                    return self.send_json(jobs.generate_image(cfg, b))
                return self.send_json(jobs.generate_video(cfg, b))
            if p == "/api/tryon":
                return self.send_json(tryon.start(cfg, b))
            if p == "/api/jobs/delete":
                jobs.delete_job(b["id"])
                return self.send_json({"ok": True})
            if p == "/api/jobs/cancel":
                return self.send_json(jobs.cancel_job(cfg, b["id"]))
            if p == "/api/workflows/run":
                # Raw ComfyUI graphs are more power than the UI needs: only the MCP gateway (it holds the MCP token)
                # may run them, so a tunnel to this port without a password cannot.
                import mcp_gateway
                if not mcp_gateway.token_ok(mcp_gateway.bearer(self.headers)):
                    return self.send_json({"error": "Bu işlem yalnız MCP bağlantısıyla yapılabilir"}, 403)
                return self.send_json(comfy_workflows.run(cfg, b))
            if p == "/api/config":
                core.save_config(b)
                return self.send_json({"ok": True, "config": core.public_config(core.load_config())})
            if p == "/api/doctor":
                return self.send_json(DOCTOR.refresh(cfg))
            if p == "/api/film/plan":
                return self.send_json(film.plan(cfg, b))
            if p == "/api/film/start":
                return self.send_json(film.start(cfg, b))
            if p == "/api/film/approve":
                return self.send_json(film.approve(cfg, b))
            if p == "/api/film/regen_frame":
                return self.send_json(film.regen_frame(cfg, b))
            if p == "/api/film/revise":
                return self.send_json(film.revise(cfg, b))
            if p == "/api/film/stop":
                return self.send_json(film.stop(b))
            if p == "/api/projects":
                return self.send_json(core.project_action(b))
            return self.send_json({"error": "Bulunamadı"}, 404)
        except (audio.FFmpegError, subprocess.CalledProcessError) as e:
            return self.send_json({"error": str(e)}, 400)
        except KeyError as e:
            return self.send_json({"error": f"Eksik alan: {e.args[0]}"}, 400)
        except (UserError, ValueError, RuntimeError) as e:
            return self.send_json({"error": str(e)}, 400)
        except Exception as e:
            return self.send_json({"error": f"{type(e).__name__}: {e}"}, 500)


def make_server(port=None, host=None):
    ThreadingHTTPServer.allow_reuse_address = os.name != "nt"
    ThreadingHTTPServer.daemon_threads = True
    return ThreadingHTTPServer((host or os.environ.get("H3STUDIO_HOST", "127.0.0.1"), port or core.PORT), Handler)


def boot(start_threads=True):
    for d in (core.LIBRARY, core.OUTPUTS, core.FILM_DIR):
        d.mkdir(parents=True, exist_ok=True)
    cfg = core.load_config()
    try:
        n = core.restore_inputs(cfg)
        if n:
            print(f"Restored {n} library files into ComfyUI's input folder")
    except OSError as e:
        print("restore_inputs:", e)
    film.fail_planning()
    if start_threads:
        DOCTOR.start()
        jobs.MONITOR.start()
        jobs.resume_joining(cfg)
        tryon.resume_all(cfg)
        film.resume_all(cfg)
    return cfg


if __name__ == "__main__":
    boot()
    httpd = make_server()
    print(f"H3 Studio running at http://127.0.0.1:{core.PORT}  (data: {core.DATA})", flush=True)
    httpd.serve_forever()
