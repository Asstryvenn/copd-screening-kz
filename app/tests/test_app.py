import io
import json
import os
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault('TYNYS_DATA_DIR', tempfile.mkdtemp(prefix='tynys-test-'))

from fastapi.testclient import TestClient  # noqa: E402

from app.server.main import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
client = TestClient(app)
SR = 16000


def wav_bytes(x: np.ndarray) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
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


def test_js_matches_python_model():
    out = subprocess.run(['node', str(ROOT / 'app/tests/parity.js')], capture_output=True, text=True, check=True).stdout
    r = json.loads(out)
    assert r['n'] == 200
    assert r['maxDiff'] < 1e-9
    assert abs(r['packYearsFormer'] - 32.0) < 1e-9  # (50-18) лет * 20 сигарет / 20
    assert r['male'] == 1 and r['ageClamp'] == 79 and r['neverSmoker'] == 0
    assert r['zones'] == ['low', 'medium', 'high']


def test_health_and_security_headers():
    r = client.get('/api/health')
    assert r.status_code == 200 and r.json()['ok'] is True
    h = client.get('/').headers
    assert h['x-frame-options'] == 'DENY'
    assert 'microphone=(self)' in h['permissions-policy']
    assert "script-src 'self'" in h['content-security-policy']


def test_analyze_finds_three_coughs():
    r = client.post('/api/cough/analyze', content=wav_bytes(fake_coughs([1.0, 3.0, 5.5])), headers={'content-type': 'audio/wav'})
    assert r.status_code == 200
    j = r.json()
    assert j['ok'] is True and j['n_coughs'] == 3
    assert j['duration_s'] == pytest.approx(8.0, abs=0.1)


def test_analyze_rejects_silence_and_short_and_garbage():
    quiet = np.random.default_rng(1).normal(0, 0.0005, SR * 6).astype('float32')
    j = client.post('/api/cough/analyze', content=wav_bytes(quiet)).json()
    assert j['ok'] is False and j['quality'] in ('too_quiet', 'no_events')
    j = client.post('/api/cough/analyze', content=wav_bytes(quiet[: SR // 2])).json()
    assert j['ok'] is False and j['quality'] == 'too_short'
    assert client.post('/api/cough/analyze', content=b'').status_code == 400
    assert client.post('/api/cough/analyze', content=b'not audio at all' * 10).status_code == 400
    assert client.post('/api/cough/analyze', content=b'0' * (7 * 1024 * 1024)).status_code == 413


def test_audio_is_never_written_to_disk():
    data_dir = Path(os.environ['TYNYS_DATA_DIR'])
    before = {p.name for p in data_dir.iterdir()}
    client.post('/api/cough/analyze', content=wav_bytes(fake_coughs([1.0, 3.0])))
    after = {p.name for p in data_dir.iterdir()}
    assert before == after
    assert not any(p.suffix in ('.wav', '.webm', '.ogg') for p in data_dir.rglob('*'))


PAYLOAD = {
    'consent': True,
    'participant_code': 'KZ-001',
    'answers': {'age': '58', 'sex': 'm', 'smoking': 'current', 'cough': True, 'name': 'Иван Иванов', 'phone': '+77000000000'},
    'risk': {'probability': 0.2, 'zone': 'medium', 'features': {'age': 58}},
    'cough': {'n_coughs': 3, 'duration_s': 8.0, 'quality': 'good', 'features': {'snr_db': 30}, 'raw_audio': 'SHOULD NOT BE SAVED'},
    'model_version': 'nhanes-lr-0.1',
}


def test_submit_requires_consent_and_validates_code():
    assert client.post('/api/submit', json={**PAYLOAD, 'consent': False}).status_code == 400
    assert client.post('/api/submit', json={**PAYLOAD, 'participant_code': 'bad code!'}).status_code == 400
    assert client.post('/api/submit', json={**PAYLOAD, 'answers': {'smoking': 'x' * 100}}).status_code == 400


def test_submit_stores_only_allowed_fields():
    r = client.post('/api/submit', json=PAYLOAD)
    assert r.status_code == 200
    rid = r.json()['id']
    import sqlite3
    con = sqlite3.connect(Path(os.environ['TYNYS_DATA_DIR']) / 'submissions.sqlite3')
    row = con.execute('SELECT answers_json, cough_json, participant_code FROM submissions WHERE id=?', (rid,)).fetchone()
    answers, cough = json.loads(row[0]), json.loads(row[1])
    assert 'name' not in answers and 'phone' not in answers      # посторонние поля отброшены
    assert answers['age'] == '58'
    assert 'raw_audio' not in cough
    assert row[2] == 'KZ-001'


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='ffmpeg не установлен')
def test_analyze_accepts_other_formats_via_ffmpeg(tmp_path):
    wav = tmp_path / 'a.wav'
    wav.write_bytes(wav_bytes(fake_coughs([1.0, 3.0, 5.5])))
    ogg = tmp_path / 'a.ogg'
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', str(wav), str(ogg)], check=True)
    r = client.post('/api/cough/analyze', content=ogg.read_bytes(), headers={'content-type': 'audio/ogg'})
    assert r.status_code == 200 and r.json()['n_coughs'] == 3


def test_dc_offset_does_not_hide_coughs():
    """Постоянный сдвиг сигнала (бывает у некоторых микрофонов) не должен прятать кашель.
    До исправления find_events считал сдвиг шумом и не находил ни одного события."""
    from app.server import audio
    x = fake_coughs([1.0, 3.0, 5.5]) * 0.2  # тихий кашель, сдвиг сравним с громкостью (как в наборе EPFL)
    base = audio.find_events(x)[0]
    shifted = audio.find_events(x - 0.06)[0]
    assert len(base) == 3
    assert len(shifted) == len(base)
    r = client.post('/api/cough/analyze', content=wav_bytes(x - 0.06), headers={'content-type': 'audio/wav'}).json()
    assert len(r['events']) == 3
