// Проверка переводов: у русского и казахского одинаковые ключи, и все ключи из app.js существуют.
const fs = require('fs');
const path = require('path');
const I = require('../web/i18n.js');
const src = fs.readFileSync(path.join(__dirname, '../web/app.js'), 'utf8');
const ru = Object.keys(I.dict.ru), kk = Object.keys(I.dict.kk);
const used = new Set();
for (const m of src.matchAll(/\bt\('([A-Za-z0-9_]+)'(?!\s*\+)/g)) used.add(m[1]);
// ключи, собранные из частей: t('zone' + Z), t('e_' + code), t('s_' + ...), t('gauge' + Z)
for (const z of ['Low', 'Medium', 'High']) ['zone' + z, 'zone' + z + 'Text', 'zone' + z + 'Advice', 'gauge' + z].forEach((k) => used.add(k));
// коды ошибок записи и анализа (сервер: audio.py quality и detail.code) и ошибок сохранения
['mic_insecure', 'mic_denied', 'mic_none', 'mic_busy', 'mic_error', 'mic_lost', 'too_short', 'too_quiet', 'no_events', 'no_cough',
  'bad_audio', 'too_large', 'busy', 'rate_limited', 'timeout', 'network', 'server_error'].forEach((c) => used.add('e_' + c));
['consent_required', 'bad_code', 'invalid', 'cough_unverified', 'cough_reused', 'too_large', 'rate_limited', 'network', 'server_error'].forEach((c) => used.add('s_' + c));
console.log(JSON.stringify({
  onlyRu: ru.filter((k) => !kk.includes(k)),
  onlyKk: kk.filter((k) => !ru.includes(k)),
  missing: [...used].filter((k) => !(k in I.dict.ru)),
  sameText: kk.filter((k) => typeof I.dict.kk[k] === 'string' && I.dict.kk[k] === I.dict.ru[k] && !/^[\s\d.,–-]*$/.test(I.dict.kk[k])),
  forbidden: ru.concat(kk).filter((k) => {
    const v = String(I.dict.ru[k]) + ' ' + String(I.dict.kk[k]);
    return /диагностиру|ставит диагноз|ставим диагноз|диагноз қояды/i.test(v);
  }),
}));
