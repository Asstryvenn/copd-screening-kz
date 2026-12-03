"""Сборка файла детектора кашля для приложения из уже проверенной конфигурации.

Зачем отдельно: приложение закрепляет numpy==1.26.4 (requirements.txt), а файл joblib, сохранённый под
numpy 2.x, там не загружается (проверено: ValueError про PCG64). Поэтому модель для выпуска
переобучается этим скриптом в окружении с теми же версиями, что у сервера:

    /usr/bin/python3.11 -m venv /tmp/venv_app
    /tmp/venv_app/bin/pip install numpy==1.26.4 scikit-learn==1.6.1 scipy==1.13.1 pandas==2.2.3 joblib
    /tmp/venv_app/bin/python src/export_cough_model.py hgb_v2_proxy_cos

Данные, разбиение, seed и параметры те же, что в cough_experiments.py; порог берётся из
reports/cough_experiments.json (выбран там на validation). Метрики в файле — из того же отчёта.
Выход: data/processed/models/release_<имя>.joblib
"""
import json
import os
import platform
import sys

import joblib
import numpy as np
import sklearn

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cough_experiments as ce  # noqa: E402

SPECS = {
    'hgb_proxy_cos': ('hgb', 1, 'both'),
    'hgb_v2_proxy_cos': ('hgb', 2, 'both'),
    'hgb_v2_proxy': ('hgb', 2, 'proxy'),
    'lr_feats': ('lr', 1, 'both'),
}


def main(name):
    kind, ver, data = SPECS[name]
    ev, rec, X, X2, _, _ = ce.load_all()
    rec = ce.make_splits(rec)
    ev['split'] = ev.key.map(rec.set_index('key').split)
    ev['y'] = ce.event_targets(ev, rec)
    mask = (ev.split == 'train') & (ev.y >= 0) & (ev.dataset == 'coughvid')
    if data == 'both':
        mask |= (ev.split == 'train') & (ev.y >= 0) & (ev.dataset == 'coswara')
    XX = X2 if ver == 2 else X
    fit = ce.fit_hgb if kind == 'hgb' else ce.fit_lr
    clf = fit(XX[mask.values], ev.y[mask].values)
    rep = json.load(open(os.path.join(ce.REPORTS, 'cough_experiments.json'), encoding='utf-8'))
    r = rep['results'][name]
    out = {
        'clf': clf, 'threshold': float(r['threshold']), 'feature_dim': int(XX.shape[1]), 'feature_version': ver,
        'trained': {'name': name, 'datasets': 'COUGHVID v3 proxy (CC BY 4.0)' + (' + Coswara train-участники (CC BY 4.0)' if data == 'both' else ''),
                    'events': int(mask.sum()), 'config': ce.CFG,
                    'splits': rep['info']['splits_md5'],
                    'env': {'python': platform.python_version(), 'numpy': np.__version__, 'sklearn': sklearn.__version__}},
        'metrics': {k: (None if v is None else {kk: vv for kk, vv in v.items() if kk in ('n_pos', 'n_neg', 'sens', 'spec', 'precision', 'roc_auc', 'pr_auc')})
                    for k, v in r['test'].items()},
        'note': 'Детектор отвечает только на вопрос «есть ли кашель и примерно сколько». О болезни ничего не говорит.',
    }
    os.makedirs(ce.MODELS_OUT, exist_ok=True)
    path = os.path.join(ce.MODELS_OUT, f'release_{name}.joblib')
    joblib.dump(out, path)
    # сверка с моделью из эксперимента (обучена под другой версией numpy): вероятности должны совпасть
    ref_path = os.path.join(ce.MODELS_OUT, f'{name}.joblib')
    try:
        ref = joblib.load(ref_path)
        idx = np.random.default_rng(0).choice(len(XX), 2000, replace=False)
        d = np.abs(ref['clf'].predict_proba(XX[idx])[:, 1] - clf.predict_proba(XX[idx])[:, 1]).max()
        print('макс. расхождение с моделью эксперимента:', float(d))
    except Exception as e:  # noqa: BLE001
        print('сверка с моделью эксперимента невозможна в этом окружении:', type(e).__name__)
    print('сохранено:', path, out['trained']['env'])


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'hgb_v2_proxy_cos')
