"""HTTP API against the fake ComfyUI: doctor, generate (every video profile, pictures), rewrite routing, config."""
import json
import shutil

import pytest

import fake_comfy
import graphs

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


def test_config_and_static_missing_ok(studio):
    code, cfg = studio.get("/api/config")
    assert code == 200
    assert cfg["config"]["rewriter"]["gemini"]["api_key"] == ""
    assert {p["id"] for p in cfg["profiles"]} == {"quality", "max", "fast"}
    assert "Audio:" in cfg["style_prefix"]
    assert len(cfg["lora_nodes"]) == 6


def test_api_key_never_returned(studio):
    code, _ = studio.post("/api/config", {"rewriter": {"gemini": {"api_key": "SECRET-1", "model": "m"}}})
    assert code == 200
    code, cfg = studio.get("/api/config")
    assert cfg["config"]["rewriter"]["gemini"] == {"api_key": "", "model": "m", "has_key": True}
    studio.post("/api/config", {"rewriter": {"gemini": {"api_key": "__CLEAR__"}}})
    code, cfg = studio.get("/api/config")
    assert cfg["config"]["rewriter"]["gemini"]["has_key"] is False


def test_doctor_all_installed(studio):
    code, d = studio.get("/api/doctor?refresh=1")
    assert code == 200 and d["comfy"] is True
    for name in ("video_quality", "video_max", "video_fast", "h3image", "ph3", "fashn", "audio_post",
                 "rewriter_local", "video_extend", "audio_refine"):
        assert d["features"][name]["ok"], (name, d["features"][name])


def test_doctor_reports_missing_and_generate_refuses(studio, fake):
    del fake.nodes["FashnVtonInference"]
    fake.models["diffusion_models"].remove("minimax_h3_ref2va_pruned_int8_convrot.safetensors")
    code, d = studio.get("/api/doctor?refresh=1")
    assert not d["features"]["fashn"]["ok"]
    assert "düğüm: FashnVtonInference" in d["features"]["fashn"]["missing"]
    assert not d["features"]["video_quality"]["ok"]
    assert any("minimax_h3_ref2va_pruned_int8_convrot" in m for m in d["features"]["video_quality"]["missing"])
    code, err = studio.post("/api/generate", {"mode": "text", "prompt": "deniz kıyısı", "seconds": 5,
                                              "aspect": "16:9", "resolution": "480P", "profile": "quality"})
    assert code == 400 and "kurulu değil" in err["error"]


def test_doctor_handles_comfy_down(studio, fake):
    fake.down = True
    code, d = studio.get("/api/doctor?refresh=1")
    assert code == 200 and d["comfy"] is False
    assert not d["features"]["h3image"]["ok"]
    code, err = studio.post("/api/generate", {"mode": "image", "prompt": "bir kedi"})
    assert code == 400 and "ComfyUI" in err["error"]


@pytest.mark.parametrize("profile", ["quality", "max", "fast"])
def test_generate_video_each_profile(studio, fake, profile):
    img = studio.upload("model_ayse.png")
    code, job = studio.post("/api/generate", {
        "mode": "ref", "prompt": '@Görsel1 gece çatı katında, "Merhaba" diyor', "tray": [{"id": img["id"]}],
        "seconds": 5, "aspect": "16:9", "resolution": "720P", "profile": profile, "audio_quality": "high"})
    assert code == 200, job
    g = fake.prompts[job["prompt_id"]]
    assert fake_comfy.validate(g) == []
    assert job["profile"] == profile and job["task"] == "Ref2VA" and job["kind"] == "video"
    assert "<Picture 1>" in job["final_prompt"] and "overall_soundscape:" in job["final_prompt"]
    assert '"Merhaba."' in job["final_prompt"]  # spoken line ends with a period
    assert g["ri0"]["inputs"]["image"] == img["comfy_name"]
    if profile == "quality":
        assert g["sig"]["inputs"]["sigmas"] == graphs.PIKA_SIGMAS
        assert graphs.AUDIO_REFINE not in g  # refine pass retired (measured worse)
    if profile == "max":
        assert job["steps"] == 30
    if profile == "fast":
        assert job["steps"] == 12 and job["transition_step"] == 6
    done = studio.wait_job(job["id"])
    assert done["status"] == "done", done
    assert done["full_video"].endswith(".mp4") and done["audio_file"].endswith(".flac")
    kinds = {o["kind"] for o in done["outputs"]}
    assert {"video", "audio"} <= kinds


