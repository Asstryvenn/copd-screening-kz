"""Параллельная докачка большого файла по частям (Zenodo ограничивает скорость одного соединения).
Использование: python download_parallel.py URL OUT [потоков]"""
import os, sys, threading, urllib.request, time

url, out = sys.argv[1], sys.argv[2]
n = int(sys.argv[3]) if len(sys.argv) > 3 else 16

req = urllib.request.Request(url, method='HEAD')
with urllib.request.urlopen(req) as r:
    size = int(r.headers['Content-Length'])
print('размер', size, flush=True)

if not os.path.exists(out) or os.path.getsize(out) != size:
    with open(out, 'wb') as f:
        f.truncate(size)

parts = []
step = size // n + 1
for i in range(n):
    a, b = i * step, min(size - 1, (i + 1) * step - 1)
    if a <= b:
        parts.append([a, b])

done = [0]
lock = threading.Lock()

def work(a, b):
    pos = a
    while pos <= b:
        try:
            rq = urllib.request.Request(url, headers={'Range': f'bytes={pos}-{b}'})
            with urllib.request.urlopen(rq, timeout=60) as r, open(out, 'r+b') as f:
                f.seek(pos)
                while True:
                    chunk = r.read(1 << 18)
                    if not chunk:
                        break
                    f.write(chunk)
                    pos += len(chunk)
                    with lock:
                        done[0] += len(chunk)
        except Exception as e:
            print('повтор', a, e, flush=True)
            time.sleep(2)

ts = [threading.Thread(target=work, args=tuple(p)) for p in parts]
for t in ts:
    t.start()
t0 = time.time()
while any(t.is_alive() for t in ts):
    time.sleep(10)
    print(f'{done[0] / size * 100:5.1f}%  {done[0] / (time.time() - t0) / 1e6:.2f} МБ/с', flush=True)
print('готово', flush=True)
