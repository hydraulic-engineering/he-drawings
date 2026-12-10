"""FastAPI web app. Engineer pages: / and /api/*. Workshop (boilermaker) page: /shop and /api/shop/* (published jobs only, PDF only)."""
import json, shutil, threading, re
from pathlib import Path
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Request, Depends
from fastapi.responses import FileResponse, HTMLResponse
from .. import config
from ..store import get_store, safe
from ..agent import loop
from ..engine import layout as L, analyze as A, knowledge as K
from .auth import engineer, shop_user

app = FastAPI(title="HE Drawing Agent")
STATIC = Path(__file__).parent / "static"
ENG = [Depends(engineer)]


def S():
    return get_store()


def jdir(jid):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", jid):
        raise HTTPException(400, "bad job id")
    return config.JOBS / jid


def _summary(jid):
    p = jdir(jid) / "out" / "summary.json"
    return json.loads(p.read_text()) if p.exists() else None


def _after_change(jid):
    """push the local working copy + spec/summary to the store"""
    d = jdir(jid)
    spec = json.loads((d / "spec.json").read_text()) if (d / "spec.json").exists() else None
    S().update_job(jid, spec=spec, summary=_summary(jid))
    S().sync_up(jid)


def _run(jid, answer=None):
    st = S(); row = st.get_job(jid); d = st.ensure_local(jid)
    meta = dict(job_no=row["job_no"], material=row["material"], thk=row["thk"], notes=row["notes"])
    st.update_job(jid, status="running", question=None)
    try:
        r = loop.run(d, meta, answer=answer, log=lambda k, t: st.event(jid, k, t))
    except Exception as ex:
        r = dict(status="error", error=f"{type(ex).__name__}: {ex}")
    try:
        _after_change(jid)
    except Exception as ex:
        st.event(jid, "error", f"saving to the database failed: {ex}")
    st.update_job(jid, status=r["status"], question=r.get("question"), options=r.get("options", []),
                  message=r.get("message") or r.get("error"), mode=r.get("mode"))


# ------------------------------------------------------------------ public config (no secrets)
@app.get("/api/public-config")
def public_config():
    return dict(auth="supabase" if config.USE_SUPABASE else "pin", supabase_url=config.SUPABASE_URL if config.USE_SUPABASE else "",
                anon_key=config.SUPABASE_ANON_KEY if config.USE_SUPABASE else "")


@app.get("/api/me")
def me(user=Depends(shop_user)):
    return user


# ------------------------------------------------------------------ engineer API
@app.get("/api/config", dependencies=ENG)
def get_config():
    return dict(mode="claude" if config.API_KEY else "offline", model=config.MODEL, store=S().kind)


@app.get("/api/jobs", dependencies=ENG)
def jobs():
    return S().list_jobs()


@app.post("/api/jobs", dependencies=ENG)
async def new_job(file: UploadFile = File(...), job_no: str = Form(""), material: str = Form("HARDOX 450"), thk: float = Form(25), notes: str = Form("")):
    data = await file.read()
    jid = safe(job_no.strip()) or "job"
    base, n = jid, 1
    while S().job_exists(jid) or (config.JOBS / jid).exists():
        n += 1; jid = f"{base}_v{n}"
    d = config.JOBS / jid; d.mkdir(parents=True)
    (d / "input.dxf").write_bytes(data)
    try:
        an = A.analyze(d / "input.dxf")
    except Exception as ex:
        shutil.rmtree(d); raise HTTPException(400, f"cannot read the DXF: {ex}")
    job_no = job_no.strip() or (an["job_numbers"][0] if an["job_numbers"] else jid)
    S().create_job(id=jid, job_no=job_no, material=material, thk=thk, notes=notes, status="queued")
    S().sync_up(jid)
    threading.Thread(target=_run, args=(jid,), daemon=True).start()
    return dict(id=jid)


@app.get("/api/jobs/{jid}", dependencies=ENG)
def job(jid: str):
    row = S().get_job(jid)
    if not row:
        raise HTTPException(404)
    row["events"] = S().events(jid)
    s = row.get("summary")
    row["urls"] = {}
    if s:
        for k in ("sheet1.png", "sheet2.png", s["files"]["pdf"], s["files"].get("zip", "")):
            if k:
                row["urls"][k] = S().file_url(jid, k)
    return row


