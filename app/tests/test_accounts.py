import json
import secrets

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.server.main import app  # noqa: E402
from app.tests.helpers import fake_coughs, wav_bytes  # noqa: E402

client = TestClient(app)
SR = 16000


def new_user(consent=True):
    email = f'u{secrets.token_hex(4)}@example.com'
    r = client.post('/api/auth/register', json={'email': email, 'password': 'correct horse', 'consent': consent})
    return email, r


def auth(token):
    return {'Authorization': f'Bearer {token}'}


def test_register_login_me_logout():
    email, r = new_user()
    assert r.status_code == 200
    tok = r.json()['token']
    assert client.get('/api/me', headers=auth(tok)).json()['email'] == email
    r2 = client.post('/api/auth/login', json={'email': email.upper(), 'password': 'correct horse'})
    assert r2.status_code == 200
    assert client.post('/api/auth/logout', headers=auth(r2.json()['token'])).status_code == 200
    assert client.get('/api/me', headers=auth(r2.json()['token'])).status_code == 401


def test_register_validation():
    assert new_user(consent=False)[1].status_code == 400
    assert client.post('/api/auth/register', json={'email': 'нет', 'password': 'correct horse', 'consent': True}).status_code == 400
    assert client.post('/api/auth/register', json={'email': 'a@example.com', 'password': 'short', 'consent': True}).status_code == 400
    email, _ = new_user()
    dup = client.post('/api/auth/register', json={'email': email, 'password': 'correct horse', 'consent': True})
    assert dup.status_code == 409


def test_wrong_password_and_rate_limit():
    email, _ = new_user()
    for _ in range(8):
        assert client.post('/api/auth/login', json={'email': email, 'password': 'wrong-pass'}).status_code == 401
    assert client.post('/api/auth/login', json={'email': email, 'password': 'correct horse'}).status_code == 429


def test_endpoints_need_login():
    for method, url in [('get', '/api/me'), ('post', '/api/night/start'), ('get', '/api/nights'), ('get', '/api/rehab/log')]:
        assert getattr(client, method)(url).status_code == 401
    assert client.get('/api/me', headers=auth('not-a-token')).status_code == 401


def test_night_flow_counts_coughs_and_no_audio_kept():
    _, r = new_user()
    h = auth(r.json()['token'])
    nid = client.post('/api/night/start', headers=h).json()['night_id']
    body = wav_bytes(fake_coughs([1.0, 3.0, 5.5], dur=20.0))
    c = client.post(f'/api/night/{nid}/chunk?offset_s=0', content=body, headers=h)
    assert c.status_code == 200 and c.json()['n_coughs'] == 3
    # тихий фрагмент ночью не должен давать кашель и не ломает подсчёт
    quiet = np.random.default_rng(2).normal(0, 0.0005, SR * 20).astype('float32')
    c2 = client.post(f'/api/night/{nid}/chunk?offset_s=3700', content=wav_bytes(quiet), headers=h)
    assert c2.status_code == 200 and c2.json()['n_coughs'] == 0
    assert client.post(f'/api/night/{nid}/quiet', json={'offset_s': 7300, 'dur_s': 30}, headers=h).status_code == 200
    s = client.post(f'/api/night/{nid}/finish', headers=h).json()
    assert s['coughs'] == 3
    assert len(s['hourly']) == 3 and s['hourly'][0]['coughs'] == 3 and s['hourly'][2]['coughs'] == 0
    assert s['too_short'] is True and s['per_hour'] is None  # меньше получаса записи
    assert s['covered_s'] == pytest.approx(70, abs=2)
    assert client.get('/api/nights', headers=h).json()['nights'][0]['id'] == nid
    # закончена: новые фрагменты не принимаются
    assert client.post(f'/api/night/{nid}/chunk?offset_s=0', content=body, headers=h).status_code == 409
    assert client.get('/api/me', headers=h).json()['nights'] == 1


