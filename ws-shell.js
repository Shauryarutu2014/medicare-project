/* Medicare Workspace — window manager, taskbar, flyouts, notifications, context menu. */
(function () {
  'use strict';
  const WS = window.WS, el = WS.el, $ = id => document.getElementById(id);
  const isNarrow = () => window.innerWidth < 760;

  /* ── theme ───────────────────────────────────────────────────────────── */
  WS.setTheme = function (theme, save = true) {
    document.documentElement.dataset.theme = theme; WS.prefs.theme = theme;
    if (save) WS.put('/prefs', { theme }).catch(WS.err);
    WS.refreshQuick && WS.refreshQuick();
  };
  WS.toggleTheme = () => WS.setTheme(WS.prefs.theme === 'dark' ? 'light' : 'dark');

  /* ── window manager ──────────────────────────────────────────────────── */
  let cascade = 0;
  WS.focusWindow = function (w) {
    if (!w || w.el.dataset.closing) return;
    WS.windows.forEach(x => x.el.classList.add('inactive'));
    w.el.classList.remove('inactive', 'min'); w.el.style.zIndex = ++WS.z; WS.active = w; WS.renderTaskbar();
  };
  WS.openWindow = function ({ id, app, title, build, w = 760, h = 520 }) {
    const existing = WS.windows.get(id);
    if (existing) { existing.el.classList.remove('min'); WS.focusWindow(existing); return existing; }
    if (WS.windows.size >= 14) { WS.toast('Too many windows are open. Close one first.', 'err'); return null; }
    const area = $('windows'), maxW = area.clientWidth - 16, maxH = area.clientHeight - 8;
    const width = Math.min(w, maxW), height = Math.min(h, maxH);
    const off = (cascade++ % 8) * 28;
    const left = Math.max(8, Math.min(60 + off, maxW - width)), top = Math.max(8, Math.min(30 + off, maxH - height));
    const win = el('section', { class: 'win', role: 'dialog', 'aria-label': title, style: { left: left + 'px', top: top + 'px', width: width + 'px', height: height + 'px', zIndex: ++WS.z } });
    const maxBtn = el('button', { class: 'wctl', 'aria-label': 'Maximise', title: 'Maximise' }, WS.svg(WS.WIN_ICONS.max));
    const rec = { id, el: win, app, title, onClose: null, maxBtn };
    const setMax = on => { win.classList.toggle('max', on); WS.clear(maxBtn).append(WS.svg(on ? WS.WIN_ICONS.restore : WS.WIN_ICONS.max)); maxBtn.title = on ? 'Restore' : 'Maximise'; maxBtn.setAttribute('aria-label', maxBtn.title); };
    rec.toggleMax = () => setMax(!win.classList.contains('max'));
    rec.close = () => {
      if (rec.onClose && rec.onClose() === false) return;
      win.classList.add('closing'); win.dataset.closing = '1'; WS.windows.delete(id);
      setTimeout(() => win.remove(), 170); if (WS.active === rec) WS.active = null; WS.renderTaskbar();
    };
    rec.minimise = () => { win.classList.add('min', 'inactive'); WS.renderTaskbar(); };
    const bar = el('div', { class: 'titlebar' },
      app ? WS.tile(app, 20) : null, el('span', { class: 'ttl', text: title }),
      el('button', { class: 'wctl', 'aria-label': 'Minimise', title: 'Minimise', onclick: e => { e.stopPropagation(); rec.minimise(); } }, WS.svg(WS.WIN_ICONS.min)),
      (maxBtn.addEventListener('click', e => { e.stopPropagation(); rec.toggleMax(); }), maxBtn),
      el('button', { class: 'wctl close', 'aria-label': 'Close', title: 'Close', onclick: e => { e.stopPropagation(); rec.close(); } }, WS.svg(WS.WIN_ICONS.close)));
    const content = el('div', { class: 'wbody' }); win.append(bar, content);
    $('windows').append(win); WS.windows.set(id, rec);
    // focus + drag
    win.addEventListener('pointerdown', () => WS.focusWindow(rec), true);
    bar.addEventListener('dblclick', rec.toggleMax);
    bar.addEventListener('pointerdown', e => {
      if (e.target.closest('.wctl') || win.classList.contains('max') || e.button !== 0) return;
      const sx = e.clientX, sy = e.clientY, ox = win.offsetLeft, oy = win.offsetTop; bar.setPointerCapture(e.pointerId);
      const move = ev => { win.style.left = Math.max(-width + 120, Math.min(ox + ev.clientX - sx, area.clientWidth - 80)) + 'px'; win.style.top = Math.max(0, Math.min(oy + ev.clientY - sy, area.clientHeight - 40)) + 'px'; };
      const up = () => { bar.removeEventListener('pointermove', move); bar.removeEventListener('pointerup', up); };
      bar.addEventListener('pointermove', move); bar.addEventListener('pointerup', up);
    });
    try { content.append(build(rec, content)); } catch (e) { console.error(e); content.append(el('div', { class: 'empty', text: 'This application failed to load.' })); }
    if (isNarrow()) setMax(true);
    WS.focusWindow(rec); return rec;
  };

  /* ── launching ───────────────────────────────────────────────────────── */
  WS.launch = function (app, opts) {
    opts = opts || {};
    WS.closeFlyouts();
    if (!opts.noRecent) {
      WS.post('/recents', { slug: app.slug }).then(r => { WS.prefs.recents = r.recents; WS.renderStart && WS.renderStart(); }).catch(() => {});
    }
    if (app.kind === 'web') { if (!app.url) return WS.toast('No address is configured for ' + app.name, 'err'); WS.openExternal(app.url); return WS.toast(WS.isDesktop ? 'Opening ' + app.name + ' in the Medicare browser window' : 'Opening ' + app.name + ' in a new browser tab', 'ok'); }
    if (app.kind === 'local') return WS.openWindow({ id: 'app:' + app.slug, app, title: app.name, w: 560, h: 480, build: () => WS.buildLauncher(app) });
    const reg = WS.registry[app.slug];
    if (!reg) return WS.toast(app.name + ' is not available in this build.', 'err');
    return WS.openWindow({ id: 'app:' + app.slug, app, title: app.name, w: reg.w, h: reg.h, build: (win, host) => reg.build(app, win, host) });
  };
  WS.launchSlug = slug => { const a = WS.apps.find(x => x.slug === slug); if (a) WS.launch(a); return a; };
  WS.register = (slug, w, h, build) => { WS.registry[slug] = { w, h, build }; };

  /* ── taskbar ─────────────────────────────────────────────────────────── */
  WS.renderTaskbar = function () {
    const host = $('tb-apps'); if (!host) return; WS.clear(host);
    const shown = new Map();
    WS.apps.filter(a => a.pinned).forEach(a => shown.set(a.slug, a));
    WS.windows.forEach(w => { if (w.app) shown.set(w.app.slug, w.app); });
    shown.forEach(app => {
      const rec = WS.windows.get('app:' + app.slug);
      const btn = el('button', { class: 'tbtn' + (rec ? ' open' : '') + (rec && WS.active === rec && !rec.el.classList.contains('min') ? ' active' : ''), title: app.name, 'aria-label': app.name },
        WS.tile(app, 32));
      btn.addEventListener('click', () => {
        if (!rec) return WS.launch(app);
        if (rec.el.classList.contains('min') || WS.active !== rec) WS.focusWindow(rec); else rec.minimise();
      });
      btn.addEventListener('contextmenu', e => { e.preventDefault(); e.stopPropagation(); WS.appMenu(app, e.clientX, e.clientY, rec); });
      host.append(btn);
    });
  };

  /* ── flyouts ─────────────────────────────────────────────────────────── */
  const FLY = ['startmenu', 'notifpanel', 'acctmenu', 'ctxmenu'];
  WS.closeFlyouts = function (except) { FLY.forEach(id => { if (id !== except) { const n = $(id); n && n.classList.remove('show'); } }); document.querySelector('[data-fly].active') && document.querySelectorAll('[data-fly]').forEach(b => b.classList.toggle('active', b.dataset.fly === except)); };
  WS.toggleFlyout = function (id, onOpen) {
    const n = $(id), open = !n.classList.contains('show');
    WS.closeFlyouts(open ? id : null);
    n.classList.toggle('show', open);
    document.querySelectorAll('[data-fly]').forEach(b => b.classList.toggle('active', open && b.dataset.fly === id));
    if (open && onOpen) onOpen(n);
  };
  document.addEventListener('pointerdown', e => {
    if (e.target.closest('.flyout') || e.target.closest('[data-fly]')) return;
    WS.closeFlyouts();
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') WS.closeFlyouts(); });

  /* ── context menus ───────────────────────────────────────────────────── */
  WS.showMenu = function (x, y, items) {
    const m = $('ctxmenu'); WS.clear(m);
    items.forEach(it => {
      if (it === '-') return m.append(el('div', { class: 'menu-sep' }));
      m.append(el('button', { class: 'menu-item' + (it.danger ? ' danger' : ''), disabled: it.disabled, onclick: () => { WS.closeFlyouts(); it.run(); } }, it.label));
    });
    WS.closeFlyouts('ctxmenu'); m.classList.add('show');
    const r = m.getBoundingClientRect(), W = window.innerWidth, H = window.innerHeight;
    m.style.left = Math.max(4, Math.min(x, W - r.width - 6)) + 'px'; m.style.top = Math.max(4, Math.min(y, H - r.height - 60)) + 'px';
  };
  WS.appMenu = function (app, x, y, rec) {
    const items = [{ label: rec ? 'Show window' : 'Open', run: () => WS.launch(app) }];
    if (rec) items.push({ label: 'Close window', run: () => rec.close() });
    if (app.kind !== 'builtin' && app.url) items.push({ label: 'Open official website', run: () => WS.openExternal(app.url) });
    if (app.kind === 'local' && app.download_url) items.push({ label: 'Open official download page', run: () => WS.openExternal(app.download_url) });
    WS.showMenu(x, y, items);
  };

  /* ── notification centre ─────────────────────────────────────────────── */
  WS.setUnread = function (n) {
    WS.unread = n; const b = $('notif-badge'); if (!b) return;
    b.textContent = n > 9 ? '9+' : String(n); b.style.display = n ? 'grid' : 'none';
  };
  WS.pollNotifications = async function () {
    try { const r = await WS.get('/notifications'); WS.setUnread(r.items.filter(i => !i.read).length); return r.items; } catch (e) { return []; }
  };
  WS.refreshQuick = function () {
    const q = $('qs-theme'); if (q) { q.classList.toggle('on', WS.prefs.theme === 'dark'); q.lastChild.textContent = WS.prefs.theme === 'dark' ? 'Dark mode' : 'Light mode'; }
    const n = $('qs-net'); if (n) { n.classList.toggle('on', navigator.onLine); n.lastChild.textContent = navigator.onLine ? 'Online' : 'Offline'; }
  };
  WS.buildNotifPanel = function (panel) {
    const list = el('div', { class: 'np-list' }, el('div', { class: 'empty', text: 'Loading…' }));
    WS.clear(panel).append(
      el('div', { class: 'np-head' }, el('span', { text: 'Notifications' }), el('button', { class: 'btn btn-sm', text: 'Mark all read', onclick: async () => { await WS.post('/notifications/read').catch(WS.err); WS.setUnread(0); list.querySelectorAll('.unread').forEach(n => n.classList.remove('unread')); } })),
      list,
      el('div', { class: 'np-quick' },
        el('button', { class: 'qs', id: 'qs-theme', onclick: () => WS.toggleTheme() }, WS.icon('moon'), el('span', { text: 'Dark mode' })),
        el('button', { class: 'qs', id: 'qs-net', title: 'Reflects your browser connection status' }, WS.icon('wifi'), el('span', { text: 'Online' })),
        el('button', { class: 'qs', onclick: () => WS.toggleFullscreen() }, WS.icon('grid'), el('span', { text: 'Full screen' }))));
    WS.refreshQuick();
    WS.pollNotifications().then(items => {
      WS.clear(list);
      if (!items.length) return list.append(el('div', { class: 'empty', text: 'You have no notifications.' }));
      items.forEach(i => list.append(el('div', { class: 'np-item' + (i.read ? '' : ' unread') }, el('b', { text: i.title }), i.body ? el('p', { text: i.body }) : null, el('time', { text: WS.fmtDateTime(i.created_at) }))));
    });
  };
  WS.toggleFullscreen = () => { if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen && document.documentElement.requestFullscreen().catch(() => WS.toast('Full screen was blocked by the browser.', 'err')); };

  /* ── account menu & session ──────────────────────────────────────────── */
  WS.signOut = async function () {
    try { await fetch('/workspace/logout', { method: 'POST', headers: { 'X-CSRF-Token': WS.csrf }, credentials: 'same-origin' }); } catch (e) { /* ignore */ }
    location.href = '/workspace/login';
  };
  WS.buildAcctMenu = function (m) {
    const u = WS.user;
    WS.clear(m).append(
      el('div', { class: 'menu-head' }, WS.avatar(u, 40), el('div', null, el('b', { text: u.full_name }), el('small', { text: u.employee_id + ' · ' + (u.role === 'admin' ? 'Administrator' : 'Engineer') }))),
      el('div', { class: 'menu-sep' }),
      el('button', { class: 'menu-item', onclick: () => { WS.closeFlyouts(); WS.launchSlug('profile'); } }, 'My profile'),
      el('button', { class: 'menu-item', onclick: () => { WS.closeFlyouts(); WS.launchSlug('settings'); } }, 'Settings'),
      el('button', { class: 'menu-item', onclick: () => { WS.toggleTheme(); WS.closeFlyouts(); } }, 'Switch to ' + (WS.prefs.theme === 'dark' ? 'light' : 'dark') + ' theme'),
      el('div', { class: 'menu-sep' }),
      el('button', { class: 'menu-item danger', onclick: WS.signOut }, 'Sign out'));
  };

  WS.forcePasswordChange = function () {
    if (WS._forcing) return; WS._forcing = true;
    const n1 = el('input', { class: 'input', type: 'password', autocomplete: 'new-password', name: 'ws-new-password', maxlength: 128 });
    const n2 = el('input', { class: 'input', type: 'password', autocomplete: 'new-password', name: 'ws-repeat-password', maxlength: 128 });
    const msg = el('div', { class: 'errtext', role: 'alert' });
    WS.dialog({ title: 'Set a new password', dismissable: false,
      body: el('div', null, el('p', { class: 'muted', text: 'You signed in with a temporary password issued by an administrator. Choose your own password to continue.', style: { marginTop: 0 } }),
        WS.field('New password', n1, 'At least 12 characters, with letters and numbers. Do not include your name or email.'), WS.field('Repeat new password', n2), msg),
      actions: [{ label: 'Sign out', onClick: () => { WS.signOut(); return false; } },
        { label: 'Change password', primary: true, onClick: async () => {
          msg.textContent = '';
          if (n1.value !== n2.value) { msg.textContent = 'The two passwords do not match.'; return false; }
          try { await WS.post('/me/password', { new: n1.value }); } catch (e) { msg.textContent = e.message; return false; }
          WS.user.must_change_password = false; WS._forcing = false; WS.toast('Password updated. Welcome to Medicare Workspace.', 'ok');
        } }] });
  };

  /* ── clock & tray ────────────────────────────────────────────────────── */
  WS.tickClock = function () {
    const d = new Date(), c = $('clock'); if (!c) return;
    c.firstChild.textContent = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', second: '2-digit' });
    c.lastChild.textContent = d.toLocaleDateString([], { day: '2-digit', month: 'short', year: 'numeric' });
    c.title = d.toLocaleString([], { dateStyle: 'full', timeStyle: 'medium' });
  };
})();
