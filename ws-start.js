/* Medicare Workspace — desktop assembly: icons, taskbar, Start menu, search, tray, init. */
(function () {
  'use strict';
  const WS = window.WS, el = WS.el, $ = id => document.getElementById(id);
  const desk = $('desktop');
  const store = { get: (k, d) => { try { return localStorage.getItem(k) || d; } catch (e) { return d; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } } };

  /* ── skeleton ────────────────────────────────────────────────────────── */
  const iconsHost = el('div', { class: 'icons', role: 'list' });
  const start = el('div', { id: 'startmenu', class: 'flyout', 'aria-label': 'Start menu' });
  const notif = el('div', { id: 'notifpanel', class: 'flyout', 'aria-label': 'Notification centre' });
  const acct = el('div', { id: 'acctmenu', class: 'flyout', 'aria-label': 'Account menu' });
  const ctx = el('div', { id: 'ctxmenu', class: 'flyout', role: 'menu' });
  const clock = el('button', { id: 'clock', class: 'clock', 'data-fly': 'notifpanel', 'aria-label': 'Date and time, open notifications' }, el('span'), el('span', { class: 'date' }));
  const badge = el('span', { id: 'notif-badge', class: 'badge-dot', style: { display: 'none' } });
  const net = el('span', { title: 'Network status from your browser' }, WS.icon('wifi'));
  const vol = el('span', { title: 'Volume indicator (visual only)' }, WS.icon('sound'));
  const bat = el('span', { style: { display: 'none' } }, WS.icon('battery'));
  const acctBtn = el('button', { class: 'tbtn', 'data-fly': 'acctmenu', title: 'Account', 'aria-label': 'Account menu' });
  const startBtn = el('button', { class: 'tbtn', 'data-fly': 'startmenu', title: 'Start', 'aria-label': 'Start menu' }, el('img', { class: 'start-logo', src: '/workspace/static/img/medicare-logo.jpg', alt: '' }));
  const searchBtn = el('button', { class: 'tb-search', 'data-fly': 'startmenu', 'aria-label': 'Search' }, WS.icon('search'), el('span', { text: 'Search' }));
  WS.refreshAvatar = () => { WS.clear(acctBtn).append(WS.avatar(WS.user, 28)); };
  WS.refreshAvatar();

  desk.append(
    el('div', { class: 'wall-brand' }, el('img', { src: '/workspace/static/img/medicare-logo.jpg', alt: '' }), el('b', { text: 'Medicare Workspace' }), el('span', { text: WS.isAdmin() ? 'Admin desktop' : 'Engineer desktop' })),
    iconsHost, el('div', { id: 'windows' }), start, notif, acct, ctx, el('div', { id: 'toasts', 'aria-live': 'polite' }),
    el('nav', { id: 'taskbar', 'aria-label': 'Taskbar' },
      el('div', { class: 'tb-center' }, startBtn, searchBtn, el('div', { id: 'tb-apps', style: { display: 'flex', gap: '2px' } })),
      el('div', { class: 'tb-right' },
        el('button', { class: 'tray', 'data-fly': 'notifpanel', 'aria-label': 'Quick settings' }, net, vol, bat),
        clock, el('button', { class: 'tbtn', 'data-fly': 'notifpanel', title: 'Notifications', 'aria-label': 'Notifications' }, WS.icon('bell', 'ic'), badge), acctBtn)));

  /* ── desktop icons ───────────────────────────────────────────────────── */
  function sortedApps() {
    const mode = store.get('ws-sort', 'default'), a = WS.apps.slice();
    if (mode === 'name') a.sort((x, y) => x.name.localeCompare(y.name));
    else if (mode === 'category') a.sort((x, y) => x.category.localeCompare(y.category) || x.name.localeCompare(y.name));
    return a;
  }
  WS.renderIcons = function () {
    WS.clear(iconsHost);
    sortedApps().forEach(app => {
      const b = el('button', { class: 'dicon', role: 'listitem', title: app.name + (app.kind === 'local' ? ' (needs local installation)' : app.kind === 'web' ? ' (opens in a new tab)' : '') }, WS.tile(app, 44), el('span', { class: 'label', text: app.name }));
      b.addEventListener('click', e => { iconsHost.querySelectorAll('.sel').forEach(x => x.classList.remove('sel')); b.classList.add('sel'); if (e.pointerType === 'touch' || e.detail === 0) WS.launch(app); });
      b.addEventListener('dblclick', () => WS.launch(app));
      b.addEventListener('keydown', e => { if (e.key === 'Enter') WS.launch(app); });
      b.addEventListener('contextmenu', e => { e.preventDefault(); e.stopPropagation(); WS.appMenu(app, e.clientX, e.clientY, WS.windows.get('app:' + app.slug)); });
      iconsHost.append(b);
    });
  };
  desk.addEventListener('pointerdown', e => { if (e.target === desk || e.target.classList.contains('wall-brand')) iconsHost.querySelectorAll('.sel').forEach(x => x.classList.remove('sel')); });
  desk.addEventListener('contextmenu', e => {
    if (e.target.closest('.win,#taskbar,.flyout,.scrim')) return; e.preventDefault();
    const sort = m => () => { store.set('ws-sort', m); WS.renderIcons(); };
    WS.showMenu(e.clientX, e.clientY, [
      { label: 'Refresh', run: async () => { await WS.reloadApps(); WS.toast('Desktop refreshed', 'ok'); } }, '-',
      { label: 'Sort by name', run: sort('name') }, { label: 'Sort by category', run: sort('category') }, { label: 'Default order', run: sort('default') }, '-',
      { label: 'Switch to ' + (WS.prefs.theme === 'dark' ? 'light' : 'dark') + ' theme', run: WS.toggleTheme }, { label: 'Full screen', run: WS.toggleFullscreen },
      { label: 'Settings', run: () => WS.launchSlug('settings') }, '-',
      { label: 'About Medicare Workspace', run: () => WS.dialog({ title: 'Medicare Workspace', body: el('div', null, el('p', { text: (WS.isAdmin() ? 'Admin' : 'Engineer') + ' desktop · signed in as ' + WS.user.full_name + ' (' + WS.user.employee_id + ').' }), el('p', { class: 'muted', text: 'Network, volume and battery indicators reflect your browser where available; the volume icon is visual only.' })) }) }]);
  });

  /* ── start menu ──────────────────────────────────────────────────────── */
  let showAll = false, query = '', hl = 0, peopleHits = [], pTimer;
  const searchInput = el('input', { type: 'search', placeholder: WS.isAdmin() ? 'Search apps and people' : 'Search apps', 'aria-label': 'Search', autocomplete: 'off' });
  const scroll = el('div', { class: 'sm-scroll' });
  const appBtn = (a, cls) => { const b = el('button', { class: 'sm-app ' + (cls || ''), title: a.name, onclick: () => WS.launch(a) }, WS.tile(a, 44), el('span', { class: 't', text: a.name })); return b; };
  const appRow = (a, cls) => el('button', { class: 'sm-row ' + (cls || ''), onclick: () => WS.launch(a) }, WS.tile(a, 32), el('span', null, a.name, el('small', { text: a.kind === 'local' ? 'Needs local install' : a.kind === 'web' ? 'Web app' : a.category })));
  WS.renderStart = function () {
    WS.clear(scroll); const q = query.trim().toLowerCase();
    if (q) {
      const hits = WS.apps.filter(a => (a.name + ' ' + a.description + ' ' + a.category).toLowerCase().includes(q));
      WS._hits = hits;
      scroll.append(el('div', { class: 'sm-head' }, el('span', { text: hits.length ? 'Applications' : 'No applications match “' + query.trim() + '”' })), el('div', { class: 'sm-list' }, hits.map((a, i) => appRow(a, i === hl ? 'hl' : ''))));
      if (peopleHits.length) scroll.append(el('div', { class: 'sm-head' }, el('span', { text: 'People' })), el('div', { class: 'sm-list' }, peopleHits.map(p => el('button', { class: 'sm-row', onclick: () => { WS.closeFlyouts(); WS.launchSlug('employees'); } }, WS.avatar(p, 28), el('span', null, p.full_name, el('small', { text: p.employee_id + ' · ' + p.email }))))));
      return;
    }
    WS._hits = null;
    const pinned = WS.apps.filter(a => a.pinned), recents = WS.prefs.recents.map(s => WS.apps.find(a => a.slug === s)).filter(Boolean).slice(0, 6);
    if (!showAll) {
      scroll.append(el('div', { class: 'sm-head' }, el('span', { text: 'Pinned' }), el('button', { text: 'All apps ›', onclick: () => { showAll = true; WS.renderStart(); } })),
        pinned.length ? el('div', { class: 'sm-grid' }, pinned.map(a => appBtn(a))) : el('div', { class: 'muted', text: 'No pinned applications. An administrator can pin applications in Application Management.' }),
        el('div', { class: 'sm-head' }, el('span', { text: 'Recently used' })),
        recents.length ? el('div', { class: 'sm-list' }, recents.map(a => appRow(a))) : el('div', { class: 'muted', text: 'Applications you open will appear here.' }));
    } else {
      const groups = {}; WS.apps.forEach(a => (groups[a.category] = groups[a.category] || []).push(a));
      scroll.append(el('div', { class: 'sm-head' }, el('span', { text: 'All apps' }), el('button', { text: '‹ Back', onclick: () => { showAll = false; WS.renderStart(); } })),
        el('div', { class: 'sm-list' }, Object.keys(groups).sort().flatMap(c => [el('div', { class: 'sm-cat', text: c }), ...groups[c].map(a => appRow(a))])));
    }
  };
  WS.clear(start).append(el('div', { class: 'sm-search' }, WS.icon('search'), searchInput), scroll,
    el('div', { class: 'sm-foot' }, el('button', { class: 'sm-user', onclick: () => { WS.closeFlyouts(); WS.toggleFlyout('acctmenu', WS.buildAcctMenu); } }, WS.avatar(WS.user, 28), el('span', null, el('b', { text: WS.user.full_name }), el('small', { text: WS.isAdmin() ? 'Administrator' : 'Engineer' }))),
      el('button', { class: 'btn btn-sm', onclick: WS.signOut, title: 'Sign out' }, WS.icon('power', 'ic'), 'Sign out')));
  searchInput.addEventListener('input', () => {
    query = searchInput.value; hl = 0; WS.renderStart(); clearTimeout(pTimer); peopleHits = [];
    if (WS.isAdmin() && query.trim().length >= 2) pTimer = setTimeout(async () => { try { peopleHits = (await WS.get('/admin/users?q=' + encodeURIComponent(query.trim()))).items.slice(0, 5); WS.renderStart(); } catch (e) { /* ignore */ } }, 250);
  });
  searchInput.addEventListener('keydown', e => {
    if (!WS._hits) return;
    if (e.key === 'ArrowDown') { hl = Math.min(hl + 1, WS._hits.length - 1); WS.renderStart(); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { hl = Math.max(hl - 1, 0); WS.renderStart(); e.preventDefault(); }
    else if (e.key === 'Enter' && WS._hits[hl]) WS.launch(WS._hits[hl]);
  });
  const openStart = () => WS.toggleFlyout('startmenu', () => { query = ''; searchInput.value = ''; showAll = false; hl = 0; peopleHits = []; WS.renderStart(); setTimeout(() => searchInput.focus(), 60); });
  startBtn.addEventListener('click', openStart); searchBtn.addEventListener('click', openStart);

  /* ── other flyouts ───────────────────────────────────────────────────── */
  document.querySelectorAll('[data-fly="notifpanel"]').forEach(b => b.addEventListener('click', () => WS.toggleFlyout('notifpanel', p => { WS.buildNotifPanel(p); setTimeout(() => WS.post('/notifications/read').then(() => WS.setUnread(0)).catch(() => {}), 1500); })));
  acctBtn.addEventListener('click', () => WS.toggleFlyout('acctmenu', WS.buildAcctMenu));

  /* ── live system indicators ──────────────────────────────────────────── */
  const netState = () => { net.parentNode.classList.toggle('net-off', !navigator.onLine); net.title = navigator.onLine ? 'Network: online (reported by your browser)' : 'Network: offline'; WS.refreshQuick(); };
  window.addEventListener('online', netState); window.addEventListener('offline', netState); netState();
  if (navigator.getBattery) navigator.getBattery().then(b => { const u = () => { bat.style.display = ''; bat.title = 'Battery ' + Math.round(b.level * 100) + '%' + (b.charging ? ' (charging)' : ''); }; u(); b.addEventListener('levelchange', u); b.addEventListener('chargingchange', u); }).catch(() => {});
  WS.tickClock(); setInterval(WS.tickClock, 1000);

  /* ── data reload ─────────────────────────────────────────────────────── */
  WS.reloadApps = async function () {
    const r = await WS.get('/bootstrap'); WS.apps = r.apps; WS.user = r.user; WS.prefs = r.prefs; WS.csrf = r.csrf; WS.setUnread(r.unread);
    WS.renderIcons(); WS.renderTaskbar(); WS.renderStart(); WS.refreshAvatar();
  };

  /* ── go ──────────────────────────────────────────────────────────────── */
  WS.renderIcons(); WS.renderTaskbar(); WS.renderStart(); WS.setUnread(WS.unread);
  setInterval(() => WS.pollNotifications(), 60000);   // also keeps the session honest: a 401 redirects to sign-in
  window.addEventListener('resize', () => WS.windows.forEach(w => { if (window.innerWidth < 760) w.el.classList.add('max'); }));
  if (WS.user.must_change_password) WS.forcePasswordChange(); else WS.toast('Welcome, ' + WS.user.full_name.split(' ')[0] + '.', 'ok');
})();
