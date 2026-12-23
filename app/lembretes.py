"""Lembretes: ferramentas locais do assistente e o agendador que dispara no horário.

Ficam neste serviço (SQLite), não no Securo: lembrete não é dado financeiro e assim o
Securo continua intocado. Entrega "pelo menos uma vez": envia e só então marca como enviado.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from .store import Store

log = logging.getLogger(__name__)

POLL_SECONDS = 20
MAX_LATE_SECONDS = 24 * 3600  # passou disso sem conseguir enviar, desiste em vez de mandar lembrete velho
MAX_PENDING_PER_CHAT = 50

LOCAL_TOOLS: list[dict[str, Any]] = [
    {
        "name": "criar_lembrete",
        "description": "Agenda um lembrete que será enviado a esta pessoa neste WhatsApp no horário pedido.",
        "input_schema": {
            "type": "object",
            "properties": {
                "texto": {"type": "string", "description": "O que lembrar, curto, como a pessoa pediu"},
                "quando": {"type": "string",
                           "description": "Data e hora ISO 8601 com fuso, ex. 2026-12-24T09:00:00-03:00"},
            },
            "required": ["texto", "quando"],
        },
    },
    {
        "name": "listar_lembretes",
        "description": "Lista os lembretes ainda pendentes desta pessoa.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "cancelar_lembrete",
        "description": "Cancela um lembrete pendente pelo id (veja listar_lembretes).",
        "input_schema": {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]},
    },
]
LOCAL_TOOL_NAMES = frozenset(t["name"] for t in LOCAL_TOOLS)


def _fmt(due_at: int, tz: str) -> str:
    return datetime.fromtimestamp(due_at, ZoneInfo(tz)).strftime("%d/%m às %H:%M")


def run_local_tool(store: Store, chat_id: str, tz: str, name: str, args: dict[str, Any]) -> tuple[dict, bool]:
    """Executa uma ferramenta local. Devolve (resultado, é_erro)."""
    if name == "criar_lembrete":
        texto = str(args.get("texto", "")).strip()
        if not texto:
            return {"erro": "texto vazio"}, True
        try:
            when = datetime.fromisoformat(str(args.get("quando", "")))
        except ValueError:
            return {"erro": "data inválida; use ISO 8601 com fuso, ex. 2026-12-24T09:00:00-03:00"}, True
        if when.tzinfo is None:
            when = when.replace(tzinfo=ZoneInfo(tz))
        due = int(when.timestamp())
        if due < time.time() - 60:
            return {"erro": "esse horário já passou"}, True
        if len(store.list_reminders(chat_id)) >= MAX_PENDING_PER_CHAT:
            return {"erro": "limite de lembretes pendentes atingido"}, True
        rid = store.add_reminder(chat_id, texto, due)
        return {"id": rid, "agendado_para": _fmt(due, tz)}, False
    if name == "listar_lembretes":
        items = [{"id": r["id"], "texto": r["text"], "quando": _fmt(r["due_at"], tz)}
                 for r in store.list_reminders(chat_id)]
        return {"lembretes": items}, False
    if name == "cancelar_lembrete":
        ok = store.cancel_reminder(chat_id, int(args.get("id", 0)))
        return ({"cancelado": True}, False) if ok else ({"erro": "lembrete não encontrado"}, True)
    return {"erro": f"ferramenta desconhecida: {name}"}, True


async def send_due(store: Store, waha, now: int | None = None) -> int:
    """Envia os lembretes vencidos. Devolve quantos saíram."""
    now = int(time.time()) if now is None else now
    sent = 0
    for r in store.due_reminders(now, MAX_LATE_SECONDS):
        try:
            await waha.send_text(r["chat_id"], f"⏰ Lembrete: {r['text']}")
        except Exception:  # noqa: BLE001 — tenta de novo no próximo ciclo
            log.warning("falha ao enviar lembrete %s; tentará de novo", r["id"], exc_info=True)
            continue
        store.mark_reminder_sent(r["id"])
        sent += 1
    store.drop_stale_reminders(now, MAX_LATE_SECONDS)
    return sent


async def scheduler_loop(store: Store, waha) -> None:
    while True:
        try:
            await send_due(store, waha)
        except Exception:  # noqa: BLE001
            log.exception("erro no agendador de lembretes")
        await asyncio.sleep(POLL_SECONDS)
