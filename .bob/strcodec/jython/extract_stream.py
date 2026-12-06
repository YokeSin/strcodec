# strcodec extract template - stage 1 (Jython 2.7 inside SPSS Modeler batch / clemb.exe).
# The CPython driver prepends parameter lines:  STR_PATH, OUT_DIR, TOOL_VERSION  (unicode literals).
# NOTE: never add a coding declaration to this file (clemb compiles scripts from a unicode string).
#
# Uses only the documented scripting API (SPSS Modeler 19.0 "Scripting and automation" guide):
#   session.getTaskRunner(), TaskRunner.openStreamFromFile / createStream / saveNodeToFile,
#   Diagram.iterator / predecessorAt / predecessorCount / successorAt / successorCount,
#   Node.getID / getTypeName / getXPosition / getYPosition / isInitial / isTerminal,
#   SuperNode.getChildDiagram, ModelApplier.getBuilderProcessorID / getBuilderStreamID / getLocalizedAlgorithmName,
#   PropertiedObject.getPropertyValue, Stream.getParameterNames / getParameterValue / ... and
#   isinstance checks against modeler.api.ModelBuilder / ModelApplier / SuperNode.
# Node settings (setter values) are NOT read here: they come from the code the user copies out of the
# Modeler GUI (<name>.gui.py, Shift+Ctrl+P in Tools > Standalone Script) and are merged in stage 2 (CPython).
import re
import json
import traceback
import modeler.script
import modeler.api
from java.io import File, FileOutputStream, OutputStreamWriter
from java.lang import Throwable, System

INTERNAL_PROPS = ("builder_node_id", "builder_stream_id", "updating_node_id", "refresh_link_state")
# Stream properties listed in the official "Stream properties" table (19.0), plus script_language
# (not in the table; read/written with the documented get/setPropertyValue, verified with clemb 19.0).
# name / parameters / nodes are read-only or handled separately.
STREAM_PROPS = (
    "execute_method", "date_format", "date_baseline", "date_2digit_baseline", "time_format", "time_rollover",
    "import_datetime_as_string", "decimal_places", "decimal_symbol", "angles_in_radians", "use_max_set_size",
    "max_set_size", "ruleset_evaluation", "refresh_source_nodes", "script", "script_language", "annotation",
    "encoding", "stream_rewriting", "stream_rewriting_maximise_sql", "stream_rewriting_optimise_clem_execution",
    "stream_rewriting_optimise_syntax_execution", "enable_parallelism", "sql_generation", "database_caching",
    "sql_logging", "sql_generation_logging", "sql_log_native", "sql_log_prettyprint", "record_count_suppress_input",
    "record_count_feedback_interval", "use_stream_auto_create_node_settings", "create_model_applier_for_new_models",
    "create_model_applier_update_links", "create_source_node_from_builders", "create_source_node_update_links",
    "has_coordinate_system", "coordinate_system", "deployment_area", "scoring_terminal_node_id", "scoring_node_id",
    "model_build_node_id",
)
_TR = None
_NON_IDENT = re.compile(r"[^A-Za-z0-9_]")


def _w(path, text):
    f = File(path)
    p = f.getParentFile()
    if p is not None and not p.exists():
        p.mkdirs()
    w = OutputStreamWriter(FileOutputStream(f), "UTF-8")
    try:
        w.write(text)
    finally:
        w.close()


def _u(v):
    if v is None:
        return None
    if isinstance(v, unicode):
        return v
    if isinstance(v, str):
        return v.decode("utf-8", "replace")
    try:
        return unicode(v)
    except Exception:
        try:
            return unicode(repr(v))
        except Exception:
            return u"?"


def _jsonable(v, depth=0):
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, long, float)):
        return v
    if isinstance(v, unicode):
        return v
    if isinstance(v, str):
        return v.decode("utf-8", "replace")
    if depth > 8:
        return _u(v)
    if isinstance(v, dict):
        return dict([(_u(k), _jsonable(x, depth + 1)) for k, x in v.items()])
    if hasattr(v, "entrySet"):
        try:
            return dict([(_u(e.getKey()), _jsonable(e.getValue(), depth + 1)) for e in v.entrySet()])
        except Exception:
            return _u(v)
    if isinstance(v, (list, tuple)) or hasattr(v, "iterator") or hasattr(v, "__iter__"):
        try:
            return [_jsonable(x, depth + 1) for x in v]
        except Exception:
            return _u(v)
    return _u(v)


def _safe(fn, default=None):
    try:
        return fn()
    except Throwable, e:
        return default
    except Exception, e:
        return default


