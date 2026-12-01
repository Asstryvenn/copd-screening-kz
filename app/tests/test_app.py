import io
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import time
import wave
from pathlib import Path

import numpy as np
import pytest

os.environ['TYNYS_DATA_DIR'] = tempfile.mkdtemp(prefix='tynys-test-')

from fastapi.testclient import TestClient  # noqa: E402

from app.server import audio, main  # noqa: E402
from app.server import risk as server_risk  # noqa: E402
from app.server.main import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
client = TestClient(app)
SR = 16000
DB = Path(os.environ['TYNYS_DATA_DIR']) / 'submissions.sqlite3'


def wav_bytes(x: np.ndarray, sr: int = SR) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype('<i2').tobytes())
    return buf.getvalue()


def fake_coughs(times, dur=8.0, seed=0):
    rng = np.random.default_rng(seed)
    x = rng.normal(0, 0.003, int(SR * dur)).astype('float32')
    for t in times:
        n = int(0.3 * SR)
        env = np.exp(-np.linspace(0, 6, n))
        x[int(t * SR): int(t * SR) + n] += (rng.normal(0, 0.3, n) * env).astype('float32')
    return x


@pytest.fixture(autouse=True)
def no_rate_limit(monkeypatch):
    monkeypatch.setitem(main.RATE_LIMITS, 'analyze', 0)
    monkeypatch.setitem(main.RATE_LIMITS, 'submit', 0)


