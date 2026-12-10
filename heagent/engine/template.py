#!/usr/bin/env python3
"""DXF part -> dimensioned part drawing (A3, HE title block, DXF + PDF + PNG).

usage:
  python3 dxf_part_drawing.py part.dxf --material "WEARPLATE 450" --thk 20 [options]

options:
  --job 001 --unit 001 --letter P --serial 1   part no. = HE-<job>-<unit>-<letter><serial 4 digits>-<rev>
  --part-no HE-001-001-P0001-A                 override the generated part number
  --desc "WEAR PLATE"   --product "BUCKET REPAIR"   --rev A
  --layers CUT,0        only read these DXF layers (default: all)
  --part N              only draw the N-th part found in the DXF (default: every part)
  --list                list the parts found and stop
  --out outdir          output folder (default ./out_parts)

What it dimensions
  * overall width / height
  * chained horizontal dims across the top (outline vertices) and bottom (hole / cut-out positions)
  * chained vertical dims on the right (outline) and left (hole / cut-out positions)
  * holes: count x diameter note on one hole of each size, centre marks
  * outer arcs: radius notes
  * non-orthogonal outline edges: angle against the adjacent horizontal / vertical edge
  * side view with thickness; smallest square, mass, scale in the title block
Units are taken as millimetres.
"""
import sys, os, math, argparse, datetime
import ezdxf
from ezdxf.math import Vec2
from ezdxf.addons.drawing import Frontend, RenderContext
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy, ColorPolicy, TextPolicy
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

TOL = 0.05
DENSITY = 7.85e-6          # kg per mm3 (steel)
COMPANY = "Hydraulic Engineering SARL"
HERE = os.path.dirname(os.path.abspath(__file__))
LOGO = os.path.join(os.path.dirname(HERE), "knowledge", "he_logo.jpg")
SCALES = [1, 2, 2.5, 4, 5, 8, 10, 15, 20, 25, 30, 40, 50, 75, 100]


# ------------------------------------------------------------------ geometry
class Seg:
    __slots__ = ("t", "p", "q", "c", "r", "ccw")

    def __init__(self, t, p, q, c=None, r=None, ccw=True):
        self.t, self.p, self.q, self.c, self.r, self.ccw = t, p, q, c, r, ccw

    def rev(self):
        return Seg(self.t, self.q, self.p, self.c, self.r, (not self.ccw) if self.t == "A" else True)


def arc_seg(c, r, a0, a1):
    c = Vec2(c)
    p = c + Vec2.from_deg_angle(a0, r)
    q = c + Vec2.from_deg_angle(a1, r)
    return Seg("A", p, q, c, r, True)


def read_geometry(path, layers=None):
    doc = ezdxf.readfile(path)
    segs, circles, skipped = [], [], {}

    def add(e):
        t = e.dxftype()
        if t == "LINE":
            p, q = Vec2(e.dxf.start), Vec2(e.dxf.end)
            if p.distance(q) > 1e-6:
                segs.append(Seg("L", p, q))
        elif t == "ARC":
            segs.append(arc_seg(e.dxf.center, e.dxf.radius, e.dxf.start_angle, e.dxf.end_angle))
        elif t == "CIRCLE":
            circles.append((Vec2(e.dxf.center), e.dxf.radius))
        elif t in ("LWPOLYLINE", "POLYLINE"):
            for v in e.virtual_entities():
                add(v)
        else:
            skipped[t] = skipped.get(t, 0) + 1

    for e in doc.modelspace():
        if layers and e.dxf.layer not in layers:
            continue
        add(e)
    return segs, circles, skipped


