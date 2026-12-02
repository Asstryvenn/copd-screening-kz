// Tynys: упражнения и уроки в стиле игры: путь, очки опыта (XP), уровни, серия дней, цель дня.
// Состав программы берётся с сервера (rehab_content.json) и его утверждает врач-партнёр. Это не назначение лечения.
(function () {
  const TX = window.TX;
  const { $, esc } = TX;
  const H = { program: null, stats: null, log: [], cur: null, lesson: null, reward: null };
  const SHIFT = [0, 38, 58, 38, 0, -38, -58, -38];

  const I = (d, w = 2) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
  const ICON = {
    flame: I('<path d="M12 3c1 3.5 5 5.5 5 10a5 5 0 0 1-10 0c0-2 1-3 2-4 .3 1.5 1 2 2 2-.5-3 .5-5 1-8z"/>'),
    bolt: I('<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>'),
    wind: I('<path d="M3 9h11a3 3 0 1 0-3-3"/><path d="M3 14h15a3 3 0 1 1-3 3"/><path d="M3 19h6"/>'),
    book: I('<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z"/><path d="M4 19V5"/><path d="M9 8h6"/>'),
    check: I('<path d="M5 12.5l4.5 4.5L19 7.5"/>', 3),
    close: I('<path d="M6 6l12 12M18 6L6 18"/>', 2.6),
    star: I('<path d="M12 3.5l2.6 5.3 5.8.8-4.2 4.1 1 5.8L12 16.8l-5.2 2.7 1-5.8-4.2-4.1 5.8-.8z"/>'),
    back: I('<path d="M15 5l-7 7 7 7"/>', 2.6),
  };

  // русский текст всегда исходный, казахский накладывается поверх
  const loc = (o) => (TX.lang === 'kk' && o && o.kk ? { ...o, ...o.kk } : o);
  const question = (l, i) => {
    const base = l.questions[i];
    const k = TX.lang === 'kk' && l.kk && l.kk.questions ? l.kk.questions[i] : null;
    return k ? { ...base, ...k } : base;
  };
  const safety = () => (TX.lang === 'kk' && H.program.safety_kk ? H.program.safety_kk : H.program.safety);
  const find = (id) => H.program.items.find((x) => x.id === id) || H.program.lessons.find((x) => x.id === id);
  const isLesson = (id) => H.program.lessons.some((x) => x.id === id);
  const doneToday = (id) => H.log.some((r) => r.day === TX.dayKey() && r.item_id === id);

  async function load() {
    if (!H.program) H.program = await TX.api('/api/rehab/program');
    if (TX.user) {
      const [st, lg] = await Promise.all([TX.api('/api/rehab/stats?today=' + TX.dayKey()), TX.api('/api/rehab/log?days=3')]);
      H.stats = st; H.log = lg.log;
    } else { H.stats = null; H.log = []; }
  }

  async function complete(id, value) {
    if (!TX.user) return TX.requireLogin('rehab');
    const before = H.stats ? H.stats.xp_total : 0, lvl0 = H.stats ? H.stats.level : 1, wasActive = H.stats ? H.stats.active_today : false;
    await TX.api('/api/rehab/log', { json: { day: TX.dayKey(), item_id: id, ...(value !== undefined ? { value } : {}) } });
    await load();
    H.reward = { id, gain: H.stats.xp_total - before, levelUp: H.stats.level > lvl0, lesson: isLesson(id), score: value, streakUp: !wasActive && H.stats.active_today };
    TX.go('reward');
  }

  // ---------- путь ----------
  TX.screens.rehab = () => `<div class="stack"><h2>Дыхание</h2><div id="rehabbody"><div class="card flat muted">Загружаю…</div></div></div>`;

  function ring(cur, goal) {
    const r = 34, c = 2 * Math.PI * r, f = Math.min(1, cur / goal);
    return `<svg class="goalring" viewBox="0 0 80 80" aria-hidden="true"><circle cx="40" cy="40" r="${r}" class="gr-bg"/><circle cx="40" cy="40" r="${r}" class="gr-fg" stroke-dasharray="${(c * f).toFixed(1)} ${c.toFixed(1)}" transform="rotate(-90 40 40)"/></svg>`;
  }

  const LOCK = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="11" width="14" height="9" rx="2.5"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>';
  const doneEver = (id) => !!(H.stats && H.stats.done && H.stats.done.includes(id));
  const nodeIcon = (it, lesson) => (it.review ? ICON.star : lesson ? ICON.book : ICON.wind);
  const sub = (it) => `+${it.xp} ${TX.t('очков')}${it.minutes ? ` · ${it.minutes} ${TX.t('мин')}` : ''}`;

  // Путь как в Duolingo: разделы, шаги открываются по очереди, пройденные можно повторять.
  function pathHtml() {
    const P = H.program.path;
    const lim = TX.user && TX.user.plan && TX.user.plan.limits ? TX.user.plan.limits.rehab_nodes : null;
    const cur = P.findIndex((id) => !doneEver(id));
    const units = H.program.units || [{ n: 1, title: '', steps: P }];
    let n = -1;
    return units.map((u) => {
      const uu = loc(u);
      const fin = u.steps.filter(doneEver).length;
      const head = u.title ? `<div class="unithead ${fin === u.steps.length ? 'full' : ''}" id="unit-${u.n}"><div><span>${TX.t('Раздел')} ${u.n}</span><b>${esc(uu.title)}</b></div><em>${fin} / ${u.steps.length}</em></div>` : '';
      const nodes = u.steps.map((id) => {
        n++;
        const it = loc(find(id));
        if (!it) return '';
        const lesson = isLesson(id);
        const x = `--x:${SHIFT[n % SHIFT.length]}px`;
        const kind = `${it.review ? 'review' : lesson ? 'lesson' : 'ex'}`;
        if (lim !== null && lim !== undefined && n >= lim) {
          const gate = n === lim ? `<div class="plusgate"><b>${TX.t('Дальше — в Tynys Plus')}</b><span class="muted small">${TX.t('Ещё уроки и упражнения, больше вопросов ИИ-помощнику.')}</span><button class="mini" data-plans>${TX.t('Посмотреть подписку')}</button></div>` : '';
          return gate + `<button class="node locked ${kind}" data-plans style="${x}" aria-label="${esc(it.title)}: Tynys Plus"><span class="circle">${LOCK}</span><span class="nlabel"><b>${esc(it.title)}</b><small>Tynys Plus</small></span></button>`;
        }
        if (cur !== -1 && n > cur) {
          return `<button class="node wait ${kind}" style="${x}" disabled aria-label="${esc(it.title)}: ${TX.t('откроется после предыдущего')}"><span class="circle">${LOCK}</span><span class="nlabel"><b>${esc(it.title)}</b><small>${sub(it)}</small></span></button>`;
        }
        const done = doneEver(id);
        const now = n === cur;
        return `<button class="node ${kind} ${done ? 'done' : ''} ${now ? 'now' : ''}" ${lesson ? 'data-lesson' : 'data-ex'}="${esc(id)}" style="${x}">
          ${now ? `<span class="startbub">${TX.t(n === 0 ? 'Начните здесь' : 'Дальше')}</span>` : ''}
          <span class="circle">${done ? ICON.check : nodeIcon(it, lesson)}</span>
          <span class="nlabel"><b>${esc(it.title)}</b><small>${doneToday(id) ? TX.t('сегодня пройдено') : sub(it)}</small></span></button>`;
      }).join('');
      return head + `<div class="path">${nodes}</div>`;
    }).join('');
  }

  function bodyHtml() {
    const s = H.stats;
    const feel = H.log.find((r) => r.day === TX.dayKey() && r.item_id === 'feeling');
    const top = s ? `<div class="statbar">
        <button class="chip flame ${s.active_today ? 'lit' : ''}" id="gostreak" aria-label="Серия дней">${TX.flameSvg ? TX.flameSvg() : ICON.flame}<b>${s.streak}</b><small>дней подряд</small></button>
        <div class="chip xp">${ICON.bolt}<b>${s.xp_total}</b><small>очков</small></div>
        <div class="chip lvl"><b>${s.level}</b><small>уровень</small></div></div>
      <div class="card goal">${ring(s.today_xp, s.daily_goal)}<div class="goaltext"><b>${s.today_xp >= s.daily_goal ? 'Цель дня выполнена' : 'Цель дня'}</b><span class="muted small">${s.today_xp} из ${s.daily_goal} очков</span>
        <div class="lvlbar" aria-label="До следующего уровня"><i style="width:${(s.xp_in_level / s.level_xp) * 100}%"></i></div><span class="muted small">До уровня ${s.level + 1}: ${s.level_xp - s.xp_in_level} очков</span></div></div>`
      : TX.lockCard('Войдите, чтобы копить очки, открывать уровни и вести серию дней.', 'rehab');
    return `${H.program.status === 'draft' ? '<div class="notice">Программа-черновик: состав и параметры упражнений утвердит врач-партнёр.</div>' : ''}${top}${pathHtml()}
      <div class="card stack"><h3>Как дышится сегодня</h3>
        <div class="seg5" role="radiogroup" aria-label="Самочувствие, от 1 (тяжело) до 5 (легко)">${[1, 2, 3, 4, 5].map((n) => `<button class="${feel && feel.value === n ? 'sel' : ''}" data-feel="${n}" aria-label="${n}">${n}</button>`).join('')}</div>
        <div class="gauge-labels"><span>тяжело</span><span>легко</span></div><div class="err" id="feelerr"></div></div>
      <div class="card flat stack"><h3>Когда остановиться</h3><ul class="plain">${safety().map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div>`;
  }

  TX.binders.rehab = async () => {
    try {
      await load();
      const box = $('#rehabbody');
      if (!box) return;
      const draw = () => {
        box.innerHTML = bodyHtml();
        TX.wireLogin(box);
        if ($('#gostreak')) $('#gostreak').onclick = () => TX.go('streak');
        box.querySelectorAll('[data-plans]').forEach((b) => (b.onclick = () => TX.go('plans')));
        box.querySelectorAll('[data-ex]').forEach((b) => (b.onclick = () => { H.cur = b.dataset.ex; TX.go('exercise'); }));
        box.querySelectorAll('[data-lesson]').forEach((b) => (b.onclick = () => { H.lesson = { id: b.dataset.lesson, i: 0, correct: 0, picked: null }; TX.go('lesson'); }));
        box.querySelectorAll('[data-feel]').forEach((b) => (b.onclick = async () => {
          if (!TX.user) return TX.requireLogin('rehab');
          try { await TX.api('/api/rehab/log', { json: { day: TX.dayKey(), item_id: 'feeling', value: Number(b.dataset.feel) } }); await load(); draw(); }
          catch (e) { const er = $('#feelerr'); if (er) er.textContent = e.message; }
        }));
      };
      draw();
      // прокручиваем к текущему шагу, чтобы не листать 100 заданий
      const now = box.querySelector('.node.now');
      if (now && now.getBoundingClientRect().top > window.innerHeight * 0.75) now.scrollIntoView({ block: 'center', behavior: document.visibilityState === 'visible' ? 'smooth' : 'auto' });
    } catch (e) {
      const box = $('#rehabbody');
      if (box) box.innerHTML = `<div class="notice bad">Не удалось загрузить упражнения: ${esc(e.message)}</div>`;
    }
  };

  // ---------- упражнение ----------
  TX.screens.exercise = () => `<div class="stack" id="exroot"><div class="card flat muted">Загружаю…</div></div>`;
  let timer = null;
  const stopTimer = () => { if (timer) { clearInterval(timer); timer = null; } };
  const mmss = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;

  TX.binders.exercise = async () => {
    stopTimer();
    try { await load(); } catch (e) { $('#exroot').innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; return; }
    if (!H.cur || isLesson(H.cur)) return TX.go('rehab');
    const it = loc(find(H.cur));
    const breathing = it.kind === 'breathing';
    const total = it.minutes * 60;
    $('#exroot').innerHTML = `
      <div><button class="linkbtn backlink" id="exback">← К упражнениям</button></div>
      <h2>${esc(it.title)}</h2>
      <div class="exstage">${TX.coachSvg ? TX.coachSvg(it.base || it.id, it.kind) : ''}
        ${breathing ? `<div class="phasepill" id="pacer" style="--dur:${it.inhale_s}s"><span id="pdot"><span id="pphase">Готовы?</span></span></div>` : `<div class="phasepill"><span>${TX.t('Повторяйте за тренером')}</span></div>`}</div>
      <div class="pcount" id="pcount">${mmss(total)}</div>
      <ol class="exsteps">${it.steps.map((s) => `<li>${esc(s)}</li>`).join('')}</ol>
      <div class="notice">${esc(safety()[0])}</div>
      <div class="err" id="exerr"></div>
      <div class="actions"><button id="exstart" class="primary">${breathing ? 'Начать' : 'Начать отсчёт'}</button></div>`;
    $('#exback').onclick = () => { stopTimer(); TX.go('rehab'); };

    if (TX.coachRun) TX.coachRun(false);
    const finish = () => {
      stopTimer();
      if (TX.coachRun) TX.coachRun(false);
      const ph = $('#pphase'); if (ph) ph.textContent = 'Готово';
      $('#exroot').querySelector('.actions').innerHTML = `<button id="exdone" class="primary">${doneToday(it.id) ? 'Отметить ещё раз' : 'Получить очки'} (+${it.xp})</button>`;
      $('#exdone').onclick = async () => { try { await complete(it.id); } catch (e) { $('#exerr').textContent = e.message; } };
    };
    $('#exstart').onclick = () => {
      const t0 = Date.now();
      const cyc = breathing ? it.inhale_s + (it.hold_s || 0) + it.exhale_s : 0;
      let phase = '';
      const btn = $('#exstart');
      btn.textContent = TX.t('Остановить');
      btn.onclick = finish;
      if (!breathing && TX.coachRun) TX.coachRun(true);
      timer = setInterval(() => {
        const el = (Date.now() - t0) / 1000, left = Math.max(0, Math.ceil(total - el)), pc = $('#pcount');
        if (!pc) return stopTimer();
        pc.textContent = mmss(left);
        if (cyc) {
          const pos = el % cyc;
          const ph = pos < it.inhale_s ? 'in' : pos < it.inhale_s + (it.hold_s || 0) ? 'hold' : 'out';
          if (ph !== phase) {
            phase = ph;
            const dot = $('#pdot'), pacer = $('#pacer');
            $('#pphase').textContent = TX.t(ph === 'in' ? 'Вдох' : ph === 'hold' ? 'Пауза' : 'Выдох');
            if (ph === 'in') { pacer.style.setProperty('--dur', it.inhale_s + 's'); dot.classList.add('big'); }
            if (ph === 'out') { pacer.style.setProperty('--dur', it.exhale_s + 's'); dot.classList.remove('big'); }
            if (TX.coachPhase) TX.coachPhase(ph, ph === 'in' ? it.inhale_s : ph === 'out' ? it.exhale_s : it.hold_s);
            pacer.dataset.ph = ph;
          }
        }
        if (left <= 0) finish();
      }, 100);
    };
  };

  // ---------- урок-викторина ----------
  TX.screens.lesson = () => `<div class="stack lesson" id="lroot"><div class="card flat muted">Загружаю…</div></div>`;
  TX.binders.lesson = async () => {
    try { await load(); } catch (e) { $('#lroot').innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; return; }
    const L = H.lesson;
    if (!L) return TX.go('rehab');
    const lesson = find(L.id);
    const n = lesson.questions.length;
    const q = question(lesson, L.i);
    const root = $('#lroot');
    root.innerHTML = `<div class="lprog"><button class="iconbtn small" id="lclose" aria-label="Закрыть">${ICON.close}</button>
        <div class="lbar"><i style="width:${(L.i / n) * 100}%"></i></div></div>
      <div class="muted small">${esc(loc(lesson).title)}</div>
      <h2 class="lq">${esc(q.q)}</h2>
      <div class="lopts">${q.options.map((o, i) => `<button class="lopt" data-i="${i}">${esc(o)}</button>`).join('')}</div>
      <div id="lfeed" aria-live="polite"></div>
      <div class="actions"><button class="primary" id="lnext" disabled>Дальше</button></div>`;
    $('#lclose').onclick = () => TX.go('rehab');
    root.querySelectorAll('.lopt').forEach((b) => (b.onclick = () => {
      if (L.picked !== null) return;
      L.picked = Number(b.dataset.i);
      const ok = L.picked === q.answer;
      if (ok) L.correct++;
      root.querySelectorAll('.lopt').forEach((o, i) => { o.disabled = true; o.classList.toggle('right', i === q.answer); o.classList.toggle('wrong', i === L.picked && !ok); });
      $('#lfeed').innerHTML = `<div class="feed ${ok ? 'ok' : 'bad'}"><b>${TX.t(ok ? 'Верно' : 'Не совсем')}</b><span>${esc(q.explain)}</span></div>`;
      const nx = $('#lnext');
      nx.disabled = false;
      nx.textContent = TX.t(L.i + 1 < n ? 'Дальше' : 'Завершить');
    }));
    $('#lnext').onclick = async () => {
      if (L.i + 1 < n) { L.i++; L.picked = null; return TX.binders.lesson(); }
      try { await complete(L.id, L.correct); } catch (e) { $('#lfeed').innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; }
    };
  };

  // ---------- награда ----------
  TX.screens.reward = () => {
    const R = H.reward, s = H.stats;
    if (!R || !s) return '<div class="stack"></div>';
    const it = loc(find(R.id));
    const n = it.questions ? it.questions.length : 0;
    return `<div class="stack center reward">
      <div class="badge" id="rbadge"><div class="numrow"><span class="plus">+</span><span id="rnum" data-to="${R.gain}">0</span></div><small>очков</small></div>
      <h2>${R.gain > 0 ? 'Отлично!' : 'Уже засчитано'}</h2>
      <p class="muted">${esc(it.title)}${R.lesson ? ` · ${TX.t('верных ответов')}: ${R.score} / ${n}` : ''}</p>
      ${R.gain > 0 ? '' : '<p class="muted small">Очки за упражнение начисляются один раз в день.</p>'}
      ${R.levelUp ? `<div class="notice ok">Новый уровень: <b>${s.level}</b></div>` : ''}
      ${R.streakUp ? `<div class="streakup">${TX.flameSvg('big')}<div><b>${s.streak}</b><span>${TX.t(s.streak === 1 ? 'Серия началась!' : 'Серия продлена!')}</span></div><button class="mini" id="rshare">${TX.t('В сторис')}</button></div>` : ''}
      <div class="card stack left"><div class="rowbetween"><b>Уровень ${s.level}</b><span class="muted small">${s.xp_in_level} / ${s.level_xp}</span></div>
        <div class="lvlbar"><i style="width:${(s.xp_in_level / s.level_xp) * 100}%"></i></div>
        <div class="rowbetween"><span class="muted small">Цель дня</span><span class="small"><b>${Math.min(s.today_xp, s.daily_goal)}</b> / ${s.daily_goal}</span></div>
        <div class="rowbetween"><span class="muted small">Дней подряд</span><b>${s.streak}</b></div></div>
      <div class="actions"><button class="primary" id="rdone">Продолжить</button></div></div>`;
  };
  TX.binders.reward = () => {
    const el = $('#rnum');
    if (!el) return TX.go('rehab');
    const to = Number(el.dataset.to), t0 = performance.now();
    const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const step = (t) => {
      const p = reduce ? 1 : Math.min(1, (t - t0) / 900);
      el.textContent = Math.round(to * (1 - Math.pow(1 - p, 3)));
      if (p < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
    $('#rdone').onclick = () => TX.go('rehab');
    if ($('#rshare')) $('#rshare').onclick = () => TX.shareStreak(H.stats);
  };
})();
