"""strcodec - SPSS Modeler .str <-> Jython codec CLI.

  decode      <file.str> [--force] [--quiet] [--json] [--max-lines N] [--no-template]
  guide       <file.str>           (how to copy the node code out of the Modeler GUI into <name>.gui.py)
  rebuild     <file.str | dir.strcode> [--out X.str] [--retrain] [--map OLD=NEW ...] [--no-validate] [--run]
              [--coding-header] [--allow-stale] [--allow-issues]
  report      <file.str | dir.strcode> [--allow-issues]
  verify      <a.str> <b.str> [--force] [--strict] [--no-readback]
  prewarm     [--background] [--max N] [--root DIR]
  status      [--root DIR]
  python-info                      (which CPython is used / would be used, and why)
  hook        <prompt | session-start | guard-read | guard-clemb>   (entry points for the Bob lifecycle hooks)

Run through the launcher so that the same CPython 3.10+ is used every time (the one on PATH, i.e. the one
spss-clemb-mcp uses; IBM SPSS Modeler's bundled CPython only as a fallback):   .bob\\strcodec\\strcodec.cmd <command> ...
"""
from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (CLI_HINT, TOOL_DIR, find_str_files, load_config, log, python_cmd_prefix, read_json, read_text,  # noqa: E402
                    rel_to, setup_utf8_stdio, spawn_detached, strcode_dir_for, to_posix, write_text)


def cmd_decode(a) -> int:
    from decode import DecodeError, decode_stream
    cfg = load_config()
    try:
        r = decode_stream(a.path, cfg, force=a.force, make_template=not a.no_template)
    except DecodeError as e:
        print("[strcodec] decode failed: %s" % e, file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps({"dir": to_posix(r["dir"]), "cached": r["cached"], "stage": r["stage"],
                          "gui_path": to_posix(r["gui_path"]), "gui_state": r["gui_state"], "gui_error": r["gui_error"],
                          "meta": r["meta"]}, ensure_ascii=False, indent=1))
    elif not a.quiet:
        text = read_text(r["summary_path"])
        if a.max_lines:
            lines = text.splitlines()
            if len(lines) > a.max_lines:
                text = "\n".join(lines[: a.max_lines]) + "\n... (truncated; full text: %s)\n" % to_posix(r["summary_path"])
        print(text, end="")
    if r.get("backup"):
        print("[strcodec] note: your edited stream.py was backed up to %s" % r["backup"], file=sys.stderr)
    if r.get("template_created"):
        print("[strcodec] created %s (paste the GUI code there)" % to_posix(r["gui_path"]), file=sys.stderr)
    if r["stage"] != "full":
        print("[strcodec] stage: structure only (%s)%s" % (
            r["gui_state"], (": " + r["gui_error"]) if r.get("gui_error") else ""), file=sys.stderr)
    return 0


def cmd_guide(a) -> int:
    from decode import DecodeError, decode_stream
    import guiimport
    cfg = load_config()
    root = Path.cwd()
    sp = Path(a.path).resolve()
    if not sp.is_file():
        print("[strcodec] not found: %s" % a.path, file=sys.stderr)
        return 1
    try:
        r = decode_stream(sp, cfg, root=root)
    except DecodeError as e:
        print("[strcodec] decode failed: %s" % e, file=sys.stderr)
        return 1
    if r["stage"] == "full":
        print("[strcodec] %s: the settings are already imported from %s (stream.py is ready). After changing the "
              "stream, paste the new code over the old one and run decode again." % (sp.name, rel_to(r["gui_path"], root)))
        print("")
    if r.get("gui_error"):
        print("取り込めませんでした: %s" % r["gui_error"])
        print("")
    print(guiimport.guide_text(sp, r["gui_path"], root, cfg))
    return 0


def _parse_map(items) -> list[tuple[str, str]]:
    out = []
    for it in items or []:
        if "=" not in it:
            raise SystemExit("--map expects OLD=NEW, got: %s" % it)
        old, new = it.split("=", 1)
        out.append((old.replace("\\", "/"), new.replace("\\", "/")))
    return out


