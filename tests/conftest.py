from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from cryptography.fernet import Fernet

from app.assistant import Assistant
from app.main import Service
from app.securo import SecuroClient
from app.store import Store
from app.transcricao import TranscriptionError
from app.waha import MediaError

GOOD_TOKEN = "tok-do-marcelo"

TOOLS = [
    {"name": "list_accounts", "description": "contas", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "list_categories", "description": "categorias", "inputSchema": {"type": "object", "properties": {}}},
    {
        "name": "propose_create_transaction",
        "description": "prévia de lançamento",
        "inputSchema": {
            "type": "object",
            "properties": {
                "description": {"type": "string"},
                "amount": {"type": "number"},
                "type": {"type": "string"},
                "account_id": {"type": "string"},
                "apply": {"type": "boolean"},
            },
            "required": ["description", "amount", "type", "account_id"],
        },
    },
    {"name": "propose_delete_budget", "description": "fora da lista", "inputSchema": {"type": "object"}},
]


class FakeSecuro:
    """Servidor MCP falso. Guarda cada tools/call recebida."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.valid_tokens = {GOOD_TOKEN}
        self.down = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("fora do ar")
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        if token not in self.valid_tokens:
            return httpx.Response(401, json={"detail": "invalid token"})
        body = json.loads(request.content)
        if body["method"] == "tools/list":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {"tools": TOOLS}})
        name, args = body["params"]["name"], body["params"]["arguments"]
        self.calls.append({"name": name, "args": args})
        if name == "list_accounts":
            result: Any = {"accounts": [{"id": "acc-1", "name": "Carteira"}]}
        elif name == "propose_create_transaction":
            if args.get("apply"):
                result = {"applied": True, "id": "tx-1"}
            else:
                result = {"kind": "create_transaction", "proposed": args, "apply_endpoint": "POST /api/transactions"}
        else:
            result = {}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": {
            "content": [{"type": "text", "text": json.dumps(result)}], "structuredContent": result, "isError": False}})


class FakeLLM:
    """Responde conforme um roteiro: lista de respostas já prontas, em ordem."""

    def __init__(self, script: list[dict[str, Any]]) -> None:
        self.script = list(script)
        self.requests: list[dict[str, Any]] = []

    async def respond(self, *, system, messages, tools):
        self.requests.append({"system": system, "messages": messages, "tools": tools})
        return self.script.pop(0)


def tool_call(name: str, args: dict[str, Any], call_id: str = "c1") -> dict[str, Any]:
    return {"text": "", "tool_calls": [{"id": call_id, "name": name, "input": args}],
            "assistant_content": [{"type": "tool_use", "id": call_id, "name": name, "input": args}]}


def say(text: str) -> dict[str, Any]:
    return {"text": text, "tool_calls": [], "assistant_content": [{"type": "text", "text": text}]}


class FakeTranscriber:
    def __init__(self, text: str = "gastei 50 no restaurante", fail: bool = False) -> None:
        self.text, self.fail = text, fail
        self.calls: list[tuple[int, str]] = []

    async def transcribe(self, audio: bytes, mimetype: str) -> str:
        self.calls.append((len(audio), mimetype))
        if self.fail:
            raise TranscriptionError("fora do ar")
        return self.text


class FakeWaha:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        self.files: dict[str, bytes] = {}

    async def download_media(self, media_url: str, max_bytes: int) -> bytes:
        data = self.files.get(media_url)
        if data is None:
            raise MediaError("falha de rede ao baixar a mídia")
        if len(data) > max_bytes:
            raise MediaError("arquivo grande demais")
        return data

    async def send_text(self, chat_id: str, text: str) -> None:
        self.sent.append((chat_id, text))


class Env:
    def __init__(self, tmp_path, script, transcriber=None) -> None:
        self.key = Fernet.generate_key().decode()
        self.db_path = str(tmp_path / "t.db")
        self.store = Store(self.db_path, self.key)
        self.securo = FakeSecuro()
        http = httpx.AsyncClient(transport=httpx.MockTransport(self.securo.handler))
        self.factory = lambda token: SecuroClient("http://securo/mcp", token, http)
        self.llm = FakeLLM(script)
        self.assistant = Assistant(self.store, self.llm, self.factory, "America/Sao_Paulo")
        self.waha = FakeWaha()
        self.service = Service(store=self.store, assistant=self.assistant, waha=self.waha,
                               securo_factory=self.factory, hmac_secret="", transcriber=transcriber)
        self._n = 0

    async def say(self, chat_id: str, body: str, **extra) -> None:
        self._n += 1
        await self.service.handle_event({"event": "message", "payload": {
            "id": f"m{self._n}", "from": chat_id, "fromMe": False, "body": body, **extra}})

    def last_reply(self) -> str:
        return self.waha.sent[-1][1]


@pytest.fixture
def make_env(tmp_path):
    def _make(script=(), transcriber=None):
        return Env(tmp_path, list(script), transcriber)
    return _make
