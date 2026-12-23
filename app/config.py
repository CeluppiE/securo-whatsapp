"""Configuração por variáveis de ambiente. Falta de variável obrigatória derruba a subida."""
from __future__ import annotations

import os
from dataclasses import dataclass


class ConfigError(RuntimeError):
    pass


def _req(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigError(f"variável obrigatória ausente: {name}")
    return value


@dataclass(frozen=True)
class Settings:
    securo_mcp_url: str
    waha_url: str
    waha_api_key: str
    waha_session: str
    webhook_hmac_secret: str
    anthropic_api_key: str
    model: str
    encryption_key: str
    db_path: str
    timezone: str
    groq_api_key: str = ""
    groq_stt_model: str = "whisper-large-v3-turbo"


def load() -> Settings:
    return Settings(
        securo_mcp_url=_req("SECURO_MCP_URL"),
        waha_url=_req("WAHA_URL").rstrip("/"),
        waha_api_key=os.environ.get("WAHA_API_KEY", ""),
        waha_session=os.environ.get("WAHA_SESSION", "default"),
        webhook_hmac_secret=os.environ.get("WAHA_WEBHOOK_HMAC_SECRET", ""),
        anthropic_api_key=_req("ANTHROPIC_API_KEY"),
        model=os.environ.get("ASSISTANT_MODEL", "claude-haiku-5-5"),
        encryption_key=_req("ENCRYPTION_KEY"),
        db_path=os.environ.get("DB_PATH", "/data/assistente.db"),
        timezone=os.environ.get("TIMEZONE", "America/Sao_Paulo"),
        groq_api_key=os.environ.get("GROQ_API_KEY", "").strip(),  # opcional: sem ela, áudio fica desligado
        groq_stt_model=os.environ.get("GROQ_STT_MODEL", "whisper-large-v3-turbo"),
    )
