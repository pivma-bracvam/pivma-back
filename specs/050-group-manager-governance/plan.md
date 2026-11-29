# Implementation Plan: Governança da Fase 2 com o Grupo Gestor

**Branch**: `feat/050-group-manager-governance` | **Date**: 2026-11-29 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/050-group-manager-governance/spec.md`

## Summary

Os cinco templates ganham uma versão nova: as oito atribuições de cargo dependem só da triagem; as seis atribuições depois do Grupo Gestor e a homologação concedem edição a `bracvam` e `group_manager`; a definição de amostras concede edição a `bracvam` e `sample_selection_group`. A autorização de designar, convidar, revogar e concluir um cargo passa a aceitar, além de `process.participants.manage`, quem tem no processo um cargo listado em `edit_roles` da atividade de atribuição daquele cargo. Quem edita alguma atribuição vê todos os participantes e todos os eventos de designação e convite. A homologação e as amostras já conferem `edit_roles` e não mudam de código. A constituição passa para 1.1.0. Nenhuma tabela, coluna, rota ou migração nova ([research](research.md)).

## Technical Context

**Language/Version**: Python 3.14

**Primary Dependencies**: FastAPI, SQLAlchemy assíncrono, Pydantic

**Storage**: PostgreSQL. Lê `activity_instances.edit_roles` e `process_template_versions.definition_payload`, sem coluna nova

**Testing**: Pytest com testes de API (`tests/api/routers/`), bootstrap (`tests/integration/bootstrap/`) e jornadas (`tests/integration/journeys/`)

**Target Platform**: serviço web em Linux (Docker)

**Project Type**: web-service (backend)

**Performance Goals**: sem meta nova. Para quem não tem `process.participants.manage`, a checagem faz duas consultas a mais: a versão do template do processo e as atribuições de cargo do processo

**Constraints**: processos já criados ficam como estão (FR-007); contratos de resposta não mudam de forma

**Scale/Scope**: 5 templates, 1 módulo de autorização, constituição, manual e registro de decisões

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Princípio | Antes | Depois do desenho |
|---|---|---|
| I. Requisitos e evidência | PASS: pedido do usuário em 2026-11-29, com as escolhas em Clarifications; a decisão de 2026-11-18 que esta spec substitui em parte está citada | PASS: cada escolha de [research](research.md) aponta o FR que atende |
| II. Rastreabilidade e auditoria | PASS: sem modelo novo; designação e homologação continuam gravando os eventos atuais com o autor | PASS: nenhum evento novo; o Grupo Gestor aparece como autor nos eventos que já existem |
| III. Segurança, autorização e sigilo | **Exceção justificada**: a 1.0.0 restringe nome químico, CAS e SDS ao Grupo de Seleção de Amostras, e FR-006 dá esse acesso ao BraCVAM. O usuário aprovou a emenda para 1.1.0 em 2026-11-29 (FR-008) | PASS com a 1.1.0: a checagem lê `edit_roles` e as designações do banco a cada requisição; o Admin continua sem acesso às amostras; conflito de interesse bloqueia o Grupo Gestor ([R3](research.md#r3-conflito-de-interesse)) |
| IV. IA como apoio, decisão humana | PASS: não toca IA | PASS: não toca IA |
| V. Testes orientados a jornadas | PASS: uma jornada por história | PASS: [quickstart](quickstart.md) lista as jornadas e os testes focados de autorização, versão antiga e conflito |
| VI. Simples e cirúrgico | PASS: sem rota, tabela, coluna, permissão ou migração nova | PASS: uma função auxiliar em `authorization.py`; homologação e amostras mudam só no YAML ([R1](research.md#r1-quem-gere-cada-cargo), [R4](research.md#r4-homologação-e-amostras)) |
| VII. Documentação do estado atual | PASS: FR-009 pede o manual | PASS: páginas listadas abaixo |

## Project Structure

### Documentation (this feature)

```text
specs/050-group-manager-governance/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── fluxo-atividades.html      # diagrama enviado à equipe
├── contracts/
│   └── authorization.md
├── checklists/
│   └── requirements.md
└── tasks.md
```

### Source Code (repository root)

```text
src/pivma/
├── core/authorization.py                 # can_manage_participants, can_manage_role_assignment
└── templates_data/0[1-5]_*.yaml          # dependências, concessões e versão

tests/
├── api/routers/test_group_manager_governance.py   # novo: autorização do Grupo Gestor
├── api/routers/test_samples_access.py             # BraCVAM nas amostras
├── api/routers/test_participant_router.py         # ajustes de regressão
├── api/routers/test_structure_approval_security.py
├── integration/bootstrap/test_template_phase_2.py
└── integration/journeys/etapa_2_planejamento_preparacao/test_group_manager_governance_journey.py

.specify/memory/constitution.md
docs/observacoes-e-pendencias.md
manual/  (perfis-permissoes-cargos, modelo-de-processo, templates, designar-participantes, definir-amostras-cegas, amostras-cegas, escopo)
```

**Structure Decision**: projeto único. A mudança fica nos templates e em `core/authorization.py`; as rotas não mudam.

## Complexity Tracking

| Violação | Por que é necessária | Alternativa mais simples rejeitada porque |
|---|---|---|
| Emenda do princípio III (sigilo das substâncias) | O usuário pediu que o BraCVAM prepare as amostras com o Grupo de Seleção | Manter só o Grupo de Seleção contraria o pedido; o usuário escolheu emendar em 2026-11-29 |
