// Tynys: ИИ-помощник. Сервер обращается к OpenAI, ключ хранится только на сервере.
// Переписка живёт в памяти страницы и нигде не сохраняется.
(function () {
  const TX = window.TX;
  const { $, esc } = TX;
  const C = { msgs: [], enabled: null, busy: false };
  const SUGGEST = ['Что такое спирометрия?', 'Как бросить курить?', 'Что делать при одышке?'];

  TX.screens.chat = () => {
    if (!TX.user) return `<div class="stack"><h2>ИИ-помощник</h2>${TX.lockCard('Чтобы пользоваться помощником, войдите в аккаунт.', 'chat')}</div>`;
    return `<div class="stack chatpage"><h2>ИИ-помощник</h2>
      <div class="notice info small">Помощник объясняет, но <b>не ставит диагноз</b> и не назначает лечение. Сообщения обрабатывает сервис OpenAI: не пишите имя, телефон и адрес.</div>
      <div id="chatbox" class="chatbox" aria-live="polite"></div>
      <div id="chatsug" class="sug"></div>
      <form id="chatform" class="chatform"><input type="text" id="chatin" maxlength="1000" autocomplete="off" placeholder="Задайте вопрос"><button class="primary send" id="chatsend" aria-label="Отправить"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14M13 6l6 6-6 6"/></svg></button></form></div>`;
  };

  function draw() {
    const box = $('#chatbox');
    if (!box) return;
    if (C.enabled === false) {
      box.innerHTML = '<div class="notice">ИИ-помощник пока не подключён. Администратор подключает его в админ-панели: ключ OpenAI и модель.</div>';
      $('#chatform').classList.add('off');
      return;
    }
    box.innerHTML = C.msgs.length ? C.msgs.map((m) => `<div class="bub ${m.role}${m.emergency ? ' em' : ''}">${esc(m.content)}</div>${m.upsell ? `<button class="mini upsell" data-plans>${TX.t('Посмотреть подписку')}</button>` : ''}${m.emergency ? `<div class="notice bad">${TX.t('Похоже на опасные симптомы. Не ждите ответа чата: вызовите скорую помощь или обратитесь за неотложной помощью.')}</div>` : ''}`).join('') + (C.busy ? '<div class="bub assistant typing"><i></i><i></i><i></i></div>' : '')
      : '<div class="muted center">Спросите о кашле, одышке, спирометрии или упражнениях.</div>';
    $('#chatsug').innerHTML = C.msgs.length ? '' : SUGGEST.map((s) => `<button class="chipbtn" data-s="${esc(s)}">${esc(TX.t(s))}</button>`).join('');
    $('#chatsug').querySelectorAll('[data-s]').forEach((b) => (b.onclick = () => send(b.dataset.s)));
    box.querySelectorAll('[data-plans]').forEach((b) => (b.onclick = () => TX.go('plans')));
    box.scrollTop = box.scrollHeight;
    window.scrollTo(0, document.body.scrollHeight);
  }

  async function send(text) {
    text = (text || '').trim();
    if (!text || C.busy) return;
    C.msgs.push({ role: 'user', content: text });
    C.busy = true;
    draw();
    try {
      const j = await TX.api('/api/chat', { json: { messages: C.msgs.map(({ role, content }) => ({ role, content })), lang: TX.lang } });
      C.msgs.push({ role: 'assistant', content: j.reply, emergency: j.emergency });
    } catch (e) {
      C.msgs.push({ role: 'assistant', content: e.status === 402 ? e.message : TX.t('Не получилось ответить') + ': ' + e.message, upsell: e.status === 402 });
    }
    C.busy = false;
    draw();
    quota();
  }

  async function quota() {
    const q = $('#chatquota');
    if (!q || !TX.user) return;
    try {
      const p = await TX.api('/api/me/plan');
      const lim = p.limits.ai_per_day;
      q.textContent = lim === null ? '' : `${TX.t('Сообщений сегодня')}: ${Math.max(lim - p.ai_used_today, 0)} / ${lim}`;
    } catch (e) { q.textContent = ''; }
  }

  TX.binders.chat = async () => {
    TX.wireLogin($('#view'));
    if (!TX.user) return;
    $('#chatform').onsubmit = (e) => { e.preventDefault(); const i = $('#chatin'); const v = i.value; i.value = ''; send(v); };
    if (C.enabled === null) { try { C.enabled = (await TX.api('/api/chat/status')).enabled; } catch (e) { C.enabled = false; } }
    draw();
    if (!$('#chatquota')) $('#chatform').insertAdjacentHTML('beforebegin', '<div class="muted small center" id="chatquota"></div>');
    quota();
  };
})();
