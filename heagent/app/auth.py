"""Who is calling.
Supabase mode: the browser logs in with Supabase Auth and sends `Authorization: Bearer <access token>`.
  The server checks the token with Supabase (/auth/v1/user) and reads the role from table `profiles`:
  engineer = full access, shop = published jobs only.
Local mode: engineer routes need the PIN (HE_PIN) if one is set; the shop page is open on the local network."""
import time, hmac
import httpx
from fastapi import HTTPException, Request
from .. import config
from ..store import get_store

_cache = {}          # token -> (expires, user dict)
_http = httpx.Client(timeout=15)


def _token(request: Request):
    h = request.headers.get("authorization", "")
    return h[7:] if h.lower().startswith("bearer ") else request.query_params.get("access_token", "")


def supabase_user(token):
    if not token:
        raise HTTPException(401, "login required")
    hit = _cache.get(token)
    if hit and hit[0] > time.time():
        return hit[1]
    r = _http.get(f"{config.SUPABASE_URL}/auth/v1/user", headers={"apikey": config.SUPABASE_ANON_KEY, "Authorization": f"Bearer {token}"})
    if r.status_code != 200:
        raise HTTPException(401, "session expired, log in again")
    u = r.json()
    role, name = get_store().role_of(u["id"])
    user = dict(id=u["id"], email=u.get("email"), role=role, name=name)
    _cache[token] = (time.time() + 60, user)
    return user


def engineer(request: Request):
    if config.USE_SUPABASE:
        u = supabase_user(_token(request))
        if u["role"] != "engineer":
            raise HTTPException(403, "engineer access only")
        return u
    if config.PIN and not hmac.compare_digest(request.headers.get("x-pin") or request.cookies.get("pin", ""), config.PIN):
        raise HTTPException(401, "PIN required")
    return dict(role="engineer", email="local")


def shop_user(request: Request):
    if config.USE_SUPABASE:
        u = supabase_user(_token(request))
        if u["role"] not in ("engineer", "shop"):
            raise HTTPException(403, "no access: ask the engineer to give your account the shop role")
        return u
    return dict(role="shop", email="local")
