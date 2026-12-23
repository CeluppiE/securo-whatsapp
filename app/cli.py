"""Comandos de operação, rodados dentro do container:

    docker compose exec assistente python -m app.cli status
    docker compose exec assistente python -m app.cli parear 5545999999999

`parear` pede ao WAHA um código de 8 caracteres para digitar no WhatsApp do chip
(Aparelhos conectados › Conectar com número de telefone) — não precisa de QR nem de painel.
"""
from __future__ import annotations

import re
import sys

import httpx

from . import config


def _headers(cfg: config.Settings) -> dict[str, str]:
    return {"X-Api-Key": cfg.waha_api_key} if cfg.waha_api_key else {}


def status(cfg: config.Settings, http: httpx.Client) -> str:
    r = http.get(f"{cfg.waha_url}/api/sessions/{cfg.waha_session}", headers=_headers(cfg), timeout=20)
    if r.status_code == 404:
        return "sessão ainda não existe (aguarde o WAHA subir ou veja os logs)"
    r.raise_for_status()
    return f"sessão {cfg.waha_session}: {r.json().get('status')}"


def parear(cfg: config.Settings, http: httpx.Client, numero: str) -> str:
    digitos = re.sub(r"\D", "", numero)
    if not 10 <= len(digitos) <= 15:
        raise SystemExit("número inválido: use DDI+DDD+número, só dígitos (ex. 5545999999999)")
    r = http.post(f"{cfg.waha_url}/api/{cfg.waha_session}/auth/request-code",
                  json={"phoneNumber": digitos}, headers=_headers(cfg), timeout=30)
    r.raise_for_status()
    return str(r.json().get("code", r.text))


def main(argv: list[str]) -> int:
    cfg = config.load()
    with httpx.Client() as http:
        try:
            if argv[:1] == ["status"]:
                print(status(cfg, http))
            elif argv[:1] == ["parear"] and len(argv) == 2:
                print("Código (digite no WhatsApp do chip): " + parear(cfg, http, argv[1]))
            else:
                print(__doc__)
                return 2
        except httpx.ConnectError:
            print("O WAHA ainda não está respondendo. Se acabou de subir, espere ~30 s e tente de novo; "
                  "se persistir: docker compose logs --tail 30 waha-assistente")
            return 1
        except httpx.HTTPStatusError as exc:
            print(f"O WAHA recusou o pedido (HTTP {exc.response.status_code}): {exc.response.text[:200]}")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
