# Implementation Plan: Matriz de acesso central

**Branch**: `feat/051-access-matrix` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/051-access-matrix/spec.md`

## Summary

Uma matriz de acesso única, em `src/pivma/access_matrix.yaml`, passa a dizer quem acompanha, vê e edita cada atividade, com o escopo de laboratório, quem identifica quem e as regras de isolamento e cegamento. Um módulo novo, `pivma.core.access_matrix`, carrega e valida o arquivo e oferece a regra em Python e em SQL. As funções de autorização que hoje leem `view_roles` e `edit_roles` ou os grupos fixos do `ProgressView` passam a consultar o módulo, mantendo nome e contrato. As colunas copiadas saem do banco, e os templates perdem o bloco `access`. A primeira versão reproduz o comportamento atual, provado por um teste de caracterização escrito antes da troca. Uma página do manual sai da matriz ([research](research.md)).

## Technical Context

**Language/Version**: Python 3.14

**Primary Dependencies**: FastAPI, SQLAlchemy assíncrono, Pydantic, PyYAML, MkDocs (hook do manual)

**Storage**: PostgreSQL. Remove `activity_instances.view_roles` e `edit_roles`. A matriz fica num arquivo do repositório, em memória

**Testing**: Pytest: unitário da matriz (`tests/unit/`), caracterização e células em `tests/api/routers/`, equivalência SQL em `tests/integration/database/`, migração em `tests/integration/migrations/`, bootstrap em `tests/integration/bootstrap/`, jornadas em `tests/integration/journeys/`

**Target Platform**: serviço web em Linux (Docker)

**Project Type**: web-service (backend)

**Performance Goals**: nenhuma rota mais lenta. A cláusula SQL troca `any_(view_roles)` por `key IN (...)` por cargo, sem consulta extra ([R12](research.md#r12-desempenho))

**Constraints**: contratos de resposta iguais (FR-014); respostas iguais às de hoje na primeira versão (FR-013, SC-004); negação por padrão (FR-009)

**Scale/Scope**: 16 atividades, 14 cargos, 3 níveis; 12 funções de autorização trocam a fonte; 5 templates; 1 migração; 1 página do manual

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Princípio | Antes | Depois do desenho |
|---|---|---|
| I. Requisitos e evidência | PASS: issue #87, decisões do usuário e da equipe de 2026-12-02 em Clarifications e em `docs/observacoes-e-pendencias.md` | PASS: cada decisão de [research](research.md) aponta o FR que atende |
| II. Rastreabilidade e auditoria | PASS: nenhum evento muda | PASS: a matriz é versionada no repositório, com `version` no arquivo e na página do manual; os eventos continuam iguais. O evento não grava a versão da matriz: quem via o quê numa data passada sai do histórico do git. A PR registra esse limite |
| III. Segurança, autorização e sigilo | PASS: a checagem continua no backend a cada requisição; a matriz troca só a fonte da concessão | PASS: negação por padrão, `404` sem `view`, conflito de interesse no `edit`, Admin sem amostras; a caracterização e os testes por célula cobrem cegamento e isolamento por laboratório ([R8](research.md#r8-testes-caracterização-células-e-equivalência)) |
| IV. IA como apoio, decisão humana | PASS: não toca IA | PASS: não toca IA |
| V. Testes orientados a jornadas | PASS com exceção: jornadas pela API para US1, US2 e US3 | PASS com exceção: [quickstart](quickstart.md) lista jornadas, caracterização, células e equivalência. **Exceção na US4**: o ator é a equipe gerando o manual, sem rota da API. A jornada da US4 percorre o hook do MkDocs (troca uma célula, gera a página, lê a célula nova) em `tests/unit/test_mkdocs_access_matrix.py` ([R8](research.md#r8-testes-caracterização-células-e-equivalência)) |
| VI. Simples e cirúrgico | PASS: um arquivo e um módulo novos; as funções existentes mantêm nome e contrato | PASS: sem rota, tabela ou permissão nova; resumo por atividade, regra por fase e exceção por processo ficam fora |
| VII. Documentação do estado atual | PASS: FR-016 pede o manual | PASS: páginas listadas abaixo |

## Project Structure

### Documentation (this feature)

```text
specs/051-access-matrix/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── access-matrix.md
├── checklists/
│   └── requirements.md
└── tasks.md
```

### Source Code (repository root)

```text
src/pivma/
├── access_matrix.yaml                 # novo: a matriz
├── core/
│   ├── access_matrix.py               # novo: carga, validação, regra em Python e em SQL
│   ├── authorization.py               # laboratory_run_visibility_clause, _role_assignment_editors, task_can_act_clause
│   ├── process_engine.py              # activity_view_clause, require_activity_access, require_laboratory_run_access,
│   │                                  # validate_execution_scopes, instantiate_process; sai resolve_activity_access
│   ├── process_progress.py            # ProgressView lê identidade e escopo da matriz; saem os grupos fixos
│   ├── alert_service.py               # alert_task_opened: candidatos globais pelo edit da matriz
│   └── database/models.py             # ActivityInstance sem view_roles e edit_roles
├── routers/processes.py               # linha do tempo: atividades, laboratórios, dispensa e autores cegos
├── bootstrap_process_templates.py     # recusa atividade fora da matriz e bloco access; confere versões salvas
└── templates_data/0*.yaml             # sem bloco access

