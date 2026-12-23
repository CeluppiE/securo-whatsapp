"""Cliente do servidor MCP do Securo (JSON-RPC por POST, sem sessão).

Usa o caminho "legado" do servidor: sem cabeçalhos especiais e sem `initialize`
(o servidor é sem estado). O token é o JWT externo da pessoa; o Securo confere a
cada chamada a quem ele pertence e a qual workspace.
"""
from __future__ import annotations

import itertools
from typing import Any

import httpx


class SecuroError(RuntimeError):
    pass


class SecuroAuthError(SecuroError):
    """Token recusado (expirou, foi revogado ou é inválido)."""


_ids = itertools.count(1)


class SecuroClient:
    def __init__(self, url: str, token: str, http: httpx.AsyncClient) -> None:
        self._url = url
        self._token = token
        self._http = http

    async def _rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        body = {"jsonrpc": "2.0", "id": next(_ids), "method": method, "params": params or {}}
        try:
            resp = await self._http.post(
                self._url, json=body, headers={"Authorization": f"Bearer {self._token}"}, timeout=30
            )
        except httpx.HTTPError as exc:
            raise SecuroError(f"Securo inacessível: {exc}") from exc
        if resp.status_code == 401:
            raise SecuroAuthError("token recusado pelo Securo")
        if resp.status_code >= 400:
            raise SecuroError(f"Securo respondeu HTTP {resp.status_code}")
        data = resp.json()
        if "error" in data:
            raise SecuroError(str(data["error"].get("message", data["error"])))
        return data["result"]

    async def list_tools(self) -> list[dict[str, Any]]:
        return (await self._rpc("tools/list"))["tools"]

    async def call(self, name: str, arguments: dict[str, Any]) -> tuple[Any, bool]:
        """Devolve (resultado, é_erro). O resultado é o JSON estruturado quando existe."""
        result = await self._rpc("tools/call", {"name": name, "arguments": arguments})
        is_error = bool(result.get("isError"))
        if "structuredContent" in result:
            return result["structuredContent"], is_error
        text = "".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
        return text, is_error
