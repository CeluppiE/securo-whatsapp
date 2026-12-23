"""Envio pelo WAHA e verificação do webhook."""
from __future__ import annotations

import hashlib
import hmac
from urllib.parse import urlsplit

import httpx


class MediaError(RuntimeError):
    """Mídia ausente, grande demais ou impossível de baixar."""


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

    async def download_media(self, media_url: str, max_bytes: int) -> bytes:
        """Baixa um arquivo do próprio WAHA.

        Só o caminho `/api/files/...` do evento é usado; o host vem da configuração e nunca do
        payload, então um evento forjado não faz o serviço buscar endereço de terceiros.
        """
        path = urlsplit(media_url or "").path
        if not path.startswith("/api/files/") or ".." in path:
            raise MediaError("endereço de mídia inesperado")
        headers = {"X-Api-Key": self._key} if self._key else {}
        try:
            async with self._http.stream("GET", f"{self._base}{path}", headers=headers, timeout=60) as resp:
                if resp.status_code != 200:
                    raise MediaError(f"WAHA respondeu {resp.status_code} ao baixar a mídia")
                chunks, total = [], 0
                async for chunk in resp.aiter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise MediaError("arquivo grande demais")
                    chunks.append(chunk)
        except httpx.HTTPError as exc:
            raise MediaError(f"falha de rede ao baixar a mídia: {exc}") from exc
        return b"".join(chunks)
