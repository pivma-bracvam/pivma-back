# Tasks: Referências nas respostas da API (fase 1)

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/response-refs.md](contracts/response-refs.md), [quickstart.md](quickstart.md)

**Tests**: obrigatórios (AGENTS.md, princípio V). Cada história tem uma tarefa de jornada. A da US5 segue a exceção registrada no Constitution Check. Na matriz de risco da `testing-methodology`, os riscos críticos são o cegamento da linha do tempo (US1) e a compatibilidade dos campos antigos (todas as histórias). Em cada história, as tarefas de teste vêm antes das de implementação.

**Ordem das histórias**: US1, US2, US3, US4 e US5. A US5 vem por último porque o teste de convenção só passa depois que todos os campos obsoletos estão marcados.

## Phase 1: Foundational

- [X] T001 Em `src/pivma/core/references.py`, criar `audit_user_refs(refs, **ids)`, que devolve `{'<nome>_user': UserRef | None}` a partir de um mapa de `user_refs` ([data-model](data-model.md#helper))
- [X] T002 Teste unitário de `audit_user_refs`: id presente vira a referência, id nulo vira `None`, id ausente do mapa vira `None`, em `tests/unit/test_references.py`

**Checkpoint**: `poetry run pytest tests/unit/test_references.py` verde.

## Phase 2: User Story 1 - Autor na linha do tempo (P1)

**Goal**: cada evento da linha do tempo traz `user` com o nome de quem o registrou, sob a mesma regra de cegamento de `user_id`.

### Tests

- [X] T003 [US1] Jornada: num ambiente novo, o proponente envia a submissão, o BraCVAM decide a triagem e lê a linha do tempo, onde vê o nome do proponente no evento de envio e o próprio nome no evento da decisão; sai, e o proponente entra e lê a linha do tempo, onde `user` e `user_id` do evento da decisão vêm nulos, em `tests/integration/journeys/etapa_1_submissao_triagem/test_timeline_author_names.py`
- [X] T004 [US1] Com autor visível, `user` traz `id`, `username` e `full_name`, sem `email`, e `user_id == user['id']`, em `tests/api/routers/test_timeline_router.py`
- [X] T005 [US1] Cegamento: para o avaliador ad hoc, o revisor por pares e o leitor sem cargo, todo evento com `user_id` nulo tem `user` nulo, e todo `user` não nulo tem `id == user_id`, em `tests/api/routers/test_timeline_blind_review.py`
- [X] T006 [US1] OpenAPI: `TimelineEvent.user_id` aparece com `deprecated: true`, em `tests/api/routers/test_timeline_router.py`

### Implementation

- [X] T007 [US1] Em `src/pivma/schemas.py`, `TimelineEvent.user: UserRef | None` e `user_id` com `deprecated` ([R1](research.md#r1-marcar-campos-obsoletos))
- [X] T008 [US1] Em `src/pivma/routers/processes.py` (`get_process_timeline`), calcular `author_id` uma vez com a regra atual e usá-lo para `user_id` e `user`, com `user_refs` dos autores visíveis da página ([R5](research.md#r5-autor-na-linha-do-tempo))

**Checkpoint**: testes da US1 e os testes atuais de linha do tempo verdes.

## Phase 3: User Story 2 - Detalhe da tarefa com processo e etapa (P1)

### Tests

- [X] T009 [US2] Jornada pela API: o usuário lista as tarefas, abre uma delas e encontra no detalhe o mesmo `process` e `phase` do item da lista, com `process_id == process['id']`, em `tests/api/routers/test_tasks_router.py`
- [X] T010 [US2] OpenAPI: `TaskDetail.process_id` aparece com `deprecated: true`, em `tests/api/routers/test_tasks_openapi.py`

### Implementation

- [X] T011 [US2] Em `src/pivma/schemas.py`, `TaskDetail.process: ProcessRef`, `phase: PhaseRef` e `process_id` com `deprecated`
- [X] T012 [US2] Em `src/pivma/routers/tasks.py` (`get_task_detail`), carregar o processo e a etapa da atividade na mesma consulta e preencher `process` e `phase`

## Phase 4: User Story 3 - Auditoria com nome no detalhe, listagem enxuta (P2)

### Tests

- [X] T013 [US3] Jornada pela API: a administração cria um laboratório, abre o detalhe e encontra `created_by_user` com o próprio nome e `created_by == created_by_user['id']`; lista os laboratórios e o item não traz `created_by_user`; lê a trilha institucional e encontra `actor` com o próprio nome, em `tests/api/routers/test_catalog_references.py`
- [X] T014 [US3] Instituição: GET, POST e PATCH trazem `created_by_user`, `updated_by_user` e `deleted_by_user`; a listagem não traz `*_by_user`, em `tests/api/routers/test_catalog_references.py`
- [X] T015 [US3] Vínculo: POST traz os `*_by_user`; as listagens de vínculos não os trazem, em `tests/api/routers/test_catalog_references.py`
- [X] T016 [US3] Laboratório excluído: o detalhe traz `deleted_by_user` com quem excluiu, em `tests/api/routers/test_catalog_references.py`
- [X] T017 [US3] Perfil: POST e PATCH trazem os `*_by_user`; `GET /rbac/profiles` não os traz, em `tests/api/routers/test_rbac_router.py`
- [X] T018 [US3] Atribuição de perfil: POST traz `user`, `profile`, `created_by_user` e `deleted_by_user`, com os campos antigos iguais aos ids das referências, em `tests/api/routers/test_rbac_router.py`
- [X] T019 [US3] Trilha do RBAC: cada item traz `actor` com `id == actor_user_id`, em `tests/api/routers/test_rbac_router.py`
- [X] T020 [US3] Template de coleta: GET, POST e PATCH trazem `created_by_user` e `updated_by_user`; a listagem não os traz, em `tests/api/routers/test_collection_templates_router.py`
- [X] T021 [US3] Designação: a listagem, o POST e o histórico trazem `assigned_by_user` com `id == assigned_by`, sem `email`, em `tests/api/routers/test_participant_references.py`
- [X] T022 [US3] Convite: a listagem e o POST trazem `created_by_user`; depois da revogação, `revoked_by_user`; depois do aceite, `accepted_by_user` em `invite`; nulos quando o `*_by` é nulo, em `tests/api/routers/test_participant_references.py`
- [X] T023 [US3] Consultas: as listagens de convites e de designações continuam com o mesmo número de consultas com 1 e com 10 itens, em `tests/api/routers/test_participant_references.py`

### Implementation

- [X] T024 [US3] Em `src/pivma/schemas.py`, marcar `*_by` como `deprecated` em `InstitutionPublic`, `LaboratoryPublic`, `ProfilePublic`, `AffiliationPublic` e `CollectionTemplateSummary`; criar `InstitutionDetail`, `LaboratoryDetail`, `ProfileDetail` e `AffiliationDetail`; acrescentar os `*_by_user` a `CollectionTemplatePublic` ([R3](research.md#r3-resumo-e-detalhe-nos-catálogos))
- [X] T025 [US3] Em `src/pivma/schemas.py`, `ProfileAssignmentPublic` (`user`, `profile`, `*_by_user`), `RbacChangePublic` e `InstitutionalChangePublic` (`actor`), `ParticipantAssignmentPublic` (`assigned_by_user`), `InvitePublic` (`*_by_user`), com os campos substituídos marcados como `deprecated`
- [X] T026 [US3] Em `src/pivma/routers/institutional.py`, `institution_detail`, `laboratory_detail` e `affiliation_detail` sobre os builders atuais; trocar o `response_model` de GET por id, POST e PATCH; `actor` na trilha com `user_refs` da página
- [X] T027 [US3] Em `src/pivma/routers/rbac.py`, `profile_detail` para POST e PATCH; referências na atribuição de perfil; `actor` na trilha com `user_refs` da página
- [X] T028 [US3] Em `src/pivma/routers/collection_templates.py`, `*_by_user` em `_template_public`
- [X] T029 [US3] Em `src/pivma/routers/process_participants.py` (`_build_participant_publics`), `assigned_by_user` com os ids de `assigned_by` no mesmo `user_refs` da página
- [X] T030 [US3] Em `src/pivma/core/invite_service.py`, `_invite_fields` com os `*_by_user`; `invite_public_kwargs` e `invite_publics` carregam as pessoas em lote

## Phase 5: User Story 4 - Laboratório do código cego como referência (P2)

### Tests

- [X] T031 [US4] Jornada pela API: o Grupo de Seleção cadastra uma substância, gera os códigos e lê as substâncias; cada código traz `laboratory` com `institution`, `laboratory_id == laboratory['id']` e `laboratory_name == laboratory['name']`, em `tests/api/routers/test_samples_router.py`

### Implementation

- [X] T032 [US4] Em `src/pivma/schemas.py`, `SampleBlindCode.laboratory: LaboratoryRef` e `laboratory_id` e `laboratory_name` com `deprecated`
- [X] T033 [US4] Em `src/pivma/core/sample_service.py` (`_serialize`), trocar a consulta de nomes por `laboratory_refs` e preencher os três campos a partir da referência

## Phase 6: User Story 5 - Regras e transição documentadas (P3)

### Tests

- [X] T034 [US5] Jornada de quem mantém a API: o teste de convenção percorre o OpenAPI e falha quando um schema de resposta traz UUID fora de `ALLOWED` sem `deprecated`, quando um item de listagem traz `*_by` sem `deprecated` e quando uma entrada de `ALLOWED` não existe mais. Um caso com um schema de exemplo prova cada falha, em `tests/api/routers/test_response_conventions_openapi.py` ([R7](research.md#r7-teste-de-convenção))
- [X] T035 [US5] Os 28 campos obsoletos do contrato aparecem com `deprecated: true` e com `Spec 054` na descrição, em `tests/api/routers/test_response_conventions_openapi.py`

### Implementation

- [X] T036 [US5] Preencher `ALLOWED` com as exceções do manual, cada uma com o motivo
- [X] T037 [US5] Em `manual/referencia/listagens-e-referencias.md`, reescrever "Referências resumidas" e criar "Formato das respostas" e "Campos obsoletos" (com `stop-slop`); ajustar as páginas que citam os campos afetados; `poe docs-build`
- [X] T038 [US5] Escrever `specs/053-response-refs/comunicado-frontend.md` (com `stop-slop`) e conferir a lista de usos com `grep` no `pivma-front`

## Phase 7: Polish

- [X] T039 `poe lint`, `poe test` e `poe docs-build` verdes
- [ ] T040 Conferir no `/docs` que os campos obsoletos aparecem riscados
- [X] T041 Atualizar `manual/explicacao/escopo.md`, se a página listar o formato das respostas (não lista: nenhuma mudança)
