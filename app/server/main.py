"""Сервер Tynys: раздаёт приложение, анализирует запись кашля (в памяти, без сохранения звука)
и, только с согласием человека, сохраняет ответы для исследования (без имени, контактов и звука).

Запуск из корня проекта:  ml/.venv/bin/uvicorn app.server.main:app --port 8000

Что важно про приватность (проверяется тестами в app/tests/test_app.py):
- запись кашля приходит на сервер, разбирается в памяти и не сохраняется ни в базу, ни в файлы;
  исключение: формат mp4/m4a декодируется через временный файл, который удаляется сразу (см. audio.py);
- в базу попадают только проверенные поля анкеты, пересчитанный сервером риск и сводка по кашлю,
  подписанная сервером при анализе (подделать число кашлей с клиента нельзя);
- списка участников по сети нет: выгрузка только локально (python -m app.server.export_csv).
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
import weakref
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Deque, Dict, Literal, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError, model_validator

from . import audio
from . import risk as risk_model

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'web'
# Демо-режим (TYNYS_DEMO=1 или запуск на Vercel): ответы проверяются, но в базу ничего не пишется.
# Публичная демонстрация не должна собирать данные участников (и хранить их вне Казахстана).
DEMO = os.environ.get('TYNYS_DEMO') == '1' or bool(os.environ.get('VERCEL'))
DATA_DIR = Path(os.environ.get('TYNYS_DATA_DIR', ROOT / 'data'))
if not DEMO:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / 'submissions.sqlite3'
MAX_AUDIO_BYTES = 6 * 1024 * 1024
MAX_JSON_BYTES = 16 * 1024
MAX_PARALLEL_ANALYSES = int(os.environ.get('TYNYS_MAX_PARALLEL_ANALYSES', '2'))
ANALYSIS_QUEUE_WAIT_S = 10
COUGH_TOKEN_TTL_S = 2 * 3600
# Ключ подписи результатов анализа. Если не задан, создаётся на время работы сервера
# (после перезапуска старые результаты анализа сохранить уже нельзя, нужно записать заново).
_SECRET = (os.environ.get('TYNYS_SECRET') or secrets.token_hex(32)).encode()
# Лимиты запросов с одного адреса в минуту. За туннелем все запросы могут идти с одного адреса,
# поэтому лимиты щедрые; их можно поменять переменными окружения.
RATE_LIMITS = {
    'analyze': int(os.environ.get('TYNYS_RATE_ANALYZE_PER_MIN', '30')),
    'submit': int(os.environ.get('TYNYS_RATE_SUBMIT_PER_MIN', '20')),
}

app = FastAPI(title='Tynys', version='0.2.0', docs_url=None, redoc_url=None, openapi_url=None)
_slots_by_loop: 'weakref.WeakKeyDictionary' = weakref.WeakKeyDictionary()


def _analysis_slots() -> asyncio.Semaphore:
    # Семафор создаётся в том цикле событий, где работает сервер (важно для Python 3.9 и тестов).
    loop = asyncio.get_running_loop()
    sem = _slots_by_loop.get(loop)
    if sem is None:
        sem = _slots_by_loop[loop] = asyncio.Semaphore(MAX_PARALLEL_ANALYSES)
    return sem
_hits: Dict[tuple, Deque[float]] = defaultdict(deque)


def err(status: int, code: str, message: str) -> HTTPException:
    """Ошибка с машинным кодом (по нему приложение показывает текст на нужном языке)."""
    return HTTPException(status, detail={'code': code, 'message': message})


def rate_limit(request: Request, kind: str) -> None:
    limit = RATE_LIMITS[kind]
    if limit <= 0:
        return
    key = (kind, request.client.host if request.client else '?')
    now = time.monotonic()
    if len(_hits) > 10000:  # не даём словарю расти без конца от множества адресов
        for k in [k for k, q in _hits.items() if not q or now - q[-1] > 60]:
            del _hits[k]
    q = _hits[key]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= limit:
        raise err(429, 'rate_limited', 'Слишком много запросов. Подождите минуту.')
    q.append(now)


async def read_body_limited(request: Request, limit: int) -> bytes:
    """Читает тело запроса, но не больше limit байт (не держим в памяти огромные запросы)."""
    cl = request.headers.get('content-length')
    if cl is not None:
        try:
            if int(cl) > limit:
                raise err(413, 'too_large', 'Запрос слишком большой')
        except ValueError:
            raise err(400, 'bad_request', 'Неверный заголовок Content-Length')
    buf = bytearray()
    async for chunk in request.stream():
        buf += chunk
        if len(buf) > limit:
            raise err(413, 'too_large', 'Запрос слишком большой')
    return bytes(buf)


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
    resp.headers['Permissions-Policy'] = 'microphone=(self), camera=(), geolocation=()'
    resp.headers['Content-Security-Policy'] = "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; connect-src 'self'; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    if request.url.path.startswith('/api/'):
        resp.headers['Cache-Control'] = 'no-store'
    elif request.url.path in ('/', '/index.html', '/sw.js', '/model.json'):
        resp.headers['Cache-Control'] = 'no-cache'
    return resp


@app.get('/api/health')
def health():
    m = risk_model.load_model()
    return {'ok': True, 'detector': 'model' if audio.load_detector() else 'energy-heuristic', 'model_version': m['version'], 'demo': DEMO, 'time': int(time.time())}


# ---------- подпись результата анализа ----------
def _cough_payload(j: Dict[str, Any]) -> Dict[str, Any]:
    s = j.get('summary') or {}
    raw = {
        'n_coughs': j['n_coughs'], 'duration_s': round(j['duration_s'], 2), 'quality': j['quality'],
        'features': {k: s.get(k) for k in ('mean_duration_s', 'mean_prob', 'snr_db', 'clipping', 'detector')},
    }
    return CoughSummary.model_validate(raw).model_dump()  # тот же нормализованный вид, что и при проверке


def _sign(payload: Dict[str, Any], issued: int, nonce: Optional[str] = None) -> str:
    """Подпись: время выдачи, случайная часть (у каждой записи своя, даже если сводки совпали) и HMAC."""
    nonce = nonce or secrets.token_hex(8)
    msg = json.dumps({'p': payload, 't': issued, 'n': nonce}, sort_keys=True, separators=(',', ':')).encode()
    return f'{issued}.{nonce}.' + hmac.new(_SECRET, msg, hashlib.sha256).hexdigest()


_used_tokens: Dict[str, float] = {}  # подпись -> когда использована (одна запись = одно сохранение)


def _consume_token(token: str) -> bool:
    """Отмечает подпись использованной. False, если её уже использовали (повторная отправка той же записи)."""
    now = time.time()
    if len(_used_tokens) > 10000:
        for k in [k for k, ts in _used_tokens.items() if now - ts > COUGH_TOKEN_TTL_S]:
            del _used_tokens[k]
    if token in _used_tokens:
        return False
    _used_tokens[token] = now
    return True


def _verify(payload: Dict[str, Any], token: str) -> bool:
    try:
        issued_s, nonce, _ = token.split('.')
        issued = int(issued_s)
    except (ValueError, AttributeError):
        return False
    if not re.fullmatch(r'[0-9a-f]{16}', nonce) or not (0 <= time.time() - issued <= COUGH_TOKEN_TTL_S):
        return False
    return hmac.compare_digest(_sign(payload, issued, nonce), token)


@app.post('/api/cough/analyze')
async def cough_analyze(request: Request):
    """Принимает запись, считает кашель и ничего не сохраняет. Тяжёлая работа идёт в отдельном потоке,
    одновременно не больше MAX_PARALLEL_ANALYSES разборов."""
    rate_limit(request, 'analyze')
    body = await read_body_limited(request, MAX_AUDIO_BYTES)
    if not body:
        raise err(400, 'empty', 'Пустая запись')
    slots = _analysis_slots()
    try:
        await asyncio.wait_for(slots.acquire(), timeout=ANALYSIS_QUEUE_WAIT_S)
    except asyncio.TimeoutError:
        raise err(503, 'busy', 'Сервер занят, попробуйте через минуту')
    try:
        j = await run_in_threadpool(lambda: audio.analyze(audio.decode_audio(body)))
    except ValueError as e:
        raise err(400, 'bad_audio', str(e))
    finally:
        slots.release()
        del body
    if j['ok']:
        p = _cough_payload(j)
        j['saved_summary'] = p
        j['token'] = _sign(p, int(time.time()))
    return j


# ---------- сохранение для исследования (только с согласием) ----------
CODE_RE = re.compile(r'^[A-Za-z0-9_-]{1,24}$')
LOOKS_LIKE_ID_RE = re.compile(r'^[0-9_-]{10,}$')


class Answers(BaseModel):
    """Ответы анкеты. Лишние поля (например, имя или телефон) отбрасываются."""
    # Строка "55" приводится к числу до сохранения (так присылала старая версия приложения);
    # true/false, NaN, бесконечность и дробный возраст отклоняются.
    model_config = ConfigDict(extra='ignore')
    age: int = Field(ge=18, le=100)
    sex: Literal['m', 'f']
    heightCm: float = Field(ge=120, le=220)
    weightKg: float = Field(ge=30, le=250)
    smoking: Literal['current', 'former', 'never']
    startAge: Optional[float] = Field(default=None, ge=8, le=100)
    cigsPerDay: Optional[float] = Field(default=None, ge=1, le=80)
    quitAge: Optional[float] = Field(default=None, ge=8, le=100)
    cough: StrictBool
    phlegm: StrictBool
    wheeze: StrictBool
    dyspnea: StrictBool
    asthma: StrictBool
    dust: Literal['0', '5', '15', '30']
    stove: StrictBool
    bronchitis: StrictBool

    @model_validator(mode='after')
    def smoking_consistent(self):
        if self.smoking == 'never':
            self.startAge = self.cigsPerDay = self.quitAge = None
            return self
        if self.startAge is None or self.cigsPerDay is None or self.startAge > self.age:
            raise ValueError('smoking details')
        if self.smoking == 'former':
            if self.quitAge is None or not (self.startAge <= self.quitAge <= self.age):
                raise ValueError('quit age')
        else:
            self.quitAge = None
        return self


class CoughFeatures(BaseModel):
    model_config = ConfigDict(extra='forbid')
    mean_duration_s: Optional[float] = None
    mean_prob: Optional[float] = None
    snr_db: Optional[float] = None
    clipping: Optional[float] = None
    detector: Optional[Literal['model', 'energy-heuristic']] = None


class CoughSummary(BaseModel):
    # Типы строго заданы: браузер присылает 30 вместо 30.0, а подпись считается по нормализованному виду.
    model_config = ConfigDict(extra='forbid')
    n_coughs: int = Field(ge=0, le=100)
    duration_s: float = Field(ge=0, le=audio.MAX_SECONDS + 1)
    quality: Literal['good', 'noisy']
    features: CoughFeatures


class Submission(BaseModel):
    model_config = ConfigDict(extra='ignore')
    consent: StrictBool
    participant_code: Optional[str] = Field(default=None, max_length=24)
    answers: Answers
    cough: Optional[CoughSummary] = None
    cough_token: Optional[str] = Field(default=None, max_length=120)
    # test=True: тестовые данные (вымышленные ответы или синтезированная запись). Проверяются, но не сохраняются.
    test: StrictBool = False
    # Поля risk и model_version от клиента принимаются для совместимости, но не используются:
    # сервер считает риск сам.


@app.post('/api/submit')
async def submit(request: Request):
    rate_limit(request, 'submit')
    raw = await read_body_limited(request, MAX_JSON_BYTES)
    try:
        data = json.loads(raw)
    except ValueError:
        raise err(400, 'bad_json', 'Неверный формат запроса')
    if not isinstance(data, dict) or data.get('consent') is not True:
        raise err(400, 'consent_required', 'Нужно согласие на сохранение данных')
    code = data.get('participant_code')
    # Длинный код из одних цифр похож на телефон или ИИН: такие коды не принимаем (минимум персональных данных).
    if code not in (None, '') and (not isinstance(code, str) or not CODE_RE.match(code) or LOOKS_LIKE_ID_RE.match(code)):
        raise err(400, 'bad_code', 'Код участника: только латинские буквы, цифры, - и _ (до 24 знаков), не телефон и не ИИН')
    try:
        s = Submission.model_validate(data)
    except ValidationError as e:
        fields = sorted({'.'.join(str(p) for p in x['loc']) for x in e.errors()})
        raise HTTPException(422, detail={'code': 'invalid', 'message': 'Проверьте ответы анкеты', 'fields': fields[:20]})
    cough = None
    if s.cough is not None:
        payload = s.cough.model_dump()
        # На демо-сервере (несколько экземпляров, у каждого свой ключ) подпись может не сойтись:
        # там ничего не сохраняется, поэтому ошибку не показываем.
        if (not s.cough_token or not _verify(payload, s.cough_token)) and not DEMO:
            raise err(400, 'cough_unverified', 'Результат записи кашля устарел или изменён. Запишите кашель ещё раз или сохраните без него.')
        if not (DEMO or s.test) and not _consume_token(s.cough_token):
            raise err(409, 'cough_reused', 'Эта запись кашля уже сохранена. Запишите кашель ещё раз или сохраните без него.')
        cough = payload
    answers = s.answers.model_dump()
    model = risk_model.load_model()
    r = risk_model.assess(answers, model)
    risk = {'applicable': r['applicable'], 'reasons': r['reasons'], 'probability': r['probability'], 'zone': r['zone'], 'features': r['features']}
    if DEMO or s.test:
        # всё проверено так же, как при настоящем сохранении, но в базу ничего не пишется
        return {'id': None, 'stored': False, 'demo': DEMO, 'test': s.test, 'zone': r['zone'], 'applicable': r['applicable']}
    rid = 'T-' + secrets.token_hex(4).upper()
    con = db()
    try:
        with con:
            con.execute(
                'INSERT INTO submissions VALUES (?,?,?,?,?,?,?)',
                (rid, time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), s.participant_code or None,
                 json.dumps(answers, ensure_ascii=False), json.dumps(risk, ensure_ascii=False),
                 json.dumps(cough, ensure_ascii=False), model['version']),
            )
    finally:
        con.close()
    return {'id': rid, 'stored': True, 'zone': r['zone'], 'applicable': r['applicable']}


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):  # noqa: ARG001
    return JSONResponse({'detail': {'code': 'server_error', 'message': 'Ошибка сервера'}}, status_code=500)


app.mount('/', StaticFiles(directory=str(WEB), html=True), name='web')
