"""Аудит модели риска по анкете (задача C) на тех же данных NHANES 2007–2012.

Ничего не обучаем «для показа»: проверяем, держатся ли заявленные числа, и пробуем только
обоснованные изменения с той же схемой проверки (обучение 2007–2010, test 2011–2012):
  1) калибровка текущей модели: Brier, ECE, наклон и сдвиг калибровки, с бутстрэпом по людям;
  2) перекалибровка Platt на out-of-fold предсказаниях обучающей части (test не трогаем);
  3) нелинейный возраст (сплайны) в той же логистической регрессии;
  4) устойчивость к спорным меткам: test только по людям с определённой меткой;
  5) подгруппы: пол, курение, возраст, а также записи вне 40–79 (приложение их обрезает до 40/79);
  6) чувствительность/специфичность зон с 95% интервалами.

Запуск: .venv/bin/python src/risk_audit.py   (после nhanes_prepare.py)
Выход: reports/risk_audit.md, reports/risk_audit.json
"""
import json
import os
import sys

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.preprocessing import SplineTransformer, StandardScaler

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import train_risk as tr  # noqa: E402  (та же загрузка данных, те же функции)

ROOT = os.path.join(HERE, '..')
REPORTS = os.path.join(ROOT, 'reports')
RNG = np.random.default_rng(2026)
NBOOT = 1000


def ece(y, p, w, bins=10):
    q = np.quantile(p, np.linspace(0, 1, bins + 1))
    q[-1] += 1e-9
    tot = 0.0
    for a, b in zip(q[:-1], q[1:]):
        m = (p >= a) & (p < b)
        if m.any():
            tot += w[m].sum() / w.sum() * abs(np.average(p[m], weights=w[m]) - np.average(y[m], weights=w[m]))
    return float(tot)


def cal_slope_intercept(y, p, w):
    """Логистическая перекалибровка: logit(y) ~ a + b*logit(p). Идеал: a=0, b=1."""
    lp = np.log(p / (1 - p)).reshape(-1, 1)
    m = LogisticRegression(C=1e6, max_iter=2000).fit(lp, y, sample_weight=w)
    slope = float(m.coef_[0, 0])
    # calibration-in-the-large: сдвиг при фиксированном наклоне 1 (простая оценка: средний прогноз против частоты)
    citl = float(np.log(np.average(y, weights=w) / (1 - np.average(y, weights=w))) - np.log(np.average(p, weights=w) / (1 - np.average(p, weights=w))))
    return slope, citl


def metrics(d, p):
    y, w = d.y.values, d.w.values
    s, c = cal_slope_intercept(y, p, w)
    return {'auc': float(roc_auc_score(y, p, sample_weight=w)), 'brier': float(brier_score_loss(y, p, sample_weight=w)),
            'ece': ece(y, p, w), 'cal_slope': s, 'cal_in_large': c, 'mean_pred': float(np.average(p, weights=w)),
            'observed': float(np.average(y, weights=w))}


def boot(d, p, keys=('auc', 'brier', 'ece', 'cal_slope')):
    groups = d.groupby('pid').indices
    gk = np.array(list(groups.keys()))
    vals = {k: [] for k in keys}
    for _ in range(NBOOT):
        pick = RNG.choice(gk, len(gk), replace=True)
        idx = np.concatenate([groups[g] for g in pick])
        dd = d.iloc[idx]
        if dd.y.nunique() < 2:
            continue
        m = metrics(dd, p[idx])
        for k in keys:
            vals[k].append(m[k])
    return {k: (float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))) for k, v in vals.items()}


def boot_diff(d, p1, p2, key='brier'):
    """Интервал разницы метрики (p2 - p1) на одних и тех же бутстрэп-выборках."""
    groups = d.groupby('pid').indices
    gk = np.array(list(groups.keys()))
    out = []
    for _ in range(NBOOT):
        pick = RNG.choice(gk, len(gk), replace=True)
        idx = np.concatenate([groups[g] for g in pick])
        dd = d.iloc[idx]
        out.append(metrics(dd, p2[idx])[key] - metrics(dd, p1[idx])[key])
    return float(np.mean(out)), (float(np.percentile(out, 2.5)), float(np.percentile(out, 97.5)))


def spline_design(train_df, other_df):
    sp = SplineTransformer(n_knots=4, degree=3, include_bias=False).fit(train_df[['age']])
    rest = [f for f in tr.FEATS if f != 'age']

    def mk(df):
        return np.hstack([sp.transform(df[['age']]), df[rest].values])
    return mk(train_df), mk(other_df)


