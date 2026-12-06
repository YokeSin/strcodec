"""Stage 2: importing the node code copied from the Modeler GUI (<name>.gui.py). No clemb needed: a valid stage-1
cache (structure.json + meta.json + .nod) is seeded into a temporary workspace."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import fixture_ctx as fx  # noqa: E402
import guiimport  # noqa: E402
import transform  # noqa: E402
from common import load_config, sha256_file, strcode_dir_for, write_json  # noqa: E402

EXPECTED = fx.EXPECTED_STREAM.read_text(encoding="utf-8")


def body(stream_py: str) -> str:
    """stream.py without the two header lines that carry path / sha / time."""
    return "\n".join(stream_py.split("\n")[2:])


class AlignTests(unittest.TestCase):
    def test_generator_order(self):
        text, s, notes = fx.stage2(fx.raw())
        self.assertEqual(text, EXPECTED)
        self.assertEqual(notes, [])

    def test_gui_order_and_swapped_numbering(self):
        # GUI copy: other block/link order and derive_node1/2 numbered the other way round -> identical stream.py
        text, s, notes = fx.stage2(fx.gui_simulated())
        self.assertEqual(text, EXPECTED)
        self.assertTrue(any("derive_node1->derive_node2" in n for n in notes), notes)

    @unittest.skipUnless(fx.GUI_CAPTURE.exists(), "no real GUI capture fixture yet (tests/fixtures/campaign_response_gui_capture.py)")
    def test_real_gui_capture(self):
        code, _ = guiimport.strip_template(guiimport.decode_bytes(fx.GUI_CAPTURE.read_bytes())[0])
        text, _, _ = fx.stage2(code)
        self.assertEqual(text, EXPECTED)

    def test_modified_props_from_setters_and_comments(self):
        _, s, _ = fx.stage2(fx.raw())
        d1 = next(n for n in s["nodes"] if n["var"] == "derive_node1")
        self.assertIn("geo_type", d1["modified_props"])        # from '# derive_node1.setPropertyValue("geo_type", ???)'
        self.assertIn("use_custom_name", d1["modified_props"])

    def test_partial_selection(self):
        code = fx.raw()
        cut = code.index("analysis_node1 = modeler")
        partial = code[:cut] + "\n".join(ln for ln in code[cut:].split("\n") if ln.startswith("modeler.script.stream().link(")
                                          and "analysis_node1" not in ln and "table_node1" not in ln)
        with self.assertRaises(transform.ImportMismatch) as cm:
            fx.stage2(partial)
        self.assertIn("8 ノード中 6 ノードしか一致しません", str(cm.exception))

    def test_other_stream(self):
        code = fx.raw().replace('findByID("id', 'findByID("zz')
        code = code.replace(", 97)", ", 999)").replace(", 37)", ", 999)").replace(", 157)", ", 998)").replace(", 217)", ", 997)")
        code = code.replace('u"', 'u"X')
        with self.assertRaises(transform.ImportMismatch) as cm:
            fx.stage2(code)
        self.assertIn("別のストリーム", str(cm.exception))

    def test_moved_node_unsaved(self):
        code = fx.raw().replace('createAt("table", u"テーブル", 714, 157)', 'createAt("table", u"テーブル", 714, 300)')
        with self.assertRaises(transform.ImportMismatch) as cm:
            fx.stage2(code)
        self.assertIn("保存", str(cm.exception))

    def test_rename_vars_token_safe(self):
        m = {"a": "b", "b": "a"}
        self.assertEqual(transform.rename_vars('a.setPropertyValue("x", u"a b")', m), 'b.setPropertyValue("x", u"a b")')
        self.assertEqual(transform.rename_vars("# a.setPropertyValue(\"g\", ???)", m), "# b.setPropertyValue(\"g\", ???)")
        self.assertEqual(transform.rename_vars("x.a = b", m), "x.a = a")


class GuiFileTests(unittest.TestCase):
    def test_strip_template_anywhere(self):
        t = guiimport.template_text(Path("x.str"), "0" * 64) + "import modeler.api\nstream = modeler.script.stream()\n" + fx.raw()
        code, notes = guiimport.strip_template(t)
        self.assertNotIn("#@strcodec", code)
        self.assertEqual(len(notes), 2)
        self.assertEqual(transform.parse_generated(code).other, [])
        # template lines left below the code are removed too
        code2, _ = guiimport.strip_template(fx.raw() + "\n#@strcodec trailing\n")
        self.assertNotIn("#@strcodec", code2)

    def test_encodings(self):
        with tempfile.TemporaryDirectory() as d:
            for enc in ("utf-8", "utf-8-sig", "cp932"):
                p = Path(d) / ("x_%s.gui.py" % enc)
                p.write_bytes(fx.raw().encode(enc))
                g = guiimport.read_gui(p)
                self.assertTrue(g.has_code, enc)
                self.assertIn("顧客データ", g.code)
            self.assertEqual(guiimport.read_gui(Path(d) / "x_utf-8.gui.py").sha256,
                             guiimport.read_gui(Path(d) / "x_cp932.gui.py").sha256)

    def test_template_has_no_code(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.gui.py"
            guiimport.write_template(p, Path(d) / "x.str", "0" * 64)
            self.assertFalse(guiimport.read_gui(p).has_code)
            self.assertFalse(guiimport.read_gui(Path(d) / "missing.gui.py").exists)

    def test_guide_link(self):
        root = Path("C:/ws")
        txt = guiimport.guide_text(root / "samples" / "a b.str", root / "samples" / "a b.gui.py", root, {})
        self.assertIn("[a b.gui.py](samples/a%20b.gui.py)", txt)
        self.assertIn("Shift+Ctrl+P", txt)

    def test_prompt_code_detection(self):
        prompt = "これを取り込んで\n" + fx.raw() + "\nお願いします"
        code = guiimport.extract_prompt_code(prompt)
        self.assertIsNotNone(code)
        self.assertNotIn("お願いします", code)
        self.assertEqual(len(transform.parse_generated(code).blocks), 8)
        self.assertIsNone(guiimport.extract_prompt_code("stream.createAt と findByID の違いは？"))
        self.assertIsNone(guiimport.extract_prompt_code(fx.EXPECTED_STREAM.read_text(encoding="utf-8")))  # stream.py is not GUI code
        self.assertEqual(guiimport.match_score(code, fx.structure()), 1.0)


class DecodeStage2Tests(unittest.TestCase):
    """decode_stream() with a seeded stage-1 cache (no clemb)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        os.environ["STRCODEC_STATE_DIR"] = str(self.root / "_state")
        self.cfg = load_config()
        (self.root / "samples").mkdir()
        self.sp = self.root / "samples" / "campaign_response.str"
        self.sp.write_bytes(b"not really a stream, but stage 1 is cached")
        self.seed()
        import decode
        self.decode = decode

    def tearDown(self):
        os.environ.pop("STRCODEC_STATE_DIR", None)
        self.tmp.cleanup()

    def seed(self):
        d = strcode_dir_for(self.sp)
        (d / "nuggets").mkdir(parents=True, exist_ok=True)
        (d / "nuggets" / "applyc50_node1.nod").write_bytes(b"nod")
        s = fx.structure()
        for n in s["nodes"]:
            if n["kind"] == "applier":
                n["nod"] = "nuggets/%s.nod" % n["var"]
        write_json(d / "structure.json", s)
        write_json(d / "meta.json", {"tool_version": self.cfg["tool_version"], "stage": "structure",
                                     "source_path": self.sp.as_posix(), "source_name": self.sp.name,
                                     "sha256": sha256_file(self.sp), "nodes": 8, "links": 7})

    def gui(self) -> Path:
        return self.sp.with_name("campaign_response.gui.py")

    def run_decode(self, **kw):
        return self.decode.decode_stream(self.sp, self.cfg, root=self.root, **kw)

    def test_structure_only_then_full(self):
        r = self.run_decode()
        self.assertEqual((r["stage"], r["gui_state"], r["template_created"]), ("structure", "pending", True))
        self.assertTrue(self.gui().exists())
        summary = r["summary_path"].read_text(encoding="utf-8")
        self.assertIn("STRUCTURE ONLY", summary)
        self.assertIn("[campaign_response.gui.py](samples/campaign_response.gui.py)", summary)
        self.assertIsNone(r["stream_py"])
        self.assertEqual(self.decode.stream_state(self.sp, self.cfg)["state"], "pending")
        self.assertEqual(len(guiimport.load_pending()), 1)

        self.gui().write_text(self.gui().read_text(encoding="utf-8") + fx.gui_simulated(), encoding="utf-8")
        self.assertEqual(self.decode.stream_state(self.sp, self.cfg)["state"], "needs-import")
        self.assertEqual(len(guiimport.changed_pending()), 1)
        r = self.run_decode()
        self.assertEqual((r["stage"], r["gui_state"]), ("full", "full"))
        self.assertEqual(body(r["stream_py"].read_text(encoding="utf-8")), body(EXPECTED))
        self.assertIn("## CLEM 式 / 条件", r["summary_path"].read_text(encoding="utf-8"))
        self.assertEqual(guiimport.load_pending(), [])
        self.assertTrue(self.decode.is_cache_valid(self.sp, strcode_dir_for(self.sp), self.cfg))
        # second call: cached
        self.assertTrue(self.run_decode()["cached"])

    def test_bad_code_reported_not_raised(self):
        self.gui().write_text(fx.raw().replace('findByID("id', 'findByID("zz').replace(", 157)", ", 158)")
                              .replace(", 37)", ", 38)"), encoding="utf-8")
        r = self.run_decode()
        self.assertEqual(r["gui_state"], "gui-error")
        self.assertIn("取り直して", r["gui_error"])  # matched by (type, label), but the positions differ
        self.assertIn("取り込めませんでした", r["summary_path"].read_text(encoding="utf-8"))
        self.assertEqual(self.decode.stream_state(self.sp, self.cfg)["state"], "gui-error")

    def test_gui_stale_after_str_changed(self):
        self.gui().write_text(fx.raw(), encoding="utf-8")
        self.assertEqual(self.run_decode()["stage"], "full")
        # the .str changes (stage 1 is re-seeded as if clemb had run again); the .gui.py was not re-captured
        self.sp.write_bytes(b"changed stream")
        self.seed()
        r = self.run_decode()
        self.assertEqual(r["gui_state"], "gui-stale")
        self.assertIn("取り直して", r["gui_error"])
        # re-captured (any change of the code counts as a new capture)
        self.gui().write_text(fx.gui_simulated(), encoding="utf-8")
        self.assertEqual(self.run_decode()["gui_state"], "full")

    def test_gui_py_survives_stage1_clean(self):
        self.gui().write_text(fx.raw(), encoding="utf-8")
        self.run_decode()
        self.decode._clean(strcode_dir_for(self.sp))
        self.assertTrue(self.gui().exists())

    def test_no_template_for_rebuilt_output(self):
        rb = self.root / "samples" / "campaign_response_rebuilt.str"
        rb.write_bytes(b"x")
        from common import is_rebuilt_output
        self.assertTrue(is_rebuilt_output(rb, self.cfg))
        self.assertFalse(is_rebuilt_output(self.sp, self.cfg))

    def test_rebuild_refuses_structure_only(self):
        import rebuild
        self.run_decode()
        with self.assertRaises(rebuild.RebuildError) as cm:
            rebuild.prepare(self.sp, self.cfg)
        self.assertIn("campaign_response.gui.py", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