def cmd_rebuild(a) -> int:
    import rebuild
    cfg = load_config()
    if a.coding_header and a.run:
        print("[strcodec] --coding-header is for the Modeler GUI only: clemb rejects a coding declaration, "
              "so it cannot be combined with --run", file=sys.stderr)
        return 2
    try:
        prep = rebuild.prepare(a.target, cfg, out=a.out, retrain=a.retrain, path_map=_parse_map(a.map),
                               validate=not a.no_validate, coding_header=a.coding_header, allow_stale=a.allow_stale)
    except rebuild.RebuildError as e:
        print("[strcodec] rebuild failed: %s" % e, file=sys.stderr)
        return 1
    from clemb_runner import NEEDS_CLEMB_EXIT, clemb_via, format_job, make_job
    if a.run and clemb_via(cfg) == "mcp":
        # MCP mode: strcodec does not start clemb.exe itself; hand the generated script to spss-clemb-mcp
        job = make_job("rebuild", "run the generated rebuild script -> %s" % prep["out_str"].name if isinstance(
            prep["out_str"], Path) else "run the generated rebuild script", prep["script"], prep["strcode_dir"],
            prep["log"], sentinel=rebuild.REBUILD_MARK)
        print("[strcodec] rebuild script generated: %s (%d lines)" % (to_posix(prep["script"]), prep["script_lines"]))
        for w in prep["warnings"]:
            print("[strcodec] warning: %s" % w)
        print(format_job(job, then="%s report \"%s\"%s" % (CLI_HINT, to_posix(Path(a.target)),
                                                             " --allow-issues" if a.allow_issues else "")))
        return NEEDS_CLEMB_EXIT
    if not a.run:
        if a.json:
            print(json.dumps({k: to_posix(v) if isinstance(v, Path) else v for k, v in prep.items()}, ensure_ascii=False, indent=1))
        else:
            print("[strcodec] rebuild script generated: %s (%d lines)" % (to_posix(prep["script"]), prep["script_lines"]))
            print("[strcodec] output stream will be: %s" % to_posix(prep["out_str"]))
            for w in prep["warnings"]:
                print("[strcodec] warning: %s" % w)
            print("[strcodec] run it with:  %s" % rebuild.mcp_hint(prep))
            print("[strcodec] then:  %s report \"%s\"" % (CLI_HINT, to_posix(prep["strcode_dir"])))
        return 0
    res = rebuild.run(prep, cfg)
    print(res["report_text"], end="")
    return _rebuild_exit(rebuild.classify(res["result"]), a.allow_issues)


def _rebuild_exit(c: dict, allow_issues: bool) -> int:
    """exit 0 only for STATUS OK / OK WITH WARNINGS; --allow-issues accepts anything that was saved."""
    if c["ok"]:
        return 0
    if allow_issues and c["saved"]:
        print("[strcodec] STATUS %s accepted because of --allow-issues" % c["status"], file=sys.stderr)
        return 0
    return 1


def cmd_report(a) -> int:
    import rebuild
    src = rebuild.rebuild_source_of(a.target)
    if src is not None:
        # the rebuilt .str was given: its report lives with the stream it was rebuilt from
        print("[strcodec] %s was rebuilt from %s; showing that rebuild's report" % (Path(a.target).name, src.name),
              file=sys.stderr)
        d = src
    else:
        try:
            d = rebuild.resolve_strcode_dir(a.target)
        except rebuild.RebuildError as e:
            print("[strcodec] %s" % e, file=sys.stderr)
            return 1
    prep = rebuild.prep_for_report(d)
    result = rebuild.load_result(prep)
    if result:
        prep["out_str"] = result.get("out_str", prep["out_str"])
        prep["retrain"] = result.get("retrain")
    tail = ""
    if result is None and prep["log"].exists():
        lines = [ln for ln in read_text(prep["log"]).splitlines() if ln.strip()]
        tail = "\n".join(lines[-30:])
    text = rebuild.render_report(prep, result, tail=tail)
    write_text(prep["report"], text)
    print(text, end="")
    return _rebuild_exit(rebuild.classify(result), a.allow_issues)


