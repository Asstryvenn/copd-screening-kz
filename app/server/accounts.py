"""Аккаунты, ночная запись кашля и реабилитация.

Что хранится: email, хэш пароля, итоги ночей (число кашлей по часам), отметки упражнений.
Чего нет: звука. Ночная запись режется на куски по 30 секунд, каждый кусок разбирается в памяти и удаляется.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import audio

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get('TYNYS_DATA_DIR', ROOT / 'data'))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / 'accounts.sqlite3'
REHAB_PATH = Path(__file__).with_name('rehab_content.json')
SESSION_DAYS = 30
CHUNK_S = 30
MIN_JUDGE_S = 1800  # меньше получаса записи: «кашлей в час» не считаем
MAX_AUDIO_BYTES = 6 * 1024 * 1024

router = APIRouter(prefix='/api')

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, pw_salt BLOB NOT NULL, pw_hash BLOB NOT NULL,
  created_at INTEGER, consent_at INTEGER, last_check_json TEXT, prefs_json TEXT);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, created_at INTEGER, expires_at INTEGER);
CREATE TABLE IF NOT EXISTS nights (
  id TEXT PRIMARY KEY, user_id TEXT NOT NULL, started_at INTEGER, ended_at INTEGER, status TEXT,
  chunks INTEGER DEFAULT 0, quiet_chunks INTEGER DEFAULT 0, covered_s REAL DEFAULT 0, coughs INTEGER DEFAULT 0,
  hourly_json TEXT DEFAULT '[]', summary_json TEXT);
CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS doctor_codes (
  code TEXT PRIMARY KEY, label TEXT, created_by TEXT, created_at INTEGER, active INTEGER DEFAULT 1, used INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS rehab_log (
  user_id TEXT NOT NULL, day TEXT NOT NULL, item_id TEXT NOT NULL, value INTEGER, created_at INTEGER,
  PRIMARY KEY (user_id, day, item_id));
"""
_ready = False


def db() -> sqlite3.Connection:
    global _ready
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    if not _ready:
        con.executescript(SCHEMA)
        for col in ('prefs_json TEXT', "role TEXT DEFAULT 'patient'", 'profile_json TEXT', 'doctor_verified INTEGER DEFAULT 0', 'is_admin INTEGER DEFAULT 0'):  # базы, созданные до этих полей
            try:
                con.execute('ALTER TABLE users ADD COLUMN ' + col)
            except sqlite3.OperationalError:
                pass
        _ready = True
    return con


# ---------- пароли и сессии ----------
EMAIL_RE = re.compile(r'^[^@\s]{1,64}@[^@\s]{1,200}\.[^@\s]{2,}$')


