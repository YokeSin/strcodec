"""Compare two streams.

Structure (decides the exit code): node types / labels / positions and links, from stage 1 of both streams
(documented API only).
Stream settings (informational unless --strict): the stage-1 `stream.modified_props` of both.
Node properties (informational unless --strict): for every setter in A's stream.py, the value is READ BACK from
both .str files with the documented getPropertyValue / getKeyedPropertyValue in one clemb run
(jython/readback_stream.py). So the GUI copy is needed only once, for the original stream (decision D6).
Internal nugget ids are ignored.
"""
from __future__ import annotations

import ast
import json
from collections import Counter
from pathlib import Path

import transform

IGNORE_NODE_PROPS = {"builder_node_id", "builder_stream_id", "updating_node_id", "refresh_link_state"}
IGNORE_STREAM_PROPS = set(transform.STREAM_SKIP_PROPS)
READBACK_MARK = "===STRCODEC_READBACK==="


def node_key(n: dict) -> tuple:
    return (n.get("type", "?"), n.get("label", ""), int(n.get("x", 0) or 0), int(n.get("y", 0) or 0))


def _fmt(k: tuple) -> str:
    return '%s "%s" @(%d,%d)' % k


def _short(s: str, n: int = 70) -> str:
    return s if len(s) <= n else s[: n - 1] + "…"


