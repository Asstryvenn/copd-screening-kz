"""Честное сравнение детекторов кашля (задача A: «есть ли кашель в записи») и подсчёта (задача B).

Ничего здесь не говорит о ХОБЛ. Метки — только «кашель / не кашель».

Разбиение (фиксированный seed из configs/cough_experiments.json, списки сохраняются в ml/splits/):
- COUGHVID «приближённый» набор (метки от встроенного классификатора COUGHVID) — только обучение.
- COUGHVID «золото» (разметка врачей) — 50% validation, 50% неизменяемый test.
  ID людей в COUGHVID нет, поэтому один человек может оказаться и в обучении, и в тесте: это ограничение.
- Coswara — разбиение ПО УЧАСТНИКАМ: 50% train, 20% val, 30% test (в каждой партии сбора отдельно).
- Cough-COPD, ESC-50, EPFL — только test (в обучение и подбор порога не входят).

Модели:
- prod   текущий файл app/server/cough_detector.joblib (как есть, порог из файла). На золоте COUGHVID
         не оцениваем: при его обучении использована случайная половина золота, и какая — восстановить нельзя.
- energy запасной режим сервера без модели: «кашель», если есть событие короче 1 с.
- hgb_proxy      тот же бустинг на 109 признаках, только COUGHVID proxy (как в train_cough.py), порог на val.
- hgb_proxy_cos  то же + Coswara train (кашель против речи, гласных и дыхания тех же людей).
- lr_feats       логистическая регрессия на тех же 109 признаках и тех же данных (простой baseline).
- panns_zero     PANNs CNN14, вероятность класса AudioSet «Cough» без дообучения.
- panns_lr       логистическая регрессия на эмбеддингах PANNs (данные как у hgb_proxy_cos).
- hgb_v2_*       те же бустинги на признаках версии 2: запись приводится к одному уровню громкости
                 (audio.normalize_level), чтобы тихий микрофон не «прятал» кашель.

Уровень записи: оценка = максимум по событиям (только события не длиннее 1,5 с). Порог выбирается
на объединённой validation-выборке (индекс Юдена), затем Platt-калибровка оценки записи на той же
validation-выборке. Test не трогается до финальной оценки.

Запуск: .venv/bin/python src/cough_experiments.py   (сначала cough_prepare.py, cough_external.py, cough_panns.py)
Выход: reports/cough_experiments.md, reports/cough_experiments.json, splits/*.csv, data/processed/models/*.joblib
"""
import hashlib
import json
import os
import sys
import time

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..'))
PROC = os.path.join(ROOT, 'data', 'processed')
SPLITS = os.path.join(ROOT, 'splits')
REPORTS = os.path.join(ROOT, 'reports')
MODELS_OUT = os.path.join(PROC, 'models')
CFG = json.load(open(os.path.join(ROOT, 'configs', 'cough_experiments.json')))
PROD = os.path.join(ROOT, '..', CFG['production_model'])
SEED = CFG['seed']
MAXDUR = CFG['max_cough_event_dur_s']
EXT = ['coswara', 'cough_copd', 'esc50', 'epfl']


