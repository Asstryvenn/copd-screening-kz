// Tynys: анкета, запись кашля, результат. Без фреймворков и сборки.
// Тексты на двух языках лежат в i18n.js, расчёт риска в risk.js.
(function () {
  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const I18n = window.TynysI18n;
  const t = (k, ...a) => I18n.t(k, ...a);
  const view = $('#view');
  const bar = $('#progress i');

  const BOOL_KEYS = ['cough', 'phlegm', 'wheeze', 'dyspnea', 'asthma', 'stove', 'bronchitis'];
  const NUM_KEYS = ['age', 'heightCm', 'weightKg', 'startAge', 'cigsPerDay', 'quitAge'];
  const MAX_UPLOAD_BYTES = 6 * 1024 * 1024;
  const MAX_REC_SECONDS = 20;
  const ANALYZE_TIMEOUT_MS = 30000;

  const freshAnswers = () => ({ sex: '', smoking: '', cough: null, phlegm: null, wheeze: null, dyspnea: null, asthma: null, dust: '', stove: null, bronchitis: null });
  const state = {
    step: 'intro',
    model: null,
    answers: freshAnswers(),
    cough: null, // результат анализа записи (с подписью сервера)
    coughError: null, // код ошибки записи или анализа
    result: null,
    saved: null,
    participantCode: '',
    agreed: false,
    demo: false, // анкета заполнена тестовыми ответами вымышленного человека
    testRecording: false, // результат записи получен из синтезированного звука, а не от человека
    serverDemo: false, // сервер в демо-режиме: ничего не сохраняет (/api/health -> demo)
  };
  // Вымышленный человек для демонстрации (не данные реального участника).
  const DEMO_ANSWERS = { age: '58', sex: 'm', heightCm: '175', weightKg: '82', smoking: 'former', startAge: '18', cigsPerDay: '20', quitAge: '50',
    cough: true, phlegm: false, wheeze: false, dyspnea: true, asthma: false, dust: '15', stove: false, bronchitis: false };
  const isTest = () => state.demo || state.testRecording;

  // ---------- язык ----------
  const store = {
    get(k) { try { return window.localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { window.localStorage.setItem(k, v); } catch (e) { /* приватный режим */ } },
  };
  function setLang(lang) {
    I18n.lang = lang === 'kk' ? 'kk' : 'ru';
    document.documentElement.lang = I18n.lang;
    document.title = t('htmlTitle');
    $('#foot').textContent = t('footer');
    const b = $('#lang');
    b.textContent = t('langSwitch');
    b.setAttribute('aria-label', t('langSwitchLabel'));
    b.setAttribute('lang', I18n.lang === 'kk' ? 'ru' : 'kk');
  }
  const initialLang = () => {
    const saved = store.get('tynys-lang');
    if (saved === 'ru' || saved === 'kk') return saved;
    return /^kk\b/i.test(navigator.language || '') ? 'kk' : 'ru';
  };

  const STEPS = ['intro', 'about', 'smoking', 'breath', 'other', 'cough', 'result'];
  const setProgress = () => {
    const i = Math.max(0, STEPS.indexOf(state.step));
    bar.style.width = `${(i / (STEPS.length - 1)) * 100}%`;
  };

  // ---------- вспомогательные элементы формы ----------
  function radios(name, options, current, labelHtml, hint) {
    const id = `q-${name}`;
    return `<div class="q" role="radiogroup" aria-labelledby="${id}" data-q="${name}"><div class="qtext" id="${id}">${labelHtml}</div>${hint ? `<div class="muted small">${hint}</div>` : ''}
      <div class="choices${options.length === 2 ? ' two' : ''}">${options
        .map(([v, l]) => `<label class="choice ${current === v ? 'sel' : ''}"><input type="radio" name="${name}" value="${esc(v)}" ${current === v ? 'checked' : ''}> <span>${l}</span></label>`)
        .join('')}</div></div>`;
  }
  function yesNo(name, text, hint) {
    const v = state.answers[name];
    return radios(name, [['1', t('yes')], ['0', t('no')]], v === true ? '1' : v === false ? '0' : null, text, hint);
  }
  function numField(name, label, hint, attrs = '') {
    const v = state.answers[name] ?? '';
    const hid = hint ? `h-${name}` : '';
    return `<label class="field">${label}${hint ? `<span class="hint" id="${hid}">${hint}</span>` : ''}
      <input type="number" inputmode="numeric" name="${name}" value="${esc(v)}" ${hid ? `aria-describedby="${hid}"` : ''} ${attrs}></label>`;
  }
  function wire(root) {
    root.querySelectorAll('.choice input[type=radio]').forEach((r) =>
      r.addEventListener('change', () => {
        const name = r.name;
        state.answers[name] = BOOL_KEYS.includes(name) ? r.value === '1' : r.value;
        const q = r.closest('.q');
        if (q) q.removeAttribute('aria-invalid');
        root.querySelectorAll(`input[name="${name}"]`).forEach((x) => x.closest('.choice').classList.toggle('sel', x.checked));
        if (name === 'smoking') render(true);
      })
    );
    root.querySelectorAll('input[type=number]').forEach((i) =>
      i.addEventListener('input', () => {
        state.answers[i.name] = i.value;
        i.removeAttribute('aria-invalid');
      })
    );
  }
  const num = (k) => Number(state.answers[k]);
  const nav = (back, nextLabel, nextId = 'next') =>
    `<div class="row nav">${back ? `<button type="button" id="back">${t('back')}</button>` : ''}<button type="button" class="primary" id="${nextId}">${nextLabel || t('next')}</button></div>`;
  const errBox = (id = 'err') => `<div class="err" id="${id}" role="alert" aria-live="assertive"></div>`;

  // ---------- экраны ----------
  const screens = {
    intro() {
      return `<div class="stack">
        <h1 tabindex="-1">${t('introTitle')}</h1>
        <p class="muted">${t('introLead')}</p>
        <div class="card stack">
          <h2 class="h3">${t('howTitle')}</h2>
          <ul class="plain"><li>${t('how1')}</li><li>${t('how2')}</li><li>${t('how3')}</li></ul>
          <p class="muted small">${t('howAges')}</p>
        </div>
        <div class="notice">${t('notDiagnosis')}</div>
        <div class="card stack">
          <h2 class="h3">${t('privacyTitle')}</h2>
          <ul class="plain small"><li>${t('privacy1')}</li><li>${t('privacy2')}</li><li>${t('privacy3')}</li></ul>
        </div>
        <label class="checkline"><input type="checkbox" id="agree" ${state.agreed ? 'checked' : ''}> <span>${t('agree')}</span></label>
        <button type="button" class="primary block" id="start" ${state.agreed ? '' : 'disabled'}>${t('start')}</button>
        <div class="card stack demo-card">
          <button type="button" class="block" id="demo">${t('demoStart')}</button>
          <p class="muted small">${t('demoStartHint')}</p>
        </div>
      </div>`;
    },
    about() {
      const a = state.answers;
      return `<div class="stack"><h1 class="h2" tabindex="-1">${t('aboutTitle')}</h1>
        ${numField('age', t('age'), t('ageHint'), 'min="18" max="100" step="1"')}
        ${radios('sex', [['m', t('male')], ['f', t('female')]], a.sex, t('sex'))}
        <div class="row">${numField('heightCm', t('height'), '', 'min="120" max="220"')}${numField('weightKg', t('weight'), '', 'min="30" max="250"')}</div>
        ${errBox()}${nav(true)}</div>`;
    },
    smoking() {
      const sm = state.answers.smoking;
      return `<div class="stack"><h1 class="h2" tabindex="-1">${t('smokingTitle')}</h1>
        ${radios('smoking', [['current', t('smokeCurrent')], ['former', t('smokeFormer')], ['never', t('smokeNever')]], sm, t('smokeQ'))}
        ${
          sm === 'current' || sm === 'former'
            ? `${numField('startAge', t('startAge'), '', 'min="8" max="100"')}
               ${numField('cigsPerDay', t('cigs'), t('cigsHint'), 'min="1" max="80"')}
               ${sm === 'former' ? numField('quitAge', t('quitAge'), '', 'min="8" max="100"') : ''}`
            : ''
        }
        ${errBox()}${nav(true)}</div>`;
    },
    breath() {
      return `<div class="stack"><h1 class="h2" tabindex="-1">${t('breathTitle')}</h1>
        ${yesNo('cough', t('qCough'))}
        ${yesNo('phlegm', t('qPhlegm'))}
        ${yesNo('wheeze', t('qWheeze'))}
        ${yesNo('dyspnea', t('qDyspnea'))}
        ${yesNo('asthma', t('qAsthma'))}
        ${errBox()}${nav(true)}</div>`;
    },
    other() {
      const a = state.answers;
      return `<div class="stack"><h1 class="h2" tabindex="-1">${t('otherTitle')}</h1>
        <div class="notice">${t('otherNotice')}</div>
        ${radios('dust', [['0', t('dust0')], ['5', t('dust5')], ['15', t('dust15')], ['30', t('dust30')]], a.dust, t('qDust'))}
        ${yesNo('stove', t('qStove'))}
        ${yesNo('bronchitis', t('qBronchitis'))}
        ${errBox()}${nav(true, t('toCough'))}</div>`;
    },
    cough() {
      const offline = navigator.onLine === false;
      return `<div class="stack"><h1 class="h2" tabindex="-1">${t('coughTitle')}</h1>
        <p class="muted">${t('coughLead')}</p>
        <div class="notice info small">${t('coughPrivacy')}</div>
        ${offline ? `<div class="notice">${t('offline')}</div>` : ''}
        <div class="card recorder" id="rec">
          <button type="button" class="mic" id="mic" aria-label="${t('micStart')}" aria-pressed="false" ${offline ? 'disabled' : ''}><svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v4"/></svg></button>
          <div id="recstate" class="recstate" role="status" aria-live="polite">${t('recIdle')}</div>
          <div class="timer" id="timer" aria-hidden="true">0:00</div>
          <div class="meter" aria-hidden="true"><i id="level"></i></div>
          <canvas class="wave" id="wave" role="img" aria-label="${t('waveLabel')}"></canvas>
          <div class="legend small" id="legend" hidden><span><i class="sw cough"></i>${t('legendCough')}</span><span><i class="sw other"></i>${t('legendOther')}</span></div>
          <p class="sr-only" id="wavedesc"></p>
        </div>
        <div class="demo-rec"><button type="button" class="block" id="democough" ${offline ? 'disabled' : ''}>${t('demoCough')}</button><p class="muted small">${t('demoCoughHint')}</p></div>
        <div id="coughout" aria-live="polite"></div>
        ${errBox()}
        <div class="row nav"><button type="button" id="back">${t('back')}</button><button type="button" class="primary" id="next">${state.cough && state.cough.ok ? t('showResult') : t('skip')}</button></div>
        <details><summary>${t('trouble')}</summary><p class="muted small" style="margin-top:8px">${t('troubleText')}</p>
        <p style="margin-top:10px"><label class="btn" id="filelabel">${t('uploadFile')}<input type="file" id="file" accept="audio/*,.wav,.ogg,.webm,.m4a,.mp3,.flac" hidden></label></p></details>
      </div>`;
    },
    result() {
      const r = state.result;
      const c = state.cough;
      const coughBlock = c && c.ok
        ? `<div class="notice ok">${t('coughResultOk', c.n_coughs)}${state.testRecording ? ` ${t('testRecMark')}` : ''}</div>`
        : `<div class="notice">${t('coughSkipped')}</div>`;
      const emergency = `<div class="notice bad">${t('emergency')}</div>`;
      if (!r.applicable) {
        const age = Math.round(num('age'));
        return `<div class="stack">
          <div class="zone na"><h1 tabindex="-1">${t('naTitle')}</h1><p>${esc(t('naText', age))}</p></div>
          <div class="card stack"><h2 class="h3">${t('whatToDo')}</h2><p>${t('naAdvice')}</p>${emergency}</div>
          ${coughBlock}
          <div class="card stack" id="savebox">${saveBox()}</div>
          <button type="button" class="block" id="again">${t('again')}</button>
        </div>`;
      }
      const m = state.model;
      const pct = Math.round(r.probability * 100);
      const Z = { low: 'Low', medium: 'Medium', high: 'High' }[r.zone];
      const th = m.thresholds;
      const pos = Math.min(0.97, Math.max(0.03, r.zone === 'low' ? (r.probability / th.low_max) * 0.33 : r.zone === 'medium' ? 0.33 + ((r.probability - th.low_max) / (th.high_min - th.low_max)) * 0.33 : 0.66 + Math.min(1, ((r.probability - th.high_min) / (1 - th.high_min)) * 3) * 0.31));
      const factors = r.contributions
        .filter((x) => Math.abs(x.contribution) > 0.15 && !['male', 'bmi'].includes(x.name))
        // повторы: «не курит сейчас» и «стаж 0» говорят одно и то же; «курил раньше» с нулём не показываем
        .filter((x) => !(x.name === 'smoke_current' && x.value < 0.5) && !(x.name === 'smoke_former' && x.value < 0.5))
        .sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution))
        .slice(0, 5);
      const bmiWarn = r.warnings && r.warnings.includes('bmi_clamped') ? `<div class="notice">${t('bmiWarn')}</div>` : '';
      return `<div class="stack">
        <div class="zone ${r.zone}"><h1 tabindex="-1">${t('zone' + Z)}</h1><p>${t('zone' + Z + 'Text')}</p></div>
        ${bmiWarn}
        <div class="card"><div class="gauge" role="img" aria-label="${esc(t('gaugeLabel', t('gauge' + Z)))}"><b style="left:${(pos * 100).toFixed(1)}%"></b></div><div class="gauge-labels" aria-hidden="true"><span>${t('gaugeLow')}</span><span>${t('gaugeMedium')}</span><span>${t('gaugeHigh')}</span></div></div>
        <div class="card stack"><h2 class="h3">${t('whatToDo')}</h2><p>${t('zone' + Z + 'Advice')}</p>${emergency}</div>
        ${factors.length ? `<div class="card"><h2 class="h3">${t('factorsTitle')}</h2>${factors.map((f) => `<div class="factor"><span>${esc(factorText(f))}</span><span class="tag ${f.contribution > 0 ? 'up' : 'down'}">${f.contribution > 0 ? t('up') : t('down')}</span></div>`).join('')}</div>` : ''}
        ${coughBlock}
        <details><summary>${t('howTrust')}</summary>
          <div class="stack small" style="margin-top:10px">
            <p>${t('trust1', esc(m.trained_on.years), m.trained_on.n, pct)}</p>
            <p>${t('trust2', m.metrics.test_auc.toFixed(2).replace('.', ','))}</p>
            <p>${t('trust3')}</p>
          </div></details>
        <div class="card stack" id="savebox">${saveBox()}</div>
        <button type="button" class="block" id="again">${t('again')}</button>
      </div>`;
    },
  };

  function saveBox() {
    if (state.saved === 'not-stored') return `<div class="notice ok" role="status">${t('savedDemo')}</div>`;
    if (state.saved) return `<div class="notice ok" role="status">${t('saved', esc(state.saved))}</div>`;
    if (isTest()) return `<h2 class="h3">${t('saveTitle')}</h2><div class="notice demo">${t('demoNoSave')}</div>`;
    return `<h2 class="h3">${t('saveTitle')}</h2>
      <p class="muted small">${t('saveText')}</p>
      ${state.serverDemo ? `<div class="notice demo small">${t('serverDemoNote')}</div>` : ''}
      <label class="checkline"><input type="checkbox" id="consent"> <span>${t('saveConsent')}</span></label>
      <label class="field">${t('pcode')}<span class="hint">${t('pcodeHint')}</span><input type="text" id="pcode" maxlength="24" autocomplete="off" autocapitalize="off" spellcheck="false" pattern="[A-Za-z0-9_\\-]*" value="${esc(state.participantCode)}"></label>
      ${errBox('saveerr')}
      <button type="button" class="primary" id="save" disabled>${t('save')}</button>`;
  }

  function factorText(f) {
    const v = f.value;
    const yes = v >= 0.5;
    const pair = (k) => t(k)[yes ? 0 : 1];
    switch (f.name) {
      case 'age': return t('fAge', Math.round(v));
      case 'smoke_current': return yes ? t('fSmokeNow') : t('fSmokeNotNow');
      case 'smoke_former': return t('fSmokeFormer');
      case 'pack_years': return v < 0.5 ? t('fNeverSmoked') : t('fPackYears', Math.round(v));
      case 'cough': return pair('fCough');
      case 'phlegm': return pair('fPhlegm');
      case 'wheeze': return pair('fWheeze');
      case 'dyspnea': return pair('fDyspnea');
      case 'asthma': return pair('fAsthma');
      default: return f.label || f.name;
    }
  }

  // ---------- проверки ----------
  // Возвращает [текст ошибки, имя поля] или null.
  function validate(step) {
    const a = state.answers;
    if (step === 'about') {
      const age = num('age'), h = num('heightCm'), w = num('weightKg');
      if (!(Number.isInteger(age) && age >= 18 && age <= 100)) return [t('errAge'), 'age'];
      if (!a.sex) return [t('errSex'), 'sex'];
      if (!(h >= 120 && h <= 220)) return [t('errHeight'), 'heightCm'];
      if (!(w >= 30 && w <= 250)) return [t('errWeight'), 'weightKg'];
    }
    if (step === 'smoking') {
      if (!a.smoking) return [t('errChoose'), 'smoking'];
      if (a.smoking !== 'never') {
        const age = num('age'), st = num('startAge'), c = num('cigsPerDay');
        if (!(st >= 8 && st <= age)) return [t('errStartAge'), 'startAge'];
        if (!(c >= 1 && c <= 80)) return [t('errCigs'), 'cigsPerDay'];
        if (a.smoking === 'former') {
          const q = num('quitAge');
          if (!(q >= st && q <= age)) return [t('errQuit'), 'quitAge'];
        }
      }
    }
    if (step === 'breath') {
      for (const k of ['cough', 'phlegm', 'wheeze', 'dyspnea', 'asthma']) if (a[k] === null) return [t('errAll'), k];
    }
    if (step === 'other') {
      if (!a.dust) return [t('errDust'), 'dust'];
      for (const k of ['stove', 'bronchitis']) if (a[k] === null) return [t('errAll'), k];
    }
    return null;
  }
  // Показывает ошибку, подсвечивает поле и переводит на него фокус (удобно на телефоне и для скринридера).
  function showFieldError(msg, field) {
    $('#err').textContent = msg;
    const input = view.querySelector(`input[type=number][name="${field}"]`);
    const group = view.querySelector(`.q[data-q="${field}"]`);
    const el = input || group;
    if (!el) return;
    el.setAttribute('aria-invalid', 'true');
    if (input) input.setAttribute('aria-describedby', [input.getAttribute('aria-describedby'), 'err'].filter(Boolean).join(' '));
    const focusEl = input || group.querySelector('input');
    el.scrollIntoView({ block: 'center' });
    if (focusEl) focusEl.focus({ preventScroll: true });
  }

  // Синтезированная «запись»: тихий шум и 4 коротких всплеска, похожих на кашель. Не голос человека.
  function synthCough() {
    const sr = 16000, n = sr * 8, x = new Float32Array(n);
    let seed = 12345;
    const rnd = () => { seed = (seed * 1103515245 + 12345) & 0x7fffffff; return seed / 0x7fffffff; };
    const gauss = () => Math.sqrt(-2 * Math.log(rnd() + 1e-12)) * Math.cos(2 * Math.PI * rnd());
    for (let i = 0; i < n; i++) x[i] = gauss() * 0.003;
    for (const t0 of [1.0, 2.5, 4.0, 5.5]) {
      const a = Math.floor(t0 * sr), len = Math.floor(0.3 * sr);
      for (let i = 0; i < len; i++) x[a + i] += gauss() * 0.3 * Math.exp(-6 * i / len);
    }
    return x;
  }

  // ---------- запись звука ----------
  // seq растёт при каждой новой записи или уходе с экрана: устаревшие ответы сервера игнорируются.
  const rec = { ctx: null, stream: null, proc: null, src: null, chunks: [], rate: 44100, t0: 0, timer: null, active: false, busy: false, seq: 0, samples: null };

  function setRecUi() {
    const mic = $('#mic');
    if (!mic) return;
    mic.classList.toggle('rec', rec.active);
    mic.setAttribute('aria-pressed', rec.active ? 'true' : 'false');
    mic.setAttribute('aria-label', rec.active ? t('micStop') : t('micStart'));
    mic.disabled = rec.busy || navigator.onLine === false;
    const next = $('#next');
    if (next) {
      next.disabled = rec.busy || rec.active;
      next.textContent = state.cough && state.cough.ok ? t('showResult') : t('skip');
    }
    const file = $('#file');
    if (file) file.disabled = rec.busy || rec.active;
    const dc = $('#democough');
    if (dc) dc.disabled = rec.busy || rec.active || navigator.onLine === false;
    const rs = $('#rec');
    if (rs) rs.setAttribute('aria-busy', rec.busy ? 'true' : 'false');
  }
  function showRecError(code) {
    state.coughError = code;
    const e = $('#err');
    if (e) e.textContent = code ? t('e_' + code) : '';
  }
  function micErrorCode(e) {
    switch (e && e.name) {
      case 'NotAllowedError': case 'SecurityError': case 'PermissionDeniedError': return 'mic_denied';
      case 'NotFoundError': case 'OverconstrainedError': case 'DevicesNotFoundError': return 'mic_none';
      case 'NotReadableError': case 'TrackStartError': case 'AbortError': return 'mic_busy';
      default: return 'mic_error';
    }
  }

  async function startRec() {
    if (rec.active || rec.busy) return;
    showRecError(null);
    if (!window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      showRecError('mic_insecure');
      return;
    }
    const AC = window.AudioContext || window.webkitAudioContext;
    // AudioContext создаём сразу в обработчике нажатия: иначе iOS Safari оставляет его «спящим»
    const ctx = new AC();
    const mySeq = ++rec.seq;
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
    } catch (e) {
      ctx.close().catch(() => {});
      if (mySeq === rec.seq) showRecError(micErrorCode(e));
      return;
    }
    if (mySeq !== rec.seq || state.step !== 'cough') { // пользователь ушёл с экрана, пока браузер спрашивал разрешение
      stream.getTracks().forEach((x) => x.stop());
      ctx.close().catch(() => {});
      return;
    }
    try { await ctx.resume(); } catch (e) { /* ничего */ }
    rec.ctx = ctx;
    rec.stream = stream;
    rec.rate = ctx.sampleRate;
    rec.src = ctx.createMediaStreamSource(stream);
    rec.proc = ctx.createScriptProcessor(4096, 1, 1);
    rec.chunks = [];
    rec.samples = null;
    $('#legend').hidden = true;
    $('#wavedesc').textContent = '';
    $('#coughout').innerHTML = '';
    const canvas = $('#wave');
    sizeCanvas(canvas);
    rec.proc.onaudioprocess = (ev) => {
      if (!rec.active) return;
      const data = new Float32Array(ev.inputBuffer.getChannelData(0));
      rec.chunks.push(data);
      let peak = 0;
      for (let i = 0; i < data.length; i++) peak = Math.max(peak, Math.abs(data[i]));
      const lvl = $('#level');
      if (lvl) lvl.style.width = Math.min(100, peak * 140) + '%';
      if ($('#wave')) drawLive(canvas);
    };
    stream.getAudioTracks().forEach((tr) => tr.addEventListener('ended', () => { if (rec.active) { stopRec(true); showRecError('mic_lost'); } }));
    rec.src.connect(rec.proc);
    rec.proc.connect(ctx.destination);
    rec.t0 = Date.now();
    rec.active = true;
    $('#recstate').textContent = t('recOn');
    setRecUi();
    rec.timer = setInterval(() => {
      const s = Math.floor((Date.now() - rec.t0) / 1000);
      const tm = $('#timer');
      if (tm) tm.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
      if (s >= MAX_REC_SECONDS) stopRec();
    }, 250);
  }

  // Останавливает запись. discard=true: выбросить звук без анализа (уход с экрана, сбой микрофона).
  async function stopRec(discard) {
    if (!rec.active) return;
    rec.active = false;
    clearInterval(rec.timer);
    try { rec.proc.disconnect(); rec.src.disconnect(); } catch (e) { /* уже отключено */ }
    rec.stream.getTracks().forEach((x) => x.stop());
    rec.ctx.close().catch(() => {});
    const lvl = $('#level');
    if (lvl) lvl.style.width = '0';
    const chunks = rec.chunks;
    rec.chunks = [];
    if (discard) { rec.seq++; setRecUi(); if ($('#recstate')) $('#recstate').textContent = t('recIdle'); return; }
    const total = chunks.reduce((n, c) => n + c.length, 0);
    const all = new Float32Array(total);
    let o = 0;
    for (const c of chunks) { all.set(c, o); o += c.length; }
    if (total / rec.rate < 1.0) { // слишком короткая запись: не отправляем
      state.cough = null;
      $('#recstate').textContent = t('recFailed');
      showRecError('too_short');
      setRecUi();
      return;
    }
    const s16 = downsample(all, rec.rate, 16000);
    rec.samples = s16; // только в памяти, для графика; очищается при новой записи и «Пройти заново»
    state.testRecording = false;
    await analyze(encodeWav(s16, 16000), 'audio/wav', t('recBusy'));
  }
  function cancelRec() {
    if (rec.active) stopRec(true);
    rec.seq++;
    rec.busy = false;
  }

  function sizeCanvas(canvas) {
    const dpr = Math.min(3, window.devicePixelRatio || 1);
    const w = Math.max(200, canvas.clientWidth || 300);
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(70 * dpr);
  }
  const cssVar = (n, fb) => (getComputedStyle(document.documentElement).getPropertyValue(n) || '').trim() || fb;
  function drawLive(canvas) {
    const g = canvas.getContext('2d');
    const all = rec.chunks.slice(-12);
    const total = all.reduce((n, c) => n + c.length, 0);
    g.clearRect(0, 0, canvas.width, canvas.height);
    if (!total) return;
    g.strokeStyle = cssVar('--brand', '#0f6b6b');
    g.lineWidth = Math.max(1, canvas.width / 400);
    g.beginPath();
    const step = Math.max(1, Math.floor(total / canvas.width));
    let k = 0, x = 0;
    for (const c of all) for (let i = 0; i < c.length; i += step) {
      const y = canvas.height / 2 + c[i] * canvas.height * 0.9;
      if (k++ === 0) g.moveTo(0, y);
      else g.lineTo((x += canvas.width / (total / step)), y);
    }
    g.stroke();
  }
  // Итоговый график: огибающая всей записи и найденные события (кашель цветом бренда, остальное серым).
  function drawResult(canvas, samples, res) {
    sizeCanvas(canvas);
    const g = canvas.getContext('2d');
    const W = canvas.width, H = canvas.height;
    const dur = res.duration_s || (samples ? samples.length / 16000 : 1);
    g.clearRect(0, 0, W, H);
    for (const e of res.events || []) {
      g.fillStyle = e.cough ? cssVar('--brand-soft', '#e1f2f1') : cssVar('--line', '#dbe5e5');
      const x0 = (e.t0 / dur) * W, x1 = (e.t1 / dur) * W;
      g.fillRect(x0, 0, Math.max(2, x1 - x0), H);
    }
    if (samples && samples.length) {
      const per = Math.max(1, Math.floor(samples.length / W));
      let mx = 1e-6;
      for (let i = 0; i < samples.length; i++) mx = Math.max(mx, Math.abs(samples[i]));
      g.fillStyle = cssVar('--muted', '#5a6f71');
      for (let px = 0; px < W; px++) {
        let lo = 0, hi = 0;
        const a = px * per, b = Math.min(samples.length, a + per);
        for (let i = a; i < b; i++) { const v = samples[i]; if (v < lo) lo = v; if (v > hi) hi = v; }
        const y0 = H / 2 - (hi / mx) * H * 0.45, y1 = H / 2 - (lo / mx) * H * 0.45;
        g.fillRect(px, y0, 1, Math.max(1, y1 - y0));
      }
    }
    g.fillStyle = cssVar('--brand', '#0f6b6b');
    for (const e of res.events || []) {
      if (!e.cough) continue;
      const x0 = (e.t0 / dur) * W, x1 = (e.t1 / dur) * W;
      g.fillRect(x0, H - Math.max(3, H * 0.08), Math.max(2, x1 - x0), Math.max(3, H * 0.08));
    }
    const comma = I18n.lang === 'ru' || I18n.lang === 'kk';
    const list = (res.events || []).filter((e) => e.cough).map((e) => (comma ? e.t0.toFixed(1).replace('.', ',') : e.t0.toFixed(1))).join('; ');
    $('#legend').hidden = !(res.events && res.events.length);
    $('#wavedesc').textContent = t('waveDesc', list);
  }

  function downsample(buf, from, to) {
    if (from === to) return buf;
    const ratio = from / to;
    const n = Math.floor(buf.length / ratio);
    const out = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const p = i * ratio, i0 = Math.floor(p), i1 = Math.min(buf.length - 1, i0 + 1), f = p - i0;
      out[i] = buf[i0] * (1 - f) + buf[i1] * f;
    }
    return out;
  }
  function encodeWav(samples, rate) {
    const buf = new ArrayBuffer(44 + samples.length * 2);
    const v = new DataView(buf);
    const w = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
    w(0, 'RIFF'); v.setUint32(4, 36 + samples.length * 2, true); w(8, 'WAVE'); w(12, 'fmt ');
    v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
    v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
    w(36, 'data'); v.setUint32(40, samples.length * 2, true);
    let o = 44;
    for (let i = 0; i < samples.length; i++, o += 2) v.setInt16(o, Math.max(-1, Math.min(1, samples[i])) * 0x7fff, true);
    return buf;
  }

  async function postJson(url, opts, timeoutMs) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    let r;
    try {
      r = await fetch(url, { ...opts, signal: ctrl.signal });
    } catch (e) {
      throw { code: e && e.name === 'AbortError' ? 'timeout' : 'network' };
    } finally {
      clearTimeout(timer);
    }
    let j = null;
    try { j = await r.json(); } catch (e) { /* не JSON (например, страница ошибки прокси) */ }
    if (!r.ok) {
      const d = j && j.detail;
      const code = (d && d.code) || ({ 413: 'too_large', 429: 'rate_limited', 503: 'busy', 400: 'bad_audio' })[r.status] || 'server_error';
      throw { code };
    }
    if (!j) throw { code: 'server_error' };
    return j;
  }

  function coughFoundHtml() {
    const q = state.cough.quality === 'noisy' ? t('qualityNoisy') : t('qualityGood');
    return `<div class="notice ok">${t('coughFound', state.cough.n_coughs, state.cough.duration_s, q)}${state.testRecording ? ` ${t('testRecMark')}` : ''}</div>`;
  }

  async function analyze(body, type, busyText) {
    const mySeq = ++rec.seq;
    rec.busy = true;
    showRecError(null);
    $('#recstate').textContent = busyText;
    setRecUi();
    let res = null, code = null;
    try {
      res = await postJson('/api/cough/analyze', { method: 'POST', headers: { 'content-type': type }, body }, ANALYZE_TIMEOUT_MS);
      if (!res.ok) code = res.quality; // too_short, too_quiet, no_events, no_cough
    } catch (e) {
      code = (e && e.code) || 'server_error';
    }
    if (mySeq !== rec.seq || state.step !== 'cough') return; // ответ устарел: пользователь ушёл или начал новую запись
    rec.busy = false;
    state.cough = res && res.ok ? res : null;
    if (!state.cough) state.testRecording = false;
    $('#recstate').textContent = state.cough ? t('recDone') : t('recFailed');
    showRecError(code);
    if (state.cough) {
      $('#coughout').innerHTML = coughFoundHtml();
    } else {
      $('#coughout').innerHTML = '';
    }
    if (res) drawResult($('#wave'), rec.samples, res);
    setRecUi();
  }

  // ---------- переходы ----------
  function go(step) {
    if (state.step === 'cough' && step !== 'cough') cancelRec();
    state.step = step;
    render();
    window.scrollTo(0, 0);
    const h = view.querySelector('h1');
    if (h) h.focus({ preventScroll: true });
  }
  function render(keepScroll) {
    const y = window.scrollY;
    const banner = state.demo && state.step !== 'intro' ? `<div class="notice demo demo-top" role="note">${t('demoBanner')}</div>` : '';
    view.innerHTML = banner + screens[state.step]();
    setProgress();
    wire(view);
    bind();
    if (keepScroll) window.scrollTo(0, y);
  }
  function bind() {
    const s = state.step;
    const back = $('#back');
    if (back) back.onclick = () => go(STEPS[STEPS.indexOf(s) - 1]);
    const next = $('#next');
    if (next) next.onclick = () => {
      if (s !== 'cough') {
        const e = validate(s);
        if (e) {
          showFieldError(e[0], e[1]);
          return;
        }
      }
      if (s === 'cough') {
        if (rec.active || rec.busy) return;
        state.result = TynysRisk.assess(state.model, state.answers);
      }
      go(STEPS[STEPS.indexOf(s) + 1]);
    };
    if (s === 'intro') {
      const agree = $('#agree'), start = $('#start');
      agree.onchange = () => { state.agreed = agree.checked; start.disabled = !agree.checked; };
      start.onclick = () => go('about');
      $('#demo').onclick = () => {
        state.demo = true;
        state.answers = { ...freshAnswers(), ...DEMO_ANSWERS };
        go('about');
      };
    }
    if (s === 'cough') {
      $('#mic').onclick = () => (rec.active ? stopRec() : startRec());
      $('#file').onchange = async (e) => {
        const f = e.target.files[0];
        e.target.value = '';
        if (!f || rec.active || rec.busy) return;
        if (f.size > MAX_UPLOAD_BYTES) { showRecError('too_large'); return; }
        rec.samples = null;
        state.testRecording = false;
        await analyze(await f.arrayBuffer(), f.type || 'application/octet-stream', t('recFile'));
      };
      $('#democough').onclick = async () => {
        if (rec.active || rec.busy) return;
        const x = synthCough();
        rec.samples = x;
        state.testRecording = true;
        await analyze(encodeWav(x, 16000), 'audio/wav', t('recDemo'));
      };
      if (state.cough) {
        $('#coughout').innerHTML = coughFoundHtml();
        $('#recstate').textContent = t('recDone');
        drawResult($('#wave'), rec.samples, state.cough);
      } else if (state.coughError) {
        showRecError(state.coughError);
      }
      setRecUi();
    }
    if (s === 'result') {
      $('#again').onclick = () => {
        state.cough = null; state.coughError = null; state.result = null; state.saved = null;
        state.answers = freshAnswers(); state.participantCode = ''; state.agreed = false;
        state.demo = false; state.testRecording = false;
        rec.samples = null;
        go('intro');
      };
      const consent = $('#consent'), save = $('#save');
      if (consent) {
        consent.onchange = () => (save.disabled = !consent.checked);
        $('#pcode').oninput = (e) => (state.participantCode = e.target.value);
        save.onclick = submit;
      }
    }
  }

  // Ответы для сервера: числа как числа, пустые поля не отправляем.
  function cleanAnswers() {
    const out = {};
    for (const [k, v] of Object.entries(state.answers)) {
      if (v === '' || v === null || v === undefined) continue;
      out[k] = NUM_KEYS.includes(k) ? Number(v) : v;
    }
    if (out.smoking === 'never') { delete out.startAge; delete out.cigsPerDay; delete out.quitAge; }
    if (out.smoking === 'current') delete out.quitAge;
    return out;
  }
  async function submit() {
    const errEl = $('#saveerr'), btn = $('#save');
    errEl.textContent = '';
    const code = state.participantCode.trim();
    if (code && (!/^[A-Za-z0-9_-]{1,24}$/.test(code) || /^[0-9_-]{10,}$/.test(code))) { errEl.textContent = t('saveFailed', t('s_bad_code')); return; }
    btn.disabled = true;
    btn.textContent = t('saving');
    try {
      const c = state.cough && state.cough.ok && state.cough.token ? state.cough : null;
      const body = {
        consent: true,
        participant_code: code || null,
        answers: cleanAnswers(),
        cough: c ? c.saved_summary : null,
        cough_token: c ? c.token : null,
        test: isTest(),
      };
      const j = await postJson('/api/submit', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) }, 20000);
      state.saved = j.stored === false ? 'not-stored' : j.id;
      $('#savebox').innerHTML = saveBox();
    } catch (e) {
      const k = 's_' + ((e && e.code) || 'server_error');
      errEl.textContent = t('saveFailed', I18n.dict.ru[k] ? t(k) : t('s_server_error'));
      btn.disabled = false;
      btn.textContent = t('save');
    }
  }

  async function init() {
    setLang(initialLang());
    $('#lang').onclick = () => {
      if (rec.active) stopRec(true);
      setLang(I18n.lang === 'ru' ? 'kk' : 'ru');
      store.set('tynys-lang', I18n.lang);
      render(true);
    };
    window.addEventListener('online', () => state.step === 'cough' && !rec.active && !rec.busy && render(true));
    window.addEventListener('offline', () => state.step === 'cough' && !rec.active && !rec.busy && render(true));
    try {
      const r = await fetch('/model.json', { cache: 'no-cache' });
      if (!r.ok) throw new Error(String(r.status));
      state.model = await r.json();
    } catch (e) {
      view.innerHTML = `<div class="notice bad" role="alert">${t('modelLoadError')}</div>`;
      return;
    }
    if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
    fetch('/api/health', { cache: 'no-store' }).then((r) => r.json()).then((h) => {
      state.serverDemo = !!(h && h.demo);
    }).catch(() => {});
    render();
  }
  window.__tynys = { state, go, rec }; // для проверки интерфейса
  init();
})();
