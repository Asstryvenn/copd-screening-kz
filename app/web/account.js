// Tynys: общие помощники, вход, регистрация и профиль. Остальные модули (night.js, rehab.js) используют window.TX.
(function () {
  const TX = (window.TX = { screens: {}, binders: {}, user: null, token: null, state: null, after: null });
  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const ls = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* нет хранилища: работаем без него */ } },
    del(k) { try { localStorage.removeItem(k); } catch (e) { /* ничего */ } },
  };
  Object.assign(TX, { $, esc });
  TX.token = ls.get('tynys_token');

  TX.ZONE = { low: 'Низкий риск', medium: 'Средний риск', high: 'Высокий риск' };
  TX.plural = (n, a, b, c) => {
    const m = n % 10, k = n % 100;
    if (m === 1 && k !== 11) return a;
    if (m >= 2 && m <= 4 && (k < 12 || k > 14)) return b;
    return c;
  };
  const pad = (n) => String(n).padStart(2, '0');
  TX.dayKey = (d = new Date()) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  TX.fmtDate = (ts) => TX.fmtDay(new Date(ts * 1000));
  TX.fmtDur = (s) => {
    const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60), kk = TX.lang === 'kk';
    return h ? `${h} ${kk ? 'сағ' : 'ч'} ${m} ${kk ? 'мин' : 'мин'}` : `${m} мин`;
  };

  TX.setToken = (t) => {
    TX.token = t;
    if (t) ls.set('tynys_token', t); else ls.del('tynys_token');
  };

  // запрос к серверу; токен подставляется сам
  TX.api = async (path, opt = {}) => {
    const headers = {};
    let body;
    if (opt.json !== undefined) { headers['content-type'] = 'application/json'; body = JSON.stringify(opt.json); }
    else if (opt.body) { headers['content-type'] = opt.type || 'application/octet-stream'; body = opt.body; }
    if (TX.token) headers.authorization = 'Bearer ' + TX.token;
    let r;
    try {
      r = await fetch(path, { method: opt.method || (body ? 'POST' : 'GET'), headers, body });
    } catch (e) {
      const err = new Error('Нет связи с сервером');
      err.status = 0;
      throw err;
    }
    const j = await r.json().catch(() => ({}));
    if (r.status === 401 && TX.token) { TX.setToken(null); TX.user = null; }
    if (!r.ok) {
      const err = new Error(typeof j.detail === 'string' ? j.detail : 'Ошибка запроса');
      err.status = r.status;
      throw err;
    }
    return j;
  };
  TX.loadUser = async () => {
    if (!TX.token) { TX.user = null; return; }
    try { TX.user = await TX.api('/api/me'); } catch (e) { if (e.status === 401) TX.user = null; }
  };
  TX.requireLogin = (next) => { TX.after = next; TX.go('auth'); };

  const ICON = {
    lock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="11" width="14" height="9" rx="2.5"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>',
  };
  TX.lockCard = (what, next) => `<div class="card stack center"><div class="bigicon">${ICON.lock}</div><h3>Нужен вход в аккаунт</h3><p class="muted">${what}</p><button class="primary block" data-login="${next}">Войти или создать аккаунт</button></div>`;
  TX.wireLogin = (root) => root.querySelectorAll('[data-login]').forEach((b) => (b.onclick = () => TX.requireLogin(b.dataset.login)));

  // ---------- вход и регистрация ----------
  // Регистрация идёт по шагам: на каждой карточке один вопрос (как в приложениях Headspace, Duolingo, банков).
  const A = { mode: 'login', step: 0, dir: 1, google: undefined, d: { role: '', code: '', name: '', age: '', sex: '', email: '', pw: '', pw2: '', cons: false } };
  const EYE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
  const pwInput = (id, ac, val) => `<span class="pwwrap"><input type="password" id="${id}" autocomplete="${ac}" value="${esc(val)}"><button type="button" class="pweye" data-eye="${id}" aria-label="Показать пароль">${EYE}</button></span>`;
  const strength = (p) => { let s = 0; if (p.length >= 8) s++; if (p.length >= 12) s++; if (/[0-9]/.test(p) && /[a-zа-яё]/i.test(p)) s++; if (/[^0-9a-zа-яё]/i.test(p) || /[A-ZА-ЯЁ]/.test(p)) s++; return s; };
  const STR = ['', 'слабый', 'средний', 'хороший', 'сильный'];
  const opt = (name, val, cur, title, sub) => `<label class="optcard ${cur === val ? 'sel' : ''}"><input type="radio" name="${name}" value="${val}" ${cur === val ? 'checked' : ''}><b>${title}</b>${sub ? `<small>${sub}</small>` : ''}</label>`;

  // шаги регистрации: заголовок, тело, проверка
  const STEPS = () => {
    const d = A.d;
    const list = [
      { id: 'role', t: 'Кто вы?', s: 'От этого зависит, какие разделы будут в приложении.',
        body: () => `<div class="optlist" id="o_role">${opt('role', 'patient', d.role, 'Пациент или просто хочу проверить лёгкие', 'Проверка риска, ночной кашель, упражнения')}${opt('role', 'doctor', d.role, 'Врач', 'Нужен код от клиники-партнёра')}</div>`,
        check: () => (d.role ? '' : 'Выберите вариант') },
    ];
    if (d.role === 'doctor') list.push({ id: 'code', t: 'Код врача', s: 'Его выдаёт клиника-партнёр. Без кода кабинет врача не откроется: так пациенты не попадут в раздел для врачей.',
      body: () => `<input type="text" id="i_code" autocomplete="off" autocapitalize="characters" spellcheck="false" placeholder="Например, KZ-CLINIC-2026" value="${esc(d.code)}">`,
      read: () => { d.code = $('#i_code').value.trim(); }, check: () => (d.code.length >= 4 ? '' : 'Введите код врача') });
    list.push(
      { id: 'name', t: 'Как вас зовут?', s: 'Фамилия и имя. Их увидите только вы и, если покажете отчёт, ваш врач.',
        body: () => `<input type="text" id="i_name" autocomplete="name" maxlength="120" placeholder="Сапарова Айгерим" value="${esc(d.name)}">`,
        read: () => { d.name = $('#i_name').value.trim(); }, check: () => (d.name.length >= 2 ? '' : 'Укажите фамилию и имя') },
      { id: 'about', t: 'Возраст и пол', s: 'Подставятся в анкету проверки, чтобы не вводить их заново.',
        body: () => `<input type="number" id="i_age" inputmode="numeric" min="14" max="110" placeholder="Возраст, лет" value="${esc(d.age)}"><div class="optlist two" id="o_sex">${opt('sex', 'm', d.sex, 'Мужской')}${opt('sex', 'f', d.sex, 'Женский')}</div>`,
        read: () => { d.age = $('#i_age').value; }, check: () => (!(+d.age >= 14 && +d.age <= 110) ? 'Возраст: от 14 до 110 лет' : !d.sex ? 'Выберите пол' : '') },
      { id: 'email', t: 'Ваш email', s: 'Для входа в аккаунт. Рассылок не будет.',
        body: () => `<input type="email" id="i_email" autocomplete="email" inputmode="email" autocapitalize="off" spellcheck="false" placeholder="name@mail.kz" value="${esc(d.email)}">`,
        read: () => { d.email = $('#i_email').value.trim(); }, check: () => (/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(d.email) ? '' : 'Проверьте email') },
      { id: 'pw', t: 'Придумайте пароль', s: 'Не короче 8 символов. Повторите его, чтобы не ошибиться.',
        body: () => `${pwInput('i_pw', 'new-password', d.pw)}<div class="pwmeter" id="pwmeter"><i></i><i></i><i></i><i></i><span></span></div>${pwInput('i_pw2', 'new-password', d.pw2)}<div class="pwmatch" id="pwmatch"></div>`,
        read: () => { d.pw = $('#i_pw').value; d.pw2 = $('#i_pw2').value; }, check: () => (d.pw.length < 8 ? 'Пароль: не короче 8 символов' : d.pw !== d.pw2 ? 'Пароли не совпадают' : '') },
      { id: 'consent', t: 'Почти готово', s: 'Проверьте, что мы будем хранить.',
        body: () => `<ul class="keeplist"><li>${esc(d.name)}, ${esc(d.age)} ${TX.plural(+d.age, 'год', 'года', 'лет')}, ${d.sex === 'f' ? 'женский' : 'мужской'} пол</li><li>${esc(d.email)}</li><li>Итоги ночных замеров и отметки упражнений</li><li>Звук не сохраняется никогда</li></ul>
          <label class="checkline"><input type="checkbox" id="i_cons" ${d.cons ? 'checked' : ''}> <span>Согласен на хранение этих данных. Всё можно скачать или удалить в профиле.</span></label>`,
        read: () => { d.cons = $('#i_cons').checked; }, check: () => (d.cons ? '' : 'Нужно согласие на хранение данных аккаунта') },
    );
    return list;
  };

  TX.screens.auth = () => {
    if (A.mode === 'login') {
      return `<div class="authscreen login"><h2>Вход</h2><p class="muted">Ночные замеры, упражнения и отчёт для врача.</p>
        <div id="gbox" class="gbox"></div>
        <form id="authform" class="stack" novalidate>
          <label class="field">Email<input type="email" id="email" autocomplete="email" inputmode="email" autocapitalize="off" spellcheck="false"></label>
          <label class="field">Пароль${pwInput('pw', 'current-password', '')}</label>
          <div class="err" id="autherr" role="alert"></div>
          <button class="primary block" type="submit" id="authgo">Войти</button>
        </form>
        <p class="switchline">Нет аккаунта? <button class="linkbtn" data-mode="register">Зарегистрироваться</button></p></div>`;
    }
    const steps = STEPS();
    const i = Math.min(A.step, steps.length - 1);
    const st = steps[i];
    const last = i === steps.length - 1;
    return `<div class="wizard">
      <div class="wz-top"><button class="wz-back" id="wzback" aria-label="Назад"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M15 5l-7 7 7 7"/></svg></button>
        <div class="wz-bar" aria-hidden="true">${steps.map((_, k) => `<i class="${k < i ? 'done' : k === i ? 'on' : ''}"></i>`).join('')}</div>
        <span class="wz-count">${i + 1}/${steps.length}</span></div>
      <form class="wz-card ${document.visibilityState !== 'visible' ? '' : A.dir > 0 ? 'fwd' : 'bwd'}" id="wzform" novalidate>
        <h2>${st.t}</h2><p class="muted">${st.s}</p>
        <div class="wz-body">${st.body()}</div>
        ${i === 0 ? '<div id="gbox" class="gbox"></div>' : ''}
        <div class="err" id="autherr" role="alert"></div>
        <button class="primary block" type="submit" id="authgo">${last ? 'Создать аккаунт' : 'Продолжить'}</button>
      </form>
      ${i === 0 ? '<p class="switchline">Уже есть аккаунт? <button class="linkbtn" data-mode="login">Войти</button></p>' : ''}</div>`;
  };

  const finishAuth = async (isNew) => {
    await TX.loadUser();
    const next = TX.after || (TX.user && TX.user.role === 'doctor' ? 'doctor' : 'profile');
    TX.after = null;
    A.mode = 'login'; A.step = 0; A.d = { role: '', code: '', name: '', age: '', sex: '', email: '', pw: '', pw2: '', cons: false };
    if (isNew) { TX.afterOnboard = next; TX.go('onboard'); } else TX.go(next);
  };

  async function mountGoogle() {
    const box = $('#gbox');
    if (!box) return;
    if (A.google === undefined) { try { A.google = (await TX.api('/api/auth/config')).google_client_id; } catch (e) { A.google = null; } }
    if (!A.google) { box.innerHTML = ''; return; }
    box.innerHTML = '<div class="or"><span>или</span></div><div id="gbtn"></div>';
    if (!window.google || !window.google.accounts) {
      await new Promise((ok, bad) => { const s = document.createElement('script'); s.src = 'https://accounts.google.com/gsi/client'; s.async = true; s.onload = ok; s.onerror = bad; document.head.appendChild(s); }).catch(() => null);
    }
    if (!window.google || !window.google.accounts || !$('#gbtn')) { box.innerHTML = ''; return; }
    window.google.accounts.id.initialize({
      client_id: A.google,
      callback: async (resp) => {
        const err = $('#autherr');
        const reg = A.mode === 'register';
        if (reg && A.d.role === 'doctor') { err.textContent = 'Врачу нужно зарегистрироваться через email и код клиники'; return; }
        try {
          // через Google регистрируется только пациент: согласие отмечается на последнем шаге, поэтому здесь спрашиваем отдельно
          const consent = reg ? window.confirm(TX.t('Согласен на хранение email и итогов замеров. Звук не сохраняется. Всё можно удалить в профиле.')) : false;
          const j = await TX.api('/api/auth/google', { json: { credential: resp.credential, consent, role: 'patient' } });
          TX.setToken(j.token);
          await finishAuth(j.new);
        } catch (ex) { err.textContent = ex.status === 400 ? 'Аккаунта ещё нет: нажмите «Зарегистрироваться»' : ex.message; }
      },
    });
    window.google.accounts.id.renderButton($('#gbtn'), { theme: document.documentElement.dataset.theme === 'dark' ? 'filled_black' : 'outline', size: 'large', shape: 'rectangular', width: 320, text: A.mode === 'register' ? 'signup_with' : 'signin_with', locale: TX.lang === 'kk' ? 'kk' : 'ru' });
  }

  TX.binders.auth = () => {
    const root = $('#view');
    root.querySelectorAll('[data-mode]').forEach((b) => (b.onclick = () => { A.mode = b.dataset.mode; A.step = 0; A.dir = 1; TX.render(); }));
    root.querySelectorAll('[data-eye]').forEach((b) => (b.onclick = () => { const i = $('#' + b.dataset.eye); i.type = i.type === 'password' ? 'text' : 'password'; b.classList.toggle('on', i.type === 'text'); }));
    mountGoogle();
    if (A.mode === 'login') {
      $('#authform').onsubmit = async (e) => {
        e.preventDefault();
        const err = $('#autherr');
        err.textContent = '';
        const email = $('#email').value.trim();
        const password = $('#pw').value;
        if (!email || !password) { err.textContent = 'Введите email и пароль'; return; }
        const btn = $('#authgo');
        btn.disabled = true;
        try { const j = await TX.api('/api/auth/login', { json: { email, password } }); TX.setToken(j.token); await finishAuth(false); } catch (ex) { err.textContent = ex.message; btn.disabled = false; }
      };
      return;
    }
    const steps = STEPS();
    const st = steps[Math.min(A.step, steps.length - 1)];
    const d = A.d;
    const first = root.querySelector('.wz-body input:not([type=radio]):not([type=checkbox])');
    if (first) setTimeout(() => first.focus({ preventScroll: true }), 350);
    // карточки с вариантами: выбор сразу подсвечивается, а у роли переводит на следующий шаг
    root.querySelectorAll('.optcard input').forEach((inp) => (inp.onchange = () => {
      d[inp.name] = inp.value;
      inp.closest('.optlist').querySelectorAll('.optcard').forEach((c) => c.classList.toggle('sel', c.querySelector('input').checked));
      if (inp.name === 'role') setTimeout(() => $('#wzform').requestSubmit(), 180);
    }));
    if (st.id === 'pw') {
      const upd = () => {
        const p1 = $('#i_pw').value, p2 = $('#i_pw2').value;
        const s = strength(p1);
        const m = $('#pwmeter');
        m.dataset.s = p1 ? s : 0;
        m.querySelector('span').textContent = p1 ? 'Пароль: ' + STR[Math.max(s, 1)] : '';
        const mt = $('#pwmatch');
        mt.className = 'pwmatch ' + (!p2 ? '' : p1 === p2 ? 'ok' : 'bad');
        mt.textContent = !p2 ? '' : p1 === p2 ? 'Пароли совпадают' : 'Пароли не совпадают';
      };
      $('#i_pw').oninput = upd; $('#i_pw2').oninput = upd; upd();
      $('#i_pw2').placeholder = TX.t('Повторите пароль'); $('#i_pw').placeholder = TX.t('Пароль');
    }
    $('#wzback').onclick = () => { if (st.read) st.read(); if (A.step === 0) { A.mode = 'login'; } else { A.step--; A.dir = -1; } TX.render(); };
    $('#wzform').onsubmit = async (e) => {
      e.preventDefault();
      if (st.read) st.read();
      const msg = st.check();
      const err = $('#autherr');
      if (msg) { err.textContent = msg; $('#wzform').classList.remove('shake'); void $('#wzform').offsetWidth; $('#wzform').classList.add('shake'); return; }
      if (A.step < steps.length - 1) { A.step++; A.dir = 1; TX.render(); return; }
      const btn = $('#authgo');
      btn.disabled = true;
      try {
        const j = await TX.api('/api/auth/register', { json: { email: d.email, password: d.pw, consent: true, role: d.role, doctor_code: d.role === 'doctor' ? d.code : null, full_name: d.name, age: +d.age, sex: d.sex } });
        TX.setToken(j.token);
        await finishAuth(true);
      } catch (ex) {
        // ошибка сервера относится к конкретному шагу: возвращаем на него
        const back = /email/i.test(ex.message) ? 'email' : /код/i.test(ex.message) ? 'code' : /Пароль/.test(ex.message) ? 'pw' : null;
        const k = back ? steps.findIndex((x) => x.id === back) : -1;
        if (k >= 0) { A.step = k; A.dir = -1; TX.render(); $('#autherr').textContent = ex.message; } else { err.textContent = ex.message; btn.disabled = false; }
      }
    };
  };

  // ---------- профиль ----------
  TX.screens.profile = () => {
    const u = TX.user;
    if (!u) return `<div class="stack"><h2>Профиль</h2>${TX.lockCard('Войдите, чтобы хранить ночные замеры и дневник упражнений на любом устройстве.', 'profile')}
      <div class="card flat small muted">Проверку риска можно проходить и без аккаунта: ответы остаются только в вашем браузере.</div>
      <button class="block" id="gopharm">Аптеки и лекарства</button></div>`;
    const lc = u.last_check;
    const P = u.profile || {};
    const ico = (d) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
    const row = (id, icon, label, val, cls = '') => `<button class="mrow ${cls}" id="${id}"><span class="mico">${ico(icon)}</span><span class="mlabel">${label}</span>${val ? `<span class="mval">${val}</span>` : ''}<span class="mchev">${ico('<path d="M9 6l6 6-6 6"/>')}</span></button>`;
    const planTitle = esc(u.plan ? u.plan.limits.title : 'Бесплатно');
    const meta = [u.role === 'doctor' ? 'Врач' : 'Пациент', P.age ? P.age + ' ' + TX.plural(P.age, 'год', 'года', 'лет') : ''].filter(Boolean).join(' · ');
    return `<div class="stack profile">
      <div class="phero">
        <button class="pav" id="editav" aria-label="Изменить аватарку">${TX.avatarSvg(P.avatar)}<span class="pavedit">${ico('<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>')}</span></button>
        <h2>${esc(P.full_name || u.email.split('@')[0])}</h2>
        <p class="muted">${meta}</p>
        <p class="muted small">${esc(u.email)}</p>
        ${u.plan && u.plan.id && u.plan.id !== 'free' ? `<span class="planbadge-sm">${planTitle}</span>` : ''}
      </div>
      <div class="pstats" id="pstats">
        <div><b id="ps-level">–</b><span>уровень</span></div>
        <div><b id="ps-streak">–</b><span>дней подряд</span></div>
        <div><b>${u.nights}</b><span>ночей записано</span></div>
      </div>
      <div class="card pcheck">${lc
        ? `<div class="pchk-top"><span class="muted small">Последняя проверка · ${TX.fmtDate(lc.at)}</span><span class="zone-dot ${esc(lc.zone)}">${esc(TX.ZONE[lc.zone] || '')}</span></div>`
        : '<div class="pchk-top"><span class="muted small">Проверок пока нет</span></div><p>Пройдите проверку риска: около 3 минут.</p>'}
        <button class="${lc ? '' : 'primary'} block" id="gocheck">${lc ? 'Пройти заново' : 'Пройти проверку'}</button></div>
      <div class="mgroup">
        ${row('goplans', '<path d="M12 3l2.6 5.3 5.8.8-4.2 4.1 1 5.8L12 16.2 6.8 19l1-5.8-4.2-4.1 5.8-.8z"/>', 'Подписка', planTitle)}
        ${row('gostreak2', '<path d="M12 3c1 3.5 5 5.5 5 10a5 5 0 0 1-10 0c0-2 1-3 2-4 .3 1.5 1 2 2 2-.5-3 .5-5 1-8z"/>', 'Серия и напоминания', '')}
        ${row('gopharm', '<path d="M10.5 3.5l-7 7a4.95 4.95 0 0 0 7 7l7-7a4.95 4.95 0 0 0-7-7z"/><path d="M7 7l7 7"/>', 'Аптеки и лекарства', '')}
        ${row('gonight', '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5z"/>', 'Ночные замеры', String(u.nights))}
        ${row('editprof', '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.6-7 8-7s8 3 8 7"/>', 'Имя, аватарка, язык и тема', '')}
      </div>
      ${u.role === 'doctor' || u.is_admin ? `<div class="mgroup">
        ${row('godoctor', '<path d="M6 3v6a6 6 0 0 0 12 0V3"/><path d="M12 15v2a4 4 0 0 0 8 0v-3"/><circle cx="20" cy="12" r="2"/>', 'Кабинет врача', 'QR · КТ')}
        ${u.is_admin ? row('goadmin', '<path d="M12 3l8 3v6c0 4.5-3.2 7.8-8 9-4.8-1.2-8-4.5-8-9V6z"/><path d="M9 12l2.2 2.2L15.5 10"/>', 'Админ-панель', '', 'accent') : ''}
      </div>` : ''}
      <div class="mgroup">
        ${row('goonboard', '<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><circle cx="12" cy="7.6" r=".6" fill="currentColor"/>', 'Что умеет приложение', '')}
        <details class="mdetails"><summary><span class="mico">${ico('<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>')}</span><span class="mlabel">Какие данные хранятся</span></summary><div class="stack small">
          <p>Email, итоги каждой ночи (сколько кашлей в каждый час записи) и отметки упражнений.</p>
          <p><b>Звук не сохраняется.</b> Ночью он режется на фрагменты по 30 секунд, каждый разбирается и сразу удаляется.</p>
          <p>Все данные можно удалить одной кнопкой ниже.</p></div></details>
      </div>
      <div class="mgroup">
        ${row('logout', '<path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3"/><path d="M10 17l-5-5 5-5"/><path d="M5 12h11"/>', 'Выйти', '')}
        ${row('delacc', '<path d="M4 7h16"/><path d="M9 7V4h6v3"/><path d="M6 7l1 13h10l1-13"/>', 'Удалить аккаунт и все данные', '', 'danger')}
      </div>
      <div class="err" id="proferr"></div></div>`;
  };
  TX.binders.profile = () => {
    TX.wireLogin(TX.$('#view'));
    const q = (s) => $(s);
    if (q('#gocheck')) q('#gocheck').onclick = () => { TX.state.result = null; TX.go('intro'); };
    if (q('#editprof')) q('#editprof').onclick = () => TX.go('settings');
    if (q('#editav')) q('#editav').onclick = () => TX.go('settings');
    if (q('#gostreak2')) q('#gostreak2').onclick = () => TX.go('streak');
    if (q('#gopharm')) q('#gopharm').onclick = () => TX.openPharm('near');
    if (TX.user && q('#pstats')) TX.api('/api/rehab/stats?today=' + TX.dayKey()).then((st) => {
      const l = $('#ps-level'), k = $('#ps-streak');
      if (l) l.textContent = st.level;
      if (k) k.textContent = st.streak;
    }).catch(() => {});
    if (q('#goplans')) q('#goplans').onclick = () => TX.go('plans');
    if (q('#goadmin')) q('#goadmin').onclick = () => TX.go('admin');
    if (q('#godoctor')) q('#godoctor').onclick = () => TX.go('doctor');
    if (q('#goonboard')) q('#goonboard').onclick = () => { TX.afterOnboard = 'profile'; TX.go('onboard'); };
    if (q('#gonight')) q('#gonight').onclick = () => TX.go('night');
    if (q('#logout')) q('#logout').onclick = async () => {
      try { await TX.api('/api/auth/logout', { method: 'POST' }); } catch (e) { /* токен всё равно убираем */ }
      TX.setToken(null); TX.user = null; TX.go('intro');
    };
    if (q('#delacc')) q('#delacc').onclick = async () => {
      if (!window.confirm('Удалить аккаунт и все данные (ночные замеры, дневник)? Это нельзя отменить.')) return;
      try {
        await TX.api('/api/me', { method: 'DELETE' });
        TX.setToken(null); TX.user = null; TX.go('intro');
      } catch (e) { $('#proferr').textContent = 'Не удалось удалить: ' + e.message; }
    };
  };
})();
