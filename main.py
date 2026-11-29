"""Всё в одном процессе: API сервиса и демо-CRM на /demo.

Демо обращается к API по HTTP (DEMO_API_URL), как внешняя CRM, даже когда они в одном процессе.
Запуск: uv run uvicorn main:app
"""

from demo_crm.app import demo_app
from extractor.api import app

app.mount("/demo", demo_app)