def oof_platt(train, C):
    p_oof = tr.oof_predictions(train, tr.FEATS, C)
    z = np.log(p_oof / (1 - p_oof)).reshape(-1, 1)
    m = LogisticRegression(C=1e6, max_iter=2000).fit(z, train.y.values, sample_weight=train.w.values)
    return lambda p: m.predict_proba(np.log(p / (1 - p)).reshape(-1, 1))[:, 1]


def zones_ci(d, p, lo, hi):
    y, w = d.y.values, d.w.values
    z = np.where(p < lo, 0, np.where(p >= hi, 2, 1))
    pos, neg = y == 1, y == 0

    def frac(mask_num, mask_den):
        return float(w[mask_num].sum() / w[mask_den].sum())
    res = {'sens_medium_or_high': frac(pos & (z > 0), pos), 'spec_low': frac(neg & (z == 0), neg), 'sens_high': frac(pos & (z == 2), pos), 'spec_low_or_medium': frac(neg & (z < 2), neg)}
    groups = d.groupby('pid').indices
    gk = np.array(list(groups.keys()))
    bs = {k: [] for k in res}
    for _ in range(NBOOT):
        idx = np.concatenate([groups[g] for g in RNG.choice(gk, len(gk), replace=True)])
        yy, ww, zz = y[idx], w[idx], z[idx]
        P, N = yy == 1, yy == 0
        bs['sens_medium_or_high'].append(ww[P & (zz > 0)].sum() / ww[P].sum())
        bs['spec_low'].append(ww[N & (zz == 0)].sum() / ww[N].sum())
        bs['sens_high'].append(ww[P & (zz == 2)].sum() / ww[P].sum())
        bs['spec_low_or_medium'].append(ww[N & (zz < 2)].sum() / ww[N].sum())
    return {k: {'value': v, 'ci': (float(np.percentile(bs[k], 2.5)), float(np.percentile(bs[k], 97.5)))} for k, v in res.items()}


