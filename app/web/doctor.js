// Tynys: кабинет врача: направление на спирометрию (одна страница для печати).
(function () {
  const TX = window.TX;
  const { $, esc } = TX;

  TX.screens.doctor = () => `<div class="stack"><h2>Кабинет врача</h2>
    <p class="lead">Инструменты для приёма. Решения о диагнозе и лечении остаются за врачом.</p>
    <button class="card toolcard" id="dref"><b>Направление на спирометрию</b><span class="muted">Одна страница для печати: пачко-годы, стаж, одышка mMRC.</span></button>
    <button class="card toolcard" id="dct"><b>Просмотр КТ грудной клетки</b><span class="muted">Срезы и вращающийся 3D-объём. Файлы DICOM читаются на устройстве и не отправляются на сервер. Просмотр, не диагностика.</span></button>
    <div class="card stack flat"><b>Автоматический анализ снимков</b><p class="muted small">Недоступно. Сегментацию и «находки» не показываем: нужны врач-партнёр, своя проверка точности и регуляторная оценка.</p></div>
    <button class="card toolcard" id="dcamp"><b>Массовые осмотры</b><span class="muted">Ссылка или QR на цех или смену, обезличенные талоны, список на спирометрию и отметка FEV1/FVC.</span></button>
    <button class="linkbtn backlink" id="dback">← В профиль</button></div>`;
  TX.binders.doctor = () => { $('#dref').onclick = () => TX.go('referral'); $('#dcamp').onclick = () => TX.go('campaigns'); $('#dct').onclick = () => TX.go('ct'); $('#dback').onclick = () => TX.go('profile'); };

  const F = { code: '', age: '', sex: '', packs: '', dust: '', mmrc: '', zone: '', note: '' };
  const MMRC = ['0: одышка только при сильной нагрузке', '1: одышка при быстрой ходьбе или подъёме на небольшой склон', '2: идёт медленнее сверстников или останавливается из-за одышки', '3: останавливается через 100 м или несколько минут ходьбы', '4: одышка не даёт выйти из дома или при одевании'];
  const ZONES = { '': 'не указана', low: 'низкий', medium: 'средний', high: 'высокий', na: 'модель не применима для этого возраста' };

  TX.screens.referral = () => `<div class="stack"><h2>Направление</h2>
    <div class="stack noprint" id="refform">
      <label class="field">Код пациента (без ФИО)<input id="f_code" maxlength="24" value="${esc(F.code)}" placeholder="например TYN-482"></label>
      <div class="row"><label class="field">Возраст<input id="f_age" type="number" inputmode="numeric" min="18" max="110" value="${esc(F.age)}"></label>
      <label class="field">Пол<select id="f_sex"><option value="">—</option><option value="м" ${F.sex === 'м' ? 'selected' : ''}>Мужской</option><option value="ж" ${F.sex === 'ж' ? 'selected' : ''}>Женский</option></select></label></div>
      <div class="row"><label class="field">Пачко-годы<input id="f_packs" type="number" inputmode="decimal" min="0" max="200" value="${esc(F.packs)}"></label>
      <label class="field">Стаж в пыли или дыму, лет<input id="f_dust" type="number" inputmode="numeric" min="0" max="60" value="${esc(F.dust)}"></label></div>
      <label class="field">Одышка по шкале mMRC<select id="f_mmrc"><option value="">не оценена</option>${MMRC.map((m, i) => `<option value="${i}" ${String(F.mmrc) === String(i) ? 'selected' : ''}>${m}</option>`).join('')}</select></label>
      <label class="field">Оценка риска в приложении<select id="f_zone">${Object.entries(ZONES).map(([k, v]) => `<option value="${k}" ${F.zone === k ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
      <label class="field">Заметка врача<textarea id="f_note" rows="3" maxlength="400">${esc(F.note)}</textarea></label>
      <p class="muted small">Пачко-годы = сигарет в день ÷ 20 × лет курения. Не вводите ФИО, телефон и адрес: страница не сохраняется на сервере.</p></div>
    <div class="paper" id="paper"></div>
    <div class="actions noprint"><button class="iconbtn" id="rback" aria-label="Назад"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M15 5l-7 7 7 7"/></svg></button><button class="primary" id="rprint">Распечатать или сохранить в PDF</button></div></div>`;

  TX.binders.referral = () => {
    const draw = () => {
      const m = F.mmrc === '' ? 'не оценена' : MMRC[+F.mmrc];
      $('#paper').innerHTML = `<h3>Направление на спирометрию с бронхолитиком</h3>
        <table class="rtable"><tbody>
        <tr><td>Код пациента</td><td>${esc(F.code) || '—'}</td></tr>
        <tr><td>Возраст, пол</td><td>${esc(F.age) || '—'}${F.sex ? ', ' + F.sex : ''}</td></tr>
        <tr><td>Индекс курения</td><td>${F.packs !== '' ? esc(F.packs) + ' пачко-лет' : '—'}</td></tr>
        <tr><td>Стаж в пыли или дыму</td><td>${F.dust !== '' ? esc(F.dust) + ' лет' : '—'}</td></tr>
        <tr><td>Одышка (mMRC)</td><td>${esc(m)}</td></tr>
        <tr><td>Оценка риска в приложении</td><td>${ZONES[F.zone]}</td></tr></tbody></table>
        ${F.note ? `<p><b>Заметка:</b> ${esc(F.note)}</p>` : ''}
        <p><b>Рекомендуется спирометрия с бронхолитиком.</b> Это оценка риска, а не диагноз. Решение принимает врач.</p>
        <p class="muted small">Дата: ${TX.fmtDay(new Date(), true)} — сформировано в Tynys</p>`;
    };
    const bind = [['f_code', 'code'], ['f_age', 'age'], ['f_sex', 'sex'], ['f_packs', 'packs'], ['f_dust', 'dust'], ['f_mmrc', 'mmrc'], ['f_zone', 'zone'], ['f_note', 'note']];
    bind.forEach(([id, k]) => { const el = $('#' + id); el.oninput = el.onchange = () => { F[k] = el.value; draw(); }; });
    $('#rback').onclick = () => TX.go('doctor');
    $('#rprint').onclick = () => window.print();
    draw();
  };
})();