# ---------------- данные ----------------
def load_all():
    """Единая таблица событий (ev) и записей (rec) по всем наборам + матрицы признаков."""
    X_cv = np.load(os.path.join(PROC, 'cough_X.npy'))
    X2s = [np.load(os.path.join(PROC, 'cough_X_v2.npy'))]
    ev_cv = pd.read_csv(os.path.join(PROC, 'cough_events.csv'))
    rec_cv = pd.read_csv(os.path.join(PROC, 'cough_records.csv'))
    ev_cv = ev_cv.rename(columns={'uuid': 'rid'}).drop(columns=['set', 'label'])
    rec_cv = rec_cv.rename(columns={'uuid': 'rid'})
    rec_cv['dataset'] = 'coughvid'
    rec_cv['group'] = rec_cv.rid  # ID людей нет
    rec_cv['kind'] = np.where(rec_cv.label == 1, 'cough', 'no_cough')
    rec_cv['source'] = rec_cv['set']
    evs, recs, Xs, embs, prbs = [ev_cv.assign(dataset='coughvid')], [rec_cv], [X_cv], [], []
    have_panns = all(os.path.exists(os.path.join(PROC, f'panns_{n}_emb.npy')) for n in ['coughvid'] + EXT)
    if have_panns:
        embs.append(np.load(os.path.join(PROC, 'panns_coughvid_emb.npy')))
        prbs.append(np.load(os.path.join(PROC, 'panns_coughvid_probs.npy')))
    for n in EXT:
        X = np.load(os.path.join(PROC, f'ext_{n}_X.npy'))
        X2s.append(np.load(os.path.join(PROC, f'ext_{n}_X_v2.npy')))
        ev = pd.read_csv(os.path.join(PROC, f'ext_{n}_events.csv'))
        rec = pd.read_csv(os.path.join(PROC, f'ext_{n}_records.csv'))
        rec = rec[rec.ok].copy()
        rec['dataset'] = n
        rec['set'] = n
        evs.append(ev.assign(dataset=n))
        recs.append(rec)
        Xs.append(X)
        if have_panns:
            embs.append(np.load(os.path.join(PROC, f'panns_{n}_emb.npy')))
            prbs.append(np.load(os.path.join(PROC, f'panns_{n}_probs.npy')))
    ev = pd.concat(evs, ignore_index=True)
    rec = pd.concat(recs, ignore_index=True)
    rec['key'] = rec.dataset + '|' + rec.rid.astype(str)
    ev['key'] = ev.dataset + '|' + ev.rid.astype(str)
    ev['dur'] = ev.t1 - ev.t0
    X = np.vstack(Xs)
    X2 = np.vstack(X2s)
    emb = np.vstack(embs).astype(np.float32) if have_panns else None
    prb = np.vstack(prbs) if have_panns else None
    return ev, rec, X, X2, emb, prb


def make_splits(rec):
    os.makedirs(SPLITS, exist_ok=True)
    rng = np.random.default_rng(SEED)
    rec['split'] = 'test'
    cv = rec.dataset == 'coughvid'
    rec.loc[cv & (rec.source == 'proxy'), 'split'] = 'train'
    gold = rec[cv & (rec.source == 'gold')].sort_values('rid')
    for lab in (0, 1):
        ids = gold[gold.label == lab].rid.values.copy()
        rng.shuffle(ids)
        nval = int(round(len(ids) * CFG['coughvid_gold_split']['val']))
        rec.loc[cv & rec.rid.isin(ids[:nval]), 'split'] = 'val'
    cos = rec[rec.dataset == 'coswara']
    parts = cos[['group', 'source']].drop_duplicates().sort_values(['source', 'group'])
    fr = CFG['coswara_split']
    assign = {}
    for _, g in parts.groupby('source'):
        ids = g.group.values.copy()
        rng.shuffle(ids)
        a, b = int(round(len(ids) * fr['train'])), int(round(len(ids) * (fr['train'] + fr['val'])))
        assign.update({i: 'train' for i in ids[:a]})
        assign.update({i: 'val' for i in ids[a:b]})
        assign.update({i: 'test' for i in ids[b:]})
    m = rec.dataset == 'coswara'
    rec.loc[m, 'split'] = rec.loc[m, 'group'].map(assign)
    rec[cv & (rec.source == 'gold')][['rid', 'label', 'split']].sort_values('rid').to_csv(os.path.join(SPLITS, 'coughvid_gold.csv'), index=False)
    pd.DataFrame(sorted(assign.items()), columns=['participant', 'split']).to_csv(os.path.join(SPLITS, 'coswara_participants.csv'), index=False)
    # проверка: ни один участник Coswara не попал в две части
    chk = rec[m].groupby('group').split.nunique()
    assert (chk == 1).all(), 'участник Coswara в двух частях'
    return rec


def event_targets(ev, rec):
    """Метка события для обучения: в записях без кашля все 0; в записях с кашлем 1 только короткие и громкие."""
    lab = ev.key.map(rec.set_index('key').label)
    y = pd.Series(-1, index=ev.index)
    y[lab == 0] = 0
    rmax = ev.groupby('key').peak.transform('max')
    rule = CFG['event_label_rule']
    pos = (lab == 1) & (ev.dur <= rule['max_positive_dur_s']) & (ev.peak >= rule['min_peak_frac_of_record_max'] * rmax)
    y[pos] = 1
    return y.values


# ---------------- модели ----------------
def balanced_w(y):
    return np.where(y == 1, 0.5 * len(y) / max(1, (y == 1).sum()), 0.5 * len(y) / max(1, (y == 0).sum()))