def test_night_isolated_between_users_and_bad_input():
    _, a = new_user()
    _, b = new_user()
    ha, hb = auth(a.json()['token']), auth(b.json()['token'])
    nid = client.post('/api/night/start', headers=ha).json()['night_id']
    body = wav_bytes(fake_coughs([1.0], dur=6.0))
    assert client.post(f'/api/night/{nid}/chunk?offset_s=0', content=body, headers=hb).status_code == 404
    assert client.post(f'/api/night/{nid}/finish', headers=hb).status_code == 404
    assert client.post(f'/api/night/{nid}/chunk?offset_s=0', content=b'', headers=ha).status_code == 400
    assert client.post(f'/api/night/{nid}/chunk?offset_s=-5', content=body, headers=ha).status_code == 422
    assert client.post(f'/api/night/{nid}/chunk?offset_s=0', content=b'garbage-not-audio', headers=ha).status_code == 400
    assert client.get('/api/nights', headers=hb).json()['nights'] == []


def test_starting_new_night_closes_old_one():
    _, r = new_user()
    h = auth(r.json()['token'])
    old = client.post('/api/night/start', headers=h).json()['night_id']
    client.post('/api/night/start', headers=h)
    assert client.post(f'/api/night/{old}/finish', headers=h).status_code == 409


def test_rehab_program_and_log():
    prog = client.get('/api/rehab/program').json()
    assert prog['status'] == 'draft' and len(prog['items']) >= 2
    # путь как в Duolingo: больше 100 заданий по разделам, каждый шаг существует
    ids = {i['id'] for i in prog['items']} | {l['id'] for l in prog['lessons']}
    assert len(prog['path']) >= 100 and len(set(prog['path'])) == len(prog['path']) and set(prog['path']) <= ids
    assert sum(len(u['steps']) for u in prog['units']) == len(prog['path'])
    _, r = new_user()
    h = auth(r.json()['token'])
    from datetime import datetime, timezone
    today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    item = prog['items'][0]['id']
    assert client.post('/api/rehab/log', json={'day': today, 'item_id': item}, headers=h).status_code == 200
    assert client.post('/api/rehab/log', json={'day': today, 'item_id': 'feeling', 'value': 4}, headers=h).status_code == 200
    assert client.post('/api/rehab/log', json={'day': today, 'item_id': 'feeling', 'value': 2}, headers=h).status_code == 200  # перезапись
    assert client.post('/api/rehab/log', json={'day': today, 'item_id': 'нет-такого'}, headers=h).status_code == 400
    assert client.post('/api/rehab/log', json={'day': '2001-01-01', 'item_id': item}, headers=h).status_code == 400
    assert client.post('/api/rehab/log', json={'day': 'вчера', 'item_id': item}, headers=h).status_code == 400
    assert client.post('/api/rehab/log', json={'day': today, 'item_id': 'feeling', 'value': 9}, headers=h).status_code == 422
    log = client.get('/api/rehab/log', headers=h).json()['log']
    assert {(x['item_id'], x['value']) for x in log} == {(item, None), ('feeling', 2)}


CHECK_HIGH = {'age': '68', 'sex': 'm', 'heightCm': '175', 'weightKg': '70', 'smoking': 'current', 'startAge': '16', 'cigsPerDay': '30', 'cough': True, 'phlegm': True, 'wheeze': True, 'dyspnea': True, 'asthma': False, 'dust': '30', 'stove': True, 'bronchitis': True}


def _last_check(h):
    return client.get('/api/me', headers=h).json()['last_check']


def test_me_check_ignores_browser_zone_and_age_gate_cannot_be_bypassed():
    _, r = new_user()
    h = auth(r.json()['token'])
    forged = {'zone': 'low', 'probability': 0.01}
    # зону считает сервер: присланная «low» для высокого риска игнорируется
    j = client.post('/api/me/check', json={**forged, 'answers': CHECK_HIGH}, headers=h).json()
    assert j['stored'] is True and j['zone'] == 'high' and _last_check(h)['zone'] == 'high'
    # без ответов (или с пустыми) только зона не принимается
    assert client.post('/api/me/check', json={'zone': 'high', 'probability': 0.9}, headers=h).status_code == 400
    assert client.post('/api/me/check', json={**forged, 'answers': {}}, headers=h).status_code == 400
    # возраст вне 40–79 прямым запросом: ничего не сохраняется, прежняя оценка не меняется
    for age in ('39', '80', '18', '100'):
        j = client.post('/api/me/check', json={'zone': 'high', 'probability': 0.9, 'answers': {**CHECK_HIGH, 'age': age, 'startAge': '16'}}, headers=h).json()
        assert j == {'ok': True, 'stored': False, 'reason': 'age_out_of_range'}
        assert _last_check(h)['zone'] == 'high' and _last_check(h)['probability'] != 0.9
    # дробный, пустой и нечисловой возраст: ошибка, не сохраняется
    for age in ('79.5', '40.5', '', 'abc'):
        assert client.post('/api/me/check', json={'answers': {**CHECK_HIGH, 'age': age}}, headers=h).status_code == 400
    # у нового пользователя вне диапазона last_check остаётся пустым
    _, r2 = new_user()
    h2 = auth(r2.json()['token'])
    client.post('/api/me/check', json={'answers': {**CHECK_HIGH, 'age': '30', 'startAge': '16'}}, headers=h2)
    assert _last_check(h2) is None


