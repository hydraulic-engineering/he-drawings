"""Paths and settings. Everything can be overridden with environment variables or a .env file next to run.bat."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_env():
    for f in (ROOT / "settings.env", ROOT / ".env"):          # settings.env first (written by setup), .env can override nothing already set
        _read(f)


def _read(f):
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()

DATA = Path(os.environ.get("HE_DATA", ROOT / "data"))
JOBS = DATA / "jobs"           # one folder per job: input DXF, spec, outputs
SHOP = DATA / "shop"           # published (read-only) copies for the boilermaker
DB_PATH = DATA / "he.sqlite"
RULES_PATH = DATA / "rules.json"
ENGINE_REQUESTS = DATA / "engine_requests.md"
KNOWLEDGE = ROOT / "heagent" / "knowledge"
for d in (DATA, JOBS, SHOP):
    d.mkdir(parents=True, exist_ok=True)

API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
MODEL = os.environ.get("HE_MODEL", "claude-opus-5-5")
PIN = os.environ.get("HE_PIN", "")            # engineer PIN; empty = no PIN (local use only)
HOST = os.environ.get("HE_HOST", "127.0.0.1")  # 0.0.0.0 to let the workshop PCs open the shop page
PORT = int(os.environ.get("HE_PORT", "8000"))

# Supabase (website mode). Leave empty to run locally with SQLite + folders and the PIN.
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_ANON_KEY = os.environ.get("SUPABASE_ANON_KEY", "")          # public key, also sent to the browser for login
SUPABASE_SERVICE_KEY = os.environ.get("SUPABASE_SERVICE_KEY", "")    # SECRET: only in .env on the server PC
USE_SUPABASE = bool(SUPABASE_URL and SUPABASE_SERVICE_KEY and SUPABASE_ANON_KEY)
