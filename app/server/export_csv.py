"""Выгрузка сохранённых ответов (без имени и контактов, но это персональные данные) в CSV (только локально, по сети списка нет):
python -m app.server.export_csv > data.csv
Файл с данными участников не коммитить и не пересылать по открытым каналам.
"""
import csv
import json
import sys

from .main import db

con = db()  # создаёт пустую таблицу, если сохранений ещё не было
rows = con.execute('SELECT id, created_at, participant_code, answers_json, risk_json, cough_json, model_version FROM submissions ORDER BY created_at').fetchall()
con.close()
w = csv.writer(sys.stdout)
w.writerow(['id', 'created_at', 'participant_code', 'model_version', 'risk_applicable', 'risk_probability', 'risk_zone', 'n_coughs', 'cough_quality', 'answers_json'])
for rid, ts, code, a, r, c, mv in rows:
    r, c = json.loads(r), json.loads(c or 'null')
    w.writerow([rid, ts, code, mv, r.get('applicable', True), r.get('probability'), r.get('zone'), (c or {}).get('n_coughs'), (c or {}).get('quality'), a])
