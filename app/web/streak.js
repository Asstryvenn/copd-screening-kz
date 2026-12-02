// Tynys: серия дней как в Duolingo, картинка для сторис и ежедневные напоминания (Web Push).
(function () {
  const TX = window.TX;
  const { $, esc } = TX;
  const S = { stats: null, rem: null };
  const MILES = [3, 7, 14, 30, 50, 100, 200, 365];

  const FLAME = (cls = '') => `<svg class="flame ${cls}" viewBox="0 0 64 80" aria-hidden="true"><defs>
    <linearGradient id="fl-o" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#ff5a1f"/><stop offset=".6" stop-color="#ff9a1f"/><stop offset="1" stop-color="#ffd23f"/></linearGradient>
    <linearGradient id="fl-i" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#ffd23f"/><stop offset="1" stop-color="#fff6c8"/></linearGradient></defs>
    <path class="fl-out" d="M32 2c4 14 22 22 22 44a22 22 0 0 1-44 0c0-10 5-16 10-20 0 7 3 11 8 12-3-14 0-26 4-36z" fill="url(#fl-o)"/>
    <path class="fl-in" d="M32 40c2 7 10 10 10 20a10 10 0 0 1-20 0c0-6 4-9 6-11 0 4 2 6 4 6-1-6-1-11 0-15z" fill="url(#fl-i)"/></svg>`;
  TX.flameSvg = FLAME;

  const dayWord = (n) => (TX.lang === 'kk' ? 'күн' : TX.plural(n, 'день', 'дня', 'дней'));
  const nextMile = (n) => MILES.find((m) => m > n) || n + 100;

  // ---------- неделя ----------
  function week(st) {
    const active = new Set((st.days || []).filter((d) => d.xp > 0).map((d) => d.day));
    const now = new Date();
    const mon = new Date(now); mon.setDate(now.getDate() - ((now.getDay() + 6) % 7));
    return Array.from({ length: 7 }, (_, i) => {
      const d = new Date(mon); d.setDate(mon.getDate() + i);
      const key = TX.dayKey(d), isToday = key === TX.dayKey(now), future = d > now && !isToday;
      return `<div class="wday ${active.has(key) ? 'on' : ''} ${isToday ? 'today' : ''} ${future ? 'future' : ''}"><span>${esc(TX.dow(d))}</span><i>${active.has(key) ? FLAME() : ''}</i></div>`;
    }).join('');
  }

  // ---------- экран серии ----------
  TX.screens.streak = () => `<div class="stack streakscr"><div><button class="linkbtn backlink" id="stback">← ${TX.t('Назад')}</button></div><div id="stbody"><div class="card flat muted">Загружаю…</div></div></div>`;

  function body() {
    const st = S.stats;
    const n = st.streak, nm = nextMile(n);
    const prevM = [...MILES].reverse().find((m) => m <= n) || 0;
    return `<div class="sthero ${st.active_today ? 'lit' : 'dim'}">
        <div class="stflame">${FLAME('big')}</div>
        <div class="stnum" data-count>${n}</div>
        <div class="stlabel">${dayWord(n)} ${TX.t('подряд')}</div>
        <p class="sttext">${st.active_today ? TX.t('Сегодня серия продлена. Возвращайтесь завтра!') : n > 0 ? TX.t('Сделайте одно задание до полуночи, чтобы не потерять серию.') : TX.t('Сделайте одно задание сегодня, и начнётся серия.')}</p>
      </div>
      <div class="card stweek"><div class="weekrow">${week(st)}</div></div>
      <div class="pstats"><div><b>${st.best_streak}</b><span>${TX.t('рекорд, дней')}</span></div><div><b>${st.xp_total}</b><span>${TX.t('очков всего')}</span></div><div><b>${st.level}</b><span>${TX.t('уровень')}</span></div></div>
      <div class="card stack"><div class="rowbetween"><h3>${TX.t('Следующая цель')}: ${nm} ${dayWord(nm)}</h3><span class="muted small">${n} / ${nm}</span></div>
        <div class="lvlbar"><i style="width:${Math.min(100, ((n - prevM) / (nm - prevM)) * 100)}%"></i></div>
        <div class="miles">${MILES.map((m) => `<span class="${n >= m ? 'got' : ''}">${m}</span>`).join('')}</div></div>
      <button class="primary block sharebtn" id="stshare">${TX.t('Поделиться в сторис')}</button>
      ${st.active_today ? '' : `<button class="block" id="stgo">${TX.t('Сделать задание')}</button>`}
      <div class="card stack" id="remcard"></div>`;
  }

  TX.binders.streak = async () => {
    $('#stback').onclick = () => TX.go('rehab');
    if (!TX.user) { $('#stbody').innerHTML = TX.lockCard('Войдите, чтобы вести серию дней.', 'streak'); TX.wireLogin($('#stbody')); return; }
    try {
      S.stats = await TX.api('/api/rehab/stats?today=' + TX.dayKey());
      $('#stbody').innerHTML = body();
      $('#stshare').onclick = () => TX.shareStreak(S.stats);
      if ($('#stgo')) $('#stgo').onclick = () => TX.go('rehab');
      reminderCard($('#remcard'));
    } catch (e) { $('#stbody').innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; }
  };

  // ---------- картинка для сторис 1080×1920 ----------
  function flamePath(ctx, x, y, s) {
    const p = new Path2D('M32 2c4 14 22 22 22 44a22 22 0 0 1-44 0c0-10 5-16 10-20 0 7 3 11 8 12-3-14 0-26 4-36z');
    const q = new Path2D('M32 40c2 7 10 10 10 20a10 10 0 0 1-20 0c0-6 4-9 6-11 0 4 2 6 4 6-1-6-1-11 0-15z');
    ctx.save(); ctx.translate(x, y); ctx.scale(s, s);
    let g = ctx.createLinearGradient(0, 80, 0, 0); g.addColorStop(0, '#ff5a1f'); g.addColorStop(0.6, '#ff9a1f'); g.addColorStop(1, '#ffd23f');
    ctx.fillStyle = g; ctx.fill(p);
    g = ctx.createLinearGradient(0, 70, 0, 40); g.addColorStop(0, '#ffd23f'); g.addColorStop(1, '#fff6c8');
    ctx.fillStyle = g; ctx.fill(q); ctx.restore();
  }
  async function storyBlob(st) {
    try { await Promise.all([document.fonts.load('600 400px Literata'), document.fonts.load('600 60px Onest')]); } catch (e) { /* системный шрифт */ }
    const W = 1080, H = 1920, c = document.createElement('canvas');
    c.width = W; c.height = H;
    const x = c.getContext('2d');
    let g = x.createLinearGradient(0, 0, 0, H); g.addColorStop(0, '#0b2433'); g.addColorStop(1, '#123d52');
    x.fillStyle = g; x.fillRect(0, 0, W, H);
    g = x.createRadialGradient(W / 2, 760, 40, W / 2, 760, 620); g.addColorStop(0, 'rgba(255,154,31,.38)'); g.addColorStop(1, 'rgba(255,154,31,0)');
    x.fillStyle = g; x.fillRect(0, 0, W, H);
    // орнамент
    x.strokeStyle = 'rgba(91,183,218,.35)'; x.lineWidth = 4;
    for (let i = 0; i < 9; i++) { const ox = i * 140 - 40; x.beginPath(); x.arc(ox + 35, 1630, 26, Math.PI, 0); x.arc(ox + 105, 1630, 26, Math.PI, 0, true); x.stroke(); }
    flamePath(x, W / 2 - 192, 360, 6);
    x.textAlign = 'center'; x.fillStyle = '#ffffff';
    x.font = '600 300px Literata, Georgia, serif'; x.fillText(String(st.streak), W / 2, 1180);
    x.font = '600 64px Onest, system-ui, sans-serif'; x.fillText(`${dayWord(st.streak)} ${TX.t('подряд')}`, W / 2, 1290);
    x.fillStyle = 'rgba(255,255,255,.72)'; x.font = '500 46px Onest, system-ui, sans-serif';
    x.fillText(TX.t('дыхательной гимнастики'), W / 2, 1370);
    x.fillText(TX.fmtDay(new Date(), true), W / 2, 1440);
    x.fillStyle = '#5bb7da'; x.font = '600 58px Literata, Georgia, serif'; x.fillText('Tynys', W / 2, 220);
    x.fillStyle = 'rgba(255,255,255,.6)'; x.font = '500 36px Onest, system-ui, sans-serif'; x.fillText(TX.t('Рекорд') + `: ${st.best_streak} · ${TX.t('уровень')} ${st.level}`, W / 2, 1760);
    return new Promise((res) => c.toBlob(res, 'image/png'));
  }
  TX.storyBlob = storyBlob;
  TX.shareStreak = async (st) => {
    const blob = await storyBlob(st);
    const file = new File([blob], `tynys-${st.streak}.png`, { type: 'image/png' });
    // На телефоне открывается меню «Поделиться», где есть Instagram → История. На компьютере картинка скачивается.
    if (navigator.canShare && navigator.canShare({ files: [file] })) {
      try { await navigator.share({ files: [file], title: 'Tynys' }); return; } catch (e) { if (e.name === 'AbortError') return; }
    }
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob); a.download = file.name; document.body.appendChild(a); a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
  };

  // ---------- напоминания ----------
  const pushOk = () => 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
  const b64 = (s) => { const p = '='.repeat((4 - (s.length % 4)) % 4); const r = atob((s + p).replace(/-/g, '+').replace(/_/g, '/')); return Uint8Array.from(r, (ch) => ch.charCodeAt(0)); };
  // service worker может ещё не запуститься (или быть недоступен): ждём не дольше 4 секунд
  const swReady = () => Promise.race([navigator.serviceWorker.ready, new Promise((_, rej) => setTimeout(() => rej(new Error(TX.t('Приложение ещё загружается. Обновите страницу и попробуйте снова.'))), 4000))]);
  async function currentSub() { const reg = await swReady(); return reg.pushManager.getSubscription(); }

  async function reminderCard(box) {
    if (!box) return;
    if (!pushOk()) {
      box.innerHTML = `<h3>${TX.t('Напоминания')}</h3><p class="muted small">${TX.t('Этот браузер не поддерживает уведомления. На iPhone добавьте Tynys на экран «Домой» (Поделиться → На экран «Домой»), откройте оттуда и включите напоминания. Нужна iOS 16.4 или новее.')}</p>`;
      return;
    }
    let sub = null;
    box.innerHTML = `<h3>${TX.t('Напоминания')}</h3><p class="muted small">${TX.t('Загружаю…')}</p>`;
    try { sub = await currentSub(); } catch (e) { /* service worker ещё не готов: покажем выключенный переключатель */ }
    const rem = await TX.api('/api/me/reminder').catch(() => ({ remind: null }));
    const on = !!(sub && rem.remind);
    box.innerHTML = `<div class="rowbetween"><h3>${TX.t('Напоминать каждый день')}</h3>
        <label class="switch"><input type="checkbox" id="remon" ${on ? 'checked' : ''}><i></i></label></div>
      <p class="muted small">${TX.t('Пришлём одно уведомление, если в этот день вы ещё не занимались.')}</p>
      <label class="field">${TX.t('Время')}<input type="time" id="remtime" value="${esc(rem.remind || '20:00')}" ${on ? '' : 'disabled'}></label>
      ${on ? `<button class="block" id="remtest">${TX.t('Прислать пробное уведомление')}</button>` : ''}
      ${Notification.permission === 'denied' ? `<div class="notice bad small">${TX.t('Уведомления запрещены в настройках браузера. Разрешите их для этого сайта и попробуйте снова.')}</div>` : ''}
      <div class="err" id="remerr"></div>`;
    const err = (m) => { const e = $('#remerr'); if (e) e.textContent = m; };
    const save = async () => {
      const perm = await Notification.requestPermission();
      if (perm !== 'granted') { err(TX.t('Без разрешения на уведомления напоминания не придут.')); $('#remon').checked = false; return; }
      const { key } = await TX.api('/api/push/key');
      const reg = await swReady();
      let s = await reg.pushManager.getSubscription();
      if (!s) s = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64(key) });
      await TX.api('/api/push/subscribe', { json: { subscription: s.toJSON(), remind: $('#remtime').value || '20:00', tz_min: -new Date().getTimezoneOffset(), lang: TX.lang === 'kk' ? 'kk' : 'ru' } });
    };
    $('#remon').onchange = async (e) => {
      err('');
      try {
        if (e.target.checked) await save();
        else { const s = await currentSub(); if (s) { await TX.api('/api/push/unsubscribe', { json: { endpoint: s.endpoint } }); await s.unsubscribe(); } }
      } catch (ex) { err(ex.message || String(ex)); }
      reminderCard(box);
    };
    $('#remtime').onchange = async () => { try { await save(); } catch (ex) { err(ex.message); } };
    if ($('#remtest')) $('#remtest').onclick = async () => { try { await TX.api('/api/push/test', { method: 'POST' }); } catch (ex) { err(ex.message); } };
  }
  TX.reminderCard = reminderCard;
})();
