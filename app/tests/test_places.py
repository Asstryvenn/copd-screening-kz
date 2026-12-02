"""Аптеки и справочник лекарств. Сеть не трогаем: геокодер и Overpass подменяются."""
from fastapi.testclient import TestClient

from app.server import places
from app.server.main import app

client = TestClient(app)


def test_meds_reference_has_no_dosing_and_says_doctor_decides():
    d = client.get('/api/meds').json()
    assert d['status'] == 'draft' and 'врач' in d['choose']
    ids = {g['id'] for g in d['groups']}
    assert all(m['group'] in ids for m in d['items'])
    text = str(d).lower()
    assert ' мг' not in text and 'мкг' not in text  # без доз
    assert 'диагноз' not in text


def test_pharmacies_validation(monkeypatch):
    monkeypatch.setattr(places, 'geocode', lambda q: None)
    assert client.get('/api/pharmacies').status_code == 400
    assert client.get('/api/pharmacies?q=zz').status_code == 400
    assert client.get('/api/pharmacies?q=Нет такого адреса').status_code == 404
    assert client.get('/api/pharmacies?lat=10&lon=70').status_code == 422  # вне Казахстана
    assert client.get('/api/pharmacies?lat=51.1&lon=71.4&radius=50000').status_code == 422


def test_pharmacies_sorted_by_distance(monkeypatch):
    fake = {'elements': [
        {'type': 'node', 'lat': 51.1300, 'lon': 71.4300, 'tags': {'amenity': 'pharmacy', 'name': 'Дальняя'}},
        {'type': 'way', 'center': {'lat': 51.1201, 'lon': 71.4301}, 'tags': {'amenity': 'pharmacy', 'name': 'Ближняя', 'phone': '+7 700 000 00 00'}},
        {'type': 'node', 'tags': {'amenity': 'pharmacy'}},  # без координат пропускается
    ]}
    monkeypatch.setattr(places, '_get', lambda url, data=None, timeout=25: fake)
    places._cache.clear()
    r = client.get('/api/pharmacies?lat=51.12&lon=71.43&radius=2000').json()
    assert [p['name'] for p in r['items']] == ['Ближняя', 'Дальняя']
    assert r['items'][0]['dist_m'] < r['items'][1]['dist_m']
    assert r['source'] == 'OpenStreetMap'
    places._cache.clear()


def test_symptom_guide_links_meds_and_sends_to_doctor():
    d = client.get('/api/meds').json()
    ids = {m['id'] for m in d['items']}
    assert len(d['symptoms']) >= 6 and 'врач' in d['symptoms_note']
    for s in d['symptoms']:
        assert set(s['meds']) <= ids
        assert s['why'] and s['why_kk'] and s['ask'] and len(s['ask']) == len(s['ask_kk'])
    assert any(s['urgent'] for s in d['symptoms'])
