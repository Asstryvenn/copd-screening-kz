"""Эмбеддинги предобученной модели PANNs CNN14 (16 кГц) для тех же звуковых событий.

Модель: Kong et al., PANNs (2020). Веса Cnn14_16k_mAP=0.438.pth, Zenodo 3987831, лицензия CC BY 4.0
(md5 362fc5ff18f1d6ad2f6d464b45893f2c); код panns_inference (MIT). Обучена на AudioSet (YouTube),
в её 527 классах есть «Cough», «Speech», «Breathing», «Snoring», «Throat clearing», «Sneeze».

Для каждого события из data/processed (те же t0, t1, что у текущего детектора) берём отрезок,
дополняем до 1 с (по центру), считаем эмбеддинг 2048 и вероятности нескольких классов AudioSet.
Это проверка «нужен ли тяжёлый энкодер», а не готовая модель для приложения.

Запуск: .venv/bin/python src/cough_panns.py [набор ...]   (наборы: coughvid coswara cough_copd esc50 epfl)
Нужен файл весов: data/models/Cnn14_16k_mAP=0.438.pth (скачать: scripts/download_parallel.py, см. ml/EXPERIMENTS.md)
"""
import os
import sys
import time

import numpy as np
import pandas as pd
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..')
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, '..', 'app', 'server'))
import audio  # noqa: E402
from cough_prepare import decode  # noqa: E402

PROC = os.path.join(ROOT, 'data', 'processed')
WEIGHTS = os.path.join(ROOT, 'data', 'models', 'Cnn14_16k_mAP=0.438.pth')
CLASSES = {'speech': 0, 'breathing': 41, 'snoring': 43, 'cough': 47, 'throat_clearing': 48, 'sneeze': 49}
WIN = int(1.5 * audio.SR)  # окно 1,5 с (самые длинные кашлевые события у нас до 1,5 с)


def load_model():
    from panns_inference.models import Cnn14
    m = Cnn14(sample_rate=16000, window_size=512, hop_size=160, mel_bins=64, fmin=50, fmax=8000, classes_num=527)
    ck = torch.load(WEIGHTS, map_location='cpu', weights_only=False)
    m.load_state_dict(ck['model'])
    m.eval()
    return m


def seg_fixed(x, t0, t1):
    """Окно фиксированной длины WIN по центру события: реальный звук вокруг, нули только у краёв файла."""
    c = int((t0 + t1) / 2 * audio.SR)
    a = c - WIN // 2
    s = x[max(0, a): max(0, a) + WIN]
    if a < 0:
        s = np.concatenate([np.zeros(-a, np.float32), x[:WIN + a]])
    if len(s) < WIN:
        s = np.pad(s, (0, WIN - len(s)))
    return s


def paths(name):
    if name == 'coughvid':
        ev = pd.read_csv(os.path.join(PROC, 'cough_events.csv'))
        ext = os.path.join(ROOT, 'data', 'raw', 'coughvid', 'extracted')
        files = {os.path.splitext(f)[0]: os.path.join(ext, f) for f in os.listdir(ext)}
        ev['rid'] = ev.uuid
        return ev, files
    ev = pd.read_csv(os.path.join(PROC, f'ext_{name}_events.csv'))
    from cough_external import SETS
    files = {r['rid']: r['path'] for r in SETS[name]()}
    return ev, files


@torch.no_grad()
def run(name, model, bs=64):
    ev, files = paths(name)
    emb = np.zeros((len(ev), 2048), np.float16)
    probs = np.zeros((len(ev), len(CLASSES)), np.float32)
    idx = list(CLASSES.values())
    t_start, n_seg = time.time(), 0
    batch, where = [], []

    def flush():
        nonlocal batch, where, n_seg
        if not batch:
            return
        out = model(torch.from_numpy(np.stack(batch)).float())
        emb[where] = out['embedding'].numpy().astype(np.float16)
        probs[where] = out['clipwise_output'][:, idx].numpy()
        n_seg += len(batch)
        batch, where = [], []

    for rid, g in ev.groupby('rid', sort=False):
        x = decode(files[rid])
        for i, r in zip(g.index.values, g.itertuples()):
            batch.append(seg_fixed(x, r.t0, r.t1))
            where.append(i)
            if len(batch) >= bs:
                flush()
    flush()
    dt = time.time() - t_start
    np.save(os.path.join(PROC, f'panns_{name}_emb.npy'), emb)
    np.save(os.path.join(PROC, f'panns_{name}_probs.npy'), probs)
    print(f'{name}: {n_seg} событий за {dt:.0f} с ({1000 * dt / max(1, n_seg):.1f} мс на событие вместе с декодированием)', flush=True)


if __name__ == '__main__':
    torch.set_num_threads(os.cpu_count() or 4)
    m = load_model()
    for n in (sys.argv[1:] or ['coughvid', 'coswara', 'cough_copd', 'esc50', 'epfl']):
        run(n, m)
