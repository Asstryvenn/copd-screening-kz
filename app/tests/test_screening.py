"""Массовые осмотры: ссылка на цех, талоны без ФИО, список жёлтой и красной зон, отметка спирометрии."""
import json
import os
import secrets
import sqlite3
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.server import screening
from app.server.main import app
from app.tests.helpers import fake_coughs, wav_bytes

client = TestClient(app)
ROOT = Path(__file__).resolve().parents[2]

LOW = {'age': '45', 'sex': 'f', 'heightCm': '165', 'weightKg': '60', 'smoking': 'never', 'cough': False, 'phlegm': False, 'wheeze': False, 'dyspnea': False, 'asthma': False, 'dust': '0', 'stove': False, 'bronchitis': False}
HIGH = {'age': '68', 'sex': 'm', 'heightCm': '175', 'weightKg': '70', 'smoking': 'current', 'startAge': '16', 'cigsPerDay': '30', 'cough': True, 'phlegm': True, 'wheeze': True, 'dyspnea': True, 'asthma': False, 'dust': '30', 'stove': True, 'bronchitis': True}


def admin():
    email = f'm{secrets.token_hex(4)}@example.com'
    r = client.post('/api/auth/register', json={'email': email, 'password': 'correct horse', 'consent': True, 'role': 'doctor', 'doctor_code': 'TEST-DOC-1'})
    return {'Authorization': 'Bearer ' + r.json()['token']}


def new_campaign(h, name='Цех 3, смена А'):
    r = client.post('/api/campaigns', json={'name': name}, headers=h)
    assert r.status_code == 200
    return r.json()


def submit(token, answers, consent=True, cough=None):
    return client.post(f'/api/screen/{token}', json={'consent': consent, 'answers': answers, 'cough': cough})


def test_campaign_needs_login_and_is_private():
    assert client.post('/api/campaigns', json={'name': 'x'}).status_code == 401
    assert client.get('/api/campaigns').status_code == 401
    c = new_campaign(admin())
    other = admin()
    assert client.get(f"/api/campaigns/{c['id']}", headers=other).status_code == 404
    assert client.put(f"/api/campaigns/{c['id']}/tickets/TYN-100/spiro", json={'low_ratio': True}, headers=other).status_code == 404
    assert client.get('/api/campaigns', headers=other).json()['campaigns'] == []


def test_campaign_name_validation():
    h = admin()
    assert client.post('/api/campaigns', json={'name': ''}, headers=h).status_code == 422
    assert client.post('/api/campaigns', json={'name': '   '}, headers=h).status_code == 400
    assert client.post('/api/campaigns', json={'name': 'x' * 61}, headers=h).status_code == 422


def test_worker_opens_link_without_login():
    c = new_campaign(admin())
    r = client.get(f"/api/screen/{c['token']}")
    assert r.status_code == 200 and r.json() == {'name': 'Цех 3, смена А', 'active': True, 'min_coughs': 3}
    assert client.get('/api/screen/does-not-exist-123').status_code == 404
    assert client.get('/api/screen/bad!').status_code == 404


def test_ticket_issued_without_personal_data():
    c = new_campaign(admin())
    bad = {**HIGH, 'name': 'Иван Иванов', 'phone': '+77000000000', 'iin': '900101300000'}
    r = submit(c['token'], bad, cough={'n_coughs': 4, 'quality': 'good', 'snr_db': 25.0, 'noise_dbfs': -55.0})
    assert r.status_code == 200
    j = r.json()
    assert j['code'].startswith('TYN-') and len(j['code']) == 7 and j['code'][4:].isdigit()
    assert j['zone'] == 'high'
    con = sqlite3.connect(Path(os.environ['TYNYS_DATA_DIR']) / 'accounts.sqlite3')
    row = con.execute('SELECT answers_json, cough_json, consent_at FROM tickets WHERE code = ? AND campaign_id = ?', (j['code'], c['id'])).fetchone()
    blob = row[0] + row[1]
    assert 'Иван' not in blob and '+7700' not in blob and '900101' not in blob
    assert set(json.loads(row[0])) <= screening.ALLOWED
    assert json.loads(row[1])['enough'] is True
    assert row[2]  # время согласия


