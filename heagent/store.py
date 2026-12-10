"""Where jobs, events, rules and files are kept.
LocalStore   : SQLite + folders under data/ (one PC, no internet).
SupabaseStore: Supabase Postgres (tables jobs, events, rules, profiles) + Storage buckets `jobs` (private, engineer) and `shop` (published PDFs).
The engine always works on a local copy in data/jobs/<id>/ ; the Supabase store uploads the results after each run."""
import json, sqlite3, threading, datetime, shutil, re, mimetypes
from pathlib import Path
import httpx
from . import config

JOB_FIELDS = ("id", "job_no", "material", "thk", "notes", "status", "question", "options", "message", "mode", "created",
              "published", "published_at", "spec", "summary", "parts", "pdf")
JSON_FIELDS = ("options", "spec", "summary", "parts")


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def safe(name):
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


# ===================================================================================== local
class LocalStore:
    kind = "local"

    def __init__(self):
        self._lock = threading.Lock()
        c = self._c()
        c.executescript("""CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, job_no TEXT, material TEXT, thk REAL, notes TEXT, status TEXT,
            question TEXT, options TEXT, message TEXT, mode TEXT, created TEXT, published INTEGER DEFAULT 0, published_at TEXT,
            spec TEXT, summary TEXT, parts TEXT, pdf TEXT);
          CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT, ts TEXT, kind TEXT, text TEXT);
          CREATE TABLE IF NOT EXISTS rules(id TEXT PRIMARY KEY, text TEXT, scope TEXT, source_job TEXT, active INTEGER, ts TEXT);""")
        cols = {r[1] for r in c.execute("PRAGMA table_info(jobs)")}
        for f in ("spec", "summary", "parts", "pdf"):                       # upgrade a v1 database
            if f not in cols:
                c.execute(f"ALTER TABLE jobs ADD COLUMN {f} TEXT")
        c.commit(); c.close()

    def _c(self):
        c = sqlite3.connect(config.DB_PATH, check_same_thread=False); c.row_factory = sqlite3.Row
        return c

    def _q(self, sql, args=()):
        with self._lock:
            c = self._c(); rows = [dict(r) for r in c.execute(sql, args).fetchall()]; c.commit(); c.close()
        return rows

    @staticmethod
    def _out(row):
        if row:
            for f in JSON_FIELDS:
                if isinstance(row.get(f), str):
                    row[f] = json.loads(row[f])
            row["published"] = bool(row.get("published"))
        return row

    # jobs
    def create_job(self, **row):
        row.setdefault("created", now())
        ks = list(row)
        self._q(f"INSERT INTO jobs({','.join(ks)}) VALUES({','.join('?' * len(ks))})",
                [json.dumps(row[k]) if k in JSON_FIELDS else row[k] for k in ks])

    def update_job(self, jid, **f):
        if f:
            self._q(f"UPDATE jobs SET {','.join(k + '=?' for k in f)} WHERE id=?",
                    [json.dumps(v) if k in JSON_FIELDS else v for k, v in f.items()] + [jid])

    def get_job(self, jid):
        r = self._q("SELECT * FROM jobs WHERE id=?", (jid,))
        return self._out(r[0]) if r else None

    def list_jobs(self):
        return [self._out(r) for r in self._q("SELECT id,job_no,material,thk,status,mode,created,published FROM jobs ORDER BY created DESC")]

    def job_exists(self, jid):
        return bool(self._q("SELECT 1 FROM jobs WHERE id=?", (jid,)))

    def event(self, jid, kind, text):
        self._q("INSERT INTO events(job_id,ts,kind,text) VALUES(?,?,?,?)", (jid, now(), kind, text))

    def events(self, jid):
        return self._q("SELECT ts,kind,text FROM events WHERE job_id=? ORDER BY id", (jid,))

    # files
    def sync_up(self, jid):
        pass

    def ensure_local(self, jid):
        return config.JOBS / jid

    def file_url(self, jid, rel):
        return f"/api/jobs/{jid}/file/{rel}"

    # publish / shop
    def publish(self, jid, summary):
        row = self.get_job(jid); out = config.JOBS / jid / "out"
        dst = config.SHOP / safe(row["job_no"]); dst.mkdir(parents=True, exist_ok=True)
        shutil.copy(out / summary["files"]["pdf"], dst / summary["files"]["pdf"])
        self.update_job(jid, published=1, published_at=now(), parts=summary["parts"], pdf=summary["files"]["pdf"])

    def unpublish(self, jid):
        row = self.get_job(jid)
        shutil.rmtree(config.SHOP / safe(row["job_no"]), ignore_errors=True)
        self.update_job(jid, published=0)

    def shop_jobs(self):
        return self._q("SELECT job_no, published_at FROM jobs WHERE published=1 ORDER BY published_at DESC")

    def shop_job(self, job_no):
        r = self._q("SELECT job_no, parts, pdf, published_at FROM jobs WHERE published=1 AND job_no=? ORDER BY published_at DESC", (job_no,))
        if not r:
            return None
        r = self._out(r[0]); r["pdf_url"] = f"/api/shop/file/{safe(job_no)}/{r['pdf']}"
        return r

    # rules
    def load_rules(self):
        return [dict(r, active=bool(r["active"])) for r in self._q("SELECT * FROM rules ORDER BY id")]

    def add_rule(self, text, scope, source_job):
        rid = f"R{len(self.load_rules()) + 1:03d}"
        self._q("INSERT INTO rules VALUES(?,?,?,?,?,?)", (rid, text, scope, source_job, 1, now()))
        return rid

    def set_rule_active(self, rid, active):
        self._q("UPDATE rules SET active=? WHERE id=?", (int(active), rid))


