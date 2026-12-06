"""Decode a .str into <stem>.strcode/ in two stages.

stage 1 (clemb, documented API only, cached by the .str sha256 + tool version):
    structure.json (nodes, ids, kinds, positions, links, stream settings, parameters), nuggets/*.nod, ...
    -> summary.md in "structure only" mode
stage 2 (CPython only, seconds; runs when <stem>.gui.py next to the .str contains the node code that the user
copied from the Modeler GUI: Tools > Standalone Script, Shift+Ctrl+P):
    align the GUI code with structure.json by node ID -> stream.py, full summary.md

<stem>.gui.py is user input (not a derived file): it lives next to the .str, never inside .strcode/.
"""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

import summarize
import transform
from clemb_runner import ClembRequired, clemb_via, make_job, parse_sentinel, run_jython, write_job_script
from common import (CLI_HINT, TOOL_DIR, gui_path_for, is_rebuilt_output, log, now_iso, pid_alive, read_json, read_text,
                    sha256_file, sha256_text, stamp, strcode_dir_for, to_posix, write_json, write_text)
import guiimport

RESULT_MARK = "===STRCODEC_RESULT==="
ERROR_MARK = "===STRCODEC_ERROR==="
STAGE1_ARTIFACTS = ("structure.json", "_extract.log", "generated_raw.py", "stream.py")
STAGE1_DIRS = ("nuggets", "supernodes", "opaque")
JOB_JSON = "_clemb_job.json"        # MCP mode: the pending stage-1 job (what to run, for which .str)
JOB_SCRIPT = "_strcodec_extract.py"  # MCP mode: the stage-1 Jython handed to execute_clemb
GUI_IMPORT_JSON = "gui_import.json"   # survives re-decodes: which GUI code was imported for which .str


class DecodeError(Exception):
    pass


class DirLock:
    def __init__(self, out_dir: Path, wait_sec: int = 120, stale_sec: int = 900):
        self.path = out_dir / ".lock"
        self.wait_sec = wait_sec
        self.stale_sec = stale_sec

    def __enter__(self):
        deadline = time.time() + self.wait_sec
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                return self
            except FileExistsError:
                try:
                    age = time.time() - self.path.stat().st_mtime
                    owner = int((self.path.read_text(encoding="utf-8", errors="ignore").strip() or "0"))
                except (FileNotFoundError, ValueError):
                    continue
                if age > self.stale_sec or (owner and not pid_alive(owner)):
                    # stale (old, or the owning process is gone, e.g. a killed background prewarm)
                    try:
                        self.path.unlink()
                    except OSError:
                        pass
                    continue
                if time.time() > deadline:
                    raise DecodeError("timed out waiting for another decode of the same stream (%s)" % self.path)
                time.sleep(2)

    def __exit__(self, *exc):
        try:
            self.path.unlink()
        except OSError:
            pass


def meta_path(out_dir: Path) -> Path:
    return out_dir / "meta.json"


def referenced_nods(structure: dict) -> list[str]:
    out: list[str] = []

    def walk(nodes):
        for n in nodes or []:
            if n.get("nod"):
                out.append(str(n["nod"]))
            if n.get("children"):
                walk(n["children"].get("nodes"))
    walk(structure.get("nodes"))
    return out


def is_stage1_valid(str_path: Path, out_dir: Path, cfg: dict, sha: str | None = None) -> bool:
    """Stage 1 cache usable: meta/structure.json present, same tool version and .str sha256, every saved .nod exists."""
    mp = meta_path(out_dir)
    for req in (mp, out_dir / "structure.json"):
        if not req.exists():
            return False
    try:
        meta = read_json(mp)
    except Exception:
        return False
    if meta.get("tool_version") != cfg.get("tool_version"):
        return False
    sha = sha or sha256_file(str_path)
    if meta.get("sha256") != sha:
        return False
    try:
        for nod in referenced_nods(read_json(out_dir / "structure.json")):
            if not (out_dir / nod).is_file():
                return False
    except Exception:
        return False
    return True


def is_cache_valid(str_path: Path, out_dir: Path, cfg: dict, sha: str | None = None) -> bool:
    """Fully decoded and current: stage 1 valid AND stage 2 done with the current <stem>.gui.py."""
    if not is_stage1_valid(str_path, out_dir, cfg, sha):
        return False
    try:
        meta = read_json(meta_path(out_dir))
    except Exception:
        return False
    if meta.get("stage") != "full" or not (out_dir / "stream.py").exists() or not (out_dir / "summary.md").exists():
        return False
    g = guiimport.read_gui(gui_path_for(str_path, cfg))
    return g.has_code and g.sha256 == meta.get("gui_sha256")