# ---------- модель риска: JS и Python совпадают ----------
@pytest.fixture(scope='module')
def parity():
    out = subprocess.run(['node', str(ROOT / 'app/tests/parity.js')], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def test_js_matches_python_model(parity):
    r = parity
    assert r['n'] == 200
    assert r['maxDiff'] < 1e-9
    assert abs(r['packYearsFormer'] - 32.0) < 1e-9  # (50-18) лет * 20 сигарет / 20
    assert r['male'] == 1 and r['neverSmoker'] == 0
    assert r['zones'] == ['low', 'medium', 'high']


def test_js_matches_server_risk_on_random_answers(parity):
    model = server_risk.load_model()
    assert len(parity['answers']) == 300
    n_inapplicable = 0
    for c in parity['answers']:
        r = server_risk.assess(c['answers'], model)
        assert r['applicable'] == c['applicable']
        assert r['zone'] == c['zone']
        assert r['warnings'] == c['warnings']
        if r['applicable']:
            assert abs(r['probability'] - c['probability']) < 1e-9
        else:
            n_inapplicable += 1
            assert c['probability'] is None
    assert n_inapplicable > 0  # в случайной выборке есть возраст вне 40–79


def test_age_outside_40_79_gets_no_risk_category(parity):
    ac = parity['ageCases']
    for age in ('40', '79'):
        assert ac[age]['applicable'] is True and ac[age]['zone'] in ('low', 'medium', 'high')
    for age in ('18', '25', '39', '80', '95'):
        assert ac[age] == {'applicable': False, 'zone': None, 'reasons': ['age_out_of_range']}
    for age in ('', 'abc'):
        assert ac[age]['applicable'] is False and ac[age]['zone'] is None
    # то же на сервере
    base = {'sex': 'm', 'heightCm': 175, 'weightKg': 80, 'smoking': 'never'}
    assert server_risk.assess({**base, 'age': 39})['zone'] is None
    assert server_risk.assess({**base, 'age': 80})['zone'] is None
    assert server_risk.assess({**base, 'age': 40})['zone'] is not None
    assert server_risk.assess({**base, 'age': 79})['zone'] is not None


# ---------- сервер: заголовки и здоровье ----------
def test_health_and_security_headers():
    r = client.get('/api/health')
    assert r.status_code == 200 and r.json()['ok'] is True
    assert r.json()['detector'] == 'model'  # обученный детектор лежит в app/server/cough_detector.joblib
    assert r.headers['cache-control'] == 'no-store'
    h = client.get('/').headers
    assert h['x-frame-options'] == 'DENY'
    assert 'microphone=(self)' in h['permissions-policy']
    assert "script-src 'self'" in h['content-security-policy']
    assert client.get('/docs').status_code == 404 and client.get('/openapi.json').status_code == 404


def test_no_participant_list_over_network():
    for path in ('/api/submissions', '/api/export', '/data/submissions.sqlite3', '/../data/submissions.sqlite3'):
        r = client.get(path)
        assert r.status_code in (404, 405), path


# ---------- анализ кашля ----------
def test_analyze_finds_three_coughs():
    r = client.post('/api/cough/analyze', content=wav_bytes(fake_coughs([1.0, 3.0, 5.5])), headers={'content-type': 'audio/wav'})
    assert r.status_code == 200
    j = r.json()
    assert j['ok'] is True and j['n_coughs'] == 3
    assert j['duration_s'] == pytest.approx(8.0, abs=0.1)
    assert j['token'] and j['saved_summary']['n_coughs'] == 3


def test_analyze_rejects_silence_and_short_and_garbage():
    quiet = np.random.default_rng(1).normal(0, 0.0005, SR * 6).astype('float32')
    j = client.post('/api/cough/analyze', content=wav_bytes(quiet)).json()
    assert j['ok'] is False and j['quality'] in ('too_quiet', 'no_events') and 'token' not in j
    j = client.post('/api/cough/analyze', content=wav_bytes(quiet[: SR // 2])).json()
    assert j['ok'] is False and j['quality'] == 'too_short'
    assert client.post('/api/cough/analyze', content=b'').status_code == 400
    r = client.post('/api/cough/analyze', content=b'not audio at all' * 10)
    assert r.status_code == 400 and r.json()['detail']['code'] == 'bad_audio'
    assert client.post('/api/cough/analyze', content=b'0' * (7 * 1024 * 1024)).status_code == 413


def test_analyze_rejects_corrupted_and_odd_wav():
    good = wav_bytes(fake_coughs([1.0, 3.0]))
    assert client.post('/api/cough/analyze', content=good[:60]).status_code in (200, 400)  # обрезанный файл не роняет сервер
    broken = good[:20] + b'\xff' * 200
    assert client.post('/api/cough/analyze', content=broken).status_code == 400
    weird = wav_bytes(np.zeros(1000, dtype='float32'), sr=1000)  # частота 1 кГц
    assert client.post('/api/cough/analyze', content=weird).status_code == 400


def test_analyze_long_wav_is_truncated_quickly():
    x = fake_coughs([1.0, 3.0, 50.0], dur=150.0)  # 150 с (около 4,8 МБ)
    t = time.time()
    j = client.post('/api/cough/analyze', content=wav_bytes(x)).json()
    assert time.time() - t < 10
    assert j['duration_s'] == pytest.approx(30.0, abs=0.1)
    assert j['n_coughs'] == 2  # кашель на 50-й секунде за пределами 30 с


def test_analyze_refuses_playlists_and_unknown_formats():
    # HLS-плейлист: ffmpeg мог бы пойти по ссылкам. Формат не поддерживается, ffmpeg не запускается.
    playlist = b'#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nhttp://127.0.0.1:9/x.ts\n#EXT-X-ENDLIST\n'
    r = client.post('/api/cough/analyze', content=playlist)
    assert r.status_code == 400
    assert audio.sniff_format(playlist) is None
    assert audio.sniff_format(b'<html>' + b'0' * 20) is None


def _tmp_leftovers():
    roots = [Path(tempfile.gettempdir())] + ([Path('/dev/shm')] if os.path.isdir('/dev/shm') else [])
    return {p for r in roots for p in r.glob('tynys-*') if not p.name.startswith('tynys-test-')}


def test_audio_is_never_written_to_disk():
    data_dir = Path(os.environ['TYNYS_DATA_DIR'])
    before = {p.name for p in data_dir.iterdir()}
    tmp_before = _tmp_leftovers()
    client.post('/api/cough/analyze', content=wav_bytes(fake_coughs([1.0, 3.0])))
    after = {p.name for p in data_dir.iterdir()}
    assert before == after
    assert _tmp_leftovers() == tmp_before
    assert not any(p.suffix in ('.wav', '.webm', '.ogg', '.m4a', '.mp4') for p in data_dir.rglob('*'))


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='ffmpeg не установлен')
@pytest.mark.parametrize('ext,args', [('ogg', ['-c:a', 'libopus']), ('webm', ['-c:a', 'libopus']), ('m4a', ['-c:a', 'aac']), ('mp3', [])])
def test_analyze_accepts_other_formats_via_ffmpeg_and_cleans_up(tmp_path, ext, args):
    wav = tmp_path / 'a.wav'
    wav.write_bytes(wav_bytes(fake_coughs([1.0, 3.0, 5.5])))
    out = tmp_path / f'a.{ext}'
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', str(wav), *args, str(out)], check=True)
    tmp_before = _tmp_leftovers()
    r = client.post('/api/cough/analyze', content=out.read_bytes(), headers={'content-type': f'audio/{ext}'})
    assert r.status_code == 200 and r.json()['n_coughs'] == 3
    assert _tmp_leftovers() == tmp_before  # временные файлы (для m4a) удалены


def test_analyze_rate_limit(monkeypatch):
    monkeypatch.setitem(main.RATE_LIMITS, 'analyze', 2)
    main._hits.clear()
    codes = [client.post('/api/cough/analyze', content=b'x').status_code for _ in range(3)]
    assert codes[:2] == [400, 400] and codes[2] == 429
    main._hits.clear()


# ---------- сохранение ----------
ANSWERS = {'age': '58', 'sex': 'm', 'heightCm': '175', 'weightKg': '80', 'smoking': 'current', 'startAge': '18', 'cigsPerDay': '20',
           'cough': True, 'phlegm': False, 'wheeze': False, 'dyspnea': True, 'asthma': False, 'dust': '15', 'stove': False, 'bronchitis': False}
PAYLOAD = {
    'consent': True,
    'participant_code': 'KZ-001',
    'answers': {**ANSWERS, 'name': 'Иван Иванов', 'phone': '+77000000000'},
    'risk': {'probability': 0.2, 'zone': 'medium', 'features': {'age': 58}},
    'model_version': 'nhanes-lr-0.1',
}


def row(rid):
    con = sqlite3.connect(DB)
    try:
        return con.execute('SELECT answers_json, risk_json, cough_json, participant_code, model_version FROM submissions WHERE id=?', (rid,)).fetchone()
    finally:
        con.close()


def test_submit_requires_consent_and_validates_code():
    assert client.post('/api/submit', json={**PAYLOAD, 'consent': False}).status_code == 400
    assert client.post('/api/submit', json={**PAYLOAD, 'consent': 'yes'}).status_code == 400
    assert client.post('/api/submit', json={k: v for k, v in PAYLOAD.items() if k != 'consent'}).status_code == 400
    assert client.post('/api/submit', json={**PAYLOAD, 'participant_code': 'bad code!'}).status_code == 400
    assert client.post('/api/submit', json={**PAYLOAD, 'participant_code': 'Ж' * 5}).status_code == 400
    # похожие на телефон или ИИН коды не принимаем
    for c in ('77011234567', '870101300123', '8-701-123-45-67'):
        assert client.post('/api/submit', json={**PAYLOAD, 'participant_code': c}).status_code == 400, c
    assert client.post('/api/submit', json={**PAYLOAD, 'participant_code': 'KZ-0042'}).status_code == 200


@pytest.mark.parametrize('bad', [
    {'age': 'abc'}, {'age': 200}, {'age': 10}, {'age': 58.5}, {'sex': 'x'}, {'heightCm': 50}, {'weightKg': 1000},
    {'smoking': 'x' * 100}, {'cough': 'yes'}, {'dust': '99'}, {'startAge': 70}, {'cigsPerDay': 500},
    {'smoking': 'former', 'quitAge': None}, {'smoking': 'former', 'quitAge': 10}, {'stove': None},
    {'age': True}, {'weightKg': False}, {'heightCm': 'NaN'}, {'weightKg': 'Infinity'}, {'age': [55]}, {'sex': None},
])
def test_submit_rejects_bad_answers(bad):
    r = client.post('/api/submit', json={**PAYLOAD, 'answers': {**ANSWERS, **bad}})
    assert r.status_code == 422, bad
    assert 'Иван' not in r.text  # ответ на ошибку не повторяет введённые данные


def test_submit_rejects_too_large_and_bad_json():
    big = {**PAYLOAD, 'pad': 'x' * 20000}
    assert client.post('/api/submit', json=big).status_code == 413
    assert client.post('/api/submit', content=b'{not json', headers={'content-type': 'application/json'}).status_code == 400
    assert client.post('/api/submit', json=[1, 2]).status_code == 400


def test_submit_stores_only_allowed_fields_and_server_risk():
    # клиент присылает «высокий» риск с вероятностью 0.99 для человека с низким риском: сервер считает сам
    low = {**ANSWERS, 'age': 42, 'sex': 'f', 'smoking': 'never', 'cough': False, 'dyspnea': False}
    expected = server_risk.assess(Answers_dump(low))
    assert expected['zone'] == 'low'
    r = client.post('/api/submit', json={**PAYLOAD, 'answers': {**low, 'name': 'Иван'}, 'risk': {'probability': 0.99, 'zone': 'high'}, 'model_version': 'fake'})
    assert r.status_code == 200, r.text
    answers_json, risk_json, cough_json, code, mv = row(r.json()['id'])
    answers, risk = json.loads(answers_json), json.loads(risk_json)
    assert 'name' not in answers and 'phone' not in answers
    assert answers['age'] == 42 and answers['startAge'] is None  # у некурящих стаж не хранится
    assert risk['zone'] == 'low' and abs(risk['probability'] - expected['probability']) < 1e-12
    assert mv == server_risk.load_model()['version']
    assert json.loads(cough_json) is None and code == 'KZ-001'


def Answers_dump(a):
    return main.Answers.model_validate(a).model_dump()


def test_submit_out_of_range_age_stored_without_category():
    r = client.post('/api/submit', json={**PAYLOAD, 'answers': {**ANSWERS, 'age': 25, 'startAge': 18}})
    assert r.status_code == 200 and r.json()['zone'] is None and r.json()['applicable'] is False
    risk = json.loads(row(r.json()['id'])[1])
    assert risk['zone'] is None and risk['probability'] is None and risk['reasons'] == ['age_out_of_range']


def test_submit_cough_must_be_signed_by_server():
    j = client.post('/api/cough/analyze', content=wav_bytes(fake_coughs([1.0, 3.0, 5.5]))).json()
    cough = j['saved_summary']
    # без подписи
    assert client.post('/api/submit', json={**PAYLOAD, 'cough': cough}).status_code == 400
    # подделанное число кашлей
    fake = {**cough, 'n_coughs': 40}
    assert client.post('/api/submit', json={**PAYLOAD, 'cough': fake, 'cough_token': j['token']}).status_code == 400
    # лишнее поле со звуком
    assert client.post('/api/submit', json={**PAYLOAD, 'cough': {**cough, 'raw_audio': 'AAAA'}, 'cough_token': j['token']}).status_code == 422
    # настоящая сводка
    r = client.post('/api/submit', json={**PAYLOAD, 'cough': cough, 'cough_token': j['token']})
    assert r.status_code == 200, r.text
    stored = json.loads(row(r.json()['id'])[2])
    assert stored['n_coughs'] == 3 and 'raw_audio' not in json.dumps(stored)


def test_database_has_no_audio_or_identity_columns():
    client.post('/api/submit', json=PAYLOAD)
    con = sqlite3.connect(DB)
    cols = [c[1] for c in con.execute('PRAGMA table_info(submissions)')]
    blob = json.dumps(con.execute('SELECT * FROM submissions').fetchall(), ensure_ascii=False)
    con.close()
    assert cols == ['id', 'created_at', 'participant_code', 'answers_json', 'risk_json', 'cough_json', 'model_version']
    assert 'Иван' not in blob and '+7700' not in blob and 'RIFF' not in blob


def test_translations_complete_and_without_forbidden_words():
    out = subprocess.run(['node', str(ROOT / 'app/tests/i18n_check.js')], capture_output=True, text=True, check=True).stdout
    r = json.loads(out)
    assert r == {'onlyRu': [], 'onlyKk': [], 'missing': [], 'sameText': [], 'forbidden': []}


def test_submit_cough_after_browser_json_roundtrip():
    # JSON.stringify в браузере пишет 0.0 как 0 и 8.0 как 8: подпись всё равно должна совпасть
    j = client.post('/api/cough/analyze', content=wav_bytes(fake_coughs([1.0, 3.0, 5.5]))).json()
    cough = json.loads(json.dumps(j['saved_summary']))
    assert cough['features']['clipping'] == 0.0
    cough['features']['clipping'] = 0
    cough['duration_s'] = 8
    assert j['saved_summary']['duration_s'] == 8.0
    r = client.post('/api/submit', json={**PAYLOAD, 'cough': cough, 'cough_token': j['token']})
    assert r.status_code == 200, r.text


def test_export_csv_works_on_empty_database(tmp_path):
    env = {**os.environ, 'TYNYS_DATA_DIR': str(tmp_path)}
    out = subprocess.run([os.sys.executable, '-m', 'app.server.export_csv'], cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout
    assert out.startswith('id,created_at')


def test_cough_token_is_single_use():
    # одна запись кашля = одно сохранение: повтор той же подписи не размножает данные
    j = client.post('/api/cough/analyze', content=wav_bytes(fake_coughs([1.0, 3.0, 5.5]))).json()
    body = {**PAYLOAD, 'cough': j['saved_summary'], 'cough_token': j['token']}
    assert client.post('/api/submit', json=body).status_code == 200
    r = client.post('/api/submit', json=body)
    # две одинаковые записи в одну секунду получают разные подписи (в подписи случайная часть)
    j2 = client.post('/api/cough/analyze', content=wav_bytes(fake_coughs([1.0, 3.0, 5.5]))).json()
    assert j2['token'] != j['token']
    assert r.status_code == 409 and r.json()['detail']['code'] == 'cough_reused'


def test_compressed_multichannel_audio_does_not_blow_up_memory():
    # FLAC из тишины: 8 каналов, 96 кГц, 30 с весит десятки КБ, а целиком в float32 занимает ~90 МБ
    import tracemalloc
    import soundfile as sf
    buf = io.BytesIO()
    sf.write(buf, np.zeros((96000 * 30, 8), dtype='float32'), 96000, format='FLAC')
    data = buf.getvalue()
    assert len(data) < 200_000
    tracemalloc.start()
    x = audio.decode_audio(data)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert len(x) == 30 * SR
    # раньше пик был ~99 МБ (все 8 каналов сразу), теперь моно 30 с на 96 кГц + пересчёт частоты (~52 МБ)
    assert peak < 64 * 1024 * 1024, peak
    assert client.post('/api/cough/analyze', content=data).json()['quality'] == 'too_quiet'


def test_too_high_sample_rate_is_rejected():
    import soundfile as sf
    buf = io.BytesIO()
    sf.write(buf, np.zeros(192000, dtype='float32'), 192000, format='FLAC')
    assert client.post('/api/cough/analyze', content=buf.getvalue()).status_code == 400


def _count_rows():
    con = main.db()
    try:
        return con.execute('SELECT COUNT(*) FROM submissions').fetchone()[0]
    finally:
        con.close()


def test_test_data_is_validated_but_never_stored():
    # тестовые ответы или синтезированная запись: сервер проверяет всё, но в базу ничего не пишет
    before = _count_rows()
    r = client.post('/api/submit', json={**PAYLOAD, 'test': True})
    assert r.status_code == 200 and r.json()['stored'] is False and r.json()['id'] is None
    assert client.post('/api/submit', json={**PAYLOAD, 'test': True, 'answers': {**ANSWERS, 'age': 5}}).status_code == 422
    assert client.post('/api/submit', json={**PAYLOAD, 'test': 'yes'}).status_code == 422
    assert _count_rows() == before
    r = client.post('/api/submit', json=PAYLOAD)  # обычное сохранение по-прежнему работает
    assert r.json()['stored'] is True and _count_rows() == before + 1


def test_demo_server_stores_nothing(monkeypatch):
    monkeypatch.setattr(main, 'DEMO', True)
    assert client.get('/api/health').json()['demo'] is True
    before = _count_rows()
    j = client.post('/api/cough/analyze', content=wav_bytes(fake_coughs([1.0, 3.0, 5.5]))).json()
    r = client.post('/api/submit', json={**PAYLOAD, 'cough': j['saved_summary'], 'cough_token': j['token']})
    assert r.status_code == 200 and r.json()['stored'] is False and r.json()['demo'] is True
    assert _count_rows() == before
    # на демо-сервере подпись от другого экземпляра не мешает (сохранять всё равно нечего)
    r = client.post('/api/submit', json={**PAYLOAD, 'cough': j['saved_summary'], 'cough_token': '1.0000000000000000.bad'})
    assert r.status_code == 200 and r.json()['stored'] is False and _count_rows() == before
