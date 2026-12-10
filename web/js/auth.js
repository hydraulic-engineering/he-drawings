// Login shared by the engineer page and the workshop page (Supabase Auth, email + password).
window.HE = (function () {
  const C = window.HE_CONFIG;
  const sb = window.supabase.createClient(C.supabaseUrl, C.supabaseAnonKey);
  let me = null;
  const DOMAIN = 'he-drawings.local';                 // username logins: <name>@he-drawings.local (no mailbox)
  const toEmail = u => (u = u.trim().toLowerCase()).includes('@') ? u : `${u}@${DOMAIN}`;
  const userName = e => String(e || '').endsWith('@' + DOMAIN) ? e.slice(0, -DOMAIN.length - 1) : e;
  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  function modal(html, onSubmit) {
    return new Promise(done => {
      const d = document.createElement('div');
      d.innerHTML = `<div class="ovl"><form class="box"><h3>Hydraulic Engineering</h3>${html}<div class="m"></div></form></div>`;
      document.body.appendChild(d);
      const f0 = d.querySelector('form');
      f0.querySelectorAll('.seg button').forEach(b => b.onclick = () => { f0.dataset.k = b.dataset.k; f0.querySelectorAll('.seg button').forEach(x => x.classList.toggle('on', x === b)); f0.e.focus(); });
      const seg = f0.querySelector(`.seg button[data-k="${sessionStorage.getItem('he_side') || here()}"]`); if (seg) seg.click();
      const f = f0, msg = (t, ok) => { f.querySelector('.m').textContent = t; f.querySelector('.m').style.color = ok ? '#2a7' : '#c22'; };
      f.onsubmit = async ev => { ev.preventDefault(); if (await onSubmit(f, msg, d)) { d.remove(); done(); } };
      const fg = f.querySelector('.fg');
      if (fg) fg.onclick = async ev => {
        ev.preventDefault();
        if (!f.e.value) return msg('Type your user name or email first.');
        if (!f.e.value.includes('@')) return msg('Ask the engineer to reset your password (Users page).');
        const { error } = await sb.auth.resetPasswordForEmail(f.e.value.trim(), { redirectTo: location.href.split('#')[0] });
        msg(error ? error.message : 'Reset email sent. Open the link in it.', !error);
      };
    });
  }
  const PAGES = { shop: 'shop.html', engineer: 'index.html' };
  const here = () => /shop\.html$/.test(location.pathname) ? 'shop' : 'engineer';
  const loginForm = () => modal(`<div class="seg"><button type=button data-k="shop">Workshop</button><button type=button data-k="engineer">Engineering</button></div>
      <input name=e type=text placeholder="User name or email" required autocomplete=username autocapitalize=none>
      <input name=p type=password placeholder="Password" required autocomplete=current-password><button>Log in</button>
      <a href="#" class="fg">Forgot password?</a>`,
    async (f, msg) => { const { error } = await sb.auth.signInWithPassword({ email: toEmail(f.e.value), password: f.p.value }); if (error) { msg(/invalid/i.test(error.message) ? 'Wrong user name or password.' : error.message); return false; }
      const want = f.dataset.k || here(); sessionStorage.setItem('he_side', want);
      if (want !== here()) { location.href = PAGES[want]; return false; } return true; });
  const passwordForm = () => modal(`<p>Choose your password</p><input name=p type=password minlength=8 placeholder="New password (min 8)" required autocomplete=new-password>
      <input name=q type=password minlength=8 placeholder="Repeat password" required autocomplete=new-password><button>Save password</button>`,
    async (f, msg) => { if (f.p.value !== f.q.value) { msg('The two passwords differ.'); return false; }
      const { error } = await sb.auth.updateUser({ password: f.p.value }); if (error) { msg(error.message); return false; } return true; });

  async function init(needRole) {
    const invite = /type=(invite|recovery|signup)/.test(location.hash);
    let { data } = await sb.auth.getSession();
    if (invite && data.session) { await passwordForm(); history.replaceState(null, '', location.pathname); }
    while (!(data = (await sb.auth.getSession()).data).session) await loginForm();
    const u = data.session.user;
    const { data: p } = await sb.from('profiles').select('role,full_name').eq('id', u.id).maybeSingle();
    me = { id: u.id, email: userName(u.email), role: p?.role || 'none', name: p?.full_name };
    if (needRole && !needRole.includes(me.role) && me.role === 'shop' && here() !== 'shop') { location.href = PAGES.shop; throw new Error('no access'); }
    if (needRole && !needRole.includes(me.role)) {
      document.body.innerHTML = `<div class="ovl"><div class="box"><h3>No access</h3><p>${esc(me.email)} has the role <b>${esc(me.role)}</b>.
        ${me.role === 'shop' ? 'Use the <a href="shop.html">workshop page</a>.' : 'Ask the engineer to give your account access.'}</p><button onclick="HE.logout()">Log out</button></div></div>`;
      throw new Error('no access');
    }
    return me;
  }
  async function logout() { await sb.auth.signOut(); location.href = location.pathname; }
  return { sb, init, logout, esc, userName, toEmail, DOMAIN, get me() { return me; } };
})();
