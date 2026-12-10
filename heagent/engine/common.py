"""Shared drawing helpers (HE A3 sheet, dimensions, weld symbols, tables), extracted unchanged from the accepted
E-00821 / E-00833-1 / E-00822-1 generators. Module globals JOB / MATERIAL / OUT are set with configure()."""
import os, math, sys, datetime
import ezdxf
from ezdxf import bbox as ebbox
from ezdxf.math import Vec2
from ezdxf.enums import TextEntityAlignment as TA
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.image as mpimg
from ezdxf.addons.drawing import Frontend, RenderContext
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy, ColorPolicy, TextPolicy
from .template import sheet, fmt, LOGO

JOB = ""; MATERIAL = ""; OUT = "."; TODAY = datetime.date.today().isoformat()
def configure(job, material, out):
    global JOB, MATERIAL, OUT, TODAY
    JOB, MATERIAL, OUT = job, material, out
    TODAY = datetime.date.today().isoformat()
    os.makedirs(out, exist_ok=True)

# ------------------------------------------------------------- sheet helpers
def new_sheet(desc, partno, scale, no, of, mass="-", thk=0, dims=(0, 0)):
    doc = ezdxf.new("R2010", setup=True)
    doc.units = ezdxf.units.MM
    for n, c in (("SHEET", 7), ("PART", 7), ("DIM", 7), ("CENTER", 7), ("WELD", 7), ("MILL", 6), ("HIDDEN", 7)):
        doc.layers.add(n, color=c)
    doc.dimstyles.new("HE", dxfattribs={"dimtxt": 2.5, "dimasz": 2.2, "dimexe": 1.5, "dimexo": 0.8,
                                        "dimgap": 0.8, "dimtad": 1, "dimtih": 0, "dimtoh": 0, "dimdec": 0})
    msp = doc.modelspace()
    f = dict(product="BUCKET REPAIR", desc=desc, file=f"{partno}.DXF", partno=partno, mass=mass, thk=thk,
             material=MATERIAL, scale=scale, rev="A", date=TODAY, dim1=dims[0], dim2=dims[1], job=JOB)
    box = sheet(doc, msp, f)
    t = msp.add_text(f"SHEET {no} OF {of}", height=1.8, dxfattribs={"layer": "SHEET"}); t.set_placement((384, 271.5), align=TA.MIDDLE_LEFT)
    return doc, msp, box

class Sh:
    """model -> sheet transform for one group of views"""
    def __init__(self, msp, N, ox, oy, x0, y0):
        self.msp, self.N, self.ox, self.oy, self.x0, self.y0 = msp, N, ox, oy, x0, y0
    def P(self, x, y): return (self.ox + (x - self.x0) / self.N, self.oy + (y - self.y0) / self.N)
    def V(self, v): return self.P(v[0], v[1])

    def copy(self, es, layer="PART", lw=50):
        m = self.msp
        for e in es:
            t = e.dxftype(); at = {"layer": layer, "lineweight": lw}
            if t == "LINE":
                m.add_line(self.V(e.dxf.start), self.V(e.dxf.end), dxfattribs=at)
            elif t == "CIRCLE":
                c = self.V(e.dxf.center); m.add_circle(c, e.dxf.radius / self.N, dxfattribs=at)
                k = e.dxf.radius / self.N + 2
                m.add_line((c[0] - k, c[1]), (c[0] + k, c[1]), dxfattribs={"layer": "CENTER", "lineweight": 18})
                m.add_line((c[0], c[1] - k), (c[0], c[1] + k), dxfattribs={"layer": "CENTER", "lineweight": 18})
            elif t == "ARC":
                m.add_arc(self.V(e.dxf.center), e.dxf.radius / self.N, e.dxf.start_angle, e.dxf.end_angle, dxfattribs=at)
            elif t == "LWPOLYLINE":
                m.add_lwpolyline([self.V(p) for p in e.get_points("xy")], close=e.closed, dxfattribs=at)

    def lin(self, p1, p2, base, angle, value=None, tol=None, prefix="", layer="DIM"):
        """linear dimension; p1,p2,base in MODEL coordinates (base: the offset position). value override optional"""
        ov = {}
        if tol is not None:
            plus, minus = tol
            ov = {"dimtol": 1, "dimtp": plus, "dimtm": minus, "dimtdec": 1, "dimtfac": 0.7, "dimtzin": 0, "dimlfac": self.N}
            d = self.msp.add_linear_dim(base=self.V(base), p1=self.V(p1), p2=self.V(p2), angle=angle, dimstyle="HE",
                                        text=(prefix + "<>"), override=ov, dxfattribs={"layer": layer})
        else:
            v = value if value is not None else (abs(p2[0] - p1[0]) if angle == 0 else abs(p2[1] - p1[1]))
            d = self.msp.add_linear_dim(base=self.V(base), p1=self.V(p1), p2=self.V(p2), angle=angle,
                                        text=prefix + fmt(v), dimstyle="HE", dxfattribs={"layer": layer})
        d.render()

    def text(self, s, x, y, h=2.5, al=TA.LEFT, layer="DIM", color=None):
        t = self.msp.add_text(s, height=h, dxfattribs={"layer": layer}); t.set_placement(self.P(x, y), align=al)
        if color: t.dxf.color = color
        return t

    def note(self, tip, to, txt, h=2.5, layer="DIM", left=True):
        """leader with arrow; tip,to in model coords"""
        a, b = Vec2(self.V(tip)), Vec2(self.V(to))
        self.msp.add_line(tuple(a), tuple(b), dxfattribs={"layer": layer})
        arrow(self.msp, a, b, layer=layer)
        t = self.msp.add_text(txt, height=h, dxfattribs={"layer": layer})
        t.set_placement((b.x + (1.5 if left else -1.5), b.y - 0.8), align=TA.LEFT if left else TA.RIGHT)

