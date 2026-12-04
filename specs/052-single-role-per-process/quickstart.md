# Quickstart: validar a regra de um cargo por processo

Guia de validação. O contrato está em
[contracts/participants-and-invites.md](contracts/participants-and-invites.md)
e o modelo em [data-model.md](data-model.md).

## Pré-requisitos

- Dependências instaladas (`poetry install`) e o PostgreSQL de teste que a
  suíte já usa.
- Branch `feat/052-single-role-per-process`, com a head de migração única:

```bash
poetry run alembic heads
```

Resultado esperado: uma linha, `b4d6f8a0c2e5 (head)`.

## 1. Migração

```bash
poetry run pytest tests/integration/migrations/test_single_role_per_process_migration.py -vv
```

Resultado esperado: a base com acúmulo falha com a lista de cada conflito
(processo, usuário, cargos) e sem dado pessoal; a base sem acúmulo migra; o
`downgrade` restaura o índice de três colunas (US5).

## 2. Regra na designação e no aceite

```bash
poetry run pytest tests/api/routers/test_participant_router.py tests/api/routers/test_invite_acceptance.py tests/integration/database/test_participant_rule.py -vv
```

Resultado esperado:

- Segundo cargo no mesmo processo, pelos dois caminhos: `409 role_already_held`
  com o cargo ativo na mensagem, e nada gravado (US1, US3).
- Outro processo e pessoa com perfil global: `201` (US1-6, US1-7).
- Aceite recusado: convite continua `pending` (US3-1).
- Revogar e designar no cargo novo: `201` (US4).

## 3. Concorrência

```bash
poetry run pytest tests/api/routers/test_participant_concurrency.py -vv
```

Resultado esperado: entre duas designações simultâneas do mesmo usuário no
mesmo processo, uma `201` e uma `409 role_already_held` com o cargo da
vencedora; uma só designação ativa e um só envio de designação (US1-8).

## 4. Convite para quem tem conta e e-mail da designação

```bash
poetry run pytest tests/unit/notifications/test_assignment_email_renderer.py tests/api/routers/test_assignment_email.py tests/api/routers/test_invites_router.py tests/api/routers/test_timeline_router.py -vv
```

Resultado esperado (US2):

- Designação direta com e-mail configurado: alert `assignment_created` e
  envio `assignment_email` para a conta.
- Sem e-mail configurado: só o alert, sem erro.
- Aceite, criação de processo e autodesignação: nenhum envio.
- Revogação com envio pendente: `NOTIFICATION_CANCELLED`.
- Convite para conta existente sem a posse do e-mail comprovada (hoje, toda
  conta): `201` com `status` `pending`, sem designação, como para quem não
  tem conta (R11).
- Com a posse comprovada (fixture `verified_email_ownership`): `201` com
  `status` `accepted`, designação ativa, alert e envio de designação, nenhum
  envio de convite; o token não abre (`404`) nem aceita
  (`409 invite_not_pending`).

## 5. Jornadas

```bash
poetry run pytest tests/integration/journeys -vv
```

Resultado esperado: as jornadas novas de cada história e as jornadas
ajustadas (research R9) passam.

A jornada do manual (US6) não passa pela API:

```bash
poetry run pytest tests/unit/test_manual_single_role.py -vv
```

## 6. Entrega

```bash
poe lint
```

```bash
poe test
```

```bash
poe docs-build
```

Resultado esperado: os três verdes.
