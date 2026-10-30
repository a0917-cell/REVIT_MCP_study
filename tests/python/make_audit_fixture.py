"""Synthetic DXF + Revit-side JSON with seeded differences for dwg_audit_worker.

No real project data. Every case below names the status the worker must report,
and EXPECTED is derived from that table, so a case added without a status fails loudly.
"""
import json
import math
import os

import ezdxf

COL = "S-COL"

# (key, dwg shape, revit column or None, expected status, expected missing reason)
#   dwg shape: ("rect", cx, cy, w, h, angle_deg) | ("circle", cx, cy, d) | ("lshape", cx, cy)
#              ("chamfer", cx, cy, size, chamfer) | ("lines", cx, cy, w, h) | None (revit only)
#   revit: (x, y, b, h, rot_deg)
CASES = [
    ("match",          ("rect", 0, 0, 600, 800, 0),          (0, 0, 600, 800, 0),        "match", None),
    ("match_3mm",      ("rect", 8000, 0, 600, 800, 0),       (8003, 0, 600, 800, 0),     "match", None),
    ("offset_20mm",    ("rect", 16000, 0, 600, 800, 0),      (16020, 0, 600, 800, 0),    "offset", None),
    ("swapped",        ("rect", 0, 8000, 600, 800, 0),       (0, 8000, 800, 600, 0),     "swapped", None),
    ("size",           ("rect", 8000, 8000, 600, 800, 0),    (8000, 8000, 600, 900, 0),  "size_mismatch", None),
    ("not_built",      ("rect", 16000, 8000, 600, 800, 0),   None,                       "missing", "not_built"),
    ("extra",          None,                                  (24000, 0, 600, 800, 0),    "extra", None),
    # import tool run twice: second column on top of "match"; must not pair with the same DWG rectangle
    ("double_built",   None,                                  (0, 0, 600, 800, 0),        "extra", None),
    ("circle_missing", ("circle", 24000, 8000, 600),          None,                       "missing", "circle"),
    ("lshape_missing", ("lshape", 0, 16000),                  None,                       "missing", "non_rect"),
    ("chamfered",      ("chamfer", 8000, 16000, 700, 50),     (8000, 16000, 700, 700, 0), "match", None),
    ("line_loop",      ("lines", 16000, 16000, 500, 500),     (16000, 16000, 500, 500, 0), "match", None),
    ("rot30",          ("rect", 0, 24000, 600, 800, 30),     (0, 24000, 600, 800, 30),   "match", None),
    ("rot_wrong",      ("rect", 8000, 24000, 600, 800, 30),  (8000, 24000, 600, 800, 0),  "rotation_mismatch", None),
    ("circle_built",   ("circle", 16000, 24000, 500),         (16000, 24000, 500, 500, 0), "present_unchecked", None),
]
TINY = ("rect", 24000, 16000, 50, 50, 0)       # excluded: size_out_of_range
DUPLICATE_OF = 0                                # CASES[0] drawn twice -> 1 duplicate


def _expected():
    status, reasons = {}, {}
    for _, dwg, rv, st, why in CASES:
        status[st] = status.get(st, 0) + 1
        if why:
            reasons[why] = reasons.get(why, 0) + 1
    return {
        "status": status,
        "missing_reasons": reasons,
        "dwg": sum(1 for c in CASES if c[1] is not None),
        "revit": sum(1 for c in CASES if c[2] is not None),
        "paired": sum(1 for c in CASES if c[1] is not None and c[2] is not None),
        "excluded": {"size_out_of_range": 1},
        "duplicates": 1,
        "open_geometry": 2,
    }


EXPECTED = _expected()


def _rect_pts(cx, cy, w, h, ang):
    a = math.radians(ang)
    ux, uy = math.cos(a), math.sin(a)
    vx, vy = -uy, ux
    pts = []
    for sw, sh in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        pts.append((cx + sw * w / 2 * ux + sh * h / 2 * vx, cy + sw * w / 2 * uy + sh * h / 2 * vy))
    return pts


def _draw(msp, shape, k, layer=COL):
    """Draw one shape in drawing units (mm divided by k)."""
    kind = shape[0]
    att = {"layer": layer}
    sc = lambda pts: [(x / k, y / k) for x, y in pts]
    if kind == "rect":
        _, cx, cy, w, h, ang = shape
        msp.add_lwpolyline(sc(_rect_pts(cx, cy, w, h, ang)), close=True, dxfattribs=att)
    elif kind == "circle":
        _, cx, cy, d = shape
        msp.add_circle((cx / k, cy / k), d / 2.0 / k, dxfattribs=att)
    elif kind == "lshape":
        _, cx, cy = shape
        pts = [(0, 0), (800, 0), (800, 300), (300, 300), (300, 800), (0, 800)]
        msp.add_lwpolyline(sc([(cx - 400 + x, cy - 400 + y) for x, y in pts]), close=True, dxfattribs=att)
    elif kind == "chamfer":
        _, cx, cy, s, c = shape
        hs = s / 2.0
        pts = [(-hs + c, -hs), (hs - c, -hs), (hs, -hs + c), (hs, hs - c),
               (hs - c, hs), (-hs + c, hs), (-hs, hs - c), (-hs, -hs + c)]
        msp.add_lwpolyline(sc([(cx + x, cy + y) for x, y in pts]), close=True, dxfattribs=att)
    elif kind == "lines":
        _, cx, cy, w, h = shape
        p = sc(_rect_pts(cx, cy, w, h, 0))
        for i in range(4):
            msp.add_line(p[i], p[(i + 1) % 4], dxfattribs=att)
    else:
        raise ValueError(kind)


