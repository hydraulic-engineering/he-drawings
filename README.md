# HE Drawing Agent

**Website:** https://hydraulic-engineering.github.io/he-drawings/ (engineers) · https://hydraulic-engineering.github.io/he-drawings/shop.html (workshop)

Marked-up DXF (bucket / liner repair parts: red weld marks, yellow notes) → HE A3 drawing set: dimensions, weld size symbols,
preheat tags (`weld no:PH_°C`), weld table, parts list, JOB NO in the title block, plus a **labelled DXF** (one block per plate,
ID text on layer PART-ID for hand marking before plasma cutting).

Nothing to install. The Python drawing engine runs **inside the browser** (Pyodide). Supabase holds logins, jobs and files.

```
browser ──login──> Supabase Auth
   │  engine (Python in the browser): DXF -> sheets, PDF, labelled DXF
   └──────────────> Supabase database (jobs, events, rules, profiles) + storage (jobs = all files, shop = published PDFs)
GitHub: code + tests; every push to main redeploys the website (GitHub Pages)
```

## Use
- **Engineer** (`/`): upload DXF → check the confirm form (part names, welds, thickness) → Build → check sheets → Publish.
  First open loads the engine (~20–60 s, then cached by the browser).
- **Boilermaker** (`/shop.html`): published jobs only, PDF + parts list. Works on a phone.
- **Users**: Supabase → Authentication → Users → Add user → *Send invitation*. New people are `shop`; change to `engineer` on the Users page of the site.

## Security
The site only contains the **public** Supabase key. Access is enforced by row-level security (`supabase/policies.sql`):
engineers read/write everything; `shop` reads published jobs and the `shop` bucket only; `disabled` sees nothing. Public sign-up is off.

## Repo
- `heagent/engine/` deterministic engine: `analyze` (read DXF), `layout` (sheets, welds, parts list, labelled DXF), `knowledge` (WPS lookup), `validate` (checks).
  Preheat always comes from `heagent/knowledge/wps.json` (VRWPS-057, -076 missing; **all values provisional until HE confirms**).
- `heagent/browser.py` entry points used by the web worker. `tools/build_web.py` packs the engine into `web/engine.zip`.
- `web/` the website (plain HTML/JS). `supabase/` SQL to set up a fresh project (`schema.sql`, then `policies.sql`).
- `tests/` run on every push (GitHub Actions); the site only deploys when they pass.

## Scope of v1
Generic layout: liner-strip style jobs (E-00822-1 is the golden test). Not generic yet: hand/mirror parts, frames, lip views (E-00833-1),
hinge neck (E-00821). Claude (AI) mode is not in the browser version yet: it needs a Supabase Edge Function to keep the API key secret.
