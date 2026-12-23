from __future__ import annotations

import base64

from app.main import MAX_AUDIO_BYTES
from .conftest import GOOD_TOKEN, FakeTranscriber, say, tool_call

MARCELO = "5545900000001@c.us"
AUDIO = {"mimetype": "audio/ogg; codecs=opus", "url": "http://waha:3000/api/files/a.oga", "error": None}
FOTO = {"mimetype": "image/jpeg", "url": "http://waha:3000/api/files/f.jpg", "error": None}


async def _conectado(env):
    await env.say(MARCELO, f"/conectar {GOOD_TOKEN}")


async def test_audio_vira_texto_e_mostra_o_que_entendeu(make_env):
    env = make_env([say("Confirma R$ 50 no restaurante?")], transcriber=FakeTranscriber("gastei 50 no restaurante"))
    await _conectado(env)
    env.waha.files[AUDIO["url"]] = b"ogg"
    await env.say(MARCELO, "", hasMedia=True, media=AUDIO)
    reply = env.last_reply()
    assert "Entendi: “gastei 50 no restaurante”" in reply and "Confirma R$ 50" in reply
    req = env.llm.requests[0]
    assert req["messages"][-1]["content"] == "gastei 50 no restaurante"
    assert "transcrita automaticamente" in req["system"]


async def test_audio_confirma_por_voz_mas_so_com_sim(make_env):
    t = FakeTranscriber("gastei 10 no café")
    env = make_env([tool_call("propose_create_transaction",
                              {"description": "café", "amount": 10, "type": "debit", "account_id": "acc-1"}),
                    say("Confirma R$ 10 no café?")], transcriber=t)
    await _conectado(env)
    env.waha.files[AUDIO["url"]] = b"ogg"
    await env.say(MARCELO, "", hasMedia=True, media=AUDIO)
    assert not any(c["args"].get("apply") for c in env.securo.calls)
    t.text = "Sim."
    await env.say(MARCELO, "", hasMedia=True, media=AUDIO)
    assert any(c["args"].get("apply") for c in env.securo.calls)


async def test_audio_desligado_sem_chave(make_env):
    env = make_env([])  # sem transcriber
    await _conectado(env)
    await env.say(MARCELO, "", hasMedia=True, media=AUDIO)
    assert "não está ativado" in env.last_reply()
    assert env.llm.requests == []


async def test_audio_falha_na_transcricao_ou_vazio(make_env):
    env = make_env([], transcriber=FakeTranscriber(fail=True))
    await _conectado(env)
    env.waha.files[AUDIO["url"]] = b"ogg"
    await env.say(MARCELO, "", hasMedia=True, media=AUDIO)
    assert "Não consegui ouvir" in env.last_reply()
    env.service.transcriber = FakeTranscriber(text="")
    await env.say(MARCELO, "", hasMedia=True, media=AUDIO)
    assert "Não entendi nada" in env.last_reply()


async def test_audio_grande_demais_e_download_que_falha(make_env):
    env = make_env([], transcriber=FakeTranscriber())
    await _conectado(env)
    env.waha.files[AUDIO["url"]] = b"x" * (MAX_AUDIO_BYTES + 1)
    await env.say(MARCELO, "", hasMedia=True, media=AUDIO)
    assert "grande demais" in env.last_reply()
    del env.waha.files[AUDIO["url"]]
    await env.say(MARCELO, "", hasMedia=True, media=AUDIO)
    assert "Pode mandar de novo" in env.last_reply()
    await env.say(MARCELO, "", hasMedia=True, media={"mimetype": "audio/ogg", "url": None, "error": None})
    assert "Pode mandar de novo" in env.last_reply()


async def test_foto_vai_ao_modelo_mas_nao_ao_historico(make_env):
    env = make_env([say("Vi R$ 42,90 no Mercado. Confirma?")])
    await _conectado(env)
    env.waha.files[FOTO["url"]] = b"jpegbytes"
    await env.say(MARCELO, "mercado", hasMedia=True, media=FOTO)
    assert "Confirma" in env.last_reply()
    content = env.llm.requests[0]["messages"][-1]["content"]
    assert content[0]["type"] == "image"
    assert content[0]["source"]["data"] == base64.b64encode(b"jpegbytes").decode()
    assert content[1] == {"type": "text", "text": "mercado"}
    assert "foto (nota fiscal" in env.llm.requests[0]["system"]
    hist = env.store.get_history(MARCELO)
    assert all(isinstance(h["content"], str) for h in hist) and "jpegbytes" not in str(hist)
    assert hist[0]["content"].startswith("[foto]")


async def test_estranho_nao_gasta_download_nem_modelo(make_env):
    env = make_env([], transcriber=FakeTranscriber())
    env.waha.files[AUDIO["url"]] = b"ogg"
    await env.say(MARCELO, "", hasMedia=True, media=AUDIO)  # nunca fez /conectar
    assert "/conectar" in env.last_reply()
    assert env.service.transcriber.calls == [] and env.llm.requests == []
