// Tynys: аптеки рядом (OpenStreetMap) и справочник лекарств. Лечение не подбираем: это делает врач.
(function () {
  const TX = window.TX;
  const { $, esc } = TX;
  const M = { tab: 'near', meds: null, q: '', sym: null, found: null, addr: '', radius: 2000, busy: false };
  const ico = (d) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
  const PIN = ico('<path d="M12 21s-7-6.2-7-11.5A7 7 0 0 1 19 9.5C19 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/>');
  const GPS = ico('<circle cx="12" cy="12" r="3.5"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/><circle cx="12" cy="12" r="8"/>');
  const km = (m) => (m < 1000 ? `${m} ${TX.t('м')}` : `${(m / 1000).toFixed(1).replace(/\.0$/, '').replace('.', ',')} ${TX.t('км')}`);

  TX.screens.pharm = () => `<div class="stack pharm"><div><button class="linkbtn backlink" id="phback">← ${TX.t('Назад')}</button></div>
    <h2>Аптеки и лекарства</h2>
    <nav class="segtabs" role="tablist"><button role="tab" data-ptab="near" class="${M.tab === 'near' ? 'on' : ''}">Аптеки рядом</button><button role="tab" data-ptab="meds" class="${M.tab === 'meds' ? 'on' : ''}">Лекарства</button></nav>
    <div id="phbody"></div></div>`;

  // ---------- аптеки ----------
  function nearHtml() {
    const f = M.found;
    return `<div class="card stack">
        <button class="primary block" id="phgps">${GPS}<span>${TX.t('Найти рядом со мной')}</span></button>
        <div class="or">${TX.t('или')}</div>
        <form class="stack" id="phform"><label class="field">${TX.t('Город и адрес')}<input type="text" id="phaddr" autocomplete="street-address" placeholder="Алматы, Абая 10" value="${esc(M.addr)}"></label>
          <div class="row"><label class="field">${TX.t('Радиус')}<select id="phrad">${[1000, 2000, 5000].map((r) => `<option value="${r}" ${M.radius === r ? 'selected' : ''}>${km(r)}</option>`).join('')}</select></label>
          <button class="block" type="submit" id="phfind">${TX.t('Найти')}</button></div></form>
        <p class="muted small">${TX.t('Адрес нужен только для поиска и не сохраняется.')}</p></div>
      <div id="phres">${M.busy ? `<div class="card flat center muted"><div class="spin"></div>${TX.t('Ищу аптеки на карте… Это может занять до минуты.')}</div>` : f ? resHtml(f) : ''}</div>`;
  }
  function resHtml(f) {
    if (!f.items.length) return `<div class="card flat muted">${TX.t('Рядом аптек не нашлось. Увеличьте радиус или проверьте адрес.')}</div>`;
    return `<p class="muted small">${f.center.label ? esc(f.center.label.split(',').slice(0, 3).join(',')) + ' · ' : ''}${TX.t('найдено')}: ${f.items.length}</p>
      <div class="phlist">${f.items.map((p) => `<div class="phitem"><div class="phmain"><b>${esc(p.name)}</b>
          <span class="muted small">${[p.address, p.hours].filter(Boolean).map(esc).join(' · ') || TX.t('Адрес и часы работы не указаны на карте')}</span></div>
          <span class="phdist">${km(p.dist_m)}</span>
          <div class="phact">${p.phone ? `<a class="mini btn" href="tel:${esc(p.phone.split(';')[0].replace(/[^\d+]/g, ''))}">${TX.t('Позвонить')}</a>` : ''}
            <a class="mini btn" target="_blank" rel="noopener" href="https://www.google.com/maps/dir/?api=1&destination=${p.lat},${p.lon}">${TX.t('Маршрут')}</a></div></div>`).join('')}</div>
      <p class="muted small">${TX.t('Данные карты')}: © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>. ${TX.t('Наличие лекарств и цены уточняйте по телефону аптеки или в приложениях аптек.')}</p>`;
  }
  async function search(params) {
    M.busy = true; draw();
    try {
      M.found = await TX.api('/api/pharmacies?' + new URLSearchParams({ ...params, radius: M.radius }).toString());
    } catch (e) { M.found = null; M.busy = false; draw(); const r = $('#phres'); if (r) r.innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; return; }
    M.busy = false; draw();
  }
  function bindNear() {
    $('#phrad').onchange = (e) => (M.radius = +e.target.value);
    $('#phform').onsubmit = (e) => { e.preventDefault(); M.addr = $('#phaddr').value.trim(); if (M.addr.length >= 3) search({ q: M.addr }); };
    $('#phgps').onclick = () => {
      if (!navigator.geolocation) { $('#phres').innerHTML = `<div class="notice bad">${TX.t('Геолокация недоступна. Введите город и адрес.')}</div>`; return; }
      $('#phgps').disabled = true;
      navigator.geolocation.getCurrentPosition(
        (pos) => search({ lat: pos.coords.latitude.toFixed(4), lon: pos.coords.longitude.toFixed(4) }),
        () => { const b = $('#phgps'); if (b) b.disabled = false; $('#phres').innerHTML = `<div class="notice bad">${TX.t('Не удалось определить место. Разрешите геолокацию или введите город и адрес.')}</div>`; },
        { enableHighAccuracy: false, timeout: 15000, maximumAge: 600000 });
    };
  }

  // ---------- лекарства ----------
  const L = (o) => (TX.lang === 'kk' && o.kk ? { ...o, ...o.kk } : o);
  function medCard(m0, open) {
    const m = L(m0);
    return `<details class="med ${m0.group}" ${open ? 'open' : ''}><summary><span class="medtxt"><b>${esc(m.title)}</b><small>${esc(m.cls)}</small></span></summary>
        <div class="stack small"><p>${esc(m.what)}</p>
          ${m0.how ? `<p><b>${TX.t('Как применяют')}.</b> ${esc(m0.how)}</p>` : ''}
          ${m0.watch ? `<p class="medwatch">${esc(m0.watch)}</p>` : ''}
          ${m0.brands && m0.brands.length ? `<p class="muted">${TX.t('Примеры торговых названий')}: ${m0.brands.map(esc).join(', ')}</p>` : ''}</div></details>`;
  }
  function symHtml(d) {
    const kk = TX.lang === 'kk';
    const chips = `<div class="symchips" role="group">${d.symptoms.map((x) => `<button class="symchip ${M.sym === x.id ? 'on' : ''} ${x.urgent ? 'urgent' : ''}" data-sym="${x.id}" aria-pressed="${M.sym === x.id}">${esc(kk ? x.kk_title : x.title)}</button>`).join('')}</div>`;
    const x = d.symptoms.find((y) => y.id === M.sym);
    if (!x) return chips;
    const list = x.meds.map((id) => d.items.find((m) => m.id === id)).filter(Boolean);
    return `${chips}<div class="card symcard stack" id="symcard">
        ${x.urgent ? `<div class="notice bad symurgent"><span>${TX.t('Если тяжело дышать, губы синеют или трудно говорить, звоните 103.')}</span><button class="sosbtn" data-sos>SOS</button></div>` : ''}
        <div><h3>${TX.t('Почему')}</h3><p>${esc(kk ? x.why_kk : x.why)}</p></div>
        ${list.length ? `<div class="stack"><h3>${TX.t('Что врачи обычно рассматривают')}</h3>${list.map((m) => medCard(m)).join('')}</div>` : ''}
        <div class="askdoc"><h3>${TX.t('Уточните у врача')}</h3><ul>${(kk ? x.ask_kk : x.ask).map((q) => `<li>${esc(q)}</li>`).join('')}</ul>
          <p class="small">${esc(kk ? d.symptoms_note_kk : d.symptoms_note)}</p></div></div>`;
  }
  function medsHtml() {
    const d = M.meds;
    const q = M.q.trim().toLowerCase();
    const hit = (m) => !q || [m.title, m.cls, ...(m.brands || []), m.kk && m.kk.title].filter(Boolean).join(' ').toLowerCase().includes(q);
    const groups = d.groups.map((g) => {
      const list = d.items.filter((m) => m.group === g.id && hit(m));
      if (!list.length) return '';
      return `<h3 class="medgroup ${g.id}">${esc(TX.lang === 'kk' ? g.kk : g.title)}</h3>${list.map((m) => medCard(m, !!q && list.length === 1)).join('')}`;
    }).join('');
    return `<div class="stack"><h3>${TX.t('Что вас беспокоит?')}</h3>${symHtml(d)}</div>
      <h3>${TX.t('Все лекарства')}</h3>
      <input type="search" id="medq" placeholder="${TX.t('Название или группа: сальбутамол, спирива…')}" value="${esc(M.q)}">
      <div id="medlist" class="stack">${groups || `<p class="muted">${TX.t('Ничего не нашлось. Проверьте написание или спросите фармацевта.')}</p>`}</div>
      <p class="muted small">${TX.t('Многие из этих лекарств отпускаются по рецепту. Цены и наличие ищите по названию в приложениях аптек (например, i-teka, Aurma, Kaspi).')} ${esc(d.note)}</p>`;
  }

  function draw() {
    const box = $('#phbody');
    if (!box) return;
    if (M.tab === 'near') { box.innerHTML = nearHtml(); bindNear(); return; }
    box.innerHTML = medsHtml();
    document.querySelectorAll('[data-sym]').forEach((b) => (b.onclick = () => {
      M.sym = M.sym === b.dataset.sym ? null : b.dataset.sym; draw();
      const c = $('#symcard'); if (c) c.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }));
    const inp = $('#medq');
    inp.oninput = () => { M.q = inp.value; const pos = inp.selectionStart; draw(); const n = $('#medq'); n.focus(); n.setSelectionRange(pos, pos); };
  }

  TX.openPharm = (tab) => { M.tab = tab || 'near'; M.from = TX.state && TX.state.step; TX.go('pharm'); };
  TX.binders.pharm = async () => {
    $('#phback').onclick = () => TX.go(M.from && M.from !== 'pharm' ? M.from : TX.user ? 'profile' : 'intro');
    document.querySelectorAll('[data-ptab]').forEach((b) => (b.onclick = () => { M.tab = b.dataset.ptab; TX.render(); }));
    if (M.tab === 'meds' && !M.meds) {
      $('#phbody').innerHTML = `<div class="card flat muted">${TX.t('Загружаю…')}</div>`;
      try { M.meds = await TX.api('/api/meds'); } catch (e) { $('#phbody').innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; return; }
    }
    draw();
  };
})();
