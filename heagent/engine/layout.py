"""Layout engine: a marked-up DXF of liner pieces + a JOB SPEC  ->  A3 drawing set (assembly sheet, parts/detail sheet),
weld table with WPS preheat, and the labelled DXF.  Generalised from the accepted E-00822-1 generator."""
import os, re, json, math, shutil, copy
from matplotlib.backends.backend_pdf import PdfPages
from ezdxf.enums import TextEntityAlignment as TA
from ezdxf.math import Vec2
from . import common as C
from . import labelled
from .analyze import Analysis, pick_scale
from .knowledge import select_wps, wps_data
from .template import fmt, LOGO

MATERIAL_WPS = {"HARDOX 450": ["VRWPS-046"], "WP450": ["VRWPS-046"], "HARDOX 500": ["VRWPS-049"], "WP500": ["VRWPS-049"],
                "STRENX 700": ["VRWPS-111"], "A514": ["VRWPS-111"], "CAST": ["VRWPS-084"]}
SCALES_DETAIL = [4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50]
TOP_REFS = [(62, 242), (200, 242)]          # reference-line anchors for typical welds (top band)
BOTTOM_REFS = [(30, 64), (300, 64)]         # for welds with leaders (bottom band)


# ===================================================================================== spec helpers
def default_spec(an, job, material="HARDOX 450", thk=25.0, notes=""):
    """Rules-only draft of the job spec from the DXF notes (what the agent proposes, without Claude)."""
    txt = " ".join(t["text"] for t in an["texts"]) + " " + notes
    m = re.search(r"weld\s*size\s*(?:of\s*)?(\d+(?:\.\d+)?)\s*mm", txt, re.I)
    size = float(m.group(1)) if m else None
    m = re.search(r"(\d+(?:\.\d+)?)\s*mm\s*(hardox|strenx)", txt, re.I)
    if m:
        thk = float(m.group(1))
    fam = MATERIAL_WPS.get(material.upper(), ["VRWPS-046"])
    parts = []
    for g in an["groups"]:
        nm = f"PART {int(g['L'])} x {int(g['W'])}" + (f" (R{int(g['radius'])} CORNERS)" if g["rounded"] and g["radius"] else "")
        parts.append(dict(key=g["key"], name=nm))
    welds = []
    if size:
        welds.append(dict(id=1, type="fillet", size=size, thk_a=thk, thk_b=thk, wps_families=fam, scope="typical",
                          label="FILLET ALL AROUND (TYP) - ALL PARTS"))
    for i, lg in enumerate(an["leaders"]):
        note = (lg["note"] or "").lower()
        wtype = "plug" if "plug" in note else "fillet"
        welds.append(dict(id=len(welds) + 1, type=wtype, size=20.0 if wtype == "plug" else (size or 0), thk_a=thk, thk_b=thk, wps_families=fam,
                          leader_group=i, label=(lg["note"] or "WELD").upper()))
    return dict(job=job, assembly="A001", title="LINERS ASSEMBLY", product="BUCKET REPAIR", material=material.upper(), thk=thk,
                parts=parts, welds=welds, extra_dims=[], mirror_dims=True, overall_dims=False, notes=[],
                open_items=["Weld sizes, part names and plug weld size come from a rules-only draft: confirm them."], approved=False)


