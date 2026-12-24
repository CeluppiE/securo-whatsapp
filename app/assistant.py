"""O assistente: conversa, chama ferramentas do Securo e só grava depois do "sim".

Regra central, garantida no código e não no prompt: o modelo NUNCA envia `apply`.
Uma ferramenta `propose_*` devolve a prévia; o serviço guarda a chamada como pendente
e pergunta. Só uma resposta afirmativa da pessoa na mensagem seguinte faz o serviço
repetir a chamada com `apply=true`.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from . import lembretes
from .llm import LLM
from .securo import SecuroAuthError, SecuroClient, SecuroError
from .store import Store

log = logging.getLogger(__name__)

# Só estas ferramentas chegam ao modelo. Cresce por etapa; nunca "tudo que o Securo tem".
ALLOWED_TOOLS = (
    "list_accounts",
    "get_account_summary",
    "list_categories",
    "list_transactions",
    "propose_create_transaction",
)
MAX_STEPS = 6
# Só a conversa recente volta ao modelo. Sem isso, o "hoje (23/12)" de ontem fazia o modelo
# achar que errou e "corrigir" mensagens antigas sem ninguém pedir.
HISTORY_MAX_AGE_SECONDS = 6 * 3600

_YES = {"sim", "s", "confirmo", "confirma", "confirmar", "ok", "pode", "pode sim", "isso", "isso mesmo",
        "claro", "manda", "registra", "registrar", "positivo", "yes", "y", "beleza", "bora"}
_NO = {"nao", "n", "cancela", "cancelar", "deixa", "esquece", "nao precisa", "negativo", "no"}


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z ]", "", text).strip()


def classify_reply(text: str) -> str:
    """'yes' | 'no' | 'other' — conservador: qualquer dúvida é 'other' e nada é gravado."""
    n = _norm(text)
    if n in _YES:
        return "yes"
    if n in _NO:
        return "no"
    return "other"


def system_prompt(tz: str, *, from_audio: bool = False, has_image: bool = False) -> str:
    now = datetime.now(ZoneInfo(tz))
    extra = ""
    if from_audio:
        extra += ("\nA mensagem veio de um áudio e foi transcrita automaticamente: pode haver erro, "
                  "principalmente em números e nomes. Se um valor ou dado importante parecer duvidoso, "
                  "pergunte antes de montar a prévia.")
    if has_image:
        extra += ("\nA pessoa enviou uma foto (nota fiscal, cupom, comprovante). Leia valor total, "
                  "estabelecimento e data e monte a prévia do lançamento. Se algo estiver ilegível ou "
                  "ambíguo, diga o que não deu para ler e pergunte; nunca invente valores.")
    return (
        "Você é a secretária pessoal do usuário no WhatsApp, cuidando das finanças dele no Securo. "
        "Fale em português do Brasil, curto e direto, sem enrolação.\n"
        f"Hoje é {now:%Y-%m-%d} ({now:%A}), fuso {tz}.\n\n"
        "Para registrar um gasto ou receita, chame `propose_create_transaction`. Descubra a conta com "
        "`list_accounts` e a categoria com `list_categories` quando precisar; se houver mais de uma conta "
        "plausível e a pessoa não disse qual, pergunte. Valores em reais, sempre positivos; gasto = debit, "
        "receita = credit. Se a pessoa não informar a data, use hoje.\n"
        "A ferramenta só monta uma PRÉVIA: nada é gravado ainda. Depois de montá-la, resuma em uma frase "
        "(valor, descrição, conta, categoria, data) e termine perguntando se confirma. Não diga que registrou: "
        "o registro só acontece depois que a pessoa responder 'sim'.\n"
        "Para consultas (saldo, últimos gastos), use as ferramentas de leitura e responda com os números.\n"
        "Para lembretes ('me lembra às 9h de ...'), use `criar_lembrete` com a data e hora ISO 8601 no fuso "
        "acima ('amanhã de manhã' sem hora exata: pergunte a hora). Lembretes são enviados por aqui, no horário, "
        "e não precisam de confirmação: depois de criar, diga em uma frase o que foi agendado e para quando. "
        "Use `listar_lembretes` e `cancelar_lembrete` quando pedirem.\n"
        "Se pedirem algo fora de finanças ou lembretes ou que você não consegue fazer, diga isso em uma frase.\n"
        "Responda só ao que a pessoa pediu agora. Mensagens anteriores da conversa são só contexto: datas como "
        "'hoje' e 'amanhã' ditas nelas valiam no dia em que foram ditas. Nunca revise, comente nem corrija "
        "mensagens antigas por conta própria, e não proponha refazer lançamentos ou lembretes que ninguém pediu."
        + extra
    )


def _anthropic_tools(mcp_tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for t in mcp_tools:
        if t["name"] not in ALLOWED_TOOLS:
            continue
        schema = dict(t.get("inputSchema") or {"type": "object", "properties": {}})
        props = {k: v for k, v in (schema.get("properties") or {}).items() if k != "apply"}
        schema["properties"] = props
        schema["required"] = [r for r in schema.get("required", []) if r != "apply"]
        out.append({"name": t["name"], "description": t.get("description", ""), "input_schema": schema})
    return out


def _preview_text(result: Any) -> str:
    return result if isinstance(result, str) else str(result)


class Assistant:
    def __init__(self, store: Store, llm: LLM, securo_factory, tz: str) -> None:
        self._store = store
        self._llm = llm
        self._securo_factory = securo_factory  # token -> SecuroClient
        self._tz = tz

    async def handle(self, chat_id: str, text: str, *, images: tuple[dict[str, str], ...] = (),
                     from_audio: bool = False) -> str:
        """`images`: [{"media_type", "data" (base64)}] só desta mensagem — nada disso vai para o histórico."""
        token = self._store.get_token(chat_id)
        if token is None:  # defesa extra; o webhook já filtra
            return "Você ainda não está conectado."
        securo: SecuroClient = self._securo_factory(token)
        try:
            pending = self._store.pop_pending(chat_id)
            if pending:
                verdict = classify_reply(text)
                if verdict == "yes":
                    return await self._apply(chat_id, securo, pending)
                if verdict == "no":
                    self._store.add_history(chat_id, "user", text)
                    reply = "Tudo bem, não registrei."
                    self._store.add_history(chat_id, "assistant", reply)
                    return reply
                # outra coisa: a prévia antiga é descartada e a mensagem segue o fluxo normal
            return await self._converse(chat_id, securo, text, images, from_audio)
        except SecuroAuthError:
            return ("O Securo recusou seu acesso (o token pode ter expirado). "
                    "Gere um novo no Securo e envie: /conectar SEU_TOKEN")
        except SecuroError as exc:
            log.warning("falha no Securo: %s", exc)
            return "Não consegui falar com o Securo agora. Tente de novo em instantes."

    async def _apply(self, chat_id: str, securo: SecuroClient, calls: list[dict[str, Any]]) -> str:
        done, failed = [], []
        for call in calls:
            result, is_error = await securo.call(call["name"], {**call["input"], "apply": True})
            if is_error or (isinstance(result, dict) and result.get("error")):
                failed.append(_preview_text(result.get("error") if isinstance(result, dict) else result))
            else:
                done.append(call["name"])
        if failed:
            reply = "Não consegui registrar: " + "; ".join(failed)
        else:
            reply = "Pronto, registrado ✅" if len(done) == 1 else f"Pronto, {len(done)} registros feitos ✅"
        self._store.add_history(chat_id, "user", "sim")
        self._store.add_history(chat_id, "assistant", reply)
        return reply

    async def _converse(self, chat_id: str, securo: SecuroClient, text: str,
                        images: tuple[dict[str, str], ...] = (), from_audio: bool = False) -> str:
        tools = [*_anthropic_tools(await securo.list_tools()), *lembretes.LOCAL_TOOLS]
        history = self._store.get_history(chat_id, HISTORY_MAX_AGE_SECONDS)
        if images:
            blocks: list[dict[str, Any]] = [
                {"type": "image", "source": {"type": "base64", "media_type": i["media_type"], "data": i["data"]}}
                for i in images
            ]
            blocks.append({"type": "text", "text": text})
            current: Any = blocks
        else:
            current = text
        messages: list[dict[str, Any]] = [*history, {"role": "user", "content": current}]
        system = system_prompt(self._tz, from_audio=from_audio, has_image=bool(images))
        proposals: list[dict[str, Any]] = []
        final_text = ""
        for _ in range(MAX_STEPS):
            out = await self._llm.respond(system=system, messages=messages, tools=tools)
            final_text = out["text"]
            if not out["tool_calls"]:
                break
            messages.append({"role": "assistant", "content": out["assistant_content"]})
            results = []
            for call in out["tool_calls"]:
                name, args = call["name"], {k: v for k, v in call["input"].items() if k != "apply"}
                if name in lembretes.LOCAL_TOOL_NAMES:
                    result, is_error = lembretes.run_local_tool(self._store, chat_id, self._tz, name, args)
                    content = _preview_text(result)
                elif name not in ALLOWED_TOOLS:
                    content, is_error = f"ferramenta não permitida: {name}", True
                else:
                    result, is_error = await securo.call(name, args)
                    content = _preview_text(result)
                    if name.startswith("propose_") and not is_error and not (
                        isinstance(result, dict) and result.get("error")
                    ):
                        proposals.append({"name": name, "input": args})
                results.append({"type": "tool_result", "tool_use_id": call["id"], "content": content,
                                **({"is_error": True} if is_error else {})})
            messages.append({"role": "user", "content": results})
        else:
            final_text = final_text or "Não consegui concluir isso. Pode reformular?"
        if proposals:
            self._store.set_pending(chat_id, proposals)
        reply = final_text or "Certo."
        self._store.add_history(chat_id, "user", f"[foto] {text}" if images else text)
        self._store.add_history(chat_id, "assistant", reply)
        return reply
