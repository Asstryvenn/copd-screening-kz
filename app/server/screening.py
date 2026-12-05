"""Массовые осмотры: ссылка или QR на цех или смену, обезличенные талоны, отметка спирометрии.

Как работает:
- медработник (вошедший в аккаунт) создаёт осмотр «Цех 3, смена А» и получает ссылку с токеном;
- работник открывает ссылку без регистрации, проходит анкету и запись кашля, даёт согласие
  и получает талон вида TYN-482. Ни ФИО, ни телефона в базе нет;
- риск пересчитывается на сервере по той же модели (model.json), что и в браузере, поэтому зону нельзя подменить;
- модель обучена на 40–79 годах: вне диапазона зона не выдаётся (zone = NULL, reason = age_out_of_range);
- медработник видит коды жёлтой и красной зон (и талоны без зоны) для направления на спирометрию и отмечает результат
  «FEV1/FVC после бронхолитика < 0,70: да или нет». Это метки для будущего обучения на своих данных.

Это оценка риска и сортировка, а не диагноз. Пороги зон берутся из model.json и должны быть согласованы с врачом.
"""
from __future__ import annotations

import json
import math
import re
import secrets
import time
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .accounts import db, require_doctor

router = APIRouter(prefix='/api')
MODEL_PATH = Path(__file__).resolve().parents[1] / 'web' / 'model.json'
MIN_COUGHS = 3
MAX_TICKETS = 5000          # на один осмотр
SUBMITS_PER_MINUTE = 60     # на одну ссылку, от случайных повторов и перебора
ZONES = ('low', 'medium', 'high')
# Модель обучена на людях 40–79 лет. Вне диапазона зону не выдаём (как applicability в app/web/risk.js).
AGE_MIN, AGE_MAX = 40, 79

SCHEMA = """
CREATE TABLE IF NOT EXISTS campaigns (
  id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, name TEXT NOT NULL, token TEXT UNIQUE NOT NULL,
  created_at INTEGER, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS tickets (
  campaign_id TEXT NOT NULL, code TEXT NOT NULL, created_at INTEGER, consent_at INTEGER,
  zone TEXT, probability REAL, model_version TEXT, answers_json TEXT, cough_json TEXT,
  spiro_low_ratio INTEGER, spiro_at INTEGER,
  PRIMARY KEY (campaign_id, code));
"""
_ready = False


def sdb():
    global _ready
    con = db()
    if not _ready:
        con.executescript(SCHEMA)
        _ready = True
    return con


# ---------- модель риска (повторяет app/web/risk.js) ----------
_model: Optional[dict] = None


def model() -> dict:
    global _model
    if _model is None:
        _model = json.loads(MODEL_PATH.read_text(encoding='utf-8'))
    return _model


def _num(a: dict, k: str) -> float:
    try:
        v = float(a.get(k))
    except (TypeError, ValueError):
        return float('nan')
    return v if math.isfinite(v) else float('nan')


def validate_answers(a: dict) -> str:
    """Те же проверки, что в браузере (app.js validate). Пустая строка: всё верно."""
    age, h, w = _num(a, 'age'), _num(a, 'heightCm'), _num(a, 'weightKg')
    if not 18 <= age <= 100:
        return 'Возраст от 18 до 100 лет'
    if age != int(age):
        return 'Возраст нужно указать целым числом полных лет'
    if a.get('sex') not in ('m', 'f'):
        return 'Укажите пол'
    if not 120 <= h <= 220:
        return 'Рост 120–220 см'
    if not 30 <= w <= 250:
        return 'Вес 30–250 кг'
    sm = a.get('smoking')
    if sm not in ('current', 'former', 'never'):
        return 'Укажите курение'
    if sm != 'never':
        s, c = _num(a, 'startAge'), _num(a, 'cigsPerDay')
        if not 8 <= s <= age:
            return 'Возраст начала курения'
        if not 1 <= c <= 80:
            return 'Сигарет в день 1–80'
        if sm == 'former':
            q = _num(a, 'quitAge')
            if not s <= q <= age:
                return 'Возраст, когда бросили'
    for k in ('cough', 'phlegm', 'wheeze', 'dyspnea', 'asthma'):
        if not isinstance(a.get(k), bool):
            return 'Ответьте на все вопросы о дыхании'
    return ''