def validate_spec(spec, an):
    """-> list of (level, text): level error|warn"""
    out = []
    keys = {g["key"] for g in an["groups"]}
    if not re.match(r"^E-\d{5}(-\d+)?$", spec.get("job", ""), re.I):
        out.append(("warn", f"job number '{spec.get('job')}' does not look like E-00000 or E-00000-1"))
    dj = an.get("job_numbers") or []
    if dj and spec.get("job", "").upper() not in dj:
        out.append(("warn", f"job number {spec.get('job')} differs from the one written in the DXF ({', '.join(dj)})"))
    sk = [p["key"] for p in spec.get("parts", [])]
    for k in sk:
        if k not in keys:
            out.append(("error", f"spec part key {k} is not in the DXF (DXF keys: {sorted(keys)})"))
    for k in sorted(keys - set(sk)):
        out.append(("warn", f"DXF piece type {k} has no entry in spec.parts: it will be added as a generic PART"))
    if int(spec.get("pn_start") or 0) < 0:
        out.append(("error", "first part number cannot be negative"))
    if not spec.get("welds"):
        out.append(("error", "no welds in the spec"))
    for w in spec.get("welds", []):
        for f in ("id", "type", "size", "thk_a"):
            if w.get(f) in (None, ""):
                out.append(("error", f"weld {w.get('id')}: missing {f}"))
        if w.get("type") not in ("fillet", "plug"):
            out.append(("error", f"weld {w.get('id')}: type must be fillet or plug (others are not supported by the layout engine)"))
        try:
            select_wps(w.get("wps_families") or ["VRWPS-046"], float(w["thk_a"]), float(w.get("thk_b") or w["thk_a"]))
        except Exception as ex:
            out.append(("error", f"weld {w.get('id')}: {ex}"))
        lg = w.get("leader_group")
        if lg is not None and not (0 <= lg < len(an["leaders"])):
            out.append(("error", f"weld {w.get('id')}: leader_group {lg} does not exist in the DXF ({len(an['leaders'])} found)"))
    if sum(1 for w in spec.get("welds", []) if w.get("leader_group") is None) > len(TOP_REFS):
        out.append(("error", "too many typical welds for the sheet layout (max 2)"))
    if sum(1 for w in spec.get("welds", []) if w.get("leader_group") is not None) > len(BOTTOM_REFS):
        out.append(("error", "too many leader welds for the sheet layout (max 2)"))
    return out


# ===================================================================================== geometry helpers
def _top_first(ps):
    return sorted(ps, key=lambda p: (-round(p["bb"][3]), p["bb"][0]))[0]


def _dist_to_bb(pt, b):
    dx = max(b[0] - pt[0], 0, pt[0] - b[2]); dy = max(b[1] - pt[1], 0, pt[1] - b[3])
    return math.hypot(dx, dy)


def snap_to_gap(tip, pieces, reach=25.0):
    """a leader tip lands on or near a narrow gap between two pieces: move it to the middle of that gap"""
    near = sorted((p for p in pieces if _dist_to_bb(tip, p["bb"]) <= reach), key=lambda p: _dist_to_bb(tip, p["bb"]))
    if len(near) < 2:
        return tip
    a, b = near[0], near[1]
    if abs(a["bb"][1] - b["bb"][3]) < reach or abs(b["bb"][1] - a["bb"][3]) < reach:       # stacked vertically
        lo, hi = (a, b) if a["bb"][3] <= b["bb"][1] + reach and a["bb"][3] < b["bb"][3] else (b, a)
        x0, x1 = max(a["bb"][0], b["bb"][0]), min(a["bb"][2], b["bb"][2])
        if x1 > x0:
            return ((x0 + x1) / 2, (lo["bb"][3] + hi["bb"][1]) / 2)
    if abs(a["bb"][0] - b["bb"][2]) < reach or abs(b["bb"][0] - a["bb"][2]) < reach:       # side by side
        l, r = (a, b) if a["bb"][2] <= b["bb"][0] + reach and a["bb"][2] < b["bb"][2] else (b, a)
        y0, y1 = max(a["bb"][1], b["bb"][1]), min(a["bb"][3], b["bb"][3])
        if y1 > y0:
            return ((l["bb"][2] + r["bb"][0]) / 2, (y0 + y1) / 2)
    return tip


def _val(v):
    return round(v) if abs(v - round(v)) < 0.3 else round(v, 1)