def fit_hgb(X, y):
    clf = HistGradientBoostingClassifier(random_state=SEED, **CFG['hgb'])
    clf.fit(X, y, sample_weight=balanced_w(y))
    return clf


def fit_lr(X, y):
    clf = make_pipeline(StandardScaler(), LogisticRegression(C=CFG['logreg_C'], max_iter=3000))
    clf.fit(X, y, logisticregression__sample_weight=balanced_w(y))
    return clf


def record_scores(ev, rec, p_event):
    """Оценка записи = максимум вероятности среди событий не длиннее MAXDUR; нет событий -> 0."""
    ok = ev.dur <= MAXDUR
    s = pd.Series(p_event[ok.values], index=ev.key[ok].values).groupby(level=0).max()
    return rec.key.map(s).fillna(0.0).values


def youden(y, s):
    cand = np.unique(s)
    best, thr = -1, 0.5
    P, N = (y == 1).sum(), (y == 0).sum()
    for t in cand:
        sens = ((s >= t) & (y == 1)).sum() / P
        spec = ((s < t) & (y == 0)).sum() / N
        if sens + spec - 1 > best:
            best, thr = sens + spec - 1, float(t)
    return thr


# ---------------- метрики ----------------
def wilson(k, n, z=1.96):
    if n == 0:
        return (np.nan, np.nan)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (c - h, c + h)


def point_metrics(y, s, thr, cal=None):
    pred = s >= thr
    P, N = int((y == 1).sum()), int((y == 0).sum())
    tp, fp = int((pred & (y == 1)).sum()), int((pred & (y == 0)).sum())
    tn = N - fp
    out = {'n_pos': P, 'n_neg': N, 'sens': tp / P if P else np.nan, 'spec': tn / N if N else np.nan,
           'precision': tp / (tp + fp) if (tp + fp) else np.nan,
           'sens_ci': wilson(tp, P), 'spec_ci': wilson(tn, N), 'prec_ci': wilson(tp, tp + fp)}
    if P and N:
        out['roc_auc'] = float(roc_auc_score(y, s))
        out['pr_auc'] = float(average_precision_score(y, s))
    if cal is not None and P and N:
        pc = cal(s)
        out['brier'] = float(brier_score_loss(y, pc))
        out['ece'] = ece(y, pc)
    return out


def ece(y, p, bins=10):
    edges = np.linspace(0, 1, bins + 1)
    tot = 0.0
    for a, b in zip(edges[:-1], edges[1:]):
        m = (p >= a) & (p < b) if b < 1 else (p >= a) & (p <= b)
        if m.any():
            tot += m.mean() * abs(p[m].mean() - y[m].mean())
    return float(tot)


def cluster_boot(y, s, groups, n, rng):
    """95% интервалы ROC-AUC и PR-AUC: пересэмплируем группы (людей или исходные записи), а не строки."""
    ug, inv = np.unique(groups, return_inverse=True)
    idx_by = [np.flatnonzero(inv == i) for i in range(len(ug))]
    aucs, aps = [], []
    for _ in range(n):
        pick = rng.integers(0, len(ug), len(ug))
        ii = np.concatenate([idx_by[j] for j in pick])
        yy = y[ii]
        if yy.min() == yy.max():
            continue
        aucs.append(roc_auc_score(yy, s[ii]))
        aps.append(average_precision_score(yy, s[ii]))
    q = lambda a: (float(np.percentile(a, 2.5)), float(np.percentile(a, 97.5))) if a else (np.nan, np.nan)  # noqa: E731
    return q(aucs), q(aps)


def thr_sens(y, s, min_sens):
    """Наибольший порог, при котором чувствительность на validation не ниже min_sens (правило задано до просмотра test)."""
    pos = np.sort(s[y == 1])
    k = int(np.floor((1 - min_sens) * len(pos)))
    return float(pos[k]) if len(pos) else 0.5


def platt(s, y):
    lr = LogisticRegression(C=1e4, max_iter=2000).fit(s.reshape(-1, 1), y)
    return lambda z: lr.predict_proba(np.asarray(z).reshape(-1, 1))[:, 1]


