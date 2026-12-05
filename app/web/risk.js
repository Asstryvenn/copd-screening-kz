// Оценка риска по анкете. Модель логистической регрессии обучена на NHANES 2007–2012 (см. ml/).
// Работает прямо в браузере: ответы никуда не отправляются, пока человек сам не согласится сохранить их для исследования.
// Файл работает и в браузере (глобальный TynysRisk), и в Node (module.exports), чтобы тестировать совпадение с Python.
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.TynysRisk = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
  const sigmoid = (z) => 1 / (1 + Math.exp(-z));

  // Модель обучена только на людях 40–79 лет (NHANES). Вне этого диапазона зону риска не выдаём:
  // подставлять 40 или 79 вместо настоящего возраста было бы нечестно.
  // То же правило на сервере: app/server/screening.py (applicability, assess).
  const AGE_MIN = 40;
  const AGE_MAX = 79;

  // Можно ли применять модель к этим ответам. Возвращает причины, по которым нельзя.
  function applicability(a) {
    const reasons = [];
    const age = Number(a.age);
    if (!Number.isFinite(age) || String(a.age ?? '').trim() === '') reasons.push('age_missing');
    else if (!Number.isInteger(age)) reasons.push('age_not_integer'); // возраст в полных годах: 79,5 не округляем
    else if (age < AGE_MIN || age > AGE_MAX) reasons.push('age_out_of_range');
    return { ok: reasons.length === 0, reasons };
  }

  // Ответы анкеты -> числа, которые понимает модель
  function toFeatures(a) {
    const age = clamp(Number(a.age), AGE_MIN, AGE_MAX);
    const heightM = Number(a.heightCm) / 100;
    const bmi = clamp(Number(a.weightKg) / (heightM * heightM), 15, 50);
    const status = a.smoking; // 'current' | 'former' | 'never'
    let packYears = 0;
    if (status === 'current') packYears = (Number(a.age) - Number(a.startAge)) * (Number(a.cigsPerDay) / 20);
    if (status === 'former') packYears = (Number(a.quitAge) - Number(a.startAge)) * (Number(a.cigsPerDay) / 20);
    packYears = clamp(packYears, 0, 100);
    return {
      age,
      male: a.sex === 'm' ? 1 : 0,
      smoke_current: status === 'current' ? 1 : 0,
      smoke_former: status === 'former' ? 1 : 0,
      pack_years: packYears,
      cough: a.cough ? 1 : 0,
      phlegm: a.phlegm ? 1 : 0,
      wheeze: a.wheeze ? 1 : 0,
      dyspnea: a.dyspnea ? 1 : 0,
      asthma: a.asthma ? 1 : 0,
      bmi,
    };
  }

  // Вклад каждого признака в логит и итоговая вероятность
  function score(model, feats) {
    let z = model.intercept;
    const contributions = [];
    for (const f of model.features) {
      const x = feats[f.name];
      const scaled = (x - f.mean) / f.scale;
      const c = f.coef * scaled;
      z += c;
      contributions.push({ name: f.name, label: f.label, value: x, contribution: c });
    }
    let p = sigmoid(z);
    if (model.calibration && model.calibration.type === 'platt') {
      p = sigmoid(model.calibration.a * z + model.calibration.b);
    }
    return { logit: z, probability: p, contributions };
  }

  function zone(model, p) {
    if (p < model.thresholds.low_max) return 'low';
    if (p >= model.thresholds.high_min) return 'high';
    return 'medium';
  }

  // Итог. Если модель неприменима (возраст вне 40–79), вероятность и зона = null.
  function assess(model, answers) {
    const app = applicability(answers);
    if (!app.ok) return { applicable: false, reasons: app.reasons, features: null, probability: null, zone: null, contributions: [] };
    const feats = toFeatures(answers);
    const s = score(model, feats);
    return { applicable: true, reasons: [], features: feats, probability: s.probability, zone: zone(model, s.probability), contributions: s.contributions };
  }

  return { toFeatures, score, zone, assess, applicability, clamp, AGE_MIN, AGE_MAX };
});
