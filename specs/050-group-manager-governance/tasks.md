# Tasks: Governança da Fase 2 com o Grupo Gestor

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [contracts/authorization.md](contracts/authorization.md)

**Tests**: obrigatórios (AGENTS.md, princípio V). Cada história tem uma jornada antes das tarefas de implementação.

## Phase 1: Setup

- [X] T001 Copiar o diagrama enviado à equipe para `specs/050-group-manager-governance/fluxo-atividades.html`

## Phase 2: Foundational

- [X] T002 Subir `version` dos cinco templates em `src/pivma/templates_data/0[1-5]_*.yaml` (R6) e ajustar `NEW_VERSIONS` em `tests/integration/bootstrap/test_template_phase_2.py`

## Phase 3: User Story 1 - O BraCVAM monta a equipe em paralelo (P1)

**Goal**: as oito designações abrem com a triagem aprovada.

### Tests

- [X] T003 [US1] Jornada: triagem aprovada abre as oito designações e o BraCVAM designa o Estatístico antes do Grupo Gestor, em `tests/integration/journeys/etapa_2_planejamento_preparacao/test_group_manager_governance_journey.py`
- [X] T004 [P] [US1] Os cinco templates declaram as oito atribuições dependendo só de `triage_evaluation`, em `tests/integration/bootstrap/test_template_phase_2.py`
- [X] T005 [P] [US1] Designar o Grupo Gestor não abre nenhuma atribuição nova (todas já estão abertas), em `tests/api/routers/test_participant_router.py` (substitui o teste que esperava o destravamento)

### Implementation

- [X] T006 [US1] Trocar a dependência das seis atribuições para `triage_evaluation` nos cinco templates (FR-001)

## Phase 4: User Story 2 - O Grupo Gestor compõe a equipe e homologa (P1)

**Goal**: o Grupo Gestor designa os seis cargos, vê os participantes e decide a homologação.

### Tests

- [X] T007 [US2] Jornada: o Grupo Gestor designa os seis cargos, vê todos os participantes e aprova a homologação; o recebimento abre, em `tests/integration/journeys/etapa_2_planejamento_preparacao/test_group_manager_governance_journey.py`
- [X] T008 [P] [US2] Grupo Gestor designa cada um dos seis cargos (`201`), em `tests/api/routers/test_group_manager_governance.py`
- [X] T009 [P] [US2] Grupo Gestor recebe `403` ao designar Patrocinador, Grupo Gestor ou `study_manager`, em `tests/api/routers/test_group_manager_governance.py`
- [X] T010 [P] [US2] Grupo Gestor revoga designação de um dos seis cargos (`204`) e recebe `403` ao revogar o Patrocinador, em `tests/api/routers/test_group_manager_governance.py`
- [X] T011 [P] [US2] Grupo Gestor convida para um dos seis cargos (`201`), recebe `403` ao convidar o Patrocinador e lista só os convites dos seis cargos, em `tests/api/routers/test_group_manager_governance.py`
- [X] T012 [P] [US2] Grupo Gestor lista todos os participantes e o histórico completo, em `tests/api/routers/test_group_manager_governance.py`
- [X] T013 [P] [US2] Grupo Gestor recebe na linha do tempo os eventos de designação de terceiros, em `tests/api/routers/test_group_manager_governance.py`
- [X] T014 [P] [US2] Grupo Gestor com conflito de interesse vigente recebe `403` ao designar, em `tests/api/routers/test_group_manager_governance.py`
- [X] T015 [P] [US2] Grupo Gestor aprova e reprova a homologação, em `tests/api/routers/test_group_manager_governance.py` (substitui `test_group_manager_gets_not_found` de `test_structure_approval_security.py`)
- [X] T016 [P] [US2] Grupo Gestor conclui um cargo reaberto, em `tests/api/routers/test_participant_router.py` (substitui `test_completion_by_group_manager_is_refused`)
- [X] T017 [P] [US2] Processo com as concessões da versão anterior: Grupo Gestor recebe `403` ao designar e não vê todos os participantes, em `tests/api/routers/test_group_manager_governance.py`
- [X] T018 [P] [US2] Conferir os testes que esperam `403` do Grupo Gestor (`test_group_manager_cannot_designate_in_own_process`, `test_group_manager_cannot_revoke_in_own_process`) em `tests/api/routers/test_participant_router.py`: continuam válidos sem mudança, porque usam `study_manager`, cargo sem atividade de atribuição

### Implementation

- [X] T019 [US2] Conceder edição a `group_manager` nas seis atribuições e em `structure_approval` nos cinco templates (FR-002, FR-005)
- [X] T020 [US2] Em `src/pivma/core/authorization.py`, `can_manage_role_assignment` aceita cargo em `edit_roles` da atribuição do cargo, sem conflito vigente (FR-003, R1, R3)
- [X] T021 [US2] Em `src/pivma/core/authorization.py`, `can_manage_participants` aceita cargo em `edit_roles` de alguma atribuição do processo (FR-004, R2)

## Phase 5: User Story 3 - O BraCVAM prepara as amostras (P2)

**Goal**: BraCVAM edita a definição de amostras com o Grupo de Seleção.

### Tests

- [X] T022 [US3] Jornada: o BraCVAM cadastra a substância com SDS, baixa a SDS e conclui a definição, em `tests/integration/journeys/etapa_2_planejamento_preparacao/test_group_manager_governance_journey.py`
- [X] T023 [P] [US3] BraCVAM acessa todas as rotas de amostras (substitui `test_bracvam_gets_403_on_every_sample_route`) e baixa a SDS, em `tests/api/routers/test_samples_access.py`
- [X] T024 [P] [US3] Admin continua com `403` e Grupo Gestor com `404` nas rotas de amostras (testes existentes), em `tests/api/routers/test_samples_access.py`
- [X] T025 [P] [US3] Processo com as concessões da versão anterior: BraCVAM recebe `403` nas amostras, em `tests/api/routers/test_samples_access.py`

### Implementation

- [X] T026 [US3] Conceder edição a `bracvam` em `sample_definition` nos cinco templates (FR-006)

## Phase 6: Polish

- [X] T027 Emendar `.specify/memory/constitution.md` para 1.1.0 (FR-008)
- [X] T028 Registrar a decisão e a decisão da #34 em `docs/observacoes-e-pendencias.md` (FR-009)
- [X] T029 Atualizar o manual: `referencia/perfis-permissoes-cargos.md`, `explicacao/modelo-de-processo.md`, `referencia/templates.md`, `guias/designar-participantes.md`, `guias/definir-amostras-cegas.md`, `explicacao/amostras-cegas.md`, `explicacao/escopo.md` e os tutoriais afetados (FR-009)
- [X] T030 Atualizar comentários e docstrings que citam o BraCVAM como único designador (`authorization.py`, cabeçalhos dos templates, `templates_data/README.md`)
- [X] T031 Rodar `poe test`, `poe lint` e `poe docs-build`. Seis testes antigos mudaram por consequência direta: versão dos templates (`test_process_references.py`, `test_activity_type_extension.py`), oito aberturas na triagem (`test_timeline_router.py`) e o Grupo Gestor vendo e decidindo a homologação (`test_structure_approval_rejection.py`, `test_structure_approval_journey.py`)
- [X] T032 Atualizar o diagrama (cartões implementados deixam de ser "ajuste") e republicar o artefato

## Dependencies

- T002 antes das fases 3 a 5. US1, US2 e US3 mexem nos mesmos YAML: implementar em sequência.
- Testes de cada história antes da implementação dela.
