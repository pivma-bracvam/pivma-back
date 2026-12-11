# Implementation Plan: Preferências de notificação por categoria

**Branch**: `feat/058-notification-preferences` | **Date**: 2026-12-11 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/058-notification-preferences/spec.md`

## Summary

Cada pessoa liga ou desliga três categorias de aviso (tarefas, andamento e bancada); designações fica sempre ligada. Uma tabela guarda a escolha e o histórico. Uma cláusula SQL, aplicada na consulta que cria alerts e em três consultas de e-mail, tira da lista quem desligou a categoria. Duas rotas atendem o front.

## Technical Context

**Language/Version**: Python 3.14

**Primary Dependencies**: FastAPI, SQLAlchemy 2 assíncrono, Pydantic v2, Alembic; nenhuma nova

**Storage**: PostgreSQL 17, uma tabela nova

**Testing**: pytest com PostgreSQL real (jornadas, API, concorrência, migração)

**Target Platform**: serviço web Linux (container)

**Project Type**: web-service (backend)

**Performance Goals**: nenhuma meta própria; a conferência não acrescenta consulta às operações; sem canal de e-mail, os três acontecimentos que mandam alert e e-mail fazem uma a mais (R1)

**Constraints**: contratos existentes intactos; nenhum deadlock novo (R5); preferência invisível a outras pessoas

**Scale/Scope**: 1 serviço, 1 router, 1 tabela, 1 migração, 3 arquivos de domínio alterados e o manual

## Constitution Check

*GATE: avaliado antes da pesquisa e de novo depois do desenho.*

| Princípio | Avaliação | Evidência |
|---|---|---|
| I. Requisitos e evidência | PASS | Issue #66 e decisões do usuário de 2026-12-11. O conflito com o RF033 está registrado em `docs/observacoes-e-pendencias.md`. |
| II. Rastreabilidade e auditoria | PASS | `AuditMixin` e exclusão lógica guardam cada mudança. Não há evento na linha do tempo: a preferência não é ação sobre um processo. |
| III. Segurança e sigilo | PASS | Sessão nas duas rotas e origem confiável no `PATCH`; nenhuma rota aceita id de usuário. O filtro só retira destinatários, então o cegamento e o isolamento não mudam. |
| IV. IA como apoio | N/A | A feature não usa IA. |
| V. Testes por jornada | PASS | Uma jornada por história e testes focados por risco ([quickstart](quickstart.md)). |
| VI. Simples e cirúrgico | PASS | Sem dependência nem abstração nova; uma cláusula reusada em quatro consultas. |
| VII. Documentação | PASS | Manual no mesmo PR. |

**Re-check pós-desenho**: PASS. O `GET` devolve um objeto com quatro itens fixos, sem o envelope paginado: é a configuração de uma pessoa, e não uma listagem.

## Desenho

### Fundação

- Modelo e migração ([data-model](data-model.md)).
- As quatro categorias em `core/notification_preference_service.py`; o dicionário `kind` → categoria e os obrigatórios em `alert_service`, que importa o serviço novo, nunca o inverso (R3).

### Filtro (US1 e US2; FR-005 a FR-008, FR-011)

- `core/notification_preference_service.py`: a cláusula de R1.
- `add_alerts` aplica a cláusula quando o `kind` não é obrigatório.
- As três consultas de e-mail aplicam a cláusula, com a mesma leitura da escolha usada no alert (R1).

### Rotas (US1 e US3; FR-001 a FR-004, FR-009, FR-010)

- `core/notification_preference_service.py`: ler e mudar, com a trava de R5.
- `routers/notification_preferences.py`: `GET` e `PATCH` ([contrato](contracts/notification-preferences-api.md)).

### Código existente que muda

| Arquivo | Mudança |
|---|---|
| `core/alert_service.py` | dicionário `kind` → categoria, obrigatórios e cláusula em `add_alerts` |
| `core/process_engine.py` | escolha em `_return_email_recipients` (antes `_active_proponent_emails`) |
| `core/sample_receipt_service.py` | escolha em `_selection_group_recipients` e `_laboratory_recipients` |
| `core/database/models.py`, `schemas.py` | modelo e schemas |
| `pivma/__init__.py` | registro do router |

### Manual (FR-013)

- `explicacao/alertas.md`: categorias e obrigatórios.
- `explicacao/notificacoes.md`: e-mails que seguem a escolha.
- `explicacao/escopo.md`: RF033 deixa de listar a falta de preferência.

## Project Structure

### Documentation (this feature)

```text
specs/058-notification-preferences/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/notification-preferences-api.md
├── checklists/requirements.md
└── tasks.md              # /speckit-tasks
```

### Source Code (repository root)

```text
src/pivma/
├── core/notification_preference_service.py   # novo
└── routers/notification_preferences.py       # novo
migrations/versions/                          # 1 migração
tests/
├── api/routers/                              # testes focados e concorrência
├── integration/journeys/etapa_{1,4}_*/       # jornadas
├── integration/{database,notifications,migrations}/
├── unit/core/                                # tipos e categorias
└── factories/
manual/
docs/observacoes-e-pendencias.md              # decisões da Spec 058
```

**Structure Decision**: serviço em `core/` e router fino, como nos alerts.

## Complexity Tracking

Nenhuma violação a justificar.
