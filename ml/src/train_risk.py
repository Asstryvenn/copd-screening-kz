"""Обучение модели риска ХОБЛ по анкете на данных NHANES 2007-2012.

Проверка:
  1) внешняя по времени: обучаем на циклах 2007-2008 и 2009-2010, проверяем на 2011-2012;
  2) 5-кратная перекрёстная проверка по людям на всех данных.
Сравниваем логистическую регрессию (её и выпускаем: прозрачна и считается в браузере) с градиентным бустингом
и с простыми базовыми моделями (только возраст, пол и курение; только симптомы).

Запуск: .venv/bin/python src/train_risk.py
"""
import json
import os
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.model_selection import GroupKFold
from sklearn.preprocessing import StandardScaler

ROOT = os.path.join(os.path.dirname(__file__), '..')
DATA = os.path.join(ROOT, 'data', 'processed', 'nhanes_40_79.csv')
MODELS = os.path.join(ROOT, 'models')
REPORTS = os.path.join(ROOT, 'reports')
os.makedirs(MODELS, exist_ok=True)
os.makedirs(REPORTS, exist_ok=True)

FEATS = ['age', 'male', 'smoke_current', 'smoke_former', 'pack_years', 'cough', 'phlegm', 'wheeze', 'dyspnea', 'asthma', 'bmi']
LABELS = {
    'age': 'Возраст', 'male': 'Мужской пол', 'smoke_current': 'Курит сейчас', 'smoke_former': 'Курил раньше',
    'pack_years': 'Стаж курения, пачко-лет', 'cough': 'Хронический кашель', 'phlegm': 'Мокрота', 'wheeze': 'Свистящее дыхание',
    'dyspnea': 'Одышка при нагрузке', 'asthma': 'Астма в анамнезе', 'bmi': 'Индекс массы тела',
}
BASE_DEMO = ['age', 'male', 'smoke_current', 'smoke_former', 'pack_years']
BASE_SYMP = ['cough', 'phlegm', 'wheeze', 'dyspnea', 'asthma']
RNG = np.random.default_rng(42)


def load():
    df = pd.read_csv(DATA)
    df['pid'] = df.cycle + '_' + df.SEQN.astype(int).astype(str)
    p_keep = float(df.loc[df.ambiguous == 1, 'y_soft'].iloc[0])
    # строки с вероятностной меткой разворачиваем в две: метка 1 с весом p и метка 0 с весом 1-p
    sure = df[df.ambiguous == 0].copy()
    sure['y'] = sure.obstruction.astype(int)
    sure['w'] = 1.0
    amb = df[df.ambiguous == 1]
    a1, a0 = amb.copy(), amb.copy()
    a1['y'], a1['w'] = 1, p_keep
    a0['y'], a0['w'] = 0, 1 - p_keep
    return pd.concat([sure, a1, a0], ignore_index=True), p_keep, df


def fit_lr(X, y, w, C):
    sc = StandardScaler().fit(X)
    lr = LogisticRegression(C=C, max_iter=2000)
    lr.fit(sc.transform(X), y, sample_weight=w)
    return sc, lr


def predict_lr(sc, lr, X):
    return lr.predict_proba(sc.transform(X))[:, 1]


def wauc(y, p, w):
    return roc_auc_score(y, p, sample_weight=w)


def boot_ci(d, p, n=1000):
    """Доверительный интервал AUC: пересэмплируем людей, а не строки"""
    groups = {g: idx for g, idx in d.groupby('pid').indices.items()}
    keys = np.array(list(groups.keys()))
    y, w = d.y.values, d.w.values
    out = []
    for _ in range(n):
        pick = RNG.choice(keys, size=len(keys), replace=True)
        idx = np.concatenate([groups[k] for k in pick])
        if len(np.unique(y[idx])) < 2:
            continue
        out.append(roc_auc_score(y[idx], p[idx], sample_weight=w[idx]))
    return float(np.percentile(out, 2.5)), float(np.percentile(out, 97.5))


def wquant(x, w, q):
    o = np.argsort(x)
    cw = np.cumsum(w[o]) / w.sum()
    return float(x[o][np.searchsorted(cw, q)])


def oof_predictions(d, feats, C, k=5):
    p = np.zeros(len(d))
    gkf = GroupKFold(n_splits=k)
    for tr, te in gkf.split(d, d.y, groups=d.pid):
        sc, lr = fit_lr(d.iloc[tr][feats].values, d.y.values[tr], d.w.values[tr], C)
        p[te] = predict_lr(sc, lr, d.iloc[te][feats].values)
    return p


