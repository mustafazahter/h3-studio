"""Run: python3 scripts/tests/test_api_to_ui.py  (stdlib only, fake /object_info)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import api_to_ui as A  # noqa: E402

OI = {
    "LoadImage": {"input": {"required": {"image": [["a.png", "b.png"], {"image_upload": True}]}},
                  "output": ["IMAGE", "MASK"], "output_name": ["IMAGE", "MASK"]},
    "Gen": {"input": {"required": {
                "prompt": ["STRING", {"default": ""}],
                "seed": ["INT", {"default": 0, "control_after_generate": True}],
                "images": [A.AUTOGROW, {"template": {"input": {"required": {"image": ["IMAGE", {}]}}, "prefix": "image"}}],
                "mode": [A.DYNCOMBO, {"options": [
                    {"key": "fast", "inputs": {"required": {"steps": ["INT", {"default": 8}]}}},
                    {"key": "slow", "inputs": {"required": {"steps": ["INT", {"default": 20}]}}}]}]}},
            "output": ["IMAGE"], "output_name": ["IMAGE"]},
    "SaveImage": {"input": {"required": {"images": ["IMAGE", {}], "filename_prefix": ["STRING", {"default": "x"}]}},
                  "output": [], "output_name": []},
}
G = {"1": {"class_type": "LoadImage", "inputs": {"image": "a.png"}},
     "2": {"class_type": "LoadImage", "inputs": {"image": "b.png"}},
     "3": {"class_type": "Gen", "inputs": {"prompt": "hi", "seed": 5, "images.image_1": ["1", 0], "images.image_2": ["2", 0],
                                          "mode": "slow", "mode.steps": 12}, "_meta": {"title": "Generate"}},
     "4": {"class_type": "SaveImage", "inputs": {"images": ["3", 0], "filename_prefix": "t"}}}


class T(unittest.TestCase):
    def test_convert(self):
        ui = A.api_to_ui(G, OI, note="## Not")
        by = {n["id"]: n for n in ui["nodes"]}
        gen = next(n for n in ui["nodes"] if n["type"] == "Gen")
        self.assertEqual([i["name"] for i in gen["inputs"]], ["images.image_1", "images.image_2"])
        self.assertTrue(all(i["link"] for i in gen["inputs"]))
        self.assertEqual(gen["widgets_values"], ["hi", 5, "randomize", "slow", 12])
        self.assertEqual(gen["title"], "Generate")
        load = next(n for n in ui["nodes"] if n["type"] == "LoadImage")
        self.assertEqual(load["widgets_values"], ["a.png", "image"])
        self.assertEqual(len(ui["links"]), 3)
        for lk in ui["links"]:  # every link ends where the slot says it does
            self.assertEqual(by[lk[3]]["inputs"][lk[4]]["link"], lk[0])
        self.assertEqual(ui["nodes"][-1]["type"], "MarkdownNote")
        # layered layout: loaders left of generator left of saver
        xs = {n["type"]: n["pos"][0] for n in ui["nodes"]}
        self.assertLess(xs["LoadImage"], xs["Gen"]); self.assertLess(xs["Gen"], xs["SaveImage"])

    def test_missing_node(self):
        bad = {"1": {"class_type": "Nope", "inputs": {}}}
        self.assertEqual(A.check_nodes(bad, OI), ["Nope"])
        with self.assertRaises(KeyError):
            A.api_to_ui(bad, OI)

    def test_dir_and_install(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "in").mkdir()
            (t / "in" / "w.json").write_text(json.dumps(G))
            (t / "in" / "w.note.md").write_text("## Türkçe not")
            oi = t / "oi.json"; oi.write_text(json.dumps(OI))
            self.assertEqual(A.main(["--object-info", str(oi), "--in", str(t / "in"), "--out", str(t / "out"), "--install"]), 0)
            f = t / "out" / "w.json"
            self.assertIn("Türkçe not", f.read_text(encoding="utf-8"))
            f.write_text("user edit")  # user changes the file -> must survive reinstall
            A.main(["--object-info", str(oi), "--in", str(t / "in"), "--out", str(t / "out"), "--install"])
            self.assertEqual(f.read_text(), "user edit")


if __name__ == "__main__":
    unittest.main()
