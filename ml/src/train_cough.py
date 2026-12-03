"""Обучение детектора кашля на событиях COUGHVID.

Схема проверки (чтобы не обманывать себя):
- Обучаем только на «приближённом» наборе (метки по встроенному классификатору COUGHVID).
- Проверяем на «золотом» наборе: записи, которые разметили эксперты-врачи. Они в обучение не попадали.
- Уровень записи: есть ли в записи хотя бы один найденный кашель.
Для выпуска модели дообучаем на приближённом наборе плюс половине золотого (вторая половина остаётся контрольной).

Запуск: .venv/bin/python src/train_cough.py
"""
import json
import os
import sys

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score

HERE = os.path.dirname(__file__)
ROOT = os.path.join(HERE, '..')
PROC = os.path.join(ROOT, 'data', 'processed')
OUT_MODEL = os.path.join(ROOT, '..', 'app', 'server', 'cough_detector.joblib')
REPORT = os.path.join(ROOT, 'reports', 'cough_detector_report.md')
RNG = np.random.default_rng(0)


def event_label(ev, rec_label):
    """Метка события: у записей без кашля все события отрицательные; у записей с кашлем положительные короткие и сильные."""
    if rec_label == 0:
        return 0
    return 1


def rec_metrics(ev, p, rec, thr, group):
    """Качество на уровне записи: максимум вероятности среди событий, нет событий => 0."""
    d = ev.assign(p=p).groupby('uuid').p.max()
    r = rec[rec.set == group].set_index('uuid')
    score = d.reindex(r.index).fillna(0.0)
    y = r.label.values
    auc = roc_auc_score(y, score.values)
    pred = score.values >= thr
    sens = float((pred & (y == 1)).sum() / max(1, (y == 1).sum()))
    spec = float((~pred & (y == 0)).sum() / max(1, (y == 0).sum()))
    return auc, sens, spec, int((y == 1).sum()), int((y == 0).sum())


