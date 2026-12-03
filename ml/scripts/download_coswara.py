"""Скачивает часть Coswara (IISc, CC BY 4.0) в ml/data/raw/coswara/ и распаковывает.

Coswara: у каждого участника 9 записей (кашель глубокий/неглубокий, дыхание быстрое/медленное,
гласные a/e/o, счёт быстрый/обычный). Нам это нужно НЕ для оценки болезни (метки там про COVID-19
и самоотчёт), а как честный тест детектора кашля: кашель против речи и дыхания тех же людей,
с разбиением по участникам и другими телефонами, чем в COUGHVID.

Архивы лежат в GitHub-репозитории iiscleap/Coswara-Data частями по ~100 МБ: <папка>/<папка>.tar.gz.aa, .ab, ...
Запуск: python scripts/download_coswara.py [папка ...]
"""
import os
import subprocess
import sys
import urllib.error
import urllib.request

BASE = 'https://raw.githubusercontent.com/iiscleap/Coswara-Data/master'
ROOT = os.path.join(os.path.dirname(__file__), '..', 'data', 'raw', 'coswara')
# Папки выбраны из разных периодов сбора (2020–2022), чтобы попали разные телефоны и браузеры.
DEFAULT = ['20200415', '20200416', '20200502', '20210406', '20210816', '20220116']


def fetch(url, dst):
    if os.path.exists(dst) and os.path.getsize(dst) > 0:
        return True
    try:
        with urllib.request.urlopen(url, timeout=120) as r, open(dst + '.part', 'wb') as f:
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                f.write(b)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise
    os.replace(dst + '.part', dst)
    return True


def main(folders):
    os.makedirs(ROOT, exist_ok=True)
    fetch(f'{BASE}/combined_data.csv', os.path.join(ROOT, 'combined_data.csv'))
    fetch(f'{BASE}/csv_labels_legend.json', os.path.join(ROOT, 'csv_labels_legend.json'))
    for d in folders:
        if os.path.isdir(os.path.join(ROOT, 'extracted', d)):
            print('уже распаковано', d)
            continue
        parts = []
        for a in 'abcdefghijklmnopqrstuvwxyz':
            name = f'{d}.tar.gz.a{a}'
            dst = os.path.join(ROOT, name)
            if not fetch(f'{BASE}/{d}/{name}', dst):
                break
            parts.append(dst)
            print('скачано', name, flush=True)
        if not parts:
            print('нет частей для', d)
            continue
        os.makedirs(os.path.join(ROOT, 'extracted'), exist_ok=True)
        subprocess.run(f'cat {" ".join(parts)} | tar -xz -C {os.path.join(ROOT, "extracted")}', shell=True, check=True)
        for p in parts:
            os.remove(p)
        print('распаковано', d, flush=True)


if __name__ == '__main__':
    main(sys.argv[1:] or DEFAULT)
