"""Bob UserPromptSubmit hook.

stdin : {"hook_event_name": "UserPromptSubmit", "session_id": "...", "cwd": "...", "prompt": "..."}
stdout: injected into the model context together with the prompt (exit 0).
exit 2: blocks the prompt; Bob shows the reason (stderr) to the user and the prompt is not submitted.

(a) the prompt mentions an existing .str  -> stage 1 (cached) + <name>.gui.py template; inject the summary
    (structure only + the fixed user guide with a link, or the full summary when the GUI code is imported).
(b) no .str in the prompt, but a .gui.py that was waiting for the paste now contains code (e.g. the user
    saved it and wrote "貼りました")  -> stage 2 and inject the full summary.
(c) the prompt itself contains the GUI node code (createAt + findByID lines)  -> find the .str it belongs to by
    node ID, save the code into its <name>.gui.py, import it, and BLOCK the prompt (exit 2) so that the large code
    never enters the model context. The user then re-sends only the request.
Everything else: exit 0 without output. Unexpected errors never block the prompt.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import (CLI_HINT, find_str_files, gui_path_for, load_config, log, read_json, read_text, rel_to,  # noqa: E402
                    setup_utf8_stdio, sha256_file, strcode_dir_for, to_posix)

STR_TOKEN_RE = re.compile(r"""@?((?:[A-Za-z]:)?[^\s"'<>|*?`]+\.str)(?![\w.])""", re.I)
BLOCK = 2


def candidates(prompt: str, root: Path, cfg: dict) -> list[Path]:
    found: list[Path] = []
    seen: set = set()

    def add(p: Path):
        try:
            rp = p.resolve()
        except OSError:
            return
        if rp.is_file() and rp.suffix.lower() == ".str" and str(rp).lower() not in seen:
            seen.add(str(rp).lower())
            found.append(rp)

    for m in STR_TOKEN_RE.finditer(prompt):
        tok = m.group(1).strip().lstrip("@").strip()
        for cand in (tok, tok.lstrip("/\\")):
            p = Path(cand)
            add(p if p.is_absolute() else root / cand)
    if ".str" in prompt.lower():
        low = prompt.lower()
        for f in find_str_files(root, cfg):
            if f.name.lower() in low:
                add(f)
    return found


def _truncate(text: str, max_lines: int, full_path: Path) -> str:
    lines = text.splitlines()
    if len(lines) > max_lines:
        # keep the user guide at the end (structure-only summaries end with it)
        guide_at = next((i for i, ln in enumerate(lines) if ln.startswith("## GUI からコードを取得")), None)
        tail = lines[guide_at:] if guide_at is not None else []
        head = lines[: max(10, max_lines - len(tail))]
        return "\n".join(head + ["... (truncated; full text: %s)" % to_posix(full_path)] + tail) + "\n"
    return text


def emit_context(r: dict, f: Path, root: Path, cfg: dict, note: str | None = None) -> None:
    text = _truncate(read_text(r["summary_path"]), int(cfg.get("summary_max_lines", 300)), r["summary_path"])
    print('<spss-stream-context file="%s" decoded_dir="%s" stage="%s" gui_code="%s" cached="%s">' % (
        rel_to(f, root), rel_to(r["dir"], root), r["stage"], rel_to(r["gui_path"], root),
        "true" if r["cached"] else "false"))
    if note:
        print(note)
    print(text.rstrip("\n"))
    print("</spss-stream-context>")
    if r["stage"] != "full":
        print("<strcodec-instructions>")
        print("%s の設定値（パス・式・モデル設定など）はまだ取り込まれていない。構造（ノード・データフロー）だけで答えられる"
              "質問にはそのまま答えること。設定値が必要な質問・詳しい解説・修正・rebuild を求められたら、summary 末尾の"
              "「GUI からコードを取得」の手順（リンクを含む）を、文面を変えずにそのままユーザーに表示すること。"
              "%s を read_file で読んだり、コードをチャットに貼るよう求めたりしないこと。" % (f.name, r["gui_path"].name))
        print("</strcodec-instructions>")


def emit_needs_clemb(f: Path, job: dict, root: Path, cfg: dict) -> None:
    """MCP mode, stage 1 not done yet: the agent must run the extraction through spss-clemb-mcp first."""
    from clemb_runner import format_job
    print('<spss-stream-context file="%s" stage="none" gui_code="%s">' % (rel_to(f, root), rel_to(gui_path_for(f, cfg), root)))
    print("(strcodec) %s の構造はまだ読み取っていません。読み取りには SPSS Modeler が必要で、spss-clemb-mcp を通して"
          "実行します（clemb.exe を直接起動しない）。" % f.name)
    print("</spss-stream-context>")
    print("<strcodec-instructions>")
    print("Before answering about %s, read its structure:" % f.name)
    print(format_job(job, then='%s decode "%s"' % (CLI_HINT, rel_to(f, root))))
    print("The summary printed by that decode command replaces this context; answer from it.")
    print("</strcodec-instructions>")


# --------------------------------------------------------------------------- (c) code pasted into the prompt
def _structure_of(f: Path) -> dict | None:
    p = strcode_dir_for(f) / "structure.json"
    try:
        return read_json(p) if p.exists() else None
    except Exception:
        return None


def find_code_target(code: str, prompt: str, root: Path, cfg: dict) -> Path | None:
    """The .str the pasted code belongs to: a .str named in the prompt first, then the best node-ID match among the
    workspace's decoded streams (with clemb_via "direct", stage 1 is run for undecoded ones, at most max_prompt_files;
    in "mcp" mode stage 1 cannot run here, so an undecoded stream is chosen only when it is the only candidate)."""
    import guiimport
    named = candidates(prompt, root, cfg)
    pool = named or find_str_files(root, cfg)
    best, best_score = None, 0.0
    undecoded = []
    for f in pool:
        s = _structure_of(f)
        if s is None:
            undecoded.append(f)
            continue
        sc = guiimport.match_score(code, s)
        if sc > best_score:
            best, best_score = f, sc
    if best is not None and best_score >= 0.5:
        return best
    if named and len(named) == 1:
        return named[0]  # alignment will tell whether it really fits
    from clemb_runner import clemb_via
    if clemb_via(cfg) == "mcp":
        # stage 1 cannot run here (it needs spss-clemb-mcp): a single undecoded stream is the only safe guess
        return undecoded[0] if (best is None and len(pool) == 1 and undecoded) else None
    from decode import DecodeError, decode_stream
    for f in undecoded[: int(cfg.get("max_prompt_files", 3))]:
        try:
            decode_stream(f, cfg, root=root, stage2=False, make_template=False)
        except DecodeError as e:
            log("hook_prompt: stage 1 failed for %s: %s" % (f, e), "hooks.log")
            continue
        s = _structure_of(f)
        if s is not None and guiimport.match_score(code, s) >= 0.5:
            return f
    return None


def handle_pasted_code(code: str, prompt: str, root: Path, cfg: dict) -> int:
    import guiimport
    from decode import DecodeError, decode_stream
    target = find_code_target(code, prompt, root, cfg)
    if target is None:
        saved = guiimport.save_unmatched(code)
        print("[strcodec] 貼り付けられたコードがどの .str のものか判断できませんでした（ノード ID が一致する .str が"
              "ワークスペースにありません）。コードは %s に保存しました。\n"
              "対象の .str をワークスペースに置き、その隣の <名前>.gui.py に貼り付けて保存してから、"
              "依頼文だけをもう一度送ってください。" % rel_to(saved, root), file=sys.stderr)
        log("hook_prompt: pasted GUI code matched no .str; saved to %s" % saved, "hooks.log")
        return BLOCK
    gp = gui_path_for(target, cfg)
    backup = guiimport.save_gui_code(gp, code, target, sha256_file(target))
    msg = ["[strcodec] 貼り付けられたコードを %s として保存しました（%s 用）。" % (rel_to(gp, root), target.name)]
    if backup:
        msg.append("前の内容は %s に退避しました。" % rel_to(Path(backup), root))
    from clemb_runner import ClembRequired
    try:
        r = decode_stream(target, cfg, root=root)
        if r["stage"] == "full":
            msg.append("設定値の取り込みも完了しました。")
        elif r.get("gui_error"):
            msg.append("ただし取り込めませんでした: %s" % r["gui_error"])
    except ClembRequired:
        # stage 1 first (through spss-clemb-mcp, by the agent): the next prompt triggers it via the pending registry
        guiimport.update_pending(target, gp, False)
        guiimport.mark_pending_unseen(target)
        msg.append("ストリームの構造の読み取り（SPSS Modeler、spss-clemb-mcp 経由）がまだなので、次の依頼のときに"
                   "エージェントが実行してから取り込みます。")
    except DecodeError as e:
        msg.append("デコードに失敗しました: %s" % str(e).splitlines()[0])
    msg.append("コードはチャットに送っていません。依頼文だけをもう一度送ってください（コードは不要です）。")
    print("\n".join(msg), file=sys.stderr)
    log("hook_prompt: pasted GUI code saved to %s (blocked the prompt)" % gp, "hooks.log")
    return BLOCK


def _decode_failed(f: Path, e: Exception, root: Path) -> None:
    print("[strcodec] %s could not be decoded automatically: %s" % (rel_to(f, root), str(e).splitlines()[0]))
    print("[strcodec] The .str file is binary; do not read it with read_file. Use skill spss-str-decode "
          "(%s decode \"%s\") and check .bob/strcodec/logs/." % (CLI_HINT, to_posix(f)))
    log("hook_prompt: decode failed for %s: %s" % (f, e), "hooks.log")


# --------------------------------------------------------------------------- main
def _read_payload() -> str:
    raw_text = ""
    try:
        raw_text = sys.stdin.buffer.read().decode("utf-8", "replace")
        data = json.loads(raw_text or "{}")
        return str(data.get("prompt") or "")
    except Exception as e:
        # malformed JSON: fall back to scanning the raw text (never block the prompt because of this)
        log("hook_prompt: stdin is not valid JSON (%s); scanning raw text" % e, "hooks.log")
        return raw_text


def run(prompt: str, root: Path, cfg: dict) -> int:
    import guiimport
    from clemb_runner import ClembRequired
    from decode import DecodeError, decode_stream

    code = guiimport.extract_prompt_code(prompt)
    if code:
        return handle_pasted_code(code, prompt, root, cfg)

    done: set = set()
    files = candidates(prompt, root, cfg)[: int(cfg.get("max_prompt_files", 3))] if ".str" in prompt.lower() else []
    for f in files:
        done.add(str(f).lower())
        try:
            r = decode_stream(f, cfg, root=root)
        except ClembRequired as cr:
            emit_needs_clemb(f, cr.job, root, cfg)
            log("hook_prompt: %s needs stage 1 through spss-clemb-mcp (instructions injected)" % f, "hooks.log")
            continue
        except DecodeError as e:
            _decode_failed(f, e, root)
            continue
        note = None
        if r.get("template_created"):
            note = "(strcodec: %s を作成しました。GUI のコードの貼り付け先です)" % rel_to(r["gui_path"], root)
        emit_context(r, f, root, cfg, note)
        log("hook_prompt: injected %s (stage=%s cached=%s)" % (f, r["stage"], r["cached"]), "hooks.log")

    # (b) GUI code saved into a waiting <name>.gui.py since the last prompt
    for e in guiimport.changed_pending():
        f = Path(e["str"])
        if str(f.resolve()).lower() in done:
            continue
        try:
            r = decode_stream(f, cfg, root=root)
        except ClembRequired as cr:
            emit_needs_clemb(f, cr.job, root, cfg)
            log("hook_prompt: pending %s needs stage 1 through spss-clemb-mcp" % f, "hooks.log")
            continue
        except DecodeError as ex:
            log("hook_prompt: pending import failed for %s: %s" % (f, ex), "hooks.log")
            continue
        if r["stage"] == "full":
            note = "(strcodec: %s に貼られたコードを取り込みました。設定値を含む完全な要約です)" % rel_to(r["gui_path"], root)
        else:
            note = "(strcodec: %s のコードを取り込めませんでした: %s)" % (rel_to(r["gui_path"], root), r.get("gui_error"))
        emit_context(r, f, root, cfg, note)
        log("hook_prompt: imported pending GUI code for %s (stage=%s)" % (f, r["stage"]), "hooks.log")
    return 0


def main() -> int:
    setup_utf8_stdio()
    prompt = _read_payload()
    cfg = load_config()
    try:
        return run(prompt, Path.cwd(), cfg)
    except Exception as e:  # never block the prompt because of a bug
        print("[strcodec] unexpected error in the prompt hook: %s" % e)
        log("hook_prompt: unexpected error: %r" % (e,), "hooks.log")
        return 0


if __name__ == "__main__":
    sys.exit(main())
