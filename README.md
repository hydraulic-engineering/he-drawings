# HE Drawing Agent (website)

Marked-up DXF (bucket / liner repair parts: red weld marks, yellow notes) -> HE A3 drawing set: dimensions, weld size symbols,
preheat tags (`weld no:PH_°C`), weld table, parts list, JOB NO in the title block, plus a **labelled DXF** (one block per plate,
ID text on layer PART-ID for hand marking before plasma cutting).

- **Engineers** log in at `http://<server-pc>:8000`, upload the DXF, answer the agent, check, edit, publish.
- **Boilermakers** log in at `http://<server-pc>:8000/shop` and see published jobs only (PDF + parts list, never the DXFs).

```
browser (engineer / boilermaker) --login--> Supabase Auth
        |                                        |
        +--> server PC (this app, Python) ------> Supabase database (jobs, events, rules, profiles)
             engine: DXF -> drawings              Supabase storage (jobs = all files, shop = published PDFs)
```
The Python engine runs on the company PC (Supabase cannot run Python). The secret Supabase key stays in `.env` on that PC.

## 1. Supabase (once)
1. supabase.com -> New project `he-drawings`.
2. SQL Editor -> paste `supabase/schema.sql` -> Run. (Creates the tables, locks them, creates the private buckets `jobs` and `shop`.)
3. Authentication -> Sign In / Providers -> Email: **turn off "Allow new users to sign up"** (only you add users).
4. Authentication -> Users -> **Add user** for each person (email + password, "Auto confirm").
5. Table Editor -> `profiles` -> set `role` = `engineer` for engineers. New users are `shop` (boilermaker). `disabled` blocks a user.
6. Project Settings -> API: copy **Project URL**, **anon/publishable key**, **service_role/secret key**.

## 2. Server PC (company)
1. Python 3.12 or newer. Get the code: `git clone https://github.com/<you>/he-drawing-agent` (or download the zip from GitHub).
2. Double-click `run.bat` once (installs packages, creates `.env`), close it.
3. Open `.env` in Notepad, paste the three Supabase values (and the Anthropic key if you want Claude mode). Save.
4. Double-click `run.bat`. The window must stay open. If it stops, it shows the error: send it to Claude.
5. Windows Firewall: allow Python on **private** networks when asked, so other PCs can open `http://<pc-name>:8000`.
6. Start automatically: put a shortcut to `run.bat` in `shell:startup`.

Outside the company network (internet) later: Cloudflare Tunnel or IT port-forward with HTTPS. Not needed for the workshop LAN.

## 3. Updating
Changes are made in a Claude chat and pushed to GitHub. On the server PC: close the window, `git pull` (or re-download), `run.bat`.
GitHub runs the tests on every push (Actions tab): green = safe to update.

## How it works
- `heagent/engine/` deterministic: `analyze` (read DXF), `layout` (sheets, welds, parts list, labelled DXF), `knowledge` (WPS lookup, rules), `validate` (checks).
  Preheat always comes from `knowledge/wps.json` (VRWPS-057, -076 missing; **all values provisional until HE confirms**).
- `heagent/agent/` Claude tool loop (inspect_dxf, view_dxf, lookup_wps, propose_job_spec, ask_user, build_drawings, view_sheet, save_rule,
  request_engine_change, finish). No API key = offline rules mode (free; you confirm names and sizes in the spec).
- `heagent/store.py` Supabase backend (or local SQLite + `data/` folder when Supabase is not configured).
- `heagent/app/` FastAPI, `auth.py` (Supabase login + roles, or PIN locally), pages `index.html` (engineer) and `shop.html` (workshop).

## Learning
1. Corrections: "Save as rule" -> table `rules` -> used in every later run (switch off on the Rules page).
2. New data (WPS, materials): `heagent/knowledge/`.
3. Engine limits found by the agent: `data/engine_requests.md` -> fixed in a Claude chat -> tests -> push -> pull.

## Scope of v1
Generic layout: liner-strip style jobs (E-00822-1 is the golden test). Not generic yet: hand/mirror parts, frames, lip views (E-00833-1),
hinge neck (E-00821). Claude mode is written to the Anthropic SDK but not yet run against the live API. Supabase mode is tested against a
fake Supabase in `tests/test_supabase.py`, not yet against a real project.

## Tests
`cd tests && python -m pytest -q .` : WPS lookup, analyser, golden build, bad spec, full flow locally and in Supabase mode (roles, storage, publish).
