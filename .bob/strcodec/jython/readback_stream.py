# strcodec readback template (Jython 2.7 inside SPSS Modeler batch / clemb.exe) - used by `verify`.
# The CPython driver prepends parameter lines:  SPEC_JSON, OUT_JSON  (unicode literals).
# NOTE: never add a coding declaration to this file (clemb compiles scripts from a unicode string).
#
# Opens two streams (a = original, b = e.g. the rebuilt one) with TaskRunner.openStreamFromFile(path, False)
# (not added to the stream manager) and reads, for every node of the spec, the listed properties with the
# documented PropertiedObject.getPropertyValue / getKeyedPropertyValue. Nodes are found by ID (a only; the
# rebuilt stream has new IDs) and otherwise by (type, x, y), with the label as a tie-breaker.
import json
import traceback
import modeler.script
from java.io import File, FileInputStream, InputStreamReader, BufferedReader, FileOutputStream, OutputStreamWriter
from java.lang import Throwable, System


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


def _err(e):
    try:
        if isinstance(e, Throwable):
            return _u(e.getClass().getName()) + u": " + _u(e.getMessage() or u"")
        return _u(e)
    except Exception:
        return u"?"


def _safe(fn, default=None):
    try:
        return fn()
    except Throwable, e:
        return default
    except Exception, e:
        return default


def _read(path):
    r = BufferedReader(InputStreamReader(FileInputStream(File(path)), "UTF-8"))
    try:
        parts = []
        while True:
            line = r.readLine()
            if line is None:
                break
            parts.append(line)
        return u"\n".join(parts)
    finally:
        r.close()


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


def _label(n):
    v = _safe(lambda: n.getLabel(), None)
    if v is None:
        v = _safe(lambda: n.getPropertyValue("name"), None)
    return _u(v) or u""


def _read_side(tr, path, nodes_spec, use_ids):
    st = tr.openStreamFromFile(path, False)
    by_id = {}
    by_pos = {}
    for n in st.iterator():
        by_id[_u(n.getID())] = n
        key = (_u(n.getTypeName()), n.getXPosition(), n.getYPosition())
        by_pos.setdefault(key, []).append(n)
    used = set()
    res = {}
    for ns in nodes_spec:
        var = ns["var"]
        n = None
        if use_ids and ns.get("id"):
            n = by_id.get(ns["id"])
        if n is None:
            cands = [c for c in by_pos.get((ns["type"], ns["x"], ns["y"]), []) if _u(c.getID()) not in used]
            same = [c for c in cands if _label(c) == ns.get("label")]
            if same:
                n = same[0]
            elif cands:
                n = cands[0]
        if n is None:
            res[var] = {"found": False}
            continue
        used.add(_u(n.getID()))
        vals = {}
        for item in ns["props"]:
            prop, key, pkey = item[0], item[1], item[2]
            try:
                if key is None:
                    v = n.getPropertyValue(prop)
                else:
                    v = n.getKeyedPropertyValue(prop, key)
                vals[pkey] = _jsonable(v)
            except Throwable, e:
                vals[pkey] = {"__error__": _err(e)}
            except Exception, e:
                vals[pkey] = {"__error__": _err(e)}
        res[var] = {"found": True, "values": vals}
    return res


def main():
    t0 = System.currentTimeMillis()
    spec = json.loads(_read(SPEC_JSON))
    tr = modeler.script.session().getTaskRunner()
    out = {}
    for side in ("a", "b"):
        out[side] = _read_side(tr, spec["streams"][side], spec["nodes"], side == "a")
    out["elapsed_ms"] = System.currentTimeMillis() - t0
    _w(OUT_JSON, json.dumps(out, ensure_ascii=False))
    print("===STRCODEC_READBACK=== " + json.dumps({"nodes": len(spec["nodes"]), "elapsed_ms": out["elapsed_ms"]}))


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
