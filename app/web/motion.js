// Tynys: движение. Одна идея — «вдох»: экран появляется из лёгкой дымки, заголовок проявляется снизу,
// плашка вкладки перетекает к выбранному разделу, числа набираются, карточки ниже экрана всплывают при прокрутке.
// Если в системе включено «уменьшить движение», всё это отключается.
(function () {
  const TX = window.TX;
  const calm = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches || document.visibilityState !== 'visible';

  // ---------- плашка под активной вкладкой ----------
  function movePill(instant) {
    const wrap = document.querySelector('#tabs .tabs-in');
    if (!wrap) return;
    let pill = wrap.querySelector('.tabpill');
    if (!pill) { pill = document.createElement('span'); pill.className = 'tabpill'; pill.setAttribute('aria-hidden', 'true'); wrap.prepend(pill); instant = true; }
    const cur = wrap.querySelector('.tab[aria-current="page"]');
    if (!cur || !cur.offsetWidth) { pill.style.opacity = 0; return; }
    if (instant || calm()) pill.classList.add('noanim');
    pill.style.width = cur.offsetWidth + 'px';
    pill.style.transform = `translateX(${cur.offsetLeft}px)`;
    pill.style.opacity = 1;
    if (pill.classList.contains('noanim')) requestAnimationFrame(() => requestAnimationFrame(() => pill.classList.remove('noanim')));
  }
  window.addEventListener('resize', () => movePill(true));

  // ---------- числа набираются ----------
  function countUp(root) {
    root.querySelectorAll('.chip b, .tile b, .bignum, [data-count]').forEach((el) => {
      const txt = el.textContent.trim();
      if (!/^\d{1,6}$/.test(txt) || txt === '0') return;
      const end = +txt;
      const t0 = performance.now();
      const dur = Math.min(900, 380 + end * 12);
      el.textContent = '0';
      const step = (t) => {
        const k = Math.min(1, (t - t0) / dur);
        el.textContent = String(Math.round(end * (1 - Math.pow(1 - k, 3))));
        if (k < 1 && el.isConnected) requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
    });
  }

  // ---------- всплытие при прокрутке ----------
  let io = null;
  function reveal(root) {
    if (!('IntersectionObserver' in window)) return;
    if (io) io.disconnect();
    io = new IntersectionObserver((ents) => ents.forEach((e) => { if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); } }), { rootMargin: '0px 0px -8% 0px' });
    const fold = window.innerHeight * 0.92;
    root.querySelectorAll('.card, .node, .plusgate, .plancard, .exitem, .person, details, .reqrow').forEach((el) => {
      if (el.getBoundingClientRect().top < fold) return; // то, что видно сразу, появляется вместе с экраном
      el.classList.add('rv');
      io.observe(el);
    });
  }

  const prev = TX.onRender;
  TX.onRender = (step, keepScroll) => {
    if (prev) prev(step, keepScroll);
    movePill(keepScroll);
    const v = document.getElementById('view');
    if (!v || keepScroll || calm()) return;
    countUp(v);
    reveal(v);
  };
})();