def main():
    d, p_keep, raw = tr.load()
    train = d[d.cycle != '2011-2012'].reset_index(drop=True)
    test = d[d.cycle == '2011-2012'].reset_index(drop=True)
    C = 0.03  # как выбрано в train_risk.py перекрёстной проверкой на 2007–2010
    sc, lr = tr.fit_lr(train[tr.FEATS].values, train.y.values, train.w.values, C)
    p_base = tr.predict_lr(sc, lr, test[tr.FEATS].values)
    out = {'baseline': {**metrics(test, p_base), 'ci': boot(test, p_base)}}

    # 2) Platt по out-of-fold на обучающей части
    cal = oof_platt(train, C)
    p_platt = cal(p_base)
    out['platt_oof'] = {**metrics(test, p_platt), 'ci': boot(test, p_platt)}
    out['platt_vs_base_brier'] = boot_diff(test, p_base, p_platt, 'brier')
    out['platt_vs_base_ece'] = boot_diff(test, p_base, p_platt, 'ece')

    # 3) сплайн по возрасту
    Xtr, Xte = spline_design(train, test)
    s2 = StandardScaler().fit(Xtr)
    lr2 = LogisticRegression(C=C, max_iter=3000).fit(s2.transform(Xtr), train.y.values, sample_weight=train.w.values)
    p_spl = lr2.predict_proba(s2.transform(Xte))[:, 1]
    out['age_spline'] = {**metrics(test, p_spl), 'ci': boot(test, p_spl)}
    out['spline_vs_base_auc'] = boot_diff(test, p_base, p_spl, 'auc')

    # 4) только определённые метки (без вероятностных)
    sure = test.ambiguous.values == 0
    ts = test[sure].reset_index(drop=True)
    out['test_certain_labels_only'] = {**metrics(ts, p_base[sure]), 'n': int(ts.pid.nunique()), 'ci': boot(ts, p_base[sure], keys=('auc',))}

    # 5) подгруппы
    sub = {}
    first = test.drop_duplicates('pid')
    for name, m in [('мужчины', test.male == 1), ('женщины', test.male == 0), ('курят сейчас', test.smoke_current == 1),
                    ('курили раньше', test.smoke_former == 1), ('не курили', (test.smoke_current == 0) & (test.smoke_former == 0)),
                    ('40–59 лет', test.age < 60), ('60–79 лет', test.age >= 60)]:
        dd = test[m.values].reset_index(drop=True)
        pp = p_base[m.values]
        sub[name] = {**metrics(dd, pp), 'n': int(dd.pid.nunique()), 'auc_ci': boot(dd, pp, keys=('auc',))['auc']}
    out['subgroups'] = sub

    # 6) зоны на тесте с интервалами (пороги — по обучающей части, как в отчёте)
    p_oof = tr.oof_predictions(train, tr.FEATS, C)
    lo, hi = tr.operating_points(train.y.values, p_oof, train.w.values)
    out['zones_test'] = {'thresholds_from_train': [lo, hi], **zones_ci(test, p_base, lo, hi)}
    out['n_test_persons'] = int(first.shape[0])
    out['p_keep'] = p_keep

    with open(os.path.join(REPORTS, 'risk_audit.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    write(out)


def f3(x):
    return f'{x:.3f}'


def write(o):
    b, pl, sp = o['baseline'], o['platt_oof'], o['age_spline']
    L = ['# Аудит модели риска по анкете (NHANES)\n',
         '*Создан скриптом `ml/src/risk_audit.py`. Обучение 2007–2010, test 2011–2012 (как в `train_risk.py`). Оценка риска, не диагноз.*\n',
         '## Варианты на независимом цикле 2011–2012\n',
         '| Вариант | AUC | Brier | ECE | Наклон калибровки | Сдвиг (calibration-in-the-large) | Средний прогноз / наблюдаемая доля |',
         '|---|---|---|---|---|---|---|']
    for name, m in (('Текущая модель (без калибровки)', b), ('+ Platt по out-of-fold обучающей части', pl), ('Возраст сплайном (вместо линейного)', sp)):
        c = m['ci']
        L.append(f"| {name} | {f3(m['auc'])} ({f3(c['auc'][0])}–{f3(c['auc'][1])}) | {f3(m['brier'])} ({f3(c['brier'][0])}–{f3(c['brier'][1])}) | "
                 f"{f3(m['ece'])} ({f3(c['ece'][0])}–{f3(c['ece'][1])}) | {m['cal_slope']:.2f} ({c['cal_slope'][0]:.2f}–{c['cal_slope'][1]:.2f}) | {m['cal_in_large']:+.2f} | "
                 f"{m['mean_pred'] * 100:.1f}% / {m['observed'] * 100:.1f}% |")
    dpb, dpe, dsa = o['platt_vs_base_brier'], o['platt_vs_base_ece'], o['spline_vs_base_auc']
    L.append('')
    L.append(f"- Platt минус текущая: Brier {dpb[0]:+.4f} ({dpb[1][0]:+.4f}…{dpb[1][1]:+.4f}), ECE {dpe[0]:+.4f} ({dpe[1][0]:+.4f}…{dpe[1][1]:+.4f}).")
    L.append(f"- Сплайн минус текущая: AUC {dsa[0]:+.4f} ({dsa[1][0]:+.4f}…{dsa[1][1]:+.4f}).\n")
    t = o['test_certain_labels_only']
    L.append(f"## Только люди с определённой меткой (без вероятностных)\n\nAUC {f3(t['auc'])} ({f3(t['ci']['auc'][0])}–{f3(t['ci']['auc'][1])}), n = {t['n']}, доля обструкции {t['observed'] * 100:.1f}%, средний прогноз {t['mean_pred'] * 100:.1f}%.\n")
    L.append('## Подгруппы (test 2011–2012, текущая модель)\n')
    L.append('| Подгруппа | Людей | AUC (95% ДИ) | Средний прогноз | Наблюдается |')
    L.append('|---|---|---|---|---|')
    for k, m in o['subgroups'].items():
        L.append(f"| {k} | {m['n']} | {f3(m['auc'])} ({f3(m['auc_ci'][0])}–{f3(m['auc_ci'][1])}) | {m['mean_pred'] * 100:.1f}% | {m['observed'] * 100:.1f}% |")
    z = o['zones_test']
    L.append(f"\n## Зоны на test (пороги {z['thresholds_from_train'][0]:.3f} и {z['thresholds_from_train'][1]:.3f} по обучающей части)\n")
    names = {'sens_medium_or_high': 'Чувствительность «средний или высокий»', 'spec_low': 'Специфичность «низкий»', 'sens_high': 'Чувствительность «высокий»', 'spec_low_or_medium': 'Специфичность «низкий или средний»'}
    for k, n in names.items():
        L.append(f"- {n}: {z[k]['value'] * 100:.0f}% ({z[k]['ci'][0] * 100:.0f}–{z[k]['ci'][1] * 100:.0f}%)")
    with open(os.path.join(REPORTS, 'risk_audit.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(L) + '\n')


if __name__ == '__main__':
    main()
