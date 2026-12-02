// Tynys: знакомство с приложением после регистрации (карточки со стрелками, как флешкарты).
(function () {
  const TX = window.TX;
  const { $ } = TX;
  const I = (d) => `<svg viewBox="0 0 120 120" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
  // рисунки сделаны под приложение: линии и дуги, как дыхание
  const ART = {
    check: I('<circle cx="60" cy="60" r="38" opacity=".25"/><path d="M60 22v76M40 44c-10 6-16 18-16 32 0 8 6 12 14 8 6-4 8-14 8-24M80 44c10 6 16 18 16 32 0 8-6 12-14 8-6-4-8-14-8-24"/><path d="M40 98l14 12 28-28" stroke-width="5"/>'),
    night: I('<path d="M78 26a36 36 0 1 0 22 54A30 30 0 0 1 78 26z"/><path d="M20 98c10-10 18-10 28 0s18 10 28 0 18-10 28 0" opacity=".5"/><circle cx="96" cy="30" r="3"/><circle cx="106" cy="46" r="2"/>'),
    rehab: I('<path d="M14 70c14-18 28-18 42 0s28 18 42 0" /><path d="M14 90c14-18 28-18 42 0s28 18 42 0" opacity=".45"/><circle cx="60" cy="38" r="12"/><path d="M60 50v14"/>'),
    chat: I('<path d="M20 30h80v50H58l-20 18V80H20z"/><path d="M36 48h48M36 62h30" opacity=".6"/>'),
    lock: I('<rect x="28" y="52" width="64" height="48" rx="12"/><path d="M42 52V40a18 18 0 0 1 36 0v12"/><path d="M60 70v14"/>'),
    doc: I('<path d="M34 16h40l20 20v68H34z"/><path d="M74 16v20h20M46 56h34M46 70h34M46 84h20"/>'),
    graph: I('<path d="M20 96h82M20 96V24"/><path d="M28 80l20-22 18 12 28-40" stroke-width="4"/><circle cx="94" cy="30" r="4"/>'),
    plus: I('<circle cx="60" cy="60" r="38" opacity=".3"/><path d="M60 38v44M38 60h44" stroke-width="5"/>'),
  };
  const PATIENT = [
    { art: 'check', t: 'Проверка за 3 минуты', d: 'Анкета и запись кашля показывают, стоит ли идти на спирометрию. Это оценка риска, а не диагноз.' },
    { art: 'night', t: 'Ночной кашель', d: 'Положите телефон у кровати, и утром увидите, сколько раз вы кашляли и в какие часы. Экран должен быть включён, телефон на зарядке.' },
    { art: 'rehab', t: 'Дыхательные упражнения', d: 'Короткие задания и уроки. За них начисляются очки, растут уровни и серия дней.' },
    { art: 'chat', t: 'ИИ-помощник', d: 'Объясняет простыми словами, но не ставит диагноз и не назначает лечение.' },
    { art: 'lock', t: 'Ваши данные', d: 'Звук не сохраняется: он разбирается сразу и удаляется. Данные можно скачать или удалить в любой момент.' },
  ];
  const DOCTOR = [
    { art: 'doc', t: 'Направление на спирометрию', d: 'Соберите одну страницу для пациента: пачко-годы, стаж во вредных условиях, одышка по mMRC и пометка о спирометрии с бронхолитиком.' },
    { art: 'graph', t: 'Динамика кашля по ночам', d: 'Пациент может показать вам отчёт с ночными замерами. Числа показывают изменения, порогов нормы у приложения нет: их задаёте вы.' },
    { art: 'plus', t: 'Что ещё в планах', d: 'Список пациентов по зонам риска и отметка результата спирометрии. Анализ снимков КТ и МРТ пока не делается: для него нужна проверенная модель, врач-партнёр и регуляторная оценка.' },
    { art: 'lock', t: 'Конфиденциальность', d: 'Кабинет врача открывается только по коду клиники-партнёра. Данные пациентов вам не открываются: пациент сам решает, что показать.' },
  ];
  let idx = 0;
  const cards = () => (TX.user && TX.user.role === 'doctor' ? DOCTOR : PATIENT);

  TX.screens.onboard = () => {
    const c = cards()[idx];
    const last = idx === cards().length - 1;
    return `<div class="onboard" id="obroot">
      <button class="linkbtn skip" id="obskip">Пропустить</button>
      <div class="obcard" id="obcard"><div class="obart" data-i="${idx}">${ART[c.art]}</div><h2>${c.t}</h2><p class="lead">${c.d}</p></div>
      <div class="dots" role="tablist">${cards().map((_, i) => `<i class="${i === idx ? 'on' : ''}"></i>`).join('')}</div>
      <div class="actions"><button class="iconbtn" id="obprev" aria-label="Назад" ${idx === 0 ? 'disabled' : ''}><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><path d="M15 5l-7 7 7 7"/></svg></button>
        <button class="primary" id="obnext">${last ? 'Начать' : 'Далее'}</button></div></div>`;
  };
  TX.binders.onboard = () => {
    const finish = () => { idx = 0; const n = TX.afterOnboard || 'profile'; TX.afterOnboard = null; TX.go(n); };
    const step = (d) => { const n = idx + d; if (n < 0) return; if (n >= cards().length) return finish(); idx = n; TX.render(); };
    $('#obskip').onclick = finish;
    $('#obprev').onclick = () => step(-1);
    $('#obnext').onclick = () => step(1);
    const el = $('#obcard');
    let x0 = null;
    el.addEventListener('touchstart', (e) => { x0 = e.touches[0].clientX; }, { passive: true });
    el.addEventListener('touchend', (e) => { if (x0 === null) return; const dx = e.changedTouches[0].clientX - x0; x0 = null; if (Math.abs(dx) > 50) step(dx < 0 ? 1 : -1); });
  };


})();
