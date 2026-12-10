"""Read a marked-up HE DXF: pieces, notes, source dimensions, weld leaders (red lines), centreline, symmetry."""
import re, math, collections
import ezdxf
from .geom import ebb, components, bulge_radius
from . import labelled

JOB_RE = re.compile(r"E-\d{5}(?:-\d+)?", re.I)
STD_SCALES = [5, 8, 10, 12, 13, 15, 16, 18, 20, 25, 30, 40, 50, 60, 75, 100]


def _text(e):
    if e.dxftype() == "TEXT":
        return e.dxf.text
    try:
        return e.plain_text()
    except Exception:
        return e.text


def _round(v, n=1):
    return round(float(v), n)


class Analysis:
    def __init__(self, path):
        self.path = str(path)
        self.doc = ezdxf.readfile(self.path)
        self.msp = self.doc.modelspace()
        self.warnings = []
        self._read_texts()
        self._read_dims()
        self._read_geometry()
        self._read_leaders()

    # ------------------------------------------------------------------------- texts and dimensions
    def _read_texts(self):
        self.texts = []
        for e in self.msp:
            if e.dxftype() in ("TEXT", "MTEXT"):
                t = _text(e).strip()
                if t:
                    p = e.dxf.insert
                    self.texts.append(dict(text=t, color=e.dxf.get("color", 256), x=_round(p.x), y=_round(p.y)))
        self.job_numbers = sorted({m.group(0).upper() for t in self.texts for m in JOB_RE.finditer(t["text"])})

    def _read_dims(self):
        self.dims = []
        for e in self.msp.query("DIMENSION"):
            dt = e.dxf.dimtype & 7
            if dt not in (0, 1):
                self.warnings.append(f"dimension type {dt} skipped (only linear/aligned are reproduced)")
                continue
            p1, p2, base = e.dxf.defpoint2, e.dxf.defpoint3, e.dxf.defpoint
            ang = e.dxf.get("angle", 0.0) if dt == 0 else math.degrees(math.atan2(p2.y - p1.y, p2.x - p1.x))
            ang = round(ang % 180, 3)
            if abs(ang - 180) < 1e-3:
                ang = 0.0
            ux, uy = math.cos(math.radians(ang)), math.sin(math.radians(ang))
            meas = abs((p2.x - p1.x) * ux + (p2.y - p1.y) * uy)
            txt = e.dxf.get("text", "") or ""
            self.dims.append(dict(p1=[_round(p1.x), _round(p1.y)], p2=[_round(p2.x), _round(p2.y)], base=[_round(base.x), _round(base.y)],
                                  angle=ang, measure=_round(meas, 2), text=txt if txt not in ("", "<>") else ""))

    # ------------------------------------------------------------------------- pieces
    def _is_piece_geometry(self, e):
        if e.dxf.get("color", 256) == 1:
            return False                                                   # red = weld marks / leaders
        if e.dxftype() == "LINE":
            dx, dy = abs(e.dxf.end.x - e.dxf.start.x), abs(e.dxf.end.y - e.dxf.start.y)
            if dx > 1 and dy > 1:
                return False                                               # leader of a note
        return True

    def _read_geometry(self):
        ents = [e for e in self.msp if e.dxftype() in ("LINE", "ARC", "CIRCLE", "LWPOLYLINE")]
        self.red = [e for e in ents if e.dxf.get("color", 256) == 1]
        geo = [e for e in ents if self._is_piece_geometry(e)]
        self.centre_x = None
        pieces = []
        job_pts = [(t["x"], t["y"]) for t in self.texts if JOB_RE.search(t["text"])]
        for es in components(geo):
            b = ebb(es); w, h = b[2] - b[0], b[3] - b[1]
            if min(w, h) < 1:                                               # a lone line: centreline or construction line
                if len(es) == 1 and es[0].dxftype() == "LINE" and w < 1 and h > 800 and self.centre_x is None:
                    self.centre_x = _round((b[0] + b[2]) / 2)
                continue
            if any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for x, y in job_pts) and len(es) == 1:
                continue                                                    # frame drawn around the job number text
            if min(w, h) < 5:
                continue
            fill = labelled.filled(es)
            area = fill[0].area if fill else w * h
            radius, arcs = None, False
            for e in es:
                if e.dxftype() == "LWPOLYLINE":
                    pts = e.get_points("xyseb")
                    for i, p in enumerate(pts):
                        if p[4]:
                            arcs = True
                            q = pts[(i + 1) % len(pts)]
                            radius = radius or bulge_radius(p, q, p[4])
                elif e.dxftype() in ("ARC", "CIRCLE"):
                    arcs = True
                    radius = radius or e.dxf.radius
            L, W = max(w, h), min(w, h)
            key = f"{round(L)}x{round(W)}" + (f"R{round(radius)}" if (arcs and radius) else "")
            pieces.append(dict(ents=es, bb=b, w=w, h=h, L=L, W=W, area=area, fill=area / (w * h), key=key, arcs=arcs, radius=radius, slots=[]))
        # pieces with the same bbox but a clearly different area are different shapes
        by = collections.defaultdict(list)
        for p in pieces:
            by[p["key"]].append(p)
        for k, ps in by.items():
            areas = sorted(round(p["area"] / 100) for p in ps)
            if areas[-1] - areas[0] > 2:
                self.warnings.append(f"pieces of size {k} have different areas: they may be different shapes; the layout engine groups by size and area only")
                for p in ps:
                    p["key"] = f"{k}~{round(p['area'] / 1000)}"
        self.pieces = pieces
        self.groups = []
        by = collections.OrderedDict()
        for p in sorted(pieces, key=lambda p: (-p["L"], -p["W"], p["key"])):
            by.setdefault(p["key"], []).append(p)
        for k, ps in by.items():
            ps.sort(key=lambda p: (-round(p["bb"][3]), p["bb"][0]))
            self.groups.append(dict(key=k, count=len(ps), L=_round(ps[0]["L"], 1), W=_round(ps[0]["W"], 1), rounded=bool(ps[0]["arcs"]),
                                    radius=_round(ps[0]["radius"], 1) if ps[0]["radius"] else None, fill=_round(ps[0]["fill"], 3)))
        irregular = [g["key"] for g in self.groups if g["fill"] < 0.97 and not g["rounded"]]
        if irregular:
            self.warnings.append(f"non-rectangular pieces ({', '.join(irregular)}): mirrored hands are NOT detected by the layout engine")
        self.bbox = ebb([e for p in pieces for e in p["ents"]]) if pieces else None
        self._symmetry()

    def _symmetry(self):
        self.symmetric = False
        if not self.pieces:
            return
        cx = self.centre_x if self.centre_x is not None else (self.bbox[0] + self.bbox[2]) / 2
        boxes = {(p["key"], round(p["bb"][0]), round(p["bb"][1]), round(p["bb"][2]), round(p["bb"][3])) for p in self.pieces}
        hit = 0
        for p in self.pieces:
            m = (p["key"], round(2 * cx - p["bb"][2]), round(p["bb"][1]), round(2 * cx - p["bb"][0]), round(p["bb"][3]))
            if any(abs(m[1] - b[1]) <= 2 and abs(m[2] - b[2]) <= 2 and abs(m[3] - b[3]) <= 2 and abs(m[4] - b[4]) <= 2 and m[0] == b[0] for b in boxes):
                hit += 1
        self.symmetric = hit >= 0.9 * len(self.pieces)
        self.sym_x = _round(cx)

    # ------------------------------------------------------------------------- weld leaders (red lines)
    def _read_leaders(self):
        lines = [e for e in self.red if e.dxftype() == "LINE"]
        cnt = collections.Counter()
        for e in lines:
            for p in (e.dxf.start, e.dxf.end):
                cnt[(round(p.x / 2), round(p.y / 2))] += 1
        groups = collections.OrderedDict()
        for e in lines:
            a, b = (e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)
            ka, kb = (round(a[0] / 2), round(a[1] / 2)), (round(b[0] / 2), round(b[1] / 2))
            origin, tip, ko = (a, b, ka) if cnt[ka] >= cnt[kb] else (b, a, kb)
            groups.setdefault(ko, dict(origin=origin, tips=[])) ["tips"].append(tip)
        used = set()
        self.leaders = []
        for g in groups.values():
            note, best = None, 1e9
            for i, t in enumerate(self.texts):
                if i in used or JOB_RE.search(t["text"]) or t["color"] == 1:
                    continue
                d = math.hypot(t["x"] - g["origin"][0], t["y"] - g["origin"][1])
                if d < best and d < 2000:
                    best, note, bi = d, t["text"], i
            if note is not None:
                used.add(bi)
            self.leaders.append(dict(origin=[_round(g["origin"][0]), _round(g["origin"][1])],
                                     tips=[[_round(x), _round(y)] for x, y in g["tips"]], note=note))

    # ------------------------------------------------------------------------- output
    def to_json(self):
        return dict(
            file=self.path.split("/")[-1].split("\\")[-1],
            extents=[_round(v) for v in self.bbox] if self.bbox else None,
            texts=self.texts, job_numbers=self.job_numbers, dims=self.dims, leaders=self.leaders,
            centreline_x=self.centre_x, symmetric=self.symmetric, symmetry_axis_x=getattr(self, "sym_x", None),
            pieces_total=len(self.pieces), groups=self.groups, warnings=self.warnings)

    def preview(self, png_path, width_in=12):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from ezdxf.addons.drawing import Frontend, RenderContext
        from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
        from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy, ColorPolicy, TextPolicy
        from ezdxf import bbox as eb
        ex = eb.extents(self.msp)
        w, h = ex.extmax.x - ex.extmin.x, ex.extmax.y - ex.extmin.y
        fig = plt.figure(figsize=(width_in, max(3, width_in * h / max(w, 1))))
        ax = fig.add_axes([0, 0, 1, 1])
        cfg = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.COLOR, text_policy=TextPolicy.OUTLINE)
        Frontend(RenderContext(self.doc), MatplotlibBackend(ax), config=cfg).draw_layout(self.msp)
        ax.set_aspect("equal")
        fig.savefig(png_path, dpi=90)
        plt.close(fig)


def analyze(path):
    return Analysis(path).to_json()


def pick_scale(w, h, max_w, max_h):
    for n in STD_SCALES:
        if w / n <= max_w and h / n <= max_h:
            return n
    return STD_SCALES[-1]