def applicability(a: dict) -> list[str]:
    """Причины, по которым модель неприменима. Пустой список: применима."""
    age = _num(a, 'age')
    if math.isnan(age):
        return ['age_missing']
    if age != int(age):  # возраст в полных годах: 79,5 не округляем ни вверх, ни вниз
        return ['age_not_integer']
    if age < AGE_MIN or age > AGE_MAX:
        return ['age_out_of_range']
    return []


def assess(a: dict) -> dict:
    clamp = lambda x, lo, hi: min(hi, max(lo, x))  # noqa: E731
    reasons = applicability(a)
    if reasons:
        return {'probability': None, 'zone': None, 'reason': reasons[0], 'model_version': model().get('version', '')}
    age = _num(a, 'age')
    hm = _num(a, 'heightCm') / 100
    sm = a.get('smoking')
    packs = 0.0
    if sm == 'current':
        packs = (age - _num(a, 'startAge')) * _num(a, 'cigsPerDay') / 20
    elif sm == 'former':
        packs = (_num(a, 'quitAge') - _num(a, 'startAge')) * _num(a, 'cigsPerDay') / 20
    feats = {
        'age': clamp(age, AGE_MIN, AGE_MAX),
        'male': 1 if a.get('sex') == 'm' else 0,
        'smoke_current': 1 if sm == 'current' else 0,
        'smoke_former': 1 if sm == 'former' else 0,
        'pack_years': clamp(packs, 0, 100),
        'cough': 1 if a.get('cough') else 0,
        'phlegm': 1 if a.get('phlegm') else 0,
        'wheeze': 1 if a.get('wheeze') else 0,
        'dyspnea': 1 if a.get('dyspnea') else 0,
        'asthma': 1 if a.get('asthma') else 0,
        'bmi': clamp(_num(a, 'weightKg') / (hm * hm), 15, 50),
    }
    m = model()
    z = m['intercept'] + sum(f['coef'] * (feats[f['name']] - f['mean']) / f['scale'] for f in m['features'])
    cal = m.get('calibration') or {}
    zz = cal['a'] * z + cal['b'] if cal.get('type') == 'platt' else z
    p = 1 / (1 + math.exp(-zz))
    t = m['thresholds']
    zone = 'low' if p < t['low_max'] else 'high' if p >= t['high_min'] else 'medium'
    return {'probability': p, 'zone': zone, 'reason': None, 'model_version': m.get('version', '')}


# ---------- публичная часть: работник по ссылке ----------
TOKEN_RE = re.compile(r'^[A-Za-z0-9_-]{8,40}$')
ALLOWED = {'age', 'sex', 'heightCm', 'weightKg', 'smoking', 'startAge', 'cigsPerDay', 'quitAge', 'cough', 'phlegm', 'wheeze', 'dyspnea', 'asthma', 'dust', 'stove', 'bronchitis'}
QUALITY = {'good', 'noisy', 'too_few', 'no_cough', 'no_events', 'too_quiet', 'too_short'}
_hits: dict[str, list[float]] = {}


def _campaign_by_token(con, token: str):
    if not TOKEN_RE.match(token or ''):
        raise HTTPException(404, 'Ссылка на осмотр не найдена')
    row = con.execute('SELECT * FROM campaigns WHERE token = ?', (token,)).fetchone()
    if not row:
        raise HTTPException(404, 'Ссылка на осмотр не найдена')
    return row


@router.get('/screen/{token}')
def screen_info(token: str):
    con = sdb()
    try:
        c = _campaign_by_token(con, token)
    finally:
        con.close()
    return {'name': c['name'], 'active': bool(c['active']), 'min_coughs': MIN_COUGHS}


class CoughSummary(BaseModel):
    n_coughs: int = Field(ge=0, le=100)
    quality: str = Field(max_length=20)
    snr_db: Optional[float] = Field(default=None, ge=-50, le=150)
    noise_dbfs: Optional[float] = Field(default=None, ge=-150, le=10)
    noisy_room: bool = False


