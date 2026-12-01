"""Звук кашля: чтение записи, поиск звуковых событий, признаки и детектор кашля.

Один и тот же код используется и при обучении (ml/src/train_cough.py), и на сервере, поэтому признаки совпадают.
Зависимости: numpy, scipy, soundfile, (по желанию) ffmpeg для форматов вроде webm/m4a.
"""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass

import numpy as np

SR = 16000
N_FFT = 512
HOP = 160  # 10 мс
N_MELS = 32
MAX_SECONDS = 30


# ---------- чтение ----------
# Какие форматы принимаем. Формат определяем по первым байтам и передаём ffmpeg явно:
# так ffmpeg не будет «угадывать» формат (например, плейлист со ссылками на чужие адреса или файлы).
_FFMPEG_DEMUXER = {'ogg': 'ogg', 'webm': 'matroska', 'mp4': 'mov', 'mp3': 'mp3', 'amr': 'amr', 'wav': 'wav', 'flac': 'flac'}
_SEEKABLE_ONLY = {'mp4'}  # mp4/m4a часто нельзя читать из потока: нужен временный файл
MIN_SR, MAX_SR = 8000, 96000  # телефоны пишут 44,1–48 кГц; выше не нужно и дорого
FFMPEG_TIMEOUT_S = 15


def sniff_format(data: bytes):
    """Формат записи по сигнатуре или None, если формат не поддерживаем."""
    h = data[:16]
    if h[:4] == b'RIFF' and h[8:12] == b'WAVE':
        return 'wav'
    if h[:4] == b'fLaC':
        return 'flac'
    if h[:4] == b'OggS':
        return 'ogg'
    if h[:4] == b'\x1a\x45\xdf\xa3':
        return 'webm'
    if h[4:8] == b'ftyp':
        return 'mp4'
    if h[:3] == b'ID3' or (len(h) > 1 and h[0] == 0xFF and (h[1] & 0xE0) == 0xE0):
        return 'mp3'
    if h[:6] == b'#!AMR\n':
        return 'amr'
    return None


def _private_tmp_root():
    """Временную папку берём в памяти (/dev/shm), если она есть, чтобы запись не попадала на диск."""
    shm = '/dev/shm'
    return shm if os.path.isdir(shm) and os.access(shm, os.W_OK) else None


def _decode_ffmpeg(data: bytes, fmt: str) -> np.ndarray:
    ff = shutil.which('ffmpeg')
    if not ff:
        raise ValueError('Не удалось прочитать запись. Для этого формата на сервере нужен ffmpeg.')
    base = [ff, '-nostdin', '-hide_banner', '-loglevel', 'error', '-threads', '1']
    out_args = ['-vn', '-ac', '1', '-ar', str(SR), '-t', str(MAX_SECONDS), '-f', 'f32le', 'pipe:1']
    demux = ['-f', _FFMPEG_DEMUXER[fmt]]
    try:
        if fmt in _SEEKABLE_ONLY:
            # Файл живёт только на время декодирования в личной папке (права 0700) и удаляется в любом случае.
            with tempfile.TemporaryDirectory(prefix='tynys-', dir=_private_tmp_root()) as d:
                src = os.path.join(d, 'in')
                with open(src, 'wb') as f:
                    f.write(data)
                cmd = base + ['-protocol_whitelist', 'file'] + demux + ['-i', src] + out_args
                r = subprocess.run(cmd, capture_output=True, timeout=FFMPEG_TIMEOUT_S, check=True)
        else:
            cmd = base + ['-protocol_whitelist', 'pipe'] + demux + ['-i', 'pipe:0'] + out_args
            r = subprocess.run(cmd, input=data, capture_output=True, timeout=FFMPEG_TIMEOUT_S, check=True)
    except (subprocess.SubprocessError, OSError) as e:
        raise ValueError('Не удалось прочитать запись этого формата.') from e
    x = np.frombuffer(r.stdout, dtype='<f4').astype(np.float32)
    if not len(x):
        raise ValueError('В записи нет звука.')
    return x