def chain(segs):
    cell = 0.1
    ends = {}

    def key(v):
        return (round(v.x / cell), round(v.y / cell))

    for i, s in enumerate(segs):
        for pt in (s.p, s.q):
            ends.setdefault(key(pt), []).append(i)

    def near(pt):
        kx, ky = key(pt)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for i in ends.get((kx + dx, ky + dy), ()):
                    yield i

    used = [False] * len(segs)
    loops, opens = [], []
    for i, s in enumerate(segs):
        if used[i]:
            continue
        used[i] = True
        cur = [s]
        start, end = s.p, s.q
        while end.distance(start) > TOL:
            nxt = None
            for j in near(end):
                if used[j]:
                    continue
                t = segs[j]
                if t.p.distance(end) < TOL:
                    nxt = t; used[j] = True; break
                if t.q.distance(end) < TOL:
                    nxt = t.rev(); used[j] = True; break
            if nxt is None:
                break
            cur.append(nxt)
            end = nxt.q
        (loops if end.distance(start) <= TOL else opens).append(cur)
    return loops, opens


def seg_points(s, step=1.0):
    if s.t == "L":
        return [s.p, s.q]
    a0 = (s.p - s.c).angle_deg
    a1 = (s.q - s.c).angle_deg
    sweep = (a1 - a0) % 360 if s.ccw else -((a0 - a1) % 360)
    if abs(sweep) < 1e-9:
        sweep = 360 if s.ccw else -360
    n = max(2, int(abs(sweep) / step) + 1)
    return [s.c + Vec2.from_deg_angle(a0 + sweep * k / n, s.r) for k in range(n + 1)]


def loop_poly(loop):
    pts = []
    for s in loop:
        pp = seg_points(s)
        pts.extend(pp[:-1])
    return pts


def poly_area(pts):
    a = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]; x2, y2 = pts[(i + 1) % len(pts)]
        a += x1 * y2 - x2 * y1
    return a / 2


def in_poly(pt, poly):
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]; x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def bbox(pts):
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def as_circle(loop):
    if all(s.t == "A" for s in loop):
        c, r = loop[0].c, loop[0].r
        if all(s.c.distance(c) < TOL * 4 and abs(s.r - r) < TOL * 4 for s in loop):
            return c, r
    return None


class Part:
    pass


def find_parts(segs, circles):
    loops, opens = chain(segs)
    items = []                                   # (kind, data, polygon)
    for lp in loops:
        poly = loop_poly(lp)
        circ = as_circle(lp)
        items.append(["circ" if circ else "loop", circ if circ else lp, poly])
    for c, r in circles:
        poly = [c + Vec2.from_deg_angle(a, r) for a in range(0, 360, 2)]
        items.append(["circ", (c, r), poly])
    # an item is a hole/cut-out if it lies inside a larger loop item
    parts = []
    big = [it for it in items if it[0] == "loop" or True]
    for i, it in enumerate(items):
        pt = it[2][0]
        parent = None
        area_i = abs(poly_area(it[2]))
        for j, other in enumerate(items):
            if i == j or abs(poly_area(other[2])) <= area_i:
                continue
            if in_poly(pt, other[2]):
                if parent is None or abs(poly_area(other[2])) < abs(poly_area(items[parent][2])):
                    parent = j
        it.append(parent)
    # top-level = no parent; nested twice (island inside a hole) is ignored
    tops = [i for i, it in enumerate(items) if it[3] is None]
    tops.sort(key=lambda i: (round(bbox(items[i][2])[1] / 50), bbox(items[i][2])[0]))
    for i in tops:
        p = Part()
        it = items[i]
        p.kind, p.data, p.poly = it[0], it[1], it[2]
        p.children = [items[j] for j, o in enumerate(items) if o[3] == i]
        parts.append(p)
    return parts, opens


# ------------------------------------------------------------------ part analysis
def analyse(part):
    """Normalise to origin (0,0) and collect features."""
    minx, miny, maxx, maxy = bbox(part.poly)
    off = Vec2(minx, miny)
    part.W, part.H = maxx - minx, maxy - miny
    sh = lambda v: Vec2(v) - off
    part.outer = []                     # list of Seg (shifted)
    if part.kind == "circ":
        c, r = part.data
        part.disc = (sh(c), r)
    else:
        part.disc = None
        for s in part.data:
            part.outer.append(Seg(s.t, sh(s.p), sh(s.q), sh(s.c) if s.c is not None else None, s.r, s.ccw))
    part.holes, part.cuts = [], []
    area = abs(poly_area(part.poly))
    for kind, data, poly, _ in part.children:
        area -= abs(poly_area(poly))
        if kind == "circ":
            c, r = data
            part.holes.append((sh(c), r))
        else:
            sp = [sh(p) for p in poly]
            part.cuts.append(bbox(sp))
    part.area = area
    return part