def main():
    X = np.load(os.path.join(PROC, 'cough_X.npy'))
    ev = pd.read_csv(os.path.join(PROC, 'cough_events.csv'))
    rec = pd.read_csv(os.path.join(PROC, 'cough_records.csv'))
    dur = (ev.t1 - ev.t0).values
    ev['dur'] = dur
    # события-кандидаты: слишком длинные (речь, шум) в обучение кашля не берём как положительные
    ev['y'] = [event_label(e, l) for e, l in zip(ev.index, ev.label)]
    is_long = ev.dur > 1.5
    pos_ok = (ev.label == 1) & ~is_long & (ev.peak >= ev.groupby('uuid').peak.transform('max') * 0.3)
    ev.loc[(ev.label == 1) & ~pos_ok, 'y'] = -1  # сомнительные события в кашлевых записях пропускаем
    ev['w'] = 1.0

    proxy = ev[(ev.set == 'proxy') & (ev.y >= 0)]
    gold_uuids = rec[rec.set == 'gold'].uuid.values
    RNG.shuffle(gold_uuids)
    half = set(gold_uuids[: len(gold_uuids) // 2])

    def fit(frame):
        y = frame.y.values
        w = np.where(y == 1, 0.5 * len(y) / max(1, (y == 1).sum()), 0.5 * len(y) / max(1, (y == 0).sum()))
        clf = HistGradientBoostingClassifier(max_depth=5, learning_rate=0.06, max_iter=350, l2_regularization=1.0, random_state=0)
        clf.fit(X[frame.index.values], y, sample_weight=w)
        return clf

    # ---- чистая проверка: учим только на приближённых метках, проверяем на золотом наборе ----
    clf = fit(proxy)
    p_all = clf.predict_proba(X)[:, 1]
    # порог подбираем по приближённой выборке (по баланс-точности на уровне событий), золото не трогаем
    vals = np.linspace(0.2, 0.9, 36)
    pe = ev[(ev.set == 'proxy') & (ev.y >= 0)]
    best_thr, best = 0.5, -1
    for t in vals:
        pr = p_all[pe.index.values] >= t
        yy = pe.y.values
        bal = 0.5 * ((pr & (yy == 1)).sum() / max(1, (yy == 1).sum()) + (~pr & (yy == 0)).sum() / max(1, (yy == 0).sum()))
        if bal > best:
            best_thr, best = float(t), float(bal)
    gold_ev = ev[ev.set == 'gold']
    g_auc, g_sens, g_spec, n_pos, n_neg = rec_metrics(gold_ev, p_all[gold_ev.index.values], rec, best_thr, 'gold')
    print(f'золото: AUC {g_auc:.3f} чувств {g_sens:.3f} специф {g_spec:.3f} (кашель {n_pos}, не кашель {n_neg}), порог {best_thr:.2f}')

    # ---- итоговая модель: + половина золотого ----
    gold_train = ev[(ev.set == 'gold') & ev.uuid.isin(half)].copy()
    gold_train['y'] = gold_train.label
    gold_train.loc[(gold_train.label == 1) & ((gold_train.dur > 1.5) | (gold_train.peak < gold_train.groupby('uuid').peak.transform('max') * 0.3)), 'y'] = -1
    gold_train = gold_train[gold_train.y >= 0]
    final = fit(pd.concat([proxy, gold_train]))
    p_final = final.predict_proba(X)[:, 1]
    hold = ev[(ev.set == 'gold') & ~ev.uuid.isin(half)]
    rec_hold = rec[(rec.set == 'gold') & ~rec.uuid.isin(half)].assign(set='hold')
    rec_h = pd.concat([rec, rec_hold])
    h_ev = hold.assign(set='hold')
    h_auc, h_sens, h_spec, hp, hn = rec_metrics(h_ev, p_final[hold.index.values], rec_h, best_thr, 'hold')
    print(f'контроль (половина золота, не в обучении): AUC {h_auc:.3f} чувств {h_sens:.3f} специф {h_spec:.3f} (кашель {hp}, не кашель {hn})')

    joblib.dump({'clf': final, 'threshold': best_thr, 'feature_dim': int(X.shape[1]),
                 'trained': {'dataset': 'COUGHVID v3 (CC BY 4.0)', 'events': int(len(proxy) + len(gold_train))},
                 'metrics': {'gold_auc': g_auc, 'gold_sens': g_sens, 'gold_spec': g_spec, 'hold_auc': h_auc, 'hold_sens': h_sens, 'hold_spec': h_spec}}, OUT_MODEL)

    L = []
    L.append('# Отчёт: детектор кашля (COUGHVID v3)\n')
    L.append('*Создан скриптом `ml/src/train_cough.py`. Детектор отвечает на вопрос «есть ли в записи звук кашля и сколько». Он не оценивает болезнь.*\n')
    L.append('## Данные\n')
    L.append('- COUGHVID v3 (Zenodo, CC BY 4.0): краудсорсинговые записи кашля со смартфонов, часть размечена врачами.')
    L.append(f'- Обучение: события из {int(rec[rec.set == "proxy"].shape[0])} записей с приближёнными метками (уверенность встроенного классификатора COUGHVID: кашель ≥ 0,9, не кашель ≤ 0,1).')
    L.append(f'- Проверка: «золотой» набор, {int(rec[rec.set == "gold"].shape[0])} записей с экспертной меткой «кашель» или «нет кашля» (большинство записей разметил один врач; во всём COUGHVID четыре врача разметили только 130 записей, так что консенсуса для большинства нет). В обучение этой проверки они не входили.\n')
    L.append('## Результаты на уровне записи (есть ли хотя бы один кашель)\n')
    L.append('| Проверка | AUC | Чувствительность | Специфичность | Записей с кашлем | Записей без кашля |')
    L.append('|---|---|---|---|---|---|')
    L.append(f'| Золотой набор целиком (модель без золота) | {g_auc:.3f} | {g_sens * 100:.0f}% | {g_spec * 100:.0f}% | {n_pos} | {n_neg} |')
    L.append(f'| Контрольная половина золота (итоговая модель) | {h_auc:.3f} | {h_sens * 100:.0f}% | {h_spec * 100:.0f}% | {hp} | {hn} |')
    L.append(f'\nПорог принятия решения по событию: {best_thr:.2f}.\n')
    L.append('## Ограничения\n')
    L.append('- Мы проверяем наличие кашля в записи, а **точность подсчёта числа кашлей не измерена**: в наборе нет разметки каждого кашля. Поэтому в приложении число кашлей показывается как «примерно».')
    L.append('- Золото разметили 1–4 врача, метки не идеальны. Записи из краудсорсинга шумнее, чем в клинике.')
    L.append('- Метки обучающего набора приближённые (получены от другого классификатора), поэтому часть ошибок наследуется.')
    L.append('- Детектор ничего не говорит о ХОБЛ. Для связи кашля с болезнью нужны записи людей со спирометрией (пилот).\n')
    with open(REPORT, 'w', encoding='utf-8') as f:
        f.write('\n'.join(L) + '\n')
    print('модель сохранена:', OUT_MODEL)


if __name__ == '__main__':
    main()
