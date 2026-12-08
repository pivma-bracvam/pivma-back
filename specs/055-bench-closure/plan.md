# Implementation Plan: Fechamento da bancada (resultados e destinação das amostras)

**Branch**: `feat/055-bench-closure` | **Date**: 2026-12-07 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/055-bench-closure/spec.md`

## Summary

A Etapa 3 ganha as duas últimas atividades por laboratório: `results_upload` (#30) e `sample_disposal` (#31, com custódia). O laboratório envia a planilha de resultados em CSV ou Excel, recebe a prévia com os erros por linha e coluna e confirma; a confirmação grava as linhas por código cego e conclui a execução pelo motor. Depois, o laboratório presta contas de cada frasco recebido com balanço de massa fechado, MTR opcional e aceite do termo. Admin e BraCVAM ganham uma rota para vincular o template de coleta ao processo antes da Etapa 3, e a homologação passa a exigir o vínculo. O motor por laboratório, a matriz de acesso e os alerts existentes fazem o resto: abertura, isolamento, dispensa, reabertura e avisos.

## Technical Context

**Language/Version**: Python 3.14

**Primary Dependencies**: FastAPI, SQLAlchemy 2 assíncrono, Pydantic v2, Alembic, `openpyxl` (já instalado); nova: `defusedxml` (R7)

**Storage**: PostgreSQL 17; três tabelas novas (data-model); arquivos em `ATTACHMENTS_DIR` como `Artifact`

**Testing**: pytest (unidade do parser, API, jornadas, migração), PostgreSQL da suíte

**Target Platform**: serviço web Linux (container)

**Project Type**: web-service (backend)

**Performance Goals**: ler e validar 10.000 linhas em uma requisição; sem meta própria além de não estourar memória (arquivo de até 5 MB, prévia com até 500 erros)

**Constraints**: sem e-mail nem alert novo (FR-024); sem mudar o contrato de rotas existentes; cegamento e isolamento por laboratório intactos (constituição III)

**Scale/Scope**: 2 serviços novos, 2 routers novos, 1 rota no router de processos, 1 regra na homologação, 3 modelos e 1 migração, 5 YAMLs de template, a matriz, testes e 8 páginas do manual

## Constitution Check

*GATE: avaliado antes da pesquisa e de novo depois do desenho.*

| Princípio | Avaliação | Evidência |
|---|---|---|
| I. Requisitos e evidência | PASS | Issues #30 e #31, RF042, RF043, RF045; quatro decisões do usuário de 2026-12-07 e as da equipe nas Clarifications e em `docs/observacoes-e-pendencias.md`. O Contexto da spec marca o que foi confirmado no código. Nenhum `NEEDS CLARIFICATION`. |
| II. Rastreabilidade e auditoria | PASS | Os três modelos herdam `AuditMixin`. Cinco eventos novos na linha do tempo (data-model). Arquivo substituído fica `SUPERSEDED`, sem exclusão; o registro confirmado e o de destinação não mudam. O termo aceito é copiado para o registro. |
| III. Segurança, autorização e sigilo | PASS | Acesso pela matriz e por `require_laboratory_run_access` a cada requisição; laboratório de quem envia vem das designações (R6). Código alheio vira `unknown_code` sem dono; resposta de execução fora do alcance igual à de laboratório sem execução. Nenhuma resposta, evento ou mensagem traz nome químico, CAS, substância ou valor de célula. Escritas com `TrustedOrigin`. `.xlsx` lido com `defusedxml` e teto de tamanho e de linhas. |
| IV. IA como apoio | N/A | A feature não toca IA. |
| V. Testes orientados a jornadas | PASS | Uma jornada por história, pela API, a partir do bootstrap (quickstart). Testes focados separados por erro, isolamento, concorrência, reabertura e migração. |
| VI. Simples e cirúrgico | PASS | Reusa `complete_laboratory_run`, `store_upload`, `_lock_process`, a matriz e os alerts. Uma função pura de validação; sem framework de planilha. Rotas de formulário intactas (R1). Mudança em código existente: uma regra em `_pending_by_point` e a rota de vínculo. |
| VII. Documentação do estado atual | PASS | Páginas em R13; `poe docs-build` na entrega; prosa revisada com `stop-slop`. |

**Re-check pós-desenho**: PASS. O desenho acrescentou uma dependência (`defusedxml`), justificada por segurança (R7), e nenhuma permissão nova: o vínculo usa `collection_templates.manage`.

## Desenho

### Atividades e matriz (FR-001, FR-002)

- Fase 3 dos cinco YAMLs com `results_upload` e `sample_disposal` (R1); `version` + 1 em cada um.
- Matriz `version: 2` com as duas linhas (R2).
- `tests/integration/bootstrap/test_template_phase_3.py` cobre a declaração; a referência de caracterização é regenerada (R3).

### Vínculo do template (US2; FR-003 a FR-005)

- `PUT /processes/{id}/collection-template` em `routers/processes.py`, com a regra em `collection_template_service.link_to_process` (R4).
- `structure_approval_service._pending_by_point`: `collection_template_missing` no ponto `sample_definition` (R5).

### Resultados (US1; FR-006 a FR-015)

- `core/results_service.py`:
  - `parse_results_file(path, extension) -> (header, rows)`: CSV e XLSX (R7).
  - `validate_results(header, rows, columns, codes, minimums) -> (normalized, errors)`: pura (R8).
  - `template_for_process`, `upload_draft`, `get_draft`, `submit_draft`, `list_submissions`, `get_submission`, `submission_rows`, `submission_file` (R9).
- `routers/results.py`: as rotas do contrato.

### Destinação (US3; FR-016 a FR-021)

- `core/sample_disposal_service.py`: `inventory`, `attach_mtr`, `submit`, `list_disposals`, `get_disposal`, `mtr_file`; constantes do termo (R10).
- `routers/sample_disposal.py`: as rotas do contrato.

### Comum (FR-022 a FR-025)

- Toda escrita: `TrustedOrigin`, `_lock_process`, `ensure_process_mutable`, execução vigente `IN_PROGRESS`.
- Schemas novos em `schemas.py`, com `LaboratoryRef`, `UserRef` e o novo `CollectionTemplateRef` (R11).
- Manual (R13).

## Project Structure

### Documentation (this feature)

```text
specs/055-bench-closure/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── bench-closure-api.md
├── checklists/
│   └── requirements.md
└── tasks.md             # /speckit-tasks
```

### Source Code (repository root)

```text
src/pivma/
├── access_matrix.yaml                       # 2 linhas, version 2
├── templates_data/0[1-5]_*.yaml             # fase 3, version + 1
├── schemas.py                               # schemas novos
├── core/
│   ├── database/models.py                   # 3 modelos
│   ├── collection_template_service.py       # link_to_process
│   ├── structure_approval_service.py        # collection_template_missing
│   ├── results_service.py                   # novo
│   └── sample_disposal_service.py           # novo
├── routers/
│   ├── processes.py                         # PUT collection-template
│   ├── results.py                           # novo
│   └── sample_disposal.py                   # novo
└── __init__.py                              # inclui os routers
migrations/versions/<rev>_bench_closure.py   # depois de b4d6f8a0c2e5

tests/
├── unit/test_results_validation.py
├── api/routers/test_results_upload_*.py
├── api/routers/test_sample_disposal_router.py
├── api/routers/test_process_collection_template.py
├── api/routers/test_collection_template_concurrency.py
├── api/routers/test_structure_approval_pending.py
├── integration/journeys/etapa_2_planejamento_preparacao/test_collection_template_link_journey.py
├── integration/journeys/etapa_3_execucao_validacao/test_results_upload_journey.py
├── integration/journeys/etapa_3_execucao_validacao/test_sample_disposal_journey.py
├── integration/migrations/test_bench_closure_migration.py
└── factories/                               # helpers de fase 3 com template de coleta

manual/                                      # páginas de R13
pyproject.toml, poetry.lock, uv.lock         # defusedxml
```

**Structure Decision**: o backend único de sempre. Um serviço e um router por atividade, como `sample_receipt_service` e `routers/sample_receipt.py`.

## Complexity Tracking

Nenhuma violação a justificar.
