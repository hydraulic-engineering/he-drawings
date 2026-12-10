"""Small geometry helpers: extents, endpoint connectivity (pieces), bulge radius."""
import math, collections
from ezdxf import bbox as ebbox


def ebb(es):
    b = ebbox.extents(es)
    return (b.extmin.x, b.extmin.y, b.extmax.x, b.extmax.y)


def ends(e):
    t = e.dxftype()
    if t == "LINE":
        return [(e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)]
    if t == "ARC":
        c, r = e.dxf.center, e.dxf.radius
        return [(c.x + r * math.cos(math.radians(a)), c.y + r * math.sin(math.radians(a))) for a in (e.dxf.start_angle, e.dxf.end_angle)]
    if t == "LWPOLYLINE":
        p = [(x, y) for x, y, *_ in e.get_points()]
        return [p[0], p[0]] if e.closed else [p[0], p[-1]]
    return [(e.dxf.center.x, e.dxf.center.y)] * 2


def components(es, tol=0.6):
    """group entities whose end points meet (within tol mm) -> pieces"""
    par = list(range(len(es)))

    def f(i):
        while par[i] != i:
            par[i] = par[par[i]]; i = par[i]
        return i
    pts = collections.defaultdict(list)
    for i, e in enumerate(es):
        for p in ends(e):
            pts[(round(p[0] / tol), round(p[1] / tol))].append(i)
    for k, v in pts.items():
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in pts.get((k[0] + dx, k[1] + dy), []):
                    for i in v:
                        par[f(i)] = f(j)
    g = collections.defaultdict(list)
    for i, e in enumerate(es):
        g[f(i)].append(e)
    return list(g.values())


def bulge_radius(p, q, bulge):
    """radius of the arc segment p->q with the given bulge (0 -> None)"""
    if not bulge:
        return None
    chord = math.hypot(q[0] - p[0], q[1] - p[1])
    theta = 4 * math.atan(abs(bulge))
    return chord / (2 * math.sin(theta / 2)) if theta else None
