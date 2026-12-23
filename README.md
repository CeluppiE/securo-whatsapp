# securo-whatsapp

Assistente de WhatsApp para o [Securo](https://github.com/securo-finance/securo), em **serviço
separado**: não altera o Securo, então atualizar o Securo continua sendo só `pull` + `up -d`.

```
WhatsApp ─ WAHA ─► este serviço ─► Securo (MCP, rede interna)
```

## Como funciona
- Cada pessoa se cadastra sozinha, do próprio número: `/conectar SEU_TOKEN`
  (token de *Agentes › Conexões › Acesso MCP externo*; vale para um workspace — pessoal **ou** empresa).
  Quem hospeda não precisa saber o token de ninguém. Tokens ficam cifrados (Fernet).
- Número não cadastrado recebe só uma instrução fixa: não chama modelo, não gasta nada.
- "Gastei 50 no restaurante" → o assistente monta a **prévia** → pergunta → só um "sim" grava.
  O modelo nunca envia `apply`: quem repete a chamada com `apply=true` é o serviço,
  depois da resposta afirmativa. Prévia esquece em 10 min ou com qualquer outra mensagem.
- Só um conjunto pequeno de ferramentas do Securo chega ao modelo (`ALLOWED_TOOLS` em `app/assistant.py`).

## Subir
1. `cp .env.example .env` e preencher (chave do modelo, WAHA, `ENCRYPTION_KEY`).
2. No WAHA, webhook para `http://assistente-whatsapp:8080/webhook` com o evento `message`
   (e o mesmo segredo HMAC de `WAHA_WEBHOOK_HMAC_SECRET`).
3. Somar `docker-compose.example.yml` ao compose do Securo e subir.

## Desenvolver
```bash
python -m venv .venv && . .venv/bin/activate && pip install -e '.[dev]' && pytest
```

## Lembretes
"Me lembra amanhã às 9h da reunião" → o serviço agenda e envia a mensagem no horário, pelo mesmo
chat. Ficam no SQLite do próprio serviço (o Securo não é tocado). Se o WAHA estiver fora na hora,
tenta de novo a cada 20 s; passadas 24 h sem conseguir, descarta em vez de mandar lembrete velho.

## Limites desta versão
Só texto; finanças (lançar e consultar) e lembretes; sem agenda do Google ainda.
