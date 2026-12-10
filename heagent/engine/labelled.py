"""Labelled DXF export: every plate becomes a BLOCK named by job / assembly / part number, with the ID text inside the plate
(layer PART-ID, for hand marking with a marker) and invisible block attributes (job, assembly, part, qty, material, thickness).
Geometry is the ORIGINAL geometry, not a re-drawn copy, so the cut data is untouched."""
import math
import ezdxf
from ezdxf import path as epath
from ezdxf.lldxf import const
from shapely.geometry import LineString, Polygon, box, Point
from shapely.ops import unary_union, polygonize
from shapely import affinity
from shapely.algorithms.polylabel import polylabel

CHAR_W = 1.1     # estimated character width / height: conservative so the label fits whatever font the CAD viewer uses
MARGIN = 6.0     # keep text this far from every edge and slot
H_MAX, H_MIN, H_GOOD = 45.0, 8.0, 16.0


def _lines(ents):
    out = []
    for e in ents:
        try:
            v = [(q.x, q.y) for q in epath.make_path(e).flattening(0.5)]
        except Exception:
            continue
        if len(v) >= 2: out.append(LineString(v))
    return out


GAP = 0.9   # source contours can be open by up to ~0.6 mm: close them by buffering the line work


def filled(ents):
    """filled region(s) enclosed by the contours of ents, tolerant to small gaps; list of Polygons (outer first)"""
    ls = _lines(ents)
    if not ls: return []
    U = unary_union(ls).buffer(GAP, join_style=2)
    gs = [U] if U.geom_type == "Polygon" else list(U.geoms)
    out = []
    for g in gs:
        p = Polygon(g.exterior).buffer(-GAP, join_style=2)
        if not p.is_empty: out.append(p)
    return sorted(out, key=lambda q: -q.area)


def plate_shape(ents, slots):
    """polygon of the plate with its slots cut out, or None if no closed contour was found"""
    f = filled(ents)
    if not f: return None
    outer = f[0]
    holes = [h for s_ in slots for h in filled(s_["ents"])] + f[1:]
    return outer.difference(unary_union(holes)) if holes else outer


def _variants(l1, l2, l3):
    """label text variants, richest first: [(text, relative height)]"""
    v = [[(l1, 0.7), (l2, 1.0)] + ([(l3, 0.7)] if l3 else []),
         [(l2 + "  " + l1.split()[-1], 1.0)] + ([(l3, 0.7)] if l3 else []),
         [(l2, 1.0)]]
    return v


def _fit(shape, variant, angles):
    """largest height H for which the whole label (rectangle) lies inside the shape; returns (H, centre, angle) or None"""
    inner = shape.buffer(-MARGIN)
    if inner.is_empty: return None
    polys = [inner] if inner.geom_type == "Polygon" else sorted(inner.geoms, key=lambda g: -g.area)
    cands = []
    for pg in polys[:2]:
        cands.append(polylabel(pg, tolerance=2.0))
        cands.append(pg.representative_point())
        x0, y0, x1, y1 = pg.bounds
        step = max(15.0, (x1 - x0) / 60, (y1 - y0) / 60)
        nx, ny = int((x1 - x0) / step) + 1, int((y1 - y0) / step) + 1
        for i in range(nx):
            for j in range(ny):
                p = Point(x0 + i * step, y0 + j * step)
                if pg.contains(p): cands.append(p)
    c0 = cands[0]
    cands.sort(key=lambda p: p.distance(c0)); cands = cands[:500]
    H = H_MAX
    while H >= H_MIN:
        w = max(len(t) * CHAR_W * h * H for t, h in variant)
        ht = sum(h * H for t, h in variant) + 0.45 * H * (len(variant) - 1) + 0.3 * H
        for ang in angles:
            for p in cands:
                r = affinity.rotate(box(p.x - w / 2, p.y - ht / 2, p.x + w / 2, p.y + ht / 2), ang, origin=p)
                if inner.contains(r) or any(g.contains(r) for g in polys): return H, (p.x, p.y), ang
        H *= 0.92
    return None


def _long_axis(shape):
    r = shape.minimum_rotated_rectangle
    c = list(r.exterior.coords)
    e = max(((c[i], c[i + 1]) for i in range(2)), key=lambda s: math.hypot(s[1][0] - s[0][0], s[1][1] - s[0][1]))
    a = math.degrees(math.atan2(e[1][1] - e[0][1], e[1][0] - e[0][0])) % 180
    if a > 90: a -= 180
    if abs(a) < 2: a = 0.0
    if abs(abs(a) - 90) < 2: a = 90.0
    return a


