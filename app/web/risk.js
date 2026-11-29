// Оценка риска по анкете. Модель логистической регрессии обучена на NHANES 2007–2012 (см. ml/).
// Работает прямо в браузере: ответы никуда не отправляются, пока человек сам не согласится сохранить их для исследования.
// Файл работает и в браузере (глобальный TynysRisk), и в Node (module.exports), чтобы тестировать совпадение с Python.
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.TynysRisk = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
  const sigmoid = (z) => 1 / (1 + Math.exp(-z));

  // Ответы анкеты -> числа, которые понимает модель
  function toFeatures(a) {
    const age = clamp(Number(a.age), 40, 79);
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

  function assess(model, answers) {
    const feats = toFeatures(answers);
    const s = score(model, feats);
    return { features: feats, probability: s.probability, zone: zone(model, s.probability), contributions: s.contributions };
  }

  return { toFeatures, score, zone, assess, clamp };
});
