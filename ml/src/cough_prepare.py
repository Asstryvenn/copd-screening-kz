"""Подготовка данных для детектора кашля из COUGHVID v3 (Zenodo, лицензия CC BY 4.0).

Что делаем:
1. Читаем таблицу метаданных из архива.
2. Выбираем записи:
   - «золотой» набор: записи, которые разметили эксперты-врачи (есть и кашель, и «нет кашля»);
   - обучающий набор: остальные записи с приближённой меткой по уверенности встроенного классификатора COUGHVID
     (кашель: cough_detected >= 0.9, не кашель: <= 0.1).
3. Распаковываем выбранные файлы, декодируем через ffmpeg в 16 кГц, находим звуковые события и считаем признаки каждого.
4. Сохраняем таблицу событий в data/processed/cough_events.npz.

Запуск: .venv/bin/python src/cough_prepare.py
"""
import os
import subprocess
import sys
import zipfile
from multiprocessing import get_context

import numpy as np
import pandas as pd

HERE = os.path.dirname(__file__)
ROOT = os.path.join(HERE, '..')
sys.path.insert(0, os.path.join(ROOT, '..', 'app', 'server'))
import audio  # noqa: E402

ZIP = os.path.join(ROOT, 'data', 'raw', 'coughvid', 'public_dataset_v3.zip')
EXTRACT = os.path.join(ROOT, 'data', 'raw', 'coughvid', 'extracted')
OUT = os.path.join(ROOT, 'data', 'processed')
MAX_PER_CLASS = int(os.environ.get('COUGH_MAX_PER_CLASS', 4500))
RNG = np.random.default_rng(7)


def read_meta(z):
    name = next(n for n in z.namelist() if n.endswith('metadata_compiled.csv'))
    with z.open(name) as f:
        meta = pd.read_csv(f)
    print('колонки:', list(meta.columns))
    print('строк в метаданных:', len(meta))
    return meta, os.path.dirname(name)


def expert_label(row):
    """Консенсус экспертов: 1 — кашель (good/ok), 0 — нет кашля, nan — спорно или не размечено."""
    qs = [str(row.get(f'quality_{i}')) for i in range(1, 5) if isinstance(row.get(f'quality_{i}'), str)]
    if not qs:
        return np.nan
    good = sum(q in ('good', 'ok') for q in qs)
    none = sum(q == 'no_cough' for q in qs)
    if good > len(qs) / 2:
        return 1
    if none > len(qs) / 2:
        return 0
    return np.nan


def decode(path):
    cmd = ['ffmpeg', '-loglevel', 'error', '-i', path, '-f', 'f32le', '-ac', '1', '-ar', str(audio.SR), '-t', '30', '-']
    out = subprocess.run(cmd, capture_output=True, timeout=60).stdout
    return np.frombuffer(out, dtype=np.float32)


def process(args):
    uuid, path = args
    try:
        x = decode(path)
        if len(x) < audio.SR:
            return uuid, None
        x = audio.remove_dc(x)
        events, info = audio.find_events(x)
        events = [ev for ev in events if int(ev.t1 * audio.SR) - int(ev.t0 * audio.SR) >= int(0.06 * audio.SR)]
        rows = []
        if events:
            f1 = audio.event_matrix(x, events, info, 1)  # версия 1: как у модели до декабря 2026
            f2 = audio.event_matrix(x, events, info, 2)  # версия 2: с выравниванием громкости
            rows = [(ev.t0, ev.t1, ev.peak, a, b) for ev, a, b in zip(events, f1, f2)]
        return uuid, {'events': rows, 'info': info}
    except Exception as e:  # noqa: BLE001
        return uuid, None


def main():
    os.makedirs(EXTRACT, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    z = zipfile.ZipFile(ZIP)
    meta, prefix = read_meta(z)
    meta['gold'] = meta.apply(expert_label, axis=1)
    has_expert = meta[[c for c in meta.columns if c.startswith('quality_')]].notna().any(axis=1)
    gold = meta[has_expert & meta.gold.notna()].copy()
    gold['set'] = 'gold'
    gold['label'] = gold.gold.astype(int)
    rest = meta[~has_expert].copy()
    pos = rest[rest.cough_detected >= 0.9]
    neg = rest[rest.cough_detected <= 0.1]
    pos = pos.sample(min(MAX_PER_CLASS, len(pos)), random_state=1)
    neg = neg.sample(min(MAX_PER_CLASS, len(neg)), random_state=1)
    pos = pos.assign(set='proxy', label=1)
    neg = neg.assign(set='proxy', label=0)
    sel = pd.concat([gold, pos, neg], ignore_index=True)
    print(f'золотой набор: {len(gold)} (кашель {int(gold.label.sum())}, не кашель {int((gold.label == 0).sum())}); приближённый: кашель {len(pos)}, не кашель {len(neg)}')

    names = {os.path.basename(n): n for n in z.namelist() if n.endswith(('.webm', '.ogg', '.wav'))}
    by_uuid = {}
    for b, n in names.items():
        by_uuid[os.path.splitext(b)[0]] = n
    tasks = []
    for u in sel.uuid:
        n = by_uuid.get(u)
        if not n:
            continue
        dst = os.path.join(EXTRACT, os.path.basename(n))
        if not os.path.exists(dst):
            with z.open(n) as src, open(dst, 'wb') as out:
                out.write(src.read())
        tasks.append((u, dst))
    print('файлов к обработке:', len(tasks), flush=True)

    # на macOS fork вместе с numpy/Accelerate может зависнуть, поэтому spawn
    ctx = get_context('spawn')
    res = []
    with ctx.Pool(max(1, (os.cpu_count() or 4) - 1)) as pool:
        for i, r in enumerate(pool.imap_unordered(process, tasks, chunksize=20), 1):
            res.append(r)
            if i % 500 == 0:
                print(f'обработано {i} из {len(tasks)}', flush=True)

    ev_rows, ev_rows2, ev_meta, rec_rows = [], [], [], []
    lab = sel.set_index('uuid')
    for uuid, r in sorted(res, key=lambda t: t[0]):  # фиксированный порядок: результат не зависит от порядка процессов
        if r is None:
            continue
        row = lab.loc[uuid]
        rec_rows.append({'uuid': uuid, 'set': row.set, 'label': int(row.label), 'n_events': len(r['events']), 'snr_db': r['info']['snr_db'], 'duration_s': r['info']['duration_s'], 'cough_detected': row.get('cough_detected')})
        for k, (t0, t1, peak, f, f2) in enumerate(r['events']):
            ev_rows.append(f)
            ev_rows2.append(f2)
            ev_meta.append((uuid, k, t0, t1, peak))
    X = np.vstack(ev_rows)
    np.save(os.path.join(OUT, 'cough_X_v2.npy'), np.vstack(ev_rows2))
    meta_ev = pd.DataFrame(ev_meta, columns=['uuid', 'k', 't0', 't1', 'peak'])
    rec = pd.DataFrame(rec_rows)
    meta_ev = meta_ev.merge(rec[['uuid', 'set', 'label']], on='uuid')
    np.save(os.path.join(OUT, 'cough_X.npy'), X)
    meta_ev.to_csv(os.path.join(OUT, 'cough_events.csv'), index=False)
    rec.to_csv(os.path.join(OUT, 'cough_records.csv'), index=False)
    print('событий:', len(meta_ev), 'записей:', len(rec), 'признаков:', X.shape[1])
    print(rec.groupby(['set', 'label']).agg(n=('uuid', 'count'), events=('n_events', 'mean')))


if __name__ == '__main__':
    main()
