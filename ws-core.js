/* Medicare Workspace — core helpers. No innerHTML is ever used with data; all text goes through textContent. */
(function () {
  'use strict';
  const BOOT = JSON.parse(document.getElementById('ws-boot').textContent);
  const WS = window.WS = { boot: BOOT, user: BOOT.user, apps: BOOT.apps, csrf: BOOT.csrf, prefs: BOOT.prefs, unread: BOOT.unread,
                           registry: {}, windows: new Map(), z: 10 };
  const SVGNS = 'http://www.w3.org/2000/svg';

  /* ── DOM builder ─────────────────────────────────────────────────────── */
  WS.el = function el(tag, props, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v == null || v === false) continue;
      if (k === 'class') n.className = v;
      else if (k === 'text') n.textContent = v;
      else if (k === 'style' && typeof v === 'object') Object.assign(n.style, v);
      else if (k.startsWith('on') && typeof v === 'function') n.addEventListener(k.slice(2), v);
      else if (k === 'dataset') Object.assign(n.dataset, v);
      else n.setAttribute(k, v === true ? '' : v);
    }
    for (const kid of kids.flat()) if (kid != null && kid !== false) n.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    return n;
  };
  const el = WS.el;
  WS.clear = n => { while (n.firstChild) n.removeChild(n.firstChild); return n; };
  WS.svg = function (inner, cls) {                        // inner is trusted static markup from this file only
    const s = document.createElementNS(SVGNS, 'svg');
    s.setAttribute('viewBox', '0 0 24 24'); if (cls) s.setAttribute('class', cls);
    s.innerHTML = inner; return s;
  };

  /* ── icons (original glyphs; not vendor logos) ───────────────────────── */
  const T = (t, size) => `<text x="12" y="${size ? 17 : 17.2}" text-anchor="middle" font-size="${size || 15}">${t}</text>`;
  WS.ICONS = {
    dashboard: '<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>',
    users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.6-3.6 3.2-5.5 6.5-5.5s5.9 1.9 6.5 5.5"/><path d="M16 4.7a3.5 3.5 0 0 1 0 6.6M18 14.8c2 .6 3.2 2.3 3.5 5.2"/>',
    engineer: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4M9.5 8.5 7.5 10l2 1.5M14.5 8.5l2 1.5-2 1.5"/>',
    building: '<path d="M4 21V5a1 1 0 0 1 1-1h8a1 1 0 0 1 1 1v16M14 10h5a1 1 0 0 1 1 1v10M3 21h18M8 8h2M8 12h2M8 16h2"/>',
    apps: '<rect x="3.5" y="3.5" width="7" height="7" rx="1.8"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.8"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.8"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.8"/>',
    log: '<path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5M9 12h7M9 16h7"/>',
    gear: '<circle cx="12" cy="12" r="3"/><path d="M12 2.8v2.4M12 18.8v2.4M2.8 12h2.4M18.8 12h2.4M5.5 5.5l1.7 1.7M16.8 16.8l1.7 1.7M5.5 18.5l1.7-1.7M16.8 7.2l1.7-1.7"/>',
    vscode: '<path d="M16.5 3.5 7 12l9.5 8.5V3.5z"/><path d="M7 12 3.5 9.2M7 12l-3.5 2.8"/>',
    pycharm: '<rect x="3.5" y="3.5" width="17" height="17" rx="2.5"/>' + T('Py', 9.5).replace('y="17"', 'y="13.6"') + '<path d="M7 17.5h5"/>',
    github: '<path d="M9 19c-4 1.2-4-2-5.5-2.5M14.5 21.5v-3a2.6 2.6 0 0 0-.7-2c2.9-.3 6-1.4 6-6.4A5 5 0 0 0 18.4 6.5 4.7 4.7 0 0 0 18.3 3S17.1 2.6 14.5 4.3a12.3 12.3 0 0 0-6.4 0C5.5 2.6 4.3 3 4.3 3a4.7 4.7 0 0 0-.1 3.5A5 5 0 0 0 2.8 10c0 5 3.1 6.1 6 6.4a2.6 2.6 0 0 0-.7 2v3"/>',
    git: '<circle cx="6.5" cy="5.5" r="2.3"/><circle cx="6.5" cy="18.5" r="2.3"/><circle cx="17.5" cy="9" r="2.3"/><path d="M6.5 7.8v8.4M17.5 11.3c0 3.4-4 3.2-9 5"/>',
    replit: '<path d="M8 4h5.5v6H8zM13.5 10H19v6h-5.5zM8 10v10"/>',
    terminal: '<rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="m7 9 3 3-3 3M13 15h4"/>',
    book: '<path d="M4 4.5A2.5 2.5 0 0 1 6.5 2H20v17H6.5A2.5 2.5 0 0 0 4 21.5zM4 19.5A2.5 2.5 0 0 1 6.5 17H20"/>',
    teams: '<circle cx="9" cy="7" r="3"/><path d="M3 20v-3a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v3"/><circle cx="17.5" cy="8.5" r="2.2"/><path d="M17.5 13a3.5 3.5 0 0 1 3.5 3.5V19"/>',
    video: '<rect x="3" y="6" width="12.5" height="12" rx="2.5"/><path d="m15.5 10.5 5-3v9l-5-3"/>',
    mail: '<rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="m3.5 7 8.5 6.5L20.5 7"/>',
    meet: '<rect x="3" y="6.5" width="12" height="11" rx="2"/><path d="m15 10.5 5.5-3.5v10L15 13.5M6.5 12h5"/>',
    word: T('W'), excel: T('X'), powerpoint: T('P'), notion: T('N'),
    drive: '<path d="M8.5 4h7l5.5 9.5-3.5 6h-11L3 13.5z"/><path d="M8.5 4 14 13.5M15.5 4 10 13.5M6.5 19.5l3.5-6h11"/>',
    docs: '<path d="M6 3h8l5 5v13H6z"/><path d="M14 3v5h5M9 13h7M9 17h7"/>',
    sheets: '<rect x="4" y="3.5" width="16" height="17" rx="2"/><path d="M4 9.5h16M4 15h16M10 3.5v17"/>',
    calendar: '<rect x="3.5" y="5" width="17" height="15.5" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4"/>' + T('21', 7.5).replace('y="17"', 'y="18"'),
    chrome: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3.6"/><path d="M12 8.4h8.4M8.9 13.8 4.7 6.6M15.1 13.8l-4.2 7.2"/>',
    edge: '<path d="M20.5 13.5A8.5 8.5 0 1 1 12 3.5c3.7 0 6 2.4 6 5.3 0 2.5-2 3.8-4.5 3.8H8"/>',
    firefox: '<path d="M20.5 12.5A8.5 8.5 0 1 1 9 4.2c-.4 1.6.2 2.8 1.2 3.4C11 5.4 13 4 15 4.5c-.3 1.4.3 2.3 1.3 3 2.6 1.5 4.2 3.2 4.2 5z"/>',
    calculator: '<rect x="5" y="3" width="14" height="18" rx="2.5"/><rect x="8" y="6" width="8" height="3.5" rx=".8"/><path d="M8.5 13h.01M12 13h.01M15.5 13h.01M8.5 16.5h.01M12 16.5h.01M15.5 16.5h.01"/>',
    folder: '<path d="M3 6.5A2.5 2.5 0 0 1 5.5 4H10l2 2.5h6.5A2.5 2.5 0 0 1 21 9v8.5a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5z"/>',
    user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c.7-4.2 4-6.5 8-6.5s7.3 2.3 8 6.5"/>',
    help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.3a2.6 2.6 0 0 1 5 .9c0 1.7-2.5 2.2-2.5 3.8M12 17.2h.01"/>',
    globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/>',
    code: '<path d="m8 8-4.5 4L8 16M16 8l4.5 4L16 16M13.5 5l-3 14"/>',
    chat: '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3h11A2.5 2.5 0 0 1 20 5.5v8a2.5 2.5 0 0 1-2.5 2.5H11l-5 4v-4a2.5 2.5 0 0 1-2-2.5z"/>',
    chart: '<path d="M4 20V4M4 20h16M8 16v-5M12 16V8M16 16v-8"/>',
    shield: '<path d="M12 3 4.5 6v6c0 4.5 3.2 7.8 7.5 9 4.3-1.2 7.5-4.5 7.5-9V6z"/><path d="m9 12 2.2 2.2L15.5 10"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.8-3.8"/>',
    bell: '<path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15zM10 21h4"/>',
    wifi: '<path d="M2.5 9a15 15 0 0 1 19 0M5.5 12.5a10.5 10.5 0 0 1 13 0M8.7 16a6 6 0 0 1 6.6 0M12 19.5h.01"/>',
    sound: '<path d="M11 5 6 9H3v6h3l5 4zM15.5 9a4 4 0 0 1 0 6M18.5 6.5a8 8 0 0 1 0 11"/>',
    battery: '<rect x="2.5" y="7" width="16" height="10" rx="2.5"/><path d="M21 10.5v3M5.5 10v4M9 10v4M12.5 10v4"/>',
    moon: '<path d="M20 14.5A8.5 8.5 0 1 1 9.5 4a7 7 0 0 0 10.5 10.5z"/>', sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M5.3 18.7l1.8-1.8M16.9 7.1l1.8-1.8"/>',
    refresh: '<path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"/>', power: '<path d="M12 3v9M6.3 6.8a8 8 0 1 0 11.4 0"/>',
    external: '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>', download: '<path d="M12 4v11M7 11l5 5 5-5M4 20h16"/>',
    plus: '<path d="M12 5v14M5 12h14"/>', grid: '<rect x="4" y="4" width="6" height="6" rx="1.2"/><rect x="14" y="4" width="6" height="6" rx="1.2"/><rect x="4" y="14" width="6" height="6" rx="1.2"/><rect x="14" y="14" width="6" height="6" rx="1.2"/>',
    lock: '<rect x="5" y="10.5" width="14" height="10" rx="2.2"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/>',
  };
  WS.WIN_ICONS = {
    min: '<g transform="scale(2)"><path d="M2 6h8"/></g>', max: '<g transform="scale(2)"><rect x="2.2" y="2.2" width="7.6" height="7.6" rx="1"/></g>',
    restore: '<g transform="scale(2)"><rect x="2.2" y="3.8" width="6" height="6" rx="1"/><path d="M4 3.8V2.6A.6.6 0 0 1 4.6 2h4.8a.6.6 0 0 1 .6.6v4.8a.6.6 0 0 1-.6.6H8.2"/></g>', close: '<g transform="scale(2)"><path d="m2.2 2.2 7.6 7.6M9.8 2.2 2.2 9.8"/></g>',
  };
  WS.icon = (key, cls) => WS.svg(WS.ICONS[key] || WS.ICONS.apps, cls || 'ic');
  WS.tile = function (app, size) {
    const t = el('span', { class: 'tile s' + (size || 44) }); t.style.setProperty('--c', /^#[0-9a-fA-F]{6}$/.test(app.color) ? app.color : '#2563eb');
    t.append(WS.icon(app.icon)); return t;
  };
  WS.avatar = function (user, size) {
    if (user.avatar_url) return el('img', { class: 'avatar s' + size, src: user.avatar_url, alt: '' });
    const initials = (user.full_name || '?').split(/\s+/).map(w => w[0]).slice(0, 2).join('').toUpperCase();
    return el('span', { class: 'avatar s' + size, text: initials });
  };

  /* ── API client ──────────────────────────────────────────────────────── */
  WS.api = async function (method, url, data) {
    const opts = { method, headers: { 'X-CSRF-Token': WS.csrf }, credentials: 'same-origin' };
    if (data instanceof FormData) opts.body = data;
    else if (data !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(data); }
    let res;
    try { res = await fetch('/workspace/api' + url, opts); } catch (e) { throw new Error('Cannot reach the server. Check your connection.'); }
    let json = {};
    try { json = await res.json(); } catch (e) { /* non-JSON */ }
    if (res.status === 401) { location.href = '/workspace/login'; throw new Error('Session ended. Please sign in again.'); }
    if (res.status === 403 && json.code === 'password_change_required') { WS.forcePasswordChange && WS.forcePasswordChange(); }
    if (!res.ok) throw new Error(json.error || ('Request failed (' + res.status + ').'));
    return json;
  };
  WS.get = u => WS.api('GET', u); WS.post = (u, d) => WS.api('POST', u, d || {}); WS.put = (u, d) => WS.api('PUT', u, d); WS.del = u => WS.api('DELETE', u);

  /* ── feedback ────────────────────────────────────────────────────────── */
  WS.toast = function (msg, kind) {
    const host = document.getElementById('toasts'); if (!host) return;
    const t = el('div', { class: 'toast ' + (kind || ''), role: 'status', text: msg }); host.append(t);
    setTimeout(() => { t.style.opacity = '0'; t.style.transition = 'opacity .3s'; setTimeout(() => t.remove(), 320); }, 4200);
  };
  WS.err = e => WS.toast(e.message || String(e), 'err');
  WS.dialog = function ({ title, body, actions, wide, dismissable = true }) {
    const scrim = el('div', { class: 'scrim' });
    const close = () => scrim.remove();
    const foot = el('footer');
    (actions || [{ label: 'Close', primary: true }]).forEach(a => {
      const b = el('button', { class: 'btn' + (a.primary ? ' btn-primary' : '') + (a.danger ? ' btn-danger' : ''), type: 'button', text: a.label });
      b.addEventListener('click', async () => {
        if (!a.onClick) return close();
        b.disabled = true; let keep = false;
        try { keep = (await a.onClick(close)) === false; } catch (e) { WS.err(e); keep = true; }
        b.disabled = false; if (!keep) close();
      });
      foot.append(b);
    });
    const d = el('div', { class: 'dialog' + (wide ? ' wide' : ''), role: 'dialog', 'aria-modal': 'true', 'aria-label': title }, el('header', { text: title }), el('div', { class: 'dbody' }, body), foot);
    scrim.append(d);
    if (dismissable) scrim.addEventListener('mousedown', e => { if (e.target === scrim) close(); });
    scrim.addEventListener('keydown', e => { if (e.key === 'Escape' && dismissable) close(); });
    document.getElementById('desktop').append(scrim);
    const first = d.querySelector('input,select,textarea'); (first || d.querySelector('button')).focus({ preventScroll: true });
    return { close, el: d };
  };
  WS.confirm = (title, text, label, danger) => new Promise(res => {
    WS.dialog({ title, body: el('p', { text, style: { margin: '4px 0 8px', lineHeight: '1.5' } }),
      actions: [{ label: 'Cancel', onClick: () => res(false) }, { label: label || 'Confirm', primary: !danger, danger, onClick: () => res(true) }] });
  });

  /* ── formatting ──────────────────────────────────────────────────────── */
  WS.fmtDate = s => { if (!s) return '—'; const d = new Date(s.includes('T') || s.length > 10 ? s.replace(' ', 'T') + (s.length > 10 ? 'Z' : '') : s + 'T00:00:00'); return isNaN(d) ? s : d.toLocaleDateString(undefined, { day: '2-digit', month: 'short', year: 'numeric' }); };
  WS.fmtDateTime = s => { if (!s) return 'Never'; const d = new Date(s.replace(' ', 'T') + 'Z'); return isNaN(d) ? s : d.toLocaleString(undefined, { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }); };
  WS.fmtSize = n => n < 1024 ? n + ' B' : n < 1048576 ? (n / 1024).toFixed(1) + ' KB' : (n / 1048576).toFixed(1) + ' MB';
  WS.isAdmin = () => WS.user.role === 'admin';
  WS.isDesktop = /MedicareDesktop\//.test(navigator.userAgent);   // set by the Windows app's user agent; never used for authorisation
  WS.safeUrl = u => { try { const x = new URL(u); return (x.protocol === 'https:' || x.protocol === 'http:') ? x.href : null; } catch (e) { return null; } };
  WS.openExternal = u => { const s = WS.safeUrl(u); if (!s) return WS.toast('Blocked an unsafe address.', 'err'); window.open(s, '_blank', 'noopener,noreferrer'); };
  WS.field = function (label, input, hint) { return el('label', { class: 'field' }, el('span', { text: label }), input, hint ? el('small', { text: hint }) : null); };
})();
