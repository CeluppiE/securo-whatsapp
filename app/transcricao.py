"""Áudio -> texto. `Transcriber` é só um protocolo: os testes injetam um falso."""
from __future__ import annotations

from typing import Protocol

import httpx

GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"


class TranscriptionError(RuntimeError):
    pass


class Transcriber(Protocol):
    async def transcribe(self, audio: bytes, mimetype: str) -> str: ...


_EXT = {"audio/ogg": "ogg", "audio/mpeg": "mp3", "audio/mp4": "m4a", "audio/aac": "m4a",
        "audio/wav": "wav", "audio/webm": "webm", "audio/x-m4a": "m4a"}


class GroqTranscriber:
    def __init__(self, api_key: str, model: str, http: httpx.AsyncClient) -> None:
        self._key = api_key
        self._model = model
        self._http = http

    async def transcribe(self, audio: bytes, mimetype: str) -> str:
        ext = _EXT.get(mimetype.split(";")[0].strip().lower(), "ogg")
        try:
            resp = await self._http.post(
                GROQ_URL,
                headers={"Authorization": f"Bearer {self._key}"},
                files={"file": (f"audio.{ext}", audio, mimetype or "audio/ogg")},
                data={"model": self._model, "language": "pt", "temperature": "0", "response_format": "json"},
                timeout=60,
            )
        except httpx.HTTPError as exc:
            raise TranscriptionError(f"falha de rede: {exc}") from exc
        if resp.status_code != 200:
            raise TranscriptionError(f"Groq respondeu {resp.status_code}")
        try:
            return str(resp.json().get("text", "")).strip()
        except ValueError as exc:
            raise TranscriptionError("resposta inválida do Groq") from exc
