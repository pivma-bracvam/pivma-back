# Operar em produção

## Serviços

```mermaid
flowchart LR
    F[Frontend] -->|HTTPS| API[api<br/>Uvicorn]
    API --> DB[(PostgreSQL 18<br/>pgvector)]
    W[worker<br/>notificações] --> DB
    W -->|SMTP| M[Provedor de e-mail]
    API -->|HTTPS| O[OpenAI]
```

| Serviço | Imagem | Função |
|---|---|---|
| `api` | `Dockerfile` do repositório | API. O `entrypoint.sh` roda `alembic upgrade head` e `python -m pivma.core.bootstrap.system` antes do Uvicorn |
| `worker` | A mesma imagem | `python -m pivma.infra.notifications.worker`. Sem ele, nenhum e-mail sai |
| `db` | `pgvector/pgvector:pg18` | Banco |

A imagem instala as dependências pelo `uv.lock`, sem o grupo `dev`.

## Configuração mínima

| Variável | Produção |
|---|---|
| `DATABASE_URL` | Banco de produção |
| `JWT_SECRET_KEY` | Aleatória, 32 bytes ou mais |
| `AUTH_ALLOWED_ORIGINS` | Só as origens HTTPS do frontend |
| `AI_PROVIDER`, `OPENAI_API_KEY` | `openai` e a chave |
| `NOTIFICATION_EMAIL_BACKEND` | `smtp` |
| `SMTP_*`, `NOTIFICATION_FROM_ADDRESS` | Provedor de e-mail |
| `NOTIFICATION_ENCRYPTION_KEY` | Chave Fernet (gerar abaixo); se estiver malformada, a aplicação não inicia |
| `INVITE_URL_TEMPLATE`, `PASSWORD_RESET_URL_TEMPLATE` | Páginas do frontend, com `{token}` |
| `SAMPLE_QR_BASE_URL` | Endereço público do frontend |

Lista completa em [Variáveis de ambiente](../referencia/ambiente.md).

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Trocar a chave com envios pendentes faz esses envios falharem como `decrypt`.

## E-mail

- Qualquer provedor SMTP serve (SES, Brevo, Postmark, Mailgun…): é trocar as
  variáveis `SMTP_*`. `SMTP_SECURITY`: `starttls` (porta 587), `ssl` (465) ou
  `none`.
- O sistema só envia. O domínio do remetente precisa de SPF, DKIM e DMARC.
- Sem `NOTIFICATION_EMAIL_BACKEND`, convites por e-mail respondem
  `409 channel_unavailable` e a recuperação de senha não envia nada (o log
  registra `password_reset_unavailable`).

## Anexos

Os arquivos ficam em `ATTACHMENTS_DIR` (`var/attachments` por padrão), no
disco do contêiner. Monte um volume nesse caminho para não perdê-los ao
recriar o contêiner.

## Atualizar

```bash
docker compose up -d --build api worker
```

A API aplica as migrações e o provisionamento na subida. Recrie também o
`worker`, que usa a mesma imagem.

### Do PostgreSQL 17 para o 18

O PostgreSQL 18 não abre os dados do 17. Se o volume tiver dados antigos, o
contêiner `db` para na subida e não altera nada. Migre com dump e restauração.
Os comandos supõem o projeto do Compose chamado `pivma-back`; confira o nome do
volume com `docker volume ls`.

1. Com a versão antiga ainda no ar, pare quem escreve, gere o dump e confira se
   ele abre:

    ```bash
    docker compose stop api worker
    docker compose exec -T db pg_dump -U db_user -Fc db > db17.dump
    docker compose exec -T db pg_restore --list < db17.dump | head
    ```

2. Pare os serviços e copie o volume antes de apagá-lo:

    ```bash
    docker compose down
    docker run --rm -v pivma-back_pgdata:/de -v pivma-back_pgdata17:/para \
      alpine cp -a /de/. /para/
    docker volume rm pivma-back_pgdata
    ```

3. Atualize o código, suba só o banco e restaure. A API precisa ficar parada:
   ela criaria as tabelas antes da restauração.

    ```bash
    docker compose up -d db
    docker compose exec -T db pg_restore -U db_user -d db --exit-on-error < db17.dump
    docker compose up -d --build api worker
    ```

Apague `db17.dump` e o volume `pivma-back_pgdata17` depois de conferir o
sistema. O dump contém dados do estudo: não o deixe em pasta compartilhada.

O workflow da `develop` sobe a `api` a cada push, e o Compose recria o `db`
junto. Faça os passos 1 e 2 no servidor antes do merge que troca a versão.

## Observar

| O quê | Onde |
|---|---|
| Logs da aplicação | Arquivos JSONL em `application/` e `ai/`, com rotação diária e 7 dias de retenção. O diretório `logs/` é calculado a partir do pacote instalado: no desenvolvimento, `logs/` na raiz do repositório; na imagem, `/app/.venv/lib/python3.14/logs` |
| Saída do servidor | `docker compose logs -f api` e `docker compose logs -f worker` |
| Envios com falha | `delivery.error_code` do convite e o evento `NOTIFICATION_FAILED` na linha do tempo do processo (envios de recuperação de senha não têm processo) |
| Pré-avaliações presas | Na subida, a API marca como falha as execuções que ficaram em andamento |
