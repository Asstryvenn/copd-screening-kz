// Tynys: кнопка SOS. Один нажатием — окно с крупными кнопками звонка в экстренные службы Казахстана.
(function () {
  const TX = window.TX;
  const NUM = [
    ['103', 'Скорая помощь', 'Жедел жәрдем', true],
    ['112', 'Единая служба спасения', 'Бірыңғай құтқару қызметі', true],
    ['101', 'Пожарная служба', 'Өрт қызметі'],
    ['102', 'Полиция', 'Полиция'],
    ['104', 'Газовая служба', 'Газ қызметі'],
  ];
  const kk = () => TX.lang === 'kk';
  function open() {
    if (document.getElementById('sos')) return;
    const d = document.createElement('div');
    d.id = 'sos'; d.className = 'sos'; d.setAttribute('role', 'dialog'); d.setAttribute('aria-modal', 'true'); d.setAttribute('aria-label', 'SOS');
    d.innerHTML = `<div class="sosback" data-close></div><div class="sossheet">
      <div class="soshead"><b>SOS</b><button class="iconbtn" data-close aria-label="${TX.t('Закрыть')}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg></button></div>
      <div class="sosmain">${NUM.filter((n) => n[3]).map(([n, ru, k]) => `<a class="soscall" href="tel:${n}"><span class="sosnum">${n}</span><span>${kk() ? k : ru}</span><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2"/></svg></a>`).join('')}</div>
      <div class="sosmore">${NUM.filter((n) => !n[3]).map(([n, ru, k]) => `<a href="tel:${n}"><b>${n}</b> ${kk() ? k : ru}</a>`).join('')}</div>
      <div class="sostips"><b>${TX.t('Звоните 103 сразу, если:')}</b><ul>
        <li>${TX.t('губы или пальцы посинели;')}</li><li>${TX.t('одышка в покое не проходит, трудно говорить;')}</li>
        <li>${TX.t('боль в груди, спутанность сознания, сильная сонливость.')}</li></ul>
        <p>${TX.t('Назовите адрес, что случилось и что у человека ХОБЛ или болезнь лёгких. Сядьте с наклоном вперёд и дышите через сжатые губы.')}</p></div></div>`;
    document.body.appendChild(d);
    const close = () => { d.classList.add('out'); setTimeout(() => d.remove(), 200); document.removeEventListener('keydown', esc); };
    const esc = (e) => { if (e.key === 'Escape') close(); };
    d.querySelectorAll('[data-close]').forEach((b) => (b.onclick = close));
    document.addEventListener('keydown', esc);
    d.querySelector('.soscall').focus();
  }
  TX.openSos = open;
  document.addEventListener('click', (e) => { if (e.target.closest && e.target.closest('#sosbtn, [data-sos]')) open(); });
})();
