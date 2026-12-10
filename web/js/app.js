// Engineer page: upload DXF -> engine (in the browser) drafts the job spec -> engineer confirms -> build -> check -> publish.
const { sb, esc } = HE;
const $ = id => document.getElementById(id);
const safe = s => String(s || '').trim().replace(/[^A-Za-z0-9_-]/g, '_');
const S = { jobs: [], cur: null, an: null, dxf: null, urls: {}, built: null };   // current job state

// ------------------------------------------------------------------ helpers
async function must(p) { const r = await p; if (r.error) throw new Error(r.error.message); return r.data; }
function busy(el, on, text) { if (on) { el.dataset.t = el.textContent; el.disabled = true; el.innerHTML = `<span class="busy"></span> ${text || ''}`; } else { el.disabled = false; el.textContent = el.dataset.t; } }
function fail(e) { console.error(e); alert(e.message || e); }
async function log(jid, kind, text) { try { await sb.from('events').insert({ job_id: jid, kind, text }); } catch (e) { } }
const ctype = n => n.endsWith('.pdf') ? 'application/pdf' : n.endsWith('.png') ? 'image/png' : n.endsWith('.jpg') ? 'image/jpeg' : n.endsWith('.json') ? 'application/json' : n.endsWith('.zip') ? 'application/zip' : 'application/octet-stream';

// ------------------------------------------------------------------ engine status
Engine.progress = t => $('eng').innerHTML = `<span class="busy"></span> ${esc(t)}`;
Engine.ready.then(() => { $('eng').textContent = 'engine ready'; $('go').disabled = false; })
  .catch(e => { $('eng').textContent = 'engine failed: ' + e.message; });

// ------------------------------------------------------------------ jobs list
async function loadJobs() {
  S.jobs = await must(sb.from('jobs').select('id,job_no,status,published,created,spec->>assembly').order('created', { ascending: false }));
  drawJobs();
}
function drawJobs() {
  const t = $('q').value.toLowerCase();
  $('jobs').innerHTML = S.jobs.filter(j => j.job_no.toLowerCase().includes(t)).map(j =>
    `<div class="job ${S.cur && j.id == S.cur.id ? 'sel' : ''}" onclick="location.hash='job/${j.id}'"><span>${esc(j.job_no)} <span class="muted">${esc(j.assembly || '')}</span></span>
     <span class="tag ${j.published ? 'pub' : j.status}">${j.published ? 'published' : j.status}</span></div>`).join('') || '<i class="muted">none yet</i>';
}
$('q').oninput = drawJobs;

// ------------------------------------------------------------------ new job
$('go').onclick = async () => {
  const f = $('f').files[0]; if (!f) return alert('Choose a DXF file.');
  const b = $('go'); busy(b, true, 'reading…');
  try {
    const dxf = await f.arrayBuffer();
    const an = await Engine.analyze(dxf);
    const job_no = $('jn').value.trim() || an.job_numbers[0] || f.name.replace(/\.dxf$/i, '');
    const material = $('mat').value, thk = +$('thk').value || 25, notes = $('nt').value;
    const spec = await Engine.draft(an, job_no, material, thk, notes);
    const prev = await must(sb.from('jobs').select('id,spec,summary').eq('job_no', job_no));
    if (prev.length) {                                // same job number: this DXF becomes the next assembly of that job
      const asms = prev.map(r => +(String(r.spec?.assembly || 'A001').replace(/\D/g, '')) || 1);
      spec.assembly = 'A' + String(Math.max(...asms) + 1).padStart(3, '0');
      spec.pn_start = lastPn(prev);
      spec.title = spec.title || 'LINERS ASSEMBLY';
    }
    let id = safe(job_no), n = 1;
    while ((await must(sb.from('jobs').select('id').eq('id', id))).length) id = `${safe(job_no)}_v${++n}`;
    await must(sb.storage.from('jobs').upload(`${id}/input.dxf`, new Blob([dxf]), { upsert: true, contentType: 'application/dxf' }));
    await must(sb.from('jobs').insert({ id, job_no, material, thk, notes, status: 'draft', spec, mode: 'rules' }));
    await log(id, 'create', `uploaded ${f.name}: ${an.pieces_total} pieces, ${an.groups.length} part types`);
    S.dxf = dxf; S.an = an; S.dxfFor = id;
    $('f').value = ''; $('jn').value = ''; $('nt').value = '';
    await loadJobs(); location.hash = 'job/' + id;
  } catch (e) { fail(e); } finally { busy(b, false); }
};

