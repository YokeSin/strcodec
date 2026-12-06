"""Integration self-test (needs SPSS Modeler clemb.exe, ~2 minutes).

  python .bob/strcodec/tests/selftest.py <file.str> --direct [--gui <code.gui.py>] [--retrain]

--direct is required: this developer test starts clemb.exe itself (strcodec's direct mode), bypassing
spss-clemb-mcp. Run it yourself in a terminal; agents are blocked from it by the guard-clemb hook.

Copies the stream (and its GUI code: --gui, or <name>.gui.py next to the .str) into a temp directory, then
  decode (stage 1, structure only) -> put the GUI code in place -> decode (stage 2) -> rebuild --run -> verify
and optionally the same with --retrain. Exit 0 when every step passes.
For the bundled sample without a real GUI capture:
  --gui .bob/strcodec/tests/fixtures/campaign_response_gui_simulated.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "strcodec.py"


def run(args, cwd, env):
    print("$", " ".join(args))
    r = subprocess.run([sys.executable, str(TOOL)] + args, cwd=cwd, capture_output=True, encoding="utf-8",
                       errors="replace", env=env)
    print(r.stdout[-2500:])
    if r.stderr.strip():
        print("stderr:", r.stderr[-1500:])
    return r.returncode, r.stdout


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0].startswith("-"):
        print(__doc__)
        return 2
    if "--direct" not in args:
        print("selftest starts clemb.exe directly (not through spss-clemb-mcp). Add --direct to confirm.")
        return 2
    src = Path(args[0]).resolve()
    retrain = "--retrain" in args
    gui = None
    if "--gui" in args:
        gui = Path(args[args.index("--gui") + 1]).resolve()
    elif src.with_name(src.stem + ".gui.py").exists():
        gui = src.with_name(src.stem + ".gui.py")
    tmp = Path(tempfile.mkdtemp(prefix="strcodec_selftest_"))
    env = dict(os.environ, STRCODEC_STATE_DIR=str(tmp / "_state"), STRCODEC_CLEMB_VIA="direct")
    work = tmp / src.name
    shutil.copy2(src, work)
    ok = True
    rc, _ = run(["decode", str(work), "--json"], tmp, env)
    ok &= rc == 0
    if gui is None:
        print("no GUI code given (--gui) and no %s.gui.py next to the stream: stage 1 only" % src.stem)
        ok &= run(["status"], tmp, env)[0] == 0
        print("SELFTEST", "PASS (stage 1 only)" if ok else "FAIL", "(artifacts in %s)" % tmp)
        return 0 if ok else 1
    target = work.with_name(work.stem + ".gui.py")
    target.write_bytes(target.read_bytes() + gui.read_bytes() if target.exists() else gui.read_bytes())
    rc, out = run(["decode", str(work), "--json"], tmp, env)
    ok &= rc == 0 and json.loads(out).get("stage") == "full"
    ok &= run(["status"], tmp, env)[0] == 0
    ok &= run(["rebuild", str(work), "--run"], tmp, env)[0] == 0
    rebuilt = tmp / (src.stem + "_rebuilt.str")
    rc, out = run(["verify", str(work), str(rebuilt)], tmp, env)
    ok &= rc == 0 and "PROPERTIES_MATCH" in out
    if retrain:
        retrained = tmp / (src.stem + "_retrained.str")
        ok &= run(["rebuild", str(work), "--run", "--retrain", "--out", str(retrained)], tmp, env)[0] == 0
        ok &= run(["verify", str(work), str(retrained)], tmp, env)[0] == 0
    print("SELFTEST", "PASS" if ok else "FAIL", "(artifacts in %s)" % tmp)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
