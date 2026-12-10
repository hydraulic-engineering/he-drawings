"""Pack the Python engine into web/engine.zip (loaded by the browser) and stamp the version. Run by GitHub Actions on every push."""
import zipfile, pathlib, hashlib, re, sys
ROOT = pathlib.Path(__file__).resolve().parents[1]
files = [ROOT / "heagent" / "__init__.py", ROOT / "heagent" / "config.py", ROOT / "heagent" / "browser.py"]
files += sorted((ROOT / "heagent" / "engine").glob("*.py")) + sorted((ROOT / "heagent" / "knowledge").glob("*"))
out = ROOT / "web" / "engine.zip"
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for f in files:
        z.write(f, f.relative_to(ROOT).as_posix())
ver = hashlib.sha1(out.read_bytes()).hexdigest()[:10]
# version = hash of the engine + all web files, stamped on every local js/css link so browsers never mix old and new files
h = hashlib.sha1(out.read_bytes())
for f in sorted((ROOT / "web").rglob("*")):
    if f.suffix in (".js", ".css", ".html") and f.is_file():
        h.update(f.read_bytes())
ver = h.hexdigest()[:10]
for page in ("index.html", "shop.html"):
    idx = ROOT / "web" / page
    s = idx.read_text(encoding="utf-8")
    s = re.sub(r'<script>window.HE_VERSION=.*?</script>', '', s)
    s = re.sub(r'((?:src|href)="(?:js/[\w-]+\.js|style\.css))(\?v=\w+)?"', rf'\1?v={ver}"', s)
    if page == "index.html":
        s = s.replace('<script src="js/engine.js', f'<script>window.HE_VERSION="{ver}"</script><script src="js/engine.js')
    idx.write_text(s, encoding="utf-8")
print(f"web/engine.zip {out.stat().st_size} bytes, version {ver}")