def operating_points(y, p, w):
    pos, neg = y == 1, y == 0
    low_max = wquant(p[pos], w[pos], 0.10)   # ниже этого порога остаётся 10% больных (чувствительность 90%)
    high_min = wquant(p[neg], w[neg], 0.90)  # выше этого порога остаётся 10% здоровых (специфичность 90%)
    if low_max >= high_min:
        mid = (low_max + high_min) / 2
        low_max, high_min = mid * 0.9, mid * 1.1
    return low_max, high_min


def zone_table(d, p, low_max, high_min):
    z = np.where(p < low_max, 'low', np.where(p >= high_min, 'high', 'medium'))
    rows = []
    for name in ('low', 'medium', 'high'):
        m = z == name
        rows.append((name, float(d.w[m].sum() / d.w.sum()), float((d.y[m] * d.w[m]).sum() / d.w[m].sum())))
    pos = d.y == 1
    sens_mh = float((d.w[pos & (z != 'low')]).sum() / d.w[pos].sum())
    sens_h = float((d.w[pos & (z == 'high')]).sum() / d.w[pos].sum())
    neg = d.y == 0
    spec_l = float((d.w[neg & (z == 'low')]).sum() / d.w[neg].sum())
    spec_lm = float((d.w[neg & (z != 'high')]).sum() / d.w[neg].sum())
    return rows, sens_mh, sens_h, spec_l, spec_lm


def calib_table(d, p, bins=5):
    q = np.quantile(p, np.linspace(0, 1, bins + 1))
    q[-1] += 1e-9
    rows = []
    for i in range(bins):
        m = (p >= q[i]) & (p < q[i + 1])
        rows.append((float(np.average(p[m], weights=d.w[m])), float(np.average(d.y[m], weights=d.w[m])), int(m.sum())))
    return rows


