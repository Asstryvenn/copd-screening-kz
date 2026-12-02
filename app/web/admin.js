// Tynys: админ-панель. Разделы: обзор, люди, подписки, врачи, ИИ.
(function () {
  const TX = window.TX;
  const { $, esc } = TX;
  const S = { tab: 'home', users: [], q: '', plans: null, ai: null, models: [] };
  const TABS = [['home', 'Обзор'], ['users', 'Люди'], ['subs', 'Подписки'], ['docs', 'Врачи'], ['ai', 'ИИ']];
  const PLAN_NAME = { free: 'Бесплатно', plus: 'Plus', clinic: 'Клиника' };
  const date = (t) => (t ? TX.fmtDay(new Date(t * 1000), true) : '');

  TX.screens.admin = () => `<div class="admin">
    <div class="admhead"><h2>Админ-панель</h2><p class="muted small">Вы вошли как ${esc(TX.user ? TX.user.email : '')}</p></div>
    <nav class="admtabs" role="tablist">${TABS.map(([k, l]) => `<button role="tab" class="${S.tab === k ? 'on' : ''}" data-tab="${k}" aria-selected="${S.tab === k}">${l}</button>`).join('')}</nav>
    <div id="admbody" class="stack"><div class="muted">Загружаю…</div></div>
    <button class="linkbtn backlink" id="admback">← В профиль</button></div>`;

  const flash = (t, bad) => {
    const el = document.createElement('div');
    el.className = 'toast ' + (bad ? 'bad' : 'ok');
    el.textContent = TX.t(t);
    document.body.appendChild(el);
    setTimeout(() => el.classList.add('out'), 2200);
    setTimeout(() => el.remove(), 2600);
  };
  const run = async (fn, okMsg) => { try { const r = await fn(); if (okMsg) flash(okMsg); return r; } catch (e) { flash(e.message, true); return null; } };

  // ---------- обзор ----------
  async function home(box) {
    const [s, rq, ai] = await Promise.all([TX.api('/api/admin/summary'), TX.api('/api/admin/plan-requests'), TX.api('/api/admin/ai')]);
    const newReq = rq.requests.filter((r) => r.status === 'new').length;
    const T = [['users', 'людей'], ['checks', 'проверок'], ['nights', 'ночей'], ['doctors', 'врачей']];
    box.innerHTML = `<div class="tiles">${T.map(([k, l]) => `<div class="tile"><b>${s[k]}</b><span>${l}</span></div>`).join('')}</div>
      <div class="card stack"><h3>Что требует внимания</h3>
        <button class="todo ${newReq ? 'hot' : ''}" data-go="subs"><span>Заявки на подписку</span><b>${newReq ? newReq + ' новых' : 'нет новых'}</b></button>
        <button class="todo ${ai.enabled ? '' : 'hot'}" data-go="ai"><span>ИИ-помощник</span><b>${ai.enabled ? 'подключён' : 'не подключён'}</b></button>
        <button class="todo" data-go="docs"><span>Активные коды врачей</span><b>${s.codes_active}</b></button></div>`;
    box.querySelectorAll('[data-go]').forEach((b) => (b.onclick = () => { S.tab = b.dataset.go; TX.render(); }));
  }

  // ---------- люди ----------
  async function users(box) {
    box.innerHTML = `<input type="search" id="u_q" placeholder="Поиск по email или имени" value="${esc(S.q)}">
      <div class="card stack"><h3>Добавить администратора</h3><p class="muted small">Человек сначала регистрируется в приложении, потом введите его email.</p>
        <form class="inline" id="admform"><input type="email" id="adm_email" placeholder="email@mail.kz" required><button class="primary">Добавить</button></form></div>
      <div id="u_list" class="stack"></div>`;
    $('#admform').onsubmit = async (e) => { e.preventDefault(); if (await run(() => TX.api('/api/admin/admins', { json: { email: $('#adm_email').value } }), 'Администратор добавлен')) { $('#adm_email').value = ''; list(); } };
    let t = null;
    $('#u_q').oninput = () => { S.q = $('#u_q').value; clearTimeout(t); t = setTimeout(list, 250); };
    async function list() {
      const j = await TX.api('/api/admin/users?q=' + encodeURIComponent(S.q));
      $('#u_list').innerHTML = j.users.map((u) => {
        const doc = u.role === 'doctor' && u.doctor_verified;
        const tags = [PLAN_NAME[u.plan] || u.plan, doc ? 'врач' : '', u.is_admin ? 'админ' : ''].filter(Boolean);
        return `<details class="person"><summary>${TX.avatarSvg('a1')}<span class="pname"><b>${esc(u.name || u.email)}</b><small>${esc(u.email)}</small><span class="tags">${tags.map((x) => `<i class="tag ${x === 'админ' ? 'adm' : x === 'врач' ? 'doc' : ''}">${x}</i>`).join('')}</span></span></summary>
          <div class="pact">
            <label class="field">Тариф<select data-plan="${esc(u.id)}">${['free', 'plus', 'clinic'].map((p) => `<option value="${p}" ${u.plan === p ? 'selected' : ''}>${PLAN_NAME[p]}</option>`).join('')}</select></label>
            <label class="field">Срок<select data-days="${esc(u.id)}"><option value="30">30 дней</option><option value="90">90 дней</option><option value="365">1 год</option><option value="">бессрочно</option></select></label>
            <button class="block" data-saveplan="${esc(u.id)}">Сохранить тариф</button>
            <button class="block" data-doc="${esc(u.id)}" data-v="${doc ? 0 : 1}">${doc ? 'Снять роль врача' : 'Подтвердить как врача'}</button>
            ${u.is_admin ? (u.admin_from_env || u.email === TX.user.email ? '<p class="muted small">Главный администратор (задан на сервере), снять нельзя.</p>' : `<button class="block danger" data-unadmin="${esc(u.email)}">Снять администратора</button>`) : `<button class="block" data-admin="${esc(u.email)}">Сделать администратором</button>`}
            <p class="muted small">Зарегистрирован ${date(u.created_at)}${u.plan_until ? ` · тариф до ${date(u.plan_until)}` : ''}</p></div></details>`;
      }).join('') || '<p class="muted">Никого не нашли.</p>';
      const L = $('#u_list');
      L.querySelectorAll('[data-saveplan]').forEach((b) => (b.onclick = async () => {
        const id = b.dataset.saveplan;
        const days = L.querySelector(`[data-days="${id}"]`).value;
        if (await run(() => TX.api(`/api/admin/users/${encodeURIComponent(id)}/plan`, { json: { plan: L.querySelector(`[data-plan="${id}"]`).value, days: days ? +days : null } }), 'Тариф сохранён')) list();
      }));
      L.querySelectorAll('[data-doc]').forEach((b) => (b.onclick = async () => { if (await run(() => TX.api(`/api/admin/users/${encodeURIComponent(b.dataset.doc)}/doctor`, { json: { verified: b.dataset.v === '1' } }), 'Готово')) list(); }));
      L.querySelectorAll('[data-admin]').forEach((b) => (b.onclick = async () => { if (await run(() => TX.api('/api/admin/admins', { json: { email: b.dataset.admin } }), 'Администратор добавлен')) list(); }));
      L.querySelectorAll('[data-unadmin]').forEach((b) => (b.onclick = async () => { if (await run(() => TX.api('/api/admin/admins/' + encodeURIComponent(b.dataset.unadmin), { method: 'DELETE' }), 'Администратор снят')) list(); }));
    }
    list();
  }

  // ---------- подписки ----------
  async function subs(box) {
    const [pl, rq] = await Promise.all([TX.api('/api/plans'), TX.api('/api/admin/plan-requests')]);
    S.plans = pl.plans;
    const reqs = rq.requests;
    box.innerHTML = `<div class="card stack"><h3>Заявки</h3>${reqs.length ? reqs.map((r) => `<div class="reqrow ${r.status}"><div><b>${esc(r.email || '')}</b><small>${PLAN_NAME[r.plan]} · ${date(r.created_at)}${r.note ? ' · ' + esc(r.note) : ''}</small></div>
        ${r.status === 'new' ? `<div class="reqbtns"><button class="mini primary" data-grant="${esc(r.user_id)}" data-plan="${esc(r.plan)}">Включить на 30 дней</button><button class="mini" data-close="${r.id}">Отклонить</button></div>` : `<span class="tag">${r.status === 'done' ? 'включено' : 'закрыто'}</span>`}</div>`).join('') : '<p class="muted small">Заявок пока нет. Люди оставляют их на экране «Подписка».</p>'}</div>
      <form class="card stack" id="planform"><h3>Тарифы и лимиты</h3><p class="muted small">Пустое поле = без ограничений. Цену пишите как покажете людям, например «… ₸ в месяц».</p>
        ${['free', 'plus', 'clinic'].map((id) => { const p = S.plans[id]; return `<fieldset class="planedit"><legend>${esc(p.title)}</legend>
          ${id === 'free' ? '' : `<label class="field">Цена<input type="text" name="${id}.price" value="${esc(p.price || '')}" placeholder="не указана"></label>`}
          <div class="row"><label class="field">ИИ, сообщ. в день<input type="number" min="0" name="${id}.ai_per_day" value="${p.ai_per_day ?? ''}"></label>
          <label class="field">Шагов пути<input type="number" min="0" name="${id}.rehab_nodes" value="${p.rehab_nodes ?? ''}"></label></div>
          <label class="field">QR-осмотров одновременно<input type="number" min="0" name="${id}.campaigns" value="${p.campaigns ?? ''}"></label></fieldset>`; }).join('')}
        <button class="primary block">Сохранить тарифы</button></form>`;
    box.querySelectorAll('[data-grant]').forEach((b) => (b.onclick = async () => { if (await run(() => TX.api(`/api/admin/users/${encodeURIComponent(b.dataset.grant)}/plan`, { json: { plan: b.dataset.plan, days: 30 } }), 'Тариф включён')) subs(box); }));
    box.querySelectorAll('[data-close]').forEach((b) => (b.onclick = async () => { if (await run(() => TX.api('/api/admin/plan-requests/' + b.dataset.close, { method: 'DELETE' }), 'Заявка закрыта')) subs(box); }));
    $('#planform').onsubmit = async (e) => {
      e.preventDefault();
      const out = {};
      new FormData(e.target).forEach((v, k) => { const [id, f] = k.split('.'); (out[id] = out[id] || {})[f] = v === '' ? null : f === 'price' ? v : +v; });
      if (await run(() => TX.api('/api/admin/plans', { method: 'PUT', json: { plans: out } }), 'Тарифы сохранены')) subs(box);
    };
  }

  // ---------- врачи ----------
  async function docs(box) {
    const j = await TX.api('/api/admin/doctor-codes');
    box.innerHTML = `<div class="card stack"><h3>Новый код для клиники</h3><p class="muted small">Отдайте код клинике. Врач вводит его при регистрации, и у него открывается кабинет врача.</p>
        <form class="inline" id="codeform"><input type="text" id="code_label" maxlength="80" placeholder="Название клиники"><button class="primary">Создать</button></form></div>
      <div class="card stack"><h3>Коды</h3>${j.codes.length ? j.codes.map((c) => `<div class="reqrow ${c.active ? '' : 'closed'}"><div><b class="mono">${esc(c.code)}</b><small>${esc(c.label || 'без названия')} · использован ${c.used} раз</small></div>
        ${c.active ? `<div class="reqbtns"><button class="mini" data-copy="${esc(c.code)}">Копировать</button><button class="mini" data-revoke="${esc(c.code)}">Отозвать</button></div>` : '<span class="tag">отозван</span>'}</div>`).join('') : '<p class="muted small">Кодов пока нет.</p>'}</div>`;
    $('#codeform').onsubmit = async (e) => { e.preventDefault(); const r = await run(() => TX.api('/api/admin/doctor-codes', { json: { label: $('#code_label').value } })); if (r) { flash('Код создан: ' + r.code); docs(box); } };
    box.querySelectorAll('[data-copy]').forEach((b) => (b.onclick = async () => { try { await navigator.clipboard.writeText(b.dataset.copy); flash('Скопировано'); } catch (e) { flash('Не удалось скопировать', true); } }));
    box.querySelectorAll('[data-revoke]').forEach((b) => (b.onclick = async () => { if (await run(() => TX.api('/api/admin/doctor-codes/' + encodeURIComponent(b.dataset.revoke), { method: 'DELETE' }), 'Код отозван')) docs(box); }));
  }

  // ---------- ИИ: три шага ----------
  async function ai(box) {
    S.ai = await TX.api('/api/admin/ai');
    const hasKey = !!S.ai.key;
    const keyOk = hasKey && S.ai.key.startsWith('sk-');
    box.innerHTML = `<div class="aistatus ${S.ai.enabled ? 'ok' : ''}"><b>${S.ai.enabled ? 'ИИ-помощник работает' : 'ИИ-помощник не подключён'}</b><span>${S.ai.enabled ? `Модель: ${esc(S.ai.model)}` : 'Пройдите три шага ниже.'}</span></div>
      <ol class="steps3">
        <li class="${keyOk ? 'done' : 'now'}"><h3>Вставьте ключ OpenAI</h3>
          <p class="muted small">Ключ берут на сайте platform.openai.com → API keys → Create new secret key. Он начинается с <b>sk-</b>. ${hasKey ? `Сейчас сохранён: <span class="mono">${esc(S.ai.key)}</span>` : ''}</p>
          ${hasKey && !keyOk ? `<div class="notice bad small">${TX.t('Сохранённый ключ не похож на ключ OpenAI: он должен начинаться с sk-. Вставьте правильный.')}</div>` : ''}
          <form class="inline" id="keyform"><input type="password" id="ai_key" autocomplete="off" placeholder="sk-…"><button class="primary">Сохранить</button></form></li>
        <li class="${!hasKey ? '' : S.models.length ? 'done' : 'now'}"><h3>Получите список моделей</h3>
          <p class="muted small">Приложение спросит у OpenAI, какие модели доступны вашему ключу. Если ключ неверный, здесь появится ошибка.</p>
          <button class="block" id="ai_load" ${hasKey ? '' : 'disabled'}>Получить список</button></li>
        <li class="${S.ai.enabled ? 'done' : S.models.length ? 'now' : ''}"><h3>Выберите модель</h3>
          <select id="ai_model" ${S.models.length ? '' : 'disabled'}>${S.models.length ? S.models.map((m) => `<option ${m === S.ai.model ? 'selected' : ''}>${esc(m)}</option>`).join('') : `<option>${S.ai.model ? esc(S.ai.model) : 'сначала шаг 2'}</option>`}</select>
          <button class="primary block" id="ai_pick" ${S.models.length ? '' : 'disabled'}>Включить помощника</button></li></ol>`;
    $('#keyform').onsubmit = async (e) => {
      e.preventDefault();
      const k = $('#ai_key').value.trim();
      if (!k.startsWith('sk-')) { flash('Ключ OpenAI начинается с sk-. Проверьте, что скопировали secret key.', true); return; }
      if (await run(() => TX.api('/api/admin/ai', { method: 'PUT', json: { api_key: k } }), 'Ключ сохранён')) { S.models = []; ai(box); }
    };
    $('#ai_load').onclick = async () => {
      $('#ai_load').disabled = true; $('#ai_load').textContent = TX.t('Спрашиваю OpenAI…');
      const j = await run(() => TX.api('/api/admin/ai/models'));
      if (j) {
        const chat = j.models.filter((m) => /gpt|^o\d|chat/i.test(m) && !/embedding|whisper|tts|dall|image|audio|realtime|moderation|transcribe|search/i.test(m));
        S.models = chat.length ? chat : j.models;
        flash('Моделей найдено: ' + S.models.length);
      }
      ai(box);
    };
    $('#ai_pick').onclick = async () => { if (await run(() => TX.api('/api/admin/ai', { method: 'PUT', json: { model: $('#ai_model').value } }), 'Помощник включён')) ai(box); };
  }

  const VIEWS = { home, users, subs, docs, ai };
  TX.binders.admin = async () => {
    $('#admback').onclick = () => TX.go('profile');
    document.querySelectorAll('.admtabs [data-tab]').forEach((b) => (b.onclick = () => { S.tab = b.dataset.tab; TX.render(); }));
    const box = $('#admbody');
    if (!TX.user || !TX.user.is_admin) {
      box.innerHTML = `<div class="notice bad">${TX.t('Этот аккаунт не администратор.')} ${TX.t('Войдите под email администратора.')}</div><button class="block" id="relog">${TX.t('Войти под другим аккаунтом')}</button>`;
      $('#relog').onclick = async () => { try { await TX.api('/api/auth/logout', { method: 'POST' }); } catch (e) { /* всё равно выходим */ } TX.setToken(null); TX.user = null; TX.requireLogin('admin'); };
      return;
    }
    try { await VIEWS[S.tab](box); } catch (e) {
      box.innerHTML = `<div class="notice bad">${esc(e.message)}</div>`;
      if (e.status === 403) { await TX.loadUser(); TX.render(); }
    }
  };
})();