def arrow(msp, tip, frm, size=2.2, layer="DIM"):
    d = Vec2(frm) - Vec2(tip); L = d.magnitude
    if L < 1e-6: return
    u = d / L; n = Vec2(-u.y, u.x)
    msp.add_solid([tuple(tip), tuple(tip + u * size + n * size * 0.17), tuple(tip + u * size - n * size * 0.17)], dxfattribs={"layer": layer})

# ---- VR weld symbol (sheet mm) ------------------------------------------------------------
def weld_symbol(msp, no, tip, ref_a, L=44, note=None, allaround=True):
    w = WELDS[no]; s = 3.4; th = 2.4
    y = ref_a[1]; left = ref_a[0] >= tip[0]            # leader joins the left end when the ref line extends to the right
    xl, xr = (ref_a[0], ref_a[0] + L) if left else (ref_a[0] - L, ref_a[0])
    at = {"layer": "WELD"}
    msp.add_line(tip, ref_a, dxfattribs=at); arrow(msp, Vec2(tip), Vec2(ref_a), size=3, layer="WELD")
    msp.add_line((xl, y), (xr, y), dxfattribs=at)
    xt = xl + 17
    for sg in (1, -1):
        msp.add_lwpolyline([(xt, y), (xt, y + sg * s), (xt + s, y)], close=True, dxfattribs=at)
        t = msp.add_text(f"{w['size']:.2f}", height=th, dxfattribs=at)
        t.set_placement((xt - 1, y + (0.8 if sg == 1 else -0.8 - th)), align=TA.RIGHT)
    if allaround: msp.add_circle(ref_a, 1.3, dxfattribs=at)
    tx = xr if left else xl; d = 1 if left else -1
    msp.add_line((tx, y), (tx + d * 2.4, y + 2.4), dxfattribs=at); msp.add_line((tx, y), (tx + d * 2.4, y - 2.4), dxfattribs=at)
    t = msp.add_text(f"{no}:PH_{w['ph']}", height=th, dxfattribs=at)
    t.set_placement((tx + d * 3.2, y - th / 2), align=TA.LEFT if left else TA.RIGHT)
    if note:
        t = msp.add_text(note, height=2.0, dxfattribs=at); t.set_placement((xl + 2, y + s + 3), align=TA.LEFT)

def grid_dims(S, box, circs, side_ok=True, label_dia=True, y_extra=0):
    """necessary dimensions of one face view: overall W / H, hole centres from the datum corner, hole diameters"""
    x0, y0, x1, y1 = box
    W, H = x1 - x0, y1 - y0
    sc = S.N
    off = lambda mm: mm * sc                         # sheet mm -> model units
    # bottom: hole centre chain from left edge, then overall
    xs = sorted({round(c.x, 1) for c, r in circs})
    if xs:
        pts = [x0] + xs
        for a, b in zip(pts[:-1], pts[1:]):
            if abs(b - a) >= 10 * sc:
                S.lin((a, y0), (b, y0), ((a + b) / 2, y0 - off(7)), 0)
    S.lin((x0, y0), (x1, y0), (x0, y0 - off(15 + y_extra)), 0)
    ys = sorted({round(c.y, 1) for c, r in circs})
    if ys:
        pts = [y0] + ys
        for a, b in zip(pts[:-1], pts[1:]):
            if abs(b - a) >= 8 * sc:
                S.lin((x0, a), (x0, b), (x0 - off(7), (a + b) / 2), 90)
    S.lin((x0, y0), (x0, y1), (x0 - off(15), y0), 90)
    if label_dia:
        ctr = Vec2((x0 + x1) / 2, (y0 + y1) / 2)
        for c, r in circs:
            u = (ctr - c).normalize(); ang = math.radians(45) * round(u.angle / math.radians(45)); u = Vec2.from_angle(ang)
            tip = c + u * r
            S.note(tuple(tip), tuple(tip + u * off(11)), f"%%c{fmt(2 * r)}", left=(u.x >= 0))

