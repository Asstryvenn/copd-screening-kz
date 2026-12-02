// Tynys: ночная запись кашля. Звук режется на фрагменты по 30 секунд.
// Тихие фрагменты на сервер не уходят вообще, остальные разбираются на сервере в памяти и не сохраняются.
(function () {
  const TX = window.TX;
  const { $, esc } = TX;
  const CHUNK_S = 30;
  const R = { active: false, summary: null, history: null, error: '', pendingNote: '' };

  const MOON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5z"/></svg>';

  // ---------- звук ----------
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  function downsample(buf, from, to) {
    if (from === to) return buf;
    const ratio = from / to, n = Math.floor(buf.length / ratio), out = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const p = i * ratio, i0 = Math.floor(p), i1 = Math.min(buf.length - 1, i0 + 1), f = p - i0;
      out[i] = buf[i0] * (1 - f) + buf[i1] * f;
    }
    return out;
  }
  function encodeWav(samples, rate) {
    const buf = new ArrayBuffer(44 + samples.length * 2), v = new DataView(buf);
    const w = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
    w(0, 'RIFF'); v.setUint32(4, 36 + samples.length * 2, true); w(8, 'WAVE'); w(12, 'fmt ');
    v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
    v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
    w(36, 'data'); v.setUint32(40, samples.length * 2, true);
    let o = 44;
    for (let i = 0; i < samples.length; i++, o += 2) v.setInt16(o, Math.max(-1, Math.min(1, samples[i])) * 0x7fff, true);
    return buf;
  }
  // есть ли во фрагменте что-то громче фона: решаем на устройстве, чтобы не гнать тишину по сети
  function hasSound(x, rate) {
    const fr = Math.max(1, Math.floor(rate * 0.05)), n = Math.floor(x.length / fr);
    if (n < 4) return false;
    const rms = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      let s = 0;
      for (let j = i * fr; j < (i + 1) * fr; j++) s += x[j] * x[j];
      rms[i] = Math.sqrt(s / fr);
    }
    const sorted = Array.from(rms).sort((a, b) => a - b);
    const noise = sorted[Math.floor(n / 2)];
    const peak = sorted[n - 1];
    return peak >= 0.01 && peak >= 3.5 * noise;
  }

  const S = { // состояние текущей записи
    ctx: null, stream: null, proc: null, buf: [], len: 0, rate: 44100, t0: 0, nightId: null,
    queue: [], pumping: false, coughs: 0, sent: 0, quiet: 0, failed: 0, saved: 0, wake: null, wakeOk: true, level: 0, timer: null, hidden: false,
  };

  async function lock() {
    try {
      if (!('wakeLock' in navigator)) { S.wakeOk = false; return; }
      S.wake = await navigator.wakeLock.request('screen');
      S.wakeOk = true;
      S.wake.addEventListener('release', () => { S.wake = null; });
    } catch (e) { S.wakeOk = false; }
  }
  document.addEventListener('visibilitychange', () => {
    if (!S.active && !R.active) return;
    if (document.visibilityState === 'visible') {
      if (S.ctx && S.ctx.state !== 'running') S.ctx.resume().catch(() => {});
      lock();
    } else S.hidden = true;
  });

  // ---------- очередь отправки; без интернета фрагменты ждут в памяти телефона (IndexedDB) ----------
  const IDB = {
    open() {
      return new Promise((res, rej) => {
        if (!window.indexedDB) return rej(new Error('no idb'));
        const r = indexedDB.open('tynys-night', 1);
        r.onupgradeneeded = () => r.result.createObjectStore('jobs', { keyPath: 'id', autoIncrement: true });
        r.onsuccess = () => res(r.result);
        r.onerror = () => rej(r.error);
      });
    },
    async tx(mode, fn) {
      const db = await this.open();
      return new Promise((res, rej) => {
        const t = db.transaction('jobs', mode);
        const out = fn(t.objectStore('jobs'));
        t.oncomplete = () => { db.close(); res(out && out.result); };
        t.onerror = () => { db.close(); rej(t.error); };
      });
    },
    add(job) { return this.tx('readwrite', (st) => st.add(job)); },
    del(id) { return this.tx('readwrite', (st) => st.delete(id)); },
    all() { return this.tx('readonly', (st) => st.getAll()); },
  };
  const FATAL = [401, 404, 409];
  const PENDING_CAP = 300;

  async function send(job) {
    if (job.kind === 'chunk') {
      const j = await TX.api(`/api/night/${job.night}/chunk?offset_s=${job.offset.toFixed(1)}`, { body: job.wav, type: 'audio/wav' });
      if (job.night === S.nightId) { S.coughs = j.coughs_total; S.sent++; }
    } else if (job.kind === 'quiet') {
      await TX.api(`/api/night/${job.night}/quiet`, { json: { offset_s: Number(job.offset.toFixed(1)), dur_s: Number(job.dur.toFixed(1)) } });
      if (job.night === S.nightId) S.quiet++;
    } else {
      return TX.api(`/api/night/${job.night}/finish`, { method: 'POST' });
    }
    return null;
  }
  async function keep(job) { // оставить на телефоне до появления связи
    try {
      const all = await IDB.all();
      if (all.length >= PENDING_CAP) await IDB.del(all[0].id);
      await IDB.add(job);
      S.saved++;
    } catch (e) { S.failed++; }
  }
  async function pump() {
    if (S.pumping) return;
    S.pumping = true;
    while (S.queue.length) {
      const job = S.queue[0];
      try {
        await send(job);
        S.queue.shift();
      } catch (e) {
        job.tries = (job.tries || 0) + 1;
        if (FATAL.includes(e.status)) { S.queue.shift(); S.failed++; }
        else if (job.tries >= 2) { S.queue.shift(); await keep(job); }
        else await sleep(1000);
      }
    }
    S.pumping = false;
  }
  function enqueue(job) { S.queue.push(job); pump(); }

  // отправить накопленное, когда появилась связь
  let syncing = false;
  TX.syncNight = async () => {
    if (syncing || !TX.user || R.active) return;
    syncing = true;
    try {
      const jobs = (await IDB.all()).sort((a, b) => a.id - b.id);
      let finished = false;
      for (const j of jobs) {
        try {
          const out = await send(j);
          await IDB.del(j.id);
          if (j.kind === 'finish' && out) finished = true;
        } catch (e) {
          if (FATAL.includes(e.status) && e.status !== 401) await IDB.del(j.id); else break;
        }
      }
      if (finished) { R.history = null; R.pendingNote = ''; if (document.body.dataset.step === 'night') TX.render(); }
    } catch (e) { /* IndexedDB недоступна: нечего отправлять */ }
    syncing = false;
  };
  window.addEventListener('online', () => TX.syncNight());

  function flush() {
    if (!S.len) return;
    const all = new Float32Array(S.len);
    let o = 0;
    for (const c of S.buf) { all.set(c, o); o += c.length; }
    S.buf = []; S.len = 0;
    const dur = all.length / S.rate;
    const offset = Math.max(0, (Date.now() - S.t0) / 1000 - dur);
    if (dur < 1) return;
    if (hasSound(all, S.rate)) enqueue({ kind: 'chunk', night: S.nightId, offset, wav: encodeWav(downsample(all, S.rate, 16000), 16000) });
    else enqueue({ kind: 'quiet', night: S.nightId, offset, dur: Math.min(CHUNK_S + 1, dur) });
  }

  async function startNight() {
    R.error = '';
    let start;
    try {
      start = await TX.api('/api/night/start', { method: 'POST' });
    } catch (e) { R.error = e.message; return TX.render(); }
    try {
      S.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
    } catch (e) {
      R.error = 'Нет доступа к микрофону. Разрешите его в настройках браузера.';
      try { await TX.api(`/api/night/${start.night_id}/finish`, { method: 'POST' }); } catch (x) { /* пустую ночь не жалко */ }
      return TX.render();
    }
    Object.assign(S, { nightId: start.night_id, buf: [], len: 0, queue: [], coughs: 0, sent: 0, quiet: 0, failed: 0, saved: 0, level: 0, hidden: false, t0: Date.now() });
    S.ctx = new (window.AudioContext || window.webkitAudioContext)();
    S.rate = S.ctx.sampleRate;
    const src = S.ctx.createMediaStreamSource(S.stream);
    S.proc = S.ctx.createScriptProcessor(4096, 1, 1);
    S.proc.onaudioprocess = (ev) => {
      const d = new Float32Array(ev.inputBuffer.getChannelData(0));
      S.buf.push(d); S.len += d.length;
      let pk = 0;
      for (let i = 0; i < d.length; i += 8) pk = Math.max(pk, Math.abs(d[i]));
      S.level = pk;
      if (S.len >= CHUNK_S * S.rate) flush();
    };
    src.connect(S.proc);
    S.proc.connect(S.ctx.destination);
    try { if (navigator.storage && navigator.storage.persist) await navigator.storage.persist(); } catch (e) { /* не критично */ }
    await lock();
    R.active = true; S.active = true; R.summary = null;
    document.body.classList.add('night-mode');
    S.timer = setInterval(tick, 1000);
    TX.render();
  }

  function tick() {
    const el = $('#nclock');
    if (!el) return;
    const s = Math.floor((Date.now() - S.t0) / 1000);
    el.textContent = `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
    $('#ncough').textContent = S.coughs;
    $('#ncwords').textContent = TX.plural(S.coughs, 'кашель', 'кашля', 'кашлей');
    $('#nlevel').style.width = Math.min(100, S.level * 220) + '%';
    const notes = [];
    if (S.ctx && S.ctx.state !== 'running') notes.push('Запись приостановлена системой. Не блокируйте экран.');
    if (!S.wakeOk) notes.push('Браузер не держит экран включённым: запись может прерваться.');
    if (S.saved) notes.push(`Нет связи: фрагментов сохранено на телефоне: ${S.saved}. Они отправятся позже.`);
    if (S.failed) notes.push(`Потеряно фрагментов: ${S.failed}.`);
    $('#nmeta').textContent = notes.join(' ') || 'Слушаю. Телефон можно положить рядом.';
  }

  async function stopNight() {
    const btn = $('#nightstop');
    if (btn) { btn.disabled = true; btn.textContent = 'Завершаю…'; }
    clearInterval(S.timer);
    try { S.proc.disconnect(); } catch (e) { /* уже отключён */ }
    S.stream.getTracks().forEach((t) => t.stop());
    flush();
    try { await S.ctx.close(); } catch (e) { /* ничего */ }
    if (S.wake) { try { await S.wake.release(); } catch (e) { /* ничего */ } }
    // дожидаемся отправки остатка (до 20 секунд), остальное оставляем на телефоне
    for (let i = 0; i < 20 && (S.queue.length || S.pumping); i++) await sleep(1000);
    for (const job of S.queue.splice(0)) await keep(job);
    S.active = false; R.active = false;
    document.body.classList.remove('night-mode');
    try {
      R.summary = await send({ kind: 'finish', night: S.nightId });
      R.history = null;
      TX.syncNight();
    } catch (e) {
      if (FATAL.includes(e.status)) R.error = 'Не удалось завершить ночь: ' + e.message;
      else { await keep({ kind: 'finish', night: S.nightId }); R.pendingNote = 'Ночь сохранена на телефоне. Итог появится, когда будет интернет.'; }
    }
    TX.render();
  }

  // ---------- вид ----------
  function bars(vals, labels, hint) {
    const max = Math.max(1, ...vals), w = 300, h = 110, gap = 6, bw = Math.min(30, Math.max(6, (w - gap * (vals.length - 1)) / vals.length));
    const x0 = (w - (vals.length * bw + (vals.length - 1) * gap)) / 2; // столбцы по центру
    const rects = vals.map((v, i) => {
      const bh = Math.max(v ? 3 : 0, (v / max) * (h - 22));
      return `<rect x="${(x0 + i * (bw + gap)).toFixed(1)}" y="${(h - 16 - bh).toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}" rx="4" class="bar"/>` +
        `<text x="${(x0 + i * (bw + gap) + bw / 2).toFixed(1)}" y="${h - 3}" text-anchor="middle">${esc(labels[i])}</text>`;
    }).join('');
    return `<svg class="bars" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(hint)}">${rects}</svg>`;
  }

  function summaryCard(s) {
    const hrs = s.hourly.map((x) => x.coughs);
    const labels = s.hourly.map((_, i) => String(i + 1));
    const notes = [];
    if (s.too_short) notes.push('Записано меньше получаса: число «в час» не считаем.');
    else if (s.low_coverage) notes.push('Запись шла не всю ночь (телефон мог уснуть или экран погас). Сравнивать с другими ночами стоит осторожно.');
    return `<div class="card stack">
      <div class="muted small">${TX.fmtDate(s.started_at)}, записано ${TX.fmtDur(s.covered_s)}</div>
      <div class="bignum">${s.coughs} <span class="bigunit">${TX.plural(s.coughs, 'кашель', 'кашля', 'кашлей')}</span></div>
      ${s.per_hour !== null ? `<div class="bigline">≈ ${s.per_hour} в час</div>` : ''}
      ${hrs.length ? `<div><div class="muted small">По часам записи</div>${bars(hrs, labels, 'Кашель по часам ночи')}</div>` : ''}
      ${s.peak_hour !== null ? `<p class="small muted">Больше всего кашля: ${s.peak_hour + 1}-й час записи.</p>` : ''}
      ${notes.map((n) => `<div class="notice">${esc(n)}</div>`).join('')}
    </div>`;
  }

  function historyHtml(nights) {
    if (!nights.length) return '<div class="card flat muted">Пока нет записанных ночей. После первой ночи здесь появится динамика.</div>';
    const rec = nights.filter((n) => n.per_hour !== null).slice(0, 14).reverse();
    return `<div class="card stack"><h3>Динамика</h3>
      ${rec.length >= 2 ? `<div><div class="muted small">Кашлей в час по ночам</div>${bars(rec.map((n) => n.per_hour), rec.map((n) => new Date(n.started_at * 1000).getDate()), 'Кашлей в час по ночам')}</div>` : '<p class="muted small">Динамика появится после двух полноценных ночей.</p>'}
      <div>${nights.slice(0, 7).map((n) => `<div class="factor"><span class="tx">${TX.fmtDate(n.started_at)}<small>${TX.fmtDur(n.covered_s)} записи</small></span><b>${n.coughs}</b></div>`).join('')}</div></div>`;
  }

  TX.screens.night = () => {
    if (!TX.user) return `<div class="stack"><h2>Ночной кашель</h2>${TX.lockCard('Ночной замер хранит результаты по ночам, чтобы показывать динамику. Для этого нужен аккаунт.', 'night')}</div>`;
    if (R.active) {
      return `<div class="nightrec">
        <div class="moon" aria-hidden="true">${MOON}</div>
        <div class="muted">Идёт запись</div>
        <div class="clock" id="nclock">0:00:00</div>
        <div><b class="ncough" id="ncough">0</b> <span id="ncwords">кашлей</span></div>
        <div class="nlevel" aria-hidden="true"><i id="nlevel"></i></div>
        <div class="small muted nmeta" id="nmeta" aria-live="polite">Запускаю…</div>
        <button class="nightstop" id="nightstop">Закончить ночь</button>
      </div>`;
    }
    return `<div class="stack"><h2>Ночной кашель</h2>
      ${R.summary ? `<div class="notice ok">Ночь записана.</div>${summaryCard(R.summary)}` : ''}
      ${R.pendingNote ? `<div class="notice">${esc(TX.t(R.pendingNote))}</div>` : ''}
      <p class="lead">Положите телефон у кровати. За ночь приложение посчитает кашель и покажет, как он меняется от ночи к ночи.</p>
      <div class="card flat stack">
        <h3>Как подготовиться</h3>
        <ul class="plain"><li>Поставьте телефон на зарядку и положите на расстоянии вытянутой руки.</li><li>Не закрывайте приложение и не блокируйте экран: пока экран включён, запись идёт. Яркость можно убавить.</li><li>Звук не сохраняется: фрагменты по 30 секунд разбираются и сразу удаляются. Тихие фрагменты даже не покидают телефон.</li></ul>
      </div>
      <div class="notice">Это <b>не диагноз</b>. Ночью точность подсчёта не проверена: храп и другие звуки могут считаться кашлем. Числа нужны, чтобы видеть изменения, и их стоит показать врачу.</div>
      ${R.error ? `<div class="err">${esc(R.error)}</div>` : ''}
      <div id="nighthist"><div class="card flat muted">Загружаю историю…</div></div>
      <div class="actions"><button class="primary" id="nightstart">${R.summary ? 'Начать ещё одну ночь' : 'Начать ночь'}</button></div></div>`;
  };

  TX.binders.night = () => {
    TX.wireLogin($('#view'));
    if (R.active) {
      $('#nightstop').onclick = stopNight;
      tick();
      return;
    }
    const st = $('#nightstart');
    if (st) st.onclick = startNight;
    const box = $('#nighthist');
    if (!box) return;
    const show = (n) => { const b = $('#nighthist'); if (b) b.innerHTML = historyHtml(n); };
    if (R.history) return show(R.history);
    TX.api('/api/nights').then((j) => { R.history = j.nights; show(j.nights); }).catch((e) => { const b = $('#nighthist'); if (b) b.innerHTML = `<div class="notice bad">Не удалось загрузить историю: ${esc(e.message)}</div>`; });
  };
  TX.night = R;
})();
