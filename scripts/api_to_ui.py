#!/usr/bin/env python3
"""ComfyUI API-format graph -> UI-format workflow converter (needs /object_info).

API format (what we queue) has no positions, no widget order and no links; the ComfyUI UI needs all of them.
This module rebuilds the UI format from the node definitions in /object_info.

CLI:
    python scripts/api_to_ui.py --object-info http://127.0.0.1:8188/object_info \
        --in workflows/api --out some/dir [--strict] [--install]

For every ``<name>.json`` in --in it writes ``<name>.json`` to --out. If ``<name>.note.md`` exists next to it,
its text becomes a MarkdownNote placed left of the graph (Turkish usage notes live there).
``--install`` writes through ``install_with_hashes`` so files the user edited are never overwritten.

Dynamic inputs (best effort, verified against the ComfyUI frontend conventions, not against every node):
  * autogrow groups, API keys like ``images.image_1`` / ``ref_images.ref_image_0`` -> one input slot per key,
    named exactly like the API key, typed from the group's template (or from the linked source output).
  * dynamic combo, API keys like ``mode`` + ``mode.width`` -> the combo is a widget, the selected option's
    sub-inputs follow it as widgets/slots named ``mode.<child>`` in option order.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

WIDGET_TYPES = {"INT", "FLOAT", "STRING", "BOOLEAN", "COMBO"}
AUTOGROW = "COMFY_AUTOGROW_V3"
DYNCOMBO = "COMFY_DYNAMICCOMBO_V3"
BIG_NODES = {"SaveImage", "LoadImage", "PreviewImage", "SaveVideo", "LoadVideo", "SaveAudio", "PreviewAudio"}
NOTE_COLOR, NOTE_BG = "#2b3340", "#3a4556"  # steel blue-grey, no warm tones


def is_link(v) -> bool:
    return isinstance(v, list) and len(v) == 2 and isinstance(v[0], (str, int)) and isinstance(v[1], int)


def _opts(spec) -> dict:
    return spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}


def _is_widget_type(typ) -> bool:
    return isinstance(typ, list) or typ in WIDGET_TYPES


def ordered_spec(info: dict) -> list[tuple[str, list]]:
    """Inputs in the order the frontend creates them (input_order when the server provides it)."""
    inp = info.get("input", {})
    order = info.get("input_order")
    out = []
    for section in ("required", "optional"):
        items = inp.get(section, {})
        names = (order or {}).get(section) or list(items)
        out.extend((n, items[n]) for n in names if n in items)
        out.extend((n, s) for n, s in items.items() if n not in names)
    return out


def _template_inputs(spec) -> dict:
    """Child input specs of an autogrow template: {name: spec}."""
    tpl = _opts(spec).get("template") or {}
    inner = tpl.get("input", tpl)
    merged = {}
    for section in ("required", "optional"):
        merged.update(inner.get(section, {}))
    return merged


def _combo_children(spec, key) -> list[tuple[str, list]]:
    for opt in _opts(spec).get("options", []):
        if isinstance(opt, dict) and opt.get("key") == key:
            inner = opt.get("inputs", {})
            return [(n, s) for sec in ("required", "optional") for n, s in inner.get(sec, {}).items()]
    return []


def check_nodes(prompt: dict, oi: dict) -> list[str]:
    """Self-check: class types missing from /object_info (empty list = all present)."""
    return sorted({n["class_type"] for n in prompt.values() if n["class_type"] not in oi})


def combo_warnings(prompt: dict, oi: dict) -> list[str]:
    """Soft check: combo values that are not offered by the server (usually a missing model file)."""
    warns = []
    for k, node in prompt.items():
        info = oi.get(node["class_type"])
        if not info:
            continue
        for name, spec in ordered_spec(info):
            if isinstance(spec[0], list):
                val = node["inputs"].get(name)
                if val is not None and not is_link(val) and spec[0] and val not in spec[0]:
                    warns.append(f"{node['class_type']}[{k}].{name} = {val!r} not in server list")
    return warns


def note_node(text: str, nid: int, pos=(-480, 0), size=(460, 360)) -> dict:
    return {"id": nid, "type": "MarkdownNote", "pos": list(pos), "size": list(size), "flags": {}, "order": 0, "mode": 0,
            "inputs": [], "outputs": [], "properties": {}, "widgets_values": [text],
            "color": NOTE_COLOR, "bgcolor": NOTE_BG}


def api_to_ui(prompt: dict, oi: dict, note: str | None = None, titles: dict | None = None) -> dict:
    """Convert one API graph. Layout = left-to-right layers by dependency depth."""
    missing = check_nodes(prompt, oi)
    if missing:
        raise KeyError("node types missing from object_info: " + ", ".join(missing))
    ids = {k: i + 1 for i, k in enumerate(prompt)}
    depth: dict[str, int] = {}

    def d(k, stack=()):
        if k not in depth:
            if k in stack:  # cycles do not exist in valid API graphs; stay safe anyway
                return 0
            ups = [v[0] for v in prompt[k]["inputs"].values() if is_link(v) and str(v[0]) in prompt]
            depth[k] = 1 + max((d(str(u), stack + (k,)) for u in ups), default=-1)
        return depth[k]

    for k in prompt:
        d(k)

    nodes: dict[str, dict] = {}
    col_y: dict[int, int] = {}
    for k, node in prompt.items():
        info = oi[node["class_type"]]
        api_in = node["inputs"]
        inputs, widgets, used = [], [], set()

        def add_one(name, spec, label=None):
            """Append one input (slot and/or widget) in frontend order."""
            typ = spec[0]
            opts = _opts(spec)
            is_widget = _is_widget_type(typ)
            val = api_in.get(name)
            used.add(name)
            if is_link(val):
                slot = {"name": name, "type": "*" if isinstance(typ, list) else typ, "link": None, "_src": [str(val[0]), val[1]]}
                if is_widget:
                    slot["widget"] = {"name": name}
                inputs.append(slot)
                if is_widget:
                    widgets.append(opts.get("default"))
            elif is_widget:
                widgets.append(val if val is not None else opts.get("default", (typ[0] if isinstance(typ, list) and typ else None)))
            else:
                inputs.append({"name": name, "type": typ, "link": None})
            if is_widget and typ == "INT" and (opts.get("control_after_generate") or name in ("seed", "noise_seed")):
                widgets.append("randomize")
            if opts.get("image_upload"):
                widgets.append("image")

        for name, spec in ordered_spec(info):
            typ = spec[0]
            if typ == AUTOGROW:
                tpl = _template_inputs(spec)
                kids = [kk for kk in api_in if kk.startswith(name + ".")]
                for kk in kids:
                    base = kk.split(".", 1)[1]
                    child = next((s for tn, s in tpl.items() if base.startswith(tn)), None)
                    val = api_in[kk]
                    if child is None:  # no template (older server): infer the slot type from the link source
                        src = prompt.get(str(val[0])) if is_link(val) else None
                        stype = "IMAGE"
                        if src:
                            oo = oi[src["class_type"]]["output"]
                            stype = oo[val[1]] if val[1] < len(oo) else "*"
                        child = [stype, {}]
                    add_one(kk, child)
            elif typ == DYNCOMBO:
                add_one(name, ["COMBO", {"default": api_in.get(name)}])
                for cn, cs in _combo_children(spec, api_in.get(name)):
                    add_one(f"{name}.{cn}", cs)
            else:
                add_one(name, spec)
        # keys the server spec does not know (dynamic extras): keep links as slots so the graph stays connected
        for kk, val in api_in.items():
            if kk not in used and is_link(val):
                src = prompt.get(str(val[0]))
                stype = oi[src["class_type"]]["output"][val[1]] if src else "*"
                inputs.append({"name": kk, "type": stype, "link": None, "_src": [str(val[0]), val[1]]})

        names = info.get("output_name") or info["output"]
        outs = [{"name": n, "type": t, "links": []} for n, t in zip(names, info["output"])]
        dep = depth[k]
        y = col_y.get(dep, 0)
        h = 60 + 26 * (len(widgets) + len(inputs)) + (300 if node["class_type"] in BIG_NODES else 0)
        col_y[dep] = y + h + 40
        nodes[k] = {"id": ids[k], "type": node["class_type"], "pos": [dep * 380, y], "size": [340, h], "flags": {},
                    "order": dep, "mode": 0, "inputs": inputs, "outputs": outs,
                    "properties": {"Node name for S&R": node["class_type"]}, "widgets_values": widgets}
        title = (titles or {}).get(k) or (node.get("_meta") or {}).get("title")
        if title:
            nodes[k]["title"] = title

    links, lid = [], 0
    for n in nodes.values():
        for slot, inp in enumerate(n["inputs"]):
            src = inp.pop("_src", None)
            if not src:
                continue
            o = nodes[src[0]]
            lid += 1
            otype = o["outputs"][src[1]]["type"]
            links.append([lid, o["id"], src[1], n["id"], slot, otype])
            inp["link"] = lid
            o["outputs"][src[1]]["links"].append(lid)
            if inp["type"] == "*":
                inp["type"] = otype
    nl = list(nodes.values())
    if note:
        ys = [n["pos"][1] for n in nl] or [0]
        nl.append(note_node(note, len(nl) + 1, pos=(-500, min(ys))))
    return {"last_node_id": len(nl), "last_link_id": lid, "nodes": nl, "links": links, "groups": [], "config": {},
            "extra": {"h3studio": True}, "version": 0.4}


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def install_with_hashes(files: dict[str, str], dest: Path, state_name: str = ".h3studio_hashes.json") -> dict:
    """Write {filename: json_text} into dest without clobbering user edits.

    A file is (re)written only if it is missing, or if its current content still equals the hash we stored when we
    last wrote it (= the user never touched it). Returns {"new": [...], "updated": [...], "kept": [...]}.
    """
    dest.mkdir(parents=True, exist_ok=True)
    state_path = dest / state_name
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except Exception:
        state = {}
    res = {"new": [], "updated": [], "kept": []}
    for name, text in files.items():
        f = dest / name
        if not f.exists():
            f.write_text(text, encoding="utf-8")
            state[name] = sha(text)
            res["new"].append(name)
        elif sha(f.read_text(encoding="utf-8")) == state.get(name):
            if state[name] != sha(text):
                f.write_text(text, encoding="utf-8")
                state[name] = sha(text)
                res["updated"].append(name)
        else:
            res["kept"].append(name)  # user edited it, or it predates the hash file
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


def load_object_info(src: str) -> dict:
    if src.startswith(("http://", "https://")):
        with urllib.request.urlopen(src, timeout=60) as r:
            return json.load(r)
    return json.loads(Path(src).read_text(encoding="utf-8"))


def convert_dir(in_dir: Path, oi: dict, strict: bool = False) -> tuple[dict[str, str], list[str]]:
    """Convert every API graph in in_dir. Returns ({filename: ui_json_text}, problems)."""
    out, problems = {}, []
    for f in sorted(in_dir.glob("*.json")):
        if f.name.endswith(".note.json"):
            continue
        prompt = json.loads(f.read_text(encoding="utf-8"))
        if "prompt" in prompt and isinstance(prompt["prompt"], dict):  # tolerate {"prompt": {...}} wrappers
            prompt = prompt["prompt"]
        missing = check_nodes(prompt, oi)
        if missing:
            problems.append(f"{f.name}: missing nodes {missing}")
            continue
        # placeholder inputs (h3s_example_*) are expected: the user picks their own files in ComfyUI
        warns = [w for w in combo_warnings(prompt, oi) if "'h3s_example_" not in w]
        if strict:
            problems.extend(f"{f.name}: warning {w}" for w in warns)
        elif warns:
            print(f"  ! {f.name}: {len(warns)} model listede yok (o grubu ② hücresinde indirmedin): "
                  + ", ".join(w.split(" = ")[-1].split(" not in")[0] for w in warns)[:160])
        note_f = f.with_name(f.stem + ".note.md")
        note = note_f.read_text(encoding="utf-8") if note_f.is_file() else None
        out[f.name] = json.dumps(api_to_ui(prompt, oi, note), ensure_ascii=False, indent=1)
    return out, problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--object-info", required=True, help="URL of ComfyUI /object_info or a saved JSON file")
    ap.add_argument("--in", dest="in_dir", required=True, type=Path, help="folder with API-format graphs")
    ap.add_argument("--out", required=True, type=Path, help="output folder for UI workflows")
    ap.add_argument("--strict", action="store_true", help="treat combo-value warnings as errors")
    ap.add_argument("--install", action="store_true", help="never overwrite files the user changed (hash file)")
    a = ap.parse_args(argv)
    oi = load_object_info(a.object_info)
    files, problems = convert_dir(a.in_dir, oi, a.strict)
    if a.install:
        res = install_with_hashes(files, a.out)
        print({k: len(v) for k, v in res.items()})
    else:
        a.out.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            (a.out / name).write_text(text, encoding="utf-8")
    print(f"{len(files)} workflow(s) converted -> {a.out}")
    for p in problems:
        print("PROBLEM:", p, file=sys.stderr)
    return 2 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