def hatch(msp, poly, gap, layer="MILL", color=6):
    P = [Vec2(p) for p in poly]
    xs = [p.x for p in P]; ys = [p.y for p in P]
    k0 = int(min(ys) - max(xs)) - 2; k1 = int(max(ys) - min(xs)) + 2
    cross = lambda a, b: a.x * b.y - a.y * b.x
    sign = 1 if cross(P[1] - P[0], P[2] - P[1]) >= 0 else -1
    k = k0
    while k < k1:
        a = Vec2(min(xs) - 1, min(xs) - 1 + k); b = Vec2(max(xs) + 1, max(xs) + 1 + k)
        t0, t1, d, ok = 0.0, 1.0, b - a, True
        for i in range(len(P)):
            e = P[(i + 1) % len(P)] - P[i]; n = Vec2(e.y, -e.x) * sign
            den, num = n.dot(d), n.dot(P[i] - a)
            if abs(den) < 1e-9:
                if num < 0: ok = False; break
            else:
                t = num / den
                if den > 0: t1 = min(t1, t)
                else: t0 = max(t0, t)
        if ok and t0 < t1:
            msp.add_line(tuple(a + d * t0), tuple(a + d * t1), dxfattribs={"layer": layer, "color": color, "lineweight": 18})
        k += gap

def render(doc, msp, box, base):
    # the DXF links he_logo.jpg by file name; when it is not in the current folder the renderer prints the file name as a
    # placeholder on top of the logo. The logo is overlaid below with imshow, so drop the IMAGE entity from the render copy.
    for _im in list(msp.query("IMAGE")): msp.delete_entity(_im)
    fig = plt.figure(figsize=(16.54, 11.69)); ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 420); ax.set_ylim(0, 297); ax.set_aspect("equal"); ax.axis("off")
    cfg = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.COLOR, text_policy=TextPolicy.OUTLINE)
    Frontend(RenderContext(doc), MatplotlibBackend(ax), config=cfg).draw_layout(msp, finalize=False)
    if box:
        ax.imshow(mpimg.imread(LOGO), extent=(box[0], box[1], box[2], box[3]), zorder=5)
        ax.set_xlim(0, 420); ax.set_ylim(0, 297); ax.set_aspect("equal")
    return fig


# ------------------------------------------------------------- drawing primitives (own copy with bulge support)
def copy_ents(S, es, layer="PART", lw=35):
    m = S.msp
    for e in es:
        t = e.dxftype(); at = {"layer": layer, "lineweight": lw}
        if t == "LINE": m.add_line(S.V(e.dxf.start), S.V(e.dxf.end), dxfattribs=at)
        elif t == "CIRCLE": m.add_circle(S.V(e.dxf.center), e.dxf.radius / S.N, dxfattribs=at)
        elif t == "ARC": m.add_arc(S.V(e.dxf.center), e.dxf.radius / S.N, e.dxf.start_angle, e.dxf.end_angle, dxfattribs=at)
        elif t == "LWPOLYLINE":
            pts = [(*S.P(p[0], p[1]), p[4]) for p in e.get_points("xyseb")]
            m.add_lwpolyline([(x, y, b) for x, y, b in pts], format="xyb", close=e.closed, dxfattribs=at)

