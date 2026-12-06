"""MCP mode (clemb_via = "mcp", the default): strcodec never starts clemb.exe; steps that need Modeler write their
Jython for spss-clemb-mcp (execute_clemb) and are picked up when the same command is run again. No clemb needed:
the agent's execute_clemb run is simulated by writing the files the Jython would write."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(TOOL))

import fixture_ctx as fx  # noqa: E402
from clemb_runner import ClembRequired, clemb_via  # noqa: E402
from common import load_config, strcode_dir_for, write_json  # noqa: E402


def simulate_extract(out_dir: Path) -> None:
    """What jython/extract_stream.py writes when execute_clemb runs it."""
    (out_dir / "nuggets").mkdir(parents=True, exist_ok=True)
    (out_dir / "nuggets" / "applyc50_node1.nod").write_bytes(b"nod")
    s = fx.structure()
    for n in s["nodes"]:
        if n["kind"] == "applier":
            n["nod"] = "nuggets/%s.nod" % n["var"]
    write_json(out_dir / "structure.json", s)


class _Env(unittest.TestCase):
    KEYS = ("STRCODEC_CLEMB_VIA", "STRCODEC_STATE_DIR")

    def setUp(self):
        self.saved = {k: os.environ.get(k) for k in self.KEYS}
        os.environ.pop("STRCODEC_CLEMB_VIA", None)
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        os.environ["STRCODEC_STATE_DIR"] = str(self.root / "_state")
        self.cfg = load_config()
        (self.root / "samples").mkdir()
        self.sp = self.root / "samples" / "campaign_response.str"
        self.sp.write_bytes(b"not really a stream")

    def tearDown(self):
        for k, v in self.saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
        self.tmp.cleanup()


class Stage1McpTests(_Env):
    def test_default_is_mcp(self):
        self.assertEqual(clemb_via(self.cfg), "mcp")
        os.environ["STRCODEC_CLEMB_VIA"] = "direct"
        self.assertEqual(clemb_via(self.cfg), "direct")

    def test_job_then_ingest_then_gui(self):
        import decode
        with self.assertRaises(ClembRequired) as cm:
            decode.decode_stream(self.sp, self.cfg, root=self.root)
        job = cm.exception.job
        out = strcode_dir_for(self.sp)
        script = Path(job["execute_clemb"]["script_file"])
        self.assertEqual(job["kind"], "extract")
        self.assertTrue(script.is_file())
        text = script.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("STR_PATH = u\""))
        self.assertNotIn("coding", text.splitlines()[0])
        self.assertEqual(Path(job["execute_clemb"]["working_directory"]).resolve(), out.resolve())
        self.assertEqual(decode.stream_state(self.sp, self.cfg)["state"], "needs-clemb")
        # not run yet -> a new job, flagged as "previous output missing"
        with self.assertRaises(ClembRequired) as cm2:
            decode.decode_stream(self.sp, self.cfg, root=self.root)
        self.assertTrue(cm2.exception.job["previous_missing"])
        # the agent ran it through spss-clemb-mcp
        simulate_extract(out)
        r = decode.decode_stream(self.sp, self.cfg, root=self.root)
        self.assertEqual((r["stage"], r["gui_state"]), ("structure", "pending"))
        self.assertEqual(r["meta"]["clemb_via"], "mcp")
        self.assertFalse((out / decode.JOB_JSON).exists())
        self.assertFalse((out / decode.JOB_SCRIPT).exists())
        # stage 2 needs no clemb at all
        gp = self.sp.with_name("campaign_response.gui.py")
        gp.write_text(gp.read_text(encoding="utf-8") + fx.GUI_SIMULATED.read_text(encoding="utf-8"), encoding="utf-8")
        r = decode.decode_stream(self.sp, self.cfg, root=self.root)
        self.assertEqual(r["stage"], "full")

    def test_cli_prints_job_and_exit_3(self):
        env = dict(os.environ)
        env.pop("STRCODEC_CLEMB_VIA", None)
        r = subprocess.run([sys.executable, str(TOOL / "strcodec.py"), "decode", str(self.sp)], capture_output=True,
                           cwd=str(self.root), env=env)
        self.assertEqual(r.returncode, 3)
        out = r.stdout.decode("utf-8")
        self.assertIn("NEEDS_CLEMB", out)
        self.assertIn('"script_file"', out)
        self.assertIn("Then run again:", out)
        self.assertIn("decode", out.split("Then run again:")[1])


class ReadbackMcpTests(_Env):
    def test_readback_job_reuse_and_invalidation(self):
        import verify
        b = self.root / "samples" / "campaign_response_rebuilt.str"
        b.write_bytes(b"rebuilt")
        spec = {"streams": {"a": str(self.sp), "b": str(b)}, "nodes": []}
        wd = self.root / "work"
        with self.assertRaises(ClembRequired) as cm:
            verify.run_readback(spec, wd, self.cfg)
        self.assertEqual(cm.exception.job["kind"], "readback")
        self.assertTrue(Path(cm.exception.job["execute_clemb"]["script_file"]).is_file())
        write_json(wd / "readback_result.json", {"a": {}, "b": {}})
        rb, err = verify.run_readback(spec, wd, self.cfg)
        self.assertIsNone(err)
        self.assertEqual(rb, {"a": {}, "b": {}})
        b.write_bytes(b"rebuilt again")  # B changed -> the old result must not be reused
        with self.assertRaises(ClembRequired):
            verify.run_readback(spec, wd, self.cfg)


class PromptHookMcpTests(_Env):
    def test_undecoded_stream_injects_job(self):
        env = dict(os.environ)
        env.pop("STRCODEC_CLEMB_VIA", None)
        r = subprocess.run([sys.executable, str(TOOL / "hooks" / "hook_prompt.py")],
                           input=json.dumps({"prompt": "samples/campaign_response.str を説明して"}).encode("utf-8"),
                           capture_output=True, cwd=str(self.root), env=env, timeout=60)
        self.assertEqual(r.returncode, 0)
        out = r.stdout.decode("utf-8")
        self.assertIn('stage="none"', out)
        self.assertIn("NEEDS_CLEMB", out)
        self.assertIn('Then run again: .bob\\strcodec\\strcodec.cmd decode "samples/campaign_response.str"', out)


class GuardClembTests(unittest.TestCase):
    def run_hook(self, tool, command, via=None):
        env = dict(os.environ)
        env.pop("STRCODEC_CLEMB_VIA", None)
        if via:
            env["STRCODEC_CLEMB_VIA"] = via
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {"command": command}}
        return subprocess.run([sys.executable, str(TOOL / "hooks" / "hook_guard_clemb.py")],
                              input=json.dumps(payload).encode("utf-8"), capture_output=True, cwd=str(TOOL), env=env)

    def test_blocks_direct_clemb(self):
        for tool, cmd in (
                ("execute_command", '"C:\\Program Files\\IBM\\SPSS\\Modeler\\19.0\\bin\\clemb.exe" -script x.py -execute'),
                ("execute_command", '& "C:\\Program Files\\IBM\\SPSS\\Modeler\\19.0\\bin\\clemb.exe" -script x.py'),
                ("execute_command", "clemb -script x.py -execute"),
                ("execute_command", "set STRCODEC_CLEMB_VIA=direct && .bob\\strcodec\\strcodec.cmd decode a.str"),
                ("execute_command", "python .bob/strcodec/tests/selftest.py samples/a.str --direct")):
            r = self.run_hook(tool, cmd)
            self.assertEqual(r.returncode, 2, cmd)
            self.assertIn("spss-clemb-mcp", r.stderr.decode("utf-8"))

    def test_allows_other_commands(self):
        for cmd in ('.bob/strcodec/strcodec.cmd decode "samples/a.str"', "grep -n clemb_runner decode.py",
                    "cat .bob/strcodec/clemb_runner.py"):
            self.assertEqual(self.run_hook("execute_command", cmd).returncode, 0, cmd)
        self.assertEqual(self.run_hook("read_file", "clemb.exe -script x.py").returncode, 0)  # not a shell tool

    def test_inactive_in_direct_mode(self):
        self.assertEqual(self.run_hook("execute_command", "clemb -script x.py", via="direct").returncode, 0)


if __name__ == "__main__":
    unittest.main()
