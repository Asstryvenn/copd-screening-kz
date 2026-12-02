"""Тарифы Tynys: бесплатный, Plus для людей и «Клиника» для медцентров.

Оплаты внутри приложения пока нет (нужен договор с платёжной системой, например Kaspi или банком).
Сейчас человек оставляет заявку, а админ включает тариф вручную в админ-панели.
Лимиты и цены по умолчанию — допущения продукта; админ меняет их в панели. Цены не выдумываем: пусто = «уточняется».
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .accounts import current_user, db, require_admin

router = APIRouter(prefix='/api')

PLAN_IDS = ('free', 'plus', 'clinic')
# rehab_nodes: сколько шагов пути упражнений открыто (None = все); ai_per_day: сообщений ИИ в день;
# campaigns: сколько активных QR-осмотров может вести врач (None = без ограничений).
DEFAULT_PLANS = {
    'free': {'title': 'Бесплатно', 'price': '', 'ai_per_day': 5, 'rehab_nodes': 4, 'campaigns': 1, 'report': True},
    'plus': {'title': 'Tynys Plus', 'price': '', 'ai_per_day': 100, 'rehab_nodes': None, 'campaigns': 1, 'report': True},
    'clinic': {'title': 'Клиника', 'price': '', 'ai_per_day': 100, 'rehab_nodes': None, 'campaigns': None, 'report': True},
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS plan_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, email TEXT, plan TEXT, note TEXT, created_at INTEGER, status TEXT DEFAULT 'new');
CREATE TABLE IF NOT EXISTS ai_usage (user_id TEXT, day TEXT, n INTEGER DEFAULT 0, PRIMARY KEY (user_id, day));
"""
_ready = False


def _db():
    global _ready
    con = db()
    if not _ready:
        con.executescript(SCHEMA)
        for col in ("plan TEXT DEFAULT 'free'", 'plan_until INTEGER'):
            try:
                con.execute('ALTER TABLE users ADD COLUMN ' + col)
            except Exception:  # колонка уже есть
                pass
        _ready = True
    return con


def plans() -> dict:
    con = _db()
    try:
        r = con.execute("SELECT v FROM settings WHERE k = 'plans'").fetchone()
    finally:
        con.close()
    out = json.loads(json.dumps(DEFAULT_PLANS))
    if r:
        for pid, cfg in json.loads(r['v']).items():
            if pid in out:
                out[pid].update({k: v for k, v in cfg.items() if k in out[pid]})
    return out


def user_plan(user_id: str) -> tuple[str, Optional[int]]:
    con = _db()
    try:
        r = con.execute('SELECT plan, plan_until FROM users WHERE id = ?', (user_id,)).fetchone()
    finally:
        con.close()
    if not r or not r['plan'] or r['plan'] == 'free':
        return 'free', None
    if r['plan_until'] and r['plan_until'] < time.time():
        return 'free', None  # срок закончился
    return r['plan'], r['plan_until']


def limits(user_id: str) -> dict:
    return plans()[user_plan(user_id)[0]]


def _today() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%d')


def ai_used(user_id: str) -> int:
    con = _db()
    try:
        r = con.execute('SELECT n FROM ai_usage WHERE user_id = ? AND day = ?', (user_id, _today())).fetchone()
    finally:
        con.close()
    return r['n'] if r else 0


def ai_take(user_id: str) -> None:
    """Списывает одно сообщение ИИ из дневного лимита тарифа или отказывает."""
    lim = limits(user_id)['ai_per_day']
    con = _db()
    try:
        with con:
            r = con.execute('SELECT n FROM ai_usage WHERE user_id = ? AND day = ?', (user_id, _today())).fetchone()
            n = r['n'] if r else 0
            if lim is not None and n >= lim:
                raise HTTPException(402, f'На сегодня сообщения закончились ({lim} в день). Больше — в Tynys Plus.')
            con.execute('INSERT INTO ai_usage VALUES (?,?,1) ON CONFLICT(user_id, day) DO UPDATE SET n = n + 1', (user_id, _today()))
    finally:
        con.close()


def rehab_allowed(user_id: str, item_id: str, path: list) -> bool:
    if item_id == 'feeling' or item_id not in path:
        return True
    n = limits(user_id)['rehab_nodes']
    return n is None or path.index(item_id) < n


def campaigns_allowed(user_id: str, active_now: int, is_admin: bool) -> None:
    if is_admin:
        return
    n = limits(user_id)['campaigns']
    if n is not None and active_now >= n:
        raise HTTPException(402, f'На вашем тарифе можно вести {n} осмотр одновременно. Больше — на тарифе «Клиника».')


