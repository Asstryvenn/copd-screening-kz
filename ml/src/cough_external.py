"""Признаки событий для внешних наборов: тем же кодом, что и на сервере (app/server/audio.py).

Наборы (все используются ТОЛЬКО для задачи A/B «кашель или нет» и «сколько кашлей», не для болезни):
- coswara   (IISc, CC BY 4.0): кашель против речи, гласных и дыхания тех же людей; группа = участник.
            Записи кашля с оценкой качества 0 («плохо», ручная разметка Coswara) помечаем как неясные (label = -1).
- cough_copd (Zenodo 14881818, CC BY 4.0): все записи содержат кашель; группа = файл (ID людей нет).
            Метки ХОБЛ/здоров здесь НЕ используются: происхождение меток (спирометрия?) не подтверждено.
- esc50     (CC BY-NC 3.0, только для проверки, не для обучения продукта): кашель против храпа, дыхания,
            чихания, смеха и бытовых звуков; группа = исходная запись (src_file).
- epfl      (Zenodo 7562332, CC BY 4.0): разметка начала и конца каждого кашля (15 человек), шумы
            музыка/улица/чужой кашель; микрофон outward_facing. Нужен для проверки подсчёта.

Запуск: .venv/bin/python src/cough_external.py [набор ...]
Выход: data/processed/ext_<набор>_records.csv, ext_<набор>_events.csv, ext_<набор>_X.npy
"""
import csv
import glob
import json
import os
import sys
from multiprocessing import get_context

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, '..', 'app', 'server'))
import audio  # noqa: E402
from cough_prepare import decode  # noqa: E402  (ffmpeg -> 16 кГц, не длиннее 30 с)

RAW = os.path.join(ROOT, 'data', 'raw')
OUT = os.path.join(ROOT, 'data', 'processed')


def coswara():
    q = {}
    for f in glob.glob(os.path.join(RAW, 'coswara', 'annotations', '*_labels.csv')):
        with open(f) as fh:
            for row in csv.reader(fh):
                if len(row) >= 2 and row[1].strip().isdigit():
                    q[row[0].strip()] = int(row[1])
    recs = []
    for path in sorted(glob.glob(os.path.join(RAW, 'coswara', 'extracted', '*', '*', '*.wav'))):
        pid = os.path.basename(os.path.dirname(path))
        batch = os.path.basename(os.path.dirname(os.path.dirname(path)))
        kind = os.path.splitext(os.path.basename(path))[0]
        qual = q.get(f'{pid}_{kind}')
        label = 1 if kind.startswith('cough') else 0
        if label == 1 and qual == 0:
            label = -1
        recs.append(dict(rid=f'{pid}/{kind}', path=path, group=pid, source=batch, kind=kind.split('-')[0], subkind=kind, label=label, quality=qual))
    return recs


def cough_copd():
    recs = []
    for path in sorted(glob.glob(os.path.join(RAW, 'cough_copd', 'extracted', '*', '*', '*', '*.wav'))):
        parts = path.split(os.sep)
        recs.append(dict(rid=f'{parts[-3]}/{parts[-2]}/{parts[-1]}', path=path, group=parts[-1], source=parts[-3], kind='cough', subkind=parts[-2], label=1))
    return recs


def esc50():
    recs = []
    with open(os.path.join(RAW, 'esc50', 'esc50.csv')) as fh:
        for r in csv.DictReader(fh):
            path = os.path.join(RAW, 'esc50', 'audio', r['filename'])
            if os.path.exists(path):
                recs.append(dict(rid=r['filename'], path=path, group=r['src_file'], source=f"fold{r['fold']}", kind=r['category'], subkind=r['category'], label=int(r['category'] == 'coughing')))
    return recs