def hash_pw(pw: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac('sha256', pw.encode(), salt, 600_000, dklen=32)


_fails: dict[str, list[float]] = {}


def _check_rate(key: str) -> None:
    now = time.time()
    lst = [t for t in _fails.get(key, []) if now - t < 600]
    _fails[key] = lst
    if len(lst) >= 8:
        raise HTTPException(429, 'Слишком много попыток входа. Подождите 10 минут.')


def _fail(key: str) -> None:
    _fails.setdefault(key, []).append(time.time())


def _new_session(con: sqlite3.Connection, user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    con.execute('INSERT INTO sessions VALUES (?,?,?,?)', (hashlib.sha256(token.encode()).hexdigest(), user_id, now, now + SESSION_DAYS * 86400))
    return token


def current_user(authorization: Optional[str] = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith('Bearer '):
        raise HTTPException(401, 'Нужен вход в аккаунт')
    th = hashlib.sha256(authorization[7:].strip().encode()).hexdigest()
    con = db()
    try:
        row = con.execute('SELECT u.id, u.email FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.expires_at > ?', (th, int(time.time()))).fetchone()
    finally:
        con.close()
    if not row:
        raise HTTPException(401, 'Сессия закончилась. Войдите снова.')
    return {'id': row['id'], 'email': row['email'], 'token_hash': th}


class Creds(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)
    consent: bool = False
    role: str = 'patient'  # 'patient' или 'doctor' (врач пока не проверяется, это отметка со слов человека)
    full_name: Optional[str] = Field(default=None, max_length=120)
    age: Optional[int] = None
    sex: Optional[str] = None
    doctor_code: Optional[str] = Field(default=None, max_length=64)


# ---------- проверка врачей ----------
# Врачом можно стать только по коду приглашения от клиники-партнёра (TYNYS_DOCTOR_CODES, через запятую).
# Без кода человек не попадёт в кабинет врача: сервер не отдаёт данные осмотров неподтверждённым.
def _doctor_codes() -> set:
    return {c.strip() for c in os.environ.get('TYNYS_DOCTOR_CODES', '').split(',') if c.strip()}


def _db_codes() -> set:
    con = db()
    try:
        return {r['code'] for r in con.execute('SELECT code FROM doctor_codes WHERE active = 1')}
    finally:
        con.close()


def _check_doctor_code(code: Optional[str]) -> None:
    """Код из переменной окружения или выданный админом в админ-панели."""
    codes = _doctor_codes() | _db_codes()
    if not codes:
        raise HTTPException(400, 'Регистрация врачей сейчас только по приглашению клиники-партнёра')
    if not code or not any(hmac.compare_digest(code.strip(), c) for c in codes):
        raise HTTPException(400, 'Неверный код врача. Код выдаёт клиника-партнёр.')
    con = db()
    with con:
        con.execute('UPDATE doctor_codes SET used = used + 1 WHERE code = ?', (code.strip(),))
    con.close()


def admin_emails() -> set:
    return {e.strip().lower() for e in os.environ.get('TYNYS_ADMIN_EMAILS', '').split(',') if e.strip()}


def is_admin(user_id: str, email: str) -> bool:
    if email.lower() in admin_emails():
        return True
    con = db()
    try:
        row = con.execute('SELECT is_admin FROM users WHERE id = ?', (user_id,)).fetchone()
    finally:
        con.close()
    return bool(row and row['is_admin'])


def require_admin(user: dict = Depends(current_user)) -> dict:
    if not is_admin(user['id'], user['email']):
        raise HTTPException(403, 'Раздел только для администраторов')
    return user


def require_doctor(user: dict = Depends(current_user)) -> dict:
    con = db()
    try:
        row = con.execute('SELECT role, doctor_verified FROM users WHERE id = ?', (user['id'],)).fetchone()
    finally:
        con.close()
    if (not row or row['role'] != 'doctor' or not row['doctor_verified']) and not is_admin(user['id'], user['email']):
        raise HTTPException(403, 'Раздел только для подтверждённых врачей')
    return user


AVATARS = tuple(f'a{i}' for i in range(1, 9))


def _clean_profile(full_name=None, age=None, sex=None, avatar=None) -> dict:
    """Проверяет поля профиля. Пустое значение = поле не указано."""
    out = {}
    if full_name is not None and full_name.strip():
        n = re.sub(r'\s+', ' ', full_name).strip()
        if len(n) < 2:
            raise HTTPException(400, 'Укажите имя и фамилию')
        out['full_name'] = n
    if age is not None:
        if not 14 <= age <= 110:
            raise HTTPException(400, 'Возраст: от 14 до 110 лет')
        out['age'] = age
    if sex:
        if sex not in ('m', 'f'):
            raise HTTPException(400, 'Выберите пол')
        out['sex'] = sex
    if avatar:
        if avatar not in AVATARS:
            raise HTTPException(400, 'Неизвестная аватарка')
        out['avatar'] = avatar
    return out


def _profile(raw) -> dict:
    p = {'full_name': None, 'age': None, 'sex': None, 'avatar': 'a1'}
    if raw:
        p.update(json.loads(raw))
    return p


@router.post('/auth/register')
def register(c: Creds):
    email = c.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(400, 'Проверьте email')
    if len(c.password) < 8:
        raise HTTPException(400, 'Пароль: не короче 8 символов')
    if not c.consent:
        raise HTTPException(400, 'Нужно согласие на хранение данных аккаунта')
    if c.role not in ('patient', 'doctor'):
        raise HTTPException(400, 'Выберите, кто вы: человек или врач')
    if c.role == 'doctor':
        _check_doctor_code(c.doctor_code)
    prof = _clean_profile(c.full_name, c.age, c.sex)
    salt = secrets.token_bytes(16)
    uid = 'U-' + secrets.token_hex(6)
    con = db()
    try:
        with con:
            try:
                now = int(time.time())
                con.execute('INSERT INTO users (id, email, pw_salt, pw_hash, created_at, consent_at, role, profile_json, doctor_verified) VALUES (?,?,?,?,?,?,?,?,?)', (uid, email, salt, hash_pw(c.password, salt), now, now, c.role, json.dumps(prof, ensure_ascii=False), 1 if c.role == 'doctor' else 0))
            except sqlite3.IntegrityError:
                raise HTTPException(409, 'Этот email уже зарегистрирован. Войдите.')
            token = _new_session(con, uid)
    finally:
        con.close()
    return {'token': token, 'email': email}


@router.post('/auth/login')
def login(c: Creds, request: Request):
    email = c.email.strip().lower()
    key = f'{request.client.host if request.client else "?"}|{email}'
    _check_rate(key)
    con = db()
    try:
        row = con.execute('SELECT id, pw_salt, pw_hash FROM users WHERE email = ?', (email,)).fetchone()
        salt = row['pw_salt'] if row else b'\0' * 16
        ok = hmac.compare_digest(hash_pw(c.password, salt), row['pw_hash'] if row else b'\0' * 32) and row is not None
        if not ok:
            _fail(key)
            raise HTTPException(401, 'Неверный email или пароль')
        with con:
            token = _new_session(con, row['id'])
    finally:
        con.close()
    return {'token': token, 'email': email}


@router.post('/auth/logout')
def logout(user: dict = Depends(current_user)):
    con = db()
    with con:
        con.execute('DELETE FROM sessions WHERE token_hash = ?', (user['token_hash'],))
    con.close()
    return {'ok': True}


@router.get('/me')
def me(user: dict = Depends(current_user)):
    con = db()
    try:
        u = con.execute('SELECT last_check_json, prefs_json, role, profile_json, doctor_verified FROM users WHERE id = ?', (user['id'],)).fetchone()
        n = con.execute("SELECT COUNT(*) FROM nights WHERE user_id = ? AND status = 'done'", (user['id'],)).fetchone()[0]
    finally:
        con.close()
    return {'email': user['email'], 'last_check': json.loads(u['last_check_json']) if u and u['last_check_json'] else None, 'nights': n, 'role': ('doctor' if u and u['role'] == 'doctor' and u['doctor_verified'] else 'patient'),
            'role_verified': bool(u and u['role'] == 'doctor' and u['doctor_verified']),
            'is_admin': is_admin(user['id'], user['email']), 'plan': _plan_info(user['id']), 'prefs': _prefs(u['prefs_json'] if u else None), 'profile': _profile(u['profile_json'] if u else None)}


def _plan_info(uid: str) -> dict:
    from . import billing
    pid, until = billing.user_plan(uid)
    return {'id': pid, 'until': until, 'limits': billing.plans()[pid]}


DEFAULT_PREFS = {'ai_context': False, 'research': False}


def _prefs(raw):
    p = dict(DEFAULT_PREFS)
    if raw:
        p.update({k: bool(v) for k, v in json.loads(raw).items() if k in DEFAULT_PREFS})
    return p


class Prefs(BaseModel):
    ai_context: bool = False  # можно ли передавать ИИ-чату вашу зону риска и итоги ночей
    research: bool = False    # можно ли использовать обезличенные данные для исследования


@router.put('/me/prefs')
def set_prefs(p: Prefs, user: dict = Depends(current_user)):
    con = db()
    with con:
        con.execute('UPDATE users SET prefs_json = ? WHERE id = ?', (json.dumps(p.model_dump()), user['id']))
    con.close()
    return {'prefs': p.model_dump()}


@router.get('/me/export')
def export_me(user: dict = Depends(current_user)):
    """Все данные человека одним файлом (право на копию своих данных)."""
    con = db()
    try:
        u = con.execute('SELECT email, created_at, last_check_json, prefs_json, profile_json FROM users WHERE id = ?', (user['id'],)).fetchone()
        nights = [json.loads(r['summary_json']) for r in con.execute("SELECT summary_json FROM nights WHERE user_id = ? AND status = 'done' ORDER BY started_at", (user['id'],))]
        log = [dict(r) for r in con.execute('SELECT day, item_id, value FROM rehab_log WHERE user_id = ? ORDER BY day', (user['id'],))]
    finally:
        con.close()
    return {'email': u['email'], 'created_at': u['created_at'], 'last_check': json.loads(u['last_check_json']) if u['last_check_json'] else None,
            'prefs': _prefs(u['prefs_json']), 'profile': _profile(u['profile_json']), 'nights': nights, 'rehab_log': log}


class ProfileIn(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=120)
    age: Optional[int] = None
    sex: Optional[str] = None
    avatar: Optional[str] = None


@router.put('/me/profile')
def set_profile(p: ProfileIn, user: dict = Depends(current_user)):
    con = db()
    try:
        with con:
            row = con.execute('SELECT profile_json FROM users WHERE id = ?', (user['id'],)).fetchone()
            cur = _profile(row['profile_json'] if row else None)
            cur.update(_clean_profile(p.full_name, p.age, p.sex, p.avatar))
            con.execute('UPDATE users SET profile_json = ? WHERE id = ?', (json.dumps(cur, ensure_ascii=False), user['id']))
    finally:
        con.close()
    return {'profile': cur}


class DoctorCode(BaseModel):
    code: str = Field(max_length=64)


@router.post('/me/doctor')
def become_doctor(b: DoctorCode, user: dict = Depends(current_user)):
    """Подтвердить роль врача кодом клиники для уже созданного аккаунта."""
    _check_doctor_code(b.code)
    con = db()
    with con:
        con.execute("UPDATE users SET role = 'doctor', doctor_verified = 1 WHERE id = ?", (user['id'],))
    con.close()
    return {'role': 'doctor', 'role_verified': True}


# ---------- вход через Google ----------
# Включается, только если на сервере задан GOOGLE_CLIENT_ID (OAuth-клиент из Google Cloud Console).
# Токен проверяет сам Google (tokeninfo), мы сверяем получателя (aud) и подтверждённый email.
def google_client_id() -> Optional[str]:
    return os.environ.get('GOOGLE_CLIENT_ID') or None


@router.get('/auth/config')
def auth_config():
    return {'google_client_id': google_client_id()}


class GoogleIn(BaseModel):
    credential: str = Field(max_length=4096)
    consent: bool = False
    role: str = 'patient'
    doctor_code: Optional[str] = Field(default=None, max_length=64)


def _verify_google(token: str) -> dict:
    import urllib.parse
    import urllib.request
    url = 'https://oauth2.googleapis.com/tokeninfo?' + urllib.parse.urlencode({'id_token': token})
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return json.loads(r.read())
    except Exception:
        raise HTTPException(401, 'Google не подтвердил вход')


@router.post('/auth/google')
def google_login(g: GoogleIn):
    cid = google_client_id()
    if not cid:
        raise HTTPException(503, 'Вход через Google не настроен на сервере')
    info = _verify_google(g.credential)
    if info.get('aud') != cid or str(info.get('email_verified')).lower() != 'true' or not info.get('email'):
        raise HTTPException(401, 'Google не подтвердил вход')
    email = info['email'].strip().lower()
    con = db()
    try:
        with con:
            row = con.execute('SELECT id FROM users WHERE email = ?', (email,)).fetchone()
            new = row is None
            if new:
                if not g.consent:
                    raise HTTPException(400, 'Нужно согласие на хранение данных аккаунта')
                if g.role not in ('patient', 'doctor'):
                    raise HTTPException(400, 'Выберите, кто вы: человек или врач')
                if g.role == 'doctor':
                    _check_doctor_code(g.doctor_code)
                uid = 'U-' + secrets.token_hex(6)
                salt = secrets.token_bytes(16)
                prof = _clean_profile(info.get('name'))
                now = int(time.time())
                # пароля нет: случайный хэш, войти по паролю нельзя
                con.execute('INSERT INTO users (id, email, pw_salt, pw_hash, created_at, consent_at, role, profile_json, doctor_verified) VALUES (?,?,?,?,?,?,?,?,?)', (uid, email, salt, secrets.token_bytes(32), now, now, g.role, json.dumps(prof, ensure_ascii=False), 1 if g.role == 'doctor' else 0))
            else:
                uid = row['id']
            token = _new_session(con, uid)
    finally:
        con.close()
    return {'token': token, 'email': email, 'new': new}


class CheckResult(BaseModel):
    answers: Optional[Dict[str, Any]] = None  # ответы анкеты: зону сервер считает сам, они не сохраняются
    zone: Optional[str] = None  # устарело: присланные браузером зона и вероятность игнорируются
    probability: Optional[float] = None


@router.post('/me/check')
def save_check(r: CheckResult, user: dict = Depends(current_user)):
    """Сохраняет последнюю оценку. Зону и вероятность считает сервер по ответам (та же модель, что в браузере),
    поэтому прямым запросом нельзя сохранить чужую зону или зону для возраста вне 40–79 лет."""
    from . import screening  # здесь, а не наверху: screening сам импортирует accounts
    if not r.answers or len(r.answers) > 40:
        raise HTTPException(400, 'Нужны ответы анкеты: зону риска сервер считает сам')
    err = screening.validate_answers(r.answers)
    if err:
        raise HTTPException(400, err)
    res = screening.assess(r.answers)
    if res['zone'] is None:  # модель неприменима: ничего не сохраняем, прежняя оценка остаётся как была
        return {'ok': True, 'stored': False, 'reason': res['reason']}
    con = db()
    with con:
        con.execute('UPDATE users SET last_check_json = ? WHERE id = ?', (json.dumps({'zone': res['zone'], 'probability': round(res['probability'], 4), 'at': int(time.time())}), user['id']))
    con.close()
    return {'ok': True, 'stored': True, 'zone': res['zone']}


@router.delete('/me')
def delete_me(user: dict = Depends(current_user)):
    """Полное удаление: аккаунт, сессии, ночи, отметки реабилитации."""
    con = db()
    with con:
        for t in ('rehab_log', 'nights', 'sessions'):
            con.execute(f'DELETE FROM {t} WHERE user_id = ?', (user['id'],))
        con.execute('DELETE FROM users WHERE id = ?', (user['id'],))
    con.close()
    return {'ok': True}


# ---------- ночная запись ----------
def _get_night(con: sqlite3.Connection, night_id: str, user_id: str, need_open: bool = True) -> sqlite3.Row:
    row = con.execute('SELECT * FROM nights WHERE id = ? AND user_id = ?', (night_id, user_id)).fetchone()
    if not row:
        raise HTTPException(404, 'Ночь не найдена')
    if need_open and row['status'] != 'open':
        raise HTTPException(409, 'Эта ночь уже закончена')
    return row


def _bump(hourly: list, offset_s: float, coughs: int, covered: float) -> list:
    h = int(offset_s // 3600)
    while len(hourly) <= h:
        hourly.append({'coughs': 0, 'covered_s': 0.0})
    hourly[h]['coughs'] += coughs
    hourly[h]['covered_s'] = round(hourly[h]['covered_s'] + covered, 1)
    return hourly


@router.post('/night/start')
def night_start(user: dict = Depends(current_user)):
    now = int(time.time())
    con = db()
    try:
        with con:
            con.execute("UPDATE nights SET status = 'abandoned', ended_at = ? WHERE user_id = ? AND status = 'open'", (now, user['id']))
            nid = 'N-' + secrets.token_hex(4)
            con.execute("INSERT INTO nights (id, user_id, started_at, status) VALUES (?,?,?, 'open')", (nid, user['id'], now))
    finally:
        con.close()
    return {'night_id': nid, 'chunk_s': CHUNK_S}


def _process_chunk(body: bytes, night_id: str, user_id: str, offset_s: float) -> dict:
    try:
        x = audio.decode_audio(body)
        res = audio.analyze(x)
    except ValueError as e:
        raise HTTPException(400, str(e))
    n = int(res['n_coughs'])
    dur = float(min(res['duration_s'], CHUNK_S + 1))
    con = db()
    try:
        with con:
            row = _get_night(con, night_id, user_id)
            hourly = _bump(json.loads(row['hourly_json']), offset_s, n, dur)
            con.execute('UPDATE nights SET chunks = chunks + 1, coughs = coughs + ?, covered_s = covered_s + ?, hourly_json = ? WHERE id = ?', (n, dur, json.dumps(hourly), night_id))
            total = row['coughs'] + n
    finally:
        con.close()
    return {'n_coughs': n, 'coughs_total': total}


@router.post('/night/{night_id}/chunk')
async def night_chunk(night_id: str, request: Request, offset_s: float = Query(ge=0, le=86400), user: dict = Depends(current_user)):
    body = await request.body()
    if not body:
        raise HTTPException(400, 'Пустой фрагмент')
    if len(body) > MAX_AUDIO_BYTES:
        raise HTTPException(413, 'Фрагмент слишком большой')
    return await run_in_threadpool(_process_chunk, body, night_id, user['id'], offset_s)


class Quiet(BaseModel):
    offset_s: float = Field(ge=0, le=86400)
    dur_s: float = Field(ge=0, le=CHUNK_S + 1)


@router.post('/night/{night_id}/quiet')
def night_quiet(night_id: str, q: Quiet, user: dict = Depends(current_user)):
    """Тихий фрагмент: на устройстве в нём не нашли ничего похожего на звук, на сервер он не уходил."""
    con = db()
    try:
        with con:
            row = _get_night(con, night_id, user['id'])
            hourly = _bump(json.loads(row['hourly_json']), q.offset_s, 0, q.dur_s)
            con.execute('UPDATE nights SET quiet_chunks = quiet_chunks + 1, covered_s = covered_s + ?, hourly_json = ? WHERE id = ?', (q.dur_s, json.dumps(hourly), night_id))
    finally:
        con.close()
    return {'ok': True}


@router.post('/night/{night_id}/finish')
def night_finish(night_id: str, user: dict = Depends(current_user)):
    now = int(time.time())
    con = db()
    try:
        with con:
            row = _get_night(con, night_id, user['id'])
            elapsed = max(1, now - row['started_at'])
            covered = float(row['covered_s'])
            hourly = json.loads(row['hourly_json'])
            per_hour = round(row['coughs'] / (covered / 3600), 1) if covered >= MIN_JUDGE_S else None
            peak = max(range(len(hourly)), key=lambda i: hourly[i]['coughs']) if hourly and row['coughs'] else None
            summary = {
                'id': night_id, 'started_at': row['started_at'], 'ended_at': now,
                'elapsed_s': elapsed, 'covered_s': round(covered), 'coverage': round(min(1.0, covered / elapsed), 2),
                'coughs': row['coughs'], 'per_hour': per_hour, 'peak_hour': peak, 'hourly': hourly,
                'too_short': covered < MIN_JUDGE_S, 'low_coverage': covered / elapsed < 0.7,
            }
            con.execute("UPDATE nights SET status = 'done', ended_at = ?, summary_json = ? WHERE id = ?", (now, json.dumps(summary), night_id))
    finally:
        con.close()
    return summary


@router.get('/nights')
def nights(user: dict = Depends(current_user)):
    con = db()
    try:
        rows = con.execute("SELECT summary_json FROM nights WHERE user_id = ? AND status = 'done' ORDER BY started_at DESC LIMIT 30", (user['id'],)).fetchall()
    finally:
        con.close()
    return {'nights': [json.loads(r['summary_json']) for r in rows]}


# ---------- реабилитация ----------
def _program() -> dict:
    return json.loads(REHAB_PATH.read_text(encoding='utf-8'))


@router.get('/rehab/program')
def rehab_program():
    return _program()


DAY_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


class RehabLog(BaseModel):
    day: str
    item_id: str = Field(max_length=40)
    value: Optional[int] = Field(default=None, ge=0, le=5)


@router.post('/rehab/log')
def rehab_log(r: RehabLog, user: dict = Depends(current_user)):
    prog = _program()
    ids = {i['id'] for i in prog['items']} | {i['id'] for i in prog['lessons']} | {'feeling'}
    if r.item_id not in ids:
        raise HTTPException(400, 'Неизвестное упражнение')
    from . import billing  # тариф: часть пути упражнений открыта только в Plus
    if not billing.rehab_allowed(user['id'], r.item_id, prog.get('path', [])):
        raise HTTPException(402, 'Это задание входит в Tynys Plus')
    if r.item_id == 'feeling' and not (r.value and 1 <= r.value <= 5):
        raise HTTPException(400, 'Самочувствие: число от 1 до 5')
    if not DAY_RE.match(r.day):
        raise HTTPException(400, 'Неверная дата')
    try:
        d = datetime.strptime(r.day, '%Y-%m-%d').replace(tzinfo=timezone.utc)
    except ValueError:
        raise HTTPException(400, 'Неверная дата')
    if abs((d - datetime.now(timezone.utc)).total_seconds()) > 2 * 86400:
        raise HTTPException(400, 'Дата вне допустимого диапазона')
    con = db()
    with con:
        con.execute('INSERT INTO rehab_log VALUES (?,?,?,?,?) ON CONFLICT(user_id, day, item_id) DO UPDATE SET value = CASE WHEN excluded.item_id = \'feeling\' THEN excluded.value ELSE MAX(COALESCE(rehab_log.value, 0), COALESCE(excluded.value, 0)) END, created_at = excluded.created_at', (user['id'], r.day, r.item_id, r.value, int(time.time())))
    con.close()
    return {'ok': True}


@router.get('/rehab/log')
def rehab_get(days: int = Query(default=14, ge=1, le=90), user: dict = Depends(current_user)):
    since = (datetime.now(timezone.utc) - timedelta(days=days + 1)).strftime('%Y-%m-%d')
    con = db()
    try:
        rows = con.execute('SELECT day, item_id, value FROM rehab_log WHERE user_id = ? AND day >= ? ORDER BY day', (user['id'], since)).fetchall()
    finally:
        con.close()
    return {'log': [dict(r) for r in rows]}


def _xp(prog: dict, item_id: str, value) -> int:
    if item_id == 'feeling':
        return prog['feeling_xp']
    for i in prog['items']:
        if i['id'] == item_id:
            return i['xp']
    for l in prog['lessons']:
        if l['id'] == item_id:
            return l['xp'] + 5 * int(value or 0)  # урок: базовые очки и 5 за каждый верный ответ
    return 0


def _client_day(s: Optional[str]):
    """Сегодняшний день по часам телефона (в Казахстане он уже может быть «завтра» по UTC)."""
    base = datetime.now(timezone.utc).date()
    if s and DAY_RE.match(s):
        try:
            d = datetime.strptime(s, '%Y-%m-%d').date()
            if abs((d - base).days) <= 1:
                return d
        except ValueError:
            pass
    return base


@router.get('/rehab/stats')
def rehab_stats(today: Optional[str] = Query(default=None), user: dict = Depends(current_user)):
    prog = _program()
    con = db()
    try:
        rows = con.execute('SELECT day, item_id, value FROM rehab_log WHERE user_id = ? ORDER BY day', (user['id'],)).fetchall()
    finally:
        con.close()
    per_day: dict[str, int] = {}
    active: set[str] = set()
    done: set[str] = set()  # пройденные шаги пути (прогресс как в Duolingo: следующий открывается после предыдущего)
    for r in rows:
        if r['item_id'] != 'feeling':
            done.add(r['item_id'])
        per_day[r['day']] = per_day.get(r['day'], 0) + _xp(prog, r['item_id'], r['value'])
        if r['item_id'] != 'feeling':
            active.add(r['day'])
    total = sum(per_day.values())
    today = _client_day(today)
    d = today if today.isoformat() in active else today - timedelta(days=1)
    streak = 0
    while d.isoformat() in active:
        streak += 1
        d -= timedelta(days=1)
    best, run, prev = 0, 0, None  # рекорд серии
    for day in sorted(active):
        dd = datetime.strptime(day, '%Y-%m-%d').date()
        run = run + 1 if prev is not None and (dd - prev).days == 1 else 1
        best, prev = max(best, run), dd
    lvl = prog['level_xp']
    return {
        'best_streak': max(best, streak), 'active_today': today.isoformat() in active,
        'xp_total': total, 'level': total // lvl + 1, 'xp_in_level': total % lvl, 'level_xp': lvl,
        'daily_goal': prog['daily_goal_xp'], 'streak': streak, 'done': sorted(done),
        'today_xp': per_day.get(today.isoformat(), 0),
        'days': [{'day': (today - timedelta(days=i)).isoformat(), 'xp': per_day.get((today - timedelta(days=i)).isoformat(), 0)} for i in range(6, -1, -1)],
    }
