/* Medicare Workspace — applications available to every role. */
(function () {
  'use strict';
  const WS = window.WS, el = WS.el;

  /* ── launch page for desktop-only software ───────────────────────────── */
  const DESKTOP_LAUNCHABLE = ['vscode', 'pycharm', 'git', 'chrome', 'edge', 'firefox'];
  WS.buildLauncher = function (app) {
    const acts = [];
    const canStart = WS.isDesktop && DESKTOP_LAUNCHABLE.includes(app.slug);
    if (canStart) acts.push(el('button', { class: 'btn btn-primary', onclick: async () => {
      if (!window.MedicareDesktop) return WS.toast('The desktop connection is not ready yet. Please try again in a moment.', 'err');
      try { const r = await window.MedicareDesktop.launchLocalApp(app.slug); WS.toast(r.ok ? app.name + ' is starting…' : r.message, r.ok ? 'ok' : 'err'); } catch (e) { WS.err(e); }
    } }, 'Open installed ' + app.name));
    if (app.download_url) acts.push(el('button', { class: canStart ? 'btn' : 'btn btn-primary', onclick: () => WS.openExternal(app.download_url) }, WS.icon('download', 'ic'), 'Open official download page'));
    if (app.web_alt_url) acts.push(el('button', { class: 'btn', onclick: () => WS.openExternal(app.web_alt_url) }, 'Open web version'));
    if (app.url) acts.push(el('button', { class: 'btn', onclick: () => WS.openExternal(app.url) }, 'Official website'));
    const note = canStart
      ? 'Medicare Desktop can start ' + app.name + ' if it is installed on this PC. This is the real installed program, not a web copy. If it is not installed, use the official download page.'
      : 'A web browser cannot start or install desktop software. If ' + app.name + ' is already installed on this computer, open it from your own Start menu or Applications folder. Otherwise use the official download page above.';
    return el('div', { class: 'launch' }, WS.tile(app, 60), el('h2', { text: app.name }), el('p', { text: app.description }),
      el('span', { class: 'badge warn', text: 'Requires local installation' }),
      el('div', { class: 'actions' }, acts), el('div', { class: 'notice' }, note));
  };

  /* ── Calculator (fully working) ──────────────────────────────────────── */
  WS.register('calculator', 320, 480, () => {
    let cur = '0', prev = null, op = null, fresh = true, hist = '';
    const out = el('b', { text: '0' }), small = el('small');
    const show = () => { out.textContent = cur.length > 14 ? Number(cur).toExponential(6) : cur; small.textContent = hist; };
    const calc = (a, b, o) => ({ '+': a + b, '−': a - b, '×': a * b, '÷': b === 0 ? NaN : a / b }[o]);
    const fmt = n => Number.isFinite(n) ? String(parseFloat(n.toPrecision(12))) : 'Cannot divide by zero';
    const press = k => {
      if (cur === 'Cannot divide by zero' && k !== 'C') cur = '0';
      if (/\d/.test(k)) { cur = (fresh || cur === '0') ? k : cur + k; fresh = false; }
      else if (k === '.') { if (fresh) { cur = '0.'; fresh = false; } else if (!cur.includes('.')) cur += '.'; }
      else if (k === 'C') { cur = '0'; prev = op = null; fresh = true; hist = ''; }
      else if (k === '⌫') { cur = cur.length > 1 && !fresh ? cur.slice(0, -1) : '0'; }
      else if (k === '±') { cur = cur.startsWith('-') ? cur.slice(1) : cur === '0' ? cur : '-' + cur; }
      else if (k === '%') { cur = fmt(parseFloat(cur) / 100); fresh = true; }
      else if (k === '=') { if (op !== null) { const r = calc(prev, parseFloat(cur), op); hist = prev + ' ' + op + ' ' + cur + ' ='; cur = fmt(r); prev = op = null; fresh = true; } }
      else { if (op !== null && !fresh) { const r = calc(prev, parseFloat(cur), op); cur = fmt(r); } prev = parseFloat(cur); op = k; hist = cur + ' ' + k; fresh = true; }
      show();
    };
    const keys = ['C', '⌫', '%', '÷', '7', '8', '9', '×', '4', '5', '6', '−', '1', '2', '3', '+', '±', '0', '.', '='];
    const root = el('div', { class: 'calc', tabindex: '0' }, el('div', { class: 'calc-screen' }, small, out),
      el('div', { class: 'calc-keys' }, keys.map(k => el('button', { class: /[÷×−+]/.test(k) ? 'op' : k === '=' ? 'eq' : '', text: k, onclick: () => press(k) }))));
    root.addEventListener('keydown', e => {
      const m = { '*': '×', '/': '÷', '-': '−', Enter: '=', Backspace: '⌫', Escape: 'C' }; const k = m[e.key] || e.key;
      if (/^[0-9.+=%]$/.test(k) || ['×', '÷', '−', '⌫', 'C'].includes(k)) { e.preventDefault(); press(k); }
    });
    return root;
  });

  /* ── File Manager (real per-user storage) ────────────────────────────── */
  WS.register('files', 720, 500, () => {
    const list = el('div'), info = el('span', { class: 'muted' });
    const input = el('input', { type: 'file', style: { display: 'none' } });
    const load = async () => {
      try {
        const r = await WS.get('/files'); WS.clear(list);
        info.textContent = r.items.length + ' of ' + r.limit + ' files · max ' + WS.fmtSize(r.max_bytes) + ' each';
        input.accept = r.extensions.map(e => '.' + e).join(',');
        if (!r.items.length) return list.append(el('div', { class: 'empty', text: 'No files yet. Upload a document to keep it in your workspace.' }));
        const tb = el('table', { class: 'tbl' }, el('thead', null, el('tr', null, ['Name', 'Size', 'Added', ''].map(h => el('th', { text: h })))));
        const body = el('tbody');
        r.items.forEach(f => body.append(el('tr', null,
          el('td', null, el('div', { class: 'person' }, WS.icon('folder', 'ic'), f.name)), el('td', { text: WS.fmtSize(f.size) }), el('td', { text: WS.fmtDateTime(f.created_at) }),
          el('td', { style: { textAlign: 'right', whiteSpace: 'nowrap' } },
            el('a', { class: 'btn btn-sm', href: '/workspace/api/files/' + f.id + '/download', text: 'Download' }), ' ',
            el('button', { class: 'btn btn-sm btn-danger', text: 'Delete', onclick: async () => { if (await WS.confirm('Delete file', 'Delete "' + f.name + '"? This cannot be undone.', 'Delete', true)) { await WS.del('/files/' + f.id).catch(WS.err); load(); } } })))));
        tb.append(body); list.append(tb);
      } catch (e) { WS.clear(list).append(el('div', { class: 'empty', text: e.message })); }
    };
    const upload = async file => {
      if (!file) return; const fd = new FormData(); fd.append('file', file);
      try { await WS.api('POST', '/files', fd); WS.toast('Uploaded ' + file.name, 'ok'); load(); } catch (e) { WS.err(e); }
    };
    input.addEventListener('change', () => { upload(input.files[0]); input.value = ''; });
    const root = el('div', null, el('div', { class: 'toolbar' }, el('button', { class: 'btn btn-primary', onclick: () => input.click() }, WS.icon('plus', 'ic'), 'Upload file'), info, input), list);
    root.addEventListener('dragover', e => { e.preventDefault(); }); root.addEventListener('drop', e => { e.preventDefault(); upload(e.dataTransfer.files[0]); });
    load(); return root;
  });

  /* ── Profile ─────────────────────────────────────────────────────────── */
  WS.register('profile', 620, 560, (app, win, host) => {
    const root = el('div', { class: 'pad' });
    const render = async () => {
      let u = WS.user; try { u = (await WS.get('/me')).user; WS.user = u; } catch (e) { /* keep cached */ }
      const phone = el('input', { class: 'input', value: u.phone, maxlength: 20, inputmode: 'tel' }), bio = el('textarea', { class: 'input', rows: 3, maxlength: 300 }); bio.value = u.bio;
      const pic = el('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp', style: { display: 'none' } });
      pic.addEventListener('change', async () => { if (!pic.files[0]) return; const fd = new FormData(); fd.append('avatar', pic.files[0]); try { WS.user = (await WS.api('POST', '/me/avatar', fd)).user; WS.toast('Profile picture updated', 'ok'); render(); WS.refreshAvatar && WS.refreshAvatar(); } catch (e) { WS.err(e); } });
      WS.clear(root).append(
        el('div', { class: 'profile-hero' }, WS.avatar(u, 80), el('div', null, el('h2', { text: u.full_name, style: { margin: '0 0 4px' } }), el('div', { class: 'muted', text: u.designation + ' · ' + (u.department || 'No department') }), el('div', { style: { marginTop: '8px' } }, el('span', { class: 'badge ' + (u.is_active ? 'ok' : 'off'), text: u.is_active ? 'Active' : 'Inactive' }), ' ', el('span', { class: 'badge admin', text: u.role === 'admin' ? 'Administrator' : 'Engineer' })), el('div', { style: { marginTop: '10px' } }, el('button', { class: 'btn btn-sm', onclick: () => pic.click() }, 'Change picture'), pic))),
        el('div', { class: 'card' }, el('h3', { text: 'Official details' }, ), el('dl', { class: 'kv' },
          ...[['Employee ID', u.employee_id], ['Full name', u.full_name], ['Official email', u.email], ['Department', u.department || '—'], ['Designation', u.designation || '—'], ['Joining date', WS.fmtDate(u.joining_date)], ['Account status', u.is_active ? 'Active' : 'Inactive']].flatMap(([k, v]) => [el('dt', { text: k }), el('dd', { text: v })])),
          el('p', { class: 'muted', style: { fontSize: '12px', marginBottom: 0 }, text: 'These details are managed by your administrator.' })),
        el('div', { class: 'card' }, el('h3', { text: 'Personal details you can edit' }), WS.field('Phone', phone), WS.field('About me', bio),
          el('button', { class: 'btn btn-primary', text: 'Save changes', onclick: async () => { try { WS.user = (await WS.put('/me', { phone: phone.value, bio: bio.value })).user; WS.toast('Profile saved', 'ok'); } catch (e) { WS.err(e); } } })));
    };
    render(); return root;
  });

  /* ── Settings ────────────────────────────────────────────────────────── */
  WS.register('settings', 640, 520, () => {
    const themeBtns = ['light', 'dark'].map(t => el('button', { class: WS.prefs.theme === t ? 'on' : '', text: t === 'light' ? 'Light' : 'Dark', onclick: e => { WS.setTheme(t); e.target.parentNode.querySelectorAll('button').forEach(b => b.classList.toggle('on', b === e.target)); } }));
    const cur = el('input', { class: 'input', type: 'password', autocomplete: 'current-password' }), n1 = el('input', { class: 'input', type: 'password', autocomplete: 'new-password', maxlength: 128 }), n2 = el('input', { class: 'input', type: 'password', autocomplete: 'new-password', maxlength: 128 });
    return el('div', { class: 'pad' },
      el('div', { class: 'card' }, el('h3', { text: 'Appearance' }), el('div', { style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between' } }, el('span', { text: 'Theme' }), el('div', { class: 'tri' }, themeBtns))),
      el('div', { class: 'card' }, el('h3', { text: 'Change password' }), WS.field('Current password', cur), WS.field('New password', n1, 'At least 12 characters, with letters and numbers.'), WS.field('Repeat new password', n2),
        el('button', { class: 'btn btn-primary', text: 'Update password', onclick: async () => {
          if (n1.value !== n2.value) return WS.toast('The new passwords do not match.', 'err');
          try { await WS.post('/me/password', { current: cur.value, new: n1.value }); cur.value = n1.value = n2.value = ''; WS.toast('Password updated. Other sessions were signed out.', 'ok'); } catch (e) { WS.err(e); } } })),
      el('div', { class: 'card' }, el('h3', { text: 'Account' }), el('p', { class: 'muted', style: { marginTop: 0 }, text: 'Name, email, department, designation and role are controlled by your administrator.' }),
        el('button', { class: 'btn', text: 'Open my profile', onclick: () => WS.launchSlug('profile') })));
  });

  /* ── Terminal: a real, client-side workspace shell (not a system shell) ─ */
  WS.register('terminal', 680, 440, (app, win) => {
    const screen = el('div', { class: 'term' }), hist = []; let hi = 0;
    const print = (t, cls) => screen.insertBefore(el('div', { class: 'ln ' + (cls || ''), text: t }), screen.lastChild);
    const input = el('input', { 'aria-label': 'Command', autocomplete: 'off', spellcheck: 'false' });
    const prompt = () => WS.user.email.split('@')[0] + '@medicare:~$';
    const row = el('div', { class: 'row' }, el('span', { class: 'pr', text: prompt() }), input); screen.append(row);
    const cmds = {
      help: () => ['Workspace shell commands:', '  help               show this list', '  whoami             your signed-in account', '  date               current date and time', '  apps               list applications you can open', '  open <name>        open an application', '  theme [light|dark] show or change the theme', '  echo <text>        print text', '  clear              clear the screen', '  about              about this shell', '', 'This is a safe in-browser shell for the workspace. It cannot run programs on your computer.'],
      whoami: () => [WS.user.full_name + ' <' + WS.user.email + '>', WS.user.employee_id + ' · ' + WS.user.role + ' · ' + (WS.user.department || 'no department')],
      date: () => [new Date().toString()],
      apps: () => WS.apps.map(a => '  ' + a.name.padEnd(26) + a.kind),
      about: () => ['Medicare Workspace shell · runs in your browser · no server commands are executed.'],
      echo: a => [a.join(' ')], clear: () => { WS.clear(screen); screen.append(row); return []; },
      theme: a => { if (a[0] === 'light' || a[0] === 'dark') { WS.setTheme(a[0]); return ['Theme set to ' + a[0]]; } return ['Current theme: ' + WS.prefs.theme]; },
      open: a => { const q = a.join(' ').toLowerCase(); if (!q) return ['usage: open <application name>']; const hit = WS.apps.find(x => x.name.toLowerCase() === q) || WS.apps.find(x => x.name.toLowerCase().includes(q) || x.slug === q); if (!hit) return ['No application matches "' + q + '". Try: apps']; WS.launch(hit); return ['Opening ' + hit.name + '…']; },
    };
    print('Medicare Workspace shell. Type "help" for commands.', 'dim');
    input.addEventListener('keydown', e => {
      if (e.key === 'ArrowUp') { e.preventDefault(); if (hi > 0) input.value = hist[--hi] || ''; }
      else if (e.key === 'ArrowDown') { e.preventDefault(); input.value = hist[++hi] || ''; }
      else if (e.key === 'Enter') {
        const line = input.value.trim(); input.value = ''; if (!line) return; hist.push(line); hi = hist.length;
        print(prompt() + ' ' + line, 'dim'); const [c, ...rest] = line.split(/\s+/); const fn = cmds[c.toLowerCase()];
        if (!fn) print(c + ': command not found. Type "help".', 'er'); else fn(rest).forEach(l => print(l));
        screen.scrollTop = screen.scrollHeight;
      }
    });
    screen.addEventListener('click', () => { if (!getSelection().toString()) input.focus(); }); setTimeout(() => input.focus(), 50); return screen;
  });

  /* ── Documentation (official links) ──────────────────────────────────── */
  WS.register('documentation', 620, 520, () => {
    const groups = [
      ['Languages & frameworks', [['Python documentation', 'https://docs.python.org/3/'], ['Flask', 'https://flask.palletsprojects.com/'], ['MDN Web Docs', 'https://developer.mozilla.org/'], ['TypeScript', 'https://www.typescriptlang.org/docs/']]],
      ['Tools', [['Git documentation', 'https://git-scm.com/doc'], ['GitHub Docs', 'https://docs.github.com/'], ['VS Code documentation', 'https://code.visualstudio.com/docs'], ['PyCharm help', 'https://www.jetbrains.com/help/pycharm/']]],
      ['Data', [['PostgreSQL documentation', 'https://www.postgresql.org/docs/'], ['SQLite documentation', 'https://www.sqlite.org/docs.html'], ['SQLAlchemy', 'https://docs.sqlalchemy.org/']]],
    ];
    return el('div', { class: 'pad' }, el('p', { class: 'muted', style: { marginTop: 0 }, text: 'Official documentation. Links open in a new browser tab.' }),
      groups.map(([g, links]) => el('div', { class: 'card' }, el('h3', { text: g }), el('div', { class: 'linklist' }, links.map(([t, u]) => el('a', { href: u, target: '_blank', rel: 'noopener noreferrer' }, el('span', { text: t }), el('small', { text: new URL(u).host })))))));
  });

  /* ── Calendar (month view) ───────────────────────────────────────────── */
  WS.register('calendar', 460, 470, () => {
    let view = new Date(); view.setDate(1);
    const root = el('div', { class: 'cal' });
    const render = () => {
      const y = view.getFullYear(), m = view.getMonth(), first = new Date(y, m, 1).getDay(), days = new Date(y, m + 1, 0).getDate(), prevDays = new Date(y, m, 0).getDate(), today = new Date();
      const grid = el('div', { class: 'cal-grid' }, ['Su', 'Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa'].map(d => el('div', { class: 'dow', text: d })));
      for (let i = first - 1; i >= 0; i--) grid.append(el('div', { class: 'day dim', text: prevDays - i }));
      for (let d = 1; d <= days; d++) grid.append(el('div', { class: 'day' + (d === today.getDate() && m === today.getMonth() && y === today.getFullYear() ? ' today' : ''), text: d }));
      for (let i = 1; grid.children.length % 7; i++) grid.append(el('div', { class: 'day dim', text: i }));
      WS.clear(root).append(el('div', { class: 'cal-head' }, el('button', { class: 'btn btn-sm', text: '‹', 'aria-label': 'Previous month', onclick: () => { view = new Date(y, m - 1, 1); render(); } }), el('b', { text: view.toLocaleDateString([], { month: 'long', year: 'numeric' }) }),
        el('span', null, el('button', { class: 'btn btn-sm', text: 'Today', onclick: () => { view = new Date(); view.setDate(1); render(); } }), ' ', el('button', { class: 'btn btn-sm', text: '›', 'aria-label': 'Next month', onclick: () => { view = new Date(y, m + 1, 1); render(); } }))), grid,
        el('p', { class: 'muted', style: { fontSize: '12px', marginTop: '16px' }, text: 'This calendar shows dates only. For meetings and events, open Outlook or Google Calendar.' }),
        el('div', { class: 'linklist' }, el('a', { href: 'https://calendar.google.com/', target: '_blank', rel: 'noopener noreferrer' }, el('span', { text: 'Google Calendar' }), el('small', { text: 'calendar.google.com' }))));
    };
    render(); return root;
  });

  /* ── Help & Support ──────────────────────────────────────────────────── */
  WS.register('help', 640, 520, () => {
    const qa = [
      ['How do I open an application?', 'Double-click a desktop icon, use the Start menu, or search from the taskbar. Web apps open the official site in a new tab; desktop-only software shows a window with its official download page.'],
      ['Why does VS Code, PyCharm or Git show a download page?', 'They are desktop programs. A browser cannot launch or install them, so the workspace links to the official download page instead.'],
      ['How do I change my password?', 'Open Settings, then Change password. Your other sessions are signed out when you do.'],
      ['I forgot my password.', 'Ask a Medicare administrator to reset it. They will give you a temporary password that you must change at your next sign-in.'],
      ['Which details can I edit?', 'Your phone number, about text, profile picture and password. Name, email, department, designation and role are managed by an administrator.'],
      ['Why was I signed out?', 'Sessions end after a period of inactivity, set by your administrators, and when an account is deactivated or its password is reset.'],
    ];
    return el('div', { class: 'pad' }, qa.map(([q, a]) => el('div', { class: 'card' }, el('h3', { text: q }), el('div', { class: 'muted', text: a, style: { lineHeight: '1.55' } }))),
      el('div', { class: 'card' }, el('h3', { text: 'Need more help?' }), el('div', { class: 'muted', text: 'Contact a Medicare administrator from the Admin desktop, or your IT Support team.' })));
  });
})();