def epfl():
    recs = []
    for path in sorted(glob.glob(os.path.join(RAW, 'epfl_cough', 'public_dataset', '*', 'trial_*', 'mov_*', 'background_noise_*', '*', 'outward_facing_mic.wav'))):
        p = path.split(os.sep)
        subj, trial, mov, noise, sound = p[-6], p[-5], p[-4], p[-3], p[-2]
        gt = os.path.join(os.path.dirname(path), 'ground_truth.json')
        n_true, starts, ends = None, [], []
        if os.path.exists(gt):
            g = json.load(open(gt))
            starts, ends = g.get('start_times', []), g.get('end_times', [])
            n_true = len(starts)
        noise = noise.replace('background_noise_', '')
        # в записях без своего кашля, но с чужим кашлем на фоне, звук кашля есть: метку записи считаем неясной
        label = 1 if sound == 'cough' else (-1 if noise == 'someone_else_cough' else 0)
        recs.append(dict(rid=f'{subj}/{trial}/{mov}/{noise}/{sound}', path=path, group=subj, source=noise, kind=sound, subkind=mov, label=label,
                         n_true=n_true, gt=json.dumps([starts, ends])))
    return recs


SETS = {'coswara': coswara, 'cough_copd': cough_copd, 'esc50': esc50, 'epfl': epfl}


def process(rec):
    try:
        x = decode(rec['path'])
        if len(x) < int(0.5 * audio.SR):
            return rec['rid'], None
        x = audio.remove_dc(x)
        events, info = audio.find_events(x)
        events = [ev for ev in events if int(ev.t1 * audio.SR) - int(ev.t0 * audio.SR) >= int(0.06 * audio.SR)]
        rows = []
        if events:
            f1 = audio.event_matrix(x, events, info, 1)
            f2 = audio.event_matrix(x, events, info, 2)
            rows = [(ev.t0, ev.t1, ev.peak, a, b, audio.count_bursts(x[int(ev.t0 * audio.SR): int(ev.t1 * audio.SR)]))
                    for ev, a, b in zip(events, f1, f2)]
        return rec['rid'], {'events': rows, 'info': info}
    except Exception:  # noqa: BLE001
        return rec['rid'], None


def build(name):
    recs = SETS[name]()
    print(name, 'записей:', len(recs), flush=True)
    ctx = get_context('spawn')
    res = {}
    with ctx.Pool(max(1, (os.cpu_count() or 4) - 1)) as pool:
        for i, (rid, r) in enumerate(pool.imap_unordered(process, recs, chunksize=8), 1):
            res[rid] = r
            if i % 1000 == 0:
                print(f'  {i} из {len(recs)}', flush=True)
    ev_rows, ev_rows2, ev_meta, rec_rows = [], [], [], []
    for rec in recs:  # фиксированный порядок: результат не зависит от порядка обработки
        r = res.get(rec['rid'])
        row = {k: v for k, v in rec.items()}
        row['ok'] = r is not None
        row['n_events'] = len(r['events']) if r else 0
        row['snr_db'] = r['info']['snr_db'] if r else np.nan
        row['duration_s'] = r['info']['duration_s'] if r else np.nan
        rec_rows.append(row)
        if r:
            for k, (t0, t1, peak, f, f2, nb) in enumerate(r['events']):
                ev_rows.append(f)
                ev_rows2.append(f2)
                ev_meta.append((rec['rid'], k, t0, t1, peak, nb))
    X = np.vstack(ev_rows).astype(np.float32) if ev_rows else np.zeros((0, 109), np.float32)
    np.save(os.path.join(OUT, f'ext_{name}_X.npy'), X)
    np.save(os.path.join(OUT, f'ext_{name}_X_v2.npy'), np.vstack(ev_rows2).astype(np.float32) if ev_rows2 else X)
    pd.DataFrame(ev_meta, columns=['rid', 'k', 't0', 't1', 'peak', 'n_bursts']).to_csv(os.path.join(OUT, f'ext_{name}_events.csv'), index=False)
    rec_df = pd.DataFrame(rec_rows)
    rec_df.drop(columns=['path']).to_csv(os.path.join(OUT, f'ext_{name}_records.csv'), index=False)
    print(name, 'готово: событий', len(ev_meta), 'записей прочитано', int(rec_df.ok.sum()), flush=True)


if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    for n in (sys.argv[1:] or list(SETS)):
        build(n)
