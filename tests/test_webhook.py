from __future__ import annotations

import hashlib
import hmac
import json

import httpx

from app.main import create_app
from .conftest import GOOD_TOKEN, say

MARCELO = "5545900000001@c.us"


async def test_ignora_proprias_grupos_e_duplicadas(make_env):
    env = make_env()
    await env.service.handle_event({"event": "message", "payload": {
        "id": "a", "from": MARCELO, "fromMe": True, "body": "oi"}})
    await env.service.handle_event({"event": "message", "payload": {
        "id": "b", "from": "1203@g.us", "fromMe": False, "body": "oi"}})
    assert env.waha.sent == []
    for _ in range(2):  # mesma mensagem entregue duas vezes
        await env.service.handle_event({"event": "message", "payload": {
            "id": "c", "from": MARCELO, "fromMe": False, "body": "oi"}})
    assert len(env.waha.sent) == 1


async def test_tipo_de_midia_nao_suportado(make_env):
    env = make_env([])
    await env.say(MARCELO, f"/conectar {GOOD_TOKEN}")
    await env.say(MARCELO, "", hasMedia=True, media={"mimetype": "video/mp4", "url": "http://x/api/files/a.mp4"})
    assert "texto, áudio e foto" in env.last_reply()


async def test_limite_por_minuto(make_env):
    env = make_env()
    for _ in range(25):
        await env.say(MARCELO, "oi")
    assert len(env.waha.sent) == 20


async def test_assinatura_hmac(make_env):
    env = make_env()
    env.service.hmac_secret = "segredo"
    app = create_app(env.service)
    body = json.dumps({"event": "message", "payload": {"id": "z", "from": MARCELO, "fromMe": False, "body": "oi"}}).encode()
    good = hmac.new(b"segredo", body, hashlib.sha512).hexdigest()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        assert (await c.post("/webhook", content=body)).status_code == 401
        assert (await c.post("/webhook", content=body, headers={"X-Webhook-Hmac": "ff"})).status_code == 401
        assert (await c.post("/webhook", content=body, headers={"X-Webhook-Hmac": good})).status_code == 200
        assert (await c.get("/health")).json() == {"status": "ok"}
