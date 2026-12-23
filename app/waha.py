"""Envio pelo WAHA e verificação do webhook."""
from __future__ import annotations

import hashlib
import hmac

import httpx


def valid_signature(secret: str, body: bytes, header: str | None) -> bool:
    """HMAC SHA512 do corpo bruto; sem segredo configurado, aceita (modo de teste)."""
    if not secret:
        return True
    if not header:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, header.strip().lower())


class Waha:
    def __init__(self, base_url: str, api_key: str, session: str, http: httpx.AsyncClient) -> None:
        self._base = base_url
        self._key = api_key
        self._session = session
        self._http = http

    async def send_text(self, chat_id: str, text: str) -> None:
        headers = {"X-Api-Key": self._key} if self._key else {}
        resp = await self._http.post(
            f"{self._base}/api/sendText",
            json={"session": self._session, "chatId": chat_id, "text": text},
            headers=headers,
            timeout=30,
        )
        resp.raise_for_status()
