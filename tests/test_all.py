import os, json, shutil, time, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
os.environ["HE_DATA"] = str(ROOT / "tests" / "_data"); os.environ.pop("ANTHROPIC_API_KEY", None); os.environ["HE_PIN"] = "1234"
shutil.rmtree(os.environ["HE_DATA"], ignore_errors=True)
sys.path.insert(0, str(ROOT))
from heagent.engine import layout, analyze, knowledge
from fastapi.testclient import TestClient

GOLD = ROOT / "golden"

def test_wps():
    s = knowledge.select_wps(["VRWPS-046"], 25)
    assert (s["wps"], s["ph"], s["ip"]) == ("VRWPS-046b", 125, 225)
    # dissimilar materials (lip case): 111d = 175 C, 084 = 225 C -> the higher wins
    s = knowledge.select_wps(["VRWPS-111", "VRWPS-084"], 140)
    assert s["ph"] == 225
    try:
        knowledge.select_wps(["VRWPS-084"], 25); assert False       # outside the WPS bands: refuse, never guess
    except ValueError:
        pass

def test_analyze():
    a = analyze.analyze(GOLD / "E-00822-1.dxf")
    assert a["pieces_total"] == 50 and a["job_numbers"] == ["E-00822-1"] and a["symmetric"]
    assert {g["key"]: g["count"] for g in a["groups"]} == {"816x90": 14, "680x180": 4, "660x180": 4, "500x140R10": 24, "320x180": 4}

def test_golden_build(tmp_path=None):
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

def wait(c, H, jid, until):
    for _ in range(180):
        j = c.get(f"/api/jobs/{jid}", headers=H).json()
        if j["status"] in until: return j
        time.sleep(0.5)
    return j


def api_flow(c, H, SH, job_no):
    """shared by the local and the Supabase test. H = engineer headers, SH = workshop headers"""
    r = c.post("/api/jobs", headers=H, files={"file": ("a.dxf", (GOLD / "E-00822-1.dxf").read_bytes())}, data={"job_no": job_no, "material": "HARDOX 450", "thk": "25"})
    assert r.status_code == 200, r.text
    jid = r.json()["id"]
    j = wait(c, H, jid, ("waiting", "done", "error")); assert j["status"] == "waiting", j
    c.post(f"/api/jobs/{jid}/answer", headers=H, json={"answer": "OK, build"})
    j = wait(c, H, jid, ("done", "error")); assert j["status"] == "done" and j["summary"], j.get("message")
    assert j["urls"]["sheet1.png"]
    assert job_no not in [x["job_no"] for x in c.get("/api/shop/jobs", headers=SH).json()]          # not published yet
    assert c.post(f"/api/jobs/{jid}/publish", headers=H, json={"publish": True}).status_code == 200
    assert job_no in [x["job_no"] for x in c.get("/api/shop/jobs", headers=SH).json()]
    sj = c.get(f"/api/shop/jobs/{job_no}", headers=SH).json()
    assert len(sj["parts"]) == 5 and sj["pdf_url"]
    # spec edit + rebuild
    spec = j["spec"]; spec["parts"][0]["name"] = "STRIP RENAMED"
    assert c.put(f"/api/jobs/{jid}/spec", headers=H, json=spec).status_code == 200
    assert c.post(f"/api/jobs/{jid}/build", headers=H).status_code == 200
    assert c.get(f"/api/jobs/{jid}", headers=H).json()["summary"]["parts"][0]["desc"] == "STRIP RENAMED"
    r = c.post(f"/api/jobs/{jid}/correction", headers=H, json={"text": "test rule"}); assert r.json()["rule"] == "R001"
    assert c.get("/api/rules", headers=H).json()[0]["text"] == "test rule"
    return jid, sj


def test_api_flow_local():
    from heagent.app.server import app
    c = TestClient(app)
    assert c.get("/api/jobs").status_code == 401
    H = {"x-pin": "1234"}
    jid, sj = api_flow(c, H, {}, "E-00822-1")
    assert c.get(sj["pdf_url"]).status_code == 200
    assert c.get("/api/shop/file/E-00822-1/E-00822-1_DXF.zip").status_code == 404              # shop never gets the CAD files
    assert c.get(f"/api/jobs/{jid}/file/sheet1.png").status_code == 401                       # no PIN
    assert c.get(f"/api/jobs/{jid}/file/sheet1.png", headers=H).status_code == 200
    assert c.get("/shop").status_code == 200 and c.get("/static/auth.js").status_code == 200
