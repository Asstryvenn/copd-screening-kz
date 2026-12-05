"""Сервер Tynys: раздаёт приложение, анализирует запись кашля (в памяти, без сохранения звука),
ведёт аккаунты, ночные записи и реабилитацию (accounts.py) и, только с согласием человека,
сохраняет анонимные ответы для исследования.

Запуск из корня проекта:  ml/.venv/bin/uvicorn app.server.main:app --port 8000
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import time
from pathlib import Path

import numpy as np
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

# Локальные секреты (ключи, админы, коды врачей) лежат в app/.env.local, он не попадает в git.
# Уже заданные переменные окружения важнее файла. Тесты файл не читают.
_ENV = Path(__file__).resolve().parents[1] / '.env.local'
if _ENV.exists() and not os.environ.get('TYNYS_NO_ENV_FILE'):
    for _line in _ENV.read_text(encoding='utf-8').splitlines():
        if '=' in _line and not _line.lstrip().startswith('#'):
            _k, _v = _line.split('=', 1)
            os.environ.setdefault(_k.strip(), _v.strip())

from . import accounts, admin, audio, billing, chat, notify, places, screening  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'web'
DATA_DIR = Path(os.environ.get('TYNYS_DATA_DIR', ROOT / 'data'))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / 'submissions.sqlite3'
MAX_AUDIO_BYTES = 6 * 1024 * 1024

app = FastAPI(title='Tynys', version='0.1.0', docs_url=None, redoc_url=None)


def db() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.execute(
        """CREATE TABLE IF NOT EXISTS submissions (
            id TEXT PRIMARY KEY, created_at TEXT, participant_code TEXT,
            answers_json TEXT, risk_json TEXT, cough_json TEXT, model_version TEXT)"""
    )
    return con


# ---------- защитные заголовки ----------
@app.middleware('http')
async def headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    resp.headers['X-Frame-Options'] = 'DENY'
    resp.headers['Referrer-Policy'] = 'no-referrer'
    resp.headers['Permissions-Policy'] = 'microphone=(self), camera=(), geolocation=(self)'
    resp.headers['Content-Security-Policy'] = "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data: blob:; connect-src 'self'; media-src 'self' blob:; frame-ancestors 'none'"
    return resp


@app.get('/api/health')
def health():
    return {'ok': True, 'detector': 'model' if audio.load_detector() else 'energy-heuristic', 'time': int(time.time())}


@app.post('/api/cough/analyze')
async def cough_analyze(request: Request):
    """Принимает запись (WAV или другой формат при наличии ffmpeg), считает кашель, ничего не сохраняет."""
    body = await request.body()
    if not body:
        raise HTTPException(400, 'Пустая запись')
    if len(body) > MAX_AUDIO_BYTES:
        raise HTTPException(413, 'Запись слишком большая')
    try:
        x = audio.decode_audio(body)
        res = audio.analyze(x)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return check_min_coughs(res, x)


def check_min_coughs(res: dict, x) -> dict:
    """Для оценки нужно минимум 3 кашля; добавляем уровень фона (дБ от полной шкалы) для подсказки про шум."""
    n = res.get('n_coughs', 0)
    res['min_coughs'] = screening.MIN_COUGHS
    res['enough_coughs'] = n >= screening.MIN_COUGHS
    if len(x):
        floor = float(np.percentile(audio.rms_envelope(x), 20))
        res['noise_dbfs'] = round(20 * float(np.log10(floor + 1e-9)), 1)
    if res.get('ok') and n < screening.MIN_COUGHS:
        res['ok'] = False
        res['quality'] = 'too_few'
        res['message'] = f'Найдено {n} из {screening.MIN_COUGHS} нужных кашлей. Запишите ещё раз и покашляйте 3–5 раз с паузами.'
    return res


# ---------- сохранение для исследования (только с согласием) ----------
CODE_RE = re.compile(r'^[A-Za-z0-9_-]{0,24}$')
ALLOWED_ANSWERS = {'age', 'sex', 'heightCm', 'weightKg', 'smoking', 'startAge', 'cigsPerDay', 'quitAge', 'cough', 'phlegm', 'wheeze', 'dyspnea', 'asthma', 'dust', 'stove', 'bronchitis'}


class Submission(BaseModel):
    consent: bool
    participant_code: Optional[str] = Field(default=None, max_length=24)
    answers: Dict[str, Any]
    risk: Dict[str, Any]
    cough: Optional[Dict[str, Any]] = None
    model_version: str = Field(max_length=40)


@app.post('/api/submit')
def submit(s: Submission):
    if not s.consent:
        raise HTTPException(400, 'Нужно согласие на сохранение данных')
    if s.participant_code and not CODE_RE.match(s.participant_code):
        raise HTTPException(400, 'Код участника: только буквы, цифры, - и _')
    answers = {k: v for k, v in s.answers.items() if k in ALLOWED_ANSWERS}
    for k, v in answers.items():
        if isinstance(v, str) and len(v) > 40:
            raise HTTPException(400, 'Слишком длинное значение в ответах')
    rid = 'T-' + secrets.token_hex(3).upper()
    risk = {k: s.risk.get(k) for k in ('probability', 'zone', 'features')}
    reasons = screening.applicability(answers)
    if reasons:  # модель обучена на 40–79 годах: вне диапазона зону от браузера не храним
        risk = {'probability': None, 'zone': None, 'features': None, 'reason': reasons[0]}
    cough = None
    if s.cough:
        cough = {k: s.cough.get(k) for k in ('n_coughs', 'duration_s', 'quality', 'features')}
    con = db()
    with con:
        con.execute(
            'INSERT INTO submissions VALUES (?,?,?,?,?,?,?)',
            (rid, time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), s.participant_code or None, json.dumps(answers, ensure_ascii=False), json.dumps(risk, ensure_ascii=False), json.dumps(cough, ensure_ascii=False), s.model_version),
        )
    con.close()
    return {'id': rid}


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):  # noqa: ARG001
    return JSONResponse({'detail': 'Ошибка сервера'}, status_code=500)


app.include_router(accounts.router)
app.include_router(chat.router)
app.include_router(screening.router)
app.include_router(admin.router)
app.include_router(billing.router)
app.include_router(notify.router)
app.include_router(places.router)


@app.on_event('startup')
async def _start_reminders():
    # ежедневные напоминания о серии; в тестах выключены
    if not os.environ.get('TYNYS_NO_SCHEDULER'):
        import asyncio
        asyncio.get_running_loop().create_task(notify.scheduler())
app.mount('/', StaticFiles(directory=str(WEB), html=True), name='web')
