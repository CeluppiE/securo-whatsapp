"""Fronteira com o modelo. `LLM` é só um protocolo: os testes injetam um falso."""
from __future__ import annotations

from typing import Any, Protocol

import anthropic


class LLM(Protocol):
    async def respond(
        self, *, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Devolve {"text": str, "tool_calls": [{"id","name","input"}], "assistant_content": [...]}."""


class AnthropicLLM:
    def __init__(self, api_key: str, model: str) -> None:
        self._client = anthropic.AsyncAnthropic(api_key=api_key)
        self._model = model

    async def respond(self, *, system, messages, tools):
        resp = await self._client.messages.create(
            model=self._model, max_tokens=1024, system=system, messages=messages, tools=tools
        )
        text = "".join(b.text for b in resp.content if b.type == "text")
        calls = [
            {"id": b.id, "name": b.name, "input": b.input} for b in resp.content if b.type == "tool_use"
        ]
        content = [b.model_dump(exclude_none=True) for b in resp.content]
        return {"text": text, "tool_calls": calls, "assistant_content": content}
