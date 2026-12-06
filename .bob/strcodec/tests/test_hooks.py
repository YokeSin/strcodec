"""Unit tests for hook helpers (no clemb needed)."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
sys.path.insert(0, str(TOOL))

from common import load_config  # noqa: E402
from hooks.hook_prompt import STR_TOKEN_RE, candidates  # noqa: E402


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "sub dir").mkdir()
        (self.root / "a.str").write_bytes(b"\x00")
        (self.root / "sub dir" / "b.str").write_bytes(b"\x00")
        self.cfg = load_config()

    def tearDown(self):
        self.tmp.cleanup()

    def test_mention_forms(self):
        p = "@/a.str を説明して。 %s も同じ" % (self.root / "sub dir" / "b.str")
        found = candidates(p, self.root, self.cfg)
        names = sorted(f.name for f in found)
        self.assertEqual(names, ["a.str", "b.str"])

    def test_basename_only(self):
        found = candidates("b.str の中身は？", self.root, self.cfg)
        self.assertEqual([f.name for f in found], ["b.str"])

    def test_no_match(self):
        self.assertEqual(candidates("hello", self.root, self.cfg), [])
        self.assertEqual(candidates("missing.str", self.root, self.cfg), [])

    def test_token_regex(self):
        self.assertEqual(STR_TOKEN_RE.search("see C:/x/y.str now").group(1), "C:/x/y.str")
        self.assertIsNone(STR_TOKEN_RE.search("string.strip()"))


class GuardHookTests(unittest.TestCase):
    def run_hook(self, payload: dict) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(TOOL / "hooks" / "hook_guard_read.py")],
                              input=json.dumps(payload).encode("utf-8"), capture_output=True, cwd=str(TOOL))

    def test_blocks_str(self):
        r = self.run_hook({"event": "PreToolUse", "tool": "read_file", "input": {"path": "x/campaign_response.str"}})
        self.assertEqual(r.returncode, 2)
        self.assertIn(b"strcodec", r.stderr)

    def test_allows_text(self):
        r = self.run_hook({"event": "PreToolUse", "tool": "read_file", "input": {"path": "x/README.md"}})
        self.assertEqual(r.returncode, 0)

    def test_other_tool(self):
        r = self.run_hook({"event": "PreToolUse", "tool": "write_file", "input": {"path": "x/a.str"}})
        self.assertEqual(r.returncode, 0)

    def test_documented_payload_keys(self):
        # Bob docs: hook_event_name / tool_name / tool_input
        r = self.run_hook({"hook_event_name": "PreToolUse", "tool_name": "read_file",
                           "tool_input": {"path": "x/campaign_response.str"}})
        self.assertEqual(r.returncode, 2)
        r = self.run_hook({"hook_event_name": "PreToolUse", "tool_name": "read_file",
                           "tool_input": {"path": "x/campaign_response.gui.py"}})
        self.assertEqual(r.returncode, 0)  # the GUI code is text and may be read


class PromptHookTests(unittest.TestCase):
    def test_malformed_json_does_not_block(self):
        r = subprocess.run([sys.executable, str(TOOL / "hooks" / "hook_prompt.py")], input=b"{not json",
                           capture_output=True, cwd=str(TOOL))
        self.assertEqual(r.returncode, 0)

    def test_prompt_without_str(self):
        r = subprocess.run([sys.executable, str(TOOL / "hooks" / "hook_prompt.py")],
                           input=json.dumps({"prompt": "hello"}).encode(), capture_output=True, cwd=str(TOOL))
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, b"")


class PromptHookWorkspaceTests(unittest.TestCase):
    """The prompt hook in a temporary workspace with a seeded stage-1 cache (no clemb)."""

    def setUp(self):
        sys.path.insert(0, str(HERE))
        import fixture_ctx as fx
        from test_gui_import import DecodeStage2Tests
        self.fx = fx
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.env = dict(os.environ, STRCODEC_STATE_DIR=str(self.root / "_state"), PYTHONIOENCODING="utf-8")
        (self.root / "samples").mkdir()
        self.sp = self.root / "samples" / "campaign_response.str"
        self.sp.write_bytes(b"seeded")
        helper = DecodeStage2Tests()
        helper.sp, helper.cfg = self.sp, load_config()
        helper.seed()
        self.gui = self.sp.with_name("campaign_response.gui.py")

    def tearDown(self):
        self.tmp.cleanup()

    def hook(self, prompt: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", str(TOOL / "hooks" / "hook_prompt.py")],
                              input=json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": prompt}).encode("utf-8"),
                              capture_output=True, cwd=str(self.root), env=self.env, timeout=120)

    def test_mention_then_paste_then_said_so(self):
        r = self.hook("samples/campaign_response.str を説明して")
        out = r.stdout.decode("utf-8")
        self.assertEqual(r.returncode, 0)
        self.assertIn('stage="structure"', out)
        self.assertIn("[campaign_response.gui.py](samples/campaign_response.gui.py)", out)
        self.assertIn("<strcodec-instructions>", out)
        self.assertTrue(self.gui.exists())
        self.assertEqual(self.hook("貼りました").stdout, b"")  # nothing pasted yet
        self.gui.write_text(self.gui.read_text(encoding="utf-8") + self.fx.raw(), encoding="utf-8")
        r = self.hook("貼りました")
        out = r.stdout.decode("utf-8")
        self.assertIn('stage="full"', out)
        self.assertIn("取り込みました", out)
        self.assertEqual(self.hook("貼りました").stdout, b"")  # imported once only

    def test_code_in_prompt_is_saved_and_blocked(self):
        r = self.hook("取り込んで\n" + self.fx.gui_simulated())
        self.assertEqual(r.returncode, 2)
        err = r.stderr.decode("utf-8")
        self.assertIn("campaign_response.gui.py", err)
        self.assertIn("依頼文だけをもう一度", err)
        self.assertEqual(r.stdout, b"")
        self.assertTrue(guiimport_has_code(self.gui))
        meta = json.loads((self.root / "samples" / "campaign_response.strcode" / "meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["stage"], "full")

    def test_unknown_code_is_blocked_and_parked(self):
        code = self.fx.raw().replace('findByID("id', 'findByID("zz')
        r = self.hook(code)
        self.assertEqual(r.returncode, 2)
        self.assertIn("判断できませんでした", r.stderr.decode("utf-8"))
        self.assertTrue(list((self.root / "_state").glob("unmatched_gui_code_*.py")))


def guiimport_has_code(p: Path) -> bool:
    import guiimport
    return guiimport.read_gui(p).has_code


if __name__ == "__main__":
    unittest.main()
