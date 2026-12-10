"""WPS preheat lookup (VR sheets, data in knowledge/wps.json) and the learned-rules store (data/rules.json)."""
import json, datetime
from .. import config

_WPS = None


def wps_data():
    global _WPS
    if _WPS is None:
        _WPS = json.loads((config.KNOWLEDGE / "wps.json").read_text(encoding="utf-8"))
    return _WPS


def row_for(family, t):
    """WPS row for a single plate thickness t (mm): over < t <= up to"""
    w = wps_data()["wps"][family]
    for letter, lo, hi, ph in w["rows"]:
        if lo < t <= hi:
            return dict(family=family, wps=family + letter, ph=ph, ip=w["interpass_max"], base=w["base"])
    raise ValueError(f"{family}: no row for {t} mm (outside the bands in the WPS sheet)")


def select_wps(families, thk_a, thk_b=None):
    """The thicker plate governs (AWS). With several candidate WPS (dissimilar materials) the HIGHER preheat wins and the
    interpass is the higher maximum. Returns dict(wps, ph, ip, t, candidates)."""
    t = max(thk_a, thk_b or thk_a)
    cands = [row_for(f, t) for f in families]
    best = max(cands, key=lambda c: (c["ph"], c["ip"]))
    return dict(wps=best["wps"], ph=best["ph"], ip=max(c["ip"] for c in cands), t=t, candidates=[c["wps"] for c in cands])


def wps_summary():
    w = wps_data()
    lines = [w["_note"], w["humidity_rule"]]
    for fam, d in w["wps"].items():
        rows = "; ".join(f"{r[0] or '-'}: {r[1]}-{r[2]} mm -> {r[3]} C" for r in d["rows"])
        lines.append(f"{fam} ({d['base']}): {rows}; interpass max {d['interpass_max']} C")
    return "\n".join(lines)


# ----------------------------------------------------------------------------- learned rules
def load_rules():
    from ..store import get_store
    return get_store().load_rules()


def add_rule(text, scope="general", source_job=""):
    from ..store import get_store
    return get_store().add_rule(text.strip(), scope, source_job)


def set_rule_active(rid, active):
    from ..store import get_store
    get_store().set_rule_active(rid, bool(active))


def rules_text():
    act = [r for r in load_rules() if r.get("active")]
    return "\n".join(f"- [{r['id']}] ({r['scope']}) {r['text']}" for r in act) or "(no learned rules yet)"


BASE_RULES = """\
PREHEAT: weld tag is `<weld no>:PH_<C>`; value = preheat of the VR WPS row chosen by the single plate thickness band (over < t <= up to). The THICKER plate of the joint governs. For two different materials take the HIGHER preheat and the higher interpass max. Add 25 C if humid or below 5 C, measure 75 mm from the weld. WPS data is PROVISIONAL until HE confirms its own WPS.
WELD SIZE is design-specified: take it from the engineer's notes on the DXF, never from a thickness formula.
PART NUMBERS: <job>-P<nnn>-A, running across the whole job. Same shape and size = one number with a quantity. Mirrored layouts (opposite hand) get a different number marked MIRROR OF n. Symmetric rectangles share a number.
NAMES: confirm part names with the engineer before building. Job number is written exactly as given.
DRAWINGS: HE A3 template, JOB NO in the title block, parts list above the title block, numbered item labels, dimensioned views, weld table (NO., TYPE, WPS, WELD ID, PREHEAT, INTERPASS). Re-check sheets visually before delivering.
PLATES ARE CUT ON PLASMA AND MARKED BY HAND: the labelled DXF has one block per plate, ID text on layer PART-ID (off before cutting).
The boilermaker only sees published, read-only job folders.
"""