def cmd_verify(a) -> int:
    from decode import DecodeError, decode_stream
    import verify
    cfg = load_config()
    try:
        # A: its imported GUI code (stream.py) lists the properties to compare; B (e.g. *_rebuilt.str): stage 1 only
        ra = decode_stream(a.a, cfg, force=a.force, make_template=False)
        rb = decode_stream(a.b, cfg, force=a.force, stage2=False, make_template=False)
    except DecodeError as e:
        print("[strcodec] verify failed: %s" % e, file=sys.stderr)
        return 1
    sa = read_json(Path(ra["dir"]) / "structure.json")
    sb = read_json(Path(rb["dir"]) / "structure.json")
    readback = spec = note = None
    if a.no_readback:
        note = "skipped (--no-readback)"
    elif ra["stage"] != "full":
        note = "the settings of %s are not imported (paste the GUI code into %s and decode it)" % (
            Path(a.a).name, rel_to(ra["gui_path"], Path.cwd()))
    else:
        spec = verify.readback_spec(read_text(Path(ra["dir"]) / "stream.py"), sa, to_posix(Path(a.a).resolve()),
                                    to_posix(Path(a.b).resolve()))
        readback, err = verify.run_readback(spec, Path(ra["dir"]) / "verify", cfg)
        if readback is None:
            note = err
    ok, props_ok, lines = verify.compare(sa, sb, Path(a.a).name, Path(a.b).name, readback=readback, spec=spec,
                                         readback_note=note)
    print("\n".join(lines))
    return 0 if (ok and (props_ok or not a.strict)) else 1


def cmd_prewarm(a) -> int:
    cfg = load_config()
    root = Path(a.root or Path.cwd()).resolve()
    if a.background:
        # inherit the current interpreter and its isolation flags (never switch to another Python)
        cmd = python_cmd_prefix() + [str(TOOL_DIR / "strcodec.py"), "prewarm", "--root", str(root), "--max", str(a.max)]
        spawn_detached(cmd, root)
        print("[strcodec] prewarm started in background (max %d files)" % a.max)
        return 0
    from clemb_runner import clemb_via
    from decode import DecodeError, decode_stream, stream_state
    # stage 1 for streams not decoded yet; stage 2 for pasted GUI code. No .gui.py templates are created here.
    # MCP mode: stage 1 needs spss-clemb-mcp (an agent), so only the clemb-free stage 2 is done in the background.
    wanted = ("not-decoded", "stale", "needs-import") if clemb_via(cfg) == "direct" else ("needs-import",)
    done = 0
    for f in find_str_files(root, cfg):
        if done >= a.max:
            break
        if stream_state(f, cfg)["state"] not in wanted:
            continue
        try:
            decode_stream(f, cfg, root=root, make_template=False)
            done += 1
            print("[strcodec] prewarmed %s" % rel_to(f, root))
        except DecodeError as e:
            log("prewarm failed for %s: %s" % (f, e))
            print("[strcodec] prewarm failed for %s: %s" % (rel_to(f, root), str(e).splitlines()[0]))
    return 0


def cmd_status(a) -> int:
    from decode import STATE_LABELS, stream_state
    from pyfind import format_current
    cfg = load_config()
    root = Path(a.root or Path.cwd()).resolve()
    print(format_current())
    try:
        from clemb_runner import find_clemb
        print("clemb:  %s" % find_clemb(cfg))
    except FileNotFoundError as e:
        print("clemb:  NOT FOUND (%s)" % e)
    files = find_str_files(root, cfg)
    if not files:
        print("no .str files under %s" % root)
        return 0
    for f in files:
        s = stream_state(f, cfg)
        print("%-13s %8d bytes  %s  (%s)" % (s["state"], f.stat().st_size, rel_to(f, root), STATE_LABELS[s["state"]]))
        if s["state"] != "not-decoded":
            gp = s["gui"]
            print("%s GUI code: %s%s" % (" " * 23, rel_to(gp, root), "" if gp.exists() else " (not created yet)"))
        if s.get("error"):
            print("%s error: %s" % (" " * 23, s["error"]))
    return 0


def cmd_python_info(a) -> int:
    from pyfind import format_current, resolve
    print(format_current())
    chosen, cands = resolve()
    print("candidates (resolution order of strcodec.cmd; first OK wins):")
    for c in cands:
        mark = "OK " if c.ok else "-- "
        print("  %s [%s] %s : %s" % (mark, c.source, c.path, c.detail))
    if chosen is None:
        print("no usable CPython 3.10+ found. Set STRCODEC_PYTHON or write the path into %s" % (TOOL_DIR / "python.path"))
        return 1
    print("launcher would use: %s (%s)" % (chosen.path, chosen.source))
    return 0


def cmd_hook(a) -> int:
    mod = importlib.import_module("hooks.hook_" + a.name.replace("-", "_"))
    return int(mod.main() or 0)