migrations/versions/<rev>_drop_activity_access_columns.py

scripts/mkdocs_hooks.py                # marcador <!-- MATRIZ -->

manual/
├── referencia/matriz-de-acesso.md     # novo, gerado da matriz
├── referencia/perfis-permissoes-cargos.md
├── referencia/templates.md
├── referencia/templates-yaml.md
├── explicacao/autorizacao.md
└── explicacao/escopo.md

tests/
├── unit/test_access_matrix.py
├── api/routers/test_access_matrix_characterization.py
├── api/routers/data/access_matrix_characterization.json   # referência da caracterização
├── api/routers/test_access_matrix_cells.py
├── integration/database/test_access_matrix_sql.py
├── integration/migrations/test_drop_activity_access_columns_migration.py
├── integration/bootstrap/                         # testes de carga atualizados
├── integration/journeys/etapa_2_planejamento_preparacao/test_access_matrix_same_view_journey.py
├── integration/journeys/etapa_2_planejamento_preparacao/test_access_matrix_change_journey.py
├── integration/journeys/etapa_1_submissao_triagem/test_access_matrix_deny_by_default_journey.py
└── conftest.py                                    # fixture use_access_matrix
```

**Structure Decision**: o módulo novo fica em `pivma.core`, ao lado de `authorization.py`, e não importa `process_engine`, para não criar ciclo. Os testes que hoje mudam `edit_roles` no banco (`test_tasks_laboratory.py`, `test_alerts_task_opened.py`, `test_group_manager_governance.py`, `test_samples_access.py`, `tests/factories/laboratory_run_factory.py`, `tests/factories/task_listing_factory.py`) passam a usar `use_access_matrix`. `test_activity_access_columns.py` sai com as colunas. Os testes de migrações antigas que leem as colunas continuam válidos nas revisões deles.

## Ordem de implementação

1. Caracterização verde no código atual ([R8](research.md#r8-testes-caracterização-células-e-equivalência)).
2. Matriz, módulo e testes unitários, sem trocar nenhuma rota.
3. Troca da fonte, função por função, com a caracterização verde a cada passo.
4. Remoção das colunas, de `resolve_activity_access` e do bloco `access`.
5. Validação dos templates e das versões salvas.
6. Testes por célula, equivalência e jornadas.
7. Manual e registro de decisões.

## Complexity Tracking

| Exceção | Motivo | Alternativa recusada |
|---|---|---|
| US4 sem jornada pela API (princípio V) | A US4 gera uma página do manual; nenhuma rota participa | Criar uma rota só para o teste, fora do escopo e sem uso no produto |