def weld_plug(msp, tag, size, ph, tip, ref_a, L=46, note=None, ext=None, extra_tips=(), note_below=False):
    """plug weld symbol: reference line, rectangle on the arrow side, size at the left, tail tag n:PH_xx"""
    s = 3.4; th = 2.4; y = ref_a[1]; left = (ext == "R") if ext else (ref_a[0] >= tip[0])
    xl, xr = (ref_a[0], ref_a[0] + L) if left else (ref_a[0] - L, ref_a[0])
    at = {"layer": "WELD"}
    for tp in (tip,) + tuple(extra_tips):
        msp.add_line(tp, ref_a, dxfattribs=at); C.arrow(msp, Vec2(tp), Vec2(ref_a), size=2.4, layer="WELD")
    msp.add_line((xl, y), (xr, y), dxfattribs=at)
    xt = xl + 17
    msp.add_lwpolyline([(xt, y), (xt, y - s), (xt + s * 1.3, y - s), (xt + s * 1.3, y)], close=False, dxfattribs=at)
    t = msp.add_text(f"{size:.2f}", height=th, dxfattribs=at); t.set_placement((xt - 1, y - 0.8 - th), align=TA.RIGHT)
    tx = xr if left else xl; d = 1 if left else -1
    msp.add_line((tx, y), (tx + d * 2.4, y + 2.4), dxfattribs=at); msp.add_line((tx, y), (tx + d * 2.4, y - 2.4), dxfattribs=at)
    t = msp.add_text(f"{tag}:PH_{ph}", height=th, dxfattribs=at); t.set_placement((tx + d * 3.2, y - th / 2), align=TA.LEFT if left else TA.RIGHT)
    if note:
        t = msp.add_text(note, height=2.0, dxfattribs=at)
        t.set_placement((xl + 2, (y - s - th - 4.5) if note_below else (y + s + 3)), align=TA.LEFT)


def fillet_multi(msp, tag, size, ph, tips, ref_a, note, ext="R"):
    C.weld_sym(msp, tag, size, ph, tips[0], ref_a, note=note, ext=ext)
    for tp in tips[1:]:
        msp.add_line(tp, ref_a, dxfattribs={"layer": "WELD"}); C.arrow(msp, Vec2(tp), Vec2(ref_a), size=3, layer="WELD")