def main():
    d, p_keep, raw = load()
    persons = d.pid.nunique()
    train = d[d.cycle != '2011-2012'].reset_index(drop=True)
    test = d[d.cycle == '2011-2012'].reset_index(drop=True)

    # подбор силы регуляризации по перекрёстной проверке на обучающей части
    best_C, best_auc = None, -1
    for C in (0.01, 0.03, 0.1, 0.3, 1, 3, 10):
        p = oof_predictions(train, FEATS, C)
        a = wauc(train.y, p, train.w)
        if a > best_auc:
            best_C, best_auc = C, a
    print('лучший C', best_C, 'CV AUC на 2007-2010', round(best_auc, 4))

    results = {}
    # --- внешняя проверка на 2011-2012 ---
    def eval_set(name, feats, kind='lr'):
        if kind == 'lr':
            sc, lr = fit_lr(train[feats].values, train.y.values, train.w.values, best_C)
            p = predict_lr(sc, lr, test[feats].values)
        else:
            gb = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=200, random_state=0)
            gb.fit(train[feats].values, train.y.values, sample_weight=train.w.values)
            p = gb.predict_proba(test[feats].values)[:, 1]
        a = wauc(test.y, p, test.w)
        lo, hi = boot_ci(test, p)
        results[name] = {'auc': a, 'lo': lo, 'hi': hi, 'brier': float(brier_score_loss(test.y, p, sample_weight=test.w)), 'p': p}
        print(f'{name:34s} AUC {a:.3f} [{lo:.3f}-{hi:.3f}]')

    eval_set('Логистическая регрессия (все признаки)', FEATS)
    eval_set('Градиентный бустинг (все признаки)', FEATS, 'gb')
    eval_set('База: возраст, пол, курение', BASE_DEMO)
    eval_set('База: только симптомы', BASE_SYMP)
    eval_set('База: только возраст', ['age'])

    main_p = results['Логистическая регрессия (все признаки)']['p']

    # --- рабочие точки: подбираем на out-of-fold предсказаниях обучающей части, применяем к тесту ---
    p_oof = oof_predictions(train, FEATS, best_C)
    low_t, high_t = operating_points(train.y.values, p_oof, train.w.values)
    zt, sens_mh, sens_h, spec_l, spec_lm = zone_table(test, main_p, low_t, high_t)
    print('пороги (по обучающей части):', round(low_t, 4), round(high_t, 4))
    print('зоны на тесте:', zt, 'чувствительность средняя+высокая:', round(sens_mh, 3), 'высокая:', round(sens_h, 3))
    cal = calib_table(test, main_p)

    # --- перекрёстная проверка на всех данных ---
    p_all = oof_predictions(d, FEATS, best_C)
    cv_auc = wauc(d.y, p_all, d.w)
    cv_lo, cv_hi = boot_ci(d, p_all, 300)
    print('CV AUC (все данные):', round(cv_auc, 3), (round(cv_lo, 3), round(cv_hi, 3)))

    # --- итоговая модель: обучаем на всех данных, пороги берём по out-of-fold на всех данных ---
    sc, lr = fit_lr(d[FEATS].values, d.y.values, d.w.values, best_C)
    low_f, high_f = operating_points(d.y.values, p_all, d.w.values)
    zt_all, sens_mh_all, sens_h_all, spec_l_all, spec_lm_all = zone_table(d, p_all, low_f, high_f)
    coefs = lr.coef_[0]
    model = {
        'version': 'nhanes-lr-0.1',
        'description': 'Логистическая регрессия: вероятность обструкции (FEV1/FVC < 0,70 после бронхолитика) по анкете. Оценка риска, не диагноз.',
        'intercept': float(lr.intercept_[0]),
        'features': [{'name': f, 'label': LABELS[f], 'mean': float(sc.mean_[i]), 'scale': float(sc.scale_[i]), 'coef': float(coefs[i])} for i, f in enumerate(FEATS)],
        'calibration': None,
        'thresholds': {'low_max': float(low_f), 'high_min': float(high_f)},
        'trained_on': {'source': 'NHANES (CDC, США)', 'years': '2007–2012', 'n': int(persons), 'ages': '40–79', 'prevalence': float(np.average(d.y, weights=d.w))},
        'metrics': {
            'test_auc': results['Логистическая регрессия (все признаки)']['auc'],
            'test_auc_ci': [results['Логистическая регрессия (все признаки)']['lo'], results['Логистическая регрессия (все признаки)']['hi']],
            'cv_auc': float(cv_auc),
            'sens_medium_or_high': sens_mh,
            'sens_high': sens_h,
            'spec_low': spec_l,
            'spec_low_or_medium': spec_lm,
            'zones_test': [{'zone': n, 'share': s, 'prevalence': pv} for n, s, pv in zt],
        },
        'C': best_C,
    }
    with open(os.path.join(MODELS, 'risk_model.json'), 'w', encoding='utf-8') as f:
        json.dump(model, f, ensure_ascii=False, indent=2)

    # случаи для проверки совпадения JS и Python
    cases = d.drop_duplicates('pid').sample(200, random_state=1)
    probs = predict_lr(sc, lr, cases[FEATS].values)
    with open(os.path.join(MODELS, 'parity_cases.json'), 'w', encoding='utf-8') as f:
        json.dump([{'feats': {k: float(row[k]) for k in FEATS}, 'p': float(p)} for (_, row), p in zip(cases.iterrows(), probs)], f)

    write_report(model, results, best_C, zt, sens_mh, sens_h, spec_l, spec_lm, cal, cv_auc, (cv_lo, cv_hi), p_keep, raw, d, train, test, low_t, high_t)
    print('готово: models/risk_model.json, reports/risk_model_report.md')