def test_submit_requires_consent_and_valid_answers():
    c = new_campaign(admin())
    assert submit(c['token'], HIGH, consent=False).status_code == 400
    assert submit(c['token'], {**HIGH, 'age': '200'}).status_code == 400
    assert submit(c['token'], {**HIGH, 'cough': None}).status_code == 400
    assert submit(c['token'], {**HIGH, 'smoking': 'x' * 100}).status_code == 400
    assert submit(c['token'], HIGH, cough={'n_coughs': 3, 'quality': '<script>'}).status_code == 400
    assert submit('nope-nope-nope', HIGH).status_code == 404


def test_zone_is_computed_on_server_not_trusted_from_client():
    c = new_campaign(admin())
    r = client.post(f"/api/screen/{c['token']}", json={'consent': True, 'answers': LOW, 'risk': {'zone': 'high'}, 'zone': 'high'})
    assert r.status_code == 200 and r.json()['zone'] == 'low'


def test_server_risk_matches_browser_model():
    """Python-копия модели даёт ту же вероятность, что risk.js."""
    js = (
        "const R=require(process.argv[1]);const m=require(process.argv[2]);"
        "const a=JSON.parse(process.argv[3]);console.log(JSON.stringify(R.assess(m,a)));"
    )
    for a in (LOW, HIGH, {**HIGH, 'smoking': 'former', 'quitAge': '50', 'sex': 'f', 'cough': False}):
        out = subprocess.run(['node', '-e', js, str(ROOT / 'app/web/risk.js'), str(ROOT / 'app/web/model.json'), json.dumps(a)], capture_output=True, text=True, check=True).stdout
        j = json.loads(out)
        py = screening.assess(a)
        assert py['probability'] == pytest.approx(j['probability'], abs=1e-12)
        assert py['zone'] == j['zone']


def test_admin_sees_yellow_and_red_codes_and_marks_spirometry():
    h = admin()
    c = new_campaign(h)
    low = submit(c['token'], LOW).json()['code']
    high = submit(c['token'], HIGH).json()['code']
    j = client.get(f"/api/campaigns/{c['id']}", headers=h).json()
    codes = [t['code'] for t in j['tickets']]
    assert high in codes and low not in codes            # низкий риск в списке направлений не показываем
    assert j['counts']['total'] == 2 and j['counts']['low'] == 1 and j['counts']['high'] == 1
    assert [t['code'] for t in client.get(f"/api/campaigns/{c['id']}?all=1", headers=h).json()['tickets']][-1] == low
    url = f"/api/campaigns/{c['id']}/tickets/{high.lower()}/spiro"
    assert client.put(url, json={'low_ratio': True}, headers=h).json() == {'code': high, 'low_ratio': True}
    j = client.get(f"/api/campaigns/{c['id']}", headers=h).json()
    assert j['tickets'][0]['low_ratio'] is True and j['counts']['marked'] == 1 and j['counts']['low_ratio_yes'] == 1
    client.put(url, json={'low_ratio': False}, headers=h)
    assert client.get(f"/api/campaigns/{c['id']}", headers=h).json()['counts']['low_ratio_yes'] == 0
    client.put(url, json={'low_ratio': None}, headers=h)
    assert client.get(f"/api/campaigns/{c['id']}", headers=h).json()['counts']['marked'] == 0
    assert client.put(f"/api/campaigns/{c['id']}/tickets/TYN-0/spiro", json={'low_ratio': True}, headers=h).status_code == 404


def test_codes_unique_within_campaign():
    c = new_campaign(admin())
    codes = {submit(c['token'], LOW).json()['code'] for _ in range(40)}
    assert len(codes) == 40


def test_closed_campaign_rejects_new_tickets():
    h = admin()
    c = new_campaign(h)
    assert client.patch(f"/api/campaigns/{c['id']}", json={'active': False}, headers=h).json()['active'] is False
    assert client.get(f"/api/screen/{c['token']}").json()['active'] is False
    assert submit(c['token'], LOW).status_code == 410
    client.patch(f"/api/campaigns/{c['id']}", json={'active': True}, headers=h)
    assert submit(c['token'], LOW).status_code == 200


def test_rate_limit_per_link(monkeypatch):
    monkeypatch.setattr(screening, 'SUBMITS_PER_MINUTE', 3)
    c = new_campaign(admin())
    assert [submit(c['token'], LOW).status_code for _ in range(4)] == [200, 200, 200, 429]