def main(argv=None) -> int:
    setup_utf8_stdio()
    p = argparse.ArgumentParser(prog="strcodec", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("decode", help="decode a .str into <stem>.strcode/ and print summary.md")
    d.add_argument("path")
    d.add_argument("--force", action="store_true", help="ignore the cache and decode again")
    d.add_argument("--quiet", action="store_true")
    d.add_argument("--json", action="store_true")
    d.add_argument("--max-lines", type=int, default=0)
    d.add_argument("--no-template", action="store_true", help="do not create an empty <name>.gui.py next to the .str")
    d.set_defaults(fn=cmd_decode)
    g = sub.add_parser("guide", help="how to copy the node code from the Modeler GUI into <name>.gui.py (creates the template)")
    g.add_argument("path")
    g.set_defaults(fn=cmd_guide)
    r = sub.add_parser("rebuild", help="generate the Jython rebuild script from stream.py (add --run to execute it with clemb)")
    r.add_argument("target")
    r.add_argument("--out", help="output .str path (default: <stem>_rebuilt.str next to the source)")
    r.add_argument("--retrain", action="store_true", help="rebuild nuggets by running builders instead of transplanting .nod files")
    r.add_argument("--map", action="append", help="path prefix mapping OLD=NEW (repeatable)")
    r.add_argument("--no-validate", action="store_true")
    r.add_argument("--run", action="store_true", help="run the generated script with clemb.exe now and write the report")
    r.add_argument("--coding-header", action="store_true", help="add a utf-8 coding header (Modeler GUI only; not with --run)")
    r.add_argument("--allow-stale", action="store_true",
                   help="rebuild even if the original .str changed since decode, the tool version differs or a .nod is missing")
    r.add_argument("--allow-issues", action="store_true",
                   help="with --run: exit 0 as long as the stream was saved, even with failures/count mismatches")
    r.add_argument("--json", action="store_true")
    r.set_defaults(fn=cmd_rebuild)
    rp = sub.add_parser("report", help="render the report of the last rebuild run (e.g. after running it via spss-clemb-mcp)")
    rp.add_argument("target")
    rp.add_argument("--allow-issues", action="store_true", help="exit 0 as long as the stream was saved")
    rp.set_defaults(fn=cmd_report)
    v = sub.add_parser("verify", help="compare two streams: structure (exit code) and property values (informational, --strict)")
    v.add_argument("a")
    v.add_argument("b")
    v.add_argument("--force", action="store_true")
    v.add_argument("--strict", action="store_true", help="exit 1 also when property values or stream settings differ")
    v.add_argument("--no-readback", action="store_true", help="compare structure and stream settings only (no clemb run)")
    v.set_defaults(fn=cmd_verify)
    pw = sub.add_parser("prewarm", help="import pasted GUI code (and, with clemb_via=direct, stage-1 decode of not-yet-decoded .str files)")
    pw.add_argument("--background", action="store_true")
    pw.add_argument("--max", type=int, default=10)
    pw.add_argument("--root")
    pw.set_defaults(fn=cmd_prewarm)
    st = sub.add_parser("status", help="show the Python/clemb in use and list .str files with their cache state")
    st.add_argument("--root")
    st.set_defaults(fn=cmd_status)
    pi = sub.add_parser("python-info", help="show which CPython strcodec.cmd would select and why")
    pi.set_defaults(fn=cmd_python_info)
    hk = sub.add_parser("hook", help="run a Bob lifecycle hook (reads the hook payload from stdin)")
    hk.add_argument("name", choices=["prompt", "session-start", "guard-read", "guard-clemb"])
    hk.set_defaults(fn=cmd_hook)
    raw = list(sys.argv[1:] if argv is None else argv)
    a = p.parse_args(raw)
    from clemb_runner import NEEDS_CLEMB_EXIT, ClembRequired, format_job
    try:
        return a.fn(a)
    except ClembRequired as e:
        # MCP mode: the step needs SPSS Modeler -> tell the agent exactly what to run through spss-clemb-mcp
        print(format_job(e.job, then=_same_command(raw)))
        return NEEDS_CLEMB_EXIT


def _same_command(raw: list) -> str:
    """The command to re-run after the execute_clemb job (without --force, which would prepare a new job)."""
    parts = [CLI_HINT]
    for x in raw:
        if x == "--force":
            continue
        x = x.replace("\\", "/")
        parts.append('"%s"' % x if (" " in x or not x.startswith("-")) and not x.isalpha() else x)
    return " ".join(parts)


if __name__ == "__main__":
    sys.exit(main())