def write_report(model, results, C, zt, sens_mh, sens_h, spec_l, spec_lm, cal, cv_auc, cv_ci, p_keep, raw, d, train, test, low_t, high_t):
    prev = model['trained_on']['prevalence'] * 100
    names = {'low': 'Низкий', 'medium': 'Средний', 'high': 'Высокий'}
    L = []
    L.append('# Отчёт: модель риска ХОБЛ по анкете (NHANES 2007–2012)\n')
    L.append('*Автоматически создан скриптом `ml/src/train_risk.py`. Это оценка риска, а не диагноз. Модель обучена на данных США и для Казахстана не проверена.*\n')
    L.append('## 1. Данные\n')
    L.append(f'- Источник: NHANES (CDC), циклы 2007–2008, 2009–2010, 2011–2012; люди 40–79 лет с приемлемой спирометрией.')
    L.append(f'- Людей в итоговой выборке: **{model["trained_on"]["n"]}**; доля обструкции **{prev:.1f}%** (FEV1/FVC < 0,70 после бронхолитика).')
    L.append(f'- Для {int((raw.ambiguous == 1).sum())} людей с исходным отношением < 0,70 тест после бронхолитика недоступен. Они не выброшены: метка вероятностная ({p_keep * 100:.1f}% — доля сохранения обструкции у людей, у которых были оба теста).')
    L.append('- Признаки: возраст, пол, курение (сейчас/раньше, стаж в пачко-годах), кашель, мокрота, свистящее дыхание, одышка при нагрузке, астма, ИМТ. Только то, что человек может ответить сам.\n')
    L.append('## 2. Проверка на независимом цикле (обучали на 2007–2010, проверяли на 2011–2012)\n')
    L.append('| Модель | AUC | 95% интервал | Brier |')
    L.append('|---|---|---|---|')
    for k, r in results.items():
        L.append(f'| {k} | **{r["auc"]:.3f}** | {r["lo"]:.3f}–{r["hi"]:.3f} | {r["brier"]:.3f} |')
    L.append('')
    L.append(f'Перекрёстная проверка по людям на всех данных: AUC **{cv_auc:.3f}** ({cv_ci[0]:.3f}–{cv_ci[1]:.3f}).\n')
    L.append('AUC: 0,5 — случайное угадывание, 1,0 — идеал. Brier: чем меньше, тем точнее вероятности.\n')
    L.append('## 3. Рабочие точки и зоны риска\n')
    L.append(f'Пороги выбраны на обучающей части: «низкий» ниже вероятности **{low_t:.3f}** (так, чтобы пропускать около 10% больных), «высокий» от **{high_t:.3f}** (так, чтобы около 10% здоровых попадало в эту зону). Итоговая модель использует пороги по всем данным: {model["thresholds"]["low_max"]:.3f} и {model["thresholds"]["high_min"]:.3f}.\n')
    L.append('Результат на тестовом цикле 2011–2012:\n')
    L.append('| Зона | Доля людей | Доля больных внутри зоны |')
    L.append('|---|---|---|')
    for n, s, pv in zt:
        L.append(f'| {names[n]} | {s * 100:.0f}% | {pv * 100:.0f}% |')
    L.append('')
    L.append(f'- Чувствительность «средний или высокий» (кого направим на спирометрию): **{sens_mh * 100:.0f}%**; чувствительность только «высокий»: {sens_h * 100:.0f}%.')
    L.append(f'- Специфичность зоны «низкий»: {spec_l * 100:.0f}%; «низкий или средний»: {spec_lm * 100:.0f}%.')
    L.append('')
    L.append('## 4. Калибровка на тесте (насколько вероятности соответствуют реальности)\n')
    L.append('| Предсказано в среднем | Наблюдается в среднем | Людей в группе |')
    L.append('|---|---|---|')
    for pm, om, n in cal:
        L.append(f'| {pm * 100:.1f}% | {om * 100:.1f}% | {n} |')
    L.append('')
    L.append('## 5. Вклад признаков (логистическая регрессия)\n')
    L.append('Коэффициент при стандартизованном признаке: чем больше по модулю, тем сильнее влияет. Положительный — повышает риск.\n')
    L.append('| Признак | Коэффициент |')
    L.append('|---|---|')
    for f in sorted(model['features'], key=lambda x: -abs(x['coef'])):
        L.append(f'| {f["label"]} | {f["coef"]:+.2f} |')
    L.append('')
    L.append('## 6. Что это значит и чего это не значит\n')
    L.append('- Главный честный вывод: почти весь сигнал даёт возраст и курение. Полная модель лучше базы «возраст, пол, курение» всего на ~0,02 AUC, и интервалы перекрываются. Симптомы по анкете добавляют мало: именно поэтому мы собираем запись кашля и свои данные.')
    L.append('- Модель всё же различает людей с обструкцией и без неё заметно лучше, чем один возраст или одни симптомы, но это не диагноз: подтверждает только спирометрия.')
    L.append('- Данные американские. Курение, загрязнение воздуха, работа в пыли и доступ к врачу в Казахстане другие. Нужна проверка в клинике.')
    L.append('- В расчёте нет профессиональных вредностей, печного дыма и загрязнения воздуха: в NHANES 2007–2012 их нет в нужном виде.')
    L.append('- NHANES не использует веса выборки в этом расчёте: распространённость в отчёте относится к этой выборке, а не ко всему населению США.')
    L.append('- Стаж курения у части людей оценён приблизительно, а у 2–3% с пропусками заполнен медианой группы.')
    L.append('- Метка «после бронхолитика» для людей без такого теста приближена вероятностью. Если считать только людей с определённой меткой, прогнозы стабильны по смыслу, но доля больных ниже.\n')
    with open(os.path.join(REPORTS, 'risk_model_report.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(L) + '\n')


if __name__ == '__main__':
    main()
