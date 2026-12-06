"""Unit tests for verify.compare (structure + property values) and rebuild.classify / check_ready (no clemb needed)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import rebuild  # noqa: E402
import transform  # noqa: E402
import verify  # noqa: E402

STRUCT = json.loads((HERE / "fixtures" / "campaign_response_structure.json").read_text(encoding="utf-8-sig"))
STREAM_PY = (HERE / "fixtures" / "campaign_response_stream_expected.py").read_text(encoding="utf-8")


def _fake_readback(spec: dict, edits: dict | None = None, missing_b: tuple = ()) -> dict:
    """What jython/readback_stream.py would return if both streams held the values written in stream.py."""
    import ast
    cache = transform.SourceSegmentCache(STREAM_PY)
    stmts, _ = transform.parse_stream_py(STREAM_PY, cache)
    vals: dict = {}
    for st in stmts:
        if st.kind not in ("sp", "skp") or not st.prop:
            continue
        args = st.node.value.args
        key = ast.literal_eval(cache.segment(args[1])) if st.kind == "skp" else None
        vals.setdefault(st.var, {})[verify.prop_key(st.prop, key)] = json.loads(json.dumps(
            ast.literal_eval(transform.replace_null(cache.segment(args[-1])))))
    a = {n["var"]: {"found": True, "values": dict(vals.get(n["var"], {}))} for n in spec["nodes"]}
    b = json.loads(json.dumps(a))
    for (var, pk), v in (edits or {}).items():
        b[var]["values"][pk] = v
    for var in missing_b:
        b[var] = {"found": False}
    return {"a": a, "b": b}


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.spec = verify.readback_spec(STREAM_PY, STRUCT, "C:/x/a.str", "C:/x/b.str")

    def test_spec(self):
        by_var = {n["var"]: n for n in self.spec["nodes"]}
        self.assertEqual(len(by_var), 8)
        self.assertEqual(by_var["derive_node1"]["id"], "id4RG116BHZ5VE")
        self.assertEqual((by_var["applyc50_node1"]["type"], by_var["applyc50_node1"]["x"]), ("applyc50", 594))
        keys = [p[2] for p in by_var["type_node1"]["props"]]
        self.assertIn('role["responded"]', keys)
        self.assertIn(["role", "responded", 'role["responded"]'], by_var["type_node1"]["props"])
        self.assertFalse(any(p[0] == "builder_node_id" for n in self.spec["nodes"] for p in n["props"]))  # internal ids

    def test_identical(self):
        ok, pok, lines = verify.compare(STRUCT, STRUCT, "a", "b", readback=_fake_readback(self.spec), spec=self.spec)
        self.assertTrue(ok and pok, lines)
        self.assertEqual(lines[0], "RESULT: STRUCTURE_MATCH")
        self.assertTrue(any("PROPERTIES_MATCH" in ln for ln in lines))

    def test_value_change_is_reported(self):
        rb = _fake_readback(self.spec, {("derive_node1", "formula_expr"): "spend / age"})
        ok, pok, lines = verify.compare(STRUCT, STRUCT, "a", "b", readback=rb, spec=self.spec)
        self.assertTrue(ok)          # structure unchanged
        self.assertFalse(pok)        # but a property value differs
        self.assertTrue(any('formula_expr: a="spend / visits" | b="spend / age"' in ln for ln in lines), lines)

    def test_unset_range_is_known(self):
        rb = _fake_readback(self.spec, {("type_node1", 'values["spend"]'): [None, None]})
        ok, pok, lines = verify.compare(STRUCT, STRUCT, "a", "b", readback=rb, spec=self.spec)
        self.assertTrue(pok, lines)
        self.assertTrue(any("unset Range values" in ln for ln in lines))

    def test_node_missing_in_b(self):
        rb = _fake_readback(self.spec, missing_b=("table_node1",))
        ok, pok, lines = verify.compare(STRUCT, STRUCT, "a", "b", readback=rb, spec=self.spec)
        self.assertTrue(any("table_node1 (not found in b)" in ln for ln in lines), lines)

    def test_stream_setting_change_is_reported(self):
        sb = json.loads(json.dumps(STRUCT))
        sb["stream"]["modified_props"]["date_format"] = "DD/MM/YYYY"
        ok, pok, lines = verify.compare(STRUCT, sb, "a", "b")
        self.assertTrue(ok)
        self.assertFalse(pok)
        self.assertTrue(any(ln.strip().startswith("stream.date_format:") for ln in lines))
        self.assertTrue(any("properties: not compared" in ln for ln in lines))

    def test_parameter_change_is_reported(self):
        sa = json.loads(json.dumps(STRUCT))
        sa["stream"]["parameters"] = [{"name": "P", "value": 1}]
        sb = json.loads(json.dumps(STRUCT))
        sb["stream"]["parameters"] = [{"name": "P", "value": 2}]
        ok, pok, lines = verify.compare(sa, sb, "a", "b")
        self.assertFalse(pok)
        self.assertTrue(any(ln.strip().startswith("param P:") for ln in lines))

    def test_structure_difference(self):
        sb = json.loads(json.dumps(STRUCT))
        sb["nodes"][0]["x"] += 10
        ok, pok, lines = verify.compare(STRUCT, sb, "a", "b")
        self.assertFalse(ok)
        self.assertTrue(pok)  # no readback -> node properties not compared; stream settings equal
        self.assertEqual(lines[0], "RESULT: STRUCTURE_DIFFERENT")


def _result(**kw) -> dict:
    base = {"saved": True, "nodes": 8, "links": 7, "expected_nodes": 8, "expected_links": 7,
            "fails": [], "warnings": [], "validation": [{"var": "v", "ok": True}]}
    base.update(kw)
    return base


class ClassifyTests(unittest.TestCase):
    def test_ok(self):
        c = rebuild.classify(_result())
        self.assertEqual((c["status"], c["ok"]), ("OK", True))

    def test_warnings_do_not_fail(self):
        c = rebuild.classify(_result(warnings=["path not found: x"]))
        self.assertEqual((c["status"], c["ok"]), ("OK WITH WARNINGS", True))

    def test_count_mismatch_is_an_issue(self):
        c = rebuild.classify(_result(nodes=9, links=8))   # e.g. a select node was added on purpose
        self.assertEqual((c["status"], c["ok"], c["saved"]), ("SAVED WITH ISSUES", False, True))

    def test_validation_failure_is_an_issue(self):
        c = rebuild.classify(_result(validation=[{"var": "n", "ok": False, "error": "boom"}]))
        self.assertEqual((c["status"], c["ok"]), ("SAVED WITH ISSUES", False))

    def test_benign_fail_is_ok(self):
        c = rebuild.classify(_result(fails=[{"kind": "set", "prop": "values", "error": "[null, null] rejected"}]))
        self.assertEqual(c["status"], "OK")
        self.assertEqual(len(c["benign"]), 1)

    def test_not_saved(self):
        self.assertEqual(rebuild.classify(_result(saved=False))["status"], "FAILED")
        self.assertEqual(rebuild.classify(None)["status"], "NO RESULT")


class CheckReadyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name) / "x.strcode"
        (self.d / "nuggets").mkdir(parents=True)
        self.src = Path(self.tmp.name) / "x.str"
        self.src.write_bytes(b"binary")
        from common import sha256_file
        self.meta = {"source_path": str(self.src), "sha256": sha256_file(self.src), "tool_version": "t"}
        self.cfg = {"tool_version": "t"}
        self.text = 'a = NUGGET("applyc50", u"n", 1, 2, nod=u"nuggets/a.nod", builder=None, input=None)\n'

    def tearDown(self):
        self.tmp.cleanup()

    def test_ready(self):
        (self.d / "nuggets" / "a.nod").write_bytes(b"x")
        self.assertEqual(rebuild.check_ready(self.d, self.meta, self.cfg, self.text, retrain=False), [])

    def test_missing_nod(self):
        problems = rebuild.check_ready(self.d, self.meta, self.cfg, self.text, retrain=False)
        self.assertEqual(len(problems), 1)
        self.assertIn("a.nod", problems[0])
        # retraining does not need the nugget file
        self.assertEqual(rebuild.check_ready(self.d, self.meta, self.cfg, self.text, retrain=True), [])

    def test_source_changed_and_tool_version(self):
        (self.d / "nuggets" / "a.nod").write_bytes(b"x")
        self.src.write_bytes(b"changed")
        problems = rebuild.check_ready(self.d, self.meta, {"tool_version": "u"}, self.text, retrain=False)
        self.assertEqual(len(problems), 2)
        self.assertIn("changed after it was decoded", problems[0])
        self.assertIn("decoded with strcodec", problems[1])


class TransformSafetyTests(unittest.TestCase):
    def test_stream_call_literal_protected(self):
        s = 'x.setPropertyValue("formula_expr", u"modeler.script.stream()")'
        self.assertEqual(transform.replace_stream_call(s), s)
        self.assertEqual(transform.replace_stream_call('modeler.script.stream().link(a, b)'), 'stream.link(a, b)')
        self.assertEqual(transform.replace_stream_call('n = modeler.script.stream().createAt("t", u"modeler.script.stream()", 1, 2)'),
                         'n = stream.createAt("t", u"modeler.script.stream()", 1, 2)')

    def test_parse_generated_keeps_literal(self):
        p = transform.parse_generated('x = modeler.script.stream().createAt("derive", u"d", 1, 2)\n'
                                      'x.setPropertyValue("formula_expr", u"modeler.script.stream()")\n')
        self.assertEqual(p.blocks[0].setters, ['x.setPropertyValue("formula_expr", u"modeler.script.stream()")'])

    def test_stream_settings_emitted_and_rebuilt(self):
        text = transform.normalize(transform.parse_generated(
            (HERE / "fixtures" / "campaign_response_generated_raw.py").read_text(encoding="utf-8-sig")), STRUCT,
            {"tool_version": "test"}, {"source_path": "x"})
        self.assertIn('stream.setPropertyValue("script_language", u"Python")', text)
        self.assertNotIn('"parameters_table"', text)  # canvas/state noise skipped
        import fixture_ctx as fx
        script, _ = transform.build_rebuild(text, fx.ctx())
        self.assertIn('_sp(stream, "script_language", u"Python")', script)
        self.assertIn('type_node1 = _create("type_node1", "type", u"データ型", 462, 97)', script)
        self.assertNotIn("stream.createAt(", script.split("stream = _new_stream(STREAM_NAME)")[1])

    def test_param_marker(self):
        s = json.loads(json.dumps(STRUCT))
        s["stream"]["parameters"] = [{"name": "P1", "value": 42, "type": "Typeless", "storage": "Integer", "label": "L"}]
        self.assertEqual(transform.stream_settings(s)[-1], 'PARAM(u"P1", value=42, storage=u"Integer", label=u"L")')

    def test_jy_lit(self):
        self.assertEqual(transform.jy_lit({"a": [1, 2.5, None, True, "x"]}), '{u"a": [1, 2.5, None, True, u"x"]}')


if __name__ == "__main__":
    unittest.main()


class ReportTargetTests(unittest.TestCase):
    """`report` accepts the rebuilt .str too (agents easily pass it instead of the original)."""

    def test_rebuild_source_of(self):
        import tempfile
        import rebuild
        from common import write_json
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            d = root / "x.strcode"
            (d / "rebuild").mkdir(parents=True)
            write_json(d / "meta.json", {"source_name": "x.str"})
            out = root / "x_rebuilt.str"
            out.write_bytes(b"\x00")
            (root / "x.str").write_bytes(b"\x00")
            self.assertIsNone(rebuild.rebuild_source_of(out))  # no rebuild recorded yet
            write_json(rebuild.prep_json_path(d, "x"), {"out_str": str(out)})
            self.assertEqual(rebuild.rebuild_source_of(out), d.resolve())
            self.assertIsNone(rebuild.rebuild_source_of(root / "x.str"))
