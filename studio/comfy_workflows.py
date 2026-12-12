"""Run ComfyUI workflows as they are: the ready-made graphs in workflows/api/ or a raw API-format graph.

Simple overrides are applied before queueing (prompt text, seed, LoadImage / LoadVideo / LoadAudio files from library
assets, and explicit {node_id: {input: value}} edits); the job is tracked like any other (kind "workflow") and its
outputs are every file the graph saved. Used by the MCP gateway (studio/mcp_gateway.py).
"""
import copy
import json
import re

import core
import graphs
import jobs
from core import UserError

WORKFLOWS_DIR = core.ROOT.parent / "workflows" / "api"
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-]{0,79}")
MAX_NODES = 500
# Nodes that carry the main positive prompt in an input called "prompt" (H3 conditioning, Ref2VA, I2VA ...).
# Rewriter / preview nodes also have "prompt" or "text" inputs but are not the picture's prompt.
NOT_PROMPT_CLASSES = {"TextGenerate", "TextGenerateV2", "PreviewAny"}
TEXT_ENCODERS = {"CLIPTextEncode", "CLIPTextEncodeFlux", "CLIPTextEncodeSD3", "TextEncodeQwenImageEdit"}
LOADERS = (("images", "LoadImage", "image", "image"), ("videos", "LoadVideo", "file", "video"),
           ("audios", "LoadAudio", "audio", "audio"))


def _title(node):
    return str((node.get("_meta") or {}).get("title") or "")


def _negative(nid, node):
    s = (str(nid) + " " + _title(node)).lower()
    return "neg" in s


def prompt_nodes(graph):
    """Node ids whose literal prompt text the `prompt` override replaces."""
    out = []
    for nid, node in graph.items():
        cls, inputs = node.get("class_type"), node.get("inputs") or {}
        if cls in NOT_PROMPT_CLASSES or _negative(nid, node):
            continue
        if isinstance(inputs.get("prompt"), str):
            out.append(nid)
        elif cls in TEXT_ENCODERS and isinstance(inputs.get("text"), str):
            out.append(nid)
    return out


def seed_nodes(graph):
    return [nid for nid, node in graph.items()
            if any(isinstance((node.get("inputs") or {}).get(k), int) for k in ("seed", "noise_seed"))]


def describe(graph):
    """What a graph offers to the overrides."""
    out = {"nodes": len(graph), "prompt_nodes": prompt_nodes(graph), "seed_nodes": seed_nodes(graph)}
    for key, cls, _, _ in LOADERS:
        out[key] = [nid for nid, n in graph.items() if n.get("class_type") == cls]
    return out


def _note(path):
    note = path.parent / (path.stem + ".note.md")
    if not note.is_file():
        return "", ""
    text = note.read_text(encoding="utf-8").strip()
    first = text.splitlines()[0] if text else ""
    return first.lstrip("# ").strip(), text


def list_workflows():
    out = []
    for p in sorted(WORKFLOWS_DIR.glob("*.json")) if WORKFLOWS_DIR.is_dir() else []:
        try:
            graph = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
        title, note = _note(p)
        out.append({"name": p.stem, "title": title or p.stem, "note": note, "inputs": describe(graph)})
    return out


def load_workflow(name):
    if not NAME_RE.fullmatch(name or "") or ".." in name:
        raise UserError("Geçersiz iş akışı adı")
    path = WORKFLOWS_DIR / f"{name}.json"
    if not path.is_file():
        raise UserError(f"İş akışı bulunamadı: {name}")
    return json.loads(path.read_text(encoding="utf-8"))


def check_graph(graph):
    """A ComfyUI API-format graph: {node_id: {"class_type": str, "inputs": {...}}}."""
    if isinstance(graph, dict) and isinstance(graph.get("nodes"), list):
        raise UserError("Bu ComfyUI arayüz biçimi; API biçimi gerekli (ComfyUI: Workflow → Export (API))")
    if not isinstance(graph, dict) or not graph:
        raise UserError("İş akışı boş veya geçersiz")
    if len(graph) > MAX_NODES:
        raise UserError(f"İş akışında en fazla {MAX_NODES} düğüm olabilir")
    for nid, node in graph.items():
        if not isinstance(node, dict) or not isinstance(node.get("class_type"), str) \
                or not isinstance(node.get("inputs", {}), dict):
            raise UserError(f"Düğüm {nid}: class_type ve inputs gerekli")
        node.setdefault("inputs", {})


