#!/usr/bin/env bash
# Cria o .env com todas as chaves geradas aqui mesmo. Você só preenche ANTHROPIC_API_KEY depois.
# Não sobrescreve um .env existente.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -e .env ] && { echo ".env já existe; nada feito." >&2; exit 1; }
waha_key=$(openssl rand -hex 24)
cat > .env <<ENV
SECURO_MCP_URL=http://mcp-server:8765/mcp
WAHA_URL=http://waha-assistente:3000
WAHA_SESSION=assistente
WAHA_API_KEY=${waha_key}
WAHA_API_KEY_SHA512=$(printf '%s' "$waha_key" | sha512sum | cut -d' ' -f1)
WAHA_WEBHOOK_HMAC_SECRET=$(openssl rand -hex 32)
ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')
ASSISTANT_MODEL=claude-haiku-5-5
ANTHROPIC_API_KEY=
GROQ_API_KEY=
GROQ_STT_MODEL=whisper-large-v3-turbo
DB_PATH=/data/assistente.db
TIMEZONE=America/Sao_Paulo
ENV
chmod 600 .env
echo ".env criado. Falta preencher ANTHROPIC_API_KEY e, para áudio, GROQ_API_KEY (nano .env)."
