"""Точка входа для временного демо на Vercel (Vercel ищет FastAPI-приложение в index.py).

На Vercel сервер сам включает демо-режим (переменная окружения VERCEL): ответы проверяются,
но ничего не сохраняется. Для обычного запуска используйте: uvicorn app.server.main:app
"""
from app.server.main import app  # noqa: F401
