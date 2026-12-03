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
def decode_audio(data: bytes) -> np.ndarray:
    """Байты записи -> моно float32 на 16 кГц. WAV читаем напрямую, остальное через ffmpeg, если он есть."""
    import soundfile as sf

    x = None
    try:
        x, sr = sf.read(io.BytesIO(data), dtype='float32', always_2d=True)
        x = x.mean(axis=1)
    except Exception:
        ff = shutil.which('ffmpeg')
        if not ff:
            raise ValueError('Не удалось прочитать запись. Нужен WAV или установленный ffmpeg для других форматов.')
        with tempfile.NamedTemporaryFile(suffix='.bin', delete=False) as f:
            f.write(data)
            src = f.name
        dst = src + '.wav'
        try:
            subprocess.run([ff, '-y', '-loglevel', 'error', '-i', src, '-ac', '1', '-ar', str(SR), '-t', str(MAX_SECONDS), dst], check=True, timeout=60)
            x, sr = sf.read(dst, dtype='float32')
        except Exception as e:  # noqa: BLE001
            raise ValueError('Не удалось прочитать запись этого формата.') from e
        finally:
            for p in (src, dst):
                if os.path.exists(p):
                    os.remove(p)
    if sr != SR:
        x = resample(x, sr, SR)
    return x.astype(np.float32)


def resample(x: np.ndarray, sr: int, to: int) -> np.ndarray:
    if sr == to:
        return x
    from scipy.signal import resample_poly
    from math import gcd

    g = gcd(sr, to)
    return resample_poly(x, to // g, sr // g).astype(np.float32)


# ---------- огибающая и события ----------
def remove_dc(x: np.ndarray) -> np.ndarray:
    """Убирает постоянную составляющую (среднее значение сигнала)."""
    if not len(x):
        return x
    return (x - np.float32(np.mean(x))).astype(np.float32, copy=False)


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
    # Постоянный сдвиг (DC offset) у некоторых микрофонов принимался за шум: огибающая не опускалась
    # ниже сдвига, и кашель не находился вовсе (проверено на наборе EPFL, сдвиг около -0,057).
    # Для записей без сдвига (COUGHVID, Coswara: |среднее| < 0,001) это ничего не меняет.
    x = remove_dc(x)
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


def count_bursts(seg: np.ndarray, sr: int = SR, min_gap_s: float = 0.2, rel: float = 0.35, prom: float = 0.3) -> int:
    """Сколько отдельных кашлевых толчков внутри одного события (ЭКСПЕРИМЕНТ, задача B).

    find_events склеивает звуки ближе 180 мс, поэтому серия кашлей «кхе-кхе-кхе» становится одним событием.
    Считаем пики огибающей выше rel·максимума, отстоящие друг от друга не меньше min_gap_s и с заметным провалом
    между ними (prominence ≥ prom·максимума). Проверено только на наборе EPFL (см. ml/reports/cough_experiments.md);
    в приложении по умолчанию не используется.
    """
    from scipy.signal import find_peaks

    env = rms_envelope(seg - np.mean(seg), frame=320, hop=80)
    if not len(env) or env.max() <= 0:
        return 1
    m = float(env.max())
    peaks, _ = find_peaks(env, height=rel * m, distance=max(1, int(min_gap_s * sr / 80)), prominence=prom * m)
    return max(1, int(len(peaks)))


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


# ---------- уровень громкости (версия признаков 2) ----------
# Версия 1 (модель до декабря 2026): признаки считаются по сырому сигналу. Часть признаков (пик, RMS,
# логарифмы энергий в мел-полосах) зависит от громкости, поэтому тихий микрофон или большое расстояние
# «прятали» кашель (проверено: набор EPFL и опыт с изменением усиления, см. ml/reports/cough_experiments.md).
# Версия 2: перед признаками запись приводится к одному уровню по 99,5-му процентилю огибающей.
# Какая версия нужна, записано в файле модели ('feature_version'); старый файл работает как раньше.
LEVEL_TARGET = 0.1


def normalize_level(x: np.ndarray, info: dict) -> np.ndarray:
    peak = max(float(info.get('peak', 0.0)), 1e-3)
    return (x * (LEVEL_TARGET / peak)).astype(np.float32)


def event_matrix(x: np.ndarray, events: list, info: dict, version: int = 1) -> np.ndarray:
    """Признаки всех событий записи одной матрицей (тот же код при обучении и на сервере)."""
    xx = normalize_level(x, info) if version >= 2 else x
    return np.vstack([event_features(xx[int(e.t0 * SR): int(e.t1 * SR)]) for e in events])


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
    clipping = float(np.mean(np.abs(x) > 0.99))  # до удаления сдвига: важна настоящая амплитуда
    x = remove_dc(x)
    events, info = find_events(x)
    if not events:
        q = 'too_quiet' if info['peak'] < 0.004 else 'no_events'
        msg = 'Не слышно звука. Поднесите телефон ближе и покашляйте громче.' if q == 'too_quiet' else 'Не удалось выделить кашель на фоне шума. Запишите в тишине, ближе к микрофону.'
        return _result(False, 0, dur, q, msg, [], info)
    model = load_detector()
    if model is not None:
        feats = event_matrix(x, events, info, int(model.get('feature_version', 1)))
        for ev, p in zip(events, model['clf'].predict_proba(feats)[:, 1]):
            ev.prob = float(p)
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
        'events': [{'t0': round(e.t0, 2), 't1': round(e.t1, 2), 'prob': None if e.prob is None else round(e.prob, 3)} for e in events],
        'summary': summary,
    }