def decode_audio(data: bytes) -> np.ndarray:
    """Байты записи -> моно float32 на 16 кГц, не длиннее MAX_SECONDS.

    Всё происходит в памяти. Исключение: mp4/m4a через ffmpeg (временный файл в /dev/shm или
    системной временной папке, удаляется сразу после декодирования). Звук нигде не сохраняется.
    """
    import soundfile as sf

    fmt = sniff_format(data)
    if fmt is None:
        raise ValueError('Формат записи не поддерживается. Подойдут WAV, OGG, WebM, MP4/M4A, MP3, FLAC.')
    if fmt in ('wav', 'flac'):
        try:
            with sf.SoundFile(io.BytesIO(data)) as f:
                sr = int(f.samplerate)
                if not (MIN_SR <= sr <= MAX_SR) or not (1 <= f.channels <= 8):
                    raise ValueError('Необычные параметры записи (частота или число каналов).')
                # Читаем не больше MAX_SECONDS и кусками по 1 с, сразу сводя каналы в моно.
                # Так сжатый файл (FLAC из тишины весит десятки КБ) не раздувается в памяти
                # до сотен МБ: в памяти только моно-сигнал не длиннее 30 с.
                want = min(f.frames, MAX_SECONDS * sr) if f.frames > 0 else MAX_SECONDS * sr
                parts, got = [], 0
                while got < want:
                    blk = f.read(frames=min(sr, want - got), dtype='float32', always_2d=True)
                    if not len(blk):
                        break
                    parts.append(blk.mean(axis=1))
                    got += len(blk)
                x = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
        except ValueError:
            raise
        except Exception:  # noqa: BLE001  (например, WAV с необычным кодеком)
            x, sr = _decode_ffmpeg(data, fmt), SR
    else:
        x, sr = _decode_ffmpeg(data, fmt), SR
    x = np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)
    if sr != SR:
        x = resample(x, sr, SR)
    return np.clip(x, -1.0, 1.0).astype(np.float32)


