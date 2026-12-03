// Tynys: массовые осмотры. Ссылка или QR на цех или смену, талон без ФИО, список жёлтой и красной зон для спирометрии.
(function () {
  const TX = window.TX;
  const { $, esc } = TX;
  const ZN = { low: ['низкий', 'ok'], medium: ['средний', 'warn'], high: ['высокий', 'bad'] };
  // Зоны нет: модель обучена на 40–79 годах, для другого возраста она не применима.
  const NA_TEXT = 'модель не применима для этого возраста';
  const pill = (z) => (ZN[z] ? `<span class="pill ${ZN[z][1]}">${ZN[z][0]}</span>` : `<span class="pill">${NA_TEXT}</span>`);
  const linkOf = (token) => `${location.origin}/?s=${encodeURIComponent(token)}`;
  const fmtTime = (ts) => { const d = new Date(ts * 1000); return `${TX.fmtDay(d)}, ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };

  // ---------- работник: вход по ссылке ----------
  TX.screenIntro = (s) => `<div class="stack">
    <div class="card stack flat"><div class="muted small">Медицинский осмотр</div><div class="bigline">${esc(s.name)}</div></div>
    <h1>Проверка риска ХОБЛ</h1>
    <p class="lead">3 минуты: анкета и запись кашля. В конце вы получите номер талона, например <b>TYN-482</b>. По нему медработник поймёт, нужна ли вам спирометрия.</p>
    ${s.active ? '' : '<div class="notice bad">Этот осмотр закрыт. Спросите у медработника новую ссылку.</div>'}
    <div class="notice info">Это <b>не диагноз</b>, а оценка риска. Подтвердить болезнь может только врач по спирометрии.</div>
    <div class="card stack">
      <label class="checkline"><input type="checkbox" id="agree"> <span>Я понимаю, что это оценка риска, а не диагноз.</span></label>
      <label class="checkline"><input type="checkbox" id="agree2"> <span>Согласен(на), что мои ответы, показатели кашля и результат сохранятся <b>обезличенно</b> под номером талона и будут видны медработнику этого осмотра. ФИО, телефон и звук не сохраняются. В списке осмотра видны только номер талона, зона риска и отметка спирометрии.</span></label>
    </div>
    <div class="actions"><button class="primary" id="start" disabled>Начать</button></div></div>`;

  TX.bindScreenIntro = () => {
    const a = $('#agree'), b = $('#agree2'), start = $('#start');
    a.onchange = b.onchange = () => (start.disabled = !(a.checked && b.checked && TX.state.screen.active));
    start.onclick = () => TX.go('about');
  };

  TX.screenSubmit = async () => {
    const st = TX.state, c = st.cough;
    const cough = c && c.ok !== undefined && c.n_coughs !== undefined
      ? { n_coughs: c.n_coughs, quality: c.quality, snr_db: c.summary && c.summary.snr_db != null ? c.summary.snr_db : null, noise_dbfs: c.bg_db ?? c.noise_dbfs ?? null, noisy_room: !!c.noisy_room }
      : null;
    const j = await TX.api('/api/screen/' + encodeURIComponent(st.screen.token), { json: { consent: true, answers: st.answers, cough } });
    st.screen.ticket = j;
  };

  TX.ticketBox = () => {
    const t = TX.state.screen.ticket;
    const na = !t.zone;
    const refer = t.zone !== 'low';
    return `<div class="ticket"><div class="muted small">Ваш номер талона</div><div class="tcode">${esc(t.code)}</div>
      <div class="muted small">${esc(t.campaign)}</div></div>
      <p>${na ? '<b>Модель оценки риска не применима для вашего возраста</b> (она обучена на людях 40–79 лет), поэтому зону риска мы не выдаём. Покажите номер медработнику: решение о спирометрии примет он.'
        : refer ? '<b>Вас пригласят на спирометрию по этому номеру.</b> Сфотографируйте экран или запишите номер.' : 'Спирометрия по результатам анкеты сейчас не требуется. Номер сохраните на всякий случай.'}</p>
      <p class="muted small">Под номером хранятся только обезличенные ответы и итог. Имени и телефона в базе нет.</p>`;
  };

  // ---------- медработник: список осмотров ----------
  TX.screens.campaigns = () => {
    if (!TX.user) return `<div class="stack"><h2>Массовые осмотры</h2>${TX.lockCard('Создавать ссылки на осмотр и видеть талоны может только вошедший медработник.', 'campaigns')}</div>`;
    return `<div class="stack"><h2>Массовые осмотры</h2>
      <p class="lead">Ссылка или QR на цех или смену. Работники проходят проверку без регистрации и получают обезличенный талон.</p>
      <form class="card stack" id="cform"><label class="field">Цех или смена<input id="cname" maxlength="60" placeholder="Например: Цех 3, смена А" autocomplete="off"></label>
        <p class="muted small">Не пишите в названии ФИО и другие личные данные.</p>
        <button class="primary block" type="submit">Создать ссылку</button><div class="err" id="cerr"></div></form>
      <div id="clist" class="stack"><p class="muted">Загружаю…</p></div>
      <button class="linkbtn backlink" id="cback">← В кабинет врача</button></div>`;
  };
  TX.binders.campaigns = async () => {
    TX.wireLogin($('#view'));
    if (!TX.user) return;
    $('#cback').onclick = () => TX.go('doctor');
    $('#cform').onsubmit = async (e) => {
      e.preventDefault();
      $('#cerr').textContent = '';
      const name = $('#cname').value.trim();
      if (!name) { $('#cerr').textContent = 'Укажите цех или смену'; return; }
      try {
        const c = await TX.api('/api/campaigns', { json: { name } });
        TX.campaignId = c.id;
        TX.go('campaign');
      } catch (err) { $('#cerr').textContent = err.message; }
    };
    try {
      const { campaigns } = await TX.api('/api/campaigns');
      $('#clist').innerHTML = campaigns.length
        ? campaigns.map((c) => `<button class="card toolcard" data-cid="${esc(c.id)}"><b>${esc(c.name)}</b>
            <span class="muted small">${fmtTime(c.created_at)}${c.active ? '' : ' · закрыт'}</span>
            <span class="small">Талонов: ${c.counts.total} · <span class="zt warn">средний ${c.counts.medium}</span> · <span class="zt bad">высокий ${c.counts.high}</span>${c.counts.na ? ` · без зоны (возраст) ${c.counts.na}` : ''} · спирометрия отмечена: ${c.counts.marked}</span></button>`).join('')
        : '<p class="muted">Осмотров пока нет.</p>';
      $('#clist').querySelectorAll('[data-cid]').forEach((b) => (b.onclick = () => { TX.campaignId = b.dataset.cid; TX.go('campaign'); }));
    } catch (err) { $('#clist').innerHTML = `<div class="notice bad">${esc(err.message)}</div>`; }
  };

  // ---------- медработник: один осмотр ----------
  const CV = { all: false };
  TX.screens.campaign = () => `<div class="stack" id="camp"><p class="muted">Загружаю…</p></div>`;
  TX.binders.campaign = async () => {
    if (!TX.user) return TX.go('campaigns');
    let c;
    try { c = await TX.api(`/api/campaigns/${encodeURIComponent(TX.campaignId)}${CV.all ? '?all=1' : ''}`); }
    catch (err) { $('#camp').innerHTML = `<div class="notice bad">${esc(err.message)}</div><button class="linkbtn backlink" id="kback">← Все осмотры</button>`; $('#kback').onclick = () => TX.go('campaigns'); return; }
    const url = linkOf(c.token), k = c.counts;
    let qr = '';
    try { qr = TynysQR.svg(url); } catch (e) { qr = '<p class="muted small">Не удалось построить QR. Используйте ссылку.</p>'; }
    const row = (t) => `<tr data-code="${esc(t.code)}"><td><b>${esc(t.code)}</b><div class="muted small">${fmtTime(t.created_at)}${t.cough_recorded ? '' : ' · без кашля'}</div></td><td>${pill(t.zone)}</td>
      <td><div class="seg mini" role="radiogroup" aria-label="FEV1/FVC после бронхолитика ниже 0,70 у ${esc(t.code)}">
        <button class="${t.low_ratio === true ? 'sel' : ''}" data-v="1">да</button><button class="${t.low_ratio === false ? 'sel' : ''}" data-v="0">нет</button><button class="${t.low_ratio === null ? 'sel' : ''}" data-v="">—</button></div></td></tr>`;
    $('#camp').innerHTML = `<h2>${esc(c.name)}</h2>
      <div class="paper poster stack"><div class="noprint muted small">Плакат для печати</div>
        <h3>Проверка риска ХОБЛ: ${esc(c.name)}</h3><div class="qrbox">${qr}</div>
        <p>Наведите камеру телефона на код. 3 минуты: анкета и запись кашля. Без регистрации: в конце вы получите номер талона.</p>
        <p class="small">Это оценка риска, а не диагноз.</p></div>
      <div class="card stack noprint"><label class="field">Ссылка для работников<input id="clink" readonly value="${esc(url)}"></label>
        <div class="row"><button id="ccopy">Скопировать</button><button id="cprint">Распечатать плакат</button></div>
        <button class="block ${c.active ? 'danger' : ''}" id="ctoggle">${c.active ? 'Закрыть приём талонов' : 'Открыть приём снова'}</button>
        ${c.active ? '' : '<div class="notice">Осмотр закрыт: новые талоны не выдаются.</div>'}</div>
      <div class="grid3 noprint"><div class="chip"><b>${k.total}</b><small>всего</small></div><div class="chip zc warn"><b>${k.medium}</b><small>средний</small></div><div class="chip zc bad"><b>${k.high}</b><small>высокий</small></div></div>
      ${k.na ? `<div class="notice noprint">Талонов без зоны: <b>${k.na}</b>. Для этого возраста ${NA_TEXT} (она обучена на людях 40–79 лет). Они показаны в списке ниже; решение о спирометрии за медработником.</div>` : ''}
      <div class="card stack noprint"><h3>Направить на спирометрию</h3>
        <p class="muted small">Сначала высокий риск, потом средний. После спирометрии отметьте: <b>FEV1/FVC после бронхолитика &lt; 0,70</b>. Отметку ставит врач по протоколу; это метка для будущей проверки модели, а не диагноз в приложении.</p>
        <label class="checkline"><input type="checkbox" id="call" ${CV.all ? 'checked' : ''}> <span>Показать и низкий риск (${k.low})</span></label>
        ${c.tickets.length ? `<table class="rtable"><thead><tr><th>Талон</th><th>Риск</th><th>&lt; 0,70</th></tr></thead><tbody>${c.tickets.map(row).join('')}</tbody></table>` : '<p class="muted">Пока нет талонов с жёлтой или красной зоной или без зоны.</p>'}
        <p class="muted small">Отмечено: ${k.marked}, из них «да»: ${k.low_ratio_yes}.</p><div class="err" id="terr"></div></div>
      <button class="linkbtn backlink noprint" id="kback">← Все осмотры</button>`;
    $('#kback').onclick = () => TX.go('campaigns');
    $('#ccopy').onclick = async () => {
      try { await navigator.clipboard.writeText(url); $('#ccopy').textContent = 'Скопировано'; }
      catch (e) { $('#clink').select(); }
    };
    $('#cprint').onclick = () => window.print();
    $('#call').onchange = (e) => { CV.all = e.target.checked; TX.render(true); };
    $('#ctoggle').onclick = async () => {
      if (c.active && !window.confirm('Закрыть приём? По ссылке больше нельзя будет получить талон.')) return;
      try { await TX.api(`/api/campaigns/${encodeURIComponent(c.id)}`, { method: 'PATCH', json: { active: !c.active } }); TX.render(true); }
      catch (err) { $('#terr').textContent = err.message; }
    };
    $('#camp').querySelectorAll('tr[data-code] button').forEach((b) => (b.onclick = async () => {
      const code = b.closest('tr').dataset.code, v = b.dataset.v;
      try {
        await TX.api(`/api/campaigns/${encodeURIComponent(c.id)}/tickets/${encodeURIComponent(code)}/spiro`, { method: 'PUT', json: { low_ratio: v === '' ? null : v === '1' } });
        TX.render(true);
      } catch (err) { $('#terr').textContent = err.message; }
    }));
  };
})();