def weld_sym(msp, tag, size, ph, tip, ref_a, L=46, note=None, allaround=True, ext=None):
    s = 3.4; th = 2.4; y = ref_a[1]; left = (ext == "R") if ext else (ref_a[0] >= tip[0])
    xl, xr = (ref_a[0], ref_a[0] + L) if left else (ref_a[0] - L, ref_a[0])
    at = {"layer": "WELD"}
    msp.add_line(tip, ref_a, dxfattribs=at); arrow(msp, Vec2(tip), Vec2(ref_a), size=3, layer="WELD")
    msp.add_line((xl, y), (xr, y), dxfattribs=at)
    xt = xl + 17
    for sg in (1, -1):
        msp.add_lwpolyline([(xt, y), (xt, y + sg * s), (xt + s, y)], close=True, dxfattribs=at)
        t = msp.add_text(f"{size:.2f}", height=th, dxfattribs=at); t.set_placement((xt - 1, y + (0.8 if sg == 1 else -0.8 - th)), align=TA.RIGHT)
    if allaround: msp.add_circle(ref_a, 1.3, dxfattribs=at)
    tx = xr if left else xl; d = 1 if left else -1
    msp.add_line((tx, y), (tx + d * 2.4, y + 2.4), dxfattribs=at); msp.add_line((tx, y), (tx + d * 2.4, y - 2.4), dxfattribs=at)
    t = msp.add_text(f"{tag}:PH_{ph}", height=th, dxfattribs=at); t.set_placement((tx + d * 3.2, y - th / 2), align=TA.LEFT if left else TA.RIGHT)
    if note:
        t = msp.add_text(note, height=2.0, dxfattribs=at); t.set_placement((xl + 2, y + s + 3), align=TA.LEFT)

def table(msp, x0, ytop, cols, rows, rh=5.2, hh=None, th=2.0, lw=25):
    hh = hh or rh
    n = len(rows); at = {"layer": "SHEET", "lineweight": lw}
    W = sum(c[1] for c in cols); H = hh + n * rh
    ys = [ytop, ytop - hh] + [ytop - hh - (i + 1) * rh for i in range(n)]
    for y in ys: msp.add_line((x0, y), (x0 + W, y), dxfattribs=at)
    x = x0
    for nm, wd in cols + [("", 0)]:
        msp.add_line((x, ytop), (x, ytop - H), dxfattribs=at); x += wd
    x = x0
    for nm, wd in cols:
        t = msp.add_text(nm, height=1.7, dxfattribs={"layer": "SHEET"}); t.set_placement((x + 1, ytop - hh + 1.6)); x += wd
    for r, row in enumerate(rows):
        x = x0
        for (nm, wd), v in zip(cols, row):
            t = msp.add_text(str(v), height=th, dxfattribs={"layer": "SHEET"}); t.set_placement((x + 1, ys[r + 2] + 1.6)); x += wd
    return ytop - H

def num(S, p, n, h):
    cx, cy = centroid(p)
    t = S.msp.add_text(str(n), height=h, dxfattribs={"layer": "DIM"}); t.set_placement(S.P(cx, cy), align=TA.MIDDLE_CENTER)

def notes_block(msp, x, y, lines, h=1.8, gap=3.6):
    for i, s in enumerate(lines):
        t = msp.add_text(s, height=2.2 if i == 0 else h, dxfattribs={"layer": "SHEET"}); t.set_placement((x, y - i * gap))

def finish(doc, msp, box, name):
    doc.saveas(os.path.join(OUT, name + ".dxf")); return render(doc, msp, box, None)

def wtable_rows(welds, asm):
    return [(str(n), "Fillet", w["wps"], f"{asm}-{n:03d}", f"{w['ph']} C", f"{w['ip']} C MAX") for n, w in welds.items()]
WCOLS = [("WELD NO.", 16), ("WELD TYPE", 18), ("W.P.S.", 26), ("WELD ID", 28), ("PREHEAT", 18), ("INTERPASS", 22)]
PCOLS = [("ITEM", 11), ("DESCRIPTION", 52), ("PART NUMBER", 50), ("MATERIAL", 25), ("THK", 11), ("SIZE (mm)", 30), ("QTY", 10)]
PCOLS3 = [("ITEM", 10), ("DESCRIPTION", 66), ("PART NUMBER", 44), ("MATERIAL", 24), ("THK", 9), ("SIZE (mm)", 28), ("QTY", 10)]
PCOLS2 = [("ITEM", 12), ("DESCRIPTION", 78), ("PART NUMBER", 52), ("MATERIAL", 28), ("THK", 12), ("SIZE (mm)", 34), ("QTY", 12)]

PART_COUNTER = [0]
def next_pn():
    PART_COUNTER[0] += 1; return f"{JOB}-P{PART_COUNTER[0]:03d}-A"

def dims_group(S, b, extra=0):
    x0, y0, x1, y1 = b; sc = S.N
    S.lin((x0, y0), (x1, y0), (x0, y0 - (10 + extra) * sc), 0)
    S.lin((x0, y0), (x0, y1), (x0 - 10 * sc, y0), 90)