# --------------------------------------------------------------------------- state (status / hooks)
STATE_LABELS = {
    "full": "完了",
    "pending": "貼り付け待ち",
    "needs-import": "取り込み待ち（次の decode / プロンプトで取り込み）",
    "gui-stale": "古い（.str が変わったので GUI から取り直し）",
    "gui-error": "取り込みエラー",
    "not-decoded": "未デコード",
    "stale": "古い（.str が変わった。再デコードが必要）",
    "needs-clemb": "Modeler での読み取り待ち（spss-clemb-mcp の execute_clemb で実行）",
}


def stream_state(str_path: Path, cfg: dict) -> dict:
    """Cheap state of one .str (no clemb, no stage 2): see STATE_LABELS."""
    str_path = Path(str_path)
    out_dir = strcode_dir_for(str_path)
    gp = gui_path_for(str_path, cfg)
    info = {"state": "not-decoded", "gui": gp, "dir": out_dir, "error": None}
    if (out_dir / JOB_JSON).exists() and not meta_path(out_dir).exists():
        info["state"] = "needs-clemb"
        return info
    if not out_dir.exists() or not meta_path(out_dir).exists():
        return info
    try:
        sha = sha256_file(str_path)
    except OSError:
        return info
    if not is_stage1_valid(str_path, out_dir, cfg, sha):
        info["state"] = "stale"
        return info
    meta = read_json(meta_path(out_dir))
    g = guiimport.read_gui(gp)
    imp = _read_gui_import(out_dir)
    if not g.has_code:
        info["state"] = "pending"
    elif meta.get("stage") == "full" and meta.get("gui_sha256") == g.sha256:
        info["state"] = "full"
    elif imp and imp.get("gui_sha256") == g.sha256 and imp.get("str_sha256") != sha:
        info["state"] = "gui-stale"
    elif meta.get("gui_failed_sha256") == g.sha256:
        info["state"] = "gui-error"
        info["error"] = meta.get("gui_error")
    else:
        info["state"] = "needs-import"
    return info


# --------------------------------------------------------------------------- decode
def _result(out_dir: Path, meta: dict, cached: bool, gui_path: Path, gui_state: str, gui_error: str | None,
            template_created: bool, backup: str | None = None, notes: list | None = None) -> dict:
    full = meta.get("stage") == "full"
    return {"dir": out_dir, "cached": cached, "summary_path": out_dir / "summary.md",
            "stream_py": (out_dir / "stream.py") if full else None, "meta": meta, "stage": meta.get("stage"),
            "gui_path": gui_path, "gui_state": gui_state, "gui_error": gui_error, "template_created": template_created,
            "backup": backup, "notes": notes or []}