# ---------------- подсчёт (EPFL) ----------------
def counting_eval(ev, rec, p_event, thr):
    """Подсчёт кашлей на записях EPFL с разметкой каждого кашля."""
    r = rec[(rec.dataset == 'epfl') & (rec.kind == 'cough') & rec.n_true.notna()]
    rows = []
    evk = ev.assign(p=p_event)
    by = {k: g for k, g in evk[evk.dataset == 'epfl'].groupby('key')}
    for row in r.itertuples():
        starts, ends = json.loads(row.gt)
        g = by.get(row.key)
        det = g[(g.p >= thr) & (g.dur <= MAXDUR)] if g is not None else pd.DataFrame(columns=['t0', 't1'])
        n_pred = len(det)
        n_burst = int(det.n_bursts.sum()) if 'n_bursts' in det and len(det) else n_pred
        # совпадение: событие пересекается с размеченным кашлем
        gt = list(zip(starts, ends))
        hit_gt = sum(any((d.t0 < e) and (d.t1 > s) for d in det.itertuples()) for s, e in gt)
        tp_det = sum(any((d.t0 < e) and (d.t1 > s) for s, e in gt) for d in det.itertuples())
        merged = sum(sum((d.t0 < e) and (d.t1 > s) for s, e in gt) > 1 for d in det.itertuples())
        rows.append({'key': row.key, 'noise': row.source, 'n_true': int(row.n_true), 'n_pred': n_pred, 'n_burst': n_burst,
                     'gt_hit': hit_gt, 'det_tp': tp_det, 'det_merged': merged})
    d = pd.DataFrame(rows)
    if d.empty:
        return {}, d
    res = {
        'records': len(d), 'true_total': int(d.n_true.sum()), 'pred_total': int(d.n_pred.sum()),
        'mae_per_record': float((d.n_pred - d.n_true).abs().mean()),
        'mean_signed_error': float((d.n_pred - d.n_true).mean()),
        'event_recall': float(d.gt_hit.sum() / d.n_true.sum()),
        'event_precision': float(d.det_tp.sum() / max(1, d.n_pred.sum())),
        'merged_share': float(d.det_merged.sum() / max(1, d.n_pred.sum())),
        'count_ratio': float(d.n_pred.sum() / d.n_true.sum()),
        # эксперимент: считать толчки внутри найденных событий (audio.count_bursts)
        'burst_total': int(d.n_burst.sum()), 'burst_ratio': float(d.n_burst.sum() / d.n_true.sum()),
        'burst_mae_per_record': float((d.n_burst - d.n_true).abs().mean()),
        'burst_mean_signed_error': float((d.n_burst - d.n_true).mean()),
    }
    res['by_noise'] = {k: {'mae': float((g.n_pred - g.n_true).abs().mean()), 'ratio': float(g.n_pred.sum() / g.n_true.sum()),
                           'recall': float(g.gt_hit.sum() / g.n_true.sum())} for k, g in d.groupby('noise')}
    return res, d


