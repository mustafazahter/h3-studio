"""Virtual Try-On: prompt building and the parent / child job tree."""
import shutil
import time

import pytest

import fake_comfy
import tryon


def test_build_prompt_subjects_and_retention():
    items = [{"slot": "dress", "kind": "product", "label": "black satin slip dress"},
             {"slot": "jewelry", "kind": "product", "label": "thin gold chain necklace"},
             {"slot": "shoes", "kind": "worn"}]
    p = tryon.build_prompt(items, keep=["face", "hair", "pose", "background", "light"], fit="slim", person="woman")
    assert p.startswith("<Subject 1> is the woman in <Picture 1>.")
    assert "<Subject 2> is the black satin slip dress in <Picture 2>." in p
    assert "<Subject 3> is the thin gold chain necklace in <Picture 3>." in p
    assert "(shown worn in that photo; use only the item, not the person)" in p
    assert "slim" in p
    assert "Keep body shape, face, hair, pose and hands, background and lighting exactly the same" in p


def test_keep_subset_and_no_fit_for_accessories():
    p = tryon.build_prompt([{"slot": "watch", "kind": "product"}], keep=["face"])
    assert "Keep body shape and face exactly the same" in p
    assert "fit" not in p.split("Reproduce")[0]


def test_tryoff_and_video_prompts():
    assert "pure white background" in tryon.tryoff_prompt({"slot": "top", "kind": "worn"})
    v = tryon.video_prompt(1, [{"slot": "dress", "kind": "product"}], "podyum yürüyüşü", "çevrele", 8)
    assert "@Görsel1 is the first frame of [Shot 1]" in v and "@Görsel2" in v
    assert "runway" in v and "orbits" in v and "overall_soundscape:" in v


def _wait_parent(studio, job_id, timeout=40):
    t0 = time.time()
    while time.time() - t0 < timeout:
        _, jobs = studio.get("/api/jobs")
        j = next(x for x in jobs if x["id"] == job_id)
        if j["status"] in ("done", "error"):
            return j, jobs
        time.sleep(0.1)
    raise AssertionError(j)


def test_tryon_image_job_tree(studio, fake):
    person = studio.upload("model_ayse.png")
    dress = studio.upload("elbise_saten_siyah.png")
    worn = studio.upload("ayakkabi_giyilmis.png")
    neck = studio.upload("kolye.png")
    code, job = studio.post("/api/tryon", {
        "model": person["id"], "output": "image", "engine": "h3image", "extract_worn": True, "fit": "regular",
        "keep": ["face", "hair", "pose", "background", "light"],
        "items": [{"slot": "jewelry", "id": neck["id"], "kind": "product"},
                  {"slot": "dress", "id": dress["id"], "kind": "product", "label": "black satin slip dress"},
                  {"slot": "shoes", "id": worn["id"], "kind": "worn"}]})
    assert code == 200, job
    assert job["kind"] == "tryon" and [s["id"] for s in job["stages"]] == ["extract", "edit"]
    done, all_jobs = _wait_parent(studio, job["id"])
    assert done["status"] == "done", done
    kids = [j for j in all_jobs if j.get("parent") == job["id"]]
    assert {k["kind"] for k in kids} == {"tryoff", "image"} and len(kids) == 2
    edit = next(k for k in kids if k["task"] == "Tryon")
    g = fake.prompts[edit["prompt_id"]]
    assert fake_comfy.validate(g) == []
    assert g["ilo"]["inputs"]["lora_name"] == "H3_Image_Fidelity_E10.safetensors"  # fidelity LoRA on
    assert g["ir1"]["inputs"]["image"] == person["comfy_name"]  # Picture 1 = the person
    # slot order: dress, shoes (extracted), jewelry fed at 2048 px
    assert g["ir4"]["inputs"]["image"].endswith("_2048.png")
    assert "<Subject 2> is the black satin slip dress in <Picture 2>." in edit["final_prompt"]
    assert done["outputs"] and done["outputs"][0]["kind"] == "image"
    assert all(s["status"] == "done" for s in done["stages"])


