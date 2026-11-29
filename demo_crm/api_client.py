"""HTTP-клиент к API сервиса."""

from types import TracebackType
from typing import Any, Self

import httpx2


class ApiCallError(Exception):
    def __init__(self, status_code: int | None, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.status_code = status_code
        self.code = code
        self.message = message

    @property
    def permanent(self) -> bool:
        """Сервис отклонил само письмо, повтор не поможет."""
        return self.status_code == 422


class ExtractorApi:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = 180.0,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = httpx2.AsyncClient(
            base_url=base_url, headers={"X-API-Key": api_key}, timeout=timeout, transport=transport
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        await self._client.aclose()

    async def extract(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Карточка по письму: {"card": ..., "meta": ...}."""
        try:
            response = await self._client.post("/v1/emails/extract", json=payload)
        except httpx2.TimeoutException as error:
            raise ApiCallError(None, "api_timeout", "API сервиса не ответило вовремя") from error
        except httpx2.TransportError as error:
            raise ApiCallError(None, "api_unreachable", f"API сервиса недоступно: {error}") from error

        if response.is_success:
            return response.json()
        try:
            error = response.json()["error"]
            code, message = error["code"], error["message"]
        except (ValueError, KeyError, TypeError):
            code, message = f"http_{response.status_code}", response.text[:300]
        raise ApiCallError(response.status_code, code, message)