def _err(e):
    try:
        if isinstance(e, Throwable):
            return _u(e.getClass().getName()) + u": " + _u(e.getMessage() or u"")
        return _u(e)
    except Exception:
        return u"?"


def _is(n, name):
    cls = getattr(modeler.api, name, None)
    if cls is None:
        return False
    return _safe(lambda: isinstance(n, cls), False)


def _kind(n):
    t = _u(n.getTypeName())
    if t in (u"input_connector", u"output_connector"):
        return u"connector"
    if _is(n, "ModelApplier") or t.startswith(u"apply"):
        return u"applier"
    if _is(n, "SuperNode") or t.endswith(u"_super"):
        return u"supernode"
    if t.startswith(u"unknown"):
        return u"opaque"
    if _is(n, "ModelBuilder"):
        return u"builder"
    if _safe(lambda: n.isInitial(), False):
        return u"source"
    if _safe(lambda: n.isTerminal(), False):
        return u"terminal"
    return u"process"


def _sorted_nodes(diagram):
    return sorted(list(diagram.iterator()), key=lambda n: (n.getXPosition(), n.getYPosition(), _u(n.getID())))


def _assign_vars(nodes):
    """`<type>_node<N>` numbered per type in canvas order (x, y, id) - the same convention as Modeler's own
    code generation, so that the names usually coincide with the GUI copy (stage 2 re-aligns them by ID anyway)."""
    counters = {}
    out = {}
    for n in nodes:
        t = _NON_IDENT.sub(u"_", _u(n.getTypeName()) or u"node")
        if t[:1].isdigit():
            t = u"n" + t
        counters[t] = counters.get(t, 0) + 1
        out[_u(n.getID())] = u"%s_node%d" % (t, counters[t])
    return out


def _label(n):
    v = _safe(lambda: n.getLabel(), None)
    if v is None:
        v = _safe(lambda: n.getPropertyValue("name"), None)
    return _u(v) or u""


def _node_info(diagram, n, var):
    info = {}
    nid = _u(n.getID())
    info["id"] = nid
    info["var"] = var
    info["type"] = _u(n.getTypeName())
    info["label"] = _label(n)
    info["custom_name"] = _jsonable(_safe(lambda: n.getPropertyValue("custom_name"), None))
    info["x"] = _safe(lambda: n.getXPosition(), 0)
    info["y"] = _safe(lambda: n.getYPosition(), 0)
    info["kind"] = _kind(n)
    info["annotation"] = _u(_safe(lambda: n.getPropertyValue("annotation"), u"")) or u""
    info["tooltip"] = _u(_safe(lambda: n.getPropertyValue("tooltip"), u"")) or u""
    preds = []
    for i in range(_safe(lambda: diagram.predecessorCount(n), 0) or 0):
        p = _safe(lambda i=i: diagram.predecessorAt(n, i), None)
        if p is not None:
            preds.append(_u(p.getID()))
    succs = []
    for i in range(_safe(lambda: diagram.successorCount(n), 0) or 0):
        s = _safe(lambda i=i: diagram.successorAt(n, i), None)
        if s is not None:
            succs.append(_u(s.getID()))
    info["pred_ids"] = preds
    info["succ_ids"] = succs
    if info["kind"] == u"applier":
        for p in INTERNAL_PROPS:
            info[p] = _jsonable(_safe(lambda p=p: n.getPropertyValue(p), None))
        bid = _u(_safe(lambda: n.getBuilderProcessorID(), None))
        if bid:
            info["builder_node_id"] = bid
        sid = _u(_safe(lambda: n.getBuilderStreamID(), None))
        if sid:
            info["builder_stream_id"] = sid
        info["algorithm"] = _u(_safe(lambda: n.getLocalizedAlgorithmName(), u"")) or u""
    return info