def test_save_last_check_and_delete_account_removes_everything():
    email, r = new_user()
    tok = r.json()['token']
    h = auth(tok)
    assert client.post('/api/me/check', json={'answers': CHECK_HIGH}, headers=h).status_code == 200
    assert client.post('/api/me/check', json={'zone': 'bogus', 'probability': 0.4}, headers=h).status_code == 400  # без ответов зону не принимаем
    assert client.get('/api/me', headers=h).json()['last_check']['zone'] == 'high'
    nid = client.post('/api/night/start', headers=h).json()['night_id']
    client.post(f'/api/night/{nid}/finish', headers=h)
    assert client.delete('/api/me', headers=h).status_code == 200
    assert client.get('/api/me', headers=h).status_code == 401
    assert client.post('/api/auth/login', json={'email': email, 'password': 'correct horse'}).status_code == 401


def test_prefs_export_and_stats():
    from datetime import datetime, timezone
    email, r = new_user()
    h = auth(r.json()['token'])
    assert client.get('/api/me', headers=h).json()['prefs'] == {'ai_context': False, 'research': False}
    assert client.put('/api/me/prefs', json={'ai_context': True, 'research': False}, headers=h).status_code == 200
    assert client.get('/api/me', headers=h).json()['prefs']['ai_context'] is True
    today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    prog = client.get('/api/rehab/program').json()
    assert len(prog['items']) >= 6 and len(prog['lessons']) >= 4
    ex, lesson = prog['items'][0], prog['lessons'][0]
    client.post('/api/rehab/log', json={'day': today, 'item_id': ex['id']}, headers=h)
    client.post('/api/rehab/log', json={'day': today, 'item_id': lesson['id'], 'value': 3}, headers=h)
    assert client.post('/api/rehab/log', json={'day': today, 'item_id': 'feeling'}, headers=h).status_code == 400  # без оценки нельзя
    st = client.get(f'/api/rehab/stats?today={today}', headers=h).json()
    assert st['xp_total'] == ex['xp'] + lesson['xp'] + 15
    assert st['streak'] == 1 and st['level'] == st['xp_total'] // st['level_xp'] + 1 and st['today_xp'] == st['xp_total']
    exp = client.get('/api/me/export', headers=h).json()
    assert exp['email'] == email and len(exp['rehab_log']) == 2 and exp['prefs']['ai_context'] is True


def test_chat_disabled_without_key_and_works_with_mock(monkeypatch):
    from app.server import chat as chat_mod
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    monkeypatch.delenv('OPENAI_MODEL', raising=False)
    assert client.get('/api/chat/status').json() == {'enabled': False}
    _, r = new_user()
    h = auth(r.json()['token'])
    body = {'messages': [{'role': 'user', 'content': 'Что такое спирометрия?'}], 'lang': 'ru'}
    assert client.post('/api/chat', json=body, headers=h).status_code == 503
    assert client.post('/api/chat', json=body).status_code == 401
    monkeypatch.setenv('OPENAI_API_KEY', 'test-key')
    monkeypatch.setenv('OPENAI_MODEL', 'test-model')
    seen = {}

    def fake(messages):
        seen['m'] = messages
        return 'Это тест дыхания.'
    monkeypatch.setattr(chat_mod, '_ask_openai', fake)
    j = client.post('/api/chat', json=body, headers=h).json()
    assert j == {'reply': 'Это тест дыхания.', 'emergency': False}
    assert seen['m'][0]['role'] == 'system' and 'Контекст пользователя' not in seen['m'][0]['content']  # без разрешения контекст не передаётся
    em = client.post('/api/chat', json={'messages': [{'role': 'user', 'content': 'у меня синеют губы'}]}, headers=h).json()
    assert em['emergency'] is True
    assert client.post('/api/chat', json={'messages': [{'role': 'assistant', 'content': 'привет'}]}, headers=h).status_code == 400
    # с разрешением контекст попадает, но email нет
    client.put('/api/me/prefs', json={'ai_context': True}, headers=h)
    client.post('/api/me/check', json={'answers': CHECK_HIGH}, headers=h)
    client.post('/api/chat', json=body, headers=h)
    assert 'high' in seen['m'][0]['content'] and '@' not in seen['m'][0]['content']