def uniq(vals, tol=0.06):
    out = []
    for v in sorted(vals):
        if not out or v - out[-1] > tol:
            out.append(v)
    return out


def fmt(v):
    v = round(v, 1)
    return f"{v:.0f}" if abs(v - round(v)) < 0.05 else f"{v:.1f}"


# ------------------------------------------------------------------ drawing helpers
def draw_part(doc, msp, part, N, OX, OY, thk):
    s = 1.0 / N
    P = lambda x, y: (OX + x * s, OY + y * s)
    TXT = 2.5
    W, H = part.W, part.H
    pw, ph = W * s, H * s

    def line(p, q, layer="PART", lw=50):
        msp.add_line(p, q, dxfattribs={"layer": layer, "lineweight": lw})

    # outline
    if part.disc:
        c, r = part.disc
        msp.add_circle(P(c.x, c.y), r * s, dxfattribs={"layer": "PART", "lineweight": 50})
    else:
        for sg in part.outer:
            if sg.t == "L":
                line(P(*sg.p), P(*sg.q))
            else:
                # DXF ARC is always ccw: use start/end accordingly
                a_p = (sg.p - sg.c).angle_deg; a_q = (sg.q - sg.c).angle_deg
                a0, a1 = (a_p, a_q) if sg.ccw else (a_q, a_p)
                msp.add_arc(P(sg.c.x, sg.c.y), sg.r * s, a0, a1, dxfattribs={"layer": "PART", "lineweight": 50})
    for c, r in part.holes:
        msp.add_circle(P(c.x, c.y), r * s, dxfattribs={"layer": "PART", "lineweight": 50})
        k = r * s + 2
        line(P(c.x, c.y)[0:1] + (P(c.x, c.y)[1] - k,), (P(c.x, c.y)[0], P(c.x, c.y)[1] + k), "CENTER", 18)
        line((P(c.x, c.y)[0] - k, P(c.x, c.y)[1]), (P(c.x, c.y)[0] + k, P(c.x, c.y)[1]), "CENTER", 18)
    for (x0, y0, x1, y1) in part.cuts:
        pts = [P(x0, y0), P(x1, y0), P(x1, y1), P(x0, y1)]
        # cut-outs are re-drawn from their true outline below
    for kind, data, poly, _ in part.children:
        if kind == "loop":
            for sg in data:
                sp = lambda v: Vec2(v) - Vec2(bbox(part.poly)[0], bbox(part.poly)[1])
                if sg.t == "L":
                    line(P(*sp(sg.p)), P(*sp(sg.q)))
                else:
                    c = sp(sg.c)
                    a_p = (sg.p - sg.c).angle_deg; a_q = (sg.q - sg.c).angle_deg
                    a0, a1 = (a_p, a_q) if sg.ccw else (a_q, a_p)
                    msp.add_arc(P(c.x, c.y), sg.r * s, a0, a1, dxfattribs={"layer": "PART", "lineweight": 50})

    # ---------------- dimensions
    def lin(p1, p2, base, angle, value):
        d = msp.add_linear_dim(base=base, p1=p1, p2=p2, angle=angle, text=fmt(value), dimstyle="HE",
                               dxfattribs={"layer": "DIM"})
        d.render()

    def chain_h(xs, ref, y_base):
        for a, b in zip(xs[:-1], xs[1:]):
            lin(P(a, ref[a]), P(b, ref[b]), (OX + a * s, y_base), 0, b - a)

    def chain_v(ys, ref, x_base):
        for a, b in zip(ys[:-1], ys[1:]):
            lin(P(ref[a], a), P(ref[b], b), (x_base, OY + a * s), 90, b - a)

    # x / y coordinates, each with the feature point its extension line should touch
    def put(d, k, v, pick):
        k = round(k, 1)
        d[k] = pick(d[k], v) if k in d else v

    ox_ref, oy_ref, hx_ref, hy_ref = {0.0: 0.0, round(W, 1): 0.0}, {0.0: 0.0, round(H, 1): 0.0}, {}, {}
    ox_ref, oy_ref = {}, {}
    for sg in part.outer:
        for pt in (sg.p, sg.q):
            put(ox_ref, pt.x, pt.y, max); put(oy_ref, pt.y, pt.x, max)
    hx_ref = {0.0: 0.0, round(W, 1): 0.0}; hy_ref = {0.0: 0.0, round(H, 1): 0.0}
    for c, r in part.holes:
        put(hx_ref, c.x, c.y, min); put(hy_ref, c.y, c.x, min)
    for (x0, y0, x1, y1) in part.cuts:
        put(hx_ref, x0, y0, min); put(hx_ref, x1, y0, min); put(hy_ref, y0, x0, min); put(hy_ref, y1, x0, min)
    # outline chains project from the bounding edges so the extension lines stay outside the part
    ox_ref = {k: H for k in ox_ref}; oy_ref = {k: W for k in oy_ref}
    ox_ref.setdefault(0.0, H); ox_ref.setdefault(round(W, 1), H)
    oy_ref.setdefault(0.0, W); oy_ref.setdefault(round(H, 1), W)
    ox, oy, hx, hy = uniq(ox_ref), uniq(oy_ref), uniq(hx_ref), uniq(hy_ref)

    top_y = OY + ph + 12
    bot_y = OY - 12
    right_x = OX + pw + 12
    left_x = OX - 12
    skipped = 0

    def gaps_ok(vs):
        return all((b - a) * s >= 6.5 for a, b in zip(vs[:-1], vs[1:]))

    if len(ox) > 2:
        if gaps_ok(ox):
            chain_h(ox, ox_ref, top_y)
        else:
            skipped += 1
    if len(hx) > 2:
        if gaps_ok(hx):
            chain_h(hx, hx_ref, bot_y)
        else:
            skipped += 1
    if len(oy) > 2:
        if gaps_ok(oy):
            chain_v(oy, oy_ref, right_x)
        else:
            skipped += 1
    if len(hy) > 2:
        if gaps_ok(hy):
            chain_v(hy, hy_ref, left_x)
        else:
            skipped += 1
    # overall
    lin(P(0, 0), P(W, 0), (OX, OY - (24 if len(hx) > 2 else 12)), 0, W)
    lin(P(0, 0), P(0, H), (OX - (24 if len(hy) > 2 else 12), OY), 90, H)

    # holes: leader note on one hole per diameter
    groups = {}
    for c, r in part.holes:
        groups.setdefault(round(2 * r, 1), []).append((c, r))

    def arrow(tip, frm, size=2.0):
        d = Vec2(frm) - Vec2(tip)
        L = d.magnitude
        if L < 1e-6:
            return
        u = d / L
        n = Vec2(-u.y, u.x)
        a = Vec2(tip) + u * size + n * (size * 0.17)
        b = Vec2(tip) + u * size - n * (size * 0.17)
        msp.add_solid([tuple(Vec2(tip)), tuple(a), tuple(b)], dxfattribs={"layer": "DIM"})

    def note(tip, to, txt, align_left=True):
        msp.add_line(tip, to, dxfattribs={"layer": "DIM"})
        arrow(tip, to)
        t = msp.add_text(txt, height=TXT, dxfattribs={"layer": "DIM"})
        t.set_placement((to[0] + (1.5 if align_left else -1.5), to[1] - 0.8),
                        align=ezdxf.enums.TextEntityAlignment.LEFT if align_left else ezdxf.enums.TextEntityAlignment.RIGHT)

    ctr = Vec2(W / 2, H / 2)
    for dia, lst in groups.items():
        c, r = lst[0]
        away = (ctr - c)
        u = away.normalize() if away.magnitude > 1e-6 else Vec2(1, 1).normalize()
        ang = math.radians(45) * round(u.angle / math.radians(45))
        u = Vec2.from_angle(ang)
        tip = Vec2(*P(c.x, c.y)) + u * (r * s)
        to = tip + u * 14
        txt = (f"{len(lst)}X " if len(lst) > 1 else "") + f"Ø{fmt(dia)}"
        note(tuple(tip), tuple(to), txt, align_left=(u.x >= 0))

    # arcs on the outline: radius notes
    seen = set()
    for sg in part.outer:
        if sg.t != "A":
            continue
        k = (round(sg.r, 1), round(sg.c.x), round(sg.c.y))
        if k in seen:
            continue
        seen.add(k)
        a_p = (sg.p - sg.c).angle_deg; a_q = (sg.q - sg.c).angle_deg
        sweep = (a_q - a_p) % 360 if sg.ccw else -((a_p - a_q) % 360)
        mid = sg.c + Vec2.from_deg_angle(a_p + sweep / 2, sg.r)
        out = (mid - sg.c).normalize()
        tip = Vec2(*P(mid.x, mid.y))
        to = tip + out * 12
        note(tuple(tip), tuple(to), f"R{fmt(sg.r)}", align_left=(out.x >= 0))

    # angles on non-orthogonal outline edges
    n = len(part.outer)
    done = []
    for i, sg in enumerate(part.outer):
        if sg.t != "L":
            continue
        d = (sg.q - sg.p)
        ang = math.degrees(math.atan2(d.y, d.x)) % 180
        if min(ang % 90, 90 - ang % 90) < 0.15:
            continue
        # choose a vertex whose other edge is a straight horizontal / vertical line
        cand = []
        prev, nxt = part.outer[i - 1], part.outer[(i + 1) % n]
        for vtx, far, adj in ((sg.p, sg.q, prev), (sg.q, sg.p, nxt)):
            if adj.t == "L":
                da = adj.q - adj.p
                aa = math.degrees(math.atan2(da.y, da.x)) % 180
                if min(aa % 90, 90 - aa % 90) < 0.15:
                    cand.append((vtx, far, adj))
        if not cand:
            continue
        vtx, far, _adj = cand[0]
        sig = (round(vtx.x), round(vtx.y), round(ang))
        if sig in done:
            continue
        done.append(sig)
        d1 = (far - vtx).normalize()
        adj_edge = cand[0][2]
        da = (adj_edge.q - adj_edge.p)
        ax = Vec2(1, 0) if abs(da.x) >= abs(da.y) else Vec2(0, 1)
        d2 = ax if ax.dot(d1) >= 0 else -ax
        theta = math.degrees(math.acos(max(-1, min(1, d2.dot(d1)))))
        L = 16
        c0 = Vec2(*P(vtx.x, vtx.y))
        pa, pb = c0 + d1 * L, c0 + d2 * L
        if d1.det(d2) < 0:
            pa, pb = pb, pa
        bis = (d1 + d2).normalize()
        base = c0 + bis * (L - 3)
        txt = f"{fmt(theta)}°"
        dd = msp.add_angular_dim_3p(base=tuple(base), center=tuple(c0), p1=tuple(pa), p2=tuple(pb), text=txt,
                                    dimstyle="HE", dxfattribs={"layer": "DIM"})
        dd.render()
        # extension of the horizontal / vertical reference if the vertex ray leaves the part
        msp.add_line(tuple(c0), tuple(c0 + d2 * (L + 2)), dxfattribs={"layer": "DIM"})

    # side view (thickness)
    sx = OX - 58
    tw = max(thk * s, 0.6)
    msp.add_lwpolyline([(sx, OY), (sx + tw, OY), (sx + tw, OY + ph), (sx, OY + ph)], close=True,
                       dxfattribs={"layer": "PART", "lineweight": 50})
    d = msp.add_linear_dim(base=(sx, OY - 12), p1=(sx, OY), p2=(sx + tw, OY), angle=0, text=fmt(thk),
                           dimstyle="HE", dxfattribs={"layer": "DIM"})
    d.render()
    return skipped


