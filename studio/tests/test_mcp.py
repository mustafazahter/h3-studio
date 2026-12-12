"""MCP gateway (studio/mcp_gateway.py) driven with raw JSON-RPC over HTTP, against the studio + fake ComfyUI:
auth, the only reachable paths, initialize / tools/list, generate + job_status + get_result, signed links,
workflows, cancel, upload rules, film plan."""
import base64
import json
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

import fake_comfy


class Gw:
    def __init__(self, url, token):
        self.url, self.token = url, token
        self.n = 0

    def http(self, method, path, body=None, token="__default__", headers=None):
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **(headers or {})}
        tok = self.token if token == "__default__" else token
        if tok:
            h["Authorization"] = f"Bearer {tok}"
        data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
        req = urllib.request.Request(self.url + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def rpc(self, method, params=None, **kw):
        self.n += 1
        code, _, raw = self.http("POST", "/mcp", {"jsonrpc": "2.0", "id": self.n, "method": method,
                                                  "params": params or {}}, **kw)
        return code, (json.loads(raw) if raw else None)

    def call(self, name, args=None):
        code, res = self.rpc("tools/call", {"name": name, "arguments": args or {}})
        assert code == 200, res
        r = res["result"]
        if r["isError"]:
            return {"error": r["content"][0]["text"]}
        data = json.loads(r["content"][0]["text"])
        images = [c for c in r["content"][1:] if c["type"] == "image"]
        return (data, images) if images else data

    def wait(self, job_id, timeout=40):
        t0 = time.time()
        while time.time() - t0 < timeout:
            out = self.call("job_status", {"job_id": job_id, "wait_seconds": 5})
            job = out.get("job")
            if job and job["status"] in ("done", "error"):
                return job
        raise AssertionError(out)


@pytest.fixture(scope="session")
def gw(studio):
    import mcp_gateway
    httpd = mcp_gateway.make_server(port=0, studio_url=studio.url)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    token = mcp_gateway.TOKEN_PATH.read_text().strip()
    yield Gw(f"http://127.0.0.1:{httpd.server_address[1]}", token)
    httpd.shutdown()


def b64png():
    return base64.b64encode(fake_comfy.png_bytes()).decode()


def test_token_is_made_once_and_kept_out_of_config(gw, studio):
    import mcp_gateway
    assert len(gw.token) >= 40
    assert mcp_gateway.ensure_token() == gw.token
    code, cfg = studio.get("/api/config")
    assert gw.token not in json.dumps(cfg)


def test_requests_need_the_bearer_token(gw):
    code, headers, raw = gw.http("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"}, token=None)
    assert code == 401 and headers["WWW-Authenticate"].startswith("Bearer")
    code, _, _ = gw.http("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"}, token="wrong-token")
    assert code == 401
    code, _, _ = gw.http("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"},
                         token=None, headers={"Authorization": "Basic " + gw.token})
    assert code == 401
    code, res = gw.rpc("ping")
    assert code == 200 and res == {"jsonrpc": "2.0", "id": gw.n, "result": {}}
    assert gw.http("GET", "/mcp", token=None)[0] == 401
    assert gw.http("GET", "/mcp")[0] == 405 and gw.http("DELETE", "/mcp")[0] == 405


def test_studio_paths_are_not_reachable(gw):
    for path in ("/", "/index.html", "/api/config", "/api/jobs", "/api/library", "/api/doctor", "/static/app.js",
                 "/library/library.json", "/outputs/x.mp4", "/api/view?filename=x.png", "/api/film/runs"):
        code, _, _ = gw.http("GET", path)
        assert code == 404, path
    for path in ("/api/generate", "/api/config", "/api/upload", "/mcp/../api/config"):
        code, _, _ = gw.http("POST", path, {"mode": "image", "prompt": "x"})
        assert code == 404, path
    for p in ("/api/config", "/static/app.js", "/outputs/../config.json"):
        code, _, _ = gw.http("GET", "/dl?" + urllib.parse.urlencode({"p": p}))
        assert code == 404, p
    assert gw.http("GET", "/healthz", token=None)[0] == 200


def test_origin_and_protocol_version_checks(gw):
    code, _, _ = gw.http("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"},
                         headers={"Origin": "https://evil.example"})
    assert code == 403
    code, _, _ = gw.http("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"},
                         headers={"MCP-Protocol-Version": "1999-01-01"})
    assert code == 400
    code, _, _ = gw.http("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"},
                         headers={"MCP-Protocol-Version": "2025-06-18"})
    assert code == 200