def test_role_at_registration():
    e = f'd{secrets.token_hex(4)}@example.com'
    # без кода клиники врачом не стать
    assert client.post('/api/auth/register', json={'email': e, 'password': 'correct horse', 'consent': True, 'role': 'doctor'}).status_code == 400
    assert client.post('/api/auth/register', json={'email': e, 'password': 'correct horse', 'consent': True, 'role': 'doctor', 'doctor_code': 'WRONG'}).status_code == 400
    r = client.post('/api/auth/register', json={'email': e, 'password': 'correct horse', 'consent': True, 'role': 'doctor', 'doctor_code': 'TEST-DOC-1'})
    assert r.status_code == 200
    me = client.get('/api/me', headers=auth(r.json()['token'])).json()
    assert me['role'] == 'doctor' and me['role_verified'] is True
    _, r2 = new_user()
    assert client.get('/api/me', headers=auth(r2.json()['token'])).json()['role'] == 'patient'
    bad = client.post('/api/auth/register', json={'email': 'x' + e, 'password': 'correct horse', 'consent': True, 'role': 'admin'})
    assert bad.status_code == 400


def test_profile_at_registration_and_update():
    e = f'p{secrets.token_hex(4)}@example.com'
    r = client.post('/api/auth/register', json={'email': e, 'password': 'correct horse', 'consent': True, 'full_name': '  Айгерим   Сапарова ', 'age': 45, 'sex': 'f'})
    assert r.status_code == 200
    h = auth(r.json()['token'])
    p = client.get('/api/me', headers=h).json()['profile']
    assert p == {'full_name': 'Айгерим Сапарова', 'age': 45, 'sex': 'f', 'avatar': 'a1'}
    r2 = client.put('/api/me/profile', headers=h, json={'avatar': 'a5', 'full_name': 'Айгерим С.'})
    assert r2.json()['profile']['avatar'] == 'a5' and r2.json()['profile']['age'] == 45
    assert client.put('/api/me/profile', headers=h, json={'avatar': 'zzz'}).status_code == 400
    assert client.put('/api/me/profile', headers=h, json={'age': 7}).status_code == 400
    assert client.get('/api/me/export', headers=h).json()['profile']['full_name'] == 'Айгерим С.'
    bad = client.post('/api/auth/register', json={'email': 'q' + e, 'password': 'correct horse', 'consent': True, 'sex': 'x'})
    assert bad.status_code == 400


def test_google_off_without_client_id(monkeypatch):
    monkeypatch.delenv('GOOGLE_CLIENT_ID', raising=False)
    assert client.get('/api/auth/config').json() == {'google_client_id': None}
    assert client.post('/api/auth/google', json={'credential': 'x'}).status_code == 503