# ------------------------------------------------------------------ sheet (frame + title block)
def sheet(doc, msp, f):
    def line(x1, y1, x2, y2, lw=25, layer="SHEET"):
        msp.add_line((x1, y1), (x2, y2), dxfattribs={"layer": layer, "lineweight": lw})

    def rect(x1, y1, x2, y2, lw=25):
        line(x1, y1, x2, y1, lw); line(x2, y1, x2, y2, lw); line(x2, y2, x1, y2, lw); line(x1, y2, x1, y1, lw)

    def text(x, y, s, h=2.5, align="LEFT"):
        if s in (None, ""):
            return
        t = msp.add_text(str(s), height=h, dxfattribs={"layer": "SHEET"})
        t.set_placement((x, y), align={"LEFT": ezdxf.enums.TextEntityAlignment.LEFT,
                                       "CENTER": ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER,
                                       "MLEFT": ezdxf.enums.TextEntityAlignment.MIDDLE_LEFT,
                                       "RIGHT": ezdxf.enums.TextEntityAlignment.RIGHT}[align])

    X0, Y0, X1, Y1 = 10, 10, 410, 287
    rect(5, 5, 415, 292, 35); rect(X0, Y0, X1, Y1, 50)
    zw, zh = (X1 - X0) / 12, (Y1 - Y0) / 8
    for i in range(12):
        cx = X0 + zw * (i + .5)
        text(cx, 7.5, str(i + 1), 2, "CENTER"); text(cx, 289.5, str(i + 1), 2, "CENTER")
        if i:
            line(X0 + zw * i, 5, X0 + zw * i, 10, 18); line(X0 + zw * i, 287, X0 + zw * i, 292, 18)
    for j in range(8):
        cy = Y0 + zh * (7 - j + .5)
        text(7.5, cy, "ABCDEFGH"[j], 2, "CENTER"); text(412.5, cy, "ABCDEFGH"[j], 2, "CENTER")
        if j:
            line(5, Y1 - zh * j, 10, Y1 - zh * j, 18); line(410, Y1 - zh * j, 415, Y1 - zh * j, 18)

    # notes + route row + smallest square
    text(X0 + 2, Y1 - 4, "REMOVE ALL BURRS AND SHARP EDGES.  DO NOT SCALE THIS DRAWING.", 2.2, "MLEFT")
    rect(255, Y1 - 13, X1, Y1 - 8)
    for lab, x in (("ROUTE:", 257), ("PROFILE: X", 285), ("CHAMFER: -", 320), ("BEND: -", 352), ("MACHINE: -", 378)):
        text(x, Y1 - 10.5, lab, 1.8, "MLEFT")
    rect(255, Y1 - 18, X1, Y1 - 13)
    text(257, Y1 - 15.5, "SMALLEST SQUARE:", 1.8, "MLEFT")
    text(300, Y1 - 15.5, f"DIM 1: {fmt(f['dim1'])}", 1.8, "MLEFT")
    text(350, Y1 - 15.5, f"DIM 2: {fmt(f['dim2'])}", 1.8, "MLEFT")

    # title block
    TB = 50
    rect(X0, Y0, X1, TB, 50)
    tw = 48
    tol = [("METRIC TOL", "+/-"), ("0-1000", "1"), ("1000-2000", "2"), (">2000", "3"), ("1 PLACE DIM", "0.5"),
           ("2 PLACE DIM", "0.01"), ("ANGULAR DIM", "1 deg")]
    for i, (a, b) in enumerate(tol):
        y = TB - 5 * (i + 1)
        line(X0, y, X0 + tw, y)
        text(X0 + 1.5, y + 2.5, a, 1.8, "MLEFT"); text(X0 + tw - 1.5, y + 2.5, b, 1.8, "RIGHT")
    line(X0 + tw, Y0, X0 + tw, TB)
    text(X0 + 1.5, Y0 + 1.2, "THIRD ANGLE PROJECTION", 1.4)
    mx = X0 + tw + 40
    line(mx, Y0, mx, TB)
    text((X0 + tw + mx) / 2, TB - 4, "UNLESS OTHERWISE SPECIFIED:", 1.8, "CENTER")
    text(X0 + tw + 2, TB - 11, "UNFINISHED TO UNFINISHED SURFACE", 1.5)
    text(X0 + tw + 2, TB - 14, "DIMENSIONS SHALL CONFORM", 1.5)
    text(X0 + tw + 2, TB - 18, "TRIM SETTING ALLOWANCES TO FIT", 1.5)
    text(X0 + tw + 2, TB - 21, "UPON ASSEMBLY. REMOVE ALL BURRS.", 1.5)
    ix1 = mx + 150
    fh = (TB - Y0) / 4
    for i, (k, v) in enumerate([("PRODUCT:", f["product"]), ("DESCRIPTION:", f["desc"]),
                                ("FILE NAME:", f["file"]), ("PART/DRW NO:", f["partno"])]):
        y = TB - fh * (i + 1)
        line(mx, y, ix1, y)
        text(mx + 1.5, y + fh / 2, k, 1.8, "MLEFT")
        text(mx + 28, y + fh / 2, v, 3.0 if k.startswith("PART") else 2.4, "MLEFT")
        if k.startswith("PRODUCT") and f.get("job"):
            line(mx + 95, y, mx + 95, y + fh)
            text(mx + 97, y + fh / 2, "JOB NO:", 1.8, "MLEFT"); text(mx + 112, y + fh / 2, f["job"], 3.0, "MLEFT")
    line(ix1, Y0, ix1, TB)
    mx2 = ix1 + 40
    line(mx2, Y0, mx2, TB)
    for i, (k, v) in enumerate([("MASS:", f["mass"]), ("THK:", (f["thk"] if isinstance(f["thk"], str) else f"{fmt(f['thk'])} mm")), ("MATERIAL:", f["material"]),
                                ("SCALE:", f["scale"])]):
        y = TB - fh * (i + 1)
        line(ix1, y, mx2, y)
        text(ix1 + 1.5, y + fh / 2, k, 1.8, "MLEFT"); text(ix1 + 16, y + fh / 2, v, 2.2, "MLEFT")
    rx0 = mx2
    for i in range(2):
        line(rx0, TB - fh * (i + 1), X1, TB - fh * (i + 1))
    for c, v in zip([0, 10, 33, 62, 80], ("REV", "DATE", "DESCRIPTION", "DRAWN", "APPROVED")):
        text(rx0 + 1.5 + c * .75, TB - fh * .5, v, 1.8, "MLEFT")
    for c, v in zip([0, 10, 33, 62, 80], (f["rev"], f["date"], "FIRST RELEASE", "-", "-")):
        text(rx0 + 1.5 + c * .75, TB - fh * 1.5, v, 1.8, "MLEFT")
    logo_box = None
    LOGO_H = 2 * fh - 4
    if os.path.exists(LOGO):
        from PIL import Image
        lw_, lh_ = Image.open(LOGO).size
        LW = LOGO_H * lw_ / lh_
        lx, ly = rx0 + 2, Y0 + 2
        idef = doc.add_image_def(filename=os.path.basename(LOGO), size_in_pixel=(lw_, lh_))
        msp.add_image(idef, insert=(lx, ly), size_in_units=(LW, LOGO_H), rotation=0, dxfattribs={"layer": "SHEET"})
        logo_box = (lx, lx + LW, ly, ly + LOGO_H)
        tx = lx + LW + 3
    else:
        text(rx0 + 1.5, Y0 + fh, COMPANY, 3.0, "MLEFT"); tx = rx0 + 60
    for k, t in enumerate(["THIS DRAWING IS THE", "PROPERTY OF " + COMPANY.upper(), "NOT TO BE USED FOR ANY",
                           "PURPOSE OTHER THAN", "MANUFACTURE."]):
        text(tx, Y0 + 2 * fh - 3.5 - k * 3.2, t, 1.3)
    return logo_box


