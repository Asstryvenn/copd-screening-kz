// Проверка: расчёт в браузере (risk.js) совпадает с Python (sklearn). Печатает максимальное расхождение.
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
const out = {
  maxDiff,
  n: cases.length,
  packYearsFormer: f.pack_years,
  male: f.male,
  bmi: Math.round(f.bmi * 10) / 10,
  ageClamp: R.toFeatures({ ...a, age: '95' }).age,
  neverSmoker: R.toFeatures({ ...a, smoking: 'never' }).pack_years,
  zones: [0.01, 0.1, 0.5].map((p) => R.zone(model, p)),
};
// Модель обучена на 40–79 годах: вне диапазона зоны нет (то же проверяет test_screening.py на сервере)
const gate = { 39: 'age_out_of_range', 40: null, '40.5': 'age_not_integer', 79: null, '79.5': 'age_not_integer', 80: 'age_out_of_range', '': 'age_missing', abc: 'age_missing' };
out.ageGate = {};
for (const [age, reason] of Object.entries(gate)) {
  const ok = reason === null;
  const r = R.assess(model, { ...a, age: String(age) });
  out.ageGate[age] = r.zone;
  if (r.applicable !== ok || (r.zone !== null) !== ok || (!ok && (r.probability !== null || r.reasons[0] !== reason))) {
    console.error(`FAIL: возраст ${JSON.stringify(age)}: ожидалось ${ok ? 'применима' : reason}, получено ${JSON.stringify(r)}`);
    process.exitCode = 1;
  }
}
if (maxDiff > 1e-9) { console.error('FAIL: расхождение с Python ' + maxDiff); process.exitCode = 1; }
console.log(JSON.stringify(out));