def resample(x: np.ndarray, sr: int, to: int) -> np.ndarray:
    if sr == to:
        return x
    from scipy.signal import resample_poly
    from math import gcd

    g = gcd(sr, to)
    return resample_poly(x, to // g, sr // g).astype(np.float32)


# ---------- огибающая и события ----------
def rms_envelope(x: np.ndarray, frame: int = 400, hop: int = HOP) -> np.ndarray:
    if len(x) < frame:
        x = np.pad(x, (0, frame - len(x)))
    n = 1 + (len(x) - frame) // hop
    idx = np.arange(frame)[None, :] + hop * np.arange(n)[:, None]
    return np.sqrt(np.mean(x[idx] ** 2, axis=1) + 1e-12)


@dataclass
class Event:
    t0: float
    t1: float
    peak: float
    prob: float | None = None


def find_events(x: np.ndarray, sr: int = SR, min_ms: int = 70, max_ms: int = 1500, gap_ms: int = 180) -> tuple[list[Event], dict]:
    """Ищет всплески энергии. Возвращает события и сведения об уровне шума."""
    env = rms_envelope(x)
    hop_s = HOP / sr
    noise = float(np.percentile(env, 20)) + 1e-9
    peak = float(np.percentile(env, 99.5)) + 1e-9
    info = {'noise': noise, 'peak': peak, 'snr_db': float(20 * np.log10(peak / noise)), 'duration_s': float(len(x) / sr)}
    if peak < 3 * noise or peak < 0.004:
        return [], info
    thr = noise + 0.15 * (peak - noise)
    mask = env > thr
    # склеиваем близкие участки
    gap = int(gap_ms / 1000 / hop_s)
    idx = np.flatnonzero(mask)
    events: list[Event] = []
    if len(idx):
        start = prev = idx[0]
        for i in idx[1:]:
            if i - prev > gap:
                events.append((start, prev))
                start = i
            prev = i
        events.append((start, prev))
    out: list[Event] = []
    for a, b in events:
        dur = (b - a + 1) * hop_s
        if dur * 1000 < min_ms:
            continue
        t0 = max(0.0, a * hop_s - 0.04)
        t1 = min(len(x) / sr, (b + 1) * hop_s + 0.1)
        out.append(Event(t0=t0, t1=t1, peak=float(env[a : b + 1].max()), prob=None))
    # слишком длинные участки (речь, шум) оставляем: детектор их, скорее всего, отвергнет, но помечаем длительность
    return out, info


# ---------- признаки события ----------
_MEL_CACHE: dict = {}


def mel_filterbank(sr: int = SR, n_fft: int = N_FFT, n_mels: int = N_MELS, fmin: float = 50.0, fmax: float | None = None) -> np.ndarray:
    key = (sr, n_fft, n_mels)
    if key in _MEL_CACHE:
        return _MEL_CACHE[key]
    fmax = fmax or sr / 2
    hz2mel = lambda f: 2595 * np.log10(1 + f / 700)  # noqa: E731
    mel2hz = lambda m: 700 * (10 ** (m / 2595) - 1)  # noqa: E731
    mels = np.linspace(hz2mel(fmin), hz2mel(fmax), n_mels + 2)
    hz = mel2hz(mels)
    bins = np.floor((n_fft + 1) * hz / sr).astype(int)
    fb = np.zeros((n_mels, n_fft // 2 + 1))
    for m in range(1, n_mels + 1):
        l, c, r = bins[m - 1], bins[m], bins[m + 1]
        c = max(c, l + 1)
        r = max(r, c + 1)
        for k in range(l, c):
            fb[m - 1, k] = (k - l) / (c - l)
        for k in range(c, min(r, fb.shape[1])):
            fb[m - 1, k] = (r - k) / (r - c)
    _MEL_CACHE[key] = fb
    return fb


def _dct_matrix(n_out: int, n_in: int) -> np.ndarray:
    k = np.arange(n_out)[:, None]
    n = np.arange(n_in)[None, :]
    return np.cos(np.pi * k * (2 * n + 1) / (2 * n_in)) * np.sqrt(2.0 / n_in)


def stft_mag(x: np.ndarray, n_fft: int = N_FFT, hop: int = HOP) -> np.ndarray:
    if len(x) < n_fft:
        x = np.pad(x, (0, n_fft - len(x)))
    n = 1 + (len(x) - n_fft) // hop
    idx = np.arange(n_fft)[None, :] + hop * np.arange(n)[:, None]
    frames = x[idx] * np.hanning(n_fft)[None, :]
    return np.abs(np.fft.rfft(frames, axis=1))  # (кадры, частоты)


FEATURE_NAMES: list[str] = []


def event_features(x: np.ndarray, sr: int = SR) -> np.ndarray:
    """Вектор признаков одного звукового события."""
    x = x - np.mean(x)
    dur = len(x) / sr
    peak = float(np.max(np.abs(x)) + 1e-9)
    rms = float(np.sqrt(np.mean(x**2)) + 1e-9)
    zcr = float(np.mean(np.abs(np.diff(np.sign(x)))) / 2)
    S = stft_mag(x)
    fb = mel_filterbank()
    mel = np.log(S @ fb.T + 1e-6)  # (кадры, мел)
    mel_mean, mel_std = mel.mean(axis=0), mel.std(axis=0)
    mfcc = mel @ _dct_matrix(13, N_MELS).T
    freqs = np.linspace(0, sr / 2, S.shape[1])
    power = S**2 + 1e-12
    tot = power.sum(axis=1)
    centroid = (power * freqs[None, :]).sum(axis=1) / tot
    cum = np.cumsum(power, axis=1) / tot[:, None]
    rolloff = freqs[np.minimum((cum < 0.85).sum(axis=1), len(freqs) - 1)]
    flat = np.exp(np.mean(np.log(power), axis=1)) / np.mean(power, axis=1)
    band = lambda lo, hi: float(power[:, (freqs >= lo) & (freqs < hi)].sum() / power.sum())  # noqa: E731
    env = rms_envelope(x, frame=200, hop=HOP)
    pk = int(np.argmax(env))
    env_n = env / (env.max() + 1e-12)
    onset = float(np.max(np.diff(env_n)) if len(env_n) > 1 else 0.0)
    after = env_n[pk:]
    below = np.flatnonzero(after < 0.2)
    decay = float((below[0] if len(below) else len(after)) * HOP / sr)
    feats = np.concatenate([
        [dur, peak, rms, peak / rms, zcr, pk * HOP / sr / max(dur, 1e-3), onset, decay, decay / max(dur, 1e-3)],
        mel_mean, mel_std, mfcc.mean(axis=0), mfcc.std(axis=0),
        [centroid.mean(), centroid.std(), rolloff.mean(), rolloff.std(), flat.mean(), flat.std()],
        [band(0, 500), band(500, 2000), band(2000, 4000), band(4000, 8000)],
    ])
    return feats.astype(np.float32)


# ---------- детектор ----------
MODEL_PATH = os.path.join(os.path.dirname(__file__), 'cough_detector.joblib')
_model = None


def load_detector():
    global _model
    if _model is None and os.path.exists(MODEL_PATH):
        import joblib

        _model = joblib.load(MODEL_PATH)
    return _model


def analyze(x: np.ndarray) -> dict:
    """Полный разбор записи: события, вероятность кашля у каждого, число кашлей, качество."""
    if len(x) / SR > MAX_SECONDS + 0.5:
        x = x[: MAX_SECONDS * SR]
    dur = len(x) / SR
    if dur < 1.0:
        return _result(False, 0, dur, 'too_short', 'Запись слишком короткая. Запишите 5–15 секунд.', [], {})
    clipping = float(np.mean(np.abs(x) > 0.99))
    events, info = find_events(x)
    if not events:
        q = 'too_quiet' if info['peak'] < 0.004 else 'no_events'
        msg = 'Не слышно звука. Поднесите телефон ближе и покашляйте громче.' if q == 'too_quiet' else 'Не удалось выделить кашель на фоне шума. Запишите в тишине, ближе к микрофону.'
        return _result(False, 0, dur, q, msg, [], info)
    model = load_detector()
    probs = []
    for ev in events:
        seg = x[int(ev.t0 * SR): int(ev.t1 * SR)]
        if model is None:
            ev.prob = None
        else:
            ev.prob = float(model['clf'].predict_proba(event_features(seg)[None, :])[0, 1])
        probs.append(ev.prob)
    thr = model['threshold'] if model else None
    if model is None:
        coughs = [e for e in events if (e.t1 - e.t0) <= 1.0]
    else:
        coughs = [e for e in events if e.prob >= thr and (e.t1 - e.t0) <= 1.5]
    quality = 'good'
    label = 'хорошее'
    if info['snr_db'] < 12 or clipping > 0.01:
        quality, label = 'noisy', 'шумная запись'
    if not coughs:
        return _result(False, 0, dur, 'no_cough', 'Кашель не обнаружен. Покашляйте 3–5 раз ближе к микрофону и попробуйте ещё раз.', events, info, clipping)
    return _result(True, len(coughs), dur, quality, '', events, info, clipping, coughs, label, model is not None)


def _result(ok, n, dur, quality, message, events, info, clipping=0.0, coughs=None, label='', detector=False):
    coughs = coughs or []
    summary = {}
    if coughs:
        summary = {
            'mean_duration_s': float(np.mean([e.t1 - e.t0 for e in coughs])),
            'mean_prob': float(np.mean([e.prob for e in coughs])) if detector else None,
            'snr_db': round(info.get('snr_db', 0.0), 1),
            'clipping': round(clipping, 4),
            'detector': 'model' if detector else 'energy-heuristic',
        }
    return {
        'ok': ok,
        'n_coughs': int(n),
        'duration_s': float(dur),
        'quality': quality,
        'quality_label': label,
        'message': message,
        # cough=True: событие засчитано как кашель (для подсветки на графике в приложении)
        'events': [{'t0': round(e.t0, 2), 't1': round(e.t1, 2), 'prob': None if e.prob is None else round(e.prob, 3), 'cough': any(e is c for c in coughs)} for e in events[:100]],
        'summary': summary,
    }