def decode_stream(str_path: Path | str, cfg: dict, force: bool = False, root: Path | None = None,
                  stage2: bool = True, make_template: bool = True) -> dict:
    """Run stage 1 if needed (clemb), then stage 2 if <stem>.gui.py has code. Never raises for GUI-code problems:
    those are reported as gui_state "gui-error"/"gui-stale" with a message (and in summary.md).

    make_template: create an empty <stem>.gui.py (instructions only) next to the .str if there is none
    (never for strcodec's own *_rebuilt.str output)."""
    str_path = Path(str_path).resolve()
    if not str_path.is_file() or str_path.suffix.lower() != ".str":
        raise DecodeError("not a .str file: %s" % str_path)
    out_dir = strcode_dir_for(str_path)
    root = Path(root or Path.cwd())
    sha = sha256_file(str_path)
    gp = gui_path_for(str_path, cfg)
    rebuilt_output = is_rebuilt_output(str_path, cfg)
    out_dir.mkdir(parents=True, exist_ok=True)
    with DirLock(out_dir, int(cfg.get("lock_wait_sec", 120))):
        backup = None
        cached = True
        if force or not is_stage1_valid(str_path, out_dir, cfg, sha):
            backup = _stage1(str_path, out_dir, cfg, sha)
            cached = False
        meta = read_json(meta_path(out_dir))
        structure = read_json(out_dir / "structure.json")
        template_created = False
        if make_template and not rebuilt_output and not gp.exists():
            guiimport.write_template(gp, str_path, sha)
            template_created = True
            log("gui template created: %s" % gp)
        gui_state, gui_error, notes = "pending", None, []
        g = guiimport.read_gui(gp)
        if stage2 and g.has_code:
            imp = _read_gui_import(out_dir)
            if not force and meta.get("stage") == "full" and meta.get("gui_sha256") == g.sha256 \
                    and (out_dir / "stream.py").exists():
                gui_state = "full"
            elif imp and imp.get("gui_sha256") == g.sha256 and imp.get("str_sha256") != sha:
                gui_state = "gui-stale"
                gui_error = ("%s は前の版の %s から取ったコードです（その後 .str が変わりました）。"
                             "GUI からもう一度取り直して貼り付けてください。" % (gp.name, str_path.name))
            elif not force and meta.get("gui_failed_sha256") == g.sha256:
                gui_state, gui_error = "gui-error", meta.get("gui_error")
            else:
                cached = False
                try:
                    b2, notes = _stage2(str_path, out_dir, cfg, sha, structure, meta, g)
                    backup = backup or b2
                    gui_state = "full"
                except transform.ImportMismatch as e:
                    gui_state, gui_error = "gui-error", str(e)
                    meta.pop("gui_sha256", None)
                    meta["stage"] = "structure"
                    meta["gui_failed_sha256"] = g.sha256
                    meta["gui_error"] = gui_error
                    log("gui import rejected for %s: %s" % (str_path.name, gui_error))
        elif stage2 and meta.get("stage") == "full":
            # the GUI code was removed/emptied after an import: fall back to structure only
            meta["stage"] = "structure"
            meta.pop("gui_sha256", None)
            cached = False
        if gui_state != "full" and meta.get("stage") == "full" and not stage2:
            gui_state = "full"  # stage 2 not requested but a current import exists
        key = "|".join(str(x) for x in (meta.get("stage"), gui_state, gui_error or "", meta.get("gui_sha256") or "",
                                         to_posix(root.resolve()).lower()))
        if not cached or meta.get("summary_key") != key or not (out_dir / "summary.md").exists():
            meta["gui_state"] = gui_state
            meta["summary_key"] = key
            _write_summary(str_path, out_dir, cfg, root, structure, meta, gp, gui_state, gui_error)
            write_json(meta_path(out_dir), meta)
            write_text(out_dir / "README.md", _readme(str_path, meta, gp))
    if make_template and not rebuilt_output:
        guiimport.update_pending(str_path, gp, gui_state == "full")
    return _result(out_dir, meta, cached, gp, gui_state, gui_error, template_created, backup, notes)


def _read_gui_import(out_dir: Path) -> dict | None:
    p = out_dir / GUI_IMPORT_JSON
    try:
        return read_json(p) if p.exists() else None
    except Exception:
        return None


def _backup_edited_stream_py(out_dir: Path) -> str | None:
    sp = out_dir / "stream.py"
    mp = meta_path(out_dir)
    if not sp.exists() or not mp.exists():
        return None
    try:
        old_meta = read_json(mp)
        if sha256_text(read_text(sp)) != old_meta.get("stream_py_sha256"):
            bak = out_dir / ("stream.py.bak-" + stamp())
            shutil.copy2(sp, bak)
            return to_posix(bak)
    except Exception:
        return None
    return None


def _clean(out_dir: Path) -> None:
    """Remove stage-1 derived files. Never touches <stem>.gui.py (it is outside .strcode/), gui_import.json,
    stream.py backups or rebuild/."""
    for d in STAGE1_DIRS:
        p = out_dir / d
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
    for f in STAGE1_ARTIFACTS:
        p = out_dir / f
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass


def _stage1(str_path: Path, out_dir: Path, cfg: dict, sha: str) -> str | None:
    """Stage 1 (structure). direct mode: run clemb now. MCP mode: pick up the output of the job the agent ran
    through spss-clemb-mcp, or prepare that job and raise ClembRequired."""
    via = clemb_via(cfg)
    job_path = out_dir / JOB_JSON
    previous_missing = False
    if via == "mcp" and job_path.exists():
        try:
            job = read_json(job_path)
        except Exception:
            job = {}
        sp = out_dir / "structure.json"
        if job.get("kind") == "extract" and job.get("sha256") == sha:
            if sp.exists() and sp.stat().st_mtime >= float(job.get("prepared_at", 0)) - 1:
                meta = _ingest_stage1(str_path, out_dir, cfg, sha, None, None, job.get("backup"))
                for f in (job_path, out_dir / JOB_SCRIPT):
                    try:
                        f.unlink()
                    except OSError:
                        pass
                return meta.get("backup_of_edited_stream_py")
            previous_missing = True
    backup = _backup_edited_stream_py(out_dir)
    _clean(out_dir)
    template = read_text(TOOL_DIR / "jython" / "extract_stream.py")
    params = {"STR_PATH": to_posix(str_path), "OUT_DIR": to_posix(out_dir), "TOOL_VERSION": cfg["tool_version"]}
    if via == "mcp":
        try:
            meta_path(out_dir).unlink()  # the job's output decides; never mix with an older decode
        except OSError:
            pass
        script = write_job_script(template, out_dir / JOB_SCRIPT, params)
        job = make_job("extract", "read the structure of %s (stage 1, official API only)" % str_path.name,
                       script, out_dir, out_dir / "_extract.log", sentinel=RESULT_MARK, sha256=sha,
                       str_path=to_posix(str_path), backup=backup, previous_missing=previous_missing)
        write_json(job_path, job)
        log("decode stage 1 prepared for spss-clemb-mcp: %s" % str_path)
        raise ClembRequired(job)
    log("decode stage 1 start: %s" % str_path)
    res = run_jython(template, workdir=out_dir, params=params, log_path=out_dir / "_extract.log",
                     timeout=int(cfg.get("clemb_timeout_sec", 600)), cfg=cfg, tag="extract")
    sentinel = parse_sentinel(res.combined, RESULT_MARK)
    if sentinel is None or not (out_dir / "structure.json").exists():
        err = ""
        for line in res.combined.splitlines():
            if line.strip().startswith(ERROR_MARK):
                err = line.strip()
        raise DecodeError("clemb extraction failed (rc=%s). %s\n--- clemb output tail ---\n%s" % (
            res.returncode, err, res.tail(40)))
    _ingest_stage1(str_path, out_dir, cfg, sha, sentinel.get("elapsed_ms"), round(res.elapsed, 1), backup)
    return backup


def _ingest_stage1(str_path: Path, out_dir: Path, cfg: dict, sha: str, extract_ms, clemb_sec, backup) -> dict:
    try:
        structure = read_json(out_dir / "structure.json")
    except Exception as e:
        raise DecodeError("structure.json written by the stage-1 script is unreadable: %s" % e)
    if not isinstance(structure.get("nodes"), list):
        raise DecodeError("structure.json written by the stage-1 script has no node list (the script failed?)")
    nodes = structure.get("nodes", []) or []
    meta = {
        "tool_version": cfg["tool_version"],
        "stage": "structure",
        "source_path": to_posix(str_path),
        "source_name": str_path.name,
        "sha256": sha,
        "size": str_path.stat().st_size,
        "source_mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(str_path.stat().st_mtime)),
        "decoded_at": now_iso(),
        "modeler_version": structure.get("modeler_version", "?"),
        "nodes": len(nodes),
        "links": len(structure.get("links", [])),
        "node_types": sorted(n.get("type", "?") for n in nodes),
        "nuggets": [n.get("var") for n in nodes if n.get("kind") == "applier"],
        "supernodes": [n.get("var") for n in nodes if n.get("kind") == "supernode"],
        "extract_elapsed_ms": extract_ms,
        "clemb_elapsed_sec": clemb_sec,
        "clemb_via": clemb_via(cfg),
        "backup_of_edited_stream_py": backup,
    }
    write_json(meta_path(out_dir), meta)
    log("decode stage 1 done: %s nodes=%s links=%s (%s)" % (str_path.name, meta["nodes"], meta["links"], meta["clemb_via"]))
    return meta


