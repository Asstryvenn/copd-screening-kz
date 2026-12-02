// Tynys: просмотрщик КТ для врача. Срезы и вращающийся 3D-объём (WebGL2).
// Только просмотр: без сегментации и «находок». Файлы читаются на устройстве и никуда не отправляются.
(function () {
  const TX = window.TX;
  const { $, esc } = TX;
  const D = window.TynysDicom;

  const PRESETS = {
    lung: { name: 'Лёгочное окно', wl: -600, ww: 1500 },
    soft: { name: 'Мягкие ткани', wl: 40, ww: 400 },
    bone: { name: 'Кость', wl: 400, ww: 1800 },
  };
  const S = { vol: null, src: '', preset: 'lung', plane: 'axial', idx: { axial: 0, coronal: 0, sagittal: 0 }, mode: 'volume', clip: 100, spin: !matchMedia('(prefers-reduced-motion: reduce)').matches, busy: '', err: '' };
  let gl3 = null; // состояние WebGL (один canvas на всё время, чтобы не плодить контексты)
  let glTried = false;
  let raf = 0;

  // ---------- синтетический фантом (не человек) ----------
  function phantom() {
    const nx = 160, ny = 160, nz = 120, sx = 2, sy = 2, sz = 2.5;
    const data = new Int16Array(nx * ny * nz).fill(-1000);
    const at = (i, j, k) => k * nx * ny + j * nx + i;
    const mm = (i, j, k) => [(i - nx / 2) * sx, (j - ny / 2) * sy, k * sz];
    let seed = 7;
    const rnd = () => ((seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff);
    for (let k = 0; k < nz; k++) for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) {
      const [x, y, z] = mm(i, j, k);
      const e = (x / 150) ** 2 + (y / 105) ** 2;
      if (e >= 1) continue;
      let v = e > 0.86 ? -100 : 40; // подкожный жир и мягкие ткани
      for (const s of [-1, 1]) {
        const l = ((x - s * 65) / 55) ** 2 + (y / 75) ** 2 + ((z - 165) / 125) ** 2;
        if (l < 1 && z > 60) v = -850;
      }
      if (((x - 15) / 55) ** 2 + ((y + 30) / 45) ** 2 + ((z - 120) / 50) ** 2 < 1) v = 40; // сердце
      const r = Math.hypot(x, y - 75);
      if (r < 16) v = r > 12 ? 1000 : 300; // позвоночник
      data[at(i, j, k)] = v + Math.round((rnd() - 0.5) * 40);
    }
    const stamp = (cx, cy, cz, rad, hu, onlyIf) => {
      const i0 = Math.max(0, Math.floor((cx - rad) / sx + nx / 2)), i1 = Math.min(nx - 1, Math.ceil((cx + rad) / sx + nx / 2));
      const j0 = Math.max(0, Math.floor((cy - rad) / sy + ny / 2)), j1 = Math.min(ny - 1, Math.ceil((cy + rad) / sy + ny / 2));
      const k0 = Math.max(0, Math.floor((cz - rad) / sz)), k1 = Math.min(nz - 1, Math.ceil((cz + rad) / sz));
      for (let k = k0; k <= k1; k++) for (let j = j0; j <= j1; j++) for (let i = i0; i <= i1; i++) {
        const [x, y, z] = mm(i, j, k);
        if ((x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2 > rad * rad) continue;
        const p = at(i, j, k);
        if (!onlyIf || onlyIf(data[p])) data[p] = hu;
      }
    };
    const line = (a, b, rad, hu, onlyIf) => {
      const n = Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]) / 1.5) + 1;
      for (let t = 0; t <= n; t++) stamp(a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n, a[2] + (b[2] - a[2]) * t / n, rad, hu, onlyIf);
    };
    const inLung = (v) => v < -500;
    // сосуды: ветвящееся дерево от корня каждого лёгкого
    const branch = (p, dir, len, rad, depth) => {
      const q = [p[0] + dir[0] * len, p[1] + dir[1] * len, p[2] + dir[2] * len];
      line(p, q, rad, 40, inLung);
      if (depth === 0) return;
      for (const sgn of [-1, 1]) {
        const d = [dir[0] + sgn * (rnd() * 0.8), dir[1] + (rnd() - 0.5) * 0.8, dir[2] + sgn * (rnd() - 0.3) * 0.8];
        const m = Math.hypot(...d);
        branch(q, d.map((c) => c / m), len * 0.72, Math.max(1.2, rad * 0.7), depth - 1);
      }
    };
    for (const s of [-1, 1]) for (const dz of [-0.7, 0, 0.7]) branch([s * 35, 0, 165], [s * 0.8, 0.1, dz], 32, 4, 4);
    // трахея и главные бронхи (воздух со стенкой)
    line([0, 20, 300], [0, 20, 205], 10, 40); line([0, 20, 300], [0, 20, 205], 7.5, -1000);
    for (const s of [-1, 1]) { line([0, 20, 205], [s * 45, 15, 165], 7, 40); line([0, 20, 205], [s * 45, 15, 165], 5, -1000); }
    // рёбра и грудина
    for (let z = 90; z <= 280; z += 19) for (let a = -150; a <= 150; a += 2) {
      const t = (a * Math.PI) / 180 + Math.PI / 2; // 0 сзади
      const x = 138 * Math.sin(t), y = 93 * Math.cos(t);
      if (y < -60) continue;
      stamp(x, y, z - Math.abs(Math.sin(t)) * 15, 4, 800);
    }
    for (let z = 150; z <= 270; z += 2) stamp(0, -95, z, 7, 600);
    return { data, nx, ny, nz, sx, sy, sz, modality: 'синтетика', seriesDesc: 'Синтетический фантом грудной клетки', seriesCount: 1, skipped: 0 };
  }

  // ---------- загрузка файлов ----------
  async function openFiles(files) {
    S.err = ''; S.busy = 'Читаю файлы…'; draw();
    const slices = []; let firstErr = '';
    const list = [...files].filter((f) => f.size > 132 && !/\.(txt|xml|json|jpe?g|png|pdf|zip)$/i.test(f.name));
    for (let i = 0; i < list.length; i++) {
      try { slices.push(D.parse(await list[i].arrayBuffer())); } catch (e) { if (!firstErr) firstErr = e.message || String(e); }
      if (i % 20 === 0) { const b = $('#ctbusy'); if (b) b.textContent = `Читаю файлы: ${i + 1} из ${list.length}`; await new Promise((r) => setTimeout(r)); }
    }
    S.busy = '';
    if (!slices.length) { S.err = firstErr || 'Не нашёл файлов DICOM'; draw(); return; }
    try { setVolume(D.buildVolume(slices), `${slices.length} файл(ов)`); } catch (e) { S.err = e.message; draw(); }
  }

  function setVolume(v, src) {
    S.vol = v; S.src = src;
    S.idx = { axial: v.nz >> 1, coronal: v.ny >> 1, sagittal: v.nx >> 1 };
    if (gl3) gl3.dirty = true;
    draw();
  }

  // ---------- 2D срезы ----------
  let lut = null, lutKey = '';
  function getLut() {
    const p = PRESETS[S.preset];
    if (lutKey === S.preset) return lut;
    lut = new Uint8Array(65536);
    const lo = p.wl - p.ww / 2;
    for (let h = 0; h < 65536; h++) lut[h] = Math.max(0, Math.min(255, Math.round(((h - 32768 - lo) / p.ww) * 255)));
    lutKey = S.preset;
    return lut;
  }
  function drawSlice() {
    const v = S.vol, c = $('#ctslice');
    if (!v || !c) return;
    const L = getLut();
    const { nx, ny, nz, data } = v;
    let w, h, aspect, get;
    const k = S.idx[S.plane];
    if (S.plane === 'axial') { w = nx; h = ny; aspect = (nx * v.sx) / (ny * v.sy); get = (x, y) => data[k * nx * ny + y * nx + x]; }
    else if (S.plane === 'coronal') { w = nx; h = nz; aspect = (nx * v.sx) / (nz * v.sz); get = (x, y) => data[(nz - 1 - y) * nx * ny + k * nx + x]; }
    else { w = ny; h = nz; aspect = (ny * v.sy) / (nz * v.sz); get = (x, y) => data[(nz - 1 - y) * nx * ny + x * nx + k]; }
    if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
    c.style.aspectRatio = String(aspect);
    const ctx = c.getContext('2d');
    const img = ctx.createImageData(w, h);
    const px = img.data;
    for (let y = 0, p = 0; y < h; y++) for (let x = 0; x < w; x++, p += 4) {
      const g = L[get(x, y) + 32768];
      px[p] = px[p + 1] = px[p + 2] = g; px[p + 3] = 255;
    }
    ctx.putImageData(img, 0, 0);
    const n = { axial: nz, coronal: ny, sagittal: nx }[S.plane];
    const lab = $('#ctidx'); if (lab) lab.textContent = `${k + 1} из ${n}`;
  }

  // ---------- 3D (WebGL2, лучевой проход по объёму) ----------
  const VS = `#version 300 es
  in vec2 p; out vec2 uv; void main(){ uv = p; gl_Position = vec4(p, 0.0, 1.0); }`;
  const FS = `#version 300 es
  precision highp float; precision highp sampler3D;
  uniform sampler3D vol; uniform mat3 rot; uniform vec3 hb; uniform float aspect, clipZ, steps; uniform int mode;
  in vec2 uv; out vec4 o;
  vec3 ramp(float v){ return mix(vec3(0.55,0.12,0.08), vec3(1.0,0.93,0.82), smoothstep(0.3,0.95,v)); }
  void main(){
    vec3 ro = rot * vec3(0.0, 0.0, 2.6);
    vec3 rd = rot * normalize(vec3(uv.x * aspect * 0.42, uv.y * 0.42, -1.0));
    vec3 inv = 1.0 / rd; vec3 t0 = (-hb - ro) * inv, t1 = (hb - ro) * inv;
    vec3 a = min(t0, t1), b = max(t0, t1);
    float tn = max(max(max(a.x, a.y), a.z), 0.0), tf = min(min(b.x, b.y), b.z);
    if (tf <= tn) { o = vec4(0.0); return; }
    float dt = 2.0 * length(hb) / steps;
    float j = fract(sin(dot(uv, vec2(12.9898, 78.233))) * 43758.5453) * dt;
    float m = 0.0; vec4 acc = vec4(0.0);
    for (int i = 0; i < 1200; i++) {
      float t = tn + j + float(i) * dt; if (t > tf) break;
      vec3 q = ro + rd * t;
      if (q.z > clipZ) continue;
      vec3 tc = vec3(q.x / (2.0 * hb.x) + 0.5, 0.5 - q.z / (2.0 * hb.z), q.y / (2.0 * hb.y) + 0.5);
      float v = texture(vol, tc).r;
      if (mode == 0) { m = max(m, v); }
      else {
        float al = smoothstep(0.35, 0.85, v) * 0.32;
        acc.rgb += (1.0 - acc.a) * al * ramp(v); acc.a += (1.0 - acc.a) * al;
        if (acc.a > 0.97) break;
      }
    }
    o = mode == 0 ? vec4(vec3(m), m > 0.02 ? 1.0 : m * 50.0) : acc;
  }`;

  function initGL(canvas) {
    const gl = canvas.getContext('webgl2', { premultipliedAlpha: false, antialias: false });
    if (!gl) return null;
    const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s)); return s; };
    const prog = gl.createProgram();
    gl.attachShader(prog, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, FS)); gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
    const buf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const vao = gl.createVertexArray(); gl.bindVertexArray(vao);
    const loc = gl.getAttribLocation(prog, 'p'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    const u = {}; ['vol', 'rot', 'hb', 'aspect', 'clipZ', 'steps', 'mode'].forEach((n) => (u[n] = gl.getUniformLocation(prog, n)));
    return { gl, prog, vao, u, tex: gl.createTexture(), canvas, dirty: true, yaw: 0.6, pitch: -0.15, hb: [0.5, 0.5, 0.5], steps: 300, maxTex: gl.getParameter(gl.MAX_3D_TEXTURE_SIZE) };
  }

  // уменьшенная копия объёма в 8 бит с текущим окном (до 256 точек по стороне); ниже -950 HU считаем воздухом
  function uploadVolume(g) {
    const v = S.vol, gl = g.gl, L = getLut();
    const lim = Math.min(256, g.maxTex || 256);
    const f = Math.max(1, Math.ceil(Math.max(v.nx, v.ny, v.nz) / lim));
    const w = Math.ceil(v.nx / f), h = Math.ceil(v.ny / f), d = Math.ceil(v.nz / f);
    const out = new Uint8Array(w * h * d);
    for (let k = 0, p = 0; k < d; k++) for (let j = 0; j < h; j++) {
      const row = Math.min(v.nz - 1, k * f) * v.nx * v.ny + Math.min(v.ny - 1, j * f) * v.nx;
      for (let i = 0; i < w; i++) {
        const h = v.data[row + Math.min(v.nx - 1, i * f)];
        out[p++] = h < -950 ? 0 : L[h + 32768]; // воздух вне тела прозрачен (порог только для 3D)
      }
    }
    gl.bindTexture(gl.TEXTURE_3D, g.tex);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    gl.texImage3D(gl.TEXTURE_3D, 0, gl.R8, w, h, d, 0, gl.RED, gl.UNSIGNED_BYTE, out);
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    ['TEXTURE_WRAP_S', 'TEXTURE_WRAP_T', 'TEXTURE_WRAP_R'].forEach((k) => gl.texParameteri(gl.TEXTURE_3D, gl[k], gl.CLAMP_TO_EDGE));
    const ex = [v.nx * v.sx, v.nz * v.sz, v.ny * v.sy], mx = Math.max(...ex);
    g.hb = ex.map((e) => (e / mx) * 0.5); // x: лево-право, y: низ-верх, z: зад-перед
    g.steps = Math.round(Math.max(w, h, d) * 1.6);
    g.dirty = false; g.key = S.preset;
  }

  function render3d(dt) {
    const g = gl3;
    if (!g || !S.vol || !g.canvas.isConnected) { raf = 0; return; }
    if (g.dirty || g.key !== S.preset) uploadVolume(g);
    if (S.spin && !g.drag) g.yaw += dt * 0.0004;
    const c = g.canvas, dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    const W = Math.round(c.clientWidth * dpr), H = Math.round(c.clientHeight * dpr);
    if (c.width !== W || c.height !== H) { c.width = W; c.height = H; }
    const gl = g.gl;
    gl.viewport(0, 0, W, H); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
    gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.useProgram(g.prog); gl.bindVertexArray(g.vao);
    const cy = Math.cos(g.yaw), sy = Math.sin(g.yaw), cp = Math.cos(g.pitch), sp = Math.sin(g.pitch);
    // R = Rx(pitch)·Ry(yaw) по строкам; WebGL читает по столбцам, поэтому в шейдере получается обратный поворот
    const R = [cy, 0, sy, sp * sy, cp, -sp * cy, -cp * sy, sp, cp * cy];
    gl.uniformMatrix3fv(g.u.rot, false, R);
    gl.uniform3fv(g.u.hb, g.hb);
    gl.uniform1f(g.u.aspect, W / H);
    gl.uniform1f(g.u.clipZ, g.hb[2] * (2 * S.clip / 100 - 1) + 1e-3);
    gl.uniform1f(g.u.steps, g.steps);
    gl.uniform1i(g.u.mode, S.mode === 'mip' ? 0 : 1);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_3D, g.tex); gl.uniform1i(g.u.vol, 0);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }
  function loop() {
    let last = performance.now();
    const tick = (t) => { render3d(t - last); last = t; if (raf) raf = requestAnimationFrame(tick); };
    if (!raf) raf = requestAnimationFrame(tick);
  }

  // ---------- экран ----------
  const seg = (id, opts, cur) => `<div class="ctseg" id="${id}">${Object.entries(opts).map(([k, v]) => `<button data-k="${k}" class="${k === cur ? 'on' : ''}">${v}</button>`).join('')}</div>`;

  TX.screens.ct = () => {
    const isDoc = TX.user && (TX.user.role === 'doctor' || TX.user.is_admin);
    const back = '<button class="linkbtn backlink" id="ctback">← В кабинет врача</button>';
    if (!isDoc) return `<div class="stack"><h2>Просмотр КТ</h2><p class="lead">Раздел для врачей. Войдите с ролью «врач».</p>${back}</div>`;
    const v = S.vol;
    const head = `<h2>Просмотр КТ</h2>
      <p class="ctnote">Просмотр снимков, не диагностика. Файлы не покидают устройство.</p>`;
    const picker = `<div class="card stack">
      <b>Открыть серию КТ (DICOM)</b>
      <p class="muted small">Выберите все файлы одной серии или папку. Поддерживаются несжатые DICOM. Имя пациента и другие данные заголовка не показываются и не сохраняются.</p>
      <div class="row"><label class="filebtn">Файлы<input type="file" id="ctfiles" multiple hidden></label>
      <label class="filebtn">Папка<input type="file" id="ctdir" webkitdirectory multiple hidden></label></div>
      <button class="linkbtn" id="ctdemo">Показать на синтетическом фантоме</button>
      ${S.busy ? `<p class="muted small" id="ctbusy">${esc(S.busy)}</p>` : ''}
      ${S.err ? `<p class="err">${esc(S.err)}</p>` : ''}</div>`;
    if (!v) return `<div class="stack">${head}${picker}${back}</div>`;
    const n = { axial: v.nz, coronal: v.ny, sagittal: v.nx }[S.plane];
    const info = `${v.nx}×${v.ny}×${v.nz}, шаг ${v.sx.toFixed(2)}×${v.sy.toFixed(2)}×${v.sz.toFixed(2)} мм${v.modality ? ' · ' + esc(v.modality) : ''}${v.seriesCount > 1 ? ` · серий в папке: ${v.seriesCount}, показана самая большая` : ''}${v.skipped ? ` · пропущено срезов: ${v.skipped}` : ''}`;
    return `<div class="stack">${head}
      <div class="ct3d"><i id="ct3dph"></i>
        <div class="ctover">${seg('ctmode', { volume: 'Объём', mip: 'MIP' }, S.mode)}<button class="ctspin" id="ctspin">${S.spin ? 'Пауза' : 'Вращать'}</button></div></div>
      <p class="ctnote" id="ctnogl" hidden>Браузер не поддерживает WebGL2, доступны только срезы.</p>
      <label class="field">Отсечь спереди<input type="range" id="ctclip" min="0" max="100" value="${S.clip}"></label>
      ${seg('ctpreset', Object.fromEntries(Object.entries(PRESETS).map(([k, p]) => [k, p.name])), S.preset)}
      ${seg('ctplane', { axial: 'Аксиальный', coronal: 'Корональный', sagittal: 'Сагиттальный' }, S.plane)}
      <canvas id="ctslice" class="ctslice"></canvas>
      <label class="field">Срез <span class="muted" id="ctidx"></span><input type="range" id="ctrange" min="0" max="${n - 1}" value="${S.idx[S.plane]}"></label>
      <p class="muted small">${esc(v.seriesDesc || '')} ${esc(S.src)} · ${info}</p>
      <button class="linkbtn" id="ctclose">Закрыть и выгрузить из памяти</button>
      ${back}</div>`;
  };

  function draw() { if (TX.state && TX.state.step === 'ct') TX.render(true); }

  TX.binders.ct = () => {
    $('#ctback').onclick = () => TX.go('doctor');
    if (!TX.user || !(TX.user.role === 'doctor' || TX.user.is_admin)) return;
    const f = $('#ctfiles'), d = $('#ctdir');
    if (f) f.onchange = () => f.files.length && openFiles(f.files);
    if (d) d.onchange = () => d.files.length && openFiles(d.files);
    if ($('#ctdemo')) $('#ctdemo').onclick = () => { S.busy = 'Строю фантом…'; draw(); setTimeout(() => setVolume(phantom(), 'сгенерирован в браузере')); };
    if (!S.vol) return;
    const pick = (id, key, after) => $(`#${id}`).querySelectorAll('button').forEach((b) => (b.onclick = () => { S[key] = b.dataset.k; after ? after() : draw(); }));
    pick('ctmode', 'mode');
    pick('ctpreset', 'preset');
    pick('ctplane', 'plane');
    $('#ctspin').onclick = () => { S.spin = !S.spin; $('#ctspin').textContent = S.spin ? 'Пауза' : 'Вращать'; };
    $('#ctclip').oninput = (e) => { S.clip = +e.target.value; };
    $('#ctrange').oninput = (e) => { S.idx[S.plane] = +e.target.value; drawSlice(); };
    $('#ctclose').onclick = () => { S.vol = null; S.src = ''; if (gl3) { gl3.gl.texImage3D(gl3.gl.TEXTURE_3D, 0, gl3.gl.R8, 1, 1, 1, 0, gl3.gl.RED, gl3.gl.UNSIGNED_BYTE, new Uint8Array(1)); gl3.dirty = true; } draw(); };
    drawSlice();
    // 3D: один и тот же canvas переносится в новую разметку
    if (!glTried) {
      glTried = true;
      const c = document.createElement('canvas');
      c.id = 'ct3d'; c.setAttribute('aria-label', 'Объёмное изображение, можно вращать пальцем или мышью');
      try { gl3 = initGL(c); } catch (e) { gl3 = null; console.warn(e); }
      if (gl3) {
        const g = gl3;
        c.onpointerdown = (e) => { g.drag = { x: e.clientX, y: e.clientY, yaw: g.yaw, pitch: g.pitch }; c.setPointerCapture(e.pointerId); };
        c.onpointermove = (e) => { if (!g.drag) return; g.yaw = g.drag.yaw + (e.clientX - g.drag.x) * 0.01; g.pitch = Math.max(-1.4, Math.min(1.4, g.drag.pitch + (e.clientY - g.drag.y) * 0.01)); };
        c.onpointerup = c.onpointercancel = () => { g.drag = null; };
      }
    }
    if (!gl3) { $('.ct3d').hidden = true; $('#ctnogl').hidden = false; $('#ctclip').closest('label').hidden = true; return; }
    $('#ct3dph').replaceWith(gl3.canvas);
    loop();
  };

  TX.ct = { openFiles, phantom, state: S };
})();
