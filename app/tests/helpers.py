import io
import wave

import numpy as np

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
