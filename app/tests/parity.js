// Проверка: расчёт в браузере (risk.js) совпадает с Python (sklearn и app/server/risk.py).
// Печатает JSON; его разбирает app/tests/test_app.py.
const fs = require('fs');
const path = require('path');
const R = require('../web/risk.js');
const model = JSON.parse(fs.readFileSync(path.join(__dirname, '../web/model.json'), 'utf8'));
const cases = JSON.parse(fs.readFileSync(path.join(__dirname, '../../ml/models/parity_cases.json'), 'utf8'));
let maxDiff = 0;
for (const c of cases) {
  const s = R.score(model, c.feats);
  maxDiff = Math.max(maxDiff, Math.abs(s.probability - c.p));
}
// ответы анкеты -> признаки
const a = { age: '60', sex: 'm', heightCm: '175', weightKg: '80', smoking: 'former', startAge: '18', quitAge: '50', cigsPerDay: '20' };
const f = R.toFeatures(a);

// Граничные возрасты: вне 40–79 категория не выдаётся
const ages = ['18', '25', '39', '40', '79', '80', '95', '', 'abc'];
const ageCases = Object.fromEntries(ages.map((x) => {
  const r = R.assess(model, { ...a, age: x, quitAge: '30' });
  return [x, { applicable: r.applicable, zone: r.zone, reasons: r.reasons }];
}));

// Случайные анкеты (детерминированно) для сравнения с app/server/risk.py
let seed = 12345;
const rnd = () => ((seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648);
const pick = (arr) => arr[Math.floor(rnd() * arr.length)];
const answers = [];
for (let i = 0; i < 300; i++) {
  const age = 18 + Math.floor(rnd() * 83);
  const smoking = pick(['current', 'former', 'never']);
  const startAge = 8 + Math.floor(rnd() * Math.max(1, age - 8));
  const quitAge = startAge + Math.floor(rnd() * Math.max(1, age - startAge));
  const ans = {
    age, sex: pick(['m', 'f']), heightCm: 120 + Math.floor(rnd() * 100), weightKg: 30 + Math.floor(rnd() * 220), smoking,
    startAge, cigsPerDay: 1 + Math.floor(rnd() * 80), quitAge,
    cough: rnd() < 0.3, phlegm: rnd() < 0.3, wheeze: rnd() < 0.3, dyspnea: rnd() < 0.4, asthma: rnd() < 0.2,
  };
  const r = R.assess(model, ans);
  answers.push({ answers: ans, applicable: r.applicable, probability: r.probability, zone: r.zone, warnings: r.warnings });
}

console.log(JSON.stringify({
  maxDiff,
  n: cases.length,
  packYearsFormer: f.pack_years,
  male: f.male,
  bmi: Math.round(f.bmi * 10) / 10,
  neverSmoker: R.toFeatures({ ...a, smoking: 'never' }).pack_years,
  zones: [0.01, 0.1, 0.5].map((p) => R.zone(model, p)),
  ageCases,
  answers,
}));
