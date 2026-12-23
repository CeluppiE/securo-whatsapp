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

## Subir na VPS (junto do Securo, sem mexer nele)
```bash
cd /root && git clone https://github.com/CeluppiE/securo-whatsapp && cd securo-whatsapp
./scripts/preparar-env.sh        # gera todas as chaves; falta só ANTHROPIC_API_KEY
nano .env                         # preencha ANTHROPIC_API_KEY (e GROQ_API_KEY, se quiser áudio)
docker compose up -d --build      # sobe o assistente + um WAHA só dele, na rede securo_default
docker compose exec assistente python -m app.cli status
docker compose exec assistente python -m app.cli parear 5545999999999   # número do CHIP; devolve um código
```
No celular do chip: WhatsApp › Aparelhos conectados › Conectar um aparelho › **Conectar com número de
telefone** e digite o código. Depois, do número de quem vai usar: `/conectar SEU_TOKEN`.

Atualizar: `git pull && docker compose up -d --build`. O Securo não é tocado em nenhum momento.

## Desenvolver
```bash
python -m venv .venv && . .venv/bin/activate && pip install -e '.[dev]' && pytest
```

## Lembretes
"Me lembra amanhã às 9h da reunião" → o serviço agenda e envia a mensagem no horário, pelo mesmo
chat. Ficam no SQLite do próprio serviço (o Securo não é tocado). Se o WAHA estiver fora na hora,
tenta de novo a cada 20 s; passadas 24 h sem conseguir, descarta em vez de mandar lembrete velho.

## Áudio e foto
- **Áudio:** transcrito pelo Groq (Whisper, `GROQ_API_KEY`; sem a chave o áudio fica desligado e o
  bot pede para escrever). O bot sempre devolve `🎙️ Entendi: “…”` antes de responder, e a prévia
  + "sim" continuam valendo. Limite de 3 MB por áudio. O áudio sai da VPS rumo ao Groq.
- **Foto** (nota, cupom, comprovante): o próprio modelo lê. Limite de 5 MB. A imagem não é guardada
  no histórico do serviço, e o WAHA apaga a mídia recebida em 5 min (`WHATSAPP_FILES_LIFETIME`).
- O serviço só baixa de `/api/files/` do WAHA configurado; o host nunca vem do evento.

## Limites desta versão
Texto, áudio e foto; finanças (lançar e consultar) e lembretes; sem agenda do Google ainda.
