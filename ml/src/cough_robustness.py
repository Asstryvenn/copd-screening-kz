"""Устойчивость детектора кашля к условиям записи (задача A), через тот же audio.analyze(), что и сервер.

Берём участников Coswara из неизменяемой test-части (ml/splits/coswara_participants.csv):
кашель (cough-heavy) — положительные; счёт вслух (counting-normal) и глубокое дыхание (breathing-deep) — отрицательные.
Меняем условия записи:
- усиление (тихий/громкий микрофон): 0,05; 0,2; 1; 3 (с обрезкой до ±1);
- шум: белый и звуки ESC-50 (дождь, пылесос, клавиатура; ESC-50 CC BY-NC — только для проверки) при SNR 20, 10, 5 дБ;
- длина записи: первые 2 и 4 секунды.
Сравниваем модели из аргументов (по умолчанию текущий файл app/server/cough_detector.joblib и кандидат).

Запуск: .venv/bin/python src/cough_robustness.py [путь_к_модели | panns_zero ...]
Выход: reports/cough_robustness.md, reports/cough_robustness.json
"""
import glob
import json
import os
import sys

import joblib
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..'))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, '..', 'app', 'server'))
import audio  # noqa: E402
from cough_prepare import decode  # noqa: E402

RAW = os.path.join(ROOT, 'data', 'raw')
N_PART = int(os.environ.get('ROBUST_N', 150))
RNG = np.random.default_rng(2026)


def mix(x, noise, snr_db):
    if len(noise) < len(x):
        noise = np.tile(noise, int(np.ceil(len(x) / len(noise))))
    noise = noise[: len(x)]
    ps = np.mean(audio.remove_dc(x) ** 2) + 1e-12
    pn = np.mean(noise ** 2) + 1e-12
    return (x + noise * np.sqrt(ps / (pn * 10 ** (snr_db / 10)))).astype(np.float32)


class PannsZero:
    """PANNs CNN14 без дообучения: события ищет тот же audio.find_events, «кашель» = вероятность класса AudioSet Cough
    в окне 1,5 с вокруг события ≥ порога, выбранного на validation в cough_experiments.json. Только для проверки."""

    def __init__(self):
        import torch
        import cough_panns as cp
        torch.set_num_threads(4)  # бустингу хватает одного потока (OMP_NUM_THREADS=1), PANNs берёт 4
        self.torch, self.cp = torch, cp
        self.model = cp.load_model()
        rep = json.load(open(os.path.join(ROOT, 'reports', 'cough_experiments.json'), encoding='utf-8'))
        self.thr = float(rep['results']['panns_zero']['threshold'])

    def analyze(self, x):
        if len(x) / audio.SR < 1.0:
            return {'n_coughs': 0}
        x = audio.remove_dc(x)
        events, _ = audio.find_events(x)
        events = [e for e in events if e.t1 - e.t0 <= 1.5]
        if not events:
            return {'n_coughs': 0}
        with self.torch.no_grad():
            seg = np.stack([self.cp.seg_fixed(x, e.t0, e.t1) for e in events])
            p = self.model(self.torch.from_numpy(seg).float())['clipwise_output'][:, self.cp.CLASSES['cough']].numpy()
        return {'n_coughs': int((p >= self.thr).sum())}


def conditions(noises):
    yield 'исходная запись', lambda x: x
    for g in (0.05, 0.2, 3.0):
        yield f'усиление ×{g}', lambda x, g=g: np.clip(x * g, -1, 1).astype(np.float32)
    for name, nz in noises.items():
        for snr in (20, 10, 5):
            yield f'шум «{name}», SNR {snr} дБ', lambda x, nz=nz, snr=snr: mix(x, nz, snr)
    for L in (2, 4):
        yield f'только первые {L} с', lambda x, L=L: x[: L * audio.SR]


def main(model_paths):
    sp = pd.read_csv(os.path.join(ROOT, 'splits', 'coswara_participants.csv'))
    test_ids = sorted(sp[sp.split == 'test'].participant)
    ids = list(RNG.choice(test_ids, size=min(N_PART, len(test_ids)), replace=False))
    files = {}
    for f in glob.glob(os.path.join(RAW, 'coswara', 'extracted', '*', '*', '*.wav')):
        pid, kind = f.split(os.sep)[-2], os.path.splitext(os.path.basename(f))[0]
        if pid in ids and kind in ('cough-heavy', 'counting-normal', 'breathing-deep'):
            files[(pid, kind)] = f
    clips = []
    for (pid, kind), f in sorted(files.items()):
        x = decode(f)
        if len(x) >= audio.SR:
            clips.append((pid, kind, int(kind.startswith('cough')), x))
    esc = {'дождь': 'rain', 'пылесос': 'vacuum_cleaner', 'клавиатура': 'keyboard_typing'}
    meta = pd.read_csv(os.path.join(RAW, 'esc50', 'esc50.csv'))
    noises = {'белый': RNG.normal(0, 0.1, 30 * audio.SR).astype(np.float32)}
    for ru, cat in esc.items():
        fs = meta[meta.category == cat].filename.tolist()[:8]
        noises[ru] = np.concatenate([decode(os.path.join(RAW, 'esc50', 'audio', f)) for f in fs])
    models = {os.path.basename(p): (PannsZero() if p == 'panns_zero' else joblib.load(p)) for p in model_paths}
    rows = []
    for cname, fn in conditions(noises):
        for mname, m in models.items():
            audio._model = None if isinstance(m, PannsZero) else m  # analyze() берёт модель отсюда
            run = m.analyze if isinstance(m, PannsZero) else audio.analyze
            for pid, kind, y, x in clips:
                r = run(fn(x))
                rows.append({'condition': cname, 'model': mname, 'kind': kind, 'y': y, 'n': r['n_coughs'], 'found': int(r['n_coughs'] > 0)})
        print('готово:', cname, flush=True)
    audio._model = None
    d = pd.DataFrame(rows)
    tab = d.groupby(['condition', 'model', 'kind']).found.mean().unstack('kind')
    order = [c for c, _ in conditions(noises)]
    out = {'n_participants': len(ids), 'n_clips': len(clips), 'table': {f'{c}|{m}': v for (c, m), v in tab.to_dict('index').items()}}
    with open(os.path.join(ROOT, 'reports', 'cough_robustness.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    L = ['# Устойчивость детектора кашля к условиям записи\n',
         f'*Создан `ml/src/cough_robustness.py`. Coswara, test-участники ({len(ids)} человек, {len(clips)} записей). Доля записей, где найден хотя бы один кашель. '
         'Для кашля это чувствительность, для речи и дыхания — ложные срабатывания. Через тот же `audio.analyze()`, что и сервер.*\n',
         '| Условие | Модель | Кашель найден (чувств.) | Речь: ложно | Дыхание: ложно |', '|---|---|---|---|---|']
    for c in order:
        for m in models:
            if (c, m) in tab.index:
                r = tab.loc[(c, m)]
                L.append(f"| {c} | {m} | {r.get('cough-heavy', np.nan) * 100:.0f}% | {r.get('counting-normal', np.nan) * 100:.0f}% | {r.get('breathing-deep', np.nan) * 100:.0f}% |")
    with open(os.path.join(ROOT, 'reports', 'cough_robustness.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(L) + '\n')
    print('\n'.join(L))


if __name__ == '__main__':
    default = [os.path.join(ROOT, '..', 'app', 'server', 'cough_detector.joblib')]
    main(sys.argv[1:] or default)
