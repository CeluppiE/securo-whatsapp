from __future__ import annotations

import time

from app import store as store_mod
from .conftest import GOOD_TOKEN, say, tool_call

MARCELO = "5545900000001@c.us"


async def connect(env, chat=MARCELO):
    await env.say(chat, f"/conectar {GOOD_TOKEN}")


async def test_numero_desconhecido_nao_chama_o_modelo(make_env):
    env = make_env()
    await env.say(MARCELO, "gastei 50 no restaurante")
    assert "/conectar" in env.last_reply()
    assert env.llm.requests == []
    assert env.securo.calls == []


async def test_conectar_guarda_token_cifrado(make_env):
    env = make_env()
    await connect(env)
    assert "Conectado" in env.last_reply()
    assert env.store.get_token(MARCELO) == GOOD_TOKEN
    assert GOOD_TOKEN.encode() not in open(env.db_path, "rb").read()


async def test_conectar_com_token_invalido_e_recusado(make_env):
    env = make_env()
    await env.say(MARCELO, "/conectar token-errado")
    assert "não aceitou" in env.last_reply()
    assert env.store.get_token(MARCELO) is None


async def test_lancamento_so_grava_depois_do_sim(make_env):
    args = {"description": "Restaurante", "amount": 50, "type": "debit", "account_id": "acc-1"}
    env = make_env([
        tool_call("list_accounts", {}, "c1"),
        # o modelo tenta gravar sozinho: o serviço tem que descartar o apply
        tool_call("propose_create_transaction", {**args, "apply": True}, "c2"),
        say("Registrar despesa de R$ 50 em Restaurante (Carteira, hoje). Confirma?"),
    ])
    await connect(env)
    await env.say(MARCELO, "gastei 50 no restaurante")
    assert "Confirma?" in env.last_reply()
    escritas = [c for c in env.securo.calls if c["args"].get("apply")]
    assert escritas == []  # nada gravado ainda

    await env.say(MARCELO, "Sim")
    escritas = [c for c in env.securo.calls if c["args"].get("apply")]
    assert len(escritas) == 1
    assert escritas[0]["name"] == "propose_create_transaction"
    assert escritas[0]["args"] == {**args, "apply": True}
    assert "registrado" in env.last_reply()


async def test_apply_nao_aparece_no_esquema_do_modelo_e_ferramentas_fora_da_lista_somem(make_env):
    env = make_env([say("oi")])
    await connect(env)
    await env.say(MARCELO, "oi")
    tools = {t["name"]: t for t in env.llm.requests[0]["tools"]}
    assert "propose_delete_budget" not in tools
    assert "apply" not in tools["propose_create_transaction"]["input_schema"]["properties"]


async def test_nao_cancela_a_previa(make_env):
    args = {"description": "Café", "amount": 8, "type": "debit", "account_id": "acc-1"}
    env = make_env([tool_call("propose_create_transaction", args), say("Confirma?"), say("Sim o quê?")])
    await connect(env)
    await env.say(MARCELO, "café 8")
    await env.say(MARCELO, "não")
    assert [c for c in env.securo.calls if c["args"].get("apply")] == []
    await env.say(MARCELO, "sim")  # a prévia já foi descartada
    assert [c for c in env.securo.calls if c["args"].get("apply")] == []


async def test_mensagem_qualquer_descarta_a_previa(make_env):
    args = {"description": "Café", "amount": 8, "type": "debit", "account_id": "acc-1"}
    env = make_env([tool_call("propose_create_transaction", args), say("Confirma?"), say("Claro, diga."), say("Sim o quê?")])
    await connect(env)
    await env.say(MARCELO, "café 8")
    await env.say(MARCELO, "na verdade me lembra de uma coisa")
    await env.say(MARCELO, "sim")
    assert [c for c in env.securo.calls if c["args"].get("apply")] == []


async def test_sim_sem_nada_pendente_nao_grava(make_env):
    env = make_env([say("Sim o quê?")])
    await connect(env)
    await env.say(MARCELO, "sim")
    assert env.securo.calls == [{"name": "list_accounts", "args": {}}] or all(
        not c["args"].get("apply") for c in env.securo.calls)
    assert env.last_reply() == "Sim o quê?"


async def test_previa_expira(make_env, monkeypatch):
    args = {"description": "Café", "amount": 8, "type": "debit", "account_id": "acc-1"}
    env = make_env([tool_call("propose_create_transaction", args), say("Confirma?"), say("Sim o quê?")])
    await connect(env)
    await env.say(MARCELO, "café 8")
    real = time.time
    monkeypatch.setattr(store_mod.time, "time", lambda: real() + store_mod.PENDING_TTL_SECONDS + 5)
    await env.say(MARCELO, "sim")
    assert [c for c in env.securo.calls if c["args"].get("apply")] == []


async def test_ferramenta_fora_da_lista_nao_e_chamada(make_env):
    env = make_env([tool_call("propose_delete_budget", {"id": "x"}), say("Não posso fazer isso.")])
    await connect(env)
    await env.say(MARCELO, "apaga meu orçamento")
    assert all(c["name"] != "propose_delete_budget" for c in env.securo.calls)


async def test_token_expirado_pede_novo(make_env):
    env = make_env([say("oi")])
    await connect(env)
    env.securo.valid_tokens.clear()
    await env.say(MARCELO, "oi")
    assert "/conectar" in env.last_reply()


async def test_securo_fora_do_ar(make_env):
    env = make_env([say("oi")])
    await connect(env)
    env.securo.down = True
    await env.say(MARCELO, "oi")
    assert "Não consegui falar com o Securo" in env.last_reply()


async def test_cada_pessoa_usa_o_proprio_token(make_env):
    env = make_env()
    env.securo.valid_tokens.add("tok-outro")
    await connect(env)
    await env.say("5545900000002@c.us", "/conectar tok-outro")
    assert env.store.get_token(MARCELO) == GOOD_TOKEN
    assert env.store.get_token("5545900000002@c.us") == "tok-outro"


async def test_desconectar_apaga_tudo(make_env):
    env = make_env([say("oi")])
    await connect(env)
    await env.say(MARCELO, "oi")
    await env.say(MARCELO, "/desconectar")
    assert env.store.get_token(MARCELO) is None
    assert env.store.get_history(MARCELO) == []


async def test_conversa_de_ontem_nao_volta_ao_modelo(make_env):
    env = make_env([say("Pronto."), say("Oi!")])
    await env.say(MARCELO, f"/conectar {GOOD_TOKEN}")
    await env.say(MARCELO, "oi")
    # envelhece o que já está no histórico para 20 h atrás
    env.store._db.execute("update history set created_at = created_at - ?", (20 * 3600,))
    env.store._db.commit()
    await env.say(MARCELO, "e agora?")
    msgs = env.llm.requests[-1]["messages"]
    assert msgs == [{"role": "user", "content": "e agora?"}]
    assert "Nunca revise" in env.llm.requests[-1]["system"]
