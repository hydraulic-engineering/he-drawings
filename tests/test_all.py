import os, json, shutil, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from heagent.engine import layout, analyze, knowledge
from heagent import browser

GOLD = ROOT / "golden"


def test_wps():
    s = knowledge.select_wps(["VRWPS-046"], 25)
    assert (s["wps"], s["ph"], s["ip"]) == ("VRWPS-046b", 125, 225)
    assert knowledge.select_wps(["VRWPS-111", "VRWPS-084"], 140)["ph"] == 225       # dissimilar: higher preheat wins
    try:
        knowledge.select_wps(["VRWPS-084"], 25); assert False                       # outside the bands: refuse
    except ValueError:
        pass


def test_analyze():
    a = analyze.analyze(GOLD / "E-00822-1.dxf")
    assert a["pieces_total"] == 50 and a["job_numbers"] == ["E-00822-1"] and a["symmetric"]
    assert {g["key"]: g["count"] for g in a["groups"]} == {"816x90": 14, "680x180": 4, "660x180": 4, "500x140R10": 24, "320x180": 4}


def test_golden_build():
    out = ROOT / "tests" / "_out"; shutil.rmtree(out, ignore_errors=True)
    s = layout.build(GOLD / "E-00822-1.dxf", json.loads((GOLD / "E-00822-1.spec.json").read_text()), out)
    assert [p["pn"] for p in s["parts"]] == [f"E-00822-1-P00{i}-A" for i in range(1, 6)]
    assert [p["qty"] for p in s["parts"]] == [14, 24, 4, 4, 4]
    assert all(w["ph"] == 125 and w["wps"] == "VRWPS-046b" for w in s["welds"])
    assert not [c for c in s["checks"] if c["level"] == "error"], s["checks"]
    assert (out / "he_logo.jpg").exists() and (out / "E-00822-1_drawings.pdf").stat().st_size > 20000


def test_bad_spec_rejected():
    spec = json.loads((GOLD / "E-00822-1.spec.json").read_text()); spec["welds"][0]["thk_a"] = 500
    try:
        layout.build(GOLD / "E-00822-1.dxf", spec, ROOT / "tests" / "_out2"); assert False
    except ValueError as e:
        assert "no row" in str(e)


def test_browser_entry_points():
    """the same calls the web worker makes"""
    an = browser.analyze(str(GOLD / "E-00822-1.dxf"))
    spec = json.loads(browser.draft(an, "E-00822-1", "HARDOX 450", 25))
    assert spec["job"] == "E-00822-1" and len(spec["parts"]) == 5 and spec["welds"][0]["size"] == 16
    assert not [i for i in json.loads(browser.validate(json.dumps(spec), an)) if i["level"] == "error"]
    r = json.loads(browser.build(str(GOLD / "E-00822-1.dxf"), json.dumps(spec), str(ROOT / "tests" / "_out3")))
    assert "E-00822-1_drawings.pdf" in r["files"] and "sheet1.png" in r["files"] and "labelled/E-00822-1_A001_labelled.dxf" in r["files"]


def test_second_assembly_continues_part_numbers():
    spec = json.loads((GOLD / "E-00822-1.spec.json").read_text()); spec["assembly"] = "A002"; spec["pn_start"] = 5
    s = layout.build(GOLD / "E-00822-1.dxf", spec, ROOT / "tests" / "_out4")
    assert [p["pn"] for p in s["parts"]] == [f"E-00822-1-P{i:03d}-A" for i in range(6, 11)]
    assert s["files"]["sheet1"] == "E-00822-1-A002-A.dxf"
