// Tynys: знак (лёгкие), аватарки с инициалами, экран загрузки и подсказки «куда нажать».
(function () {
  const TX = window.TX;
  const { $, esc } = TX;
  const ls = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* подсказки просто покажутся снова */ } },
  };

  // ---------- знак Tynys ----------
  // Спокойный линейный знак (лёгкие на вдохе) вместо мультяшного персонажа: приложение для взрослых и врачей.
  TX.mascotSvg = (mood = 'idle') => `<svg class="mascot m-${mood}" viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><g class="m-body">
    <path d="M24 6v15"/><path d="M24 21c-3.5-3-8.5-2-11 2.5C9.5 29.5 8.5 37 9.5 40c1.2 3.4 6 3 8.8 0 2.2-2.4 5.7-6.2 5.7-12"/>
    <path d="M24 21c3.5-3 8.5-2 11 2.5 3.5 6 4.5 13.5 3.5 16.5-1.2 3.4-6 3-8.8 0-2.2-2.4-5.7-6.2-5.7-12"/></g></svg>`;

  // ---------- аватарки: персонаж-лёгкие в разных цветах и с разными вещами ----------
  const ACC = {
    glasses: '<g stroke="#0a2c40" stroke-width="3" fill="none"><circle cx="44" cy="62" r="9"/><circle cx="76" cy="62" r="9"/><path d="M53 62h14"/></g>',
    tubeteika: '<path d="M38 30q22-18 44 0v6H38z" fill="#b8352a"/><path d="M42 33h36" stroke="#e0a100" stroke-width="3" stroke-dasharray="4 3"/>',
    phones: '<path d="M22 58q0-40 38-40t38 40" stroke="#0a2c40" stroke-width="5" fill="none"/><rect x="14" y="54" width="12" height="20" rx="5" fill="#0a2c40"/><rect x="94" y="54" width="12" height="20" rx="5" fill="#0a2c40"/>',
    scarf: '<path d="M30 92q30 14 60 0l-4 10q-26 10-52 0z" fill="#e0a100"/><path d="M78 98l6 16 8-4-6-14" fill="#e0a100"/>',
  };
  const face = (color, acc) => `<svg class="face" viewBox="0 0 120 120" aria-hidden="true">
    <path d="M60 16v22" stroke="#0a2c40" stroke-width="6" stroke-linecap="round"/>
    <path d="M58 40C50 30 30 30 22 50c-8 20-6 46 8 52 14 6 28-6 30-26z" fill="${color}"/>
    <path d="M62 40c8-10 28-10 36 10 8 20 6 46-8 52-14 6-28-6-30-26z" fill="${color}"/>
    <path d="M30 56q4-10 14-12" stroke="#fff" stroke-opacity=".45" stroke-width="4" fill="none" stroke-linecap="round"/>
    <circle cx="44" cy="62" r="5" fill="#0a2c40"/><circle cx="76" cy="62" r="5" fill="#0a2c40"/><circle cx="46" cy="60" r="1.6" fill="#fff"/><circle cx="78" cy="60" r="1.6" fill="#fff"/>
    <circle cx="36" cy="74" r="4.5" fill="#ff8a7a" opacity=".55"/><circle cx="84" cy="74" r="4.5" fill="#ff8a7a" opacity=".55"/>
    <path d="M52 76q8 6 16 0" stroke="#0a2c40" stroke-width="4" fill="none" stroke-linecap="round"/>${acc ? ACC[acc] : ''}</svg>`;
  TX.AVATARS = {
    a1: ['#3fb8dc', ''], a2: ['#e0a100', ''], a3: ['#ff8a7a', ''], a4: ['#4fc79a', ''],
    a5: ['#9d8cf2', 'glasses'], a6: ['#3fb8dc', 'tubeteika'], a7: ['#ff8a7a', 'phones'], a8: ['#4fc79a', 'scarf'],
  };
  TX.avatarSvg = (id) => { const [c, a] = TX.AVATARS[id] || TX.AVATARS.a1; return `<span class="avatar face-av">${face(c, a)}</span>`; };
  TX.userName = () => { const p = TX.user && TX.user.profile; if (!p || !p.full_name) return ''; const parts = p.full_name.split(' '); return parts.length > 1 ? parts[1] : parts[0]; };

  // ---------- экран загрузки ----------
  const t0 = performance.now();
  TX.hideSplash = () => {
    const s = document.getElementById('splash');
    if (!s) return;
    const wait = Math.max(0, 900 - (performance.now() - t0)); // короткий вдох, даже если всё загрузилось мгновенно
    setTimeout(() => { s.classList.add('out'); setTimeout(() => s.remove(), 600); }, wait);
  };

  // ---------- подсказки маскота ----------
  // Подсказка: на какой элемент указать и что сказать. Показываются один раз на экран; повторить: кнопка в шапке.
  const TOURS = {
    intro: [
      { sel: null, text: 'Коротко покажем, как устроено приложение.' },
      { sel: '.steps, .intro-steps, #view ol, #view ul', text: 'Проверка из трёх шагов: анкета, запись кашля и результат. Около 3 минут.' },
      { sel: '#agree', text: 'Сначала отметьте, что понимаете: это оценка риска, а не диагноз.' },
      { sel: '#start', text: 'Потом нажмите «Начать».' },
      { sel: '#tabs', text: 'Внизу разделы: ночной кашель, дыхательные упражнения, помощник и профиль.' },
    ],
    night: [
      { sel: '#view .card', text: 'Здесь ночной замер. Телефон у кровати, на зарядке, экран не выключайте.' },
      { sel: '#nightgo, #view .primary', text: 'Перед сном нажмите эту кнопку. Утром увидите, сколько раз и когда вы кашляли.' },
    ],
    rehab: [
      { sel: '.chips, #view .card', text: 'Это ваши очки, уровень и серия дней. Делайте упражнения каждый день.' },
      { sel: '.path, .node', text: 'Путь упражнений: нажмите на кружок, чтобы начать задание или урок.' },
    ],
    chat: [{ sel: 'textarea, #view input', text: 'Сюда пишите вопрос о кашле, одышке или упражнениях. Я не ставлю диагноз.' }],
    profile: [
      { sel: '#view .card', text: 'Здесь ваш аккаунт и последняя проверка.' },
      { sel: '#gear', text: 'Шестерёнка: тема, язык, аватарка, имя и разрешения телефона.' },
    ],
    settings: [{ sel: '#avpick, #theme', text: 'Выберите аватарку и тему. Изменения сохраняются сразу.' }],
  };
  const seenKey = (s) => 'tynys_tour_' + s;
  let tour = null;

  function pick(sel) {
    if (!sel) return null;
    for (const s of sel.split(',')) {
      const el = document.querySelector(s.trim());
      if (el && el.getClientRects().length) return el;
    }
    return null;
  }
  function closeTour(markSeen) {
    if (!tour) return;
    if (markSeen) ls.set(seenKey(tour.step), '1');
    tour.root.classList.add('out');
    const r = tour.root;
    setTimeout(() => r.remove(), 250);
    tour = null;
  }
  function showStep() {
    const { steps, i, root } = tour;
    const st = steps[i];
    const el = pick(st.sel);
    const hole = root.querySelector('.g-hole');
    const guide = root.querySelector('.g-guide');
    root.querySelector('.g-text').textContent = TX.t(st.text);
    root.querySelector('.g-next').textContent = TX.t(i === steps.length - 1 ? 'Понятно' : 'Дальше');
    root.querySelector('.g-count').textContent = `${i + 1} / ${steps.length}`;
    root.querySelector('.g-face').innerHTML = TX.mascotSvg('idle');
    if (el) {
      el.scrollIntoView({ block: 'center', behavior: 'instant' in window ? 'instant' : 'auto' });
      const r = el.getBoundingClientRect();
      const pad = 8;
      Object.assign(hole.style, { left: r.left - pad + 'px', top: r.top - pad + 'px', width: r.width + pad * 2 + 'px', height: r.height + pad * 2 + 'px', opacity: 1, outlineColor: '' });
      // маскот садится выше или ниже цели, там где больше места
      const below = r.top < window.innerHeight / 2;
      guide.style.top = below ? Math.min(r.bottom + 16, window.innerHeight - 220) + 'px' : Math.max(r.top - 216, 12) + 'px';
    } else {
      Object.assign(hole.style, { left: '50%', top: '30%', width: '0px', height: '0px', opacity: 1, outlineColor: 'transparent' });
      guide.style.top = Math.round(window.innerHeight * 0.3) + 'px';
    }
  }
  TX.startTour = (step, force) => {
    const steps = TOURS[step];
    if (!steps || tour) return;
    if (!force && ls.get(seenKey(step))) return;
    if (!force && ls.get('tynys_tour_off')) return;
    const root = document.createElement('div');
    root.className = 'guide';
    root.innerHTML = `<div class="g-hole"></div><div class="g-guide" role="dialog" aria-live="polite"><div class="g-face"></div>
      <div class="g-bubble"><span class="g-count"></span><p class="g-text"></p><div class="g-row">
      <button class="linkbtn g-off">${esc(TX.t('Не показывать'))}</button><button class="primary g-next"></button></div></div></div>`;
    document.body.appendChild(root);
    tour = { step, steps, i: 0, root };
    root.querySelector('.g-next').onclick = () => { if (tour.i >= tour.steps.length - 1) closeTour(true); else { tour.i++; showStep(); } };
    root.querySelector('.g-off').onclick = () => { ls.set('tynys_tour_off', '1'); closeTour(true); };
    root.querySelector('.g-hole').onclick = () => closeTour(true);
    showStep();
  };
  TX.resetTours = () => { Object.keys(TOURS).forEach((k) => { try { localStorage.removeItem(seenKey(k)); } catch (e) { /* нет хранилища */ } }); try { localStorage.removeItem('tynys_tour_off'); } catch (e) { /* нет хранилища */ } };
  window.addEventListener('resize', () => { if (tour) showStep(); });

  // ---------- после каждой отрисовки ----------
  TX.onRender = (step, keepScroll) => {
    if (tour && tour.step !== step) closeTour(false);
    const v = document.getElementById('view');
    if (!keepScroll && v && document.visibilityState === 'visible') { v.classList.remove('enter'); void v.offsetWidth; v.classList.add('enter'); }
    const help = document.getElementById('helpbtn');
    if (help) {
      help.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9.5"/><path d="M9.3 9.2a2.8 2.8 0 0 1 5.4 1c0 1.9-2.7 2.3-2.7 4"/><circle cx="12" cy="17.3" r=".6" fill="currentColor"/></svg>';
      help.hidden = !TOURS[step];
      help.onclick = () => TX.startTour(step, true);
    }
    const av = document.getElementById('avbtn');
    if (av) {
      av.hidden = !TX.user;
      if (TX.user) { av.innerHTML = TX.avatarSvg(TX.user.profile && TX.user.profile.avatar); av.onclick = () => TX.go('profile'); }
    }
    // подсказку показываем, когда экран отрисовался и не идёт другая анимация
    if (TOURS[step] && !document.getElementById('splash')) setTimeout(() => { if (TX.state && TX.state.step === step) TX.startTour(step); }, 500);
    else if (TOURS[step]) setTimeout(() => { if (TX.state && TX.state.step === step) TX.startTour(step); }, 1500);
  };

  // анкета: возраст и пол из профиля, чтобы не вводить заново
  const origLoad = TX.loadUser;
  TX.loadUser = async () => {
    await origLoad();
    const p = TX.user && TX.user.profile;
    const a = TX.state && TX.state.answers;
    if (p && a) {
      if (!a.age && p.age) a.age = p.age;
      if (!a.sex && p.sex) a.sex = p.sex;
    }
  };
})();
