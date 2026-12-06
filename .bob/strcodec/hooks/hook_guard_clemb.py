"""PreToolUse hook: SPSS Modeler's clemb.exe may only be started through spss-clemb-mcp (execute_clemb).

Blocks shell / PowerShell commands that start clemb.exe directly (and strcodec's own direct mode), and tells the
agent to use the MCP tool instead. Active while clemb_via is "mcp" (the default) and guard_clemb is true.

Bob (matcher ^execute_command$): {"hook_event_name": "PreToolUse", "tool_name": "execute_command", "tool_input": {"command": ...}}
exit 2 blocks the tool call (stderr carries the reason, shown to the agent); exit 0 lets it run.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import load_config, log, setup_utf8_stdio  # noqa: E402

SHELL_TOOLS = ("execute_command",)

# clemb started as a command: at the start of a command segment (after ; & | && || ( or a PowerShell call operator
# `&`), optionally quoted and with a path, optionally with .exe -- or through a launcher (Start-Process, cmd /c,
# Invoke-Expression, start). "clemb.exe" anywhere is treated as a launch as well.
_SEG = r"(?:^|[;&|(\n]|\bthen\b|\bdo\b)\s*(?:&\s*)?"
_LAUNCH = r"(?:start-process|saps|start|cmd(?:\.exe)?\s+/[ck]|invoke-expression|iex|powershell(?:\.exe)?|pwsh(?:\.exe)?)\b[^;&|\n]*?"
_EXE = r"""["']?(?:[^\s"';&|]*[\\/])?clemb(?:\.exe)?["']?(?=\s|$|;|&|\|)"""
# a path ending in /clemb or \clemb (a quoted path may contain spaces)
_PATHEND = r"""[\\/]clemb(?:\.exe)?["']?(?=\s|$|;|&|\|)"""
CLEMB_RE = re.compile(r"(?:%s%s|%s%s|%s|\bclemb\.exe\b)" % (_SEG, _EXE, _LAUNCH, _EXE, _PATHEND), re.I | re.M)
# strcodec forced into direct mode from the command line
DIRECT_RE = re.compile(r"STRCODEC_CLEMB_VIA\s*[:=]\s*['\"]?direct|selftest\.py\b[^;&|\n]*--direct", re.I)


def blocked_reason(command: str) -> str | None:
    if CLEMB_RE.search(command or ""):
        return "starts clemb.exe directly"
    if DIRECT_RE.search(command or ""):
        return "switches strcodec to direct clemb mode (STRCODEC_CLEMB_VIA=direct)"
    return None


def main() -> int:
    setup_utf8_stdio()
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
    except Exception:
        return 0
    cfg = load_config()
    from clemb_runner import clemb_via
    if not cfg.get("guard_clemb", True) or clemb_via(cfg) != "mcp":
        return 0
    tool = str(data.get("tool_name") or data.get("tool") or "")
    if tool not in SHELL_TOOLS:
        return 0
    ti = data.get("tool_input") or data.get("input") or {}
    command = str(ti.get("command") or "") if isinstance(ti, dict) else ""
    why = blocked_reason(command)
    if not why:
        return 0
    print("\n".join([
        "[strcodec] blocked: this command %s." % why,
        "In this workspace SPSS Modeler (clemb.exe) is run ONLY through the MCP server spss-clemb-mcp:",
        "  - Jython script: execute_clemb(script_file=..., working_directory=..., log_file=...)",
        "  - strcodec steps that need Modeler print `NEEDS_CLEMB` with the exact execute_clemb arguments;",
        "    call execute_clemb with them, then re-run the printed strcodec command.",
    ]), file=sys.stderr)
    log("hook_guard_clemb: blocked %s command (%s): %s" % (tool, why, command[:200]), "hooks.log")
    return 2


if __name__ == "__main__":
    sys.exit(main())
