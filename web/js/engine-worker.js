// Runs the HE drawing engine (Python) inside the browser with Pyodide. No install, no server.
let py = null, hb = null;
const post = (m) => self.postMessage(m);

async function boot(cfg) {
  importScripts(cfg.pyodide + 'pyodide.js');
  post({ progress: 'Loading Python…' });
  py = await loadPyodide({ indexURL: cfg.pyodide });
  post({ progress: 'Loading drawing libraries…' });
  await py.loadPackage(['numpy', 'matplotlib', 'shapely', 'micropip']);
  await py.pyimport('micropip').install(cfg.ezdxf);
  post({ progress: 'Loading HE engine…' });
  const z = await (await fetch(new URL('../engine.zip?v=' + cfg.version, self.location), { cache: 'no-cache' })).arrayBuffer();
  py.FS.writeFile('/tmp/engine.zip', new Uint8Array(z));
  py.runPython(`
import zipfile, sys, os, matplotlib
matplotlib.use("Agg")
os.environ["HE_DATA"] = "/tmp/he-data"
zipfile.ZipFile("/tmp/engine.zip").extractall("/app")
sys.path.insert(0, "/app")
import heagent.browser as hb
hb.setup_fonts()`);
  hb = py.pyimport('heagent.browser');
}

function rmrf(p) {
  try { for (const n of py.FS.readdir(p)) { if (n === '.' || n === '..') continue; const q = p + '/' + n; py.FS.isDir(py.FS.stat(q).mode) ? rmrf(q) : py.FS.unlink(q); } py.FS.rmdir(p); } catch (e) { }
}

let booting = null;
self.onmessage = async (e) => {
  const { id, cmd, args } = e.data;
  try {
    if (cmd === 'boot') { booting = booting || boot(args); await booting; return post({ id, ok: true }); }
    await booting;
    let r;
    if (cmd === 'analyze') { py.FS.writeFile('/tmp/in.dxf', new Uint8Array(args.dxf)); r = JSON.parse(hb.analyze('/tmp/in.dxf')); }
    else if (cmd === 'draft') r = JSON.parse(hb.draft(JSON.stringify(args.an), args.job, args.material, args.thk, args.notes || ''));
    else if (cmd === 'validate') r = JSON.parse(hb.validate(JSON.stringify(args.spec), JSON.stringify(args.an)));
    else if (cmd === 'build') {
      py.FS.writeFile('/tmp/in.dxf', new Uint8Array(args.dxf)); rmrf('/tmp/out');
      const res = JSON.parse(hb.build('/tmp/in.dxf', JSON.stringify(args.spec), '/tmp/out'));
      const files = {}, transfer = [];
      for (const f of res.files) { const b = py.FS.readFile('/tmp/out/' + f); files[f] = b; transfer.push(b.buffer); }
      return self.postMessage({ id, ok: true, result: { summary: res.summary, files } }, transfer);
    } else throw new Error('unknown command ' + cmd);
    post({ id, ok: true, result: r });
  } catch (err) {
    let m = String(err && err.message || err); const i = m.lastIndexOf('Error:'); if (m.includes('Traceback') && i > 0) m = m.slice(m.lastIndexOf('\n', i) + 1);
    post({ id, ok: false, error: m });
  }
};