def choose_scale(W, H, avail_w=255, avail_h=125):
    for n in SCALES:
        if W / n <= avail_w and H / n <= avail_h:
            return n
    return SCALES[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dxf")
    ap.add_argument("--material", default="WEARPLATE 450")
    ap.add_argument("--thk", type=float, required=True)
    ap.add_argument("--job", default="001"); ap.add_argument("--unit", default="001")
    ap.add_argument("--letter", default="P"); ap.add_argument("--serial", type=int, default=1)
    ap.add_argument("--part-no"); ap.add_argument("--desc", default="PLATE")
    ap.add_argument("--product", default="BUCKET REPAIR"); ap.add_argument("--rev", default="A")
    ap.add_argument("--layers"); ap.add_argument("--part", type=int); ap.add_argument("--list", action="store_true")
    ap.add_argument("--out", default="out_parts"); ap.add_argument("--date", default=datetime.date.today().isoformat())
    a = ap.parse_args()

    segs, circles, skipped = read_geometry(a.dxf, set(a.layers.split(",")) if a.layers else None)
    parts, opens = find_parts(segs, circles)
    if skipped:
        print("ignored entities:", skipped)
    if opens:
        print(f"warning: {len(opens)} open chain(s) of lines/arcs were not closed and were ignored")
    if not parts:
        sys.exit("no closed outlines found in the DXF")
    for i, p in enumerate(parts, 1):
        analyse(p)
        print(f"part {i}: {fmt(p.W)} x {fmt(p.H)}  holes={len(p.holes)}  cut-outs={len(p.cuts)}  area={p.area:.0f} mm2")
    if a.list:
        return
    os.makedirs(a.out, exist_ok=True)
    sel = [(a.part, parts[a.part - 1])] if a.part else list(enumerate(parts, 1))
    for idx, p in sel:
        serial = a.serial + 2 * (idx - 1)
        partno = a.part_no or (f"{a.job}-{a.letter}{serial:03d}-{a.rev}" if a.job[:1].isalpha() else f"HE-{a.job}-{a.unit}-{a.letter}{serial:04d}-{a.rev}")
        N = choose_scale(p.W, p.H)
        kg = p.area * a.thk * DENSITY
        mass = f"{kg / 1000:.3f} tonnes" if kg >= 100 else f"{kg:.1f} kg"
        doc = ezdxf.new("R2010", setup=True)
        doc.units = ezdxf.units.MM
        for n, c in (("SHEET", 7), ("PART", 7), ("DIM", 7), ("CENTER", 7)):
            doc.layers.add(n, color=c)
        doc.dimstyles.new("HE", dxfattribs={"dimtxt": 2.5, "dimasz": 2.2, "dimexe": 1.5, "dimexo": 0.8,
                                            "dimgap": 0.8, "dimtad": 1, "dimtih": 0, "dimtoh": 0, "dimdec": 0})
        msp = doc.modelspace()
        fields = dict(product=a.product, desc=a.desc, file=f"{partno}.DXF", partno=partno, mass=mass, thk=a.thk,
                      material=a.material, scale=f"1:{N:g}", rev=a.rev, date=a.date, dim1=p.W, dim2=p.H, job=a.job if a.job[:1].isalpha() else "")
        logo_box = sheet(doc, msp, fields)
        OX = 235 - (p.W / N) / 2 + 20
        OY = 170 - (p.H / N) / 2
        sk = draw_part(doc, msp, p, N, OX, OY, a.thk)
        if sk:
            print(f"warning: {sk} dimension chain(s) skipped - too crowded at 1:{N:g}")
        base = os.path.join(a.out, partno)
        doc.saveas(base + ".dxf")
        fig = plt.figure(figsize=(16.54, 11.69))
        ax = fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(0, 420); ax.set_ylim(0, 297); ax.set_aspect("equal"); ax.axis("off")
        cfg = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.BLACK, text_policy=TextPolicy.OUTLINE)
        Frontend(RenderContext(doc), MatplotlibBackend(ax), config=cfg).draw_layout(msp, finalize=False)
        if logo_box:
            import matplotlib.image as mpimg, shutil
            ax.imshow(mpimg.imread(LOGO), extent=(logo_box[0], logo_box[1], logo_box[2], logo_box[3]), zorder=5)
            ax.set_xlim(0, 420); ax.set_ylim(0, 297); ax.set_aspect("equal")
            shutil.copy(LOGO, os.path.join(a.out, os.path.basename(LOGO)))
        fig.savefig(base + ".pdf"); fig.savefig(base + ".png", dpi=110)
        plt.close(fig)
        print("wrote", base + ".dxf/.pdf/.png", f"(scale 1:{N:g}, {mass})")


if __name__ == "__main__":
    main()