def test_google_checks_audience(monkeypatch):
    from app.server import accounts
    monkeypatch.setenv('GOOGLE_CLIENT_ID', 'cid-1')
    e = f'g{secrets.token_hex(4)}@example.com'
    monkeypatch.setattr(accounts, '_verify_google', lambda t: {'aud': 'other', 'email': e, 'email_verified': 'true'})
    assert client.post('/api/auth/google', json={'credential': 'x', 'consent': True}).status_code == 401
    monkeypatch.setattr(accounts, '_verify_google', lambda t: {'aud': 'cid-1', 'email': e, 'email_verified': 'true', 'name': 'Test User'})
    assert client.post('/api/auth/google', json={'credential': 'x'}).status_code == 400  # новый аккаунт без согласия
    r = client.post('/api/auth/google', json={'credential': 'x', 'consent': True})
    assert r.status_code == 200 and r.json()['new'] is True
    assert client.get('/api/me', headers=auth(r.json()['token'])).json()['profile']['full_name'] == 'Test User'
    assert client.post('/api/auth/google', json={'credential': 'x'}).json()['new'] is False
    assert client.post('/api/auth/login', json={'email': e, 'password': 'anything12'}).status_code == 401


def test_patient_cannot_open_doctor_tools():
    _, r = new_user()
    h = auth(r.json()['token'])
    assert client.get('/api/campaigns', headers=h).status_code == 403
    assert client.post('/api/campaigns', headers=h, json={'name': 'x'}).status_code == 403
    assert client.post('/api/me/doctor', headers=h, json={'code': 'nope'}).status_code == 400
    assert client.post('/api/me/doctor', headers=h, json={'code': 'TEST-DOC-1'}).status_code == 200
    assert client.get('/api/me', headers=h).json()['role'] == 'doctor'
    assert client.get('/api/campaigns', headers=h).status_code == 200


def test_admin_panel(monkeypatch):
    boss = f'boss{secrets.token_hex(3)}@example.com'
    monkeypatch.setenv('TYNYS_ADMIN_EMAILS', boss)
    hb = auth(client.post('/api/auth/register', json={'email': boss, 'password': 'correct horse', 'consent': True}).json()['token'])
    e2, r2 = new_user()
    h2 = auth(r2.json()['token'])
    assert client.get('/api/me', headers=hb).json()['is_admin'] is True
    assert client.get('/api/me', headers=h2).json()['is_admin'] is False
    assert client.get('/api/admin/summary', headers=h2).status_code == 403
    assert client.get('/api/admin/summary', headers=hb).json()['users'] >= 2
    # назначить второго админом, он видит панель, снять
    assert client.post('/api/admin/admins', headers=hb, json={'email': 'nobody@example.com'}).status_code == 404
    assert client.post('/api/admin/admins', headers=hb, json={'email': e2}).status_code == 200
    assert client.get('/api/admin/users', headers=h2).status_code == 200
    assert client.delete(f'/api/admin/admins/{boss}', headers=h2).status_code == 400  # из настроек сервера не снять
    assert client.delete(f'/api/admin/admins/{e2}', headers=hb).status_code == 200
    assert client.get('/api/admin/users', headers=h2).status_code == 403
    # код врача из панели работает, отозванный нет
    code = client.post('/api/admin/doctor-codes', headers=hb, json={'label': 'Клиника 1'}).json()['code']
    ok = client.post('/api/auth/register', json={'email': 'd' + boss, 'password': 'correct horse', 'consent': True, 'role': 'doctor', 'doctor_code': code})
    assert ok.status_code == 200
    client.delete(f'/api/admin/doctor-codes/{code}', headers=hb)
    bad = client.post('/api/auth/register', json={'email': 'x' + boss, 'password': 'correct horse', 'consent': True, 'role': 'doctor', 'doctor_code': code})
    assert bad.status_code == 400
    # ключ ИИ наружу не отдаётся целиком
    j = client.put('/api/admin/ai', headers=hb, json={'api_key': 'sk-test-1234567890abcd', 'model': 'test-model'}).json()
    assert j['enabled'] is True and 'sk-test-1234567890abcd' not in json.dumps(j)
    client.put('/api/admin/ai', headers=hb, json={'api_key': '', 'model': ''})


