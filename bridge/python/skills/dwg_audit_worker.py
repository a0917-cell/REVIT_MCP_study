"""DWG import audit worker: compare raw DXF/DWG geometry with what the DWG import tools built in Revit.

Usage:  py -3 dwg_audit_worker.py <input.json>
Input : JSON written by DwgAuditExecutor.cs (contract below, "schema": 1)
Output: one JSON object on stdout, ASCII-escaped (the Revit side reads the pipe with a
        non-UTF-8 default); exit 0 = audited, 3 = an audited kind compared 0 items,
        1 = error (unreadable input, missing CAD file, ezdxf missing).

This extractor is deliberately independent of DwgColumnExecutor / DwgBeamExecutor /
GridFromDwg: it reads raw DXF entities with ezdxf and uses its own shape rules
(minimum-area rectangle + fill ratio), so a mistake in the import tools does not
reappear here and cancel itself out. Do not import or port their extraction code.

Input contract (schema 1):
  cadPath       DXF/DWG on disk (DWG needs ODA File Converter)
  unitScaleMm   mm per drawing unit, or null to derive from $INSUNITS
  transform     {originMm, basisX, basisY, basisZ}: drawing (mm) -> Revit internal (mm)
  layers        {column?, beam?, grid?, columnText?, beamText?, gridText?}
  revit.columns [{id, x, y, b, h, rotationDeg, typeName, familyName}]  (mm, deg)
"""
import json
import math
import os
import sys

SCHEMA = 1
TOL = 50.0            # pairing radius, mm
EXACT = 5.0           # "match" vs "offset", mm
SIZE_TOL = 6.0        # section size tolerance, mm (import tools quantize to 5 mm)
ANG_TOL = 2.0         # orientation tolerance, deg
RECT_FILL = 0.9       # polygon area / min-area rectangle >= this -> rectangular (allows chamfers)
COL_MIN, COL_MAX = 100.0, 3000.0
INSUNITS_MM = {1: 25.4, 2: 304.8, 4: 1.0, 5: 10.0, 6: 1000.0, 14: 100.0}


class AuditError(Exception):
    pass


# ---------------------------------------------------------------- geometry
def _hull(pts):
    pts = sorted(set(pts))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _area(pts):
    s = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def _dedup_ring(pts, eps=1e-6):
    out = []
    for p in pts:
        if not out or abs(p[0] - out[-1][0]) > eps or abs(p[1] - out[-1][1]) > eps:
            out.append(p)
    if len(out) > 1 and abs(out[0][0] - out[-1][0]) <= eps and abs(out[0][1] - out[-1][1]) <= eps:
        out.pop()
    return out


def classify_polygon(pts):
    """Closed polygon (mm) -> {shape: rect|non_rect, cx, cy, l1, l2, angle} or None if degenerate.

    l1 runs along `angle` (deg, 0..180), l2 perpendicular to it.
    """
    pts = _dedup_ring([(float(x), float(y)) for x, y in pts])
    hull = _hull(pts)
    if len(hull) < 3 or _area(pts) <= 0:
        return None
    best = None
    for i in range(len(hull)):
        x1, y1 = hull[i]
        x2, y2 = hull[(i + 1) % len(hull)]
        L = math.hypot(x2 - x1, y2 - y1)
        if L == 0:
            continue
        ux, uy = (x2 - x1) / L, (y2 - y1) / L
        us = [px * ux + py * uy for px, py in hull]
        vs = [-px * uy + py * ux for px, py in hull]
        a = (max(us) - min(us)) * (max(vs) - min(vs))
        if best is None or a < best[0] - 1e-9:
            best = (a, ux, uy, min(us), max(us), min(vs), max(vs))
    a, ux, uy, u0, u1, v0, v1 = best
    if a <= 0:
        return None
    um, vm = (u0 + u1) / 2.0, (v0 + v1) / 2.0
    ang = math.degrees(math.atan2(uy, ux)) % 180.0
    return {
        "shape": "rect" if _area(pts) / a >= RECT_FILL else "non_rect",
        "cx": um * ux - vm * uy, "cy": um * uy + vm * ux,
        "l1": u1 - u0, "l2": v1 - v0, "angle": ang,
    }


def _ang_diff(a, period):
    d = (a % period + period) % period
    return min(d, period - d)


