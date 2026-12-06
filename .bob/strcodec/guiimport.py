"""<stem>.gui.py: the node code the user copies out of the SPSS Modeler GUI.

How the user gets it (decided procedure, verified on Modeler 19.0):
  Tools > Standalone Script (Python) -> select all nodes on the canvas (Ctrl+A), Ctrl+C -> in the script editor
  Shift+Ctrl+P -> select all, copy -> paste into <stem>.gui.py next to the .str and save. Close the standalone
  script window WITHOUT saving: the stream itself is not modified.

This module: the template file, reading it (UTF-8 / UTF-8 BOM / cp932), the fixed user guide text (with a
clickable markdown link), the "waiting for paste" registry used by the prompt hook, and detection of GUI code
pasted directly into a chat prompt.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from common import TOOL_DIR, log, now_iso, read_json, rel_to, to_posix, write_json

TEMPLATE_MARK = "#@strcodec"
CREATE_LINE_RE = re.compile(r"^\s*\w+ = modeler\.script\.stream\(\)\.createAt\(", re.M)
FINDID_LINE_RE = re.compile(r'^\s*# \w+ = modeler\.script\.stream\(\)\.findByID\("([^"]+)"\)', re.M)
# lines that belong to the GUI output (everything else in a chat prompt is the user's prose)
GUI_LINE_RES = (
    re.compile(r"^\w+ = modeler\.script\.stream\(\)\.(createAt|create)\("),
    re.compile(r"^# \w+ = modeler\.script\.stream\(\)\.find"),
    re.compile(r"^#?\s*\w+\.set(Keyed)?PropertyValue\("),
    re.compile(r"^modeler\.script\.stream\(\)\.link\("),
)
# statements before the first node that only bind the session/stream or import modules (never part of the stream)
PREAMBLE_RE = re.compile(r"^(import\s+[\w.]+(\s+as\s+\w+)?|from\s+[\w.]+\s+import\s+.+|\w+\s*=\s*modeler\.script\.(stream|session)\(\))\s*$")


@dataclass
class GuiCode:
    path: Path
    exists: bool = False
    raw_text: str = ""
    code: str = ""            # template comments and preamble removed
    encoding: str | None = None
    sha256: str | None = None  # of the code (so re-saving with other comments/encoding does not count as new)
    notes: list = field(default_factory=list)

    @property
    def has_code(self) -> bool:
        return bool(self.code) and CREATE_LINE_RE.search(self.code) is not None


def decode_bytes(data: bytes) -> tuple[str, str]:
    for enc in ("utf-8-sig", "cp932"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace"), "utf-8 (with replacement)"


def strip_template(text: str) -> tuple[str, list[str]]:
    """Remove the template's instruction lines (wherever they are) and module/session preamble lines."""
    notes = []
    out = []
    seen_create = False
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        s = line.strip()
        if s.startswith(TEMPLATE_MARK):
            continue
        if CREATE_LINE_RE.match(line):
            seen_create = True
        if not seen_create and s and PREAMBLE_RE.match(s):
            notes.append("ignored preamble line: " + s)
            continue
        out.append(line)
    code = "\n".join(out).strip("\n")
    return (code + "\n") if code else "", notes