def _value_ok(v):
    if isinstance(v, (str, int, float, bool)) or v is None:
        return True
    return isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and isinstance(v[1], int)


def apply_overrides(cfg, graph, b, job_id):
    """Returns (new graph, list of changes). b: prompt, seed, images/videos/audios (asset ids), inputs."""
    g = copy.deepcopy(graph)
    changes = []
    prompt = b.get("prompt")
    if prompt is not None and str(prompt).strip():
        targets = prompt_nodes(g)
        if not targets:
            raise UserError("Bu iş akışında prompt alanı bulunamadı; 'inputs' ile düğüm ve alan adını ver")
        for nid in targets:
            key = "prompt" if isinstance(g[nid]["inputs"].get("prompt"), str) else "text"
            g[nid]["inputs"][key] = str(prompt)
            changes.append(f"{nid}.{key} = prompt")
    seed = b.get("seed")
    if seed is not None:
        try:
            seed = int(seed)
        except (TypeError, ValueError):
            raise UserError("Seed bir tam sayı olmalı")
        for nid in seed_nodes(g):
            for k in ("seed", "noise_seed"):
                if isinstance(g[nid]["inputs"].get(k), int):
                    g[nid]["inputs"][k] = seed
                    changes.append(f"{nid}.{k} = {seed}")
    for key, cls, field, kind in LOADERS:
        ids = b.get(key) or []
        if not isinstance(ids, list):
            raise UserError(f"{key} bir liste olmalı")
        targets = [nid for nid, n in g.items() if n["class_type"] == cls]
        if len(ids) > len(targets):
            raise UserError(f"Bu iş akışında {len(targets)} adet {cls} var, {len(ids)} dosya verildi")
        for nid, aid in zip(targets, ids):
            item = core.asset(str(aid))
            if item["kind"] != kind:
                raise UserError(f"{aid}: {cls} için {kind} dosyası gerekli")
            g[nid]["inputs"][field] = core.ensure_input(cfg, item)
            changes.append(f"{nid}.{field} = {item['comfy_name']}")
    extra = b.get("inputs") or {}
    if not isinstance(extra, dict):
        raise UserError("inputs {düğüm: {alan: değer}} biçiminde olmalı")
    for nid, vals in extra.items():
        if nid not in g:
            raise UserError(f"Düğüm bulunamadı: {nid}")
        if not isinstance(vals, dict):
            raise UserError(f"Düğüm {nid}: alanlar bir nesne olmalı")
        for k, v in vals.items():
            if not _value_ok(v):
                raise UserError(f"Düğüm {nid}.{k}: desteklenmeyen değer")
            g[nid]["inputs"][k] = v
            changes.append(f"{nid}.{k}")
    for nid, node in g.items():  # keep the outputs together, like every studio job
        if isinstance(node["inputs"].get("filename_prefix"), str):
            node["inputs"]["filename_prefix"] = f"{graphs.PREFIX}/{job_id}"
    return g, changes


def run(cfg, b):
    """POST /api/workflows/run: {name | graph, prompt?, seed?, images?, videos?, audios?, inputs?, project?}."""
    name, graph = b.get("name"), b.get("graph")
    if bool(name) == bool(graph):
        raise UserError("İş akışı adı (name) ya da bir graph ver, ikisini birden değil")
    graph = load_workflow(name) if name else graph
    check_graph(graph)
    job_id = core.new_id()
    wf, changes = apply_overrides(cfg, graph, b, job_id)
    return jobs.queue_workflow(cfg, wf, job_id=job_id, name=name or "özel graph", prompt=str(b.get("prompt") or ""),
                               req=b, extra={"overrides": changes})
