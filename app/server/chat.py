"""ИИ-чат Tynys через OpenAI API.

Ключ и модель берутся из переменных окружения (в код и в репозиторий их класть нельзя):
  OPENAI_API_KEY, OPENAI_MODEL, при необходимости OPENAI_BASE_URL (по умолчанию https://api.openai.com/v1).
Без ключа чат выключен. Ваш email в запрос не попадает. Зона риска и итоги ночей передаются
только если человек сам разрешил это в настройках приватности.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import accounts

router = APIRouter(prefix='/api/chat')

RATE_PER_HOUR = 40
_calls: dict[str, list[float]] = {}

SYSTEM = (
    'Ты помощник приложения Tynys по здоровью лёгких. Объясняй просто и коротко (до 6 предложений). '
    'Ты не врач: не ставишь диагноз, не назначаешь лекарства и дозировки и не отменяешь назначения врача. '
    'Говори об оценке риска и о том, что подтвердить болезнь может только врач по спирометрии. '
    'При признаках опасности (посинение губ или пальцев, сильная одышка в покое, спутанность сознания, боль в груди, кровь в мокроте) '
    'сразу посоветуй вызвать скорую помощь. Не выдумывай цифры и источники. Если не знаешь, так и скажи. '
    'Отвечай на языке пользователя: по-русски или по-казахски.'
)
EMERGENCY_WORDS = ('синеют', 'посинел', 'не могу дышать', 'нечем дышать', 'потерял сознание', 'боль в груди', 'кровь в мокроте', 'харкаю кровью',
                   'көгерді', 'дем ала алмай', 'есінен тан', 'кеудем ауырады', 'қан түкір')


class Msg(BaseModel):
    role: str = Field(pattern='^(user|assistant)$')
    content: str = Field(max_length=2000)


class ChatIn(BaseModel):
    messages: List[Msg] = Field(min_length=1, max_length=30)
    lang: str = Field(default='ru', pattern='^(ru|kk)$')


def configured() -> bool:
    return bool(os.environ.get('OPENAI_API_KEY') and os.environ.get('OPENAI_MODEL'))


@router.get('/status')
def status():
    return {'enabled': configured()}


def _context_note(user_id: str) -> str:
    con = accounts.db()
    try:
        u = con.execute('SELECT last_check_json, prefs_json FROM users WHERE id = ?', (user_id,)).fetchone()
        if not u or not accounts._prefs(u['prefs_json'])['ai_context']:
            return ''
        parts = []
        if u['last_check_json']:
            parts.append('Последняя оценка риска по анкете: ' + json.loads(u['last_check_json'])['zone'] + ' (low, medium, high).')
        nights = con.execute("SELECT summary_json FROM nights WHERE user_id = ? AND status = 'done' ORDER BY started_at DESC LIMIT 5", (user_id,)).fetchall()
        vals = [json.loads(r['summary_json']).get('per_hour') for r in nights]
        vals = [v for v in vals if v is not None]
        if vals:
            parts.append('Кашлей в час за последние ночи (от новых к старым): ' + ', '.join(str(v) for v in vals) + '.')
        return ' '.join(parts)
    finally:
        con.close()


def _ask_openai(messages: list) -> str:
    base = os.environ.get('OPENAI_BASE_URL', 'https://api.openai.com/v1').rstrip('/')
    req = urllib.request.Request(
        base + '/chat/completions',
        data=json.dumps({'model': os.environ['OPENAI_MODEL'], 'messages': messages, 'max_tokens': 500}).encode(),
        headers={'content-type': 'application/json', 'authorization': 'Bearer ' + os.environ['OPENAI_API_KEY']},
    )
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            j = json.loads(r.read().decode())
        return j['choices'][0]['message']['content'].strip()
    except (urllib.error.URLError, KeyError, IndexError, ValueError, TimeoutError):
        raise HTTPException(502, 'ИИ сейчас недоступен. Попробуйте позже.')


@router.post('')
async def chat(c: ChatIn, user: dict = Depends(accounts.current_user)):
    if not configured():
        raise HTTPException(503, 'ИИ-чат не подключён: на сервере не задан ключ.')
    now = time.time()
    lst = [t for t in _calls.get(user['id'], []) if now - t < 3600]
    if len(lst) >= RATE_PER_HOUR:
        raise HTTPException(429, 'Слишком много сообщений за час. Подождите немного.')
    lst.append(now)
    _calls[user['id']] = lst
    last = c.messages[-1]
    if last.role != 'user':
        raise HTTPException(400, 'Последнее сообщение должно быть от человека')
    sys = SYSTEM + ' Язык ответа по умолчанию: ' + ('казахский' if c.lang == 'kk' else 'русский') + '.'
    note = await run_in_threadpool(_context_note, user['id'])
    if note:
        sys += ' Контекст пользователя (передан с его разрешения): ' + note
    msgs = [{'role': 'system', 'content': sys}] + [m.model_dump() for m in c.messages[-12:]]
    reply = await run_in_threadpool(_ask_openai, msgs)
    low = last.content.lower()
    return {'reply': reply, 'emergency': any(w in low for w in EMERGENCY_WORDS)}
