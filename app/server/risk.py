"""Расчёт риска на сервере: копия app/web/risk.js (совпадение проверяет app/tests/parity.js и test_app.py).

Сервер не доверяет вероятности и зоне, присланным из браузера: при сохранении он считает их сам
по проверенным ответам анкеты и той же модели (app/web/model.json).
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

MODEL_PATH = Path(__file__).resolve().parents[1] / 'web' / 'model.json'
AGE_MIN, AGE_MAX = 40, 79
BMI_MIN, BMI_MAX = 15.0, 50.0


@lru_cache(maxsize=1)
def load_model() -> Dict[str, Any]:
    return json.loads(MODEL_PATH.read_text(encoding='utf-8'))


def _clamp(x: float, lo: float, hi: float) -> float:
    return min(hi, max(lo, x))


def _bmi(a: Dict[str, Any]) -> float:
    h = float(a['heightCm']) / 100
    return float(a['weightKg']) / (h * h)


def applicability(a: Dict[str, Any]) -> Dict[str, Any]:
    reasons, warnings = [], []
    age = a.get('age')
    if age is None:
        reasons.append('age_missing')
    elif not (AGE_MIN <= float(age) < AGE_MAX + 1):
        reasons.append('age_out_of_range')
    try:
        bmi = _bmi(a)
        if not (BMI_MIN <= bmi <= BMI_MAX):
            warnings.append('bmi_clamped')
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        reasons.append('bmi_missing')
    if a.get('smoking') not in ('current', 'former', 'never'):
        reasons.append('smoking_missing')
    return {'ok': not reasons, 'reasons': reasons, 'warnings': warnings}


def to_features(a: Dict[str, Any]) -> Dict[str, float]:
    status = a.get('smoking')
    pack = 0.0
    if status == 'current':
        pack = (float(a['age']) - float(a['startAge'])) * (float(a['cigsPerDay']) / 20)
    elif status == 'former':
        pack = (float(a['quitAge']) - float(a['startAge'])) * (float(a['cigsPerDay']) / 20)
    b = lambda k: 1.0 if a.get(k) else 0.0  # noqa: E731
    return {
        'age': _clamp(float(a['age']), AGE_MIN, AGE_MAX),
        'male': 1.0 if a.get('sex') == 'm' else 0.0,
        'smoke_current': 1.0 if status == 'current' else 0.0,
        'smoke_former': 1.0 if status == 'former' else 0.0,
        'pack_years': _clamp(pack, 0, 100),
        'cough': b('cough'), 'phlegm': b('phlegm'), 'wheeze': b('wheeze'), 'dyspnea': b('dyspnea'), 'asthma': b('asthma'),
        'bmi': _clamp(_bmi(a), BMI_MIN, BMI_MAX),
    }


def score(model: Dict[str, Any], feats: Dict[str, float]) -> float:
    z = model['intercept']
    for f in model['features']:
        z += f['coef'] * (feats[f['name']] - f['mean']) / f['scale']
    p = 1 / (1 + math.exp(-z))
    cal = model.get('calibration')
    if cal and cal.get('type') == 'platt':
        p = 1 / (1 + math.exp(-(cal['a'] * z + cal['b'])))
    return p


def zone(model: Dict[str, Any], p: float) -> str:
    if p < model['thresholds']['low_max']:
        return 'low'
    if p >= model['thresholds']['high_min']:
        return 'high'
    return 'medium'


def assess(a: Dict[str, Any], model: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    model = model or load_model()
    app = applicability(a)
    if not app['ok']:
        return {'applicable': False, 'reasons': app['reasons'], 'warnings': app['warnings'], 'probability': None, 'zone': None, 'features': None}
    feats = to_features(a)
    p = score(model, feats)
    return {'applicable': True, 'reasons': [], 'warnings': app['warnings'], 'probability': p, 'zone': zone(model, p), 'features': feats}