def label_plan(shape, bb, l1, l2, l3):
    """-> list of (text, height, (x, y), angle) in drawing coordinates"""
    if shape is None or shape.is_empty:
        cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
        H = max(H_MIN, min(H_MAX, min(bb[2] - bb[0], bb[3] - bb[1]) / 6))
        var = _variants(l1, l2, l3)[0]; sel = (H, (cx, cy), 0.0)
    else:
        la = _long_axis(shape); angles = [0.0] + ([la] if la != 0.0 else [])
        sel, var = None, None
        for v in _variants(l1, l2, l3):
            f = _fit(shape, v, angles)
            if f and (sel is None or f[0] > sel[0] * 1.0):
                if f[0] >= H_GOOD: sel, var = f, v; break
                if sel is None or f[0] > sel[0]: sel, var = f, v
        if sel is None:
            c = shape.representative_point(); sel = (H_MIN, (c.x, c.y), 0.0); var = _variants(l1, l2, l3)[2]
    H, (cx, cy), ang = sel
    hs = [h * H for t, h in var]; gap = 0.45 * H
    total = sum(hs) + gap * (len(hs) - 1)
    y = total / 2; out = []
    ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    for (t, rel), h in zip(var, hs):
        yc = y - h / 2; y -= h + gap
        out.append((t, h, (cx - yc * sa, cy + yc * ca), ang))
    return out


def _clean(name): return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name)


def build(path, job, assemblies, only=None, note=None):
    """assemblies: list of dict(asm, title, mat, groups=[dict(pn,item,desc,mirror,thk,members=[dict(ents,slots,bb,extra)])])"""
    doc = ezdxf.new("R2010", setup=True); doc.units = ezdxf.units.MM
    for nm, col in (("CUT", 7), ("PART-ID", 3), ("CHAMFER", 4), ("TITLE", 2)):
        doc.layers.add(nm, color=col)
    msp = doc.modelspace(); report = []
    for A in assemblies:
        if only and A["asm"] not in only: continue
        allbb = []
        for g in A["groups"]:
            n = len(g["members"]); pno = g["pn"].split("-")[-2]
            for k, m in enumerate(g["members"], 1):
                bb = m["bb"]; allbb.append(bb); ox, oy = bb[0], bb[1]
                name = _clean(f"{job}-{A['asm']}-{pno}_{k:02d}of{n:02d}")
                blk = doc.blocks.new(name, base_point=(0, 0))
                for e in list(m["ents"]) + [e2 for s in m["slots"] for e2 in s["ents"]]:
                    c = e.copy(); c.translate(-ox, -oy, 0); c.dxf.layer = "CUT"; c.dxf.color = 256; blk.add_entity(c)
                for ents, lay in m.get("extra", []):
                    for e in ents:
                        c = e.copy(); c.translate(-ox, -oy, 0); c.dxf.layer = lay; c.dxf.color = 256; blk.add_entity(c)
                shape = plate_shape(m["ents"], m["slots"]) if m.get("label_shape", True) else None
                tail = f"{g['thk']}mm" if str(g["thk"]).replace('.', '').isdigit() else str(g["thk"])
                if g.get("mirror"): tail += "  MIRROR"
                plan = label_plan(shape, bb, f"{job}  {A['asm']}", f"{pno}  {k}/{n}" if n > 1 else pno, tail)
                for t, h, (x, y), ang in plan:
                    tx = blk.add_text(t, height=h, rotation=ang, dxfattribs={"layer": "PART-ID", "color": 256})
                    tx.set_placement((x - ox, y - oy), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
                for i, tag in enumerate(("JOB", "ASSEMBLY", "PART_NO", "ITEM", "QTY", "MATERIAL", "THICKNESS", "HAND_NOTE", "DESCRIPTION")):
                    blk.add_attdef(tag, (0, -6 * (i + 1)), "", dxfattribs={"height": 4, "layer": "PART-ID", "flags": const.ATTRIB_INVISIBLE})
                ref = msp.add_blockref(name, (ox, oy))
                ref.add_auto_attribs({"JOB": job, "ASSEMBLY": A["asm"], "PART_NO": g["pn"], "ITEM": str(g["item"]), "QTY": str(n),
                                      "MATERIAL": g.get("mat", A["mat"]), "THICKNESS": str(g["thk"]),
                                      "HAND_NOTE": f"MIRROR OF ITEM {g['mirror']}" if g.get("mirror") else "-", "DESCRIPTION": g["desc"]})
                report.append((A["asm"], name, g["pn"], k, n, plan[0][1], plan[0][3]))
        if allbb:
            x0 = min(b[0] for b in allbb); y1 = max(b[3] for b in allbb)
            t = msp.add_text(f"{job}   {A['asm']}   {A['title']}   ({A['mat']})", height=140, dxfattribs={"layer": "TITLE"})
            t.set_placement((x0, y1 + 260))
            t = msp.add_text("TEXT ON LAYER PART-ID IS FOR HAND MARKING ONLY - SWITCH THAT LAYER OFF BEFORE CUTTING", height=60, dxfattribs={"layer": "TITLE"})
            t.set_placement((x0, y1 + 120))
    doc.saveas(path)
    return report