def _close(a, b):
    return abs(a - b) <= SIZE_TOL


def column_shape_status(rect, col):
    """None when the Revit column's section and orientation agree with the DWG rectangle.

    Revit width b runs along the column's local X, rotated by rotationDeg; h is perpendicular.
    Returns rotation_mismatch / swapped / size_mismatch otherwise.
    A square needs no special case: a quarter turn swaps two equal sides, which the
    in-place check accepts before the swapped check is reached.
    """
    l1, l2, a = rect["l1"], rect["l2"], rect["angle"]
    b, h, rot = float(col["b"]), float(col["h"]), float(col.get("rotationDeg") or 0.0)
    d = _ang_diff(a - rot, 180.0)
    if d <= ANG_TOL:
        along_b, along_h = l1, l2
    elif abs(d - 90.0) <= ANG_TOL:
        along_b, along_h = l2, l1
    else:
        return "rotation_mismatch"
    if _close(along_b, b) and _close(along_h, h):
        return None
    if _close(along_b, h) and _close(along_h, b):
        return "swapped"
    return "size_mismatch"


# ---------------------------------------------------------------- DXF reading
class Frame(object):
    """Drawing units -> Revit internal mm."""

    def __init__(self, scale_mm, t):
        self.s = float(scale_mm)
        self.o = [float(v) for v in t.get("originMm", (0, 0, 0))]
        self.bx = [float(v) for v in t.get("basisX", (1, 0, 0))]
        self.by = [float(v) for v in t.get("basisY", (0, 1, 0))]
        self.bz = [float(v) for v in t.get("basisZ", (0, 0, 1))]
        self.len_scale = self.s * math.sqrt(sum(v * v for v in self.bx))

    def pt(self, p):
        x, y = p[0] * self.s, p[1] * self.s
        z = (p[2] if len(p) > 2 else 0.0) * self.s
        return (self.o[0] + self.bx[0] * x + self.by[0] * y + self.bz[0] * z,
                self.o[1] + self.bx[1] * x + self.by[1] * y + self.bz[1] * z)


def read_cad(path):
    try:
        import ezdxf
    except Exception as e:
        raise AuditError("ezdxf is not installed for %s (%s: %s); run: py -3 -m pip install ezdxf"
                         % (sys.executable, type(e).__name__, e))
    if not os.path.exists(path):
        raise AuditError("CAD file not found: %s" % path)
    try:
        if path.lower().endswith(".dwg"):
            from ezdxf.addons import odafc
            return odafc.readfile(path)
        return ezdxf.readfile(path)
    except Exception as e:
        raise AuditError("cannot read CAD file %s (%s: %s); DWG needs ODA File Converter"
                         % (path, type(e).__name__, e))


def _line_loops(segments):
    """segments: [(p, q, handle)] in mm -> (loops [(pts, handles)], open_components)."""
    def key(p):
        return (int(round(p[0])), int(round(p[1])))
    adj, pos = {}, {}
    for idx, (p, q, _) in enumerate(segments):
        for a in (p, q):
            pos.setdefault(key(a), a)
        adj.setdefault(key(p), []).append((key(q), idx))
        adj.setdefault(key(q), []).append((key(p), idx))
    seen, loops, open_n = set(), [], 0
    for start in adj:
        if start in seen:
            continue
        comp, stack = [], [start]
        seen.add(start)
        while stack:
            n = stack.pop()
            comp.append(n)
            for m, _ in adj[n]:
                if m not in seen:
                    seen.add(m)
                    stack.append(m)
        edges = set(i for n in comp for _, i in adj[n])
        if len(comp) >= 3 and len(edges) == len(comp) and all(len(adj[n]) == 2 for n in comp):
            ring, prev, cur = [comp[0]], None, comp[0]
            while True:
                nxt = [m for m, _ in adj[cur] if m != prev]
                prev, cur = cur, nxt[0]
                if cur == comp[0]:
                    break
                ring.append(cur)
            loops.append(([pos[n] for n in ring], [segments[i][2] for i in sorted(edges)]))
        else:
            open_n += 1
    return loops, open_n


MAX_BLOCK_DEPTH = 8