def _stage2(str_path: Path, out_dir: Path, cfg: dict, sha: str, structure: dict, meta: dict,
            g: "guiimport.GuiCode") -> tuple[str | None, list[str]]:
    t0 = time.time()
    aligned, notes = transform.apply_gui_code(g.code, structure, str_path.name)
    notes = list(g.notes) + notes
    header = {
        "source_path": to_posix(str_path), "sha256": sha, "decoded_at": meta.get("decoded_at", now_iso()),
        "tool_version": cfg["tool_version"], "modeler_version": structure.get("modeler_version", "?"),
    }
    stream_py = transform.normalize(aligned, structure, cfg, header)
    backup = _backup_edited_stream_py(out_dir)
    write_text(out_dir / "stream.py", stream_py)
    write_text(out_dir / "generated_raw.py", g.code)  # what was imported (template comments removed); reference only
    write_json(out_dir / "structure.json", structure)  # now with modified_props from the GUI code
    meta.update({
        "stage": "full",
        "gui_path": to_posix(gui_path_for(str_path, cfg)),
        "gui_sha256": g.sha256,
        "gui_encoding": g.encoding,
        "gui_imported_at": now_iso(),
        "stream_py_sha256": sha256_text(stream_py),
        "stream_py_lines": stream_py.count("\n"),
        "generated_raw_lines": g.code.count("\n"),
        "import_notes": notes,
    })
    meta.pop("gui_failed_sha256", None)
    meta.pop("gui_error", None)
    if backup:
        meta["backup_of_edited_stream_py"] = backup
    write_json(out_dir / GUI_IMPORT_JSON, {"gui_sha256": g.sha256, "str_sha256": sha, "imported_at": now_iso()})
    log("decode stage 2 done: %s (%d blocks) in %.2fs" % (str_path.name, len(aligned.blocks), time.time() - t0))
    return backup, notes


def _write_summary(str_path: Path, out_dir: Path, cfg: dict, root: Path, structure: dict, meta: dict, gp: Path,
                   gui_state: str, gui_error: str | None) -> None:
    if meta.get("stage") == "full" and (out_dir / "generated_raw.py").exists():
        parsed = transform.parse_generated(read_text(out_dir / "generated_raw.py"))
        parsed, _ = transform.align_to_structure(parsed, structure, str_path.name)
    else:
        parsed = transform.parsed_from_structure(structure)
    if is_rebuilt_output(str_path, cfg):
        # D6: the GUI copy is taken once, for the original stream; a rebuilt stream is checked with `verify`
        gui = {"path": gp, "state": gui_state, "error": None, "rebuilt": True,
               "guide": "（strcodec が作った再構築ストリームです。GUI からのコード取得は不要: 元のストリームと `%s verify` で比べてください）"
                        % CLI_HINT}
    else:
        gui = {"path": gp, "state": gui_state, "error": gui_error,
               "guide": guiimport.guide_text(str_path, gp, root, cfg)}
    text = summarize.build_summary(structure, parsed, meta, cfg, str_path, out_dir, root, gui=gui)
    write_text(out_dir / "summary.md", text)


def _readme(str_path: Path, meta: dict, gp: Path) -> str:
    return "\n".join([
        "# %s.strcode/" % str_path.stem,
        "",
        "Decoded form of `%s` (generated by strcodec; regenerate with `.bob\\strcodec\\strcodec.cmd decode --force`)." % str_path.name,
        "Stage: **%s**%s" % (meta.get("stage"), "" if meta.get("stage") == "full" else
                              " (settings not imported yet: paste the GUI code into `%s`)" % gp.name),
        "",
        "| file | purpose |",
        "|---|---|",
        "| summary.md | compact digest injected into the agent context (nodes, flow, paths, models, CLEM) |",
        "| stream.py | canonical editable Jython (one block per node, links at the end). Edit this, then `strcodec.cmd rebuild`. Only after stage 2 |",
        "| structure.json | machine-readable nodes/links/stream info (ids, kinds, positions, links, stream settings) from the documented API |",
        "| generated_raw.py | the imported GUI code (copy of `%s` without the instruction comments; reference only) |" % gp.name,
        "| nuggets/*.nod | model nuggets saved with saveNodeToFile; transplanted by rebuild (no retraining needed) |",
        "| supernodes/*.nod | supernodes (transplanted whole) |",
        "| rebuild/ | generated rebuild scripts, logs, result json and reports |",
        "| meta.json, gui_import.json | cache keys (sha256 of the .str and of the GUI code, tool version) and statistics |",
        "",
        "`%s` (next to the .str) is your input, not a derived file: re-decoding never deletes it." % gp.name,
        "Binary files (.str, .nod) must not be read as text.",
        "",
    ])
