from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from app import lembretes
from .conftest import GOOD_TOKEN, say, tool_call

MARCELO = "5545900000001@c.us"
BRT = timezone(timedelta(hours=-3))


def iso_em(segundos: int, naive: bool = False) -> str:
    d = datetime.now(BRT) + timedelta(seconds=segundos)
    return d.replace(tzinfo=None).isoformat() if naive else d.isoformat()


async def conectado(env):
    await env.say(MARCELO, f"/conectar {GOOD_TOKEN}")


async def test_cria_lembrete_pelo_assistente(make_env):
    env = make_env([
        tool_call("criar_lembrete", {"texto": "reunião", "quando": iso_em(3600)}),
        say("Combinado, te lembro em 1h."),
    ])
    await conectado(env)
    await env.say(MARCELO, "me lembra da reunião daqui a 1h")
    itens = env.store.list_reminders(MARCELO)
    assert [i["text"] for i in itens] == ["reunião"]
    assert env.last_reply() == "Combinado, te lembro em 1h."
    assert env.store.pop_pending(MARCELO) is None  # lembrete não gera pergunta de confirmação


async def test_data_sem_fuso_usa_o_fuso_configurado(make_env):
    env = make_env()
    res, erro = lembretes.run_local_tool(env.store, MARCELO, "America/Sao_Paulo", "criar_lembrete",
                                         {"texto": "x", "quando": iso_em(7200, naive=True)})
    assert not erro
    due = env.store.list_reminders(MARCELO)[0]["due_at"]
    assert abs(due - (time.time() + 7200)) < 5


async def test_recusa_horario_passado_e_data_invalida(make_env):
    env = make_env()
    for quando in (iso_em(-3600), "amanhã cedo", ""):
        res, erro = lembretes.run_local_tool(env.store, MARCELO, "America/Sao_Paulo", "criar_lembrete",
                                             {"texto": "x", "quando": quando})
        assert erro and "erro" in res
    assert env.store.list_reminders(MARCELO) == []


async def test_listar_e_cancelar_so_os_proprios(make_env):
    env = make_env()
    outro = "5545900000002@c.us"
    a = env.store.add_reminder(MARCELO, "meu", int(time.time()) + 600)
    b = env.store.add_reminder(outro, "do outro", int(time.time()) + 600)
    res, _ = lembretes.run_local_tool(env.store, MARCELO, "America/Sao_Paulo", "listar_lembretes", {})
    assert [i["texto"] for i in res["lembretes"]] == ["meu"]
    _, erro = lembretes.run_local_tool(env.store, MARCELO, "America/Sao_Paulo", "cancelar_lembrete", {"id": b})
    assert erro and len(env.store.list_reminders(outro)) == 1
    _, erro = lembretes.run_local_tool(env.store, MARCELO, "America/Sao_Paulo", "cancelar_lembrete", {"id": a})
    assert not erro and env.store.list_reminders(MARCELO) == []


async def test_limite_de_pendentes(make_env):
    env = make_env()
    for i in range(lembretes.MAX_PENDING_PER_CHAT):
        env.store.add_reminder(MARCELO, f"l{i}", int(time.time()) + 600)
    _, erro = lembretes.run_local_tool(env.store, MARCELO, "America/Sao_Paulo", "criar_lembrete",
                                       {"texto": "mais um", "quando": iso_em(600)})
    assert erro


async def test_envia_so_o_vencido_e_so_uma_vez(make_env):
    env = make_env()
    agora = int(time.time())
    env.store.add_reminder(MARCELO, "venceu", agora - 5)
    env.store.add_reminder(MARCELO, "futuro", agora + 3600)
    assert await lembretes.send_due(env.store, env.waha, agora) == 1
    assert env.waha.sent == [(MARCELO, "⏰ Lembrete: venceu")]
    assert await lembretes.send_due(env.store, env.waha, agora) == 0
    assert [r["text"] for r in env.store.list_reminders(MARCELO)] == ["futuro"]


async def test_falha_de_envio_tenta_de_novo(make_env):
    env = make_env()
    agora = int(time.time())
    env.store.add_reminder(MARCELO, "importante", agora - 5)
    original = env.waha.send_text

    async def quebrado(chat_id, text):
        raise RuntimeError("WAHA fora")

    env.waha.send_text = quebrado
    assert await lembretes.send_due(env.store, env.waha, agora) == 0
    assert len(env.store.list_reminders(MARCELO)) == 1  # continua pendente
    env.waha.send_text = original
    assert await lembretes.send_due(env.store, env.waha, agora + 20) == 1


async def test_lembrete_velho_demais_e_descartado_sem_enviar(make_env):
    env = make_env()
    agora = int(time.time())
    env.store.add_reminder(MARCELO, "antigo", agora - lembretes.MAX_LATE_SECONDS - 60)
    assert await lembretes.send_due(env.store, env.waha, agora) == 0
    assert env.waha.sent == [] and env.store.list_reminders(MARCELO) == []


async def test_desconectar_apaga_lembretes(make_env):
    env = make_env()
    await conectado(env)
    env.store.add_reminder(MARCELO, "x", int(time.time()) + 600)
    await env.say(MARCELO, "/desconectar")
    assert env.store.list_reminders(MARCELO) == []