def walk(entities, stats, parent_layer=None, parent_handle=None, top=None, depth=0):
    """Yield (entity, effective layer, handle, top-level INSERT handle or None), exploding INSERTs.

    CAD layer rule: block content on layer "0" takes the layer of the INSERT that places it;
    content on any other layer keeps its own. Nested blocks apply the rule at every level.
    Handles of block content are "<insert handle>/<index>" since virtual entities have none.
    """
    for i, e in enumerate(entities):
        own = e.dxf.get("layer", "0")
        lyr = parent_layer if (parent_layer is not None and own == "0") else own
        h = e.dxf.handle if parent_handle is None else "%s/%d" % (parent_handle, i)
        if e.dxftype() == "INSERT":
            if depth >= MAX_BLOCK_DEPTH:
                stats["tooDeepInserts"] += 1
                continue
            try:
                children = list(e.virtual_entities())
            except Exception:
                stats["unreadableInserts"] += 1
                continue
            for item in walk(children, stats, lyr, h, top or h, depth + 1):
                yield item
        else:
            yield e, lyr, h, top


def extract_columns(doc, layer, frame):
    shapes, segments, open_n, other = [], [], 0, 0
    stats = {"tooDeepInserts": 0, "unreadableInserts": 0}
    tops = set()
    for e, lyr, h, top in walk(doc.modelspace(), stats):
        if lyr != layer:
            continue
        if top is not None:
            tops.add(top)
        t = e.dxftype()
        if t == "LWPOLYLINE":
            pts = [frame.pt(v) for v in e.vertices_in_wcs()]
            if e.closed:
                shapes.append(("poly", pts, h))
            else:
                open_n += 1
        elif t == "POLYLINE" and not (e.is_3d_polyline or e.is_poly_face_mesh or e.is_polygon_mesh):
            pts = [frame.pt(v) for v in e.points_in_wcs()]
            if e.is_closed:
                shapes.append(("poly", pts, h))
            else:
                open_n += 1
        elif t == "LINE":
            segments.append((frame.pt(e.dxf.start), frame.pt(e.dxf.end), h))
        elif t == "CIRCLE":
            c = e.ocs().to_wcs(e.dxf.center)
            shapes.append(("circle", (frame.pt(c), 2.0 * e.dxf.radius * frame.len_scale), h))
        else:
            other += 1
    loops, open_lines = _line_loops(segments)
    for pts, hs in loops:
        shapes.append(("poly", pts, ";".join(hs)))
    open_n += open_lines

    cands, excluded = [], {}
    for kind, data, h in shapes:
        if kind == "circle":
            (cx, cy), d = data
            c = {"shape": "circle", "cx": cx, "cy": cy, "l1": d, "l2": d, "angle": 0.0}
        else:
            c = classify_polygon(data)
            if c is None:
                open_n += 1
                continue
        if min(c["l1"], c["l2"]) < COL_MIN or max(c["l1"], c["l2"]) > COL_MAX:
            excluded["size_out_of_range"] = excluded.get("size_out_of_range", 0) + 1
            continue
        c["handle"] = h
        cands.append(c)

    kept, dup = [], 0
    for c in cands:
        if any(k["shape"] == c["shape"] and math.hypot(k["cx"] - c["cx"], k["cy"] - c["cy"]) <= TOL
               for k in kept):
            dup += 1
        else:
            kept.append(c)
    info = {"excluded": excluded, "duplicates": dup, "openGeometry": open_n,
            "otherEntities": other, "blockInserts": len(tops)}
    info.update(stats)
    return kept, info


def layer_census(doc, limit=30):
    n = {}
    for e in doc.modelspace():
        lyr = e.dxf.get("layer")
        n[lyr] = n.get(lyr, 0) + 1
    return [k for k, _ in sorted(n.items(), key=lambda kv: -kv[1])[:limit]]


# ---------------------------------------------------------------- comparison
def _fmt(l1, l2, ang):
    return "%gx%g@%g" % (round(l1, 1), round(l2, 1), round(ang, 1))


