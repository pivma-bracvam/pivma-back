# Implementation Plan: Reestruturação interna em camadas e workflow com transições explícitas

**Branch**: `feat/059-internal-restructure` | **Date**: 2026-12-12 | **Spec**: [spec.md](spec.md)

**Input**: [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md)

## Summary

Mover `src/pivma/` para três camadas (`api`, `core`, `infra`) com nove grupos de assunto, e dar ao workflow uma tabela de transições por entidade, uma API pública e handlers por `activity_type`. A API pública não muda: um snapshot do OpenAPI e a suíte atual verificam cada etapa. São oito etapas, com uma PR única no fim, na ordem da seção [Etapas](#etapas).

## Technical Context

**Language/Version**: Python 3.14

**Primary Dependencies**: FastAPI, SQLAlchemy 2 assíncrono, Pydantic v2, Alembic. Nova dependência de desenvolvimento: `import-linter`.

**Storage**: PostgreSQL 17 com pgvector. Duas migrações (data-model M1 e M2).

**Testing**: Pytest com Testcontainers. Snapshot do OpenAPI novo; testes unitários do workflow novos; o resto da suíte só muda imports.

**Target Platform**: serviço web em contêiner (Dockerfile, `entrypoint.sh`).

**Project Type**: web service (backend).

**Performance Goals**: nenhuma mudança. As consultas e travas do motor continuam as mesmas.

**Constraints**: contrato da API inalterado (FR-001); nenhum módulo de reexportação (research R9); cada etapa entra sozinha em `develop`.

**Scale/Scope**: ~35 mil linhas em 85 arquivos de `src/pivma/`; 354 arquivos de teste.

## Constitution Check

*GATE: avaliado antes da pesquisa e de novo depois do desenho.*

| Princípio | Avaliação | Evidência |
|---|---|---|
| I. Requisitos e evidência | PASS | Pedido do usuário de 2026-12-12; decisões nas Clarifications; diagnóstico com arquivo e linha em [research.md](research.md). |
| II. Rastreabilidade e auditoria | PASS | FR-015: os mesmos `AuditEvent`, com os mesmos `event_type` e contexto. Nenhum modelo novo. |
| III. Segurança e sigilo | PASS | Autorização, cegamento e isolamento mudam só de arquivo (`core/access/`). Os testes de acesso e de cegamento ficam inalterados. |
| IV. IA como apoio | PASS | A pré-avaliação muda só a forma de liberar a triagem (research R4); a decisão continua humana. |
| V. Testes por jornada | PASS | As jornadas existentes são a verificação de cada etapa; o snapshot do OpenAPI cobre o contrato; o workflow ganha testes de transição. |
| VI. Simples e cirúrgico | PASS com ressalva | A spec é uma refatoração ampla, pedida pelo usuário, com escopo fechado: sem regra de negócio nova e sem abstração além do workflow. Ver [Complexity Tracking](#complexity-tracking). |
| VII. Documentação | PASS | `AGENTS.md` já descreve a estrutura-alvo (constituição 2.0.0); `README.md` e `manual/` mudam nas etapas que movem caminhos citados neles. |
| Restrições técnicas, "Arquitetura do código" | PASS | Esta spec implementa a subseção. |

**Re-check pós-desenho**: PASS. As duas migrações não mudam dado visível: M1 corrige um rótulo interno e M2 só adiciona `CHECK`.

## Project Structure

### Documentation (this feature)

```text
specs/059-internal-restructure/
├── spec.md
├── research.md
├── plan.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── api-contract.md
│   └── architecture.md
├── checklists/requirements.md
└── tasks.md
```

### Source Code (estrutura-alvo)

```text
src/pivma/
├── __init__.py
├── app.py                          # create_app, lifespan, include_router (hoje __init__.py)
├── api/
│   ├── deps.py                     # Session, CurrentUser, TrustedOrigin, Settings, PageQuery
│   ├── errors.py                   # handler de DomainError + OpenAPI de erro
│   └── routers/
│       ├── accounts/               auth, users, rbac, admin_logs
│       ├── catalog/                institutional, process_templates, collection_templates, ai_evaluations
│       ├── notifications/          alerts, preferences
│       ├── processes/              processes, forms, tasks
│       ├── submission/             pre_evaluation, return_review, triage, submission_versions
│       ├── governance/             participants, invites, structure_approval
│       ├── samples/                samples, receipt, disposal
│       ├── execution/              results, laboratory_runs
│       └── conclusion/             adhoc_evaluation, consolidation, deliberation
├── core/
│   ├── errors.py  audit.py  listing.py  references.py
│   ├── workflow/
│   │   ├── states.py  engine.py  dependencies.py  laboratory.py  definition.py  handlers.py
│   ├── access/
│   │   ├── access_matrix.py  access_matrix.yaml  authorization.py  visibility.py  security.py
│   ├── services/
│   │   ├── __init__.py             # ACTIVITY_HANDLERS
│   │   ├── accounts/               users, password_reset, contact_verification, rbac, admin_logs
│   │   ├── catalog/                institutional, process_templates, collection_templates, ai_evaluation
│   │   ├── notifications/          alerts, preferences
│   │   ├── processes/              processes, forms, attachments, progress, tasks
│   │   ├── submission/             submission, pre_evaluation, return_review, triage
│   │   ├── governance/             participants, invites, role_assignment, structure_approval
│   │   ├── samples/                definition, receipt, disposal
│   │   ├── execution/              results, laboratory_runs
│   │   └── conclusion/             adhoc_evaluation, consolidation, deliberation
│   ├── schemas/
│   │   ├── common.py               # refs, erro, paginação, envelope de listagem
│   │   └── accounts.py  catalog.py  notifications.py  processes.py  submission.py
│   │       governance.py  samples.py  execution.py  conclusion.py
│   └── bootstrap/
│       ├── rbac.py  system.py  templates.py  demo_accounts.py
│       └── data/templates/*.yaml, data/demo_accounts.yaml
└── infra/
    ├── settings.py  logging.py  storage.py  pubchem.py
    ├── db/
    │   ├── session.py  base.py
    │   └── models/                 um arquivo por grupo + workflow.py e audit.py (data-model)
    ├── notifications/              channels, crypto, renderers, outbox, worker
    └── ai/                         provider, contracts, schemas, pipeline, consolidation
```

**Structure Decision**: opção A das Clarifications, com os grupos de research R11.

## Mapeamento dos arquivos atuais

### Raiz e infraestrutura

| Hoje | Destino |
|---|---|
| `__init__.py` | `app.py` (o `__init__.py` fica vazio) |
| `dependencies.py` | `api/deps.py` |
| `errors.py` | `api/errors.py` |
| `core/errors.py` | parte HTTP (`api_error`, `http_error`, `domain_error`) → `api/errors.py`; formato e mensagens → `core/errors.py` |
| `core/database/__init__.py` | `infra/db/session.py` |
| `core/database/models.py` | `infra/db/base.py` + `infra/db/models/*` |
| `core/settings.py`, `core/logging.py` | `infra/settings.py`, `infra/logging.py` |
| `core/pubchem.py` | `infra/pubchem.py` |
| `notifications/*` | `infra/notifications/*` (`service.py` → `outbox.py`) |
| `ai/*` | `infra/ai/*` (`evaluation_pipeline.py` → `pipeline.py`) |
| `core/attachment_service.py` | disco → `infra/storage.py`; regras → `core/services/processes/attachments.py` |
| `bootstrap_*.py` | `core/bootstrap/{rbac,system,templates,demo_accounts}.py` |
| `templates_data/`, `demo_accounts.yaml` | `core/bootstrap/data/` |
| `access_matrix.yaml` | `core/access/access_matrix.yaml` |

### Núcleo

| Hoje | Destino |
|---|---|
| `core/access_matrix.py`, `core/authorization.py`, `core/security.py` | `core/access/` |
| `core/listing.py` | `core/listing.py` (`PageQuery` e `PerPageQuery` → `api/deps.py`) |
| `core/references.py` | `core/references.py` |
| `core/log_service.py` | `core/services/accounts/admin_logs.py` |
| `core/password_reset_service.py`, `core/contact_verification.py` | `core/services/accounts/` |
| `core/collection_template_service.py` | `core/services/catalog/collection_templates.py` |
| `core/evaluation_service.py` | `core/services/catalog/ai_evaluation.py` |
| `core/alert_service.py`, `core/notification_preference_service.py` | `core/services/notifications/alerts.py`, `preferences.py` |
| `core/process_progress.py` | `core/services/processes/progress.py` |
| `core/pre_evaluation_service.py`, `core/return_review_service.py` | `core/services/submission/` |
| `core/participant_service.py`, `core/invite_service.py`, `core/structure_approval_service.py` | `core/services/governance/` |
| `core/sample_service.py`, `core/sample_receipt_service.py`, `core/sample_disposal_service.py` | `core/services/samples/definition.py`, `receipt.py`, `disposal.py` |
| `core/results_service.py` | `core/services/execution/results.py` |
| `core/adhoc_evaluation_service.py`, `core/consolidation_service.py`, `core/deliberation_service.py` | `core/services/conclusion/` |
| lógica de consulta hoje nos routers (`users`, `rbac`, `institutional`, `tasks`, `auth`) | `core/services/<grupo>/` correspondente |

### Desmonte de `core/process_engine.py`

| Trecho | Destino |
|---|---|
| exceções (`ProcessEngineError` e subclasses) | `core/errors.py` |
| constantes de status, `IMMUTABLE_*`, `TERMINAL_*` | `core/workflow/states.py` |
| `process_visibility_clause`, `proponent_process_clause`, `role_process_clause`, `activity_view_clause`, `visible_process` | `core/access/visibility.py` |
| `submission_state_clause` | `core/services/processes/processes.py` |
| `require_activity_access`, `require_laboratory_run_access` | `core/access/authorization.py` |
| `delete_process`, `archive_process`, ações de ciclo de vida | `core/services/processes/processes.py` (usa `engine.cancel_open_work`) |
| `ensure_process_mutable` | `core/workflow/engine.py`. Em `processes.py` criaria um ciclo: `processes.py` importa a deliberação e a consolidação, que usam a função |
| `generate_process_code`, assinatura do proponente e auditoria de criação | `core/services/processes/processes.py` |
| `_create_phases_and_activities`, `_init_first_activity`, parte de `instantiate_process` | `core/workflow/engine.py` (`instantiate`) |
| `_compute_activity_due_date`, `_resolve_activity_cargo`, `validate_execution_scopes`, `_template_activity_data` | `core/workflow/definition.py` |
| `_dependency_satisfied`, `_advance_dependent_activities` | `core/workflow/dependencies.py` |
| `_activate_activity`, `_complete_activity_run` | `core/workflow/engine.py` (`open_activity`, `complete_run`) |
| execução por laboratório (`_frozen_laboratory_ids` até `_finish_laboratory_run`) | `core/workflow/laboratory.py` |
| `waive_laboratory`, `reopen_laboratory_run`, `complete_laboratory_run` como casos de uso com permissão | `core/services/execution/laboratory_runs.py` |
| formulários: rascunho, validação, anexos, versões devolvidas | `core/services/processes/forms.py` |
| `update_process_submission` e o Dossiê de Submissão | `core/services/submission/submission.py`, para `forms.py` ficar abaixo de 1.500 linhas |
| `submit_activity_form` | parte genérica → `forms.py` (handler `form`); dossiê e IA → `core/services/submission/submission.py` (handler `submission`) |
| `_find_role_assignment_activity`, `_role_closing_blocker`, `_maybe_close_role_assignment_activity` | `core/services/governance/role_assignment.py` |
| `_open_triage_run`, `save_field_reviews`, `execute_triage_decision`, `_handle_*` | `core/services/submission/triage.py` |
| `open_return_review`, `cancel_open_return_review`, e-mails de retorno, `_open_new_submission_run` | `core/services/submission/return_review.py`. `pre_evaluation.py` importa o módulo (`return_review.open_return_review`), porque `return_review.py` também importa `pre_evaluation` |
| `update_form_template_definition`, `_prune_evaluation_assignments` | `core/services/catalog/process_templates.py` |

### Routers

| Hoje | Destino |
|---|---|
| `auth`, `users`, `rbac`, `admin_logs` | `api/routers/accounts/` |
| `institutional`, `collection_templates`, `ai_evaluations` | `api/routers/catalog/` |
| rotas `/processes/templates*` de `processes.py` | `api/routers/catalog/process_templates.py` |
| `alerts`, `notification_preferences` | `api/routers/notifications/` |
| `processes` (restante), `forms`, `tasks` | `api/routers/processes/` |
| rotas `/processes/{id}/submission-versions*` de `processes.py` | `api/routers/submission/submission_versions.py` |
| `pre_evaluation`, `return_review`, `triage` | `api/routers/submission/` |
| `process_participants`, `invites`, `structure_approval` | `api/routers/governance/` |
| `samples`, `sample_receipt`, `sample_disposal` | `api/routers/samples/` |
| `results`, `laboratory_runs` | `api/routers/execution/` |
| `adhoc_evaluation`, `consolidation`, `deliberation` | `api/routers/conclusion/` |

**Ordem de registro**: `app.py` registra `catalog/process_templates.py` antes de `processes/processes.py`, para `/processes/templates` casar antes de `/processes/{id}`, como hoje dentro de `processes.py`. O snapshot do OpenAPI e os testes de rota pegam uma inversão.

### Schemas

`schemas.py` já tem seções por assunto. Cada classe vai para o grupo do router que a usa como `response_model` ou corpo; as classes usadas por mais de um grupo (referências, erro, paginação, envelopes, filtros) vão para `common.py`. Os nomes de classe não mudam (contrato: [api-contract.md](contracts/api-contract.md)).

## Workers

São os únicos módulos de `core/` que fazem commit (FR-011):

| Worker | Onde |
|---|---|
| execução da pré-avaliação (`_execute`) e varredura de execuções presas | `core/services/submission/pre_evaluation.py` |
| envio de notificações | `infra/notifications/worker.py` |

## Etapas

Cada etapa entra na `develop` local, sem push. No fim, uma branch de feature leva tudo numa PR única para `develop` (Clarifications). Cada etapa termina com: suíte inteira verde, snapshot do OpenAPI igual, `poe lint` e `poe docs-build` verdes, e as buscas de [architecture.md](contracts/architecture.md) coladas na mensagem do commit.

| Etapa | Conteúdo | Natureza | História |
|---|---|---|---|
| 0 | Snapshot do OpenAPI e teste; `import-linter` em modo relatório | rede de segurança | US1, US5 |
| 1 | `infra/` (settings, logging, db, notifications, ai, pubchem, storage) | só move | US2 |
| 2 | `api/` (routers por grupo, deps, errors) e `app.py`; `poe serve`, Dockerfile, `entrypoint.sh`, `migrations/env.py` | só move | US2 |
| 3 | `schemas.py` → `core/schemas/`; `models.py` → `infra/db/models/` | só move | US2 |
| 4 | Handler único de erros; commit só no router e nos workers | mecânico | US4 |
| 5 | `core/access/`, `core/services/<grupo>/`, `core/bootstrap/`; consultas dos routers para os serviços | só move | US2 |
| 6 | `core/workflow/` (states, engine, dependencies, laboratory, definition, handlers); migrações M1 e M2; tipos `submission` e `triage` nos YAMLs | comportamento preservado | US3 |
| 7 | Casos tortos pela API do workflow; fim de `process_engine.py`; zero `noqa: PLC2701`; `import-linter` bloqueante | comportamento preservado | US3, US5 |

As etapas 1 a 3 e 5 só movem código; a etapa 4 muda o mecanismo de erro e de commit sem mudar respostas; as etapas 6 e 7 mudam o motor e precisam dos testes de caracterização antes.

## Complexity Tracking

| Exceção | Por que é necessária | Alternativa mais simples rejeitada porque |
|---|---|---|
| Refatoração de todo `src/pivma/` (Princípio VI pede mudança cirúrgica) | O usuário pediu a reestruturação para acabar com contornos; a causa está espalhada por 12 arquivos e 9 módulos que chamam funções privadas | Corrigir só os casos tortos manteria o motor sem tabela de transições, e a próxima spec criaria outro atalho |
| PR única no fim, e não uma por entrega (constituição, Fluxo de desenvolvimento) | O usuário decidiu nas Clarifications: ele aprovaria as próprias PRs | Uma PR por etapa não acrescentaria revisão |
| Tabela de transições e handlers no workflow | FR-005 a FR-007 | Manter os status como strings livres deixa a constituição 2.0.0 sem cumprimento |