# ---------------- основной ход ----------------
def main():
    t0 = time.time()
    ev, rec, X, X2, emb, prb = load_all()
    rec = make_splits(rec)
    ev['split'] = ev.key.map(rec.set_index('key').split)
    ev['y'] = event_targets(ev, rec)
    rng = np.random.default_rng(SEED)

    tr_proxy = (ev.split == 'train') & (ev.dataset == 'coughvid') & (ev.y >= 0)
    tr_cos = (ev.split == 'train') & (ev.dataset == 'coswara') & (ev.y >= 0)
    tr_both = tr_proxy | tr_cos
    print('событий для обучения: proxy', int(tr_proxy.sum()), '+ coswara', int(tr_cos.sum()), flush=True)

    p = {}
    prod = joblib.load(PROD)
    p['prod'] = prod['clf'].predict_proba(X)[:, 1]
    fixed_thr = {'prod': float(prod['threshold'])}
    p['energy'] = (ev.dur <= 1.0).astype(float).values  # запасной режим сервера
    fixed_thr['energy'] = 0.5
    fitted = {}
    timing = {}
    fver = {}
    for name, mask, kind, XX, v in [('hgb_proxy', tr_proxy, 'hgb', X, 1), ('hgb_proxy_cos', tr_both, 'hgb', X, 1), ('lr_feats', tr_both, 'lr', X, 1),
                                    ('hgb_v2_proxy', tr_proxy, 'hgb', X2, 2), ('hgb_v2_proxy_cos', tr_both, 'hgb', X2, 2)]:
        t = time.time()
        clf = fit_hgb(XX[mask.values], ev.y[mask].values) if kind == 'hgb' else fit_lr(XX[mask.values], ev.y[mask].values)
        timing[name] = time.time() - t
        fitted[name] = clf
        fver[name] = v
        p[name] = clf.predict_proba(XX)[:, 1]
        print('обучено', name, f'{timing[name]:.0f} с', flush=True)
    if emb is not None:
        p['panns_zero'] = prb[:, 3]  # класс AudioSet «Cough»
        t = time.time()
        clf = fit_lr(emb[tr_both.values], ev.y[tr_both].values)
        timing['panns_lr'] = time.time() - t
        fitted['panns_lr'] = clf
        p['panns_lr'] = clf.predict_proba(emb)[:, 1]

    # оценки записей
    labelled = rec.label >= 0
    val = labelled & (rec.split == 'val')
    results, thr_used, cals = {}, {}, {}
    test_sets = {
        'coughvid_gold_test': labelled & (rec.dataset == 'coughvid') & (rec.split == 'test'),
        'coswara_test': labelled & (rec.dataset == 'coswara') & (rec.split == 'test'),
        'cough_copd (только кашель)': labelled & (rec.dataset == 'cough_copd'),
        'esc50 (только проверка)': labelled & (rec.dataset == 'esc50'),
        'epfl': labelled & (rec.dataset == 'epfl'),
    }
    y_all = rec.label.values
    # вторая рабочая точка (заранее заданное правило из конфига): чувствительность на validation >= sens_min.
    # Для приложения пропуск кашля хуже лишнего срабатывания: человека просят перезаписать звук.
    op = CFG.get('high_sensitivity_point')
    if op:
        for name in list(p):
            if name in fitted or name == 'panns_zero':
                p[name + '@s' + str(int(op['sens_min'] * 100))] = p[name]
                fver[name + '@s' + str(int(op['sens_min'] * 100))] = fver.get(name, 1)
    scores = {}
    for name, pe in p.items():
        s = record_scores(ev, rec, pe)
        scores[name] = s
        thr = fixed_thr.get(name)
        if thr is None and '@s' in name:
            thr = thr_sens(y_all[val.values], s[val.values], op['sens_min'])
        elif thr is None:
            thr = youden(y_all[val.values], s[val.values])
        thr_used[name] = thr
        cal = platt(s[val.values], y_all[val.values]) if name != 'energy' else None
        cals[name] = cal
        results[name] = {'threshold': thr, 'val': point_metrics(y_all[val.values], s[val.values], thr, cal), 'test': {}}
        for tname, m in test_sets.items():
            if name == 'prod' and tname == 'coughvid_gold_test':
                results[name]['test'][tname] = None  # загрязнено: часть золота была в обучении prod
                continue
            mm = m.values
            r = point_metrics(y_all[mm], s[mm], thr, cal)
            if 'roc_auc' in r and name != 'energy':
                r['roc_auc_ci'], r['pr_auc_ci'] = cluster_boot(y_all[mm], s[mm], rec.group.values[mm], CFG['bootstrap']['n'], rng)
            results[name]['test'][tname] = r
        print('оценено', name, flush=True)

    # разбор ошибок: доля «кашель найден» по типам звука (test-части)
    breakdown = {}
    tmask = (rec.split == 'test') & (rec.dataset != 'coughvid')
    for name, s in scores.items():
        pred = s >= thr_used[name]
        d = rec[tmask].assign(pred=pred[tmask.values])
        d['grp'] = d.dataset + ':' + d.kind.astype(str)
        cc = d.dataset == 'cough_copd'  # Cough-COPD: отдельно кашель людей из папки COPD и Healthy
        d.loc[cc, 'grp'] = 'cough_copd:cough ' + d.loc[cc, 'subkind'].astype(str)
        breakdown[name] = d.groupby('grp').pred.agg(['mean', 'size']).to_dict('index')
    # короткие записи и шум (по всем test-записям с метками)
    tl = (rec.split == 'test') & labelled
    for name, s in scores.items():
        pred = s >= thr_used[name]
        d = rec[tl].assign(pred=pred[tl.values])
        d['dur_bin'] = pd.cut(d.duration_s, [0, 3, 6, 10, 31], labels=['<3с', '3–6с', '6–10с', '>10с'])
        d['snr_bin'] = pd.cut(d.snr_db, [-1, 15, 25, 35, 200], labels=['<15дБ', '15–25дБ', '25–35дБ', '>35дБ'])
        breakdown[name + '|dur'] = {f'{k[0]}|y={k[1]}': v for k, v in d.groupby(['dur_bin', 'label'], observed=True).pred.mean().items()}
        breakdown[name + '|snr'] = {f'{k[0]}|y={k[1]}': v for k, v in d.groupby(['snr_bin', 'label'], observed=True).pred.mean().items()}

    counting = {}
    for name in p:
        if name == 'energy':
            continue
        counting[name], _ = counting_eval(ev, rec, p[name], thr_used[name])

    os.makedirs(MODELS_OUT, exist_ok=True)
    for name, clf in fitted.items():
        joblib.dump({'clf': clf, 'threshold': thr_used[name], 'feature_dim': int(X.shape[1]) if not name.startswith('panns') else 2048,
                     'feature_version': fver.get(name, 1), 'config': CFG, 'trained': name,
                     'metrics_test': {k: (None if v is None else {kk: vv for kk, vv in v.items() if kk in ('n_pos', 'n_neg', 'sens', 'spec', 'roc_auc', 'pr_auc')})
                                      for k, v in results[name]['test'].items()}}, os.path.join(MODELS_OUT, f'{name}.joblib'))

    info = {
        'n_records': rec.groupby(['dataset', 'split']).size().to_dict(),
        'n_records_by_label': rec.groupby(['dataset', 'split', 'label']).size().to_dict(),
        'timing_fit_s': timing,
        'runtime_s': time.time() - t0,
        'splits_md5': {f: hashlib.md5(open(os.path.join(SPLITS, f), 'rb').read()).hexdigest() for f in sorted(os.listdir(SPLITS))},
    }
    out = {'results': results, 'breakdown': breakdown, 'counting': counting, 'info': {k: {str(kk): vv for kk, vv in v.items()} if isinstance(v, dict) else v for k, v in info.items()}}
    with open(os.path.join(REPORTS, 'cough_experiments.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1, default=lambda o: None if (isinstance(o, float) and np.isnan(o)) else (o.item() if hasattr(o, 'item') else str(o)))
    write_report(out)
    print('готово за', round(time.time() - t0), 'с')


def fmt(x, pct=True):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return '—'
    return f'{x * 100:.0f}%' if pct else f'{x:.3f}'


def ci(c, pct=True):
    if c is None or any(v is None or (isinstance(v, float) and np.isnan(v)) for v in c):
        return ''
    return f' ({c[0] * 100:.0f}–{c[1] * 100:.0f})' if pct else f' ({c[0]:.3f}–{c[1]:.3f})'


NAMES = {'prod': 'Текущая модель (prod, файл в app/server)', 'energy': 'Без модели (энергия, событие < 1 с)',
         'hgb_proxy': 'Бустинг, только COUGHVID proxy (повтор текущей схемы)', 'hgb_proxy_cos': 'Бустинг + Coswara train (речь, дыхание)',
         'lr_feats': 'Логистическая регрессия на тех же признаках', 'panns_zero': 'PANNs CNN14 без дообучения (класс Cough)',
         'panns_lr': 'PANNs CNN14 эмбеддинги + логистическая регрессия',
         'hgb_v2_proxy': 'Бустинг, признаки v2 (выровненная громкость), только COUGHVID proxy',
         'hgb_v2_proxy_cos': 'Бустинг, признаки v2 + Coswara train'}


def nm(name):
    base, _, op = name.partition('@s')
    s = NAMES.get(base, base)
    return s + (f' [порог: чувствительность на val ≥ {op}%]' if op else '')


def write_report(out):
    R = out['results']
    L = ['# Эксперименты: детектор кашля (задачи A и B)\n',
         '*Создан скриптом `ml/src/cough_experiments.py`. Здесь только «кашель / не кашель» и подсчёт кашлей. О ХОБЛ эти числа ничего не говорят.*\n',
         'Порог каждой модели (кроме prod и энергии) выбран на validation (COUGHVID золото, половина + Coswara val), test не использовался: основной по индексу Юдена, второй (строки с пометкой «чувствительность на val ≥ 95%») по заранее заданному правилу из конфига. '
         'В скобках 95% интервалы: для чувствительности/специфичности/точности — Уилсон, для AUC — бутстрэп по людям/исходным записям.\n']
    for tname in R['prod']['test']:
        L.append(f'## Test: {tname}\n')
        L.append('| Модель | Кашель / не кашель | ROC-AUC | PR-AUC | Чувствительность | Специфичность | Точность (precision) | Brier | ECE |')
        L.append('|---|---|---|---|---|---|---|---|---|')
        for name, r in R.items():
            t = r['test'].get(tname)
            if t is None:
                L.append(f'| {nm(name)} | — | не оцениваем (золото было в обучении) | | | | | | |')
                continue
            L.append(f"| {nm(name)} | {t['n_pos']} / {t['n_neg']} | {fmt(t.get('roc_auc'), False)}{ci(t.get('roc_auc_ci'), False)} | "
                     f"{fmt(t.get('pr_auc'), False)}{ci(t.get('pr_auc_ci'), False)} | {fmt(t['sens'])}{ci(t['sens_ci'])} | {fmt(t['spec'])}{ci(t['spec_ci'])} | "
                     f"{fmt(t['precision'])}{ci(t['prec_ci'])} | {fmt(t.get('brier'), False)} | {fmt(t.get('ece'), False)} |")
        L.append('')
    L.append('## Пороги (выбраны на validation)\n')
    L.append('| Модель | Порог по событию |')
    L.append('|---|---|')
    for name, r in R.items():
        L.append(f"| {nm(name)} | {r['threshold']:.3f} |")
    L.append('\n## Доля записей, где «найден кашель», по типам звука (test)\n')
    groups = sorted({g for n in R for g in out['breakdown'][n]})
    L.append('| Тип звука | n | ' + ' | '.join(nm(n).split(' (')[0] for n in R) + ' |')
    L.append('|---|---|' + '---|' * len(R))
    for g in groups:
        nn = out['breakdown']['prod'].get(g, {}).get('size', '')
        L.append(f'| {g} | {nn} | ' + ' | '.join(fmt(out['breakdown'][n].get(g, {}).get('mean')) for n in R) + ' |')
    L.append('\nДля кашля это чувствительность, для остальных звуков — доля ложных срабатываний (чем меньше, тем лучше).\n')
    for key, title in (('dur', 'длительности записи'), ('snr', 'отношению сигнал/шум (оценка по огибающей)')):
        L.append(f'## Доля «найден кашель» по {title} (все test-записи с метками)\n')
        ks = sorted({k for n in R for k in out['breakdown'][f'{n}|{key}']})
        L.append('| Группа | ' + ' | '.join(nm(n).split(' (')[0] for n in R) + ' |')
        L.append('|---|' + '---|' * len(R))
        for k in ks:
            L.append(f'| {k} | ' + ' | '.join(fmt(out['breakdown'][f'{n}|{key}'].get(k)) for n in R) + ' |')
        L.append('')
    L.append('## Подсчёт кашлей (задача B): EPFL, разметка каждого кашля\n')
    L.append('| Модель | Кашлей размечено | Найдено | Отношение | Ошибка на запись (MAE) | Средняя ошибка со знаком | Покрыто кашлей | Точность событий | Событий, склеивших ≥2 кашля |')
    L.append('|---|---|---|---|---|---|---|---|---|')
    for name, c in out['counting'].items():
        if not c:
            continue
        L.append(f"| {nm(name)} | {c['true_total']} | {c['pred_total']} | {c['count_ratio']:.2f} | {c['mae_per_record']:.1f} | {c['mean_signed_error']:+.1f} | "
                 f"{fmt(c['event_recall'])} | {fmt(c['event_precision'])} | {fmt(c['merged_share'])} |")
    L.append('')
    L.append('Эксперимент: число кашлей = сумма «толчков» внутри найденных событий (`audio.count_bursts`), вместо «одно событие = один кашель».\n')
    L.append('| Модель | Кашлей размечено | Найдено толчков | Отношение | MAE | Ошибка со знаком |')
    L.append('|---|---|---|---|---|---|')
    for name, c in out['counting'].items():
        if c and 'burst_total' in c:
            L.append(f"| {nm(name)} | {c['true_total']} | {c['burst_total']} | {c['burst_ratio']:.2f} | {c['burst_mae_per_record']:.1f} | {c['burst_mean_signed_error']:+.1f} |")
    L.append('')
    info = out['info']
    L.append('## Размеры выборок\n')
    L.append('```')
    for k, v in info['n_records_by_label'].items():
        L.append(f'{k}: {v}')
    L.append('```')
    L.append(f"\nКонтрольные суммы списков разбиения: {info['splits_md5']}\n")
    with open(os.path.join(REPORTS, 'cough_experiments.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(L) + '\n')


if __name__ == '__main__':
    main()
