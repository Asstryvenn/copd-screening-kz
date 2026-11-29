// Tynys: анкета, запись кашля, результат. Без фреймворков и сборки.
(function () {
  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const view = $('#view');
  const bar = $('#progress i');

  const state = {
    step: 'intro',
    model: null,
    answers: { sex: '', smoking: '', cough: null, phlegm: null, wheeze: null, dyspnea: null, asthma: null, dust: '', stove: null, bronchitis: null },
    consentUse: false,
    cough: null, // результат анализа записи
    result: null,
    saved: null,
    participantCode: '',
  };

  const STEPS = ['intro', 'about', 'smoking', 'breath', 'other', 'cough', 'result'];
  const setProgress = () => {
    const i = Math.max(0, STEPS.indexOf(state.step));
    bar.style.width = `${(i / (STEPS.length - 1)) * 100}%`;
  };

  // ---------- вспомогательные элементы формы ----------
  function yesNo(name, text, hint) {
    const v = state.answers[name];
    return `<div class="q" data-q="${name}"><div style="font-weight:600">${text}</div>${hint ? `<div class="muted small">${hint}</div>` : ''}
      <div class="choices" role="radiogroup">
        <label class="choice ${v === true ? 'sel' : ''}"><input type="radio" name="${name}" value="1" ${v === true ? 'checked' : ''}> Да</label>
        <label class="choice ${v === false ? 'sel' : ''}"><input type="radio" name="${name}" value="0" ${v === false ? 'checked' : ''}> Нет</label>
      </div></div>`;
  }
  function numField(name, label, hint, attrs = '') {
    const v = state.answers[name] ?? '';
    return `<label class="field">${label}${hint ? `<span class="hint">${hint}</span>` : ''}
      <input type="number" inputmode="numeric" name="${name}" value="${esc(v)}" ${attrs}></label>`;
  }
  function wire(root) {
    root.querySelectorAll('.choice input[type=radio]').forEach((r) =>
      r.addEventListener('change', () => {
        const name = r.name;
        const val = r.value;
        if (['cough', 'phlegm', 'wheeze', 'dyspnea', 'asthma', 'stove', 'bronchitis'].includes(name)) state.answers[name] = val === '1';
        else state.answers[name] = val;
        root.querySelectorAll(`input[name="${name}"]`).forEach((x) => x.closest('.choice').classList.toggle('sel', x.checked));
        if (name === 'smoking') render(true);
      })
    );
    root.querySelectorAll('input[type=number], input[type=text]').forEach((i) =>
      i.addEventListener('input', () => {
        state.answers[i.name] = i.value;
      })
    );
  }
  const num = (k) => Number(state.answers[k]);
  const nav = (back, nextLabel = 'Далее', nextId = 'next') =>
    `<div class="row" style="margin-top:22px">${back ? `<button id="back">Назад</button>` : ''}<button class="primary" id="${nextId}">${nextLabel}</button></div>`;

  // ---------- экраны ----------
  const screens = {
    intro() {
      return `<div class="stack">
        <h1>Проверьте, нужна ли вам спирометрия</h1>
        <p class="muted">ХОБЛ (хроническая болезнь лёгких) часто остаётся незамеченной: человек привыкает к кашлю и одышке. За 3 минуты мы оценим риск по анкете и подскажем, стоит ли проверить лёгкие.</p>
        <div class="card stack">
          <h3>Как это работает</h3>
          <ul class="plain"><li>Ответьте на несколько вопросов (курение, кашель, одышка).</li><li>Покашляйте 3–5 раз перед микрофоном.</li><li>Получите результат: низкий, средний или высокий риск.</li></ul>
        </div>
        <div class="notice">Это <b>не диагноз</b>. Подтвердить болезнь может только врач с помощью спирометрии.</div>
        <label class="checkline"><input type="checkbox" id="agree"> <span>Я понимаю, что это оценка риска, а не диагноз. Мои ответы обрабатываются в этом браузере и никуда не отправляются, пока я сам не разрешу.</span></label>
        <button class="primary block" id="start" disabled>Начать</button>
      </div>`;
    },
    about() {
      const a = state.answers;
      return `<div class="stack"><h2>О вас</h2>
        ${numField('age', 'Возраст, полных лет', 'Модель рассчитана на возраст от 40 до 79 лет', 'min="18" max="100"')}
        <div class="q"><div style="font-weight:600">Пол</div><div class="choices">
          <label class="choice ${a.sex === 'm' ? 'sel' : ''}"><input type="radio" name="sex" value="m" ${a.sex === 'm' ? 'checked' : ''}> Мужской</label>
          <label class="choice ${a.sex === 'f' ? 'sel' : ''}"><input type="radio" name="sex" value="f" ${a.sex === 'f' ? 'checked' : ''}> Женский</label></div></div>
        <div class="row">${numField('heightCm', 'Рост, см', '', 'min="120" max="220"')}${numField('weightKg', 'Вес, кг', '', 'min="30" max="250"')}</div>
        <div class="err" id="err"></div>${nav(true)}</div>`;
    },
    smoking() {
      const a = state.answers;
      const sm = a.smoking;
      return `<div class="stack"><h2>Курение</h2>
        <div class="q"><div style="font-weight:600">Вы курите сигареты?</div><div class="choices">
          <label class="choice ${sm === 'current' ? 'sel' : ''}"><input type="radio" name="smoking" value="current" ${sm === 'current' ? 'checked' : ''}> Да, курю сейчас</label>
          <label class="choice ${sm === 'former' ? 'sel' : ''}"><input type="radio" name="smoking" value="former" ${sm === 'former' ? 'checked' : ''}> Курил(а) раньше, бросил(а)</label>
          <label class="choice ${sm === 'never' ? 'sel' : ''}"><input type="radio" name="smoking" value="never" ${sm === 'never' ? 'checked' : ''}> Никогда не курил(а) (меньше 100 сигарет за жизнь)</label></div></div>
        ${
          sm === 'current' || sm === 'former'
            ? `${numField('startAge', 'С какого возраста вы начали курить регулярно?', '', 'min="8" max="80"')}
               ${numField('cigsPerDay', 'Сколько сигарет в день в среднем?', 'В то время, когда курили больше всего', 'min="1" max="80"')}
               ${sm === 'former' ? numField('quitAge', 'В каком возрасте бросили?', '', 'min="8" max="100"') : ''}`
            : ''
        }
        <div class="err" id="err"></div>${nav(true)}</div>`;
    },
    breath() {
      return `<div class="stack"><h2>Дыхание</h2>
        ${yesNo('cough', 'За последние 12 месяцев у вас был кашель почти каждый день в течение 3 месяцев подряд и дольше?')}
        ${yesNo('phlegm', 'За последние 12 месяцев при кашле почти каждый день выделялась мокрота (слизь) в течение 3 месяцев подряд и дольше?')}
        ${yesNo('wheeze', 'За последние 12 месяцев в груди были свистящие или шумные хрипы?')}
        ${yesNo('dyspnea', 'Бывает ли у вас одышка, когда вы спешите по ровному месту или поднимаетесь по лестнице или пологому склону?')}
        ${yesNo('asthma', 'Говорил ли вам врач, что у вас бронхиальная астма?')}
        <div class="err" id="err"></div>${nav(true)}</div>`;
    },
    other() {
      const a = state.answers;
      return `<div class="stack"><h2>Другие факторы</h2>
        <div class="notice">Эти ответы пока <b>не входят в расчёт</b>: у модели нет таких данных. Мы собираем их для будущего исследования в Казахстане.</div>
        <div class="q"><div style="font-weight:600">Сколько лет вы работали в пыли, дыму или парах (шахта, металлургия, стройка, цех)?</div><div class="choices">
          ${[['0', 'Не работал(а)'], ['5', 'Меньше 5 лет'], ['15', 'От 5 до 15 лет'], ['30', 'Больше 15 лет']]
            .map(([v, l]) => `<label class="choice ${a.dust === v ? 'sel' : ''}"><input type="radio" name="dust" value="${v}" ${a.dust === v ? 'checked' : ''}> ${l}</label>`)
            .join('')}</div></div>
        ${yesNo('stove', 'Дома топите печью на угле или дровах, готовите на открытом огне?')}
        ${yesNo('bronchitis', 'Бывают ли у вас частые бронхиты или простуды с кашлем (несколько раз в год)?')}
        <div class="err" id="err"></div>${nav(true, 'К записи кашля')}</div>`;
    },
    cough() {
      return `<div class="stack"><h2>Запись кашля</h2>
        <p class="muted">Поднесите телефон на расстояние ладони ото рта. Нажмите на микрофон и покашляйте 3–5 раз с короткими паузами. Звук обрабатывается мгновенно и <b>нигде не сохраняется</b>.</p>
        <div class="card recorder" id="rec">
          <button class="mic" id="mic" aria-label="Начать запись"><svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v4"/></svg></button>
          <div id="recstate" style="font-weight:600">Нажмите, чтобы начать</div>
          <div class="timer" id="timer">0:00</div>
          <div class="meter"><i id="level"></i></div>
          <canvas class="wave" id="wave" width="600" height="140"></canvas>
        </div>
        <div id="coughout"></div>
        <div class="err" id="err"></div>
        <div class="row"><button id="back">Назад</button><button class="primary" id="next">${state.cough ? 'Показать результат' : 'Пропустить запись'}</button></div>
        <details><summary>Не получается записать?</summary><p class="muted small" style="margin-top:8px">Разрешите доступ к микрофону в браузере. Если звука нет, можно продолжить без записи: результат считается по анкете.</p>
        <p style="margin-top:10px"><label class="btn" style="min-height:44px;cursor:pointer">Загрузить аудиофайл<input type="file" id="file" accept="audio/*" hidden></label></p></details>
      </div>`;
    },
    result() {
      const r = state.result;
      const m = state.model;
      const pct = Math.round(r.probability * 100);
      const meta = {
        low: ['Низкий риск', 'По вашим ответам вероятность ограничения воздушного потока ниже, чем у большинства людей из групп риска.', 'Это не исключает болезнь. Если кашель, одышка или хрипы сохраняются или усиливаются, обратитесь к врачу.'],
        medium: ['Средний риск', 'Есть признаки, при которых стоит рассмотреть спирометрию.', 'Запишитесь к терапевту или пульмонологу и расскажите о кашле и курении. Спирометрия занимает меньше 10 минут и безболезненна.'],
        high: ['Высокий риск', 'По вашим ответам вероятность ХОБЛ заметно выше, чем у большинства людей из групп риска.', 'Рекомендуем в ближайшее время пройти спирометрию у врача. Раннее выявление помогает замедлить болезнь.'],
      }[r.zone];
      const cat = state.model.thresholds;
      const pos = Math.min(0.97, Math.max(0.03, r.zone === 'low' ? (r.probability / cat.low_max) * 0.33 : r.zone === 'medium' ? 0.33 + ((r.probability - cat.low_max) / (cat.high_min - cat.low_max)) * 0.33 : 0.66 + Math.min(1, (r.probability - cat.high_min) / (1 - cat.high_min) * 3) * 0.31));
      const factors = r.contributions
        .filter((c) => Math.abs(c.contribution) > 0.15 && !['male', 'bmi'].includes(c.name))
        // повторы: «не курит сейчас» и «стаж 0» говорят одно и то же; «курил раньше» с нулём не показываем
        .filter((c) => !(c.name === 'smoke_current' && c.value < 0.5) && !(c.name === 'smoke_former' && c.value < 0.5))
        .sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution))
        .slice(0, 5);
      const c = state.cough;
      const coughBlock = c
        ? c.ok
          ? `<div class="notice ok">Запись кашля: найдено примерно ${c.n_coughs} ${plural(c.n_coughs, 'кашель', 'кашля', 'кашлей')}. Пока это не влияет на оценку: нам нужны данные пациентов со спирометрией, чтобы научиться ей доверять.</div>`
          : `<div class="notice">${esc(c.message)}</div>`
        : `<div class="notice">Запись кашля пропущена. Результат рассчитан только по анкете.</div>`;
      const outOfRange = num('age') < 40 || num('age') > 79 ? `<div class="notice">Модель обучена на людях 40–79 лет. Для вашего возраста результат менее надёжен.</div>` : '';
      return `<div class="stack">
        <div class="zone ${r.zone}"><h1>${meta[0]}</h1><p>${meta[1]}</p></div>
        ${outOfRange}
        <div class="card"><div class="gauge"><b style="left:${(pos * 100).toFixed(1)}%"></b></div><div class="gauge-labels"><span>низкий</span><span>средний</span><span>высокий</span></div></div>
        <div class="card stack"><h3>Что делать</h3><p>${meta[2]}</p>
          <div class="notice bad"><b>Срочно к врачу или вызовите скорую</b>, если сильная одышка, трудно договорить фразу, губы или пальцы посинели, появилась спутанность сознания.</div></div>
        ${factors.length ? `<div class="card"><h3>Что повлияло на оценку</h3>${factors.map((f) => `<div class="factor"><span>${esc(factorText(f))}</span><span class="tag ${f.contribution > 0 ? 'up' : 'down'}">${f.contribution > 0 ? 'повышает риск' : 'снижает риск'}</span></div>`).join('')}</div>` : ''}
        ${coughBlock}
        <details><summary>Как считается оценка и насколько ей можно верить</summary>
          <div class="stack small" style="margin-top:10px">
            <p>Оценка основана на логистической модели, обученной на американском исследовании NHANES (${esc(m.trained_on.years)}, ${m.trained_on.n} человек 40–79 лет со спирометрией). Среди людей с похожими ответами в этом исследовании примерно <b>${pct} из 100</b> имели ограничение воздушного потока (FEV1/FVC ниже 0,70 после бронхолитика).</p>
            <p>Для Казахстана модель <b>ещё не проверена</b>. На тестовых данных NHANES она различает больных и здоровых с AUC ${m.metrics.test_auc.toFixed(2)} (1,0 идеально, 0,5 случайно). Это сортировка, а не диагноз.</p>
            <p>Не учитывает: работу в пыли, печное отопление, загрязнение воздуха и другие факторы, важные для Казахстана.</p>
          </div></details>
        <div class="card stack" id="savebox">${saveBox()}</div>
        <button class="block" id="again">Пройти заново</button>
      </div>`;
    },
  };

  function saveBox() {
    if (state.saved) return `<div class="notice ok">Спасибо! Данные сохранены анонимно. Ваш номер записи: <b>${esc(state.saved)}</b>.</div>`;
    return `<h3>Помочь исследованию (по желанию)</h3>
      <p class="muted small">Мы учимся находить ХОБЛ раньше. Можно анонимно сохранить ответы и показатели кашля (без имени и контактов; звук не сохраняется).</p>
      <label class="checkline"><input type="checkbox" id="consent"> <span>Разрешаю анонимно сохранить мои ответы для исследования</span></label>
      <label class="field">Код участника (если вам его выдали)<input type="text" id="pcode" maxlength="24" value="${esc(state.participantCode)}"></label>
      <div class="err" id="saveerr"></div>
      <button class="primary" id="save" disabled>Сохранить</button>`;
  }

  const plural = (n, a, b, c) => {
    const m = n % 10, k = n % 100;
    if (m === 1 && k !== 11) return a;
    if (m >= 2 && m <= 4 && (k < 12 || k > 14)) return b;
    return c;
  };
  function factorText(f) {
    const v = f.value;
    const yes = v >= 0.5;
    switch (f.name) {
      case 'age': return `Возраст (${Math.round(v)} ${plural(Math.round(v), 'год', 'года', 'лет')})`;
      case 'smoke_current': return yes ? 'Вы курите сейчас' : 'Вы не курите сейчас';
      case 'smoke_former': return 'Вы курили раньше';
      case 'pack_years': return v < 0.5 ? 'Вы никогда не курили' : `Стаж курения (около ${Math.round(v)} пачко-лет)`;
      case 'cough': return yes ? 'Хронический кашель' : 'Нет хронического кашля';
      case 'phlegm': return yes ? 'Мокрота' : 'Нет мокроты';
      case 'wheeze': return yes ? 'Свистящее дыхание' : 'Нет свистящего дыхания';
      case 'dyspnea': return yes ? 'Одышка при нагрузке' : 'Нет одышки при нагрузке';
      case 'asthma': return yes ? 'Астма в анамнезе' : 'Нет астмы';
      default: return f.label || f.name;
    }
  }

  // ---------- проверки ----------
  function validate(step) {
    const a = state.answers;
    if (step === 'about') {
      const age = num('age'), h = num('heightCm'), w = num('weightKg');
      if (!(age >= 18 && age <= 100)) return 'Введите возраст от 18 до 100 лет';
      if (!a.sex) return 'Выберите пол';
      if (!(h >= 120 && h <= 220)) return 'Введите рост в сантиметрах (120–220)';
      if (!(w >= 30 && w <= 250)) return 'Введите вес в килограммах (30–250)';
    }
    if (step === 'smoking') {
      if (!a.smoking) return 'Выберите вариант';
      if (a.smoking !== 'never') {
        const age = num('age'), s = num('startAge'), c = num('cigsPerDay');
        if (!(s >= 8 && s <= age)) return 'Укажите, с какого возраста вы курите (не старше вашего возраста)';
        if (!(c >= 1 && c <= 80)) return 'Укажите число сигарет в день (1–80)';
        if (a.smoking === 'former') {
          const q = num('quitAge');
          if (!(q >= s && q <= age)) return 'Возраст, когда бросили, должен быть между началом курения и вашим возрастом';
        }
      }
    }
    if (step === 'breath') {
      for (const k of ['cough', 'phlegm', 'wheeze', 'dyspnea', 'asthma']) if (a[k] === null) return 'Ответьте на все вопросы';
    }
    if (step === 'other') {
      if (!a.dust) return 'Ответьте на вопрос о работе в пыли';
      if (a.stove === null || a.bronchitis === null) return 'Ответьте на все вопросы';
    }
    return '';
  }

  // ---------- запись звука ----------
  const rec = { ctx: null, stream: null, proc: null, chunks: [], rate: 44100, t0: 0, timer: null, active: false };

  async function startRec() {
    $('#err').textContent = '';
    try {
      rec.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
    } catch (e) {
      $('#err').textContent = 'Нет доступа к микрофону. Разрешите его в настройках браузера или продолжите без записи.';
      return;
    }
    rec.ctx = new (window.AudioContext || window.webkitAudioContext)();
    rec.rate = rec.ctx.sampleRate;
    const src = rec.ctx.createMediaStreamSource(rec.stream);
    rec.proc = rec.ctx.createScriptProcessor(4096, 1, 1);
    rec.chunks = [];
    const canvas = $('#wave');
    const g = canvas.getContext('2d');
    rec.proc.onaudioprocess = (ev) => {
      const data = new Float32Array(ev.inputBuffer.getChannelData(0));
      rec.chunks.push(data);
      let peak = 0;
      for (let i = 0; i < data.length; i++) peak = Math.max(peak, Math.abs(data[i]));
      $('#level').style.width = Math.min(100, peak * 140) + '%';
      drawWave(g, canvas);
    };
    src.connect(rec.proc);
    rec.proc.connect(rec.ctx.destination);
    rec.t0 = Date.now();
    rec.active = true;
    $('#mic').classList.add('rec');
    $('#mic').setAttribute('aria-label', 'Остановить запись');
    $('#recstate').textContent = 'Идёт запись: покашляйте 3–5 раз';
    rec.timer = setInterval(() => {
      const s = Math.floor((Date.now() - rec.t0) / 1000);
      $('#timer').textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
      if (s >= 20) stopRec();
    }, 250);
  }
  function drawWave(g, canvas) {
    const all = rec.chunks.slice(-12);
    g.clearRect(0, 0, canvas.width, canvas.height);
    g.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue('--brand') || '#0f6b6b';
    g.lineWidth = 2;
    g.beginPath();
    let x = 0;
    const total = all.reduce((n, c) => n + c.length, 0);
    const step = Math.max(1, Math.floor(total / canvas.width));
    let k = 0;
    for (const c of all) for (let i = 0; i < c.length; i += step) {
      const y = canvas.height / 2 + c[i] * canvas.height * 0.9;
      if (k++ === 0) g.moveTo(0, y);
      else g.lineTo((x += canvas.width / (total / step)), y);
    }
    g.stroke();
  }
  async function stopRec() {
    if (!rec.active) return;
    rec.active = false;
    clearInterval(rec.timer);
    rec.proc.disconnect();
    rec.stream.getTracks().forEach((t) => t.stop());
    await rec.ctx.close();
    $('#mic').classList.remove('rec');
    $('#recstate').textContent = 'Обрабатываю запись…';
    const total = rec.chunks.reduce((n, c) => n + c.length, 0);
    const all = new Float32Array(total);
    let o = 0;
    for (const c of rec.chunks) { all.set(c, o); o += c.length; }
    await analyze(encodeWav(downsample(all, rec.rate, 16000), 16000), 'audio/wav');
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
  async function analyze(body, type) {
    try {
      const r = await fetch('/api/cough/analyze', { method: 'POST', headers: { 'content-type': type }, body });
      const j = await r.json();
      if (!r.ok) throw new Error(j.detail || 'Ошибка анализа');
      state.cough = j;
    } catch (e) {
      state.cough = { ok: false, message: 'Не удалось проанализировать запись: ' + e.message };
    }
    $('#recstate').textContent = state.cough.ok ? 'Готово. Можно записать ещё раз.' : 'Запись не удалась. Попробуйте ещё раз.';
    $('#coughout').innerHTML = state.cough.ok
      ? `<div class="notice ok">Найдено примерно <b>${state.cough.n_coughs}</b> ${plural(state.cough.n_coughs, 'кашель', 'кашля', 'кашлей')} за ${state.cough.duration_s.toFixed(1)} с. Качество записи: ${state.cough.quality_label}.</div>`
      : `<div class="notice bad">${esc(state.cough.message)}</div>`;
    $('#next').textContent = state.cough.ok ? 'Показать результат' : 'Пропустить запись';
  }

  // ---------- переходы ----------
  function go(step) {
    state.step = step;
    render();
    window.scrollTo(0, 0);
  }
  function render(keepScroll) {
    const y = window.scrollY;
    view.innerHTML = screens[state.step]();
    setProgress();
    wire(view);
    bind();
    if (keepScroll) window.scrollTo(0, y);
  }
  function bind() {
    const s = state.step;
    const order = STEPS;
    const back = $('#back');
    if (back) back.onclick = () => { rec.active && stopRec(); go(order[order.indexOf(s) - 1]); };
    const next = $('#next');
    if (next) next.onclick = () => {
      if (s !== 'cough') {
        const e = validate(s);
        if (e) { $('#err').textContent = e; return; }
      }
      if (s === 'cough') {
        if (rec.active) return;
        state.result = TynysRisk.assess(state.model, state.answers);
      }
      go(order[order.indexOf(s) + 1]);
    };
    if (s === 'intro') {
      const agree = $('#agree'), start = $('#start');
      agree.onchange = () => (start.disabled = !agree.checked);
      start.onclick = () => go('about');
    }
    if (s === 'cough') {
      $('#mic').onclick = () => (rec.active ? stopRec() : startRec());
      $('#file').onchange = async (e) => {
        const f = e.target.files[0];
        if (!f) return;
        $('#recstate').textContent = 'Обрабатываю файл…';
        await analyze(await f.arrayBuffer(), f.type || 'application/octet-stream');
      };
    }
    if (s === 'result') {
      $('#again').onclick = () => { state.cough = null; state.result = null; state.saved = null; go('intro'); };
      const consent = $('#consent'), save = $('#save');
      if (consent) {
        consent.onchange = () => (save.disabled = !consent.checked);
        $('#pcode').oninput = (e) => (state.participantCode = e.target.value);
        save.onclick = submit;
      }
    }
  }
  async function submit() {
    const err = $('#saveerr');
    err.textContent = '';
    try {
      const a = { ...state.answers };
      const body = {
        consent: true,
        participant_code: state.participantCode.trim() || null,
        answers: a,
        risk: { probability: state.result.probability, zone: state.result.zone, features: state.result.features },
        cough: state.cough && state.cough.ok ? { n_coughs: state.cough.n_coughs, duration_s: state.cough.duration_s, quality: state.cough.quality, features: state.cough.summary } : null,
        model_version: state.model.version,
      };
      const r = await fetch('/api/submit', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
      const j = await r.json();
      if (!r.ok) throw new Error(j.detail || 'Ошибка');
      state.saved = j.id;
      $('#savebox').innerHTML = saveBox();
    } catch (e) {
      err.textContent = 'Не удалось сохранить: ' + e.message;
    }
  }

  async function init() {
    try {
      state.model = await (await fetch('/model.json', { cache: 'no-store' })).json();
    } catch (e) {
      view.innerHTML = '<div class="notice bad">Не удалось загрузить модель. Обновите страницу.</div>';
      return;
    }
    if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
    render();
  }
  window.__tynys = { state, go }; // для проверки интерфейса
  init();
})();