def code_sha(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def read_gui(path: Path | str) -> GuiCode:
    p = Path(path)
    g = GuiCode(path=p)
    if not p.is_file():
        return g
    g.exists = True
    try:
        data = p.read_bytes()
    except OSError as e:
        g.notes.append("cannot read %s: %s" % (p, e))
        return g
    g.raw_text, g.encoding = decode_bytes(data)
    g.code, g.notes = strip_template(g.raw_text)
    g.sha256 = code_sha(g.code) if g.code else None
    return g


def template_text(str_path: Path, sha: str) -> str:
    name = Path(str_path).name
    return "\n".join([
        "%s このファイルに SPSS Modeler の GUI から取ったコードを貼り付けて保存してください。" % TEMPLATE_MARK,
        "%s 対象: %s  (sha256 %s)" % (TEMPLATE_MARK, name, sha[:12]),
        "%s 1. Modeler で %s を開き、「ツール > スタンドアロン・スクリプト」を開く（言語: Python）" % (TEMPLATE_MARK, name),
        "%s 2. キャンバスで全ノードを選択（Ctrl+A）→ Ctrl+C" % TEMPLATE_MARK,
        "%s 3. スタンドアロン・スクリプトの入力欄で Shift+Ctrl+P → 全選択してコピー（画面は保存せずに閉じる）" % TEMPLATE_MARK,
        "%s 4. この下に貼り付けて保存 → チャットで「貼りました」と送る（コードをチャットに貼る必要はありません）" % TEMPLATE_MARK,
        "%s ---- この下に貼り付け（#@strcodec の行は残しても消しても構いません） ----" % TEMPLATE_MARK,
        "",
    ])


def write_template(gp: Path, str_path: Path, sha: str) -> None:
    gp.parent.mkdir(parents=True, exist_ok=True)
    with open(gp, "w", encoding="utf-8", newline="\n") as f:
        f.write(template_text(str_path, sha))


def link_target(path: Path, root: Path, cfg: dict) -> str:
    """Path used in the markdown link shown in the chat: workspace-relative (default) or absolute."""
    if str(cfg.get("guide_link", "relative")).lower() == "absolute":
        return to_posix(Path(path).resolve())
    return rel_to(path, root)


def guide_text(str_path: Path, gp: Path, root: Path, cfg: dict) -> str:
    """The fixed instruction shown to the user (the agent must display it verbatim)."""
    name = Path(str_path).name
    target = link_target(gp, root, cfg).replace(" ", "%20")
    return "\n".join([
        "このストリームの設定値を読むには、SPSS Modeler からコードを 1 回取得してください。",
        "1. Modeler で %s を開き、「ツール > スタンドアロン・スクリプト」を開く（言語: Python）" % name,
        "2. キャンバスで全ノードを選択（Ctrl+A）→ Ctrl+C",
        "3. スタンドアロン・スクリプトの入力欄で Shift+Ctrl+P → 全選択してコピー（画面は保存せずに閉じる）",
        "4. 次のファイルを開いて貼り付け、保存してください → [%s](%s)" % (gp.name, target),
        "5. 保存したら「貼りました」と送ってください（コードをチャットに貼る必要はありません）",
    ])


# --------------------------------------------------------------------------- pending registry
def state_dir() -> Path:
    env = os.environ.get("STRCODEC_STATE_DIR")
    return Path(env) if env else TOOL_DIR / "state"


def pending_path() -> Path:
    return state_dir() / "pending.json"


def load_pending() -> list[dict]:
    p = pending_path()
    try:
        data = read_json(p) if p.exists() else []
        return [e for e in data if isinstance(e, dict) and e.get("str") and e.get("gui")]
    except Exception:
        return []


def save_pending(entries: list[dict]) -> None:
    try:
        write_json(pending_path(), entries)
    except Exception as e:  # pragma: no cover - defensive
        log("cannot write pending registry: %s" % e)


def _stat_key(p: Path) -> list | None:
    try:
        st = p.stat()
        return [st.st_size, int(st.st_mtime_ns)]
    except OSError:
        return None


def update_pending(str_path: Path, gp: Path, done: bool) -> None:
    """Remember .str files whose GUI code is not imported yet (so a later "貼りました" prompt without the file
    name still triggers the import). `seen` = (size, mtime) of the .gui.py when last processed."""
    key = to_posix(Path(str_path).resolve()).lower()
    entries = [e for e in load_pending() if to_posix(e["str"]).lower() != key]
    if not done:
        entries.append({"str": to_posix(Path(str_path).resolve()), "gui": to_posix(Path(gp).resolve()),
                        "seen": _stat_key(Path(gp)), "since": now_iso()})
    save_pending(entries)


def mark_pending_unseen(str_path: Path) -> None:
    """Make the next prompt pick this .str up again (code was saved, but the import could not run yet)."""
    key = to_posix(Path(str_path).resolve()).lower()
    entries = load_pending()
    for e in entries:
        if to_posix(e["str"]).lower() == key:
            e["seen"] = None
    save_pending(entries)


def changed_pending() -> list[dict]:
    """Pending entries whose .gui.py changed since it was last processed and now contains node code (cheap:
    stat first, read only when the size/mtime changed). Entries whose .str is gone are dropped."""
    entries = load_pending()
    keep, changed = [], []
    for e in entries:
        sp, gp = Path(e["str"]), Path(e["gui"])
        if not sp.is_file():
            continue
        keep.append(e)
        sk = _stat_key(gp)
        if sk is None or sk == e.get("seen"):
            continue
        if read_gui(gp).has_code:
            changed.append(e)
    if len(keep) != len(entries):
        save_pending(keep)
    return changed


# --------------------------------------------------------------------------- code pasted into a prompt
def extract_prompt_code(prompt: str) -> str | None:
    """GUI node code inside a chat prompt (createAt + findByID lines present), with the user's prose removed."""
    if "createAt(" not in prompt or "findByID(" not in prompt:
        return None
    if not CREATE_LINE_RE.search(prompt) or not FINDID_LINE_RE.search(prompt):
        return None
    lines = []
    for line in prompt.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        s = line.strip()
        if not s:
            lines.append("")
        elif any(r.match(s) for r in GUI_LINE_RES):
            lines.append(s)
    code = "\n".join(lines).strip("\n")
    return (code + "\n") if CREATE_LINE_RE.search(code) else None


def code_ids(code: str) -> list[str]:
    return FINDID_LINE_RE.findall(code)


def match_score(code: str, structure: dict) -> float:
    """Share of the code's node IDs that exist in structure.json (0..1)."""
    ids = code_ids(code)
    if not ids:
        return 0.0
    known = {n.get("id") for n in structure.get("nodes", []) or []}
    return sum(1 for i in ids if i in known) / len(ids)


def unmatched_path() -> Path:
    from common import stamp
    return state_dir() / ("unmatched_gui_code_%s.py" % stamp())


def save_unmatched(code: str) -> Path:
    p = unmatched_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(code)
    return p


def save_gui_code(gp: Path, code: str, str_path: Path, sha: str) -> str | None:
    """Write pasted code into <stem>.gui.py (template header kept). An existing file with other code is backed up
    next to the decoded sidecar (<stem>.strcode/gui_backups/). Returns the backup path, if any."""
    from common import stamp, strcode_dir_for
    backup = None
    old = read_gui(gp)
    if old.has_code and old.sha256 != code_sha(code):
        bdir = strcode_dir_for(str_path) / "gui_backups"
        bdir.mkdir(parents=True, exist_ok=True)
        bp = bdir / (gp.name + ".bak-" + stamp())
        bp.write_bytes(gp.read_bytes())
        backup = to_posix(bp)
    gp.parent.mkdir(parents=True, exist_ok=True)
    with open(gp, "w", encoding="utf-8", newline="\n") as f:
        f.write(template_text(str_path, sha) + code)
    return backup


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)