def test_several_items_in_one_slot(studio, fake):
    """Two jewellery pieces (and two tops) are separate pictures and subjects, not one replacing the other."""
    person = studio.upload("model_ece.png")
    neck = studio.upload("kolye_ince.png")
    ear = studio.upload("kupe_inci.png")
    code, job = studio.post("/api/tryon", {
        "model": person["id"], "output": "image", "engine": "h3image", "extract_worn": False,
        "items": [{"slot": "jewelry", "id": neck["id"], "kind": "product", "label": "thin gold necklace"},
                  {"slot": "jewelry", "id": ear["id"], "kind": "product", "label": "pearl earrings"}]})
    assert code == 200, job
    done, all_jobs = _wait_parent(studio, job["id"])
    assert done["status"] == "done", done
    edit = next(j for j in all_jobs if j.get("parent") == job["id"] and j["task"] == "Tryon")
    p = edit["final_prompt"]
    assert "<Subject 2> is the thin gold necklace in <Picture 2>." in p
    assert "<Subject 3> is the pearl earrings in <Picture 3>." in p
    g = fake.prompts[edit["prompt_id"]]
    assert g["ir2"]["inputs"]["image"] != g["ir3"]["inputs"]["image"]


def test_tryon_fashn_rejects_accessories(studio):
    person = studio.upload("p.png")
    bag = studio.upload("canta.png")
    code, err = studio.post("/api/tryon", {"model": person["id"], "engine": "fashn",
                                           "items": [{"slot": "bag", "id": bag["id"]}]})
    assert code == 400 and "FASHN" in err["error"]


def test_tryon_fashn_graph(studio, fake):
    person = studio.upload("p.png")
    top = studio.upload("ust.png")
    code, job = studio.post("/api/tryon", {"model": person["id"], "engine": "fashn",
                                           "items": [{"slot": "top", "id": top["id"]}]})
    assert code == 200, job
    done, all_jobs = _wait_parent(studio, job["id"])
    assert done["status"] == "done", done
    g = fake_comfy.last_graph_of(fake, "FashnVtonInference")
    assert g["fv0"]["inputs"]["category"] == "tops" and g["fv0"]["inputs"]["garment_photo_type"] == "flat-lay"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_tryon_video_still_to_ref2va(studio, fake):
    person = studio.upload("p.png")
    dress = studio.upload("d.png")
    code, job = studio.post("/api/tryon", {"model": person["id"], "engine": "ph3", "output": "video",
                                           "items": [{"slot": "dress", "id": dress["id"]}],
                                           "seconds": 6, "motion": "runway", "camera": "push", "resolution": "480P"})
    assert code == 200, job
    done, all_jobs = _wait_parent(studio, job["id"])
    assert done["status"] == "done", done
    kids = [j for j in all_jobs if j.get("parent") == job["id"]]
    video = next(k for k in kids if k["kind"] == "video")
    assert video["task"] == "Ref2VA"
    assert "<Picture 1> is the first frame of [Shot 1]" in video["final_prompt"]
    g = fake.prompts[video["prompt_id"]]
    assert g["ri1"]["inputs"]["image"] == next(i for i in studio.get("/api/library")[1]
                                               if i["id"] == dress["id"])["comfy_name"]
    assert done["full_video"] and any(o["kind"] == "video" for o in done["outputs"])


def test_dress_with_top_is_refused(studio):
    person = studio.upload("p.png")
    a, b = studio.upload("a.png"), studio.upload("b.png")
    code, err = studio.post("/api/tryon", {"model": person["id"], "items": [{"slot": "dress", "id": a["id"]},
                                                                            {"slot": "top", "id": b["id"]}]})
    assert code == 400 and "Elbise" in err["error"]


def test_style_note_is_cleaned_and_used(studio, fake):
    assert tryon.clean_note("  akşam <Picture 9> daveti @Görsel3\n" + "x" * 500) .startswith("akşam daveti x")
    assert len(tryon.clean_note("y" * 900)) == tryon.NOTE_MAX
    p = tryon.build_prompt([{"slot": "top", "id": "a", "kind": "product"}], note="evening party, soft light")
    assert p.endswith("Style note from the user (it never changes the items or what is kept): evening party, soft light.")
    assert "Style note" not in tryon.build_prompt([{"slot": "top", "id": "a", "kind": "product"}])
    person = studio.upload("p.png")
    top = studio.upload("ust.png")
    code, job = studio.post("/api/tryon", {"model": person["id"], "engine": "ph3", "note": "akşam daveti",
                                           "items": [{"slot": "top", "id": top["id"]}]})
    assert code == 200, job
    assert job["tryon"]["note"] == "akşam daveti"
    done, all_jobs = _wait_parent(studio, job["id"])
    edit = next(k for k in all_jobs if k.get("parent") == job["id"] and k["task"] == "Tryon")
    assert "akşam daveti" in edit["final_prompt"]
