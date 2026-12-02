// Tynys: подписка (бесплатно, Plus, Клиника). Оплаты в приложении пока нет: человек оставляет заявку, админ включает тариф.
(function () {
  const TX = window.TX;
  const { $, esc } = TX;
  const P = { plans: null, mine: null, pick: null };

  const CHECK = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';
  const feats = (id, l) => {
    const f = [];
    f.push(l.rehab_nodes === null ? 'Все уроки и упражнения пути' : `Первые ${l.rehab_nodes} шага пути упражнений`);
    f.push(l.ai_per_day === null ? 'ИИ-помощник без дневного лимита' : `ИИ-помощник: ${l.ai_per_day} сообщений в день`);
    f.push('Проверка риска и ночной кашель');
    f.push('Отчёт для врача (PDF)');
    if (id === 'clinic') { f.push('QR-осмотры цехов и смен без ограничения'); f.push('Список жёлтой и красной зон, отметка спирометрии'); f.push('Просмотр КТ для врачей'); }
    return f;
  };
  const WHO = { free: 'Чтобы начать', plus: 'Для себя и семьи', clinic: 'Для медцентров и работодателей' };

  TX.screens.plans = () => `<div class="stack plans"><h2>Подписка</h2>
    <p class="muted">Проверка риска всегда бесплатна. Подписка открывает весь путь упражнений и больше вопросов ИИ-помощнику.</p>
    <div id="plansbody"><div class="card flat muted">Загружаю…</div></div>
    <button class="linkbtn backlink" id="plback">← Назад</button></div>`;

  function draw() {
    const box = $('#plansbody');
    if (!box) return;
    const cur = P.mine ? P.mine.plan : 'free';
    const pend = P.mine && P.mine.pending_request;
    box.innerHTML = `${P.mine && cur !== 'free' ? `<div class="notice ok">${TX.t('Ваш тариф')}: <b>${esc(P.plans[cur].title)}</b>${P.mine.until ? ` ${TX.t('до')} ${TX.fmtDay(new Date(P.mine.until * 1000), true)}` : ''}</div>` : ''}
      ${pend ? `<div class="notice">${TX.t('Заявка отправлена')}: <b>${esc(P.plans[pend.plan].title)}</b>. ${TX.t('Мы свяжемся с вами по email аккаунта.')}</div>` : ''}
      <div class="plangrid">${['free', 'plus', 'clinic'].map((id) => {
        const p = P.plans[id];
        const isCur = id === cur;
        return `<div class="plancard ${id} ${isCur ? 'cur' : ''}">
          <div class="plantop"><span class="planwho">${WHO[id]}</span><h3>${esc(p.title)}</h3>
          <div class="planprice">${id === 'free' ? '0 ₸' : p.price ? esc(p.price) : TX.t('Цена уточняется')}</div></div>
          <ul>${feats(id, p).map((f) => `<li>${CHECK}<span>${f}</span></li>`).join('')}</ul>
          ${isCur ? `<div class="planbadge">${TX.t('Текущий тариф')}</div>` : id === 'free' ? '' : `<button class="${id === 'plus' ? 'primary' : ''} block" data-want="${id}">${id === 'clinic' ? 'Подключить клинику' : 'Оформить Plus'}</button>`}
        </div>`;
      }).join('')}</div>
      <p class="muted small">Оплата в приложении пока не подключена: после заявки администратор включит тариф и пришлёт способ оплаты.</p>`;
    box.querySelectorAll('[data-want]').forEach((b) => (b.onclick = () => ask(b.dataset.want)));
  }

  function ask(plan) {
    if (!TX.user) { TX.requireLogin('plans'); return; }
    const box = $('#plansbody');
    box.insertAdjacentHTML('afterbegin', `<form class="card stack" id="reqform"><h3>${plan === 'clinic' ? 'Заявка от клиники' : 'Заявка на Tynys Plus'}</h3>
      <label class="field">${plan === 'clinic' ? 'Название клиники или предприятия, сколько человек' : 'Комментарий (по желанию)'}<textarea id="reqnote" rows="3" maxlength="500"></textarea></label>
      <div class="err" id="reqerr"></div><button class="primary block" type="submit">Отправить заявку</button></form>`);
    $('#reqnote').focus();
    $('#reqform').onsubmit = async (e) => {
      e.preventDefault();
      try {
        await TX.api('/api/me/plan-request', { json: { plan, note: $('#reqnote').value } });
        P.mine = await TX.api('/api/me/plan');
        draw();
      } catch (ex) { $('#reqerr').textContent = ex.message; }
    };
  }

  TX.binders.plans = async () => {
    $('#plback').onclick = () => TX.go(TX.user ? 'profile' : 'intro');
    try {
      P.plans = (await TX.api('/api/plans')).plans;
      P.mine = TX.user ? await TX.api('/api/me/plan') : null;
      draw();
    } catch (e) { $('#plansbody').innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; }
  };
})();
