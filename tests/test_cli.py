from __future__ import annotations

import httpx
import pytest

from app import cli
from app.config import Settings


def cfg() -> Settings:
    return Settings(securo_mcp_url="x", waha_url="http://waha:3000", waha_api_key="k", waha_session="assistente",
                    webhook_hmac_secret="", anthropic_api_key="a", model="m", encryption_key="e",
                    db_path=":memory:", timezone="America/Sao_Paulo")


def client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_parear_envia_so_digitos_e_a_chave():
    seen = {}

    def handler(req):
        seen["url"], seen["key"], seen["body"] = str(req.url), req.headers["x-api-key"], req.read()
        return httpx.Response(201, json={"code": "ABCD-1234"})

    assert cli.parear(cfg(), client(handler), "+55 (45) 99999-0000") == "ABCD-1234"
    assert seen["url"] == "http://waha:3000/api/assistente/auth/request-code"
    assert seen["key"] == "k" and b"5545999990000" in seen["body"]


def test_parear_recusa_numero_ruim():
    with pytest.raises(SystemExit):
        cli.parear(cfg(), client(lambda r: httpx.Response(200)), "123")


def test_status():
    ok = client(lambda r: httpx.Response(200, json={"status": "SCAN_QR_CODE"}))
    assert cli.status(cfg(), ok) == "sessão assistente: SCAN_QR_CODE"
    assert "ainda não existe" in cli.status(cfg(), client(lambda r: httpx.Response(404)))


def test_main_amigavel_quando_waha_ainda_nao_subiu(monkeypatch, capsys):
    monkeypatch.setattr(cli.config, "load", cfg)

    def boom(*a, **k):
        raise httpx.ConnectError("recusada")

    monkeypatch.setattr(httpx.Client, "get", boom)
    assert cli.main(["status"]) == 1
    assert "ainda não está respondendo" in capsys.readouterr().out
