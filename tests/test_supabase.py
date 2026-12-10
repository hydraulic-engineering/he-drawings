"""Supabase mode against an in-memory fake of Supabase (PostgREST, Storage, Auth). Checks roles and the full job flow."""
import json, re, uuid
import httpx
from fastapi.testclient import TestClient
from test_all import api_flow, ROOT


class FakeSupabase:
    def __init__(self):
        self.t = {"jobs": [], "events": [], "rules": [], "profiles": []}
        self.files = {}; self.tokens = {}; self.seq = 0

    def handler(self, req: httpx.Request):
        u = req.url; path = u.path
        if path == "/auth/v1/user":
            tok = req.headers.get("authorization", "")[7:]
            return httpx.Response(200, json={"id": self.tokens[tok], "email": "x@he"}) if tok in self.tokens else httpx.Response(401, json={})
        if path.startswith("/rest/v1/"):
            assert req.headers["apikey"] == "SERVICE"                       # server must use the service key
            tab = self.t[path.split("/")[-1]]
            flt = {k: v[3:] for k, v in u.params.items() if v.startswith("eq.")}
            match = lambda r: all(str(r.get(k)).lower() == v.lower() for k, v in flt.items())
            if req.method == "GET":
                rows = [r for r in tab if match(r)]
                o = u.params.get("order", "")
                if o:
                    k, d = o.split(".")
                    rows.sort(key=lambda r: (r.get(k) is None, str(r.get(k))), reverse=(d == "desc"))
                return httpx.Response(200, json=rows)
            body = json.loads(req.content or b"{}")
            if req.method == "POST":
                if path.endswith("events"):
                    self.seq += 1; body["id"] = self.seq
                tab.append(body); return httpx.Response(201)
            if req.method == "PATCH":
                for r in tab:
                    if match(r): r.update(body)
                return httpx.Response(204)
        m = re.match(r"/storage/v1/object/(sign/)?([^/]+)/?(.*)", path)
        if m:
            sign, b, p = m.groups()
            if sign:
                return httpx.Response(200, json={"signedURL": f"/object/sign/{b}/{p}?token=t"}) if (b, p) in self.files else httpx.Response(400, json={})
            if req.method == "POST":
                self.files[(b, p)] = req.content; return httpx.Response(200, json={})
            if req.method == "GET":
                return httpx.Response(200, content=self.files[(b, p)]) if (b, p) in self.files else httpx.Response(404)
            if req.method == "DELETE":
                for x in json.loads(req.content)["prefixes"]: self.files.pop((b, x), None)
                return httpx.Response(200, json=[])
        return httpx.Response(404, json={"path": path})

    def user(self, role):
        uid = str(uuid.uuid4()); tok = "tok-" + uid
        self.tokens[tok] = uid; self.t["profiles"].append(dict(id=uid, role=role))
        return {"Authorization": f"Bearer {tok}"}


def test_supabase_mode(monkeypatch):
    from heagent import config, store
    from heagent.app import auth
    from heagent.app.server import app
    fake = FakeSupabase(); cl = httpx.Client(transport=httpx.MockTransport(fake.handler))
    monkeypatch.setattr(config, "USE_SUPABASE", True); monkeypatch.setattr(config, "SUPABASE_URL", "https://fake.supabase.co")
    monkeypatch.setattr(config, "SUPABASE_ANON_KEY", "ANON"); monkeypatch.setattr(auth, "_http", cl)
    old = store.get_store(); store.set_store(store.SupabaseStore("https://fake.supabase.co", "SERVICE", client=cl))
    try:
        c = TestClient(app)
        assert c.get("/api/public-config").json() == dict(auth="supabase", supabase_url="https://fake.supabase.co", anon_key="ANON")
        ENG, SHOP, OFF = fake.user("engineer"), fake.user("shop"), fake.user("disabled")
        assert c.get("/api/jobs").status_code == 401                         # not logged in
        assert c.get("/api/jobs", headers=SHOP).status_code == 403           # boilermaker cannot generate
        assert c.get("/api/shop/jobs", headers=OFF).status_code == 403       # disabled account
        jid, sj = api_flow(c, ENG, SHOP, "E-00999-1")
        assert sj["pdf_url"].startswith("https://fake.supabase.co/storage/v1/object/sign/shop/E-00999-1/")
        assert ("jobs", f"{jid}/input.dxf") in fake.files and ("jobs", f"{jid}/out/E-00999-1_DXF.zip") in fake.files
        assert [k for k in fake.files if k[0] == "shop"] == [("shop", "E-00999-1/E-00999-1_drawings.pdf")]   # shop bucket: PDF only
        assert c.post(f"/api/jobs/{jid}/publish", headers=ENG, json={"publish": False}).status_code == 200
        assert not [k for k in fake.files if k[0] == "shop"] and c.get("/api/shop/jobs", headers=SHOP).json() == []
    finally:
        store.set_store(old)
