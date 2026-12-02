"""Админ-панель Tynys.

Первые админы задаются переменной окружения TYNYS_ADMIN_EMAILS (через запятую, в репозиторий не кладётся).
Админ может: видеть пользователей, назначать и снимать админов, выдавать и отзывать коды врачей,
подтверждать врачей, подключать ИИ (ключ OpenAI и модель хранятся в базе на сервере, наружу ключ не отдаётся).
"""
from __future__ import annotations

import json
import secrets
import time
import urllib.error
import urllib.request
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .accounts import EMAIL_RE, admin_emails, db, require_admin

router = APIRouter(prefix='/api/admin')


# ---------- сводка и пользователи ----------
@router.get('/summary')
def summary(user: dict = Depends(require_admin)):
    con = db()
    try:
        q = lambda sql: con.execute(sql).fetchone()[0]  # noqa: E731
        return {
            'users': q('SELECT COUNT(*) FROM users'),
            'doctors': q("SELECT COUNT(*) FROM users WHERE role = 'doctor' AND doctor_verified = 1"),
            'admins': q('SELECT COUNT(*) FROM users WHERE is_admin = 1') ,
            'nights': q("SELECT COUNT(*) FROM nights WHERE status = 'done'"),
            'checks': q('SELECT COUNT(*) FROM users WHERE last_check_json IS NOT NULL'),
            'codes_active': q('SELECT COUNT(*) FROM doctor_codes WHERE active = 1'),
        }
    finally:
        con.close()


@router.get('/users')
def users(q: str = '', user: dict = Depends(require_admin)):
    from . import billing
    billing._db().close()  # колонки тарифа
    con = db()
    try:
        like = '%' + q.strip().lower()[:100] + '%'
        rows = con.execute('SELECT id, email, role, doctor_verified, is_admin, created_at, profile_json, plan, plan_until FROM users WHERE lower(email) LIKE ? OR lower(COALESCE(profile_json, \'\')) LIKE ? ORDER BY created_at DESC LIMIT 200', (like, like)).fetchall()
    finally:
        con.close()
    boot = admin_emails()
    out = []
    for r in rows:
        prof = json.loads(r['profile_json']) if r['profile_json'] else {}
        out.append({'id': r['id'], 'email': r['email'], 'name': prof.get('full_name'), 'role': r['role'] or 'patient',
                    'doctor_verified': bool(r['doctor_verified']), 'is_admin': bool(r['is_admin']) or r['email'] in boot,
                    'admin_from_env': r['email'] in boot, 'created_at': r['created_at'], 'plan': r['plan'] or 'free', 'plan_until': r['plan_until']})
    return {'users': out}


class EmailIn(BaseModel):
    email: str = Field(max_length=254)


@router.post('/admins')
def add_admin(b: EmailIn, user: dict = Depends(require_admin)):
    email = b.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(400, 'Проверьте email')
    con = db()
    with con:
        n = con.execute('UPDATE users SET is_admin = 1 WHERE email = ?', (email,)).rowcount
    con.close()
    if not n:
        raise HTTPException(404, 'Такого пользователя нет. Пусть сначала зарегистрируется.')
    return {'ok': True}


@router.delete('/admins/{email}')
def remove_admin(email: str, user: dict = Depends(require_admin)):
    email = email.strip().lower()
    if email == user['email'].lower():
        raise HTTPException(400, 'Нельзя снять админа с самого себя')
    if email in admin_emails():
        raise HTTPException(400, 'Этот админ задан в настройках сервера (TYNYS_ADMIN_EMAILS)')
    con = db()
    with con:
        con.execute('UPDATE users SET is_admin = 0 WHERE email = ?', (email,))
    con.close()
    return {'ok': True}


class DoctorFlag(BaseModel):
    verified: bool


@router.post('/users/{uid}/doctor')
def set_doctor(uid: str, b: DoctorFlag, user: dict = Depends(require_admin)):
    con = db()
    with con:
        n = con.execute("UPDATE users SET role = ?, doctor_verified = ? WHERE id = ?", ('doctor' if b.verified else 'patient', 1 if b.verified else 0, uid)).rowcount
    con.close()
    if not n:
        raise HTTPException(404, 'Пользователь не найден')
    return {'ok': True}


# ---------- коды врачей ----------
class CodeIn(BaseModel):
    label: str = Field(default='', max_length=80)  # например, название клиники


@router.get('/doctor-codes')
def list_codes(user: dict = Depends(require_admin)):
    con = db()
    try:
        rows = [dict(r) for r in con.execute('SELECT code, label, active, used, created_at FROM doctor_codes ORDER BY created_at DESC')]
    finally:
        con.close()
    return {'codes': rows}


@router.post('/doctor-codes')
def new_code(b: CodeIn, user: dict = Depends(require_admin)):
    code = 'DOC-' + secrets.token_hex(3).upper() + '-' + secrets.token_hex(2).upper()
    con = db()
    with con:
        con.execute('INSERT INTO doctor_codes (code, label, created_by, created_at) VALUES (?,?,?,?)', (code, b.label.strip(), user['id'], int(time.time())))
    con.close()
    return {'code': code}


@router.delete('/doctor-codes/{code}')
def revoke_code(code: str, user: dict = Depends(require_admin)):
    con = db()
    with con:
        con.execute('UPDATE doctor_codes SET active = 0 WHERE code = ?', (code,))
    con.close()
    return {'ok': True}


# ---------- ИИ ----------
def get_setting(k: str) -> Optional[str]:
    con = db()
    try:
        r = con.execute('SELECT v FROM settings WHERE k = ?', (k,)).fetchone()
    finally:
        con.close()
    return r['v'] if r else None


def _mask(key: Optional[str]) -> Optional[str]:
    return None if not key else key[:4] + '…' + key[-4:]


class AiIn(BaseModel):
    api_key: Optional[str] = Field(default=None, max_length=300)
    model: Optional[str] = Field(default=None, max_length=100)


@router.get('/ai')
def ai_get(user: dict = Depends(require_admin)):
    from . import chat
    key, model, _ = chat.ai_conf()
    return {'key': _mask(key), 'model': model, 'enabled': bool(key and model)}


@router.put('/ai')
def ai_put(b: AiIn, user: dict = Depends(require_admin)):
    con = db()
    with con:
        if b.api_key is not None:
            con.execute('INSERT INTO settings VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v = excluded.v', ('openai_api_key', b.api_key.strip()))
        if b.model is not None:
            con.execute('INSERT INTO settings VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v = excluded.v', ('openai_model', b.model.strip()))
    con.close()
    return ai_get(user)


@router.get('/ai/models')
def ai_models(user: dict = Depends(require_admin)):
    """Список моделей, доступных этому ключу (берём у OpenAI, чтобы не угадывать название)."""
    from . import chat
    key, _, base = chat.ai_conf()
    if not key:
        raise HTTPException(400, 'Сначала сохраните ключ OpenAI')
    req = urllib.request.Request(base + '/models', headers={'authorization': 'Bearer ' + key})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read().decode()).get('data', [])
    except urllib.error.HTTPError as e:
        raise HTTPException(400, 'OpenAI не принял ключ' if e.code in (401, 403) else f'OpenAI ответил ошибкой {e.code}')
    except (urllib.error.URLError, TimeoutError, ValueError):
        raise HTTPException(502, 'Нет связи с OpenAI')
    ids = sorted(m['id'] for m in data if isinstance(m, dict) and 'id' in m)
    return {'models': ids}