@needs_ffmpeg
def test_final_mux_is_aac_256k_from_flac(studio, fake):
    pytest.importorskip("av")
    import av
    import core
    code, job = studio.post("/api/generate", {"mode": "text", "prompt": "rüzgârlı bir sahil", "seconds": 5,
                                              "aspect": "16:9", "resolution": "480P"})
    done = studio.wait_job(job["id"])
    with av.open(str(core.OUTPUTS / done["full_video"])) as c:
        a = c.streams.audio[0]
        assert a.codec_context.name == "aac" and a.sample_rate == 48000
        assert 200_000 <= (a.bit_rate or c.bit_rate) <= 300_000 or a.bit_rate is None


@needs_ffmpeg
def test_extend_keeps_lossless_chain(studio, fake):
    pytest.importorskip("av")
    code, first = studio.post("/api/generate", {"mode": "text", "prompt": "bir yürüyüş", "seconds": 5,
                                                "aspect": "16:9", "resolution": "480P"})
    first = studio.wait_job(first["id"])
    code, item = studio.post("/api/library/from_job", {"id": first["id"]})
    assert code == 200 and item.get("audio_lossless", "").endswith(".flac")
    code, job = studio.post("/api/generate", {"mode": "ref", "prompt": "yürümeye devam ediyor",
                                              "tray": [{"id": item["id"], "extend": True}], "seconds": 5,
                                              "aspect": "auto", "resolution": "480P"})
    assert code == 200, job
    g = fake.prompts[job["prompt_id"]]
    assert g["mc"]["inputs"]["audio_context_length"] == 18
    assert g["ea"]["inputs"]["audio"].endswith(".flac")
    done = studio.wait_job(job["id"])
    assert done["status"] == "done" and not done.get("join_error"), done
    assert done["audio_file"].endswith("_full.flac")


def test_generate_image_engines(studio, fake):
    img = studio.upload("elbise.png")
    for engine in ("h3image", "ph3"):
        code, job = studio.post("/api/generate", {"mode": "image", "engine": engine, "prompt": "@Görsel1 kırmızı yap",
                                                  "tray": [{"id": img["id"]}], "aspect": "auto", "image_size": "2.7K"})
        assert code == 200, job
        g = fake.prompts[job["prompt_id"]]
        assert fake_comfy.validate(g) == []
        assert job["engine"] == engine and job["task"] == "Edit"
        assert g["ienc"]["inputs"]["images.image_1"] == ["ir1", 0]
        if engine == "h3image":
            assert job["width"] * job["height"] <= 4_300_000
        done = studio.wait_job(job["id"])
        assert done["status"] == "done" and done["outputs"][0]["kind"] == "image"


def test_image_default_engine_falls_back_to_ph3(studio, fake):
    fake.models["diffusion_models"].remove("minimax_h3_image_pruned_w4a8.safetensors")
    studio.get("/api/doctor?refresh=1")
    code, job = studio.post("/api/generate", {"mode": "image", "prompt": "bir kedi"})
    assert code == 200 and job["engine"] == "ph3"


@pytest.mark.parametrize("provider", ["local", "gemini", "openai"])
def test_image_rewrite_every_provider(studio, fake, provider):
    studio.post("/api/config", {"rewriter": {"provider": provider, "gemini": {"api_key": "k"}}})
    fake.textgen_reply = lambda g: "A photo of a cat on a sofa, soft window light."
    fake.chat_reply = lambda p: '{"rewritten_prompt": "A photo of a cat, remote."}'
    img = studio.upload("kedi.png")
    code, out = studio.post("/api/rewrite", {"mode": "image", "engine": "h3image", "prompt": "@Görsel1 kedi",
                                             "tray": [{"id": img["id"]}]})
    assert code == 200, out
    assert out["provider"] == provider and out["task"] == "Edit"
    if provider == "local":
        g = fake_comfy.last_graph_of(fake, "TextGenerate")
        assert "MiniMax H3-Image" in g["tg"]["inputs"]["prompt"]  # the picture spec is the system prompt
        assert out["prompt"].startswith("A photo of a cat on a sofa")
    else:
        assert out["prompt"] == "A photo of a cat, remote."
        assert fake.chat_calls[-1][0] == provider
    studio.post("/api/config", {"rewriter": {"provider": "local"}})


