"""Film Ajanı: plan parsing (shotlist JSON), contract checks, prompt rendering, storyboard approve / regenerate,
the full pipeline with join, default template, revise."""
import copy
import json
import shutil
import time

import pytest

import film

SHOTLIST = {
    "title": "Çatı Katı",
    "logline": "Ayşe gece çatıda bir mektup okur.",
    "characters": [{"id": "C1", "name": "Ayşe", "ref": "Görsel1",
                    "anchor": "late 20s, long black hair, black satin slip dress, thin gold chain"}],
    "scenes": [
        {"number": 1, "description": "Ayşe çatıya çıkar.", "location": "Istanbul rooftop, night, light wind",
         "prompts": [{"seconds": 10, "characters": ["C1"], "refs": ["Görsel1"],
                      "scene": "Ayşe stands at the parapet, back to camera; the city glows below.",
                      "cuts": [{"shot": "Wide static, 35mm, eye-level",
                                "action": "Ayşe steps to the parapet, wind lifting her hair, she exhales.",
                                "dialogue": []}],
                      "audio": "distant city hum, wind on the parapet", "end_state": "Ayşe at the parapet"}]},
        {"number": 2, "description": "Mektubu okur.", "location": "Istanbul rooftop, night",
         "prompts": [{"seconds": 12, "characters": ["C1"], "refs": ["Görsel1"],
                      "scene": "Ayşe sits on a crate under a string light, letter in hand.",
                      "cuts": [{"shot": "Medium, 50mm, slow push-in",
                                "action": "She unfolds the letter, eyes moving line by line.",
                                "dialogue": [{"who": "C1", "line": "Sonunda yazmışsın"}]},
                               {"shot": "Close-up, 85mm", "action": "Her jaw tightens, a single slow blink.",
                                "dialogue": []}],
                      "audio": "paper rustle, wind", "end_state": "letter lowered"},
                     {"seconds": 8, "characters": ["C1"], "refs": ["Görsel1"],
                      "scene": "Same crate, the letter on her knee.",
                      "cuts": [{"shot": "Close-up, 85mm, static", "action": "She looks out over the city, a faint smile.",
                                "dialogue": []}],
                      "audio": "wind, a far ferry horn", "end_state": "smiling at the city"}]}]}


def _plan(studio, fake, template="shotlist", reply=SHOTLIST, options=None, seconds=30):
    img = studio.upload("ayse.png")
    fake.chat_reply = lambda p: json.dumps(reply, ensure_ascii=False)
    code, run = studio.post("/api/film/plan", {"template": template, "idea": "Ayşe gece çatıda mektup okur",
                                               "tray": [{"id": img["id"]}], "seconds": seconds, "planner": "openai",
                                               "options": options or {}})
    assert code == 200, run
    return run, img