function lastPn(rows) {                            // highest part number already used in the job (P005 -> 5)
  let m = 0;
  for (const r of rows) for (const p of (r.summary?.parts || [])) { const k = /-P(\d+)-/.exec(p.pn); if (k) m = Math.max(m, +k[1]); }
  for (const r of rows) if (!r.summary) m = Math.max(m, (r.spec?.pn_start || 0) + (r.spec?.parts?.length || 0));
  return m;
}

// ------------------------------------------------------------------ open a job
async function openJob(id) {
  const rows = await must(sb.from('jobs').select('*').eq('id', id));
  if (!rows.length) { $('view').innerHTML = '<div class="card">Job not found.</div>'; return; }
  S.cur = rows[0]; drawJobs();
  if (S.dxfFor !== id) {                          // fetch the DXF of this job
    $('view').innerHTML = '<div class="card"><span class="busy"></span> loading job…</div>';
    const blob = await must(sb.storage.from('jobs').download(`${id}/input.dxf`));
    S.dxf = await blob.arrayBuffer(); S.dxfFor = id; S.an = null;
  }
  if (!S.an) { await Engine.ready; S.an = await Engine.analyze(S.dxf); }
  S.urls = {};
  if (S.cur.summary) {
    const f = S.cur.summary.files, names = ['sheet1.png', 'sheet2.png', f.pdf, f.zip].filter(Boolean);
    const r = await must(sb.storage.from('jobs').createSignedUrls(names.map(n => `${id}/out/${n}`), 3600));
    r.forEach((x, i) => S.urls[names[i]] = x.signedUrl);
  }
  render();
}