# ===================================================================================== the build
def build(dxf_path, spec, out_dir, log=print):
    spec = copy.deepcopy(spec)
    an = Analysis(dxf_path); aj = an.to_json()
    issues = validate_spec(spec, aj)
    errs = [t for l, t in issues if l == "error"]
    if errs:
        raise ValueError("spec not valid: " + "; ".join(errs))
    job, asm = spec["job"], spec.get("assembly", "A001")
    mat, thk = spec["material"], spec["thk"]
    thk_s = f"{fmt(float(thk))} mm"
    os.makedirs(out_dir, exist_ok=True)
    C.configure(job, mat, out_dir)
    C.PART_COUNTER[0] = int(spec.get("pn_start") or 0)          # continue numbering after earlier assemblies of the job

    # ---- parts, in the order of spec.parts (= item numbers)
    by_key = {}
    for p in an.pieces:
        by_key.setdefault(p["key"], []).append(p)
    order = [p["key"] for p in spec["parts"] if p["key"] in by_key] + [k for k in by_key if k not in {p["key"] for p in spec["parts"]}]
    names = {p["key"]: p for p in spec["parts"]}
    groups = []
    for i, k in enumerate(order, 1):
        ms = sorted(by_key[k], key=lambda p: (p["bb"][0], -p["bb"][3]))
        g0 = next(g for g in aj["groups"] if g["key"] == k)
        nm = names.get(k, {}).get("name") or f"PART {int(g0['L'])} x {int(g0['W'])}"
        gthk = names.get(k, {}).get("thk", thk)
        groups.append(dict(item=i, pn=C.next_pn(), desc=nm, mirror=names.get(k, {}).get("mirror"), thk=gthk, mat=names.get(k, {}).get("material", mat),
                           size=f"{fmt(g0['L'])} x {fmt(g0['W'])}", members=ms, key=k, g=g0))
        for m in ms:
            m["item"] = i
    n_pieces = len(an.pieces)
    allb = an.bbox

    # ---- welds
    welds = []
    for w in spec["welds"]:
        sel = select_wps(w.get("wps_families") or MATERIAL_WPS.get(mat.upper(), ["VRWPS-046"]), float(w["thk_a"]), float(w.get("thk_b") or w["thk_a"]))
        welds.append(dict(w, **sel))

    def wrows():
        return [(str(w["id"]), "Plug" if w["type"] == "plug" else "Fillet", w["wps"], f"{asm}-{w['id']:03d}", f"{w['ph']} C", f"{w['ip']} C MAX") for w in welds]

    # ================================================================ SHEET 1
    W, H = allb[2] - allb[0], allb[3] - allb[1]
    N1 = pick_scale(W, H, 335, 135)
    doc1, m1, box1 = C.new_sheet(spec.get("title", "LINERS ASSEMBLY"), f"{job}-{asm}-A", f"1:{N1}", 1, 2, thk=thk_s, dims=(W, H))
    ox, oy = 210 - W / N1 / 2, max(90, 152 - H / N1 / 2)
    S = C.Sh(m1, N1, ox, oy, allb[0], allb[1])
    for p in an.pieces:
        C.copy_ents(S, p["ents"])
    for p in an.pieces:
        S.text(str(p["item"]), (p["bb"][0] + p["bb"][2]) / 2, (p["bb"][1] + p["bb"][3]) / 2, h=1.8, al=TA.MIDDLE_CENTER)
    cx0 = an.centre_x
    if cx0 is not None:
        m1.add_line(S.P(cx0, allb[1] - 60), S.P(cx0, allb[3] + 90), dxfattribs={"layer": "CENTER", "linetype": "CENTER", "lineweight": 18})
        S.text("CENTRELINE", cx0 + 40, allb[3] + 100, h=2.2)

    n_src, n_mirror = 0, 0
    for d in aj["dims"]:
        S.lin(d["p1"], d["p2"], d["base"], d["angle"], value=_val(d["measure"])); n_src += 1
    sym_x = aj["symmetry_axis_x"] if aj["symmetric"] else None
    if spec.get("mirror_dims", True) and sym_x is not None:
        existing = [(round(d["p1"][0]), round(d["p2"][0]), round(d["p1"][1]), round(d["p2"][1])) for d in aj["dims"]]
        for d in aj["dims"]:
            if d["angle"] == 0 and (abs(d["p1"][0] - sym_x) < 1.5 or abs(d["p2"][0] - sym_x) < 1.5):
                mx = lambda p: [2 * sym_x - p[0], p[1]]
                p1, p2, bs = mx(d["p1"]), mx(d["p2"]), mx(d["base"])
                key = tuple(sorted((round(p1[0]), round(p2[0])))) + (round(p1[1]), round(p2[1]))
                if not any(tuple(sorted((e[0], e[1]))) == key[:2] for e in existing if True):
                    S.lin(p1, p2, bs, 0, value=_val(d["measure"])); n_mirror += 1
    for d in spec.get("extra_dims", []):
        S.lin(d["p1"], d["p2"], d["base"], d.get("angle", 0), value=d.get("value"))
    if spec.get("overall_dims"):
        S.lin((allb[0], allb[1]), (allb[0], allb[3]), (allb[0] - 12 * N1, allb[1]), 90)
        S.lin((allb[0], allb[3]), (allb[2], allb[3]), (allb[0], allb[3] + 16 * N1), 0)

    # ---- weld symbols
    top_i = bot_i = 0
    leader_tips = {}
    for w in welds:
        if w.get("leader_group") is None:
            keys = w.get("tip_keys") or order[:3]
            tips = [S.P(*[(q["bb"][0] + q["bb"][2]) / 2, q["bb"][3]]) for q in (_top_first(by_key[k]) for k in keys if k in by_key)]
            ref = TOP_REFS[top_i]; top_i += 1
            if w["type"] == "plug":
                weld_plug(m1, w["id"], w["size"], w["ph"], tips[0], ref, note=w.get("label"), ext="R", extra_tips=tips[1:])
            else:
                fillet_multi(m1, w["id"], w["size"], w["ph"], tips, ref, note=w.get("label"))
        else:
            raw = an.leaders[w["leader_group"]]["tips"]
            mtips = [snap_to_gap(t, an.pieces) if w["type"] == "plug" else tuple(t) for t in raw]
            leader_tips[w["id"]] = mtips
            tips = [S.P(*t) for t in mtips]
            ref = BOTTOM_REFS[bot_i]; bot_i += 1
            lab = (w.get("label") or "") + (f" ({len(tips)} PLCS)" if w["type"] == "plug" else "")
            if w["type"] == "plug":
                weld_plug(m1, w["id"], w["size"], w["ph"], tips[0], ref, note=lab, ext="R", extra_tips=tips[1:], note_below=True)
            else:
                fillet_multi(m1, w["id"], w["size"], w["ph"], tips, ref, note=lab)
    C.table(m1, 12, 268, C.WCOLS, wrows())
    notes = ["WELD NOTES",
             f"1. MATERIAL: {mat}, ALL PLATES {fmt(float(thk))} mm UNLESS STATED. WPS {', '.join(sorted({c for w in welds for c in w['candidates']}))} - PROVISIONAL, CONFIRM WPS.",
             "2. PREHEAT = WPS ROW OF THE THICKER PLATE OF THE JOINT (SEE WELD TABLE).",
             "3. MEASURE PREHEAT 75 mm FROM WELD. ADD 25 C IF HUMID OR AMBIENT BELOW 5 C.",
             "4. MULTI-PASS STRINGER BEADS. BACKSTEP WELD 25 mm. CLEAN INTERPASS."]
    for w in welds:
        if w["type"] == "plug":
            n_pl = len(leader_tips.get(w["id"], [])) or 1
            notes.append(f"{len(notes)}. W{w['id']}: FULL PLUG WELD {fmt(float(w['size']))} mm, {n_pl} PLCS" + (f" - {w['note_extra'].upper()}" if w.get("note_extra") else "") + ".")
        else:
            a, b = fmt(float(w["thk_a"])), fmt(float(w.get("thk_b") or w["thk_a"]))
            notes.append(f"{len(notes)}. W{w['id']}: {fmt(float(w['size']))} mm FILLET ALL AROUND, {a} / {b} mm {mat}" + (" (TYP)" if w.get("leader_group") is None else "") + ".")
    for t in spec.get("notes", []):
        notes.append(f"{len(notes)}. {t.upper()}")
    C.notes_block(m1, 150, 268, notes, h=1.7, gap=3.2)
    fig1 = C.finish(doc1, m1, box1, f"{job}-{asm}-A")

    # ================================================================ SHEET 2
    n = len(groups)
    plug_w = next((w for w in welds if w["type"] == "plug" and w["id"] in leader_tips), None)
    col = None
    if plug_w:
        tx = leader_tips[plug_w["id"]][0][0]
        cands = sorted([p for p in an.pieces if p["bb"][0] <= tx <= p["bb"][2]], key=lambda p: p["bb"][1])
        if len(cands) >= 2:
            col = cands
    rows = [(g["item"], g["desc"], g["pn"], g["mat"], fmt(float(g["thk"])), g["size"], len(g["members"])) for g in groups]
    N2 = N3 = None
    doc2, m2, box2 = None, None, None
    tmp_scale = "-"
    doc2, m2, box2 = C.new_sheet(f"{spec.get('title', 'LINERS ASSEMBLY')} - PARTS LIST AND DETAILS", f"{job}-{asm}-A", "-", 2, 2, thk=thk_s, dims=(0, 0))
    if n <= 22:
        C.table(m2, 12, 262, C.PCOLS2, rows, rh=6.0, th=2.0); tb = 262 - 6.0 * (n + 1)
    else:
        half = (n + 1) // 2
        C.table(m2, 12, 262, C.PCOLS3, rows[:half], rh=5.2, th=1.9); C.table(m2, 212, 262, C.PCOLS3, rows[half:], rh=5.2, th=1.9)
        tb = 262 - 5.2 * (half + 1)
    t = m2.add_text(f"TOTAL: {n} DIFFERENT PARTS, {n_pieces} PIECES. MATERIAL {mat}.", height=2.2, dxfattribs={"layer": "SHEET"}); t.set_placement((12, 269))
    detail_note = None
    x_right = 268 if col else 405
    if n <= 8:
        pack = None
        for N in SCALES_DETAIL:
            x, y, rowh, place, ok = 12, tb - 8, 0, [], True
            for g in groups:
                b = g["members"][0]["bb"]
                w_ = max((b[2] - b[0]) / N + 20, len(g["desc"]) * 2.1 + 6)
                h_ = (b[3] - b[1]) / N + 32
                if x + w_ > x_right:
                    x, y, rowh = 12, y - rowh, 0
                if y - h_ < 56:
                    ok = False; break
                place.append((g, x, y - h_)); x += w_ + 6; rowh = max(rowh, h_ + 6)
            if ok:
                pack = (N, place); break
        if pack:
            N2, place = pack
            for g, px, py in place:
                m = g["members"][0]; b = m["bb"]
                Sd = C.Sh(m2, N2, px + 2, py + 26, b[0], b[1]); C.copy_ents(Sd, m["ents"])
                Sd.lin((b[0], b[1]), (b[2], b[1]), (b[0], b[1] - 8 * N2), 0)
                Sd.lin((b[2], b[1]), (b[2], b[3]), (b[2] + 8 * N2, b[1]), 90)
                Sd.text(f"ITEM {g['item']}  -  QTY {len(g['members'])}", b[0], b[1] - 16 * N2, h=2.2)
                Sd.text(g["desc"], b[0], b[1] - 20 * N2, h=1.9)
                if g["g"]["rounded"] and g["g"]["radius"]:
                    Sd.text(f"R{int(g['g']['radius'])} ON ALL CORNERS", b[0], b[1] - 24 * N2, h=1.9)
        else:
            detail_note = "part details did not fit on the sheet at any standard scale"
    else:
        detail_note = "more than 8 different parts: parts list only (no detail views)"
    if col:
        cb = labelled_bb = (min(p["bb"][0] for p in col), min(p["bb"][1] for p in col), max(p["bb"][2] for p in col), max(p["bb"][3] for p in col))
        for N in (8, 10, 12, 13, 15, 20, 25):
            if (cb[3] - cb[1]) / N <= 165:
                N3 = N; break
        N3 = N3 or 30
        S3 = C.Sh(m2, N3, 345, 66, cb[0], cb[1])
        for p in col:
            C.copy_ents(S3, p["ents"]); S3.text(str(p["item"]), (p["bb"][0] + p["bb"][2]) / 2, (p["bb"][1] + p["bb"][3]) / 2, h=2.0, al=TA.MIDDLE_CENTER)
        ys = []
        for p in col:
            ys += [p["bb"][1], p["bb"][3]]
        for a, b in zip(ys[:-1], ys[1:]):
            S3.lin((cb[2], a), (cb[2], b), (cb[2] + 12 * N3, a), 90, value=_val(b - a))
        S3.lin((cb[0], cb[1]), (cb[0], cb[3]), (cb[0] - 12 * N3, cb[1]), 90, value=_val(cb[3] - cb[1]))
        S3.lin((cb[0], cb[1]), (cb[2], cb[1]), (cb[0], cb[1] - 8 * N3), 0, value=_val(cb[2] - cb[0]))
        S3.text(f"COLUMN WITH W{plug_w['id']} PLUG WELDS", cb[0] - 170, cb[3] + 14 * N3, h=2.4)
        for a, b in zip(col[:-1], col[1:]):
            gy = (a["bb"][3] + b["bb"][1]) / 2
            if b["bb"][1] - a["bb"][3] < 60:
                tip = S3.P((cb[0] + cb[2]) / 2, gy)
                weld_plug(m2, plug_w["id"], plug_w["size"], plug_w["ph"], tip, (tip[0] - 28, tip[1]), L=46, ext="L")
    sc = f"1:{N2}" if N2 else "-"
    if N3:
        sc += f" / 1:{N3}"
    m2.add_text(f"SCALES {sc}", height=1.8, dxfattribs={"layer": "SHEET"}).set_placement((300, 262))
    fig2 = C.finish(doc2, m2, box2, f"{job}-{asm}-A_PARTS")

    # ================================================================ labelled DXF + files
    ASM = [dict(asm=asm, title=spec.get("title", "LINERS ASSEMBLY"), mat=mat, groups=[
        dict(pn=g["pn"], item=g["item"], desc=g["desc"], mirror=g["mirror"], thk=g["thk"], mat=g["mat"],
             members=[dict(ents=m["ents"], slots=[], bb=m["bb"]) for m in g["members"]]) for g in groups])]
    lab_dir = os.path.join(out_dir, "labelled"); os.makedirs(lab_dir, exist_ok=True)
    rep = labelled.build(os.path.join(lab_dir, f"{job}_{asm}_labelled.dxf"), job, ASM)
    shutil.copy(LOGO, os.path.join(out_dir, "he_logo.jpg"))
    pdf = os.path.join(out_dir, f"{job}_drawings.pdf")
    with PdfPages(pdf) as pp:
        pp.savefig(fig1); pp.savefig(fig2)
    fig1.savefig(os.path.join(out_dir, "sheet1.png"), dpi=100); fig2.savefig(os.path.join(out_dir, "sheet2.png"), dpi=100)
    import matplotlib.pyplot as plt
    plt.close(fig1); plt.close(fig2)

    summary = dict(job=job, assembly=asm, title=spec.get("title"), material=mat, thk=thk, pieces=n_pieces, scale_sheet1=N1, scale_details=N2, scale_column=N3,
                   parts=[dict(item=g["item"], pn=g["pn"], desc=g["desc"], size=g["size"], qty=len(g["members"]), thk=g["thk"], mat=g["mat"], key=g["key"]) for g in groups],
                   welds=[dict(id=w["id"], type=w["type"], size=w["size"], wps=w["wps"], ph=w["ph"], ip=w["ip"], thk_a=w["thk_a"], thk_b=w.get("thk_b") or w["thk_a"],
                               candidates=w["candidates"], places=len(leader_tips.get(w["id"], [])) or None) for w in welds],
                   dims=dict(source=n_src, mirrored=n_mirror, extra=len(spec.get("extra_dims", []))),
                   labelled_blocks=len(rep), detail_note=detail_note, spec_issues=[t for l, t in issues],
                   files=dict(pdf=os.path.basename(pdf), sheet1=f"{job}-{asm}-A.dxf", sheet2=f"{job}-{asm}-A_PARTS.dxf",
                              labelled=f"labelled/{job}_{asm}_labelled.dxf", png=["sheet1.png", "sheet2.png"], logo="he_logo.jpg"),
                   open_items=spec.get("open_items", []))
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    from .validate import run_checks
    summary["checks"] = run_checks(summary, spec, aj, out_dir)
    import zipfile
    zp = os.path.join(out_dir, f"{job}_DXF.zip")
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in (summary["files"]["sheet1"], summary["files"]["sheet2"], "he_logo.jpg", summary["files"]["labelled"]):
            z.write(os.path.join(out_dir, rel), rel)
    summary["files"]["zip"] = os.path.basename(zp)
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    return summary
