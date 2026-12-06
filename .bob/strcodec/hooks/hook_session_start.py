"""Bob SessionStart hook: list the .str files of the workspace with their state and start the background prewarm.

stdout is injected into the model context as session information. Always exits 0 (SessionStart cannot block).
States: full (設定値まで取り込み済み) / pending (GUI のコードの貼り付け待ち) / needs-import / gui-stale / gui-error /
not-decoded / stale / needs-clemb. The background prewarm imports GUI code that was already pasted (stage 2, no
clemb); with clemb_via "direct" it also runs stage 1 for streams not decoded yet (in "mcp" mode stage 1 needs the
agent and spss-clemb-mcp). It never creates <name>.gui.py templates (those are created when the user asks about a
stream).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import (CLI_HINT, TOOL_DIR, find_str_files, load_config, log, python_cmd_prefix, rel_to,  # noqa: E402
                    setup_utf8_stdio, spawn_detached)


def main() -> int:
    setup_utf8_stdio()
    try:
        sys.stdin.buffer.read()  # consume payload; not needed
    except Exception:
        pass
    cfg = load_config()
    root = Path.cwd()
    try:
        files = find_str_files(root, cfg)
    except Exception as e:
        log("hook_session_start: scan failed: %s" % e, "hooks.log")
        return 0
    if not files:
        return 0
    from clemb_runner import clemb_via
    from decode import STATE_LABELS, stream_state
    via = clemb_via(cfg)
    # MCP mode: stage 1 needs an agent (spss-clemb-mcp), so the background prewarm only imports pasted GUI code
    todo_states = ("not-decoded", "stale", "needs-import") if via == "direct" else ("needs-import",)
    todo = 0
    print("<spss-stream-index>")
    print("SPSS Modeler stream files (.str, binary) in this workspace:")
    for f in files:
        try:
            s = stream_state(f, cfg)
        except Exception:
            s = {"state": "not-decoded", "gui": None, "dir": None}
        if s["state"] in todo_states:
            todo += 1
        extra = ""
        if s["state"] == "full":
            extra = " -> %s/summary.md, stream.py" % rel_to(s["dir"], root)
        elif s["state"] in ("pending", "gui-stale", "gui-error") and s.get("gui") is not None:
            extra = " -> structure only; settings come from %s (GUI copy)" % rel_to(s["gui"], root)
        print("- %s (%d bytes) [%s: %s]%s" % (rel_to(f, root), f.stat().st_size, s["state"], STATE_LABELS[s["state"]], extra))
    print("Rules: never read .str/.nod with read_file. To inspect a stream use skill `spss-str-decode` "
          "(%s decode \"<path>\"; cached). The node settings come from <name>.gui.py next to the .str: the code the user "
          "copies once from the Modeler GUI (%s guide \"<path>\" prints the instructions). "
          "To reproduce/modify a stream use skill `spss-str-rebuild`." % (CLI_HINT, CLI_HINT))
    if via == "mcp":
        print("SPSS Modeler (clemb.exe) is used ONLY through spss-clemb-mcp (execute_clemb): never start clemb.exe from "
              "a shell or PowerShell. When a strcodec command prints `NEEDS_CLEMB` (exit 3), call execute_clemb with the "
              "printed arguments, then re-run the printed strcodec command.")
    print("</spss-stream-index>")
    if todo and cfg.get("prewarm", True):
        try:
            # inherit this interpreter and its isolation flags (never switch to another Python)
            cmd = python_cmd_prefix() + [str(TOOL_DIR / "strcodec.py"), "prewarm", "--root", str(root),
                                         "--max", str(int(cfg.get("prewarm_max_files", 10)))]
            spawn_detached(cmd, root)
            log("hook_session_start: prewarm spawned for %d file(s)" % todo, "hooks.log")
        except Exception as e:
            log("hook_session_start: prewarm spawn failed: %s" % e, "hooks.log")
    return 0


if __name__ == "__main__":
    sys.exit(main())
