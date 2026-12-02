// Tynys: настройки (тема, язык, разрешения, конфиденциальность) и отчёт для врача.
(function () {
  const TX = window.TX;
  const { $, esc } = TX;

  const seg = (id, opts, cur) => `<div class="seg" id="${id}" role="radiogroup">${opts.map(([v, l]) => `<label class="choice ${cur === v ? 'sel' : ''}"><input type="radio" name="${id}" value="${v}" ${cur === v ? 'checked' : ''}> ${l}</label>`).join('')}</div>`;
  const toggle = (id, text, on, hint) => `<label class="checkline setrow"><span class="settext">${text}${hint ? `<small>${hint}</small>` : ''}</span><input type="checkbox" id="${id}" ${on ? 'checked' : ''}></label>`;

  // ---------- разрешения ----------
  const PERM = {
    mic: { name: 'Микрофон', why: 'Нужен для записи кашля.' },
    wake: { name: 'Экран не гаснет', why: 'Нужен для ночной записи: пока экран включён, запись идёт.' },
    storage: { name: 'Постоянное хранилище', why: 'Позволяет хранить ночную запись на телефоне, если пропал интернет.' },
    notify: { name: 'Уведомления', why: 'Для напоминаний. Пока не используются.' },
  };
  async function permState(k) {
    try {
      if (k === 'mic') {
        if (!navigator.permissions) return 'unknown';
        const s = await navigator.permissions.query({ name: 'microphone' });
        return s.state; // granted / denied / prompt
      }
      if (k === 'notify') return 'Notification' in window ? ({ granted: 'granted', denied: 'denied', default: 'prompt' })[Notification.permission] : 'unsupported';
      if (k === 'wake') return 'wakeLock' in navigator ? 'granted' : 'unsupported';
      if (k === 'storage') return navigator.storage && navigator.storage.persisted ? ((await navigator.storage.persisted()) ? 'granted' : 'prompt') : 'unsupported';
    } catch (e) { /* не поддерживается: покажем «неизвестно» */ }
    return 'unknown';
  }
  async function askPerm(k) {
    try {
      if (k === 'mic') { const s = await navigator.mediaDevices.getUserMedia({ audio: true }); s.getTracks().forEach((t) => t.stop()); }
      if (k === 'notify') await Notification.requestPermission();
      if (k === 'storage') await navigator.storage.persist();
      if (k === 'wake') { const w = await navigator.wakeLock.request('screen'); await w.release(); }
    } catch (e) { /* отказ человека: статус покажет «запрещено» */ }
  }
  const BADGE = { granted: ['Разрешено', 'ok'], denied: ['Запрещено', 'bad'], prompt: ['Не спрашивали', 'warn'], unsupported: ['Не поддерживается', 'muted'], unknown: ['Неизвестно', 'muted'] };
  TX.askNightPermissions = async () => { await askPerm('mic'); await askPerm('storage'); };

  async function permsHtml() {
    const rows = [];
    for (const k of Object.keys(PERM)) {
      const st = await permState(k);
      const [label, cls] = BADGE[st];
      rows.push(`<div class="permrow"><div class="permtext"><b>${PERM[k].name}</b><small>${PERM[k].why}</small></div><div class="permside"><span class="pill ${cls}">${label}</span>${st === 'prompt' || st === 'unknown' ? `<button class="mini" data-perm="${k}">Разрешить</button>` : ''}</div></div>`);
    }
    return rows.join('');
  }

  // ---------- экран настроек ----------
  TX.screens.settings = () => {
    const p = (TX.user && TX.user.prefs) || {};
    return `<div class="stack"><h2>Настройки</h2>
      ${TX.user ? `<div class="card stack"><h3>Профиль</h3>
        <div class="muted small">Аватарка</div><div class="avpick" id="avpick" role="radiogroup">${Object.keys(TX.AVATARS).map((k) => `<button type="button" class="avopt ${((TX.user.profile || {}).avatar || 'a1') === k ? 'sel' : ''}" data-av="${k}" aria-label="Аватарка ${k.slice(1)}">${TX.avatarSvg(k)}</button>`).join('')}</div>
        <label class="field">Фамилия и имя<input type="text" id="pname" maxlength="120" value="${esc((TX.user.profile || {}).full_name || '')}"></label>
        <div class="row"><label class="field">Возраст<input type="number" id="page" min="14" max="110" value="${esc((TX.user.profile || {}).age || '')}"></label>
        <label class="field">Пол<select id="psex"><option value="">—</option><option value="m" ${(TX.user.profile || {}).sex === 'm' ? 'selected' : ''}>Мужской</option><option value="f" ${(TX.user.profile || {}).sex === 'f' ? 'selected' : ''}>Женский</option></select></label></div>
        <button class="block" id="psave">Сохранить профиль</button><div class="small" id="pmsg" role="status"></div></div>` : ''}
      <div class="card stack"><h3>Внешний вид</h3>
        <div><div class="muted small">Тема</div>${seg('theme', [['system', 'Авто'], ['light', 'Светлая'], ['dark', 'Тёмная']], TX.theme)}</div>
        <div><div class="muted small">Язык</div>${seg('lang', [['ru', 'Русский'], ['kk', 'Қазақша']], TX.lang)}</div></div>
      <div class="card stack"><h3>Разрешения</h3><div id="perms" class="stack"><div class="muted">Проверяю…</div></div></div>
      <div class="card stack"><h3>Конфиденциальность</h3>
        ${TX.user ? `${toggle('p_ai', 'Передавать ИИ-чату мою зону риска и итоги ночей', p.ai_context, 'По умолчанию выключено. Без этого чат отвечает только на ваши вопросы.')}
        ${toggle('p_res', 'Разрешить использовать обезличенные данные для исследования', p.research, 'Без email. По умолчанию выключено.')}
        <div class="err" id="preferr"></div>` : '<p class="muted small">Настройки приватности аккаунта доступны после входа.</p>'}
        <details><summary>Какие данные хранятся и где</summary><div class="stack small" style="margin-top:12px">
          <p><b>Звук не сохраняется.</b> Запись кашля и ночная запись разбираются в памяти, остаются только числа (сколько кашлей и когда).</p>
          <p>В аккаунте хранятся email, итоги ночей и отметки упражнений. Пароль хранится только в виде хэша.</p>
          <p>Сообщения ИИ-чату отправляются во внешний сервис OpenAI (США) и не сохраняются на сервере Tynys. Не пишите в чат имя, телефон и адрес.</p>
          <p>Вы можете скачать все свои данные или удалить аккаунт в любой момент.</p>
          <p class="muted">Текст политики конфиденциальности — черновик, его должен проверить юрист. Хранение данных на сервере в Казахстане для запуска ещё предстоит обеспечить.</p></div></details>
        ${TX.user ? '<button class="block" id="dlmine">Скачать мои данные</button>' : ''}
      </div>
      <div class="card stack"><h3>Подсказки</h3><p class="muted small">При первом открытии экрана приложение подсвечивает, куда нажимать.</p><button class="block" id="tourreset">Показать подсказки снова</button></div>
      <div class="card stack"><h3>Для врача</h3><p class="muted small">Сводка: последняя проверка, ночи и упражнения. Её можно распечатать или сохранить в PDF.</p><button class="block" id="goreport">Открыть отчёт для врача</button></div>
      <button class="linkbtn backlink" id="setback">← Назад</button></div>`;
  };

  TX.binders.settings = async () => {
    const root = $('#view');
    root.querySelectorAll('#theme input').forEach((i) => (i.onchange = () => { TX.setTheme(i.value); root.querySelectorAll('#theme .choice').forEach((c) => c.classList.toggle('sel', c.querySelector('input').checked)); }));
    root.querySelectorAll('#lang input').forEach((i) => (i.onchange = () => TX.setLang(i.value)));
    $('#setback').onclick = () => TX.go(TX.user ? 'profile' : 'intro');
    $('#goreport').onclick = () => TX.go('report');
    $('#tourreset').onclick = () => { TX.resetTours(); TX.go('intro'); };
    const msg = (t, bad) => { const m = $('#pmsg'); if (m) { m.textContent = t; m.className = 'small ' + (bad ? 'err' : 'okmsg'); } };
    const saveProfile = async (body) => {
      try { const j = await TX.api('/api/me/profile', { method: 'PUT', json: body }); TX.user.profile = j.profile; msg('Сохранено'); return true; } catch (e) { msg(e.message, true); return false; }
    };
    root.querySelectorAll('[data-av]').forEach((b) => (b.onclick = async () => {
      if (await saveProfile({ avatar: b.dataset.av })) {
        root.querySelectorAll('[data-av]').forEach((x) => x.classList.toggle('sel', x === b));
        const av = $('#avbtn'); if (av) av.innerHTML = TX.avatarSvg(b.dataset.av);
      }
    }));
    const ps = $('#psave');
    if (ps) ps.onclick = () => {
      const age = parseInt($('#page').value, 10);
      saveProfile({ full_name: $('#pname').value, age: Number.isFinite(age) ? age : null, sex: $('#psex').value || null });
    };
    const dl = $('#dlmine');
    if (dl) dl.onclick = async () => {
      try {
        const j = await TX.api('/api/me/export');
        const a = document.createElement('a');
        a.href = URL.createObjectURL(new Blob([JSON.stringify(j, null, 2)], { type: 'application/json' }));
        a.download = 'tynys-my-data.json';
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 4000);
      } catch (e) { const er = $('#preferr'); if (er) er.textContent = e.message; }
    };
    const save = async () => {
      try {
        const j = await TX.api('/api/me/prefs', { method: 'PUT', json: { ai_context: $('#p_ai').checked, research: $('#p_res').checked } });
        TX.user.prefs = j.prefs;
      } catch (e) { $('#preferr').textContent = e.message; }
    };
    ['#p_ai', '#p_res'].forEach((s) => { const el = $(s); if (el) el.onchange = save; });
    const box = $('#perms');
    const draw = async () => {
      box.innerHTML = await permsHtml();
      box.querySelectorAll('[data-perm]').forEach((b) => (b.onclick = async () => { await askPerm(b.dataset.perm); draw(); }));
    };
    draw();
  };

  // ---------- отчёт для врача ----------
  TX.screens.report = () => `<div class="stack report"><h2>Отчёт для врача</h2><div id="reportbody"><div class="muted">Собираю данные…</div></div>
    <div class="actions noprint"><button id="repback" class="iconbtn" aria-label="Назад"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M15 5l-7 7 7 7"/></svg></button><button class="primary" id="repprint">Распечатать или сохранить в PDF</button></div></div>`;
  TX.binders.report = async () => {
    $('#repback').onclick = () => TX.go('settings');
    $('#repprint').onclick = () => window.print();
    const box = $('#reportbody');
    if (!TX.user) { box.innerHTML = TX.lockCard('Отчёт собирается из данных вашего аккаунта.', 'report'); TX.wireLogin(box); $('#repprint').disabled = true; return; }
    try {
      const [ex, st] = await Promise.all([TX.api('/api/me/export'), TX.api('/api/rehab/stats?today=' + TX.dayKey()).catch(() => null)]);
      const lc = ex.last_check;
      const nights = ex.nights.slice(-14).reverse();
      box.innerHTML = `<p class="muted small">Сформировано ${TX.fmtDay(new Date(), true)}. Это не диагноз: приложение оценивает риск и считает кашель, решение принимает врач.</p>
        <div class="card stack"><h3>Оценка риска по анкете</h3>${lc ? `<div class="verdict-mini ${esc(lc.zone)}"><b>${esc(TX.ZONE[lc.zone])}</b><span>${TX.fmtDate(lc.at)}</span></div>` : '<p class="muted">Проверка не пройдена.</p>'}</div>
        <div class="card stack"><h3>Ночной кашель</h3>${nights.length ? `<table class="rtable"><thead><tr><th>Дата</th><th>Записано</th><th>Кашлей</th><th>В час</th></tr></thead><tbody>${nights.map((n) => `<tr><td>${TX.fmtDate(n.started_at)}</td><td>${TX.fmtDur(n.covered_s)}</td><td>${n.coughs}</td><td>${n.per_hour === null ? '—' : n.per_hour}</td></tr>`).join('')}</tbody></table><p class="muted small">Подсчёт ночью не проверен клинически: храп и другие звуки могут считаться кашлем.</p>` : '<p class="muted">Ночей пока нет.</p>'}</div>
        ${st ? `<div class="card stack"><h3>Упражнения</h3><p>Дней подряд: <b>${st.streak}</b>. Очков за неделю: <b>${st.days.reduce((a, d) => a + d.xp, 0)}</b>.</p></div>` : ''}`;
    } catch (e) { box.innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; }
  };
})();