def _block_shape(shape):
    """(shape drawn centred at the origin and unrotated, insert point, insert rotation)."""
    kind, cx, cy = shape[0], shape[1], shape[2]
    if kind == "rect":
        return ("rect", 0, 0, shape[3], shape[4], 0), (cx, cy), shape[5]
    return (kind, 0, 0) + tuple(shape[3:]), (cx, cy), 0


def _draw_as_insert(doc, msp, shape, k, n):
    """Draw a shape as a block reference. Exercises the CAD layer rules on purpose:
    - default: block content on layer "0", INSERT on the column layer (content inherits it)
    - "lines": content on the column layer itself, INSERT on layer "0" (content keeps its layer)
    - "chamfer": nested, outer block holds an INSERT of the inner block, both on "0"
    """
    local, at, rot = _block_shape(shape)
    name = "COLBLK_%d" % n
    blk = doc.blocks.new(name)
    if shape[0] == "lines":
        _draw(blk, local, k, layer=COL)
        ins_layer = "0"
    elif shape[0] == "chamfer":
        inner = doc.blocks.new(name + "_IN")
        _draw(inner, local, k, layer="0")
        blk.add_blockref(inner.name, (0, 0), dxfattribs={"layer": "0"})
        ins_layer = COL
    else:
        _draw(blk, local, k, layer="0")
        ins_layer = COL
    msp.add_blockref(name, (at[0] / k, at[1] / k), dxfattribs={"layer": ins_layer, "rotation": rot})


INSUNITS_MM_PER_UNIT = {4: 1.0, 5: 10.0, 6: 1000.0}
BLOCK_INSERTS = sum(1 for c in CASES if c[1] is not None) + 2   # + duplicate + tiny


def build(out_dir, insunits=4, layer=COL, as_insert=False):
    """Write fixture.dxf and input.json into out_dir; return the input.json path.

    insunits: DXF $INSUNITS code; the drawing is written in that unit, Revit data stays in mm.
    layer: column layer name passed to the worker (pass a wrong one to test the 0-item guard).
    as_insert: draw every column as a block reference (see _draw_as_insert), plus a decoy
               column-sized block on a furniture layer that must not be read.
    """
    k = INSUNITS_MM_PER_UNIT[insunits]
    doc = ezdxf.new()
    doc.header["$INSUNITS"] = insunits
    doc.layers.add(COL)
    msp = doc.modelspace()
    shapes = [c[1] for c in CASES if c[1] is not None] + [CASES[DUPLICATE_OF][1], TINY]
    for n, shape in enumerate(shapes):
        if as_insert:
            _draw_as_insert(doc, msp, shape, k, n)
        else:
            _draw(msp, shape, k)
    if as_insert:
        decoy = doc.blocks.new("DECOY")
        _draw(decoy, ("rect", 0, 0, 600, 800, 0), k, layer="0")
        msp.add_blockref("DECOY", (40000 / k, 0), dxfattribs={"layer": "A-FURN"})
    msp.add_lwpolyline([(30000 / k, 0), (31000 / k, 0), (31000 / k, 1000 / k)], dxfattribs={"layer": COL})
    msp.add_line((30000 / k, 5000 / k), (32000 / k, 5000 / k), dxfattribs={"layer": COL})
    dxf_path = os.path.join(out_dir, "fixture.dxf")
    doc.saveas(dxf_path)

    columns = []
    for i, (key, _, rv, _, _) in enumerate(CASES):
        if rv is None:
            continue
        x, y, b, h, rot = rv
        columns.append({"id": 1000 + i, "x": x, "y": y, "b": b, "h": h, "rotationDeg": rot,
                        "typeName": "%dx%d" % (b, h), "familyName": "RC Column", "key": key})
    payload = {
        "schema": 1,
        "cadPath": dxf_path,
        "unitScaleMm": None,
        "transform": {"originMm": [0, 0, 0], "basisX": [1, 0, 0], "basisY": [0, 1, 0], "basisZ": [0, 0, 1]},
        "layers": {"column": layer},
        "revit": {"columns": columns},
    }
    in_path = os.path.join(out_dir, "input.json")
    with open(in_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    return in_path
