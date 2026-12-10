# Implementation Plan: Consolidação técnica e deliberação final

**Branch**: `feat/057-consolidation-deliberation` | **Date**: 2026-12-09 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/057-consolidation-deliberation/spec.md`

## Summary

A fase 4 dos templates ganha duas atividades. Em `technical_consolidation` (#33), o Grupo Gestor compara os pareceres do Comitê ad hoc, pede esclarecimentos e envia a síntese. Em `final_deliberation` (#34), BraCVAM ou Grupo Gestor registra veredito, recomendações e o relatório em PDF, e o processo encerra em `CLOSED`. O BraCVAM pode publicar o método para consulta sem login. O motor, a matriz, os alerts, a fila de e-mail e a gravação de PDF existentes fazem a maior parte. O plano também corrige dois deadlocks que já existiam (research R9).

## Technical Context

**Language/Version**: Python 3.14

**Primary Dependencies**: FastAPI, SQLAlchemy 2 assíncrono, Pydantic v2, Alembic; nenhuma nova

**Storage**: PostgreSQL 17, três tabelas novas; PDF em `ATTACHMENTS_DIR` como `Artifact`

**Testing**: pytest com PostgreSQL real (jornadas, API, concorrência, migração)

**Target Platform**: serviço web Linux (container)

**Project Type**: web-service (backend)

**Performance Goals**: nenhuma meta própria; nenhuma fonte define uma. Listagens paginadas e veredito lido em lote por página

**Constraints**: cegamento dos pareceristas e das substâncias; nenhum dado de método não publicado fora do login; nenhum deadlock (FR-016); contratos existentes intactos

**Scale/Scope**: 2 serviços e 2 routers novos, 3 tabelas, 1 migração, 5 YAMLs, a matriz, e o manual

## Constitution Check

*GATE: avaliado antes da pesquisa e de novo depois do desenho.*

| Princípio | Avaliação | Evidência |
|---|---|---|
| I. Requisitos e evidência | PASS | Issues #33 e #34, RF027, RF054 e RF060; 14 decisões justificadas nas Clarifications. Um ponto aberto: o RF061 pede gerar o relatório, e a #34 pede enviá-lo em PDF. O plano segue a #34, e a implementação pergunta ao usuário antes da US3. |
| II. Rastreabilidade e auditoria | PASS | Três modelos com `AuditMixin`; seis eventos novos; nada é apagado. O worker grava o evento do envio de e-mail em transação separada (R9): uma queda entre as duas perde o evento, e o resultado fica em `notifications`. |
| III. Segurança e sigilo | PASS | Matriz a cada requisição; `404` a quem não vê; conflito bloqueia decisões; rotas públicas em router próprio, com schema fechado (R3); cegamento reusado da 056 (R6). |
| IV. IA como apoio | N/A | A feature não usa IA. |
| V. Testes por jornada | PASS | Uma jornada por história e testes focados por risco ([quickstart](quickstart.md)). |
| VI. Simples e cirúrgico | PASS | Sem dependência nem abstração nova. Código existente só muda onde a feature pede. |
| VII. Documentação | PASS | Manual no mesmo PR. |

**Re-check pós-desenho**: PASS. O desenho não criou permissão nem exceção de convenção. A mudança em `lock_accounts` e `deactivate_user` se justifica: FR-016 a exige, e o deadlock foi reproduzido.

## Desenho

### Fundação (FR-001, FR-002)

- Atividades, matriz (R1), modelos e migração ([data-model](data-model.md)).

### Consolidação (US1 e US2; FR-003 a FR-008)

- `core/consolidation_service.py`: painel, rascunho, envio, e pedir, listar e responder esclarecimento.
- `routers/consolidation.py`.

### Deliberação e publicação (US3 e US4; FR-009 a FR-014)

- `core/deliberation_service.py`: estado, deliberação, relatório, publicação, consulta pública, e o veredito em lote para a listagem.
- `routers/deliberation.py`: rotas do processo e o router público.

### Código existente que muda

| Arquivo | Mudança |
|---|---|
| `core/adhoc_evaluation_service.py` | `store_pdf` e `_activity` ganham parâmetros (R7); função nova com os destinatários do alert de encerramento (R9) |
| `dependencies.py`, `routers/users.py` | correção do deadlock (R9, FR-016) |
| `routers/processes.py`, `schemas.py` | `verdict` na listagem, no detalhe e no filtro; sujeito do e-mail (R8) |
| `core/participant_service.py` | a designação trava o processo antes de conferir o status (R9, FR-016) |
| `notifications/worker.py` | evento do envio em transação separada (R9, FR-017), se o deadlock se confirmar |
| `core/alert_service.py`, `notifications/renderers.py` | três alerts e dois e-mails |
| `pivma/__init__.py` | registro dos routers |

### Auditoria (FR-015)

Os seis eventos do [data-model](data-model.md), gravados na transação da ação.

## Project Structure

### Documentation (this feature)

```text
specs/057-consolidation-deliberation/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/conclusion-api.md
├── checklists/requirements.md
└── tasks.md              # /speckit-tasks
```

### Source Code (repository root)

```text
src/pivma/
├── core/consolidation_service.py     # novo
├── core/deliberation_service.py      # novo
├── routers/consolidation.py          # novo
├── routers/deliberation.py           # novo
├── templates_data/0[1-5]_*.yaml      # version + 1
└── access_matrix.yaml                # version 4
migrations/versions/                  # 1 migração
tests/
├── api/routers/                      # testes focados e concorrência
├── integration/journeys/etapa_4_avaliacao_conclusao/
├── integration/{bootstrap,migrations}/
└── factories/
manual/                               # guia novo e referência
docs/observacoes-e-pendencias.md      # decisões da Spec 057
```

**Structure Decision**: serviço por domínio em `core/` e router fino, como nas Specs 055 e 056.

## Complexity Tracking

Nenhuma violação a justificar.