def test_cough_analysis_requires_three_coughs():
    two = client.post('/api/cough/analyze', content=wav_bytes(fake_coughs([1.0, 4.0]))).json()
    assert two['n_coughs'] == 2 and two['ok'] is False and two['quality'] == 'too_few'
    assert two['enough_coughs'] is False and '3' in two['message']
    three = client.post('/api/cough/analyze', content=wav_bytes(fake_coughs([1.0, 3.0, 5.5]))).json()
    assert three['ok'] is True and three['enough_coughs'] is True and three['min_coughs'] == 3
    assert -80 < three['noise_dbfs'] < -30   # фон около 0,003 по амплитуде: примерно -50 дБ


# ---------- модель обучена на 40–79 годах: вне диапазона зону не выдаём ----------
def _browser_assess(a):
    js = (
        "const R=require(process.argv[1]);const m=require(process.argv[2]);"
        "const a=JSON.parse(process.argv[3]);console.log(JSON.stringify(R.assess(m,a)));"
    )
    out = subprocess.run(['node', '-e', js, str(ROOT / 'app/web/risk.js'), str(ROOT / 'app/web/model.json'), json.dumps(a)], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


@pytest.mark.parametrize('age,applicable,reason', [
    ('39', False, 'age_out_of_range'), ('40', True, None), ('40.5', False, 'age_not_integer'), ('79', True, None), ('79.5', False, 'age_not_integer'),
    ('80', False, 'age_out_of_range'), ('25', False, 'age_out_of_range'), ('18', False, 'age_out_of_range'), ('100', False, 'age_out_of_range'),
    ('', False, 'age_missing'), ('abc', False, 'age_missing')])
def test_age_range_same_in_browser_and_server(age, applicable, reason):
    for base in (LOW, HIGH):
        a = {**base, 'age': age}
        if base is HIGH:
            a['startAge'] = '16'
        py, js = screening.assess(a), _browser_assess(a)
        assert (py['zone'] is not None) is applicable
        assert js['applicable'] is applicable
        assert py['zone'] == js['zone']
        if applicable:
            assert py['zone'] in screening.ZONES and py['reason'] is None
            assert py['probability'] == pytest.approx(js['probability'], abs=1e-12)
        else:
            assert py['probability'] is None and js['probability'] is None
            assert py['reason'] == reason and js['reasons'] == [reason]


def test_fractional_age_rejected_by_qr_and_validation():
    h = admin()
    c = new_campaign(h)
    for age in ('79.5', '40.5', '39.9'):
        assert submit(c['token'], {**HIGH, 'age': age}).status_code == 400
    assert screening.validate_answers({**HIGH, 'age': '79.5'}) == 'Возраст нужно указать целым числом полных лет'


def test_young_worker_gets_ticket_without_zone():
    h = admin()
    c = new_campaign(h)
    r = submit(c['token'], {**HIGH, 'age': '25', 'startAge': '16'})
    assert r.status_code == 200
    j = r.json()
    assert j['zone'] is None and j['probability'] is None and j['reason'] == 'age_out_of_range'
    con = sqlite3.connect(Path(os.environ['TYNYS_DATA_DIR']) / 'accounts.sqlite3')
    assert con.execute('SELECT zone, probability FROM tickets WHERE code = ? AND campaign_id = ?', (j['code'], c['id'])).fetchone() == (None, None)
    high = submit(c['token'], HIGH).json()['code']
    low = submit(c['token'], LOW).json()['code']
    camp = client.get(f"/api/campaigns/{c['id']}", headers=h).json()
    assert camp['counts'] == {**camp['counts'], 'total': 3, 'high': 1, 'low': 1, 'na': 1}
    # медработник видит талон без зоны (решение за ним), после жёлтой и красной зон
    assert [(t['code'], t['zone']) for t in camp['tickets']] == [(high, 'high'), (j['code'], None)]
    assert [t['code'] for t in client.get(f"/api/campaigns/{c['id']}?all=1", headers=h).json()['tickets']] == [high, j['code'], low]


def test_research_submit_drops_zone_outside_age_range():
    payload = {'consent': True, 'answers': {**HIGH, 'age': '30'}, 'risk': {'probability': 0.3, 'zone': 'medium', 'features': {'age': 40}}, 'model_version': 'x'}
    rid = client.post('/api/submit', json=payload).json()['id']
    con = sqlite3.connect(Path(os.environ['TYNYS_DATA_DIR']) / 'submissions.sqlite3')
    risk = json.loads(con.execute('SELECT risk_json FROM submissions WHERE id = ?', (rid,)).fetchone()[0])
    assert risk['zone'] is None and risk['probability'] is None and risk['reason'] == 'age_out_of_range'
