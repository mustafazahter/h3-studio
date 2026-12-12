import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
STUDIO = HERE.parent
DATA = Path(tempfile.mkdtemp(prefix="h3studio_test_"))
os.environ["H3STUDIO_DATA"] = str(DATA)
os.environ["H3STUDIO_SECRETS"] = str(DATA / "secrets.json")
os.environ.pop("H3STUDIO_COMFY_DIR", None)
sys.path.insert(0, str(STUDIO))
sys.path.insert(0, str(HERE))

import fake_comfy  # noqa: E402


class Studio:
    def __init__(self, url, fake):
        self.url, self.fake = url, fake

    def api(self, method, path, body=None, raw=None, headers=None):
        data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def get(self, path):
        return self.api("GET", path)

    def post(self, path, body=None):
        return self.api("POST", path, body or {})

    def upload(self, name, body=None):
        body = body if body is not None else fake_comfy.png_bytes()
        code, item = self.api("POST", "/api/upload", raw=body, headers={"X-Filename": name})
        assert code == 200, item
        return item

    def wait_job(self, job_id, timeout=30):
        t0 = time.time()
        while time.time() - t0 < timeout:
            code, jobs = self.get("/api/jobs")
            job = next(j for j in jobs if j["id"] == job_id)
            if job["status"] in ("done", "error"):
                return job
            time.sleep(0.1)
        raise AssertionError(f"job {job_id} did not finish: {job}")


@pytest.fixture(scope="session")
def fake():
    f = fake_comfy.FakeComfy().start()
    f.install()
    yield f
    f.stop()


@pytest.fixture(scope="session")
def studio(fake):
    import jobs
    import server
    (DATA / "config.json").write_text(json.dumps({"comfy_url": fake.url, "comfy_input_dir": str(DATA / "input"),
                                                  "rewriter": {"openai": {"base_url": fake.url + "/v1",
                                                                          "model": "test"}}}), encoding="utf-8")
    jobs.POLL_SECONDS = 0.05
    server.boot(start_threads=False)
    httpd = server.make_server(port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield Studio(f"http://127.0.0.1:{httpd.server_address[1]}", fake)
    httpd.shutdown()


@pytest.fixture(autouse=True)
def reset(request, fake):
    fake.nodes = dict(fake_comfy.NODES)
    fake.models = {}
    fake.install()
    fake.fail_next = None
    fake.down = False
    fake.hold = False
    fake.held.clear()
    fake.textgen_reply = lambda graph: "A refined prompt."
    fake.chat_reply = lambda payload: "OK"
    fake.chat_calls.clear()
    if "studio" in request.fixturenames:
        import rewriter
        from doctor import DOCTOR
        rewriter.GEMINI_BASE = fake.url + "/v1beta"
        DOCTOR.refresh()
    yield
