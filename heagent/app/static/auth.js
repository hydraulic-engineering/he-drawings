// Shared login for the engineer page and the workshop page.
// Supabase mode: email + password via Supabase Auth, token sent as Bearer. Local mode: optional PIN.
window.HE = (function () {
  let cfg = null, sb = null, PIN = sessionStorage.getItem('pin') || '';
  async function init() {
    cfg = await (await fetch('/api/public-config')).json();
    if (cfg.auth === 'supabase') {
      await new Promise((ok, bad) => { const s = document.createElement('script'); s.src = 'https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2'; s.onload = ok; s.onerror = bad; document.head.appendChild(s); });
      sb = window.supabase.createClient(cfg.supabase_url, cfg.anon_key);
      const isInvite = /type=(invite|recovery)/.test(location.hash);
      const { data } = await sb.auth.getSession();
      if (isInvite && data.session) { await passwordForm(); history.replaceState(null, '', location.pathname); }
      else if (!data.session) { await loginForm(); }
    }
    return cfg;
  }
  function loginForm(msg) {
    return new Promise(done => {
      const d = document.createElement('div');
      d.id = 'login';
      d.innerHTML = `<div style="position:fixed;inset:0;background:#222d;display:flex;align-items:center;justify-content:center;z-index:9">
        <form style="background:#fff;padding:22px;border-radius:8px;width:320px;font:15px system-ui">
        <h3 style="margin:0 0 4px">Hydraulic Engineering</h3><p style="margin:0 0 12px;color:#666">Log in</p>
        <input name=e type=email placeholder="Email" required style="width:100%;padding:8px;margin:4px 0">
        <input name=p type=password placeholder="Password" required style="width:100%;padding:8px;margin:4px 0">
        <div class=m style="color:#c22;font-size:13px;min-height:18px">${msg || ''}</div>
        <button style="width:100%;padding:9px;background:#f2c200;border:0;border-radius:4px;font-weight:600;cursor:pointer">Log in</button>
        <a href="#" class=fg style="display:block;margin-top:10px;font-size:13px;color:#555">Forgot password? Send me a reset email</a></form></div>`;
      document.body.appendChild(d);
      d.querySelector('.fg').onclick = async ev => {
        ev.preventDefault(); const f = d.querySelector('form');
        if (!f.e.value) { f.querySelector('.m').textContent = 'Type your email first.'; return; }
        await forgot(f.e.value); f.querySelector('.m').style.color = '#2a7'; f.querySelector('.m').textContent = 'Reset email sent.';
      };
      d.querySelector('form').onsubmit = async ev => {
        ev.preventDefault();
        const f = ev.target, { error } = await sb.auth.signInWithPassword({ email: f.e.value, password: f.p.value });
        if (error) { f.querySelector('.m').textContent = error.message; return; }
        d.remove(); done();
      };
    });
  }
  function passwordForm() {
    // invitation / reset link from the Supabase email: the person chooses their own password here
    return new Promise(done => {
      const d = document.createElement('div');
      d.innerHTML = `<div style="position:fixed;inset:0;background:#222d;display:flex;align-items:center;justify-content:center;z-index:9">
        <form style="background:#fff;padding:22px;border-radius:8px;width:320px;font:15px system-ui">
        <h3 style="margin:0 0 4px">Hydraulic Engineering</h3><p style="margin:0 0 12px;color:#666">Choose your password</p>
        <input name=p type=password minlength=8 placeholder="New password (min 8)" required style="width:100%;padding:8px;margin:4px 0">
        <input name=q type=password minlength=8 placeholder="Repeat password" required style="width:100%;padding:8px;margin:4px 0">
        <div class=m style="color:#c22;font-size:13px;min-height:18px"></div>
        <button style="width:100%;padding:9px;background:#f2c200;border:0;border-radius:4px;font-weight:600;cursor:pointer">Save password</button></form></div>`;
      document.body.appendChild(d);
      d.querySelector('form').onsubmit = async ev => {
        ev.preventDefault(); const f = ev.target;
        if (f.p.value !== f.q.value) { f.querySelector('.m').textContent = 'The two passwords differ.'; return; }
        const { error } = await sb.auth.updateUser({ password: f.p.value });
        if (error) { f.querySelector('.m').textContent = error.message; return; }
        d.remove(); done();
      };
    });
  }
  async function forgot(email) { return sb.auth.resetPasswordForEmail(email, { redirectTo: location.origin + location.pathname }); }
  async function headers() {
    if (cfg.auth === 'supabase') { const { data } = await sb.auth.getSession(); return data.session ? { Authorization: 'Bearer ' + data.session.access_token } : {}; }
    return PIN ? { 'x-pin': PIN } : {};
  }
  async function api(path, opt = {}) {
    opt.headers = Object.assign(await headers(), opt.headers || {});
    const r = await fetch(path, opt);
    if (r.status === 401) {
      if (cfg.auth === 'supabase') { await loginForm('Please log in.'); return api(path, opt); }
      PIN = prompt('Engineer PIN') || ''; sessionStorage.setItem('pin', PIN);
      document.cookie = 'pin=' + encodeURIComponent(PIN) + ';path=/;SameSite=Strict';
      return api(path, opt);
    }
    if (!r.ok) { let t = await r.text(); try { t = JSON.parse(t).detail || t } catch (e) {} throw new Error(t); }
    return r.json();
  }
  async function logout() { if (sb) await sb.auth.signOut(); sessionStorage.clear(); location.reload(); }
  return { init, api, logout, get cfg() { return cfg; } };
})();