// ------------------------------------------------------------------ job view
function render() {
  const j = S.cur, sp = j.spec, an = S.an, s = j.summary;
  const grp = Object.fromEntries(an.groups.map(g => [g.key, g]));
  const leaders = an.leaders.map((l, i) => `<option value="${i}">red leader ${i + 1}: ${l.tips.length} places${l.note ? ' – “' + esc(l.note.slice(0, 40)) + '”' : ''}</option>`).join('');
  let h = `<div class="card"><h3>${esc(j.job_no)} <span class="tag ${j.published ? 'pub' : j.status}">${j.published ? 'published' : j.status}</span></h3>
   <div class="muted">${esc(j.material)} · ${j.thk} mm · DXF: ${an.pieces_total} pieces, ${an.groups.length} part types, ${an.dims.length} dimensions, ${an.leaders.length} red weld leader group(s)${an.symmetric ? ', symmetric about the centreline' : ''}</div>
   ${an.texts.filter(t => !/E-\d{5}/i.test(t.text)).map(t => `<div class="chk info">DXF note: ${esc(t.text)}</div>`).join('')}
   ${an.warnings.map(w => `<div class="chk warn">${esc(w)}</div>`).join('')}</div>`;

  h += `<div class="card"><h3>1 · Confirm the job</h3>
   <div class="grid4"><div><label>Job number</label><input id="s_job" value="${esc(sp.job)}"></div><div><label>Assembly</label><input id="s_asm" value="${esc(sp.assembly)}"></div>
   <div><label>Material</label><input id="s_mat" value="${esc(sp.material)}"></div><div><label>Thickness (mm)</label><input id="s_thk" type="number" value="${sp.thk}"></div></div>
   <div class="grid4"><div style="grid-column:span 2"><label>Drawing title</label><input id="s_title" value="${esc(sp.title)}"></div><div><label>Product</label><input id="s_prod" value="${esc(sp.product || '')}"></div>
   <div><label>Part numbers start at</label><input id="s_pn" type="number" min="1" value="${(sp.pn_start || 0) + 1}" title="P001 for the first DXF of a job; later DXFs of the same job continue after the last number"></div></div>
   ${sp.pn_start ? `<div class="chk info">This DXF is assembly ${esc(sp.assembly)} of job ${esc(sp.job)}: part numbers continue from P${String(sp.pn_start + 1).padStart(3, '0')}.</div>` : ''}
   <h3 style="margin-top:14px">Parts (item order = list order)</h3><table><tr><th>#</th><th>Size in DXF</th><th>Qty</th><th>Name on drawing</th><th>Thk (blank = job)</th></tr>
   ${sp.parts.map((p, i) => { const g = grp[p.key] || {}; return `<tr><td>${i + 1}</td><td>${esc(p.key)}</td><td>${g.count ?? '?'}</td>
     <td><input data-p="${i}" data-f="name" value="${esc(p.name)}"></td><td style="width:90px"><input data-p="${i}" data-f="thk" type="number" value="${p.thk ?? ''}"></td></tr>`; }).join('')}</table>
   <h3 style="margin-top:14px">Welds</h3><table><tr><th>No.</th><th>Type</th><th>Size (mm)</th><th>Thk A</th><th>Thk B</th><th>Where</th><th>Label on drawing</th><th></th></tr>
   ${sp.welds.map((w, i) => `<tr><td>${w.id}</td>
     <td><select data-w="${i}" data-f="type"><option ${w.type == 'fillet' ? 'selected' : ''}>fillet</option><option ${w.type == 'plug' ? 'selected' : ''}>plug</option></select></td>
     <td style="width:80px"><input data-w="${i}" data-f="size" type="number" value="${w.size}"></td>
     <td style="width:70px"><input data-w="${i}" data-f="thk_a" type="number" value="${w.thk_a}"></td><td style="width:70px"><input data-w="${i}" data-f="thk_b" type="number" value="${w.thk_b ?? w.thk_a}"></td>
     <td><select data-w="${i}" data-f="leader_group"><option value="">typical (all parts)</option>${leaders}</select></td>
     <td><input data-w="${i}" data-f="label" value="${esc(w.label || '')}"></td><td><button class="x" onclick="delWeld(${i})" title="remove">✖</button></td></tr>`).join('')}</table>
   <div class="row"><button class="g" onclick="addWeld()">+ weld</button><span class="muted">Weld size comes from your notes. Preheat and WPS are looked up automatically (provisional VR WPS).</span></div>
   <label style="margin-top:10px">Extra notes on the drawing (one per line)</label><textarea id="s_notes" rows="2">${esc((sp.notes || []).join('\n'))}</textarea>
   <label>Open items (shown in the checks, not on the drawing)</label><textarea id="s_open" rows="2">${esc((sp.open_items || []).join('\n'))}</textarea>
   <div id="issues"></div>
   <div class="row"><button class="y" id="bld" onclick="build()">2 · Build drawings</button>
   <details style="flex:1"><summary class="muted">advanced: raw job spec</summary><textarea class="code" id="raw">${esc(JSON.stringify(sp, null, 2))}</textarea>
   <button class="g" onclick="useRaw()">Use this spec</button></details></div></div>`;

  if (s) {
    h += `<div class="card"><h3>3 · Check</h3>${s.checks.map(c => `<div class="chk ${c.level}">${esc(c.text)}</div>`).join('')}</div>
    <div class="card"><h3>Sheets</h3><img class="sheet" src="${S.urls['sheet1.png'] || ''}"><img class="sheet" src="${S.urls['sheet2.png'] || ''}">
     <div class="row"><a href="${S.urls[s.files.pdf] || '#'}" target="_blank"><button class="g">PDF</button></a><a href="${S.urls[s.files.zip] || '#'}"><button class="g">DXF sheets + labelled DXF (zip)</button></a>
     <button class="y" id="pub" onclick="publish(true)">4 · ${j.published ? 'Re-publish' : 'Publish'} to workshop</button>${j.published ? `<button class="g" onclick="publish(false)">Unpublish</button>` : ''}</div></div>
    <div class="card"><h3>Parts</h3><table><tr><th>#</th><th>Part no.</th><th>Description</th><th>Size</th><th>Qty</th></tr>${s.parts.map(p => `<tr><td>${p.item}</td><td>${p.pn}</td><td>${esc(p.desc)}</td><td>${p.size}</td><td>${p.qty}</td></tr>`).join('')}</table></div>
    <div class="card"><h3>Welds</h3><table><tr><th>No.</th><th>Type</th><th>Size</th><th>WPS</th><th>Preheat</th><th>Interpass</th></tr>${s.welds.map(w => `<tr><td>${w.id}</td><td>${w.type}</td><td>${w.size}</td><td>${w.wps}</td><td>${w.ph} °C</td><td>${w.ip} °C</td></tr>`).join('')}</table>
     <div class="muted">WPS values are provisional until HE confirms them.</div></div>`;
  }
  const att = j.attachments || [];
  h += `<div class="card"><h3>Extra PDFs for the workshop</h3>
   ${att.map((a, i) => `<div class="row" style="margin:2px 0"><a href="#" onclick="openAttach(${i});return false">📄 ${esc(a.name)}</a><span class="muted">${esc((a.added || '').slice(0, 10))}</span><button class="x" onclick="delAttach(${i})" title="remove">✖</button></div>`).join('') || '<div class="muted">None yet.</div>'}
   <div class="row"><input type="file" id="att" accept=".pdf,application/pdf" multiple style="width:auto;flex:1"><button class="g" id="attb" onclick="addAttach()">Upload</button></div>
   <div class="muted">Customer drawings, cut lists, inspection sheets… The workshop sees them. To add another DXF to this job, use <b>New job</b> with the same job number. on the job once it is published.</div></div>`;
  h += `<div class="card"><h3>Correction → lasting rule</h3><textarea id="cor" rows="2" placeholder="e.g. Liner bars are always named LINER BAR TOP / MIDDLE / BOTTOM"></textarea>
   <div class="row"><button class="g" onclick="saveRule()">Save as rule</button><span class="muted">Stored for every future job.</span></div></div>`;
  $('view').innerHTML = h;
  sp.welds.forEach((w, i) => { const el = document.querySelector(`select[data-w="${i}"][data-f="leader_group"]`); if (el) el.value = w.leader_group ?? ''; });
  document.querySelectorAll('#view [data-p],#view [data-w],#view #s_job,#view #s_thk,#view #s_mat,#view #s_pn').forEach(el => el.onchange = () => { readSpec(); check(); });
  check();
}