def _val(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def prop_key(prop: str, key) -> str:
    return prop if key is None else "%s[%s]" % (prop, _val(key))


# --------------------------------------------------------------------------- readback spec (CPython side)
def readback_spec(stream_py: str, structure_a: dict, path_a: str, path_b: str) -> dict:
    """Nodes (type/label/position from stream.py, original ID from structure.json) and the (prop, key) pairs that
    stream.py sets, for jython/readback_stream.py."""
    cache = transform.SourceSegmentCache(stream_py)
    stmts, _ = transform.parse_stream_py(stream_py, cache)
    ids = {n.get("var"): n.get("id") for n in structure_a.get("nodes", []) or [] if n.get("var")}
    nodes: dict[str, dict] = {}
    order: list[str] = []
    for st in stmts:
        if st.kind == "create" and len(st.args) == 4:
            try:
                t, lab, x, y = (ast.literal_eval(a) for a in st.args)
            except Exception:
                continue
        elif st.kind == "marker" and len(st.args) >= 4:
            t, lab, x, y = st.args[:4]
        else:
            continue
        nodes[st.var] = {"var": st.var, "id": ids.get(st.var), "type": t, "label": lab, "x": int(x), "y": int(y),
                         "props": []}
        order.append(st.var)
    for st in stmts:
        if st.kind not in ("sp", "skp") or st.var not in nodes or not st.prop or st.prop in IGNORE_NODE_PROPS:
            continue
        key = None
        if st.kind == "skp":
            args = st.node.value.args  # type: ignore[attr-defined]
            if len(args) < 3:
                continue
            try:
                key = ast.literal_eval(cache.segment(args[1]) or "")
            except Exception:
                continue
        pk = prop_key(st.prop, key)
        if pk not in {p[2] for p in nodes[st.var]["props"]}:
            nodes[st.var]["props"].append([st.prop, key, pk])
    return {"streams": {"a": path_a, "b": path_b}, "nodes": [nodes[v] for v in order]}


def _is_unset_range(v) -> bool:
    return isinstance(v, list) and len(v) == 2 and v[0] is None and v[1] is None


def compare_readback(rb: dict, spec: dict, name_a: str, name_b: str) -> tuple[bool, list[str]]:
    """Per-node property values read back from both streams. Unset Range values ([None, None] on one side) are
    known and reported separately (they do not make properties differ)."""
    lines: list[str] = []
    ok = True
    nodes_diff = 0
    shown = 0
    benign = 0
    missing = []
    for ns in spec.get("nodes", []):
        var = ns["var"]
        a = (rb.get("a") or {}).get(var) or {}
        b = (rb.get("b") or {}).get(var) or {}
        if not a.get("found") or not b.get("found"):
            where = [n for n, x in ((name_a, a), (name_b, b)) if not x.get("found")]
            missing.append("%s (not found in %s)" % (var, " and ".join(where)))
            continue
        va, vb = a.get("values") or {}, b.get("values") or {}
        changed = []
        for _, _, pk in ns.get("props", []):
            x, y = va.get(pk), vb.get(pk)
            if x == y:
                continue
            if _is_unset_range(x) or _is_unset_range(y):
                benign += 1
                continue
            changed.append(pk)
        if not changed:
            continue
        ok = False
        nodes_diff += 1
        if shown < 20:
            shown += 1
            lines.append('  %s %s "%s" @(%d,%d):' % (var, ns["type"], ns["label"], ns["x"], ns["y"]))
            for pk in changed[:10]:
                lines.append("    %s: %s=%s | %s=%s" % (pk, name_a, _short(_val(va.get(pk))), name_b, _short(_val(vb.get(pk)))))
            if len(changed) > 10:
                lines.append("    ... (%d more)" % (len(changed) - 10))
    if nodes_diff > shown:
        lines.append("  ... (%d more node(s) with property differences)" % (nodes_diff - shown))
    if missing:
        lines.append("  nodes not compared: " + ", ".join(missing[:10]) + (" ..." if len(missing) > 10 else ""))
    if benign:
        lines.append("  (%d known difference(s) on unset Range values [None, None] ignored)" % benign)
    lines.insert(0, "properties (read back from both .str, %d node(s)): %d node(s) with different values%s" % (
        len(spec.get("nodes", [])), nodes_diff, "" if nodes_diff else " -> PROPERTIES_MATCH"))
    return ok, lines


def compare_stream_settings(sa: dict, sb: dict, name_a: str, name_b: str) -> tuple[bool, list[str]]:
    ma = {k: v for k, v in ((sa.get("stream") or {}).get("modified_props") or {}).items() if k not in IGNORE_STREAM_PROPS}
    mb = {k: v for k, v in ((sb.get("stream") or {}).get("modified_props") or {}).items() if k not in IGNORE_STREAM_PROPS}
    sdiff = sorted(k for k in set(ma) | set(mb) if ma.get(k, None) != mb.get(k, None))
    pa = {p.get("name"): p.get("value") for p in (sa.get("stream") or {}).get("parameters") or []}
    pb = {p.get("name"): p.get("value") for p in (sb.get("stream") or {}).get("parameters") or []}
    pdiff = sorted(k for k in set(pa) | set(pb) if pa.get(k) != pb.get(k))
    lines = ["stream settings: %d differ, parameters: %d differ" % (len(sdiff), len(pdiff))]
    for k in sdiff:
        lines.append("  stream.%s: %s=%s | %s=%s" % (k, name_a, _short(repr(ma.get(k))), name_b, _short(repr(mb.get(k)))))
    for k in pdiff:
        lines.append("  param %s: %s=%s | %s=%s" % (k, name_a, _short(repr(pa.get(k))), name_b, _short(repr(pb.get(k)))))
    return not (sdiff or pdiff), lines


def compare(sa: dict, sb: dict, name_a: str = "A", name_b: str = "B", readback: dict | None = None,
            spec: dict | None = None, readback_note: str | None = None) -> tuple[bool, bool, list[str]]:
    """Returns (structure_ok, properties_ok, report lines). Node properties are compared only when `readback`
    (output of jython/readback_stream.py) and its `spec` are given."""
    na = sa.get("nodes", []) or []
    nb = sb.get("nodes", []) or []
    lines: list[str] = []
    ok = True
    ca, cb = Counter(node_key(n) for n in na), Counter(node_key(n) for n in nb)
    lines.append("nodes: %s=%d, %s=%d" % (name_a, len(na), name_b, len(nb)))
    for k, c in sorted((ca - cb).items()):
        ok = False
        lines.append("  only in %s: %s x%d" % (name_a, _fmt(k), c))
    for k, c in sorted((cb - ca).items()):
        ok = False
        lines.append("  only in %s: %s x%d" % (name_b, _fmt(k), c))

    def link_keys(s: dict) -> Counter:
        by_id = {n["id"]: node_key(n) for n in s.get("nodes", []) or []}
        return Counter((by_id.get(l.get("from")), by_id.get(l.get("to"))) for l in s.get("links", []) or [])

    la, lb = link_keys(sa), link_keys(sb)
    lines.append("links: %s=%d, %s=%d" % (name_a, sum(la.values()), name_b, sum(lb.values())))
    for k, c in sorted((la - lb).items(), key=str):
        ok = False
        lines.append("  only in %s: %s -> %s x%d" % (name_a, _fmt(k[0]) if k[0] else "?", _fmt(k[1]) if k[1] else "?", c))
    for k, c in sorted((lb - la).items(), key=str):
        ok = False
        lines.append("  only in %s: %s -> %s x%d" % (name_b, _fmt(k[0]) if k[0] else "?", _fmt(k[1]) if k[1] else "?", c))

    s_ok, slines = compare_stream_settings(sa, sb, name_a, name_b)
    lines.extend(slines)
    props_ok = s_ok
    if readback is not None and spec is not None:
        p_ok, plines = compare_readback(readback, spec, name_a, name_b)
        lines.extend(plines)
        props_ok = props_ok and p_ok
    else:
        lines.append("properties: not compared (%s)" % (readback_note or "no readback"))
    if not props_ok:
        lines.append("  (setting/property differences do not change the exit code unless --strict; values that Modeler "
                     "derives from data or re-applies as defaults may legitimately differ)")
    lines.insert(0, "RESULT: %s" % ("STRUCTURE_MATCH" if ok else "STRUCTURE_DIFFERENT"))
    return ok, props_ok, lines


def run_readback(spec: dict, work_dir: Path, cfg: dict) -> tuple[dict | None, str | None]:
    """Run jython/readback_stream.py with clemb. Returns (readback, error)."""
    import hashlib
    import json as _json
    from clemb_runner import ClembRequired, clemb_via, make_job, parse_sentinel, run_jython, write_job_script
    from common import TOOL_DIR, read_json, read_text, sha256_file, to_posix, write_json
    work_dir.mkdir(parents=True, exist_ok=True)
    spec_path = work_dir / "readback_spec.json"
    out_path = work_dir / "readback_result.json"
    if clemb_via(cfg) == "mcp":
        # the result is reused only for exactly this spec and these two files
        paths = [Path(spec["streams"][k]) for k in ("a", "b")]
        shas = [sha256_file(x) if x.is_file() else "" for x in paths]
        key = hashlib.sha256((_json.dumps(spec, sort_keys=True, ensure_ascii=False) + "|".join(shas)).encode("utf-8")).hexdigest()
        job_path = work_dir / "_clemb_job.json"
        job = {}
        if job_path.exists():
            try:
                job = read_json(job_path)
            except Exception:
                job = {}
        if job.get("key") == key and out_path.exists() and                 out_path.stat().st_mtime >= float(job.get("prepared_at", 0)) - 1:
            return read_json(out_path), None
        previous_missing = job.get("key") == key
        write_json(spec_path, spec)
        if out_path.exists():
            out_path.unlink()
        script = write_job_script(read_text(TOOL_DIR / "jython" / "readback_stream.py"), work_dir / "_strcodec_readback.py",
                                  {"SPEC_JSON": to_posix(spec_path), "OUT_JSON": to_posix(out_path)})
        job = make_job("readback", "read the property values back from %s and %s (verify)" % (
            paths[0].name, paths[1].name), script, work_dir, work_dir / "readback.log",
            sentinel=READBACK_MARK, key=key, previous_missing=previous_missing)
        write_json(job_path, job)
        raise ClembRequired(job)
    write_json(spec_path, spec)
    if out_path.exists():
        out_path.unlink()
    res = run_jython(read_text(TOOL_DIR / "jython" / "readback_stream.py"), workdir=work_dir,
                     params={"SPEC_JSON": to_posix(spec_path), "OUT_JSON": to_posix(out_path)},
                     log_path=work_dir / "readback.log", timeout=int(cfg.get("clemb_timeout_sec", 600)), cfg=cfg,
                     tag="readback")
    if parse_sentinel(res.combined, READBACK_MARK) is None or not out_path.exists():
        return None, "readback failed (rc=%s): %s" % (res.returncode, res.tail(8))
    return read_json(out_path), None
