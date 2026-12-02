"""Аптеки рядом (OpenStreetMap) и справочник лекарств при болезнях лёгких.

Аптеки: координаты телефона или адрес → поиск amenity=pharmacy в радиусе через Overpass API.
Адрес превращается в координаты через Nominatim (OpenStreetMap). Правила Nominatim:
https://operations.osmfoundation.org/policies/nominatim/ — не больше 1 запроса в секунду на всё приложение,
своё имя приложения в User-Agent, без массовых запросов. Поэтому запросы идут через наш сервер, кэшируются
и ограничены по частоте. Для настоящего запуска нужен свой геокодер или платный сервис (2ГИС, Яндекс и т. п.).
Адрес человека не сохраняется.

Лекарства: только справка (что это за группа, как пользоваться, частые ошибки). Приложение НЕ подбирает
лечение и не советует, что «лучше»: это решает врач по спирометрии, симптомам и обострениям.
Открытого API наличия и цен в аптеках Казахстана мы не нашли (i-teka, Aurma и др. его не публикуют).
"""
from __future__ import annotations

import json
import logging
import math
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

router = APIRouter(prefix='/api')
log = logging.getLogger('tynys.places')
UA = 'Tynys-prototype/0.1 (+https://github.com/Asstryvenn/copd-screening-kz)'
NOMINATIM = 'https://nominatim.openstreetmap.org/search'
OVERPASS = ['https://overpass-api.de/api/interpreter', 'https://overpass.kumi.systems/api/interpreter']  # основной и запасной
MEDS = Path(__file__).with_name('meds.json')

_lock = threading.Lock()
_last_geo = 0.0
_cache: dict[str, tuple[float, object]] = {}
TTL = 6 * 3600


def _cached(key: str):
    v = _cache.get(key)
    return v[1] if v and time.time() - v[0] < TTL else None


def _put(key: str, val):
    if len(_cache) > 2000:
        _cache.clear()
    _cache[key] = (time.time(), val)
    return val


def _get(url: str, data: Optional[bytes] = None, timeout: int = 25):
    req = urllib.request.Request(url, data=data, headers={'User-Agent': UA, 'Accept': 'application/json', 'Accept-Language': 'ru,kk'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def geocode(q: str) -> Optional[dict]:
    global _last_geo
    q = ' '.join(q.split())[:200]
    key = 'g:' + q.lower()
    hit = _cached(key)
    if hit is not None:
        return hit or None
    with _lock:  # не чаще 1 запроса в секунду на всё приложение
        wait = 1.1 - (time.time() - _last_geo)
        if wait > 0:
            time.sleep(wait)
        _last_geo = time.time()
        url = NOMINATIM + '?' + urllib.parse.urlencode({'q': q, 'format': 'jsonv2', 'limit': 1, 'countrycodes': 'kz'})
        try:
            res = _get(url, timeout=15)
        except (OSError, ValueError):  # нет сети, тайм-аут, плохой ответ
            raise HTTPException(502, 'Не удалось найти адрес: нет связи с картой. Попробуйте позже.')
    if not res:
        _put(key, {})
        return None
    r = res[0]
    return _put(key, {'lat': float(r['lat']), 'lon': float(r['lon']), 'label': r.get('display_name', q)})


def _dist(a_lat, a_lon, b_lat, b_lon) -> float:
    R = 6371000.0
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp, dl = p2 - p1, math.radians(b_lon - a_lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def pharmacies_near(lat: float, lon: float, radius: int) -> list:
    key = f'p:{lat:.3f}:{lon:.3f}:{radius}'  # ~100 м: точные координаты не нужны и не хранятся
    hit = _cached(key)
    if hit is not None:
        return hit
    q = f'[out:json][timeout:20];(node["amenity"="pharmacy"](around:{radius},{lat:.4f},{lon:.4f});way["amenity"="pharmacy"](around:{radius},{lat:.4f},{lon:.4f}););out center tags 80;'
    res = None
    for url in OVERPASS:
        try:
            res = _get(url, data=urllib.parse.urlencode({'data': q}).encode(), timeout=60)
            break
        except (OSError, ValueError) as e:  # нет сети, тайм-аут, плохой ответ: пробуем запасной сервер
            log.warning('Overpass %s: %s', url.split('/')[2], getattr(e, 'code', type(e).__name__))
            continue
    if res is None:
        raise HTTPException(502, 'Не удалось загрузить аптеки: карта не отвечает. Попробуйте позже.')
    out = []
    for e in res.get('elements', []):
        t = e.get('tags', {})
        plat, plon = e.get('lat') or (e.get('center') or {}).get('lat'), e.get('lon') or (e.get('center') or {}).get('lon')
        if plat is None or plon is None:
            continue
        addr = ', '.join(x for x in [t.get('addr:street'), t.get('addr:housenumber')] if x)
        out.append({'name': t.get('name') or t.get('brand') or 'Аптека', 'address': addr or None, 'hours': t.get('opening_hours'),
                    'phone': t.get('phone') or t.get('contact:phone'), 'lat': plat, 'lon': plon,
                    'dist_m': round(_dist(lat, lon, plat, plon))})
    out.sort(key=lambda x: x['dist_m'])
    return _put(key, out[:40])


@router.get('/pharmacies')
def pharmacies(lat: Optional[float] = Query(default=None, ge=40.0, le=56.0), lon: Optional[float] = Query(default=None, ge=46.0, le=88.0),
               q: Optional[str] = Query(default=None, max_length=200), radius: int = Query(default=2000, ge=300, le=10000)):
    """Аптеки рядом. lat/lon — с телефона (только Казахстан), либо q — город и адрес."""
    label = None
    if lat is None or lon is None:
        if not q or len(q.strip()) < 3:
            raise HTTPException(400, 'Укажите город и адрес или разрешите геолокацию')
        g = geocode(q)
        if not g:
            raise HTTPException(404, 'Адрес не найден. Напишите город, улицу и дом, например: Алматы, Абая 10')
        lat, lon, label = g['lat'], g['lon'], g['label']
    return {'center': {'lat': round(lat, 4), 'lon': round(lon, 4), 'label': label}, 'radius': radius,
            'items': pharmacies_near(lat, lon, radius), 'source': 'OpenStreetMap'}


@router.get('/meds')
def meds():
    return json.loads(MEDS.read_text(encoding='utf-8'))