def test_initialize_and_tools_list(gw):
    code, res = gw.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                      "clientInfo": {"name": "pytest", "version": "1"}})
    assert code == 200
    r = res["result"]
    assert r["protocolVersion"] == "2025-06-18" and r["serverInfo"]["name"] == "h3-studio"
    assert r["capabilities"]["tools"] == {"listChanged": False} and "job_status" in r["instructions"]
    code, res = gw.rpc("initialize", {"protocolVersion": "2099-01-01"})
    assert res["result"]["protocolVersion"] == "2025-06-18"
    code, _, raw = gw.http("POST", "/mcp", {"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert code == 202 and raw == b""
    code, res = gw.rpc("tools/list")
    tools = {t["name"]: t for t in res["result"]["tools"]}
    assert set(tools) == {"status", "generate_video", "generate_image", "tryon", "upload_asset", "list_assets",
                          "job_status", "list_jobs", "get_result", "cancel_job", "film_plan", "film_start",
                          "film_approve", "film_status", "film_stop", "list_workflows", "run_workflow"}
    for t in tools.values():
        assert t["inputSchema"]["type"] == "object" and t["description"] and "fn" not in t
    assert tools["generate_video"]["inputSchema"]["required"] == ["prompt"]
    # batch, unknown method, unknown tool, bad arguments
    code, _, raw = gw.http("POST", "/mcp", [{"jsonrpc": "2.0", "id": 7, "method": "ping"},
                                            {"jsonrpc": "2.0", "method": "notifications/cancelled"}])
    assert code == 200 and json.loads(raw) == [{"jsonrpc": "2.0", "id": 7, "result": {}}]
    assert gw.rpc("resources/list")[1]["error"]["code"] == -32601
    assert gw.rpc("tools/call", {"name": "nope", "arguments": {}})[1]["error"]["code"] == -32602
    assert "gerekli" in gw.call("generate_video", {})["error"]
    assert "bilinmeyen alan" in gw.call("generate_video", {"prompt": "x", "colour": "red"})["error"]
    assert "en çok 15" in gw.call("generate_video", {"prompt": "x", "seconds": 40})["error"]
    code, _, raw = gw.http("POST", "/mcp", b"{not json")
    assert code == 400 and json.loads(raw)["error"]["code"] == -32700


def test_status_reports_features(gw):
    out = gw.call("status")
    assert out["comfy_connected"] is True and out["features"]["video_quality"]["ok"] is True
    assert set(out["options"]["video_profiles"]) == {"quality", "max", "fast"}
    assert "queue" in out


def test_generate_video_job_status_and_result(gw, studio, fake):
    up = gw.call("upload_asset", {"data_base64": b64png(), "filename": "ayse.png"})
    asset = up["asset"]
    assert asset["kind"] == "image" and asset["width"] == 96
    assert any(a["id"] == asset["id"] for a in gw.call("list_assets", {"kind": "image"})["assets"])
    err = gw.call("generate_video", {"prompt": "she walks on the roof", "references": [asset["id"]]})
    assert "@Image1" in err["error"]
    out = gw.call("generate_video", {"prompt": '@Image1 walks on a rooftop at night, says "Merhaba"',
                                     "references": [asset["id"]], "seconds": 5, "resolution": "480P",
                                     "profile": "quality", "seed": 7})
    job = out["job"]
    assert job["status"] in ("queued", "running", "joining", "done") and job["kind"] == "video"
    g = fake.prompts[studio_job(studio, job["id"])["prompt_id"]]
    assert g["ri0"]["inputs"]["image"] == "h3s_" + asset["id"] + ".png"
    done = gw.wait(job["id"])
    assert done["status"] == "done", done
    assert {o["kind"] for o in done["outputs"]} >= {"video", "audio"}
    res = gw.call("get_result", {"job_id": job["id"]})
    data = res[0] if isinstance(res, tuple) else res
    if shutil.which("ffmpeg") and _has_av():  # a real MP4: its first frame comes back as a JPEG preview
        assert isinstance(res, tuple) and res[1][0]["mimeType"] == "image/jpeg"
    link = next(o["url"] for o in data["job"]["outputs"] if o["kind"] == "video")
    assert link.startswith(gw.url + "/dl?") and gw.token not in link
    # the signed link works without the header
    code, headers, body = gw.http("GET", link[len(gw.url):], token=None)
    assert code == 200 and len(body) > 0 and "inline" in headers["Content-Disposition"]
    listed = gw.call("list_jobs", {"status": "done", "limit": 50})["jobs"]
    assert any(j["id"] == job["id"] for j in listed)


def _has_av():
    try:
        import av  # noqa: F401
        return True
    except ImportError:
        return False


def studio_job(studio, job_id):
    _, jobs = studio.get("/api/jobs")
    return next(j for j in jobs if j["id"] == job_id)


def test_generate_image_preview_and_links(gw, fake):
    out = gw.call("generate_image", {"prompt": "a red chair in a white room", "engine": "h3image", "size": "1K",
                                     "aspect": "1:1", "seed": 3})
    done = gw.wait(out["job"]["id"])
    assert done["status"] == "done" and done["outputs"][0]["kind"] == "image"
    data, images = gw.call("get_result", {"job_id": done["id"]})
    assert images and images[0]["mimeType"] == "image/jpeg" and base64.b64decode(images[0]["data"])[:2] == b"\xff\xd8"
    assert gw.call("get_result", {"job_id": done["id"], "previews": False})["job"]["id"] == done["id"]


def test_signed_links_expire_and_cannot_be_forged(gw):
    import mcp_gateway
    path = "/outputs/nothing_here.mp4"
    expired = mcp_gateway.sign_path(path, ttl=-5)
    code, _, raw = gw.http("GET", expired, token=None)
    assert code == 403 and "süresi doldu" in json.loads(raw)["error"]
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(mcp_gateway.sign_path(path)).query))
    forged = "/dl?" + urllib.parse.urlencode({"p": "/outputs/other.mp4", "e": q["e"], "s": q["s"]})
    assert gw.http("GET", forged, token=None)[0] == 403
    later = "/dl?" + urllib.parse.urlencode({"p": path, "e": int(q["e"]) + 3600, "s": q["s"]})
    assert gw.http("GET", later, token=None)[0] == 403
    plain = "/dl?" + urllib.parse.urlencode({"p": path})
    assert gw.http("GET", plain, token=None)[0] == 401
    assert gw.http("GET", plain)[0] == 404  # token accepted; the file does not exist
    assert gw.http("GET", mcp_gateway.sign_path(path), token=None)[0] == 404
    # a link signed with another token is refused
    other = mcp_gateway.sign_path(path, token="another-token")
    assert gw.http("GET", other, token=None)[0] == 403


