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
idx = ROOT / "web" / "index.html"
s = idx.read_text(encoding="utf-8")
s = re.sub(r'<script>window.HE_VERSION=.*?</script>', '', s)
s = s.replace('<script src="js/engine.js">', f'<script>window.HE_VERSION="{ver}"</script><script src="js/engine.js">')
idx.write_text(s, encoding="utf-8")
print(f"web/engine.zip {out.stat().st_size} bytes, version {ver}")