function readSpec() {
  const sp = S.cur.spec;
  sp.job = $('s_job').value.trim(); sp.assembly = $('s_asm').value.trim() || 'A001'; sp.material = $('s_mat').value.trim().toUpperCase();
  sp.thk = +$('s_thk').value; sp.title = $('s_title').value.trim(); sp.product = $('s_prod').value.trim(); sp.pn_start = Math.max(0, (+$('s_pn').value || 1) - 1);
  document.querySelectorAll('[data-p]').forEach(el => { const p = sp.parts[+el.dataset.p]; if (el.dataset.f === 'thk') { if (el.value) p.thk = +el.value; else delete p.thk; } else p[el.dataset.f] = el.value.trim(); });
  document.querySelectorAll('[data-w]').forEach(el => {
    const w = sp.welds[+el.dataset.w], f = el.dataset.f;
    if (f === 'leader_group') { if (el.value === '') delete w.leader_group; else w.leader_group = +el.value; }
    else w[f] = ['size', 'thk_a', 'thk_b'].includes(f) ? +el.value : el.value;
  });
  sp.notes = $('s_notes').value.split('\n').map(x => x.trim()).filter(Boolean);
  sp.open_items = $('s_open').value.split('\n').map(x => x.trim()).filter(Boolean);
  return sp;
}
async function check() {
  try { const iss = await Engine.validate(S.cur.spec, S.an);
    $('issues').innerHTML = iss.map(i => `<div class="chk ${i.level}">${esc(i.text)}</div>`).join('');
    $('bld').disabled = iss.some(i => i.level === 'error');
  } catch (e) { $('issues').innerHTML = `<div class="chk error">${esc(e.message)}</div>`; }
}
window.addWeld = () => { const sp = readSpec(); const id = Math.max(0, ...sp.welds.map(w => w.id)) + 1;
  sp.welds.push({ id, type: 'fillet', size: sp.welds[0]?.size || 8, thk_a: sp.thk, thk_b: sp.thk, wps_families: sp.welds[0]?.wps_families || ['VRWPS-046'], label: 'FILLET ALL AROUND' }); render(); };