def test_video_rewrite_local_adds_soundscape(studio, fake):
    fake.textgen_reply = lambda g: "integrated_multimodal_description: [Shot 1] A wave rolls in."
    code, out = studio.post("/api/rewrite", {"mode": "text", "prompt": "dalga", "seconds": 6})
    assert code == 200, out
    assert "overall_soundscape:" in out["prompt"] and out["task"] == "T2VA"
    g = fake_comfy.last_graph_of(fake, "TextGenerate")
    assert "overall_soundscape" in g["tg"]["inputs"]["prompt"]  # audio rules in the rewriter input


def test_errors_are_turkish(studio):
    code, err = studio.post("/api/generate", {"mode": "text", "prompt": "", "seconds": 5})
    assert code == 400 and err["error"] == "Önce bir açıklama yaz"
    code, err = studio.post("/api/generate", {"mode": "text", "prompt": "x", "seconds": 40})
    assert code == 400 and "3 ile 15" in err["error"]


def test_projects_minimal(studio):
    code, items = studio.post("/api/projects", {"action": "create", "name": "Dizi"})
    pid = items[0]["id"]
    code, job = studio.post("/api/generate", {"mode": "image", "prompt": "afiş", "project": pid})
    code, items = studio.get("/api/projects")
    p = next(p for p in items if p["id"] == pid)
    assert job["id"] in p["jobs"] and p["folder"]
    code, items = studio.post("/api/projects", {"action": "rename", "id": pid, "name": "Dizi 2"})
    assert next(p for p in items if p["id"] == pid)["name"] == "Dizi 2"
    code, items = studio.post("/api/projects", {"action": "delete", "id": pid})
    assert all(p["id"] != pid for p in items)


def test_foreign_origin_and_non_json_are_refused(studio):
    port = studio.url.rsplit(":", 1)[1]
    code, err = studio.api("POST", "/api/projects", {"action": "create", "name": "x"},
                           headers={"Origin": "https://evil.example"})
    assert code == 403 and "reddedildi" in err["error"]
    code, err = studio.api("POST", "/api/projects", {"action": "create", "name": "x"}, headers={"Origin": "null"})
    assert code == 403
    code, items = studio.api("POST", "/api/projects", {"action": "create", "name": "Aynı köken"},
                             headers={"Origin": f"http://127.0.0.1:{port}"})
    assert code == 200 and items[0]["name"] == "Aynı köken"
    code, err = studio.api("POST", "/api/projects", {"action": "create", "name": "x"},
                           headers={"Content-Type": "text/plain"})
    assert code == 400 and "application/json" in err["error"]
    code, _ = studio.api("POST", "/api/upload", raw=fake_comfy.png_bytes(),
                         headers={"X-Filename": "u.png", "Content-Type": "image/png"})
    assert code == 200  # uploads keep their own content type


def test_config_ignores_server_paths(studio):
    _, before = studio.get("/api/config")
    code, _ = studio.post("/api/config", {"comfy_url": "http://evil:1", "skills_dir": "/etc", "comfy_dir": "/",
                                          "comfy_input_dir": "/tmp/x", "guides": {"ref": "/etc/passwd"},
                                          "image": {"spec_ph3": "/etc/passwd", "steps_h3image": 7}})
    assert code == 200
    _, after = studio.get("/api/config")
    for k in ("comfy_url", "skills_dir", "comfy_dir", "comfy_input_dir", "guides"):
        assert after["config"][k] == before["config"][k]
    assert after["config"]["image"]["spec_ph3"] == before["config"]["image"]["spec_ph3"]
    assert after["config"]["image"]["steps_h3image"] == 7
    studio.post("/api/config", {"image": {"steps_h3image": before["config"]["image"]["steps_h3image"]}})