class ScreenSubmit(BaseModel):
    consent: bool
    answers: Dict[str, Any]
    cough: Optional[CoughSummary] = None


def _new_code(con, cid: str) -> str:
    used = {r[0] for r in con.execute('SELECT code FROM tickets WHERE campaign_id = ?', (cid,))}
    digits = 3 if len(used) < 600 else 4  # 3 цифры, пока свободных номеров много
    for _ in range(200):
        code = f'TYN-{secrets.randbelow(9 * 10 ** (digits - 1)) + 10 ** (digits - 1)}'
        if code not in used:
            return code
    raise HTTPException(503, 'Не удалось выдать номер талона, попробуйте ещё раз')


@router.post('/screen/{token}')
def screen_submit(token: str, s: ScreenSubmit):
    if not s.consent:
        raise HTTPException(400, 'Нужно согласие на обезличенное сохранение результата')
    now = time.time()
    hits = [t for t in _hits.get(token, []) if now - t < 60]
    if len(hits) >= SUBMITS_PER_MINUTE:
        raise HTTPException(429, 'Слишком много отправок. Подождите минуту.')
    _hits[token] = hits + [now]
    answers = {k: v for k, v in s.answers.items() if k in ALLOWED}
    for v in answers.values():
        if not isinstance(v, (str, int, float, bool)) or (isinstance(v, str) and len(v) > 40):
            raise HTTPException(400, 'Неверное значение в ответах')
    err = validate_answers(answers)
    if err:
        raise HTTPException(400, err)
    risk = assess(answers)
    cough = None
    if s.cough:
        if s.cough.quality not in QUALITY:
            raise HTTPException(400, 'Неверное качество записи')
        cough = s.cough.model_dump()
        cough['enough'] = cough['n_coughs'] >= MIN_COUGHS
    con = sdb()
    try:
        with con:
            c = _campaign_by_token(con, token)
            if not c['active']:
                raise HTTPException(410, 'Этот осмотр уже закрыт')
            n = con.execute('SELECT COUNT(*) FROM tickets WHERE campaign_id = ?', (c['id'],)).fetchone()[0]
            if n >= MAX_TICKETS:
                raise HTTPException(409, 'Достигнут предел талонов для этого осмотра')
            code = _new_code(con, c['id'])
            ts = int(now)
            con.execute(
                'INSERT INTO tickets (campaign_id, code, created_at, consent_at, zone, probability, model_version, answers_json, cough_json) VALUES (?,?,?,?,?,?,?,?,?)',
                (c['id'], code, ts, ts, risk['zone'], risk['probability'], risk['model_version'], json.dumps(answers, ensure_ascii=False), json.dumps(cough)),
            )
    finally:
        con.close()
    return {'code': code, 'zone': risk['zone'], 'probability': risk['probability'], 'reason': risk['reason'], 'campaign': c['name']}


# ---------- кабинет медработника ----------
class CampaignIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class CampaignPatch(BaseModel):
    active: bool


class SpiroIn(BaseModel):
    # FEV1/FVC после бронхолитика < 0,70: True = да, False = нет, None = снять отметку
    low_ratio: Optional[bool] = None


def _own(con, cid: str, user: dict):
    row = con.execute('SELECT * FROM campaigns WHERE id = ? AND owner_id = ?', (cid, user['id'])).fetchone()
    if not row:
        raise HTTPException(404, 'Осмотр не найден')
    return row


def _counts(con, cid: str) -> dict:
    # na: модель не применима (возраст вне 40–79), зона не выдана
    out = {'total': 0, 'low': 0, 'medium': 0, 'high': 0, 'na': 0, 'marked': 0, 'low_ratio_yes': 0}
    for z, n in con.execute('SELECT zone, COUNT(*) FROM tickets WHERE campaign_id = ? GROUP BY zone', (cid,)):
        out[z if z in ZONES else 'na'] += n
        out['total'] += n
    r = con.execute('SELECT COUNT(spiro_low_ratio), COALESCE(SUM(spiro_low_ratio), 0) FROM tickets WHERE campaign_id = ?', (cid,)).fetchone()
    out['marked'], out['low_ratio_yes'] = r[0], r[1]
    return out


