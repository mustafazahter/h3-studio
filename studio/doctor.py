"""Doctor: what is installed in ComfyUI, per feature.

Reads /object_info (node classes) and /models/<folder> (files) at startup and every 60 s, falls back to the
ComfyUI folder on disk (H3STUDIO_COMFY_DIR) for model files, and handles ComfyUI being down. generate / tryon /
film call require() so an unavailable feature is refused with a Turkish message instead of failing at queue time.
"""
import shutil
import threading
import time
from pathlib import Path

import core
import graphs

REFRESH_SECONDS = 60
FEATURE_LABELS = {
    "video_quality": "Video (Kalite profili)", "video_max": "Video (Maksimum profili)",
    "video_fast": "Video (Hızlı profil)", "video_extend": "Video uzatma", "h3image": "H3-Image",
    "h3image_fidelity": "Referans sadakati LoRA'sı", "ph3": "P-H3 görsel", "fashn": "FASHN VTON giydirme",
    "audio_post": "Ses iyileştirme", "audio_refine": "Yüksek ses kalitesi (ses arıtma geçişi)",
    "rewriter_local": "Yerel prompt iyileştirici", "ffmpeg": "ffmpeg (ses birleştirme)",
}


class Doctor:
    def __init__(self):
        self.mutex = threading.Lock()
        self.nodes = None        # set of class names, None = never read
        self.installed = {}      # folder -> set(file names)
        self.comfy_ok = False
        self.checked = 0.0
        self.error = ""
        self._samples = graphs.feature_graphs()

    # ------------------------------------------------------------ reading ComfyUI
    def refresh(self, cfg=None):
        cfg = cfg or core.load_config()
        nodes, installed, ok, err = None, {}, False, ""
        try:
            info = core.comfy(cfg, "/object_info", timeout=30)
            nodes = set(info)
            ok = True
        except Exception as e:  # ComfyUI down or starting
            err = f"{type(e).__name__}: {e}"
        folders = sorted({spec["folder"] for spec in graphs.MODELS.values()})
        for folder in folders:
            files = set()
            if ok and "/" not in folder:
                try:
                    listed = core.comfy(cfg, f"/models/{folder}", timeout=15)
                    files.update(str(f).replace("\\", "/") for f in listed or [])
                except Exception:
                    pass
            files.update(self._disk_files(cfg, folder))
            installed[folder] = files
        with self.mutex:
            self.nodes, self.installed, self.comfy_ok, self.error = nodes, installed, ok, err
            self.checked = time.time()
        return self.report()

    @staticmethod
    def _disk_files(cfg, folder):
        base = cfg.get("comfy_dir") or core.COMFY_DIR
        out = set()
        if not base:
            return out
        root = Path(base) / "models" / folder
        if root.is_dir():
            for p in root.rglob("*"):
                if p.is_file():
                    out.add(p.relative_to(root).as_posix())
        return out

    def ensure_fresh(self, max_age=REFRESH_SECONDS):
        if time.time() - self.checked > max_age:
            try:
                self.refresh()
            except Exception:
                pass

    def start(self):
        def loop():
            while True:
                try:
                    self.refresh()
                except Exception:
                    pass
                time.sleep(REFRESH_SECONDS)
        threading.Thread(target=loop, daemon=True, name="doctor").start()

    # ------------------------------------------------------------ answers
    def env(self):
        """graphs.Env for builders: installed files and node classes (unknown = assume present)."""
        with self.mutex:
            if not self.comfy_ok and not any(self.installed.values()):
                return graphs.Env()
            return graphs.Env(installed=self.installed or None, nodes=self.nodes)

    def has_node(self, cls):
        with self.mutex:
            return self.nodes is None or cls in self.nodes

    def _node_present(self, cls):
        if self.nodes is None:
            return False
        if cls in self.nodes:
            return True
        return any(alt in self.nodes for alt in graphs.NODE_ALTERNATIVES.get(cls, []))

    def feature(self, name):
        if name == "ffmpeg":
            ok = bool(core.ffmpeg_exe())
            return {"ok": ok, "missing": [] if ok else ["program: ffmpeg"], "label": FEATURE_LABELS["ffmpeg"],
                    "hint": "ffmpeg kurulu değil (Colab'da hazır gelir)"}
        spec = graphs.FEATURES[name]
        missing = []
        with self.mutex:
            if not self.comfy_ok:
                missing.append("ComfyUI bağlı değil")
            else:
                classes = sorted({c for g in self._samples.get(name, []) for c in graphs.node_classes(g)})
                missing += [f"düğüm: {c}" for c in classes if not self._node_present(c)]
            for role in spec["roles"]:
                if graphs.MODELS[role].get("optional") and name not in ("h3image_fidelity",):
                    continue
                if not self._role_installed(role):
                    m = graphs.MODELS[role]
                    missing.append(f"model: {m['folder']}/{m['candidates'][0]['file']}")
            alts = spec.get("any_of")
            if alts and not any(all(self._role_installed(r) for r in alt) for alt in alts):
                m = graphs.MODELS[alts[0][0]]
                missing.append(f"model: {m['folder']}/{m['candidates'][0]['file']}")
        return {"ok": not missing, "missing": missing, "label": FEATURE_LABELS.get(name, name),
                "hint": spec.get("hint", "")}

    def _role_installed(self, role):
        spec = graphs.MODELS[role]
        files = self.installed.get(spec["folder"], set())
        return any(c["file"] in files for c in spec["candidates"])

    def report(self):
        feats = {name: self.feature(name) for name in graphs.FEATURES}
        feats["ffmpeg"] = self.feature("ffmpeg")
        # composite features the UI asks about
        feats["tryon"] = {"ok": feats["h3image"]["ok"] or feats["ph3"]["ok"] or feats["fashn"]["ok"],
                          "missing": [] if (feats["h3image"]["ok"] or feats["ph3"]["ok"] or feats["fashn"]["ok"])
                          else feats["h3image"]["missing"], "label": "Giydirme",
                          "hint": "Giydirme için H3-Image, P-H3 veya FASHN VTON gerekli"}
        return {"comfy": self.comfy_ok, "checked": self.checked, "error": self.error, "features": feats,
                "ffmpeg": bool(core.ffmpeg_exe()), "image_engine_default": self.default_image_engine(feats)}

    def default_image_engine(self, feats=None):
        feats = feats or {n: self.feature(n) for n in ("h3image", "ph3")}
        if feats["h3image"]["ok"]:
            return "h3image"
        if feats["ph3"]["ok"]:
            return "ph3"
        return "h3image"

    def require(self, name):
        """Raise a Turkish UserError when the feature is not installed. Unknown state (never read) passes."""
        self.ensure_fresh()
        with self.mutex:
            never_read = self.checked == 0
        if never_read:
            return
        f = self.feature(name)
        if not f["ok"]:
            if "ComfyUI bağlı değil" in f["missing"]:
                raise core.UserError("ComfyUI'ye bağlanılamıyor. Colab ③ hücresinin çalıştığından emin ol, "
                                     "sonra tekrar dene.")
            raise core.UserError(f"Bu özellik için {f['label']} kurulu değil — {f['hint']}. Eksik: "
                                 + ", ".join(f["missing"][:6]))


DOCTOR = Doctor()


def ffmpeg_ok():
    return bool(core.ffmpeg_exe() or shutil.which("ffmpeg"))