@app.post("/api/jobs/{jid}/answer", dependencies=ENG)
def answer(jid: str, body: dict):
    threading.Thread(target=_run, args=(jid, body.get("answer", "")), daemon=True).start()
    return dict(ok=True)


@app.put("/api/jobs/{jid}/spec", dependencies=ENG)
def save_spec(jid: str, spec: dict):
    d = S().ensure_local(jid); an = A.analyze(d / "input.dxf")
    issues = L.validate_spec(spec, an)
    (d / "spec.json").write_text(json.dumps(spec, indent=2))
    S().update_job(jid, spec=spec)
    return dict(issues=[dict(level=l, text=t) for l, t in issues])


@app.post("/api/jobs/{jid}/build", dependencies=ENG)
def rebuild(jid: str):
    d = S().ensure_local(jid)
    try:
        s = L.build(d / "input.dxf", json.loads((d / "spec.json").read_text()), d / "out")
    except Exception as ex:
        raise HTTPException(400, str(ex))
    _after_change(jid)
    S().event(jid, "build", "rebuilt from the edited spec")
    return dict(checks=s["checks"])


@app.post("/api/jobs/{jid}/correction", dependencies=ENG)
def correction(jid: str, body: dict):
    return dict(rule=K.add_rule(body["text"], body.get("scope", "general"), jid))


@app.get("/api/rules", dependencies=ENG)
def rules():
    return K.load_rules()


@app.post("/api/rules/{rid}/active", dependencies=ENG)
def rule_active(rid: str, body: dict):
    K.set_rule_active(rid, body.get("active", True)); return dict(ok=True)


@app.post("/api/jobs/{jid}/publish", dependencies=ENG)
def publish(jid: str, body: dict):
    sm = _summary(jid)
    if not sm:
        raise HTTPException(400, "build first")
    if body.get("publish", True):
        if any(c["level"] == "error" for c in sm["checks"]):
            raise HTTPException(400, "fix the errors in the checks before publishing")
        S().publish(jid, sm)
    else:
        S().unpublish(jid)
    return dict(ok=True)


@app.get("/api/jobs/{jid}/file/{name:path}", dependencies=ENG)
def get_file(jid: str, name: str):
    """local mode only (Supabase mode hands out signed storage links)"""
    base = jdir(jid).resolve(); p = (base / "out" / name).resolve()
    if base not in p.parents or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p)


# ------------------------------------------------------------------ workshop (read-only)
@app.get("/api/shop/jobs", dependencies=[Depends(shop_user)])
def shop_jobs():
    seen, out = set(), []
    for r in S().shop_jobs():
        if r["job_no"] not in seen:
            seen.add(r["job_no"]); out.append(r)
    return out


@app.get("/api/shop/jobs/{job_no}", dependencies=[Depends(shop_user)])
def shop_job(job_no: str):
    r = S().shop_job(job_no)
    if not r:
        raise HTTPException(404)
    return r


@app.get("/api/shop/file/{job_no}/{name}")
def shop_file(job_no: str, name: str, request: Request):
    """local mode only. The shop gets the PDF, never the DXF zip."""
    shop_user(request)
    d = (config.SHOP / safe(job_no)).resolve(); p = (d / name).resolve()
    if d not in p.parents or not p.is_file() or p.suffix.lower() != ".pdf":
        raise HTTPException(404)
    return FileResponse(p)


@app.get("/shop", response_class=HTMLResponse)
def shop_page():
    return (STATIC / "shop.html").read_text(encoding="utf-8")


@app.get("/", response_class=HTMLResponse)
def index():
    return (STATIC / "index.html").read_text(encoding="utf-8")


@app.get("/static/{name}")
def static(name: str):
    p = (STATIC / name).resolve()
    if STATIC.resolve() not in p.parents or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p)


def main():
    import uvicorn
    print(f"HE Drawing Agent: http://{config.HOST}:{config.PORT}   workshop page: /shop")
    print(f"  data: {'Supabase ' + config.SUPABASE_URL if config.USE_SUPABASE else 'local (SQLite + data folder)'}")
    print(f"  agent: {'Claude ' + config.MODEL if config.API_KEY else 'OFFLINE rules mode (no API key)'}")
    uvicorn.run(app, host=config.HOST, port=config.PORT)


if __name__ == "__main__":
    main()