def test_rewriter_test_keeps_stored_key_on_its_endpoint(studio, monkeypatch):
    import core
    import rewriter
    seen = []
    monkeypatch.setattr(rewriter, "rewrite_openai", lambda conf, *a, **k: seen.append(dict(conf)) or "OK")
    monkeypatch.setattr(rewriter, "http_json", lambda *a, **k: {"data": []})
    cfg = core.load_config()
    cfg["rewriter"]["openai"].update(api_key="SECRET-OA", base_url="http://stored.example/v1")
    rewriter.test_rewriter(cfg, {"provider": "openai", "conf": {"base_url": "http://other.example/v1"}})
    rewriter.test_rewriter(cfg, {"provider": "openai", "conf": {"base_url": "http://stored.example/v1"}})
    assert seen[0]["api_key"] == "" and seen[1]["api_key"] == "SECRET-OA"


def test_picture_alias_auto_aspect_and_unmentioned_refs(studio, fake):
    img = studio.upload("portre.png", fake_comfy.png_bytes((96, 128)))
    code, job = studio.post("/api/generate", {"mode": "ref", "prompt": "@Picture1 yürüyor", "tray": [{"id": img["id"]}],
                                              "seconds": 5, "aspect": "auto", "resolution": "480P"})
    assert code == 200, job
    assert job["task"] == "Ref2VA" and "<Picture 1>" in job["final_prompt"]
    assert (job["width"], job["height"]) == (480, 640)  # auto follows the first referenced picture
    assert not job["warnings"]
    code, job = studio.post("/api/generate", {"mode": "ref", "prompt": "bir kadın yürüyor", "seconds": 5,
                                              "tray": [{"id": img["id"]}], "aspect": "auto", "resolution": "480P"})
    assert code == 200, job
    assert job["task"] == "T2VA" and any("anılmadı" in w for w in job["warnings"])
    assert (job["width"], job["height"]) == (864, 480)  # nothing referenced: 16:9


def _orphan(prompt_id="gone" + "0" * 28, status="queued", **extra):
    import core
    import time as _t
    job = {"id": core.new_id(), "created": _t.time(), "status": status, "kind": "image", "parent": None,
           "children": [], "project": None, "warnings": [], "mode": "image", "prompt_id": prompt_id,
           "sampler_steps": {}, **extra}
    core.add_job(job)
    return job


def test_job_unknown_to_comfy_fails_after_grace(studio, monkeypatch):
    import core
    import jobs
    cfg = core.load_config()
    job = _orphan()
    jobs.refresh_jobs(cfg)
    jobs.refresh_jobs(cfg)
    assert core.get_job(job["id"])["status"] == "queued"  # two quick misses inside the grace are not enough
    monkeypatch.setattr(jobs, "MISSING_GRACE", 0.0)
    jobs.refresh_jobs(cfg)
    j = core.get_job(job["id"])
    assert j["status"] == "error" and j["error"] == jobs.MISSING_ERROR
    with pytest.raises(RuntimeError, match="yeniden başladı"):
        jobs.wait_job(cfg, job["id"], poll=0.01)


@needs_ffmpeg
def test_joining_jobs_resume_after_restart(studio, fake):
    import core
    import jobs
    cfg = core.load_config()
    ok = _orphan(status="joining", mode="ref", kind="video", width=128, height=72, seconds=1.5,
                 video={"filename": "h3s_x_00001.mp4", "subfolder": "", "type": "output"},
                 audio={"filename": "h3s_x_00001.flac", "subfolder": "", "type": "output"})
    lost = _orphan(status="joining", mode="ref", kind="video")
    jobs.resume_joining(cfg)
    done = studio.wait_job(ok["id"])
    assert done["status"] == "done", done
    assert done["full_video"].endswith(".mp4")
    assert core.get_job(lost["id"])["status"] == "error"