def _wait_run(studio, run_id, statuses=("done", "error", "waiting_approval", "stopped"), timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        _, run = studio.get(f"/api/film/run?id={run_id}")
        if run["status"] in statuses:
            return run
        time.sleep(0.1)
    raise AssertionError(run["status"])


def test_shotlist_plan_parsing(studio, fake):
    run, _ = _plan(studio, fake)
    assert run["status"] == "planned" and run["title"] == "Çatı Katı"
    assert [s["id"] for s in run["shots"]] == ["1", "2a", "2b"]
    assert sum(s["seconds"] for s in run["shots"]) == 30
    text = run["shots"][1]["text"]
    assert text.startswith("Style: Photorealistic")
    for part in ("Characters:", "AYŞE (@Görsel1)", "Scene:", "CUT 1 — Medium, 50mm, slow push-in:", "CUT 2",
                 'AYŞE says: "Sonunda yazmışsın."', "overall_soundscape: paper rustle, wind", "non_diegetic_music: N/A"):
        assert part in text, part
    assert "It continues directly from: Ayşe at the parapet" in text
    assert run["stages"][0]["status"] == "done"
    assert len(fake.chat_calls) == 1


def test_contract_fixes_and_correction_round(studio, fake):
    bad = copy.deepcopy(SHOTLIST)
    bad["scenes"][0]["prompts"][0]["seconds"] = 40          # clamped to 15
    bad["scenes"][1]["prompts"][0]["refs"] = ["Görsel9"]     # unknown label -> correction round
    run, _ = _plan(studio, fake, reply=bad)
    assert len(fake.chat_calls) == 2  # one correction call
    assert run["plan_meta"]["rounds"] == 2
    assert all(5 <= s["seconds"] <= 15 for s in run["shots"])
    assert sum(s["seconds"] for s in run["shots"]) == 30


def test_check_shotlist_unit():
    plan = copy.deepcopy(SHOTLIST)
    plan["scenes"][1]["prompts"][0]["cuts"][0]["dialogue"] = [{"who": "C1", "line": "söz " * 80}]
    _, errors, fixes = film.check_shotlist(plan, ["Görsel1"], 30)
    assert any("diyalog" in e for e in errors)
    _, errors, _ = film.check_shotlist({"scenes": []}, [], 30)
    assert errors


def test_default_template(studio, fake):
    contract = {"title": "Kısa", "logline": "x", "bible": {"characters": [{"ref": "Görsel1", "name": "Ayşe", "look": "black dress"}],
                                                          "location": "rooftop at night", "style": "photoreal"},
                "segments": [{"seconds": 10, "refs": ["Görsel1"], "action": "Ayşe walks to the parapet slowly.",
                              "dialogue": [], "sound": "wind", "end_state": "at the parapet"},
                             {"seconds": 10, "refs": ["Görsel1"], "action": "She reads the letter in the wind.",
                              "dialogue": [{"who": "Ayşe", "line": "Geldin"}], "sound": "paper", "end_state": "reading"}]}
    run, _ = _plan(studio, fake, template="default", reply=contract, seconds=20)
    assert [s["id"] for s in run["shots"]] == ["1", "2"]
    assert "AYŞE (@Görsel1)" in run["shots"][1]["text"] and 'says: "Geldin."' in run["shots"][1]["text"]


def test_default_template_limit(studio, fake):
    img = studio.upload("x.png")
    code, err = studio.post("/api/film/plan", {"template": "default", "idea": "x", "tray": [{"id": img["id"]}],
                                               "seconds": 90, "planner": "openai"})
    assert code == 400 and "60" in err["error"]


def test_storyboard_approve_and_regenerate(studio, fake):
    run, _ = _plan(studio, fake, options={"keyframes": True, "storyboard": True, "keyframe_use": "first_frame",
                                          "character_sheet": True, "transition": "cut", "rewrite": False})
    code, run = studio.post("/api/film/start", {"run_id": run["id"]})
    assert code == 200, run
    run = _wait_run(studio, run["id"])
    assert run["status"] == "waiting_approval", run.get("error")
    stages = {s["id"]: s["status"] for s in run["stages"]}
    assert stages["character_sheet"] == "done" and stages["keyframes"] == "done"
    assert stages["storyboard_approval"] == "running"
    assert all(s["frame"]["asset"] and not s["frame"]["approved"] for s in run["shots"])
    old = run["shots"][1]["frame"]["asset"]
    code, run2 = studio.post("/api/film/regen_frame", {"run_id": run["id"], "shot": "2a"})
    assert code == 200, run2
    run = _wait_run(studio, run["id"])
    assert run["status"] == "waiting_approval"
    assert run["shots"][1]["frame"]["asset"] != old
    assert run["shots"][0]["frame"]["asset"]  # untouched frames are kept
    for s in run["shots"][:-1]:
        code, r = studio.post("/api/film/approve", {"run_id": run["id"], "shot": s["id"], "approve": True})
        assert code == 200 and r["status"] == "waiting_approval"
    if not shutil.which("ffmpeg"):
        return
    pytest.importorskip("av")
    code, r = studio.post("/api/film/approve", {"run_id": run["id"], "shot": run["shots"][-1]["id"], "approve": True})
    run = _wait_run(studio, run["id"], statuses=("done", "error"))
    assert run["status"] == "done", run.get("error")
    # first_frame keyframes -> I2VA shots
    _, jobs = studio.get("/api/jobs")
    shot_jobs = [j for j in jobs if j.get("kind") == "film_shot" and j.get("mode") != "image"]
    assert shot_jobs and all(j["task"] == "I2VA" for j in shot_jobs)
    assert run["final"]["url"].endswith(".mp4")
    assert all(s["status"] == "done" for s in run["shots"])


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_pipeline_extend_transition_and_join(studio, fake):
    pytest.importorskip("av")
    run, _ = _plan(studio, fake, options={"transition": "auto", "rewrite": False, "music": "whole_film",
                                          "audio_level": True})
    code, run = studio.post("/api/film/start", {"run_id": run["id"]})
    run = _wait_run(studio, run["id"], statuses=("done", "error"))
    assert run["status"] == "done", run.get("error")
    assert [s.get("transition") for s in run["shots"]] == ["cut", "cut", "extend"]
    assert run["shots"][2]["video"]["extended"] is True
    assert run["final"]["audio_url"].endswith(".flac")
    assert {s["status"] for s in run["stages"]} <= {"done", "skipped"}


def test_revise_keeps_unchanged_shots(studio, fake):
    run, _ = _plan(studio, fake)
    rid = run["id"]

    def mark(r):
        for s in r["shots"]:
            s["status"], s["video"] = "done", {"job": "x", "asset": "y"}
    film.mutate(rid, mark)
    changed = copy.deepcopy(SHOTLIST)
    changed["scenes"][1]["prompts"][1]["cuts"][0]["action"] = "She folds the letter and stands up slowly."
    fake.chat_reply = lambda p: json.dumps(changed, ensure_ascii=False)
    code, run = studio.post("/api/film/revise", {"run_id": rid, "text": "son çekimde ayağa kalksın"})
    assert code == 200, run
    by = {s["id"]: s for s in run["shots"]}
    assert by["1"]["status"] == "done" and by["2a"]["status"] == "done"
    assert by["2b"]["status"] == "waiting" and by["2b"]["video"] is None
    assert "REVISE" not in json.dumps(fake.chat_calls[-1][1]) and "son çekimde" in json.dumps(
        fake.chat_calls[-1][1], ensure_ascii=False)


def test_runs_list_and_stop(studio, fake):
    run, _ = _plan(studio, fake)
    code, runs = studio.get("/api/film/runs")
    assert any(r["id"] == run["id"] for r in runs)
    code, r = studio.post("/api/film/stop", {"run_id": run["id"]})
    assert code == 200


def test_revise_drops_extension_of_a_changed_shot(studio, fake):
    run, _ = _plan(studio, fake)
    rid = run["id"]

    def mark(r):
        for s in r["shots"]:
            s["status"], s["video"] = "done", {"job": "x", "asset": "y", "extended": s["id"] == "2b"}
    film.mutate(rid, mark)
    changed = copy.deepcopy(SHOTLIST)
    changed["scenes"][1]["prompts"][0]["cuts"][0]["action"] = "She tears the envelope open with shaking hands."
    fake.chat_reply = lambda p: json.dumps(changed, ensure_ascii=False)
    code, run = studio.post("/api/film/revise", {"run_id": rid, "text": "zarfı yırtarak açsın"})
    assert code == 200, run
    by = {s["id"]: s for s in run["shots"]}
    assert by["1"]["status"] == "done" and by["1"]["video"]
    assert by["2a"]["status"] == "waiting" and by["2a"]["video"] is None
    assert by["2b"]["status"] == "waiting" and by["2b"]["video"] is None  # it extended the old 2a clip


def test_planning_runs_after_restart_and_stop(studio, fake):
    run, _ = _plan(studio, fake)
    film.mutate(run["id"], lambda r: r.update(status="planning"))
    code, r = studio.post("/api/film/stop", {"run_id": run["id"]})
    assert code == 200 and r["status"] == "stopped"
    film.mutate(run["id"], lambda r: r.update(status="planning"))
    film.fail_planning()
    r = film.load_run(run["id"])
    assert r["status"] == "error" and r["error"] == "Planlama yarıda kaldı"


@pytest.mark.parametrize("stored", ["done", "unknown"])
def test_character_sheet_resumes_from_stored_job(studio, fake, stored):
    run, _ = _plan(studio, fake, options={"character_sheet": True, "rewrite": False, "transition": "cut"})
    if stored == "done":
        code, job = studio.post("/api/generate", {"mode": "image", "prompt": "karakter sayfası"})
        assert studio.wait_job(job["id"])["status"] == "done"
        jid = job["id"]
    else:
        jid = "deadbeef0000"
    film.mutate(run["id"], lambda r: r.update(character_sheet={"job": jid}))
    code, r = studio.post("/api/film/start", {"run_id": run["id"]})
    assert code == 200, r
    r = _wait_run(studio, run["id"], statuses=("done", "error"))
    sheet = r["character_sheet"]
    assert sheet.get("asset"), r.get("error")
    assert (sheet["job"] == jid) is (stored == "done")
    assert {s["id"]: s["status"] for s in r["stages"]}["character_sheet"] == "done"


def test_whole_film_music_is_never_lost():
    seg = {"seconds": 15, "refs": [], "action": "She runs along the pier toward the ferry, camera tracking beside her.",
           "dialogue": [], "sound": "rain", "end_state": "She stands on the deck."}
    plan = {"title": "t", "bible": {"characters": [], "location": "pier", "style": "film"}, "segments": [dict(seg), dict(seg)]}
    _, errors, _ = film.check_default(copy.deepcopy(plan), [], 30, music="whole_film")
    assert any("music" in e for e in errors)  # first round: ask the planner
    fixed, errors, fixes = film.check_default(copy.deepcopy(plan), [], 30, music="whole_film", final=True)
    assert fixed["music"] == film.MUSIC_FALLBACK and not any("music" in e for e in errors) and fixes
    _, errors, _ = film.check_default(copy.deepcopy(plan), [], 30)  # music off: nothing to ask
    assert not any("music" in e for e in errors)
    plan["music"] = "slow piano"
    plan["segments"][1]["music"] = "strings swell"
    unified = film.default_to_shotlist(plan)
    assert unified["music"] == "slow piano" and unified["scenes"][1]["music"] == "strings swell"


def test_default_template_asks_for_music_only_when_chosen():
    run = {"options": dict(film.DEFAULT_OPTIONS, music="whole_film"), "images": [], "seconds": 30, "template": "default"}
    assert '"music": "one music description for the whole film"' in film.planner_system(run)
    run["options"]["music"] = "none"
    assert '"music"' not in film.planner_system(run)
