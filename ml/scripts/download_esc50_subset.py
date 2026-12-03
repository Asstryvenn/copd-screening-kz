"""Скачивает 18 классов ESC-50 (720 клипов) в ml/data/raw/esc50/. Лицензия CC BY-NC 3.0 (ESC-10 — CC BY):
используем ТОЛЬКО для проверки детектора (храп, дыхание, чихание и т. п.), не для обучения модели продукта.
Запуск: python3 scripts/download_esc50_subset.py"""
import csv
import os
import time
import urllib.request

BASE = 'https://raw.githubusercontent.com/karolpiczak/ESC-50/master'
ROOT = os.path.join(os.path.dirname(__file__), '..', 'data', 'raw', 'esc50')
CATS = {'coughing', 'snoring', 'breathing', 'sneezing', 'laughing', 'clock_tick', 'door_wood_knock', 'keyboard_typing', 'footsteps',
        'rain', 'vacuum_cleaner', 'crying_baby', 'drinking_sipping', 'clapping', 'mouse_click', 'brushing_teeth', 'glass_breaking', 'dog'}


def get(url, dst):
    for k in range(5):
        try:
            urllib.request.urlretrieve(url, dst)
            return
        except Exception:  # noqa: BLE001
            time.sleep(2 * (k + 1))
    raise RuntimeError('не скачалось: ' + url)


os.makedirs(os.path.join(ROOT, 'audio'), exist_ok=True)
meta = os.path.join(ROOT, 'esc50.csv')
if not os.path.exists(meta):
    get(f'{BASE}/meta/esc50.csv', meta)
rows = [r for r in csv.DictReader(open(meta)) if r['category'] in CATS]
for r in rows:
    dst = os.path.join(ROOT, 'audio', r['filename'])
    if not (os.path.exists(dst) and os.path.getsize(dst) > 1000):
        get(f"{BASE}/audio/{r['filename']}", dst)
print('клипов:', len(rows))
