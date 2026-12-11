# Implementation Plan: Avaliação independente do Comitê ad hoc

**Branch**: `feat/056-adhoc-evaluation` | **Date**: 2026-12-07 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/056-adhoc-evaluation/spec.md`

## Summary

A Etapa 4 entra nos templates como a fase `phase_4_evaluation_conclusion`, com a atividade `adhoc_evaluation` (#32). Ela abre quando `results_upload` conclui. Cada especialista do Comitê ad hoc lê os resultados confirmados sob rótulos cegos de laboratório e de substância, consulta as métricas descritivas calculadas na hora, salva um rascunho de parecer, anexa um PDF opcional e envia. A avaliação encerra sozinha quando todo parecerista efetivo enviou, ou a gestão a encerra antes, com ao menos um parecer. Depois do encerramento, a gestão lê os pareceres com identidade, e os pareceristas leem os dos outros como "Parecerista #n". O motor, a matriz de acesso, os anexos e os alerts existentes fazem a abertura, o bloqueio na reabertura, o acesso e os avisos.

## Technical Context

**Language/Version**: Python 3.14

**Primary Dependencies**: FastAPI, SQLAlchemy 2 assíncrono, Pydantic v2, Alembic; nenhuma dependência nova (as métricas usam `statistics` da biblioteca padrão, R8)

**Storage**: PostgreSQL 17; duas tabelas novas (data-model); PDF em `ATTACHMENTS_DIR` como `Artifact`

**Testing**: pytest (unidade das métricas, API, jornadas, concorrência, migração), PostgreSQL da suíte

**Target Platform**: serviço web Linux (container)

**Project Type**: web-service (backend)

**Performance Goals**: nenhuma meta própria; nenhuma fonte define uma. Os dados saem paginados (até 100 linhas por página)

**Constraints**: cegamento total para o parecerista (FR-006, constituição III); um único tipo novo de alert e nenhum e-mail (FR-026); contratos existentes intactos

**Scale/Scope**: 1 serviço novo, 1 router novo, 2 ganchos em rotas existentes (revogação e desativação de conta), 1 filtro na linha do tempo, 2 modelos e 1 migração, 5 YAMLs, a matriz, testes e 10 páginas do manual (1 nova e 9 atualizadas, R13)

## Constitution Check

*GATE: avaliado antes da pesquisa e de novo depois do desenho.*

| Princípio | Avaliação | Evidência |
|---|---|---|
| I. Requisitos e evidência | PASS | Issue #32; RF050, RF051 e RF052; três decisões do usuário de 2026-12-07 e as da equipe nas Clarifications e em `docs/observacoes-e-pendencias.md`. O Contexto da spec marca o que foi confirmado no código. Nenhum `NEEDS CLARIFICATION`. |
| II. Rastreabilidade e auditoria | PASS | Os dois modelos herdam `AuditMixin`. Cinco eventos novos na linha do tempo (data-model): sortear os rótulos, salvar o rascunho, anexar, enviar e encerrar gravam evento, como `FORM_DRAFT_SAVED` e `RESULTS_DRAFT_UPLOADED`. PDF substituído fica `SUPERSEDED`, sem exclusão. Parecer enviado não muda; parecer de execução cancelada ou encerrada antes da reabertura fica gravado (FR-024). |
| III. Segurança, autorização e sigilo | PASS | Acesso pela matriz e pela designação efetiva a cada requisição (R5). Rótulos cegos no lugar de laboratório e substância; sem código cego (R3, R4). Eventos de rascunho, anexo e envio escondidos dos outros pareceristas, e tarefa aberta para todo o comitê até o encerramento (R10, FR-014). Varredura das respostas por teste, inclusive SDS (R12). Escritas com `TrustedOrigin`, `_lock_process` e processo mutável; o acesso é resolvido antes de qualquer checagem de estado, então quem não vê o processo recebe `404` mesmo em processo arquivado (R5); ordem das travas sem deadlock (R9). Conflito de interesse vigente bloqueia o encerramento pela gestão. Mensagens de erro sem valores enviados. |
| IV. IA como apoio | N/A | A feature não toca IA; RF053 fica fora. |
| V. Testes orientados a jornadas | PASS | Uma jornada por história, pela API, a partir do bootstrap (quickstart). Testes focados separados por erro, cargo negado, isolamento, concorrência, reabertura e migração. |
| VI. Simples e cirúrgico | PASS | Reusa `_complete_activity_run`, `_lock_process`, `store_upload`, a matriz, `alert_process` e a leitura dos resultados da 055. Métricas numa função pura, sem gravar. Mudança em código existente: um filtro em `_visible_events`; na revogação, a chamada a `maybe_close`; na desativação de conta, a trava dos processos antes da linha do usuário e a chamada a `maybe_close`. Colunas reusam `ResultsColumnPublic`. |
| VII. Documentação do estado atual | PASS | Páginas em R13; `poe docs-build` na entrega; prosa revisada com `stop-slop`. |

**Re-check pós-desenho**: PASS. O desenho não acrescentou dependência nem permissão: o encerramento usa `is_process_manager`, e o resto vem da matriz. As respostas seguem a convenção de listagens e referências (R11): envelope com `filters_applied` e `sort`, `UserRef` na pessoa, auditoria no parecer próprio e não nos itens, métricas como relatório. Revisado de novo depois das duas rodadas do `/speckit-analyze` de 2026-12-08.

## Desenho

### Atividade e matriz (FR-001 a FR-003)

- Fase 4 nos cinco YAMLs (R1); `version` + 1 em cada um.
- Matriz `version: 3` com a linha `adhoc_evaluation` (R2).
- `tests/integration/bootstrap/test_template_phase_4.py` cobre a declaração; a referência de caracterização é regenerada (R2).

### Rótulos e dados (US1, US2; FR-004 a FR-006)

- `core/adhoc_evaluation_service.py`:
  - `ensure_labels(session, process_id, user_id)`: cria os rótulos que faltam, sob trava do processo, e grava `ADHOC_LABELS_DRAWN` quando cria algum (R3).
  - `structure(session, process_id, user_id)`: colunas do template e rótulos (R4).
  - `dataset(session, process_id, user_id, page, per_page)`: linhas confirmadas da execução vigente de cada laboratório, com rótulos, paginadas (R4).

### Métricas (US1; FR-007 a FR-009)

- `compute_metrics(rows, columns) -> list[dict]`: pura, testada à parte (R8).
- `metrics(session, process_id, user_id)`: lê o `dataset` e chama `compute_metrics`.

### Parecer (US1; FR-010 a FR-014)

- `get_own_opinion`, `save_draft`, `attach_pdf`, `own_pdf_file`, `submit_opinion` (R6, R7); salvar, anexar e enviar gravam evento (R10).

### Encerramento e leitura (US4; FR-018 a FR-024)

- `maybe_close(session, process, actor_id)`: confere a condição sob a trava do processo e encerra (R9); chamado em `submit_opinion`, na revogação de designação (`routers/process_participants.py`) e na desativação de conta (`routers/users.py`), que passa a travar os processos antes da linha do usuário.
- `close_by_manager`, `evaluator_progress`, `list_opinions`, `opinion_pdf_file` (R9, R11).

### Comum (FR-015 a FR-017, FR-025 a FR-027)

- `routers/adhoc_evaluation.py`: as rotas do contrato.
- `routers/processes.py::_visible_events`: filtro dos três eventos de parecer (R10).
- `alert_service.ADHOC_EVALUATION_CLOSED` (R9).
- Schemas novos em `schemas.py` (R11). Manual (R13).

## Project Structure

### Documentation (this feature)

```text
specs/056-adhoc-evaluation/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── adhoc-evaluation-api.md
├── checklists/
│   └── requirements.md
└── tasks.md             # /speckit-tasks
```

### Source Code (repository root)

```text
src/pivma/
├── access_matrix.yaml                       # 1 linha, version 3
├── templates_data/0[1-5]_*.yaml             # fase 4, version + 1
├── schemas.py                               # schemas novos
├── core/
│   ├── database/models.py                   # 2 modelos
│   ├── alert_service.py                     # ADHOC_EVALUATION_CLOSED
│   └── adhoc_evaluation_service.py          # novo
├── routers/
│   ├── adhoc_evaluation.py                  # novo
│   ├── processes.py                         # filtro dos eventos de parecer
│   ├── process_participants.py              # maybe_close na revogação
│   └── users.py                             # trava e maybe_close na desativação
└── __init__.py                              # inclui o router
migrations/versions/<rev>_adhoc_evaluation.py  # depois de 1843c029a03e

tests/
├── unit/test_adhoc_metrics.py
├── api/routers/test_adhoc_evaluation_*.py
├── api/routers/test_adhoc_blinding_sweep.py
├── integration/bootstrap/test_template_phase_4.py
├── integration/journeys/etapa_4_avaliacao_conclusao/test_adhoc_evaluation_journey.py
├── integration/journeys/etapa_4_avaliacao_conclusao/test_adhoc_closure_journey.py
├── integration/migrations/test_adhoc_evaluation_migration.py
└── factories/adhoc_evaluation_factory.py    # processo com resultados confirmados

manual/                                      # páginas de R13
```

**Structure Decision**: o backend único de sempre. Um serviço e um router para a atividade, como `results_service` e `routers/results.py`.

## Complexity Tracking

Nenhuma violação a justificar.