def _extract_diagram(diagram, rel_prefix, depth):
    nodes = _sorted_nodes(diagram)
    varmap = _assign_vars(nodes)
    infos = []
    links = []
    for n in nodes:
        info = _node_info(diagram, n, varmap[_u(n.getID())])
        for s in info["succ_ids"]:
            links.append({"from": info["id"], "to": s})
        kind = info["kind"]
        if kind in (u"applier", u"supernode", u"opaque"):
            sub = {u"applier": u"nuggets", u"supernode": u"supernodes", u"opaque": u"opaque"}[kind]
            nod_rel = rel_prefix + sub + u"/" + info["var"] + u".nod"
            try:
                nod_abs = OUT_DIR + u"/" + nod_rel
                parent = File(nod_abs).getParentFile()
                if parent is not None and not parent.exists():
                    parent.mkdirs()
                _TR.saveNodeToFile(n, nod_abs)
                if not File(nod_abs).exists():
                    raise Exception("saveNodeToFile produced no file")
                info["nod"] = nod_rel
            except Throwable, e:
                info["nod"] = None
                info["nod_error"] = _err(e)
            except Exception, e:
                info["nod"] = None
                info["nod_error"] = _err(e)
        if kind == u"supernode" and depth < 3:
            try:
                cd = n.getChildDiagram()
                info["children"] = _extract_diagram(cd, rel_prefix + u"supernodes/" + info["var"] + u"/", depth + 1)
            except Throwable, e:
                info["children_error"] = _err(e)
            except Exception, e:
                info["children_error"] = _err(e)
        infos.append(info)
    return {"nodes": infos, "links": links, "node_count": len(infos), "link_count": len(links)}


def _modeler_version(session):
    vi = _safe(lambda: session.getServerVersionInfo(), None)
    if vi is None:
        return u""
    for name in ("getVersionString", "getVersion", "getProductVersion", "getFullVersion", "toString"):
        fn = getattr(vi, name, None)
        if fn is None:
            continue
        v = _safe(fn, None)
        if v is not None and not unicode(v).startswith(u"com.spss."):
            return _u(v)
    parts = []
    for name in sorted(dir(vi)):
        if name.startswith("get") and ("ersion" in name or "elease" in name):
            v = _safe(getattr(vi, name), None)
            if v is not None and not hasattr(v, "getClass"):
                parts.append(name[3:] + u"=" + _u(v))
    return u" ".join(parts)


def _props(st):
    out = {}
    for p in STREAM_PROPS:
        out[p] = _jsonable(_safe(lambda p=p: st.getPropertyValue(p), None))
    return out


def _stream_info(st):
    info = {}
    info["name"] = _u(_safe(lambda: st.getName(), u"")) or _u(_safe(lambda: st.getPropertyValue("name"), u""))
    info["id"] = _u(_safe(lambda: st.getID(), u""))
    values = _props(st)
    # baseline = a fresh, unmanaged stream (never added to the stream manager): report only what differs,
    # the same "modified settings only" behaviour as before
    base = _safe(lambda: _TR.createStream(u"__strcodec_baseline__", False, False), None)
    base_values = _props(base) if base is not None else {}
    mods = {}
    for p in STREAM_PROPS:
        if base is None or values.get(p) != base_values.get(p):
            mods[p] = values.get(p)
    info["modified_props"] = mods
    info["baseline_ok"] = base is not None
    for p in ("execute_method", "script", "script_language", "encoding", "date_format", "time_format", "decimal_symbol",
              "annotation"):
        info[p] = values.get(p)
    params = []
    for name in (_safe(lambda: list(st.getParameterNames()), None) or []):
        params.append({
            "name": _u(name),
            "value": _jsonable(_safe(lambda name=name: st.getParameterValue(name), None)),
            "type": _u(_safe(lambda name=name: st.getParameterType(name), None)),
            "storage": _u(_safe(lambda name=name: st.getParameterStorage(name), None)),
            "label": _u(_safe(lambda name=name: st.getParameterLabel(name), None)),
        })
    info["parameters"] = params
    return info


def main():
    global _TR
    t0 = System.currentTimeMillis()
    session = modeler.script.session()
    _TR = session.getTaskRunner()
    st = _TR.openStreamFromFile(STR_PATH, False)
    result = {
        "tool_version": TOOL_VERSION,
        "stage": "structure",
        "source": STR_PATH,
        "modeler_version": _modeler_version(session),
        "stream": _stream_info(st),
    }
    d = _extract_diagram(st, u"", 0)
    result["nodes"] = d["nodes"]
    result["links"] = d["links"]
    result["elapsed_ms"] = System.currentTimeMillis() - t0
    _w(OUT_DIR + u"/structure.json", json.dumps(result, ensure_ascii=False, indent=1))
    print("===STRCODEC_RESULT=== " + json.dumps({
        "nodes": len(d["nodes"]),
        "links": len(d["links"]),
        "elapsed_ms": result["elapsed_ms"],
    }))


try:
    main()
except Throwable, e:
    print("===STRCODEC_ERROR=== " + _err(e))
    traceback.print_exc()
    raise
except Exception, e:
    print("===STRCODEC_ERROR=== " + _u(e))
    traceback.print_exc()
    raise
