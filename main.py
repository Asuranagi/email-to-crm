"""Всё в одном процессе: API сервиса, бэкенд демо-CRM на /demo и страница демо с корня.

Демо обращается к API по HTTP (DEMO_API_URL), как внешняя CRM, даже когда они в одном процессе.
Запуск: uv run uvicorn main:app
"""

from fastapi.responses import FileResponse

from demo_crm.app import STATIC_DIR, demo_app
from extractor.api import app

app.mount("/demo", demo_app)


@app.get("/", include_in_schema=False)
def demo_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")