# ===================================================================================== supabase
class SupabaseStore:
    """Talks to Supabase over HTTPS with the SERVICE key (server side only). Browser never gets this key."""
    kind = "supabase"

    def __init__(self, url=None, service_key=None, client=None):
        self.url = (url or config.SUPABASE_URL).rstrip("/")
        key = service_key or config.SUPABASE_SERVICE_KEY
        self.h = {"apikey": key, "Authorization": f"Bearer {key}"}
        self.http = client or httpx.Client(timeout=60)

    # ---- low level
    def _r(self, method, table, params=None, body=None, prefer=None):
        h = dict(self.h, **({"Prefer": prefer} if prefer else {}))
        r = self.http.request(method, f"{self.url}/rest/v1/{table}", params=params, json=body, headers=h)
        if r.status_code >= 300:
            raise RuntimeError(f"Supabase {method} {table}: {r.status_code} {r.text[:300]}")
        return r.json() if r.content else None

    def _put(self, bucket, path, data, ctype="application/octet-stream"):
        r = self.http.post(f"{self.url}/storage/v1/object/{bucket}/{path}", content=data,
                           headers=dict(self.h, **{"x-upsert": "true", "Content-Type": ctype}))
        if r.status_code >= 300:
            raise RuntimeError(f"Supabase upload {bucket}/{path}: {r.status_code} {r.text[:300]}")

    def _get(self, bucket, path):
        r = self.http.get(f"{self.url}/storage/v1/object/{bucket}/{path}", headers=self.h)
        return r.content if r.status_code == 200 else None

    def _del(self, bucket, paths):
        self.http.request("DELETE", f"{self.url}/storage/v1/object/{bucket}", json={"prefixes": paths}, headers=self.h)

    def _sign(self, bucket, path, secs=3600):
        r = self.http.post(f"{self.url}/storage/v1/object/sign/{bucket}/{path}", json={"expiresIn": secs}, headers=self.h)
        if r.status_code >= 300:
            return None
        u = r.json().get("signedURL") or r.json().get("signedUrl")
        return u if u.startswith("http") else f"{self.url}/storage/v1{u}"

    # ---- jobs
    def create_job(self, **row):
        row.setdefault("created", now())
        self._r("POST", "jobs", body=row)

    def update_job(self, jid, **f):
        if f:
            if "published" in f:
                f["published"] = bool(f["published"])
            self._r("PATCH", "jobs", params={"id": f"eq.{jid}"}, body=f)

    def get_job(self, jid):
        r = self._r("GET", "jobs", params={"id": f"eq.{jid}", "select": "*"})
        return r[0] if r else None

    def list_jobs(self):
        return self._r("GET", "jobs", params={"select": "id,job_no,material,thk,status,mode,created,published", "order": "created.desc"})

    def job_exists(self, jid):
        return bool(self._r("GET", "jobs", params={"id": f"eq.{jid}", "select": "id"}))

    def event(self, jid, kind, text):
        self._r("POST", "events", body=dict(job_id=jid, ts=now(), kind=kind, text=text))

    def events(self, jid):
        return self._r("GET", "events", params={"job_id": f"eq.{jid}", "select": "ts,kind,text", "order": "id.asc"})

    # ---- files: local working copy <-> bucket `jobs`
    def sync_up(self, jid):
        d = config.JOBS / jid
        for p in sorted(d.rglob("*")):
            if p.is_file():
                rel = p.relative_to(d).as_posix()
                self._put("jobs", f"{jid}/{rel}", p.read_bytes(), mimetypes.guess_type(p.name)[0] or "application/octet-stream")

    def ensure_local(self, jid):
        d = config.JOBS / jid
        if not (d / "input.dxf").exists():
            d.mkdir(parents=True, exist_ok=True)
            for rel in ("input.dxf", "agent_state.json", "spec.json"):
                b = self._get("jobs", f"{jid}/{rel}")
                if b is not None:
                    (d / rel).write_bytes(b)
        return d

    def file_url(self, jid, rel):
        return self._sign("jobs", f"{jid}/out/{rel}")

    # ---- publish / shop (bucket `shop` holds only the PDFs)
    def publish(self, jid, summary):
        row = self.get_job(jid); pdf = summary["files"]["pdf"]
        self._put("shop", f"{safe(row['job_no'])}/{pdf}", (config.JOBS / jid / "out" / pdf).read_bytes(), "application/pdf")
        self.update_job(jid, published=True, published_at=now(), parts=summary["parts"], pdf=pdf)

    def unpublish(self, jid):
        row = self.get_job(jid)
        if row.get("pdf"):
            self._del("shop", [f"{safe(row['job_no'])}/{row['pdf']}"])
        self.update_job(jid, published=False)

    def shop_jobs(self):
        return self._r("GET", "jobs", params={"published": "eq.true", "select": "job_no,published_at", "order": "published_at.desc"})

    def shop_job(self, job_no):
        r = self._r("GET", "jobs", params={"published": "eq.true", "job_no": f"eq.{job_no}", "select": "job_no,parts,pdf,published_at", "order": "published_at.desc"})
        if not r:
            return None
        r = r[0]; r["pdf_url"] = self._sign("shop", f"{safe(job_no)}/{r['pdf']}")
        return r

    # ---- rules
    def load_rules(self):
        return self._r("GET", "rules", params={"select": "*", "order": "id.asc"}) or []

    def add_rule(self, text, scope, source_job):
        rid = f"R{len(self.load_rules()) + 1:03d}"
        self._r("POST", "rules", body=dict(id=rid, text=text, scope=scope, source_job=source_job, active=True, ts=now()))
        return rid

    def set_rule_active(self, rid, active):
        self._r("PATCH", "rules", params={"id": f"eq.{rid}"}, body={"active": active})

    # ---- users
    def role_of(self, uid):
        r = self._r("GET", "profiles", params={"id": f"eq.{uid}", "select": "role,full_name"})
        return (r[0]["role"], r[0].get("full_name")) if r else (None, None)


_STORE = None


def get_store():
    global _STORE
    if _STORE is None:
        _STORE = SupabaseStore() if config.USE_SUPABASE else LocalStore()
    return _STORE


def set_store(s):
    global _STORE
    _STORE = s
