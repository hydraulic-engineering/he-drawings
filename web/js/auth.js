// Login shared by the engineer page and the workshop page (Supabase Auth, email + password).
window.HE = (function () {
  const C = window.HE_CONFIG;
  const sb = window.supabase.createClient(C.supabaseUrl, C.supabaseAnonKey);
  let me = null;
  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  function modal(html, onSubmit) {
    return new Promise(done => {
      const d = document.createElement('div');
      d.innerHTML = `<div class="ovl"><form class="box"><h3>Hydraulic Engineering</h3>${html}<div class="m"></div></form></div>`;
      document.body.appendChild(d);
      const f = d.querySelector('form'), msg = (t, ok) => { f.querySelector('.m').textContent = t; f.querySelector('.m').style.color = ok ? '#2a7' : '#c22'; };
      f.onsubmit = async ev => { ev.preventDefault(); if (await onSubmit(f, msg, d)) { d.remove(); done(); } };
      const fg = f.querySelector('.fg');
      if (fg) fg.onclick = async ev => {
        ev.preventDefault();
        if (!f.e.value) return msg('Type your email first.');
        const { error } = await sb.auth.resetPasswordForEmail(f.e.value, { redirectTo: location.href.split('#')[0] });
        msg(error ? error.message : 'Reset email sent. Open the link in it.', !error);
      };
    });
  }
  const loginForm = () => modal(`<p>Log in</p><input name=e type=email placeholder="Email" required autocomplete=username>
      <input name=p type=password placeholder="Password" required autocomplete=current-password><button>Log in</button>
      <a href="#" class="fg">Forgot password? Send me a reset email</a>`,
    async (f, msg) => { const { error } = await sb.auth.signInWithPassword({ email: f.e.value.trim(), password: f.p.value }); if (error) { msg(error.message); return false; } return true; });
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
    me = { id: u.id, email: u.email, role: p?.role || 'none', name: p?.full_name };
    if (needRole && !needRole.includes(me.role)) {
      document.body.innerHTML = `<div class="ovl"><div class="box"><h3>No access</h3><p>${esc(me.email)} has the role <b>${esc(me.role)}</b>.
        ${me.role === 'shop' ? 'Use the <a href="shop.html">workshop page</a>.' : 'Ask the engineer to give your account access.'}</p><button onclick="HE.logout()">Log out</button></div></div>`;
      throw new Error('no access');
    }
    return me;
  }
  async function logout() { await sb.auth.signOut(); location.href = location.pathname; }
  return { sb, init, logout, esc, get me() { return me; } };
})();