# ---------- для пользователя ----------
@router.get('/plans')
def get_plans():
    return {'plans': plans()}


@router.get('/me/plan')
def my_plan(user: dict = Depends(current_user)):
    pid, until = user_plan(user['id'])
    con = _db()
    try:
        req = con.execute("SELECT plan, created_at FROM plan_requests WHERE user_id = ? AND status = 'new' ORDER BY id DESC LIMIT 1", (user['id'],)).fetchone()
    finally:
        con.close()
    return {'plan': pid, 'until': until, 'limits': plans()[pid], 'ai_used_today': ai_used(user['id']), 'pending_request': dict(req) if req else None}


class PlanRequest(BaseModel):
    plan: str
    note: str = Field(default='', max_length=500)  # например, название клиники и сколько сотрудников


@router.post('/me/plan-request')
def plan_request(b: PlanRequest, user: dict = Depends(current_user)):
    if b.plan not in ('plus', 'clinic'):
        raise HTTPException(400, 'Выберите тариф')
    con = _db()
    with con:
        con.execute('INSERT INTO plan_requests (user_id, email, plan, note, created_at) VALUES (?,?,?,?,?)', (user['id'], user['email'], b.plan, b.note.strip(), int(time.time())))
    con.close()
    return {'ok': True}


# ---------- для админа ----------
class PlansIn(BaseModel):
    plans: dict


@router.put('/admin/plans')
def set_plans(b: PlansIn, user: dict = Depends(require_admin)):
    clean = {}
    for pid, cfg in b.plans.items():
        if pid not in PLAN_IDS or not isinstance(cfg, dict):
            continue
        c = {}
        if 'price' in cfg:
            c['price'] = str(cfg['price'] or '')[:60]
        if 'title' in cfg and cfg['title']:
            c['title'] = str(cfg['title'])[:40]
        for k in ('ai_per_day', 'rehab_nodes', 'campaigns'):
            if k in cfg:
                v = cfg[k]
                if v in (None, ''):
                    c[k] = None
                else:
                    try:
                        c[k] = max(0, min(int(v), 100000))
                    except (TypeError, ValueError):
                        raise HTTPException(400, f'{k}: нужно число или пусто (без ограничений)')
        clean[pid] = c
    if 'free' in clean and clean['free'].get('ai_per_day') is None:
        raise HTTPException(400, 'У бесплатного тарифа нужен дневной лимит ИИ (каждый запрос стоит денег)')
    con = _db()
    with con:
        cur = con.execute("SELECT v FROM settings WHERE k = 'plans'").fetchone()
        merged = json.loads(cur['v']) if cur else {}
        for pid, c in clean.items():
            merged.setdefault(pid, {}).update(c)
        con.execute("INSERT INTO settings VALUES ('plans', ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v", (json.dumps(merged, ensure_ascii=False),))
    con.close()
    return {'plans': plans()}


class GrantIn(BaseModel):
    plan: str
    days: Optional[int] = Field(default=30, ge=1, le=3660)  # None = бессрочно


@router.post('/admin/users/{uid}/plan')
def grant_plan(uid: str, b: GrantIn, user: dict = Depends(require_admin)):
    if b.plan not in PLAN_IDS:
        raise HTTPException(400, 'Неизвестный тариф')
    until = None if b.plan == 'free' or b.days is None else int(time.time()) + b.days * 86400
    con = _db()
    with con:
        n = con.execute('UPDATE users SET plan = ?, plan_until = ? WHERE id = ?', (b.plan, until, uid)).rowcount
        con.execute("UPDATE plan_requests SET status = 'done' WHERE user_id = ? AND status = 'new'", (uid,))
    con.close()
    if not n:
        raise HTTPException(404, 'Пользователь не найден')
    return {'plan': b.plan, 'until': until}


@router.get('/admin/plan-requests')
def list_requests(user: dict = Depends(require_admin)):
    con = _db()
    try:
        rows = [dict(r) for r in con.execute("SELECT id, user_id, email, plan, note, created_at, status FROM plan_requests ORDER BY (status = 'new') DESC, id DESC LIMIT 100")]
    finally:
        con.close()
    return {'requests': rows}


@router.delete('/admin/plan-requests/{rid}')
def close_request(rid: int, user: dict = Depends(require_admin)):
    con = _db()
    with con:
        con.execute("UPDATE plan_requests SET status = 'closed' WHERE id = ?", (rid,))
    con.close()
    return {'ok': True}