window.delWeld = i => { const sp = readSpec(); sp.welds.splice(i, 1); sp.welds.forEach((w, k) => w.id = k + 1); render(); };
window.useRaw = () => { try { S.cur.spec = JSON.parse($('raw').value); render(); } catch (e) { alert('Not valid JSON: ' + e.message); } };

// ------------------------------------------------------------------ build + upload
window.build = async () => {
  const b = $('bld'); const sp = readSpec(); busy(b, true, 'building…');
  try {
    const t0 = Date.now();
    const { summary, files } = await Engine.build(S.dxf, sp);
    b.innerHTML = '<span class="busy"></span> saving…';
    const id = S.cur.id;
    await Promise.all(Object.entries(files).map(([n, bytes]) =>
      must(sb.storage.from('jobs').upload(`${id}/out/${n}`, new Blob([bytes], { type: ctype(n) }), { upsert: true, contentType: ctype(n) }))));
    await must(sb.from('jobs').update({ spec: sp, summary, status: 'built', job_no: sp.job, message: null }).eq('id', id));
    await log(id, 'build', `built in ${((Date.now() - t0) / 1000).toFixed(0)} s: ${summary.parts.length} parts, ${summary.welds.length} welds`);
    await loadJobs(); await openJob(id);
    document.querySelector('.card:nth-of-type(3)')?.scrollIntoView({ behavior: 'smooth' });
  } catch (e) { fail(e); busy(b, false); }
};

window.publish = async on => {
  const j = S.cur, s = j.summary, pub = `${s.assembly || 'A001'}_${s.files.pdf}`, path = `${safe(j.job_no)}/${j.pdf || pub}`;
  if (on && s.checks.some(c => c.level === 'error')) return alert('Fix the errors in the checks before publishing.');
  try {
    if (on) {
      const pdf = await must(sb.storage.from('jobs').download(`${j.id}/out/${s.files.pdf}`));
      if (j.pdf && j.pdf !== pub) await sb.storage.from('shop').remove([path]);
      await must(sb.storage.from('shop').upload(`${safe(j.job_no)}/${pub}`, pdf, { upsert: true, contentType: 'application/pdf' }));
      await must(sb.from('jobs').update({ published: true, published_at: new Date().toISOString(), parts: s.parts, pdf: pub }).eq('id', j.id));
    } else {
      await sb.storage.from('shop').remove([path]);
      await must(sb.from('jobs').update({ published: false }).eq('id', j.id));
    }
    await log(j.id, 'publish', on ? 'published to workshop' : 'unpublished');
    await loadJobs(); await openJob(j.id);
  } catch (e) { fail(e); }
};

// ------------------------------------------------------------------ extra PDFs (bucket shop, folder <job>/extra/)
const attPath = name => `${safe(S.cur.job_no)}/extra/${name}`;
window.addAttach = async () => {
  const fs = [...$('att').files]; if (!fs.length) return alert('Choose one or more PDF files.');
  const b = $('attb'); busy(b, true, 'uploading…');
  try {
    const att = [...(S.cur.attachments || [])];
    for (const f of fs) {
      if (!/\.pdf$/i.test(f.name)) { alert(f.name + ' is not a PDF, skipped. A DXF goes through New job with the same job number.'); continue; }
      const name = f.name.replace(/[^A-Za-z0-9 ._-]/g, '_');
      await must(sb.storage.from('shop').upload(attPath(name), f, { upsert: true, contentType: 'application/pdf' }));
      const k = att.findIndex(a => a.name === name), item = { name, path: attPath(name), added: new Date().toISOString() };
      k >= 0 ? att[k] = item : att.push(item);
    }
    await must(sb.from('jobs').update({ attachments: att }).eq('id', S.cur.id));
    await log(S.cur.id, 'attach', `added ${fs.map(f => f.name).join(', ')}`);
    await openJob(S.cur.id);
  } catch (e) { fail(e); busy(b, false); }
};
window.delAttach = async i => {
  const att = [...(S.cur.attachments || [])], a = att[i];
  if (!confirmRemove(a.name)) return;
  try {
    await sb.storage.from('shop').remove([a.path]); att.splice(i, 1);
    await must(sb.from('jobs').update({ attachments: att }).eq('id', S.cur.id));
    await log(S.cur.id, 'attach', `removed ${a.name}`); await openJob(S.cur.id);
  } catch (e) { fail(e); }
};
function confirmRemove(n) { const el = event && event.target; if (el && el.dataset.sure) return true; if (el) { el.dataset.sure = 1; el.textContent = 'remove?'; setTimeout(() => { el.textContent = '✖'; delete el.dataset.sure; }, 3000); } return false; }
window.openAttach = async i => {
  const { data, error } = await sb.storage.from('shop').createSignedUrl(S.cur.attachments[i].path, 3600);
  error ? fail(error) : window.open(data.signedUrl, '_blank');
};

