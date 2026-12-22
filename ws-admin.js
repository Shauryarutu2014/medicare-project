/* Medicare Workspace — administrator applications (all data comes from the server; every endpoint re-checks the admin role). */
(function () {
  'use strict';
  const WS = window.WS, el = WS.el;
  const opt = (v, t, sel) => el('option', { value: v, text: t, selected: sel });
  const loading = () => el('div', { class: 'empty', text: 'Loading…' });
  const fail = (host, e) => WS.clear(host).append(el('div', { class: 'empty', text: e.message }));
  let deptCache = [];
  const loadDepts = async () => (deptCache = (await WS.get('/admin/departments')).items);

  /* ── Control Centre ──────────────────────────────────────────────────── */
  WS.register('control-centre', 860, 600, () => {
    const root = el('div', { class: 'pad' }, loading());
    (async () => {
      try {
        const { stats: s, by_department: bd, recent } = await WS.get('/admin/overview');
        const stat = (n, label) => el('div', { class: 'stat' }, el('b', { text: n }), el('span', { text: label }));
        const max = Math.max(1, ...bd.map(d => d.count));
        const title = el('input', { class: 'input', maxlength: 120, placeholder: 'Announcement title' }), msg = el('textarea', { class: 'input', rows: 2, maxlength: 500, placeholder: 'Message (optional)' });
        const aud = el('select', { class: 'input' }, opt('all', 'Everyone'), opt('engineer', 'Engineers only'), opt('admin', 'Administrators only'));
        WS.clear(root).append(
          el('div', { class: 'stats' }, stat(s.total, 'Total accounts'), stat(s.active, 'Active'), stat(s.inactive, 'Inactive'), stat(s.engineers, 'Engineers'), stat(s.admins, 'Administrators'), stat(s.online_sessions, 'Active in last 10 min'), stat(s.must_change_password, 'Awaiting password change')),
          el('div', { class: 'cols' },
            el('div', { class: 'card' }, el('h3', { text: 'Accounts by department' }), bd.length ? bd.map(d => el('div', { class: 'bar-row' }, el('span', { text: d.name }), el('div', { class: 'bar' }, el('i', { style: { width: (d.count / max * 100) + '%' } })), el('b', { text: d.count }))) : el('div', { class: 'muted', text: 'No departments yet.' })),
            el('div', { class: 'card' }, el('h3', { text: 'Recent administrative activity' }), recent.length ? el('ul', { class: 'feed' }, recent.map(r => el('li', null, el('b', { text: r.action.replace(/_/g, ' ') }), ' — ', r.detail || r.actor_label, el('time', { text: (r.actor_label ? r.actor_label + ' · ' : '') + WS.fmtDateTime(r.created_at) })))) : el('div', { class: 'muted', text: 'No activity recorded yet.' }))),
          el('div', { class: 'card' }, el('h3', { text: 'Quick actions' }), el('div', { style: { display: 'flex', gap: '8px', flexWrap: 'wrap' } },
            [['employees', 'New / manage employees'], ['engineers', 'Engineer access'], ['departments', 'Departments'], ['app-manager', 'Applications'], ['audit-log', 'Activity log'], ['system-settings', 'System settings']].map(([slug, t]) => el('button', { class: 'btn', text: t, onclick: () => WS.launchSlug(slug) })))),
          el('div', { class: 'card' }, el('h3', { text: 'Send an announcement' }), el('div', { class: 'formgrid' }, el('div', null, WS.field('Title', title)), el('div', null, WS.field('Audience', aud)), el('div', { class: 'full' }, WS.field('Message', msg))),
            el('button', { class: 'btn btn-primary', text: 'Send to notification centre', onclick: async () => { try { const r = await WS.post('/admin/announce', { title: title.value, body: msg.value, audience: aud.value }); WS.toast('Sent to ' + r.sent + ' user(s)', 'ok'); title.value = msg.value = ''; } catch (e) { WS.err(e); } } })));
      } catch (e) { fail(root, e); }
    })();
    return root;
  });

  /* ── Employee / Engineer management (shared component) ──────────────── */
  function people(fixedRole) {
    return () => {
      const q = el('input', { class: 'input grow', placeholder: 'Search name, email, ID or designation…', 'aria-label': 'Search' });
      const role = el('select', { class: 'input', 'aria-label': 'Role' }, opt('', 'All roles'), opt('admin', 'Administrators'), opt('engineer', 'Engineers'));
      const dept = el('select', { class: 'input', 'aria-label': 'Department' }, opt('', 'All departments'));
      const status = el('select', { class: 'input', 'aria-label': 'Status' }, opt('', 'Any status'), opt('active', 'Active'), opt('inactive', 'Inactive'));
      const host = el('div'), count = el('span', { class: 'muted' });
      if (fixedRole) role.style.display = 'none';
      const load = async () => {
        const p = new URLSearchParams(); if (q.value.trim()) p.set('q', q.value.trim()); if (fixedRole || role.value) p.set('role', fixedRole || role.value); if (dept.value) p.set('department_id', dept.value); if (status.value) p.set('status', status.value);
        try { const r = await WS.get('/admin/users?' + p); count.textContent = r.items.length + ' account(s)'; render(r.items); } catch (e) { fail(host, e); }
      };
      const act = (u, label, fn, cls) => el('button', { class: 'btn btn-sm ' + (cls || ''), text: label, onclick: fn });
      const render = items => {
        WS.clear(host);
        if (!items.length) return host.append(el('div', { class: 'empty', text: 'No accounts match your filters.' }));
        const body = el('tbody');
        items.forEach(u => body.append(el('tr', null,
          el('td', null, el('div', { class: 'person' }, WS.avatar(u, 28), el('div', null, el('b', { text: u.full_name }), el('small', { text: u.email })))),
          el('td', { text: u.employee_id, style: { whiteSpace: 'nowrap' } }), el('td', null, el('span', { class: 'badge ' + (u.role === 'admin' ? 'admin' : ''), text: u.role === 'admin' ? 'Admin' : 'Engineer' })),
          el('td', { text: u.department || '—' }), el('td', { text: u.designation || '—' }),
          el('td', null, el('span', { class: 'badge ' + (u.is_active ? 'ok' : 'off'), text: u.is_active ? 'Active' : 'Inactive' }), u.must_change_password ? el('span', { class: 'badge warn', text: 'Temp password', style: { marginLeft: '4px' } }) : null),
          el('td', { style: { whiteSpace: 'nowrap', textAlign: 'right' } },
            act(u, 'View', () => view(u)), ' ', act(u, 'Edit', () => form(u)), ' ',
            fixedRole ? [act(u, 'Access', () => access(u)), ' '] : null,
            act(u, u.is_active ? 'Deactivate' : 'Activate', async () => {
              if (u.is_active && !await WS.confirm('Deactivate account', u.full_name + ' will be signed out and unable to sign in until reactivated.', 'Deactivate', true)) return;
              try { await WS.post('/admin/users/' + u.id + '/status', { active: !u.is_active }); WS.toast(u.full_name + (u.is_active ? ' deactivated' : ' activated'), 'ok'); load(); } catch (e) { WS.err(e); } }, u.is_active ? 'btn-danger' : ''), ' ',
            act(u, 'Reset password', async () => {
              if (!await WS.confirm('Reset password', 'Issue a new temporary password for ' + u.full_name + '? Their current sessions will end.', 'Reset')) return;
              try { secret('Temporary password for ' + u.full_name, (await WS.post('/admin/users/' + u.id + '/reset-password')).temp_password); load(); } catch (e) { WS.err(e); } })))));
        host.append(el('table', { class: 'tbl' }, el('thead', null, el('tr', null, ['Employee', 'ID', 'Role', 'Department', 'Designation', 'Status', ''].map(h => el('th', { text: h })))), body));
      };
      const secret = (title, pw) => WS.dialog({ title, body: el('div', null, el('p', { class: 'muted', text: 'Share this once through a secure channel. It is not stored anywhere and cannot be shown again. The user must change it at first sign-in.', style: { marginTop: 0 } }), el('div', { class: 'secret', text: pw })),
        actions: [{ label: 'Copy', onClick: async () => { try { await navigator.clipboard.writeText(pw); WS.toast('Copied', 'ok'); } catch (e) { WS.toast('Select the text and copy it manually.', 'err'); } return false; } }, { label: 'Done', primary: true }] });
      const view = u => WS.dialog({ title: 'Employee profile', body: el('div', null, el('div', { class: 'profile-hero' }, WS.avatar(u, 80), el('div', null, el('h3', { text: u.full_name, style: { margin: 0 } }), el('div', { class: 'muted', text: u.designation }))),
        el('dl', { class: 'kv' }, ...[['Employee ID', u.employee_id], ['Official email', u.email], ['Role', u.role === 'admin' ? 'Administrator' : 'Engineer'], ['Department', u.department || '—'], ['Designation', u.designation || '—'], ['Joining date', WS.fmtDate(u.joining_date)], ['Phone', u.phone || '—'], ['Account status', u.is_active ? 'Active' : 'Inactive'], ['Last sign-in', WS.fmtDateTime(u.last_login_at)], ['Created', WS.fmtDateTime(u.created_at)]].flatMap(([k, v]) => [el('dt', { text: k }), el('dd', { text: v })]))) });
      const form = u => {
        const f = { name: el('input', { class: 'input', maxlength: 120, value: u ? u.full_name : '' }), email: el('input', { class: 'input', type: 'email', maxlength: 254, value: u ? u.email : '' }),
          role: el('select', { class: 'input' }, opt('engineer', 'Engineer', (u ? u.role : fixedRole || 'engineer') === 'engineer'), opt('admin', 'Administrator', (u ? u.role : fixedRole) === 'admin')),
          dept: el('select', { class: 'input' }, deptCache.map(d => opt(d.id, d.name, u && u.department_id === d.id))), desig: el('input', { class: 'input', maxlength: 100, value: u ? u.designation : '', list: 'desig-list' }),
          join: el('input', { class: 'input', type: 'date', value: u ? u.joining_date : new Date().toISOString().slice(0, 10) }), phone: el('input', { class: 'input', maxlength: 20, value: u ? u.phone : '' }), pic: el('input', { class: 'input', type: 'file', accept: 'image/png,image/jpeg,image/webp' }) };
        if (fixedRole && !u) f.role.disabled = true;
        const rm = el('input', { type: 'checkbox' });
        const dl = el('datalist', { id: 'desig-list' }, ['Software Engineer', 'Senior Engineer', 'Support Engineer', 'QA Engineer', 'DevOps Engineer', 'Engineering Manager', 'HR Executive', 'Operations Lead', 'System Administrator'].map(v => el('option', { value: v })));
        WS.dialog({ title: u ? 'Edit ' + u.full_name : (fixedRole ? 'New engineer account' : 'New employee account'), wide: true,
          body: el('div', null, dl, el('div', { class: 'formgrid' }, WS.field('Full name', f.name), WS.field('Official email', f.email), WS.field('Role', f.role), WS.field('Department', f.dept), WS.field('Designation', f.desig), WS.field('Joining date', f.join), WS.field('Phone', f.phone), WS.field('Profile picture (JPG/PNG/WebP, max 2 MB)', f.pic)),
            u && u.avatar_url ? el('label', { style: { fontSize: '12px' } }, rm, ' Remove current picture') : null,
            u ? null : el('p', { class: 'muted', style: { fontSize: '12px' }, text: 'A unique employee ID and a one-time temporary password are generated automatically.' })),
          actions: [{ label: 'Cancel' }, { label: u ? 'Save changes' : 'Create account', primary: true, onClick: async () => {
            const fd = new FormData(); fd.append('full_name', f.name.value); fd.append('email', f.email.value); fd.append('role', fixedRole && !u ? fixedRole : f.role.value); fd.append('department_id', f.dept.value);
            fd.append('designation', f.desig.value); fd.append('joining_date', f.join.value); fd.append('phone', f.phone.value); if (f.pic.files[0]) fd.append('avatar', f.pic.files[0]); if (rm.checked) fd.append('remove_avatar', '1');
            const r = await WS.api(u ? 'PUT' : 'POST', '/admin/users' + (u ? '/' + u.id : ''), fd); load();
            if (!u) secret('Account created: ' + r.user.employee_id, r.temp_password); else WS.toast('Changes saved', 'ok'); } }] });
      };
      const access = async u => {
        let items; try { items = (await WS.get('/admin/users/' + u.id + '/access')).items; } catch (e) { return WS.err(e); }
        const state = {}; items.forEach(i => state[i.app_id] = i.override);
        const rows = items.map(i => {
          const wrap = el('div', { class: 'tri' }), set = v => { state[i.app_id] = v; draw(); };
          const draw = () => { WS.clear(wrap).append(...[[null, 'Default (' + (i.role_default ? 'allow' : 'deny') + ')', ''], [true, 'Allow', ''], [false, 'Deny', 'deny']].map(([v, t, c]) => el('button', { type: 'button', class: (state[i.app_id] === v ? 'on ' : '') + c, text: t, onclick: () => set(v) }))); };
          draw(); return el('div', { style: { display: 'flex', alignItems: 'center', gap: '10px', padding: '6px 0', borderBottom: '1px solid var(--border)' } }, WS.tile(i, 32), el('div', { style: { flex: 1 } }, el('b', { text: i.name }), el('small', { class: 'muted', text: ' ' + i.category, style: { display: 'block' } })), wrap);
        });
        WS.dialog({ title: 'Application access — ' + u.full_name, wide: true, body: el('div', null, el('p', { class: 'muted', style: { marginTop: 0 }, text: 'Choose per-application overrides for this engineer. “Default” follows the role settings in Application Management. Administration tools can never be granted to engineers.' }), rows),
          actions: [{ label: 'Cancel' }, { label: 'Save access', primary: true, onClick: async () => { await WS.put('/admin/users/' + u.id + '/access', { overrides: state }); WS.toast('Access updated', 'ok'); } }] });
      };
      let t; q.addEventListener('input', () => { clearTimeout(t); t = setTimeout(load, 220); }); [role, dept, status].forEach(s => s.addEventListener('change', load));
      const root = el('div', null, el('div', { class: 'toolbar' }, q, role, dept, status, el('button', { class: 'btn btn-primary', onclick: () => form(null) }, WS.icon('plus', 'ic'), fixedRole ? 'New engineer' : 'New employee'), count), host);
      loadDepts().then(() => { deptCache.forEach(d => dept.append(opt(d.id, d.name))); load(); }).catch(e => fail(host, e)); return root;
    };
  }
  WS.register('employees', 1020, 580, people(null));
  WS.register('engineers', 1020, 580, people('engineer'));

  /* ── Departments ─────────────────────────────────────────────────────── */
  WS.register('departments', 720, 500, () => {
    const host = el('div');
    const load = async () => { try { render(await loadDepts()); } catch (e) { fail(host, e); } };
    const form = d => {
      const n = el('input', { class: 'input', maxlength: 80, value: d ? d.name : '' }), ds = el('input', { class: 'input', maxlength: 200, value: d ? d.description : '' });
      WS.dialog({ title: d ? 'Edit department' : 'New department', body: el('div', null, WS.field('Name', n), WS.field('Description', ds)),
        actions: [{ label: 'Cancel' }, { label: 'Save', primary: true, onClick: async () => { await (d ? WS.put('/admin/departments/' + d.id, { name: n.value, description: ds.value }) : WS.post('/admin/departments', { name: n.value, description: ds.value })); WS.toast('Department saved', 'ok'); load(); } }] });
    };
    const render = items => {
      WS.clear(host);
      if (!items.length) return host.append(el('div', { class: 'empty', text: 'No departments yet.' }));
      host.append(el('table', { class: 'tbl' }, el('thead', null, el('tr', null, ['Department', 'Description', 'Employees', ''].map(h => el('th', { text: h })))),
        el('tbody', null, items.map(d => el('tr', null, el('td', null, el('b', { text: d.name })), el('td', { class: 'muted', text: d.description }), el('td', { text: d.employees }),
          el('td', { style: { textAlign: 'right', whiteSpace: 'nowrap' } }, el('button', { class: 'btn btn-sm', text: 'Edit', onclick: () => form(d) }), ' ',
            el('button', { class: 'btn btn-sm btn-danger', text: 'Remove', onclick: async () => { if (!await WS.confirm('Remove department', 'Remove "' + d.name + '"?', 'Remove', true)) return; try { await WS.del('/admin/departments/' + d.id); WS.toast('Department removed', 'ok'); load(); } catch (e) { WS.err(e); } } })))))));
    };
    load(); return el('div', null, el('div', { class: 'toolbar' }, el('button', { class: 'btn btn-primary', onclick: () => form(null) }, WS.icon('plus', 'ic'), 'New department')), host);
  });

  /* ── Application management ──────────────────────────────────────────── */
  WS.register('app-manager', 980, 580, () => {
    const host = el('div'); let meta = { icons: [], categories: [] };
    const load = async () => { try { const r = await WS.get('/admin/apps'); meta = r; render(r.items); } catch (e) { fail(host, e); } };
    const refreshDesktop = async () => { await WS.reloadApps(); load(); };
    const form = a => {
      const isNew = !a; a = a || { name: '', description: '', url: 'https://', icon: 'globe', color: '#2563eb', category: 'Other', roles: ['engineer'], pinned: false, enabled: true, kind: 'web' };
      const f = { name: el('input', { class: 'input', maxlength: 60, value: a.name }), desc: el('input', { class: 'input', maxlength: 160, value: a.description }), url: el('input', { class: 'input', maxlength: 500, value: a.url || '', type: 'url' }),
        color: el('input', { type: 'color', value: a.color, style: { width: '56px', height: '36px', border: 0, background: 'none' } }), cat: el('select', { class: 'input' }, meta.categories.map(c => opt(c, c, c === a.category))) };
      let icon = a.icon; const iconBox = el('div', { style: { display: 'flex', flexWrap: 'wrap', gap: '6px', maxHeight: '120px', overflow: 'auto' } });
      const drawIcons = () => { WS.clear(iconBox).append(...meta.icons.map(k => { const b = el('button', { type: 'button', class: 'btn btn-sm' + (k === icon ? ' btn-primary' : ''), title: k, onclick: () => { icon = k; drawIcons(); } }, WS.icon(k, 'ic')); return b; })); }; drawIcons();
      const roleBox = ['admin', 'engineer'].map(r => ({ r, cb: el('input', { type: 'checkbox', checked: a.roles.includes(r), disabled: a.admin_only }) }));
      const pinned = el('input', { type: 'checkbox', checked: a.pinned }), enabled = el('input', { type: 'checkbox', checked: a.enabled });
      WS.dialog({ title: isNew ? 'Add web application' : 'Configure ' + a.name, wide: true,
        body: el('div', null, el('div', { class: 'formgrid' }, WS.field('Name', f.name), WS.field('Category', f.cat), el('div', { class: 'full' }, WS.field('Description', f.desc)),
          a.kind === 'builtin' ? null : el('div', { class: 'full' }, WS.field('Website address (https://…)', f.url, a.kind === 'local' ? 'Official site shown on the launch page.' : null)), el('div', null, WS.field('Colour', f.color)), el('div', { class: 'full' }, WS.field('Icon', iconBox))),
          el('div', { style: { display: 'flex', gap: '18px', flexWrap: 'wrap', fontSize: '13px' } },
            a.admin_only ? el('span', { class: 'muted', text: 'Administrator-only tool: access cannot be extended to engineers.' }) : roleBox.map(({ r, cb }) => el('label', null, cb, ' ' + (r === 'admin' ? 'Administrators' : 'Engineers') + ' can use')),
            el('label', null, pinned, ' Pinned to taskbar'), el('label', null, enabled, ' Enabled'))),
        actions: [{ label: 'Cancel' }, { label: 'Save', primary: true, onClick: async () => {
          const data = { name: f.name.value, description: f.desc.value, url: f.url.value, icon, color: f.color.value, category: f.cat.value, roles: roleBox.filter(x => x.cb.checked).map(x => x.r), pinned: pinned.checked, enabled: enabled.checked };
          await (isNew ? WS.post('/admin/apps', data) : WS.put('/admin/apps/' + a.id, data)); WS.toast('Application saved', 'ok'); refreshDesktop(); } }] });
    };
    const render = items => {
      WS.clear(host);
      host.append(el('table', { class: 'tbl' }, el('thead', null, el('tr', null, ['Application', 'Type', 'Available to', 'Taskbar', 'Status', ''].map(h => el('th', { text: h })))),
        el('tbody', null, items.map(a => el('tr', null, el('td', null, el('div', { class: 'person' }, WS.tile(a, 32), el('div', null, el('b', { text: a.name }), el('small', { text: a.category })))),
          el('td', { text: a.kind === 'builtin' ? 'Built in' : a.kind === 'local' ? 'Desktop software' : 'Web app' }), el('td', { text: a.roles.length ? a.roles.map(r => r === 'admin' ? 'Admin' : 'Engineer').join(', ') : 'Nobody' }),
          el('td', { text: a.pinned ? 'Pinned' : '—' }), el('td', null, el('span', { class: 'badge ' + (a.enabled ? 'ok' : 'off'), text: a.enabled ? 'Enabled' : 'Disabled' })),
          el('td', { style: { textAlign: 'right', whiteSpace: 'nowrap' } }, el('button', { class: 'btn btn-sm', text: 'Configure', onclick: () => form(a) }), ' ',
            a.is_system ? null : el('button', { class: 'btn btn-sm btn-danger', text: 'Remove', onclick: async () => { if (!await WS.confirm('Remove application', 'Remove the "' + a.name + '" shortcut for everyone?', 'Remove', true)) return; try { await WS.del('/admin/apps/' + a.id); WS.toast('Shortcut removed', 'ok'); refreshDesktop(); } catch (e) { WS.err(e); } } })))))));
    };
    load(); return el('div', null, el('div', { class: 'toolbar' }, el('button', { class: 'btn btn-primary', onclick: () => form(null) }, WS.icon('plus', 'ic'), 'Add web application'), el('span', { class: 'muted', text: 'Built-in tools can be hidden or re-assigned but not deleted.' })), host);
  });

  /* ── Activity log ────────────────────────────────────────────────────── */
  WS.register('audit-log', 900, 520, () => {
    const q = el('input', { class: 'input grow', placeholder: 'Filter by action, person or detail…' }), host = el('div');
    const load = async () => {
      try { const r = await WS.get('/admin/audit?limit=200&q=' + encodeURIComponent(q.value.trim())); WS.clear(host);
        if (!r.items.length) return host.append(el('div', { class: 'empty', text: 'No activity recorded.' }));
        host.append(el('table', { class: 'tbl' }, el('thead', null, el('tr', null, ['When', 'Who', 'Action', 'Detail', 'IP'].map(h => el('th', { text: h })))), el('tbody', null, r.items.map(i => el('tr', null, el('td', { text: WS.fmtDateTime(i.created_at), style: { whiteSpace: 'nowrap' } }), el('td', { text: i.actor_label || 'System' }), el('td', null, el('span', { class: 'badge', text: i.action.replace(/_/g, ' ') })), el('td', { text: i.detail }), el('td', { class: 'muted', text: i.ip || '' }))))));
      } catch (e) { fail(host, e); } };
    let t; q.addEventListener('input', () => { clearTimeout(t); t = setTimeout(load, 250); }); load();
    return el('div', null, el('div', { class: 'toolbar' }, q, el('button', { class: 'btn', text: 'Refresh', onclick: load })), host);
  });

  /* ── System settings ─────────────────────────────────────────────────── */
  WS.register('system-settings', 600, 520, () => {
    const root = el('div', { class: 'pad' }, loading());
    (async () => {
      try {
        const { settings: s, rules } = await WS.get('/admin/settings');
        const defs = [['company_name', 'Company name', 'text'], ['session_idle_minutes', 'Sign out after inactivity (minutes)'], ['session_max_hours', 'Maximum session length (hours)'], ['max_failed_logins', 'Failed sign-ins before lockout'], ['lockout_minutes', 'Lockout duration (minutes)'], ['min_password_length', 'Minimum password length']];
        const inputs = {};
        WS.clear(root).append(el('div', { class: 'card' }, el('h3', { text: 'Security & session policy' }), el('div', { class: 'formgrid' }, defs.map(([k, label, type]) => {
          const inp = inputs[k] = el('input', { class: 'input', value: s[k], type: type || 'number', min: rules[k] ? rules[k][0] : null, max: rules[k] ? rules[k][1] : null, maxlength: type ? 60 : null });
          return WS.field(label, inp, rules[k] ? 'Allowed: ' + rules[k][0] + ' to ' + rules[k][1] : null); })),
          el('button', { class: 'btn btn-primary', text: 'Save settings', onclick: async () => { const d = {}; defs.forEach(([k]) => d[k] = inputs[k].value); try { await WS.put('/admin/settings', d); WS.toast('Settings saved', 'ok'); } catch (e) { WS.err(e); } } })),
          el('p', { class: 'muted', style: { fontSize: '12px' }, text: 'Changes apply to new sign-ins and session checks immediately.' }));
      } catch (e) { fail(root, e); }
    })();
    return root;
  });
})();