OPENROUTER_SAMPLE = {"data": [
    {"id": "qwen/qwen3-vl-32b-instruct", "name": "Qwen: Qwen3 VL 32B Instruct", "context_length": 262144,
     "pricing": {"prompt": "0.00000015", "completion": "0.0000006"},
     "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]}},
    {"id": "meta-llama/llama-3.3-70b-instruct:free", "name": "Llama 3.3 70B (free)", "context_length": 65536,
     "pricing": {"prompt": "0", "completion": "0"},
     "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]}},
    {"id": "openrouter/auto", "name": "Auto Router", "context_length": 2000000,
     "pricing": {"prompt": "-1", "completion": "-1"},
     "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]}},
    {"id": "black-forest-labs/painter", "name": "Image only", "pricing": {"prompt": "0.000001"},
     "architecture": {"input_modalities": ["text"], "output_modalities": ["image"]}},
]}


def test_openrouter_models_prices_vision_and_cache(studio, monkeypatch):
    import core
    import rewriter
    calls = []
    monkeypatch.setattr(rewriter, "_models_cache", {})
    monkeypatch.setattr(rewriter, "http_json", lambda url, *a, **k: calls.append((url, k.get("headers"))) or OPENROUTER_SAMPLE)
    code, r = studio.get("/api/llm/models?provider=openrouter")
    assert code == 200, r
    assert calls[0][0] == "https://openrouter.ai/api/v1/models"
    by = {m["id"]: m for m in r["models"]}
    assert "black-forest-labs/painter" not in by  # no text output: useless as a rewriter
    q = by["qwen/qwen3-vl-32b-instruct"]
    assert q["prompt"] == pytest.approx(0.15) and q["completion"] == pytest.approx(0.6)
    assert q["vision"] is True and q["context_length"] == 262144 and q["name"].startswith("Qwen")
    free = by["meta-llama/llama-3.3-70b-instruct:free"]
    assert free["prompt"] == 0 and free["completion"] == 0 and free["vision"] is False
    assert by["openrouter/auto"]["prompt"] is None and by["openrouter/auto"]["completion"] is None
    assert r["cached"] is False
    code, r2 = studio.get("/api/llm/models?provider=openrouter")
    assert code == 200 and r2["cached"] is True and len(calls) == 1  # served from memory
    monkeypatch.setattr(rewriter, "MODELS_TTL", 0)
    studio.get("/api/llm/models?provider=openrouter")
    assert len(calls) == 2  # expired: fetched again
    # the stored key goes only to OpenRouter, as a Bearer header, and never back to the browser
    cfg = core.load_config()
    cfg["rewriter"]["openai"].update(api_key="SECRET-OR", base_url="https://openrouter.ai/api/v1")
    out = rewriter.llm_models(cfg, "openrouter", refresh=True)
    assert calls[-1][1] == {"Authorization": "Bearer SECRET-OR"} and "SECRET-OR" not in json.dumps(out)
    cfg["rewriter"]["openai"]["base_url"] = "https://api.openai.com/v1"
    rewriter.llm_models(cfg, "openrouter", refresh=True)
    assert calls[-1][1] == {}


def test_openrouter_models_offline_and_bad_provider(studio, monkeypatch):
    import rewriter

    def down(*a, **k):
        raise RuntimeError("Uç noktaya bağlanılamadı: timed out")
    monkeypatch.setattr(rewriter, "_models_cache", {})
    monkeypatch.setattr(rewriter, "http_json", down)
    code, err = studio.get("/api/llm/models?provider=openrouter")
    assert code == 400 and "OpenRouter model listesi alınamadı" in err["error"]
    code, err = studio.get("/api/llm/models?provider=gemini")
    assert code == 400 and "yalnız OpenRouter" in err["error"]
    # an expired list is still served when the refresh fails
    rewriter._models_cache["openrouter"] = {"t": 0, "models": [{"id": "x/y"}]}
    code, r = studio.get("/api/llm/models?provider=openrouter")
    assert code == 200 and r["stale"] is True and r["models"] == [{"id": "x/y"}]
