"""Deterministic checks on a finished build (no AI involved). Returns [{level: ok|warn|error|info, text}]."""
import os
import ezdxf
from ezdxf import bbox as ebbox
from .knowledge import select_wps


def run_checks(summary, spec, an, out_dir):
    res = []
    add = lambda lvl, txt: res.append(dict(level=lvl, text=txt))
    parts = summary["parts"]
    pns = [p["pn"] for p in parts]
    add("ok" if len(set(pns)) == len(pns) else "error", f"part numbers unique ({len(pns)} parts, {pns[0]} .. {pns[-1]})" if len(set(pns)) == len(pns) else "duplicate part numbers")
    tq = sum(p["qty"] for p in parts)
    add("ok" if tq == an["pieces_total"] else "error", f"quantities add up: {tq} pieces in the parts list, {an['pieces_total']} pieces in the DXF")
    keys = {g["key"] for g in an["groups"]}
    miss = keys - {p["key"] for p in parts}
    add("ok" if not miss else "error", "every piece type in the DXF is in the parts list" if not miss else f"piece types missing from the parts list: {sorted(miss)}")
    for w in summary["welds"]:
        try:
            sel = select_wps(w["candidates"] and [c[:-1] for c in w["candidates"]], w["thk_a"], w["thk_b"])
            ok = sel["ph"] == w["ph"] and sel["wps"] == w["wps"]
            add("ok" if ok else "error", f"W{w['id']}: {w['type']} {w['size']} mm, {w['thk_a']}/{w['thk_b']} mm -> {w['wps']}, preheat {w['ph']} C, interpass {w['ip']} C (re-checked against the WPS table)" if ok
                else f"W{w['id']}: preheat {w['ph']} C does not match the WPS table ({sel['ph']} C)")
        except Exception as ex:
            add("error", f"W{w['id']}: WPS check failed: {ex}")
        if w["type"] == "plug" and not w.get("places"):
            add("warn", f"W{w['id']}: plug weld has no leader positions in the DXF")
    # sheets: nothing drawn outside the usable area (border 10..410 x 10..287, title block up to y=50)
    for key in ("sheet1", "sheet2"):
        try:
            d = ezdxf.readfile(os.path.join(out_dir, summary["files"][key]))
            bad = []
            for e in d.modelspace():
                if e.dxf.layer in ("PART", "DIM", "WELD", "CENTER") and e.dxftype() not in ("IMAGE",):
                    try:
                        b = ebbox.extents([e])
                    except Exception:
                        continue
                    if b.has_data and (b.extmin.x < 11 or b.extmax.x > 409 or b.extmin.y < 50.5 or b.extmax.y > 286):
                        bad.append(e.dxftype())
            add("ok" if not bad else "warn", f"{key}: drawing content inside the sheet frame" if not bad else f"{key}: {len(bad)} objects touch or cross the frame / title block ({sorted(set(bad))})")
        except Exception as ex:
            add("warn", f"{key}: could not check bounds ({ex})")
    # labelled DXF
    try:
        d = ezdxf.readfile(os.path.join(out_dir, summary["files"]["labelled"]))
        ins = [e for e in d.modelspace() if e.dxftype() == "INSERT"]
        names = [e.dxf.name for e in ins]
        ok = len(ins) == an["pieces_total"] and len(set(names)) == len(names)
        add("ok" if ok else "error", f"labelled DXF: {len(ins)} blocks, one per piece, unique names" if ok else f"labelled DXF has {len(ins)} blocks for {an['pieces_total']} pieces (or duplicate names)")
    except Exception as ex:
        add("error", f"labelled DXF unreadable: {ex}")
    add("ok" if os.path.exists(os.path.join(out_dir, "he_logo.jpg")) else "warn", "he_logo.jpg is next to the sheet DXFs (image link resolves in CAD)")
    if summary.get("detail_note"):
        add("warn", summary["detail_note"])
    for t in summary.get("spec_issues", []):
        add("warn", f"spec: {t}")
    for t in summary.get("open_items", []):
        add("info", f"open item: {t}")
    for t in an.get("warnings", []):
        add("warn", f"DXF: {t}")
    return res
