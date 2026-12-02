// Tynys: язык (русский / казахский) и тема (системная / светлая / тёмная).
// Тексты в коде написаны по-русски. Для казахского словарь TX.KK (kk.js) подставляет перевод по точному совпадению
// строки; числа и склонения разбираются шаблонами TX.KKP. Что не нашлось в словаре, остаётся по-русски.
(function () {
  const TX = window.TX;
  const ls = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* без хранилища работаем с настройками по умолчанию */ } },
  };
  TX.KK = TX.KK || {};
  TX.KKP = TX.KKP || [];
  TX.missed = new Set(); // для проверки полноты перевода

  TX.lang = ls.get('tynys_lang') || ((navigator.language || '').toLowerCase().startsWith('kk') ? 'kk' : 'ru');
  TX.theme = ls.get('tynys_theme') || 'system';

  // ---------- тема ----------
  TX.applyTheme = () => {
    const r = document.documentElement;
    if (TX.theme === 'light' || TX.theme === 'dark') r.dataset.theme = TX.theme; else delete r.dataset.theme;
    const dark = TX.theme === 'dark' || (TX.theme === 'system' && window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
    document.querySelectorAll('meta[name=theme-color]').forEach((m) => m.remove());
    const m = document.createElement('meta');
    m.name = 'theme-color';
    m.content = dark ? '#07161f' : '#e9f2f6';
    document.head.appendChild(m);
  };
  TX.setTheme = (t) => { TX.theme = t; ls.set('tynys_theme', t); TX.applyTheme(); };

  // ---------- перевод ----------
  const norm = (s) => s.replace(/\s+/g, ' ').trim();
  const INLINE = new Set(['B', 'I', 'EM', 'STRONG', 'SMALL', 'SPAN', 'A', 'BR', 'U', 'MARK']);
  // русский текст: кириллица без казахских букв (казахский уже переведён)
  const hasRu = (s) => /[А-Яа-яЁё]/.test(s) && !/[әіңғүұқөһӘІҢҒҮҰҚӨҺ]/.test(s);

  function lookup(str) {
    const k = norm(str);
    if (!k || !hasRu(k)) return null;
    if (TX.KK[k]) return TX.KK[k];
    for (const [re, rep] of TX.KKP) if (re.test(k)) return k.replace(re, rep);
    TX.missed.add(k);
    return null;
  }
  TX.t = (s) => (TX.lang === 'kk' ? lookup(s) || s : s);

  const done = (el) => el.dataset && el.dataset.tr !== undefined && el.innerHTML === el.dataset.tr;
  const inDone = (el) => { for (let p = el; p && p !== document.body; p = p.parentElement) if (done(p)) return true; return false; };

  function translate(root) {
    if (TX.lang !== 'kk' || !root) return;
    const els = [root, ...root.querySelectorAll('*')];
    for (const el of els) {
      if (!el.isConnected || ['SCRIPT', 'STYLE', 'SVG', 'TEXTAREA', 'INPUT', 'SELECT', 'OPTION', 'CANVAS'].includes(el.tagName.toUpperCase()) || el.closest('svg')) continue;
      if (inDone(el)) continue;
      ['aria-label', 'title', 'placeholder'].forEach((a) => {
        const v = el.getAttribute && el.getAttribute(a);
        if (v && hasRu(v) && !el.hasAttribute('data-ru-' + a)) { const t = lookup(v); if (t) { el.setAttribute('data-ru-' + a, v); el.setAttribute(a, t); } }
      });
      const kids = Array.from(el.children);
      if (!kids.length || kids.every((c) => INLINE.has(c.tagName))) {
        const html = el.innerHTML;
        if (hasRu(html) && !/<svg/.test(html)) {
          const t = lookup(html);
          if (t) { el.dataset.ru = html; el.innerHTML = t; el.dataset.tr = el.innerHTML; continue; }
        }
      }
      // не нашли целиком: переводим собственные текстовые узлы по отдельности, дочерние элементы разберём следом
      for (const n of Array.from(el.childNodes)) {
        if (n.nodeType !== 3 || !hasRu(n.nodeValue)) continue;
        const t = lookup(n.nodeValue);
        if (t) n.nodeValue = n.nodeValue.replace(n.nodeValue.trim(), t);
      }
    }
  }
  function restore(root) {
    root.querySelectorAll('[data-ru]').forEach((el) => { el.innerHTML = el.dataset.ru; delete el.dataset.ru; delete el.dataset.tr; });
    root.querySelectorAll('*').forEach((el) => {
      ['aria-label', 'title', 'placeholder'].forEach((a) => {
        if (el.hasAttribute('data-ru-' + a)) { el.setAttribute(a, el.getAttribute('data-ru-' + a)); el.removeAttribute('data-ru-' + a); }
      });
    });
  }
  TX.translate = translate;

  let queued = false;
  const obs = new MutationObserver(() => {
    if (TX.lang !== 'kk' || queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; translate(document.body); });
  });

  TX.titles = { ru: 'Tynys: проверка риска ХОБЛ', kk: 'Tynys: СОӨА қаупін тексеру' };
  TX.setLang = (l) => {
    TX.lang = l;
    ls.set('tynys_lang', l);
    document.documentElement.lang = l;
    document.title = TX.titles[l];
    if (l === 'ru') restore(document.body); else translate(document.body);
    if (TX.render) TX.render();
  };
  TX.initI18n = () => {
    TX.applyTheme();
    document.documentElement.lang = TX.lang;
    document.title = TX.titles[TX.lang];
    obs.observe(document.body, { childList: true, subtree: true, characterData: true });
    translate(document.body);
  };
  // даты и числа по языку
  TX.locale = () => (TX.lang === 'kk' ? 'kk-KZ' : 'ru-RU');
  // в некоторых браузерах нет данных казахской локали, поэтому названия месяцев свои
  const MONTHS_KK = ['қаңтар', 'ақпан', 'наурыз', 'сәуір', 'мамыр', 'маусым', 'шілде', 'тамыз', 'қыркүйек', 'қазан', 'қараша', 'желтоқсан'];
  const DOW_KK = ['жс', 'дс', 'сс', 'ср', 'бс', 'жм', 'сб'];
  TX.fmtDay = (d, withYear) => (TX.lang === 'kk'
    ? `${d.getDate()} ${MONTHS_KK[d.getMonth()]}${withYear ? ' ' + d.getFullYear() : ''}`
    : d.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long', ...(withYear ? { year: 'numeric' } : {}) }));
  TX.dow = (d) => (TX.lang === 'kk' ? DOW_KK[d.getDay()] : d.toLocaleDateString('ru-RU', { weekday: 'short' }));
})();
