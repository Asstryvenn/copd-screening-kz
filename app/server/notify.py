"""Напоминания Tynys: ежедневное push-уведомление, чтобы не потерять серию дней.

Как работает: телефон подписывается на Web Push (стандарт браузеров), сервер раз в минуту проверяет,
у кого наступило выбранное время по местным часам, и шлёт напоминание, если сегодня ещё нет ни одного задания.
Ключи VAPID создаются сами при первом запуске и хранятся в базе на сервере (в репозиторий не попадают).
Текст уведомления не содержит медицинских данных: только серия дней.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .accounts import current_user, db

router = APIRouter(prefix='/api')
log = logging.getLogger('tynys.notify')

SCHEMA = """
CREATE TABLE IF NOT EXISTS push_subs (
  endpoint TEXT PRIMARY KEY, user_id TEXT, sub_json TEXT, remind TEXT, tz_min INTEGER, lang TEXT,
  last_sent_day TEXT, created_at INTEGER);
"""
_ready = False


def _db():
    global _ready
    con = db()
    if not _ready:
        con.executescript(SCHEMA)
        _ready = True
    return con


# ---------- ключи VAPID ----------
def _vapid():
    """Возвращает (объект Vapid, публичный ключ для браузера). Создаёт ключ один раз и кладёт в базу."""
    from cryptography.hazmat.primitives import serialization
    from py_vapid import Vapid02
    con = _db()
    try:
        r = con.execute("SELECT v FROM settings WHERE k = 'vapid_private_pem'").fetchone()
        if r:
            v = Vapid02.from_pem(r['v'].encode())
        else:
            v = Vapid02()
            v.generate_keys()
            pem = v.private_pem().decode()
            with con:
                con.execute("INSERT INTO settings VALUES ('vapid_private_pem', ?) ON CONFLICT(k) DO NOTHING", (pem,))
            r = con.execute("SELECT v FROM settings WHERE k = 'vapid_private_pem'").fetchone()
            v = Vapid02.from_pem(r['v'].encode())
    finally:
        con.close()
    raw = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return v, base64.urlsafe_b64encode(raw).decode().rstrip('=')


def _claims() -> dict:
    # Push-сервисы (Google, Apple, Mozilla) требуют контакт отправителя: mailto:адрес или https://домен.
    # Перед запуском для людей задайте настоящий контакт в TYNYS_VAPID_SUB (например, mailto:почта-проекта).
    return {'sub': os.environ.get('TYNYS_VAPID_SUB', 'mailto:tynys@localhost')}


# ---------- текст ----------
def _streak(user_id: str, day) -> tuple[int, bool]:
    from .accounts import rehab_stats
    st = rehab_stats(today=day.isoformat(), user={'id': user_id})
    return st['streak'], st['active_today']


def message(streak: int, lang: str) -> dict:
    kk = lang == 'kk'
    if streak > 0:
        title = f'Серия: {streak} күн 🔥' if kk else f'Серия: {streak} дн. подряд 🔥'
        body = ('Бүгін бір жаттығу жасаңыз, серия үзілмесін.' if kk
                else 'Сделайте одно упражнение сегодня, чтобы не потерять серию.')
    else:
        title = 'Tynys'
        body = ('Бүгін 3 минут тыныс жаттығуын жасаңыз. Жаңа серия бастаңыз!' if kk
                else '3 минуты дыхательной гимнастики сегодня. Начните новую серию!')
    return {'title': title, 'body': body, 'url': '/#rehab', 'tag': 'tynys-streak'}


def _send(sub: dict, payload: dict) -> Optional[int]:
    """Отправляет одно уведомление. Возвращает код ответа push-сервиса (404/410 = подписка умерла)."""
    from pywebpush import WebPushException, webpush
    v, _ = _vapid()
    try:
        r = webpush(sub, data=json.dumps(payload, ensure_ascii=False), vapid_private_key=v, vapid_claims=_claims(), ttl=6 * 3600, timeout=15)
        return getattr(r, 'status_code', 201)
    except WebPushException as e:
        return e.response.status_code if e.response is not None else 0
    except Exception as e:  # нет сети и т. п.
        log.warning('push не отправлен: %s', type(e).__name__)
        return 0


def _local(tz_min: int) -> datetime:
    return datetime.now(timezone.utc) + timedelta(minutes=tz_min or 0)


def run_due(now_utc: Optional[datetime] = None, sender=None) -> int:
    """Шлёт напоминания тем, у кого наступило время. Возвращает число отправленных. Вызывается раз в минуту."""
    sender = sender or _send
    now_utc = now_utc or datetime.now(timezone.utc)
    con = _db()
    try:
        subs = [dict(r) for r in con.execute('SELECT * FROM push_subs WHERE remind IS NOT NULL')]
    finally:
        con.close()
    sent = 0
    for s in subs:
        local = now_utc + timedelta(minutes=s['tz_min'] or 0)
        day = local.date()
        if s['last_sent_day'] == day.isoformat() or local.strftime('%H:%M') < s['remind']:
            continue
        if local.strftime('%H:%M') > _plus(s['remind'], 90):  # опоздали больше чем на полтора часа — не шлём ночью
            continue
        streak, active = _streak(s['user_id'], day)
        con = _db()
        with con:
            con.execute('UPDATE push_subs SET last_sent_day = ? WHERE endpoint = ?', (day.isoformat(), s['endpoint']))
        con.close()
        if active:
            continue  # сегодня уже занимались: не беспокоим
        code = sender(json.loads(s['sub_json']), message(streak, s['lang']))
        if code in (404, 410):
            con = _db()
            with con:
                con.execute('DELETE FROM push_subs WHERE endpoint = ?', (s['endpoint'],))
            con.close()
        elif code and code < 300:
            sent += 1
    return sent


def _plus(hhmm: str, minutes: int) -> str:
    h, m = map(int, hhmm.split(':'))
    t = min(h * 60 + m + minutes, 23 * 60 + 59)
    return f'{t // 60:02d}:{t % 60:02d}'


async def scheduler():
    while True:
        try:
            await asyncio.to_thread(run_due)
        except Exception:
            log.exception('ошибка рассылки напоминаний')
        await asyncio.sleep(60)


# ---------- API ----------
@router.get('/push/key')
def push_key():
    return {'key': _vapid()[1]}


class SubIn(BaseModel):
    subscription: dict
    remind: str = Field(default='20:00', pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    tz_min: int = Field(default=300, ge=-720, le=840)  # смещение от UTC в минутах (Казахстан: +300)
    lang: str = Field(default='ru', pattern=r'^(ru|kk)$')


@router.post('/push/subscribe')
def subscribe(b: SubIn, user: dict = Depends(current_user)):
    ep = b.subscription.get('endpoint')
    keys = b.subscription.get('keys') or {}
    if not isinstance(ep, str) or not ep.startswith('https://') or not keys.get('p256dh') or not keys.get('auth'):
        raise HTTPException(400, 'Неверная подписка на уведомления')
    con = _db()
    with con:
        con.execute('INSERT INTO push_subs (endpoint, user_id, sub_json, remind, tz_min, lang, created_at) VALUES (?,?,?,?,?,?,?) '
                    'ON CONFLICT(endpoint) DO UPDATE SET user_id = excluded.user_id, sub_json = excluded.sub_json, remind = excluded.remind, tz_min = excluded.tz_min, lang = excluded.lang',
                    (ep, user['id'], json.dumps(b.subscription), b.remind, b.tz_min, b.lang, int(time.time())))
    con.close()
    return {'ok': True}


class EndpointIn(BaseModel):
    endpoint: str = Field(max_length=2000)


@router.post('/push/unsubscribe')
def unsubscribe(b: EndpointIn, user: dict = Depends(current_user)):
    con = _db()
    with con:
        con.execute('DELETE FROM push_subs WHERE endpoint = ? AND user_id = ?', (b.endpoint, user['id']))
    con.close()
    return {'ok': True}


@router.get('/me/reminder')
def my_reminder(user: dict = Depends(current_user)):
    con = _db()
    try:
        r = con.execute('SELECT remind, COUNT(*) AS n FROM push_subs WHERE user_id = ?', (user['id'],)).fetchone()
    finally:
        con.close()
    return {'devices': r['n'], 'remind': r['remind'] if r['n'] else None}


@router.post('/push/test')
def push_test(user: dict = Depends(current_user)):
    con = _db()
    try:
        subs = [dict(r) for r in con.execute('SELECT * FROM push_subs WHERE user_id = ?', (user['id'],))]
    finally:
        con.close()
    if not subs:
        raise HTTPException(400, 'Сначала включите напоминания на этом телефоне')
    ok = 0
    for s in subs:
        tz = s['tz_min'] or 0
        streak, _ = _streak(user['id'], _local(tz).date())
        code = _send(json.loads(s['sub_json']), message(streak, s['lang']))
        ok += 1 if code and code < 300 else 0
    if not ok:
        raise HTTPException(502, 'Не удалось отправить уведомление. Попробуйте включить напоминания заново.')
    return {'sent': ok}
