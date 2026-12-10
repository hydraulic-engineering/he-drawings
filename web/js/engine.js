// Small promise wrapper around the engine web worker.
window.Engine = (function () {
  const w = new Worker('js/engine-worker.js?v=' + (window.HE_VERSION || '1'));
  let n = 0; const wait = {}; let onProgress = () => { };
  w.onmessage = e => {
    const m = e.data;
    if (m.progress) return onProgress(m.progress);
    const p = wait[m.id]; delete wait[m.id];
    m.ok ? p.ok(m.result) : p.bad(new Error(m.error));
  };
  const call = (cmd, args, transfer) => new Promise((ok, bad) => { const id = ++n; wait[id] = { ok, bad }; w.postMessage({ id, cmd, args }, transfer || []); });
  const ready = call('boot', Object.assign({ version: window.HE_VERSION || '1' }, window.HE_CONFIG));
  return {
    ready, set progress(f) { onProgress = f; },
    analyze: dxf => call('analyze', { dxf: dxf.slice(0) }),
    draft: (an, job, material, thk, notes) => call('draft', { an, job, material, thk, notes }),
    validate: (spec, an) => call('validate', { spec, an }),
    build: (dxf, spec) => call('build', { dxf: dxf.slice(0), spec }),
  };
})();
