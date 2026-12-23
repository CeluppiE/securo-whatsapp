"""Webhook do WAHA. Cadastro por conta própria: a pessoa manda `/conectar TOKEN` do próprio número."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import defaultdict, deque
from typing import Any

import httpx
from fastapi import FastAPI, Header, Request, Response

from contextlib import asynccontextmanager

from . import config, lembretes
from .assistant import Assistant
from .llm import AnthropicLLM
from .securo import SecuroAuthError, SecuroClient, SecuroError
from .store import Store
from .waha import Waha, valid_signature

log = logging.getLogger(__name__)

HELP_UNKNOWN = ("Oi! Para usar o assistente, gere um token de acesso externo no Securo "
                "(Agentes › Conexões › Acesso MCP externo) e envie aqui:\n/conectar SEU_TOKEN")
RATE_PER_MINUTE = 20


class Service:
    """Lógica do webhook, separada do FastAPI para ser testável."""

    def __init__(self, *, store: Store, assistant: Assistant, waha: Waha, securo_factory, hmac_secret: str):
        self.store = store
        self.assistant = assistant
        self.waha = waha
        self.securo_factory = securo_factory
        self.hmac_secret = hmac_secret
        self._hits: dict[str, deque] = defaultdict(deque)

    def _rate_limited(self, chat_id: str) -> bool:
        now = time.monotonic()
        q = self._hits[chat_id]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= RATE_PER_MINUTE:
            return True
        q.append(now)
        return False

    async def handle_event(self, event: dict[str, Any]) -> None:
        if event.get("event") not in ("message", "message.any"):
            return
        msg = event.get("payload") or {}
        chat_id = msg.get("from") or ""
        if msg.get("fromMe") or not chat_id or chat_id.endswith("@g.us") or chat_id.endswith("@broadcast"):
            return  # só conversa individual recebida
        message_id = msg.get("id") or ""
        if message_id and not self.store.first_time_seeing(message_id):
            return
        if self._rate_limited(chat_id):
            return
        body = (msg.get("body") or "").strip()

        m = re.match(r"^/conectar\s+(\S+)\s*$", body, re.IGNORECASE)
        if m:
            await self._connect(chat_id, m.group(1))
            return
        if body.lower() == "/desconectar":
            self.store.remove_user(chat_id)
            await self.waha.send_text(chat_id, "Desconectado. Seus dados de conversa foram apagados aqui.")
            return
        if self.store.get_token(chat_id) is None:
            await self.waha.send_text(chat_id, HELP_UNKNOWN)  # sem modelo, sem custo
            return
        if not body:
            await self.waha.send_text(chat_id, "Por enquanto só entendo texto.")
            return
        reply = await self.assistant.handle(chat_id, body)
        await self.waha.send_text(chat_id, reply)

    async def _connect(self, chat_id: str, token: str) -> None:
        try:
            await self.securo_factory(token).list_tools()
        except SecuroAuthError:
            await self.waha.send_text(chat_id, "O Securo não aceitou esse token. Confira se copiou inteiro.")
            return
        except SecuroError:
            await self.waha.send_text(chat_id, "Não consegui falar com o Securo agora. Tente de novo.")
            return
        self.store.add_user(chat_id, token)
        await self.waha.send_text(
            chat_id,
            "Conectado ✅ Pode me mandar, por exemplo: \"gastei 50 no restaurante\".\n"
            "Por segurança, apague sua mensagem com o token desta conversa.",
        )


def create_app(service: Service, *, run_scheduler: bool = False) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        task = asyncio.create_task(lembretes.scheduler_loop(service.store, service.waha)) if run_scheduler else None
        try:
            yield
        finally:
            if task:
                task.cancel()

    app = FastAPI(title="securo-whatsapp", lifespan=lifespan)
    tasks: set[asyncio.Task] = set()

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/webhook")
    async def webhook(request: Request, x_webhook_hmac: str | None = Header(default=None)) -> Response:
        raw = await request.body()
        if not valid_signature(service.hmac_secret, raw, x_webhook_hmac):
            return Response(status_code=401)
        try:
            event = json.loads(raw)
        except ValueError:
            return Response(status_code=400)
        # responde 200 já: o WAHA não deve reenviar enquanto o modelo pensa
        task = asyncio.create_task(_safe(service, event))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return Response(status_code=200)

    return app


async def _safe(service: Service, event: dict[str, Any]) -> None:
    try:
        await service.handle_event(event)
    except Exception:  # noqa: BLE001 — um evento ruim não pode derrubar o serviço
        log.exception("erro ao tratar evento")


def build() -> FastAPI:
    cfg = config.load()
    http = httpx.AsyncClient()
    store = Store(cfg.db_path, cfg.encryption_key)

    def securo_factory(token: str) -> SecuroClient:
        return SecuroClient(cfg.securo_mcp_url, token, http)

    assistant = Assistant(store, AnthropicLLM(cfg.anthropic_api_key, cfg.model), securo_factory, cfg.timezone)
    waha = Waha(cfg.waha_url, cfg.waha_api_key, cfg.waha_session, http)
    return create_app(Service(store=store, assistant=assistant, waha=waha,
                              securo_factory=securo_factory, hmac_secret=cfg.webhook_hmac_secret),
                      run_scheduler=True)


def app_factory() -> FastAPI:  # uvicorn --factory app.main:app_factory
    logging.basicConfig(level=logging.INFO)
    return build()
