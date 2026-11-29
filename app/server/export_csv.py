"""Выгрузка сохранённых анонимных данных в CSV: python -m app.server.export_csv > data.csv"""
import csv
import json
import sqlite3
import sys

from .main import DB_PATH

con = sqlite3.connect(DB_PATH)
rows = con.execute('SELECT id, created_at, participant_code, answers_json, risk_json, cough_json, model_version FROM submissions ORDER BY created_at').fetchall()
w = csv.writer(sys.stdout)
w.writerow(['id', 'created_at', 'participant_code', 'model_version', 'risk_probability', 'risk_zone', 'n_coughs', 'cough_quality', 'answers_json'])
for rid, ts, code, a, r, c, mv in rows:
    r, c = json.loads(r), json.loads(c or 'null')
    w.writerow([rid, ts, code, mv, r.get('probability'), r.get('zone'), (c or {}).get('n_coughs'), (c or {}).get('quality'), a])