def test_workflows_named_and_raw(gw, studio, fake):
    listed = gw.call("list_workflows")["workflows"]
    t2i = next(w for w in listed if w["name"] == "image_t2i_h3image")
    assert t2i["inputs"]["prompt_nodes"] and t2i["inputs"]["seed_nodes"]
    detail = gw.call("list_workflows", {"name": "image_t2i_h3image"})
    assert "H3-Image" in detail["note"]
    out = gw.call("run_workflow", {"name": "image_t2i_h3image", "prompt": "a blue teapot", "seed": 42})
    job = out["job"]
    assert job["kind"] == "workflow" and out["overrides"]
    g = fake.prompts[studio_job(studio, job["id"])["prompt_id"]]
    assert g["ienc"]["inputs"]["prompt"] == "a blue teapot" and g["isamp"]["inputs"]["seed"] == 42
    assert g["isave"]["inputs"]["filename_prefix"] == f"H3Studio/{job['id']}"
    done = gw.wait(job["id"])
    assert done["status"] == "done" and done["outputs"][0]["kind"] == "image"
    # a raw graph with a LoadImage fed from an asset
    asset = gw.call("upload_asset", {"data_base64": b64png(), "filename": "in.png"})["asset"]
    graph = {"1": {"class_type": "LoadImage", "inputs": {"image": "x.png"}},
             "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0], "filename_prefix": "raw"}}}
    out = gw.call("run_workflow", {"graph": graph, "images": [asset["id"]]})
    g = fake.prompts[studio_job(studio, out["job"]["id"])["prompt_id"]]
    assert g["1"]["inputs"]["image"] == f"h3s_{asset['id']}.png"
    assert gw.wait(out["job"]["id"])["status"] == "done"
    # errors: both / neither, too many images, unknown node, UI format, bad name
    assert "error" in gw.call("run_workflow", {})
    assert "LoadImage" in gw.call("run_workflow", {"graph": graph, "images": [asset["id"]] * 2})["error"]
    assert "Düğüm bulunamadı" in gw.call("run_workflow", {"graph": graph, "inputs": {"9": {"a": 1}}})["error"]
    assert "API" in gw.call("run_workflow", {"graph": {"nodes": [], "links": []}})["error"]
    assert "Geçersiz" in gw.call("run_workflow", {"name": "../etc/passwd"})["error"]
    # the studio endpoint itself refuses a caller without the MCP token (a password-less UI tunnel)
    code, err = studio.post("/api/workflows/run", {"graph": graph})
    assert code == 403
    assert studio.get("/api/workflows")[0] == 200


def test_cancel_job(gw, studio, fake):
    fake.hold = True
    out = gw.call("generate_image", {"prompt": "a slow picture", "engine": "ph3", "size": "1K"})
    job_id = out["job"]["id"]
    pid = studio_job(studio, job_id)["prompt_id"]
    assert pid in fake.held
    st = gw.call("job_status", {"job_id": job_id})["job"]
    assert st["status"] == "queued" and "eta_seconds" in st
    res = gw.call("cancel_job", {"job_id": job_id})["job"]
    assert res["status"] == "error" and res["cancelled"] is True and res["error"] == "İptal edildi"
    assert pid not in fake.held
    assert "bitmedi" in gw.call("get_result", {"job_id": job_id})["error"] or \
        "başarısız" in gw.call("get_result", {"job_id": job_id})["error"]
    assert gw.call("cancel_job", {"job_id": job_id})["job"]["status"] == "error"  # idempotent


def test_upload_rules(gw):
    assert "https" in gw.call("upload_asset", {"url": "http://example.com/a.png"})["error"]
    assert "Yerel" in gw.call("upload_asset", {"url": "https://127.0.0.1/a.png"})["error"]
    assert "Yerel" in gw.call("upload_asset", {"url": "https://169.254.169.254/x.png"})["error"]
    assert "Yerel" in gw.call("upload_asset", {"url": "https://localhost:8190/api/config"})["error"]
    assert "tam olarak birini" in gw.call("upload_asset", {})["error"]
    assert "uzantı" in gw.call("upload_asset", {"data_base64": b64png(), "filename": "noext"})["error"]
    assert "Desteklenmeyen" in gw.call("upload_asset", {"data_base64": b64png(), "filename": "x.exe"})["error"]


def test_tryon_through_mcp(gw):
    person = gw.call("upload_asset", {"data_base64": b64png(), "filename": "person.png"})["asset"]
    dress = gw.call("upload_asset", {"data_base64": b64png(), "filename": "dress.png"})["asset"]
    out = gw.call("tryon", {"person": person["id"], "engine": "h3image",
                            "items": [{"slot": "dress", "asset": dress["id"], "label": "red silk dress"}]})
    assert out["job"]["kind"] == "tryon"
    done = gw.wait(out["job"]["id"])
    assert done["status"] == "done" and done["outputs"][0]["kind"] == "image"


def test_film_plan_and_status(gw, fake):
    from test_film import SHOTLIST
    img = gw.call("upload_asset", {"data_base64": b64png(), "filename": "ayse.png"})["asset"]
    fake.chat_reply = lambda p: json.dumps(SHOTLIST, ensure_ascii=False)
    run = gw.call("film_plan", {"idea": "Ayşe gece çatıda mektup okur", "template": "shotlist", "seconds": 30,
                                "planner": "openai", "references": [{"asset": img["id"], "role": "character"}]})
    assert run["status"] == "planned" and len(run["shots"]) == 3 and run["next"].startswith("film_start")
    st = gw.call("film_status", {"run_id": run["run_id"]})
    assert st["run_id"] == run["run_id"] and st["title"] == "Çatı Katı"
    assert "Geçersiz" in gw.call("film_status", {"run_id": "../x"})["error"]


def test_rewriter_runs_in_background_with_a_task_id(gw, fake, monkeypatch):
    import mcp_gateway
    out = gw.call("generate_video", {"prompt": "a quiet harbour at dawn", "seconds": 5, "resolution": "480P",
                                     "use_rewriter": True})
    job = out["job"]  # the local rewriter answers at once here: the job is queued within the wait
    assert gw.wait(job["id"])["status"] == "done"
    monkeypatch.setattr(mcp_gateway, "REWRITE_WAIT", 0.1)

    def slow(graph):
        time.sleep(1.0)
        return "A refined harbour prompt."
    fake.textgen_reply = slow
    out = gw.call("generate_image", {"prompt": "a lighthouse", "engine": "ph3", "size": "1K", "use_rewriter": True})
    task_id = out["task"]["task_id"]
    assert task_id.startswith("task_") and out["task"]["status"] == "running"
    done = gw.wait(task_id)
    assert done["status"] == "done"
    g = fake_comfy.last_graph_of(fake, "PH3ImageConditioning")
    assert fake_comfy.find(g, "PH3ImageConditioning")[0][1]["inputs"]["prompt"] == "A refined harbour prompt."
    assert any(j["id"] == done["id"] for j in gw.call("list_jobs")["jobs"])
    assert gw.call("get_result", {"job_id": task_id, "previews": False})["job"]["id"] == done["id"]