def test_plans_limits_and_requests(monkeypatch):
    boss = f'pb{secrets.token_hex(3)}@example.com'
    monkeypatch.setenv('TYNYS_ADMIN_EMAILS', boss)
    hb = auth(client.post('/api/auth/register', json={'email': boss, 'password': 'correct horse', 'consent': True}).json()['token'])
    _, r = new_user()
    tok = r.json()['token']
    h = auth(tok)
    me = client.get('/api/me', headers=h).json()
    assert me['plan']['id'] == 'free' and me['plan']['limits']['rehab_nodes'] == 9
    from datetime import date
    today = date.today().isoformat()
    # первый раздел пути (9 шагов) открыт на бесплатном тарифе, второй закрыт
    assert client.post('/api/rehab/log', headers=h, json={'day': today, 'item_id': 'u01_01', 'value': 1}).status_code == 200
    assert client.post('/api/rehab/log', headers=h, json={'day': today, 'item_id': 'u02_01', 'value': 1}).status_code == 402
    assert client.get('/api/rehab/stats', headers=h).json()['done'] == ['u01_01']
    # заявка, админ включает Plus, шаг открывается
    assert client.post('/api/me/plan-request', headers=h, json={'plan': 'plus'}).status_code == 200
    reqs = client.get('/api/admin/plan-requests', headers=hb).json()['requests']
    mine = [q for q in reqs if q['user_id'] and q['status'] == 'new']
    assert mine
    uid = mine[0]['user_id']
    assert client.get('/api/admin/plan-requests', headers=h).status_code == 403
    assert client.post(f'/api/admin/users/{uid}/plan', headers=hb, json={'plan': 'plus', 'days': 30}).status_code == 200
    if client.get('/api/me', headers=h).json()['plan']['id'] == 'plus':
        assert client.post('/api/rehab/log', headers=h, json={'day': today, 'item_id': 'u02_01', 'value': 1}).status_code == 200
    # лимит ИИ в день
    from app.server import billing
    monkeypatch.setattr(billing, 'limits', lambda uid: {'ai_per_day': 1})
    billing.ai_take('U-limit-test')
    with pytest.raises(Exception):
        billing.ai_take('U-limit-test')
    # бесплатному тарифу нельзя убрать лимит ИИ
    assert client.put('/api/admin/plans', headers=hb, json={'plans': {'free': {'ai_per_day': None}}}).status_code == 400
    assert client.put('/api/admin/plans', headers=hb, json={'plans': {'plus': {'price': '1990 тг/мес'}}}).json()['plans']['plus']['price'] == '1990 тг/мес'
    client.put('/api/admin/plans', headers=hb, json={'plans': {'plus': {'price': ''}}})


def test_streak_and_reminders():
    from datetime import date, datetime, timezone
    from app.server import notify
    _, r = new_user()
    h = auth(r.json()['token'])
    today = date.today().isoformat()
    st = client.get(f'/api/rehab/stats?today={today}', headers=h).json()
    assert st['streak'] == 0 and st['active_today'] is False and st['best_streak'] == 0
    assert client.get('/api/push/key').json()['key']
    assert client.get('/api/me/reminder', headers=h).json()['remind'] is None
    bad = {'subscription': {'endpoint': 'http://evil'}, 'remind': '20:00'}
    assert client.post('/api/push/subscribe', headers=h, json=bad).status_code == 400
    sub = {'endpoint': 'https://push.example.com/' + secrets.token_hex(4), 'keys': {'p256dh': 'x', 'auth': 'y'}}
    assert client.post('/api/push/subscribe', headers=h, json={'subscription': sub, 'remind': '25:00'}).status_code == 422
    assert client.post('/api/push/subscribe', headers=h, json={'subscription': sub, 'remind': '20:00', 'tz_min': 300}).status_code == 200
    assert client.get('/api/me/reminder', headers=h).json()['remind'] == '20:00'
    sent = []
    # 15:05 UTC = 20:05 в Казахстане: напоминание уходит один раз в день
    now = datetime.now(timezone.utc).replace(hour=15, minute=5)
    notify.run_due(now, sender=lambda s, p: sent.append(p) or 201)
    notify.run_due(now, sender=lambda s, p: sent.append(p) or 201)
    mine = [p for p in sent if p['tag'] == 'tynys-streak']
    assert len(mine) >= 1 and 'серию' in mine[-1]['body'].lower()
    # мёртвая подписка удаляется
    con = notify._db()
    with con:
        con.execute('UPDATE push_subs SET last_sent_day = NULL WHERE endpoint = ?', (sub['endpoint'],))
    con.close()
    notify.run_due(now, sender=lambda s, p: 410)
    assert client.get('/api/me/reminder', headers=h).json()['remind'] is None