def compare_columns(dwg, revit):
    pairs = []
    for i, c in enumerate(dwg):
        for j, r in enumerate(revit):
            d = math.hypot(c["cx"] - float(r["x"]), c["cy"] - float(r["y"]))
            if d <= TOL:
                pairs.append((d, i, j))
    pairs.sort()
    ud, ur, status, issues = set(), set(), {}, []

    def add(st, c=None, r=None, d=None, reason=None):
        status[st] = status.get(st, 0) + 1
        if st == "match":
            return
        base = c if c is not None else {"cx": float(r["x"]), "cy": float(r["y"])}
        issues.append({
            "kind": "column", "status": st, "reason": reason,
            "dwgHandle": c["handle"] if c else None, "revitId": r["id"] if r else None,
            "x": round(base["cx"], 1), "y": round(base["cy"], 1),
            "devMm": round(d, 1) if d is not None else None,
            "dwgShape": c["shape"] if c else None,
            "dwgSize": _fmt(c["l1"], c["l2"], c["angle"]) if c else None,
            "revitSize": _fmt(float(r["b"]), float(r["h"]), float(r.get("rotationDeg") or 0)) if r else None,
            "revitType": r.get("typeName") if r else None,
        })

    for d, i, j in pairs:
        if i in ud or j in ur:
            continue
        ud.add(i)
        ur.add(j)
        c, r = dwg[i], revit[j]
        if c["shape"] != "rect":
            add("present_unchecked", c, r, d)
            continue
        st = column_shape_status(c, r)
        add(st or ("offset" if d > EXACT else "match"), c, r, d)
    for i, c in enumerate(dwg):
        if i not in ud:
            add("missing", c=c, reason={"rect": "not_built", "circle": "circle"}.get(c["shape"], "non_rect"))
    for j, r in enumerate(revit):
        if j not in ur:
            add("extra", r=r)
    counts = {"dwg": len(dwg), "revit": len(revit), "paired": len(ud)}
    return status, counts, issues


# ---------------------------------------------------------------- driver
def audit(payload):
    if payload.get("schema") != SCHEMA:
        raise AuditError("unsupported input schema %r (worker speaks %d)" % (payload.get("schema"), SCHEMA))
    doc = read_cad(payload["cadPath"])
    warnings = []
    ins = doc.header.get("$INSUNITS", 0)
    scale = payload.get("unitScaleMm")
    if scale is None:
        scale = INSUNITS_MM.get(ins)
        if scale is None:
            scale = 1.0
            warnings.append("$INSUNITS=%s has no known mm factor; assumed 1 unit = 1 mm" % ins)
    frame = Frame(scale, payload.get("transform") or {})
    layers = payload.get("layers") or {}
    revit = payload.get("revit") or {}
    kinds, issues, failed = {}, [], False

    if layers.get("column"):
        dwg, info = extract_columns(doc, layers["column"], frame)
        status, counts, iss = compare_columns(dwg, revit.get("columns") or [])
        k = dict(audited=True, layer=layers["column"], counts=counts, status=status, fail=None, **info)
        if counts["dwg"] == 0:
            k["fail"] = "0 items compared"
            k["layersAvailable"] = layer_census(doc)
            failed = True
        for key, what in (("tooDeepInserts", "nested deeper than %d levels" % MAX_BLOCK_DEPTH),
                          ("unreadableInserts", "could not be exploded")):
            if info[key]:
                warnings.append("%d block insert(s) %s and were not read" % (info[key], what))
        kinds["column"] = k
        issues += iss
    else:
        kinds["column"] = {"audited": False}
    for name in ("beam", "grid"):
        kinds[name] = {"audited": False}
        if layers.get(name):
            warnings.append("%s audit is not implemented yet; layer %r ignored" % (name, layers[name]))

    out = {"schema": SCHEMA, "success": True,
           "cad": {"path": payload["cadPath"], "insunits": ins, "unitScaleMm": scale},
           "warnings": warnings, "kinds": kinds, "issues": issues}
    return out, (3 if failed else 0)


def _emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=True))
    sys.stdout.flush()


def main(argv):
    if len(argv) < 2:
        _emit({"schema": SCHEMA, "success": False, "error": "usage: dwg_audit_worker.py <input.json>"})
        return 1
    try:
        with open(argv[1], encoding="utf-8-sig") as f:
            payload = json.load(f)
        out, code = audit(payload)
    except AuditError as e:
        _emit({"schema": SCHEMA, "success": False, "error": str(e)})
        return 1
    except Exception as e:
        _emit({"schema": SCHEMA, "success": False, "error": "%s: %s" % (type(e).__name__, e)})
        return 1
    _emit(out)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