window.saveRule = async () => {
  const t = $('cor').value.trim(); if (!t) return;
  try { const all = await must(sb.from('rules').select('id'));
    await must(sb.from('rules').insert({ id: 'R' + String(all.length + 1).padStart(3, '0'), text: t, source_job: S.cur?.id || '' }));
    $('cor').value = ''; alert('Saved.'); } catch (e) { fail(e); }
};

// ------------------------------------------------------------------ rules + users pages
async function rulesPage() {
  S.cur = null; drawJobs();
  const r = await must(sb.from('rules').select('*').order('id'));
  $('view').innerHTML = `<div class="card"><h3>Learned rules</h3>${r.map(x => `<div class="chk"><label style="display:inline"><input type="checkbox" style="width:auto" ${x.active ? 'checked' : ''}
    onchange="sb.from('rules').update({active:this.checked}).eq('id','${x.id}').then(()=>{})"> [${x.id}] ${esc(x.text)} <span class="muted">${esc(x.source_job || '')}</span></label></div>`).join('') || '<i class="muted">none yet</i>'}</div>`;
}
async function usersPage() {
  S.cur = null; drawJobs();
  const r = await must(sb.from('profiles').select('id,email,full_name,role').order('email'));
  $('view').innerHTML = `<div class="card"><h3>Users</h3><table><tr><th>User name / email</th><th>Name</th><th>Role</th><th>Password</th></tr>${r.map(u => `<tr><td>${esc(HE.userName(u.email))}</td>
    <td><input value="${esc(u.full_name || '')}" onchange="sb.from('profiles').update({full_name:this.value}).eq('id','${u.id}').then(()=>{})"></td>
    <td><select ${u.id === HE.me.id ? 'disabled' : ''} onchange="sb.from('profiles').update({role:this.value}).eq('id','${u.id}').then(r=>r.error&&alert(r.error.message))">
    ${['engineer', 'shop', 'disabled'].map(x => `<option ${x === u.role ? 'selected' : ''}>${x}</option>`).join('')}</select></td>
    <td><input type="password" placeholder="new password" autocomplete="new-password" id="pw_${u.id}" style="width:150px"> <button class="g" onclick="resetPw('${u.id}')">Set</button></td></tr>`).join('')}</table>
    <p class="muted"><b>shop</b> = workshop page only · <b>engineer</b> = everything · <b>disabled</b> = no access.<br>
    New user: Supabase dashboard → Authentication → Users → Add user → <i>Create new user</i>, email <code>username@${HE.DOMAIN}</code>, a password, tick <i>Auto Confirm User</i>. They log in with just the user name. New users start as <b>shop</b>.</p></div>`;
}
window.resetPw = async uid => {
  const el = $('pw_' + uid), pw = el.value;
  if (pw.length < 8) return alert('At least 8 characters.');
  const { error } = await sb.rpc('set_user_password', { uid, new_password: pw });
  el.value = ''; alert(error ? error.message : 'Password changed.');
};

// ------------------------------------------------------------------ routing
async function route() {
  const h = location.hash.slice(1);
  try {
    if (h.startsWith('job/')) await openJob(decodeURIComponent(h.slice(4)));
    else if (h === 'rules') await rulesPage();
    else if (h === 'users') await usersPage();
  } catch (e) { $('view').innerHTML = `<div class="card chk error">${esc(e.message)}</div>`; }
}
$('lo').onclick = e => { e.preventDefault(); HE.logout(); };
HE.init(['engineer']).then(async me => { $('who').textContent = me.email; await loadJobs(); window.onhashchange = route; route(); }).catch(e => { if (e.message !== 'no access') fail(e); });