def _campaign_out(con, c) -> dict:
    return {'id': c['id'], 'name': c['name'], 'token': c['token'], 'created_at': c['created_at'], 'active': bool(c['active']), 'counts': _counts(con, c['id'])}


@router.post('/campaigns')
def campaign_create(body: CampaignIn, user: dict = Depends(require_doctor)):
    name = ' '.join(body.name.split())
    if not name:
        raise HTTPException(400, 'Укажите название цеха или смены')
    cid = 'C-' + secrets.token_hex(6)
    con = sdb()
    try:
        from . import billing
        from .accounts import is_admin
        active = con.execute('SELECT COUNT(*) FROM campaigns WHERE owner_id = ? AND active = 1', (user['id'],)).fetchone()[0]
        billing.campaigns_allowed(user['id'], active, is_admin(user['id'], user['email']))
        with con:
            con.execute('INSERT INTO campaigns (id, owner_id, name, token, created_at, active) VALUES (?,?,?,?,?,1)', (cid, user['id'], name, secrets.token_urlsafe(9), int(time.time())))
        return _campaign_out(con, _own(con, cid, user))
    finally:
        con.close()


@router.get('/campaigns')
def campaign_list(user: dict = Depends(require_doctor)):
    con = sdb()
    try:
        rows = con.execute('SELECT * FROM campaigns WHERE owner_id = ? ORDER BY created_at DESC', (user['id'],)).fetchall()
        return {'campaigns': [_campaign_out(con, c) for c in rows]}
    finally:
        con.close()


@router.get('/campaigns/{cid}')
def campaign_get(cid: str, all: bool = False, user: dict = Depends(require_doctor)):  # noqa: A002
    """По умолчанию жёлтая и красная зоны (им нужна спирометрия) и талоны без зоны
    (модель не применима для возраста, решает медработник). all=1: все талоны."""
    con = sdb()
    try:
        c = _own(con, cid, user)
        zones = ZONES if all else ('medium', 'high')
        rows = con.execute(
            f'SELECT code, zone, created_at, spiro_low_ratio, cough_json FROM tickets WHERE campaign_id = ? AND (zone IN ({",".join("?" * len(zones))}) OR zone IS NULL) '
            "ORDER BY CASE WHEN zone = 'high' THEN 0 WHEN zone = 'medium' THEN 1 WHEN zone IS NULL THEN 2 ELSE 3 END, created_at",
            (cid, *zones),
        ).fetchall()
        out = _campaign_out(con, c)
        out['tickets'] = [
            {
                'code': r['code'], 'zone': r['zone'], 'created_at': r['created_at'],
                'low_ratio': None if r['spiro_low_ratio'] is None else bool(r['spiro_low_ratio']),
                'cough_recorded': bool(r['cough_json'] and json.loads(r['cough_json'])),
            }
            for r in rows
        ]
        return out
    finally:
        con.close()


@router.patch('/campaigns/{cid}')
def campaign_patch(cid: str, body: CampaignPatch, user: dict = Depends(require_doctor)):
    con = sdb()
    try:
        _own(con, cid, user)
        with con:
            con.execute('UPDATE campaigns SET active = ? WHERE id = ?', (1 if body.active else 0, cid))
        return _campaign_out(con, _own(con, cid, user))
    finally:
        con.close()


@router.put('/campaigns/{cid}/tickets/{code}/spiro')
def ticket_spiro(cid: str, code: str, body: SpiroIn, user: dict = Depends(require_doctor)):
    code = code.strip().upper()
    con = sdb()
    try:
        _own(con, cid, user)
        with con:
            cur = con.execute(
                'UPDATE tickets SET spiro_low_ratio = ?, spiro_at = ? WHERE campaign_id = ? AND code = ?',
                (None if body.low_ratio is None else int(body.low_ratio), None if body.low_ratio is None else int(time.time()), cid, code),
            )
        if cur.rowcount == 0:
            raise HTTPException(404, 'Талон не найден')
        return {'code': code, 'low_ratio': body.low_ratio}
    finally:
        con.close()
