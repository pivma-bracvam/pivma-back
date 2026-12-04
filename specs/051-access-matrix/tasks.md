# Tasks: Matriz de acesso central

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/access-matrix.md](contracts/access-matrix.md), [quickstart.md](quickstart.md)

**Tests**: obrigatórios (AGENTS.md, princípio V). Cada história tem uma tarefa de jornada; a da US4 segue a exceção registrada no Constitution Check do plano. Autorização, cegamento e isolamento por laboratório são risco crítico na matriz de risco da `testing-methodology`: cada perfil negado e cada erro têm teste próprio. Em cada história, as tarefas de teste vêm antes das de implementação.

**Ordem das histórias**: US2, US1, US3 e US4. As três primeiras são P1. A US2 vem primeiro porque troca a fonte da concessão, e a US1 e a US3 dependem dessa troca.

**Processo de teste**: processo do template 1 na Fase 3, com dois laboratórios (A e B) e todos os cargos designados, montado por `structure_process` em `tests/factories/structure_approval_factory.py`. Nas tarefas abaixo, "processo de teste" quer dizer este.

## Phase 1: Setup

**Purpose**: fixar o comportamento atual antes de qualquer troca ([R8](research.md#r8-testes-caracterização-células-e-equivalência)).

- [X] T001 Criar o fixture do processo de teste em `tests/api/routers/test_access_matrix_characterization.py`. `structure_process(lab_count=2)` designa Grupo Gestor, Patrocinador, Seleção de Amostras, Estatístico, Colaborador, avaliador ad hoc, laboratório líder e laboratório participante em A (a mesma pessoa, como na fábrica) e laboratório participante em B. O fixture conclui a homologação pela rota (`decide` como BraCVAM) para abrir o recebimento em A e B, e designa direto no banco, com comentário, `study_manager`, `peer_reviewer` e `regulatory_observer`, que não têm atividade de atribuição em nenhum template. O proponente é quem criou o processo; `admin` e `bracvam` vêm do perfil. A normalização troca ids por rótulos (`lab_a`, `sponsor`, `run_sample_receipt_lab_b`) e remove datas
- [X] T002 Caracterização de `GET /processes/{id}/progress`: para cada cargo do T001, guardar a resposta inteira normalizada em `tests/api/routers/data/access_matrix_characterization.json`, em `tests/api/routers/test_access_matrix_characterization.py`
- [X] T003 Caracterização de `GET /tasks?process_id=`: para cada cargo, guardar a resposta inteira normalizada (chaves, laboratório de cada execução, `can_act`, `actionable`) em `tests/api/routers/data/access_matrix_characterization.json`, em `tests/api/routers/test_access_matrix_characterization.py`
- [X] T004 Caracterização de `GET /processes/{id}/timeline`: para cada cargo, guardar a resposta inteira normalizada (tipos de evento, ordem e `user_id` nulo dos autores ocultos) em `tests/api/routers/data/access_matrix_characterization.json`, em `tests/api/routers/test_access_matrix_characterization.py`
- [X] T005 Caracterização de `GET /processes/{id}/participants`: para cada cargo, guardar a resposta inteira normalizada ou o status `403` em `tests/api/routers/data/access_matrix_characterization.json`, em `tests/api/routers/test_access_matrix_characterization.py`
- [X] T006 Rodar `poetry run pytest tests/api/routers/test_access_matrix_characterization.py` no código atual: a primeira execução grava `tests/api/routers/data/access_matrix_characterization.json`, e a segunda confirma verde. Conferir as tabelas de [data-model.md](data-model.md) contra a referência; corrigir a tabela onde divergir, nunca o teste nem a referência

**Checkpoint**: caracterização verde no código sem a feature. O arquivo de teste e a referência não mudam até o fim.

## Phase 2: Foundational

**Purpose**: matriz e módulo prontos, sem nenhuma rota trocada.

### Tests

- [X] T007 A matriz do repositório carrega sem erro e o fecho vale em todas as atividades: "`edit ⊆ view ⊆ track`", em `tests/unit/test_access_matrix.py`
- [X] T008 Carga recusa cargo fora de `ACTIVITY_CARGOS` com a mensagem `Matriz: cargo 'x' inválido em '<atividade>.<nível>'.`, em `tests/unit/test_access_matrix.py`
- [X] T009 Carga recusa atividade sem `edit` com `Matriz: atividade '<atividade>' não concede edição a nenhum cargo.`, em `tests/unit/test_access_matrix.py`
- [X] T010 Carga recusa cargo em `all_laboratories` sem a concessão do nível, em `tests/unit/test_access_matrix.py`
- [X] T011 Carga recusa cargo do vocabulário sem linha em `roles` com `Matriz: cargo '<cargo>' sem identidade.`, em `tests/unit/test_access_matrix.py`
- [X] T012 Carga recusa chave desconhecida com `Matriz: chave '<chave>' desconhecida.`, em `tests/unit/test_access_matrix.py`
- [X] T013 Regra em Python: concede por cargo, nega cargo ausente, nega atividade ausente, faz a união de dois cargos, em `tests/unit/test_access_matrix.py`
- [X] T014 Regra em Python com laboratório: cargo em `all_laboratories` alcança A e B; cargo fora dela alcança só o próprio laboratório; execução única não tem escopo, em `tests/unit/test_access_matrix.py`
- [X] T015 Identidade: `identifies: all` vê todos; lista vê só os cargos listados e o próprio; `laboratory_isolated_roles` esconde ocupante de outro laboratório; `blind_roles` esconde outro avaliador e mostra a si mesmo, em `tests/unit/test_access_matrix.py`

### Implementation

- [X] T016 Criar `src/pivma/access_matrix.yaml` com `version: 1` e os valores de [data-model.md](data-model.md) (concessões das 16 atividades, `all_laboratories` de `sample_receipt`, identidade dos 14 cargos, `laboratory_isolated_roles` e `blind_roles`), no formato de [contracts/access-matrix.md](contracts/access-matrix.md)
- [X] T017 Criar `src/pivma/core/access_matrix.py`: carga única do YAML, validações do contrato, fecho dos níveis e estruturas imutáveis. O módulo não importa `process_engine` (R1, R2)
- [X] T018 Em `src/pivma/core/access_matrix.py`, a regra em Python: dados os cargos do usuário, a chave da atividade, o nível e o laboratório da execução com os laboratórios do usuário, responde se libera (R3, R5)
- [X] T019 Em `src/pivma/core/access_matrix.py`, a cláusula SQL por nível sobre `ActivityInstance.key` e `ActivityRun.laboratory_id`, com a designação efetiva por cargo (`process_cargos_scope`) e os cargos globais como lista fixa de chaves (R5, R12)
- [X] T020 Em `src/pivma/core/access_matrix.py`, as funções de identidade: cargo visível e pessoa visível, com isolamento por laboratório e cegamento (R4)
- [X] T021 Criar a fixture `use_access_matrix` em `tests/conftest.py`: troca a matriz carregada durante o teste e restaura a original no fim (R9)

**Checkpoint**: `poetry run pytest tests/unit/test_access_matrix.py` verde; caracterização ainda verde.

## Phase 3: User Story 2 - Cada cargo continua vendo o que vê hoje (P1)

**Goal**: as quatro rotas, as rotas de atividade e os alerts leem a matriz, com as mesmas respostas de antes.

**Independent Test**: a jornada da US2 e a caracterização do Setup continuam verdes sem edição, e cada célula da matriz tem um caso que passa.

### Tests

- [X] T022 [US2] Jornada: num ambiente novo (`bootstrap_fresh_deploy`), o processo chega à Fase 3 com os laboratórios A e B e o recebimento aberto; o Patrocinador entra e vê no andamento as execuções de A e B e o `/tasks` vazio; sai, e o laboratório A entra e vê só a própria execução e as pessoas do próprio laboratório; sai, e o avaliador ad hoc entra e não vê o proponente no andamento nem como autor na linha do tempo; sai, e o proponente entra, abre a triagem e recebe `403` ao tentar decidi-la. A jornada passa no código atual e continua passando depois da troca, em `tests/integration/journeys/etapa_2_planejamento_preparacao/test_access_matrix_same_view_journey.py`
- [X] T023 [US2] Testes por célula, acompanhar: para cada cargo e atividade, o cargo vê a atividade em `GET /processes/{id}/progress` se e só se a matriz lhe dá `track`, em `tests/api/routers/test_access_matrix_cells.py`
- [X] T024 [US2] Testes por célula, ver: para cada cargo e atividade, a tarefa aparece em `GET /tasks` e a rota de leitura da atividade responde `200` se e só se a matriz lhe dá `view`; sem `view`, a rota responde `404`, em `tests/api/routers/test_access_matrix_cells.py`
- [X] T025 [US2] Testes por célula, editar: para cada cargo e atividade, `can_act` é verdadeiro se e só se a matriz lhe dá `edit`; com `view` e sem `edit`, a ação responde `403`, em `tests/api/routers/test_access_matrix_cells.py`
- [X] T026 [P] [US2] Equivalência: para cada cargo, atividade, nível e laboratório (A, B, nenhum) do processo de teste, a regra em Python e a cláusula SQL dão a mesma resposta, em `tests/integration/database/test_access_matrix_sql.py`
- [X] T027 [US2] Patrocinador vê as execuções de A e B no andamento e recebe `/tasks` vazio, em `tests/api/routers/test_access_matrix_cells.py`
- [X] T028 [US2] Laboratório A não vê a execução de B em `/tasks`, na linha do tempo nem no andamento, e recebe `404` na execução de B, em `tests/api/routers/test_access_matrix_cells.py`
- [X] T029 [US2] Avaliador ad hoc não recebe o proponente no andamento e recebe com `user_id` nulo os eventos do proponente na linha do tempo, em `tests/api/routers/test_access_matrix_cells.py`
- [X] T030 [US2] Administrador recebe `403` nas rotas de amostras apesar do `view` da matriz em `sample_definition`, em `tests/api/routers/test_access_matrix_cells.py`
- [X] T031 [US2] Conflito de interesse vigente bloqueia o `edit` da matriz com `403`, em `tests/api/routers/test_access_matrix_cells.py`
- [X] T032 [US2] Designação encerrada entre duas consultas: o Estatístico vê o Plano Estatístico em `/tasks`; com a designação encerrada, a consulta seguinte não traz a tarefa e a rota da atividade responde `404`, em `tests/api/routers/test_access_matrix_cells.py`
- [X] T033 [US2] Atividade por laboratório sem execução: com a homologação em andamento, quem acompanha `sample_receipt` vê a atividade e a situação no andamento, sem execução listada, em `tests/api/routers/test_access_matrix_cells.py`
- [X] T034 [US2] Pessoa com dois cargos: quem é Patrocinador e laboratório participante em A vê no andamento as execuções de A e B, e em `/tasks` só a de A, com `can_act` verdadeiro, em `tests/api/routers/test_access_matrix_cells.py`
- [X] T035 [P] [US2] Alert `task_opened` de `sample_receipt` vai só ao laboratório da execução, e o de `structure_approval` vai a BraCVAM e Grupo Gestor, em `tests/api/routers/test_alerts_task_opened.py`

### Implementation

- [X] T036 [US2] `require_activity_access` e `activity_view_clause` leem a matriz no nível pedido, em `src/pivma/core/process_engine.py` (FR-007, FR-011)
- [X] T037 [US2] `laboratory_run_visibility_clause` e `task_can_act_clause` usam a cláusula SQL da matriz, com `all_laboratories` de `view` e `edit`, em `src/pivma/core/authorization.py` (FR-008)
- [X] T038 [US2] `require_laboratory_run_access` lê a matriz para ver e editar a execução de outro laboratório, em `src/pivma/core/process_engine.py`
- [X] T039 [US2] `_role_assignment_editors` lê o `edit` da matriz para a chave de cada atribuição, sem consultar `activity_instances`, em `src/pivma/core/authorization.py` (FR-012)
- [X] T040 [US2] `alert_task_opened` busca os candidatos globais pelo `edit` da matriz, em `src/pivma/core/alert_service.py`
- [X] T041 [US2] `ProgressView` lê a identidade, as regras globais e `all_laboratories` de `track` da matriz; saem `FULL_VIEW_ROLES`, `COORDINATION_ROLES` e `BLIND_REVIEW_ROLES`, em `src/pivma/core/process_progress.py`
- [X] T042 [US2] Linha do tempo: `_events_of_visible_activities` e `_events_of_visible_laboratories` leem a matriz no nível `view`; `LABORATORY_WAIVED` segue `can_manage_participants`; `_blind_hidden_authors` usa a identidade da matriz, em `src/pivma/routers/processes.py` (R11)
- [X] T043 [US2] `validate_execution_scopes` confere na matriz que `participating_laboratory` edita a atividade `per_laboratory`, em `src/pivma/core/process_engine.py`
- [X] T044 [US2] Trocar, nos testes que alteram `edit_roles` no banco, a alteração pela fixture `use_access_matrix`: `tests/api/routers/test_tasks_laboratory.py`, `tests/api/routers/test_alerts_task_opened.py`, `tests/api/routers/test_group_manager_governance.py`, `tests/api/routers/test_samples_access.py`, `tests/factories/laboratory_run_factory.py`, `tests/factories/task_listing_factory.py`

**Checkpoint**: jornada da US2, caracterização, células e equivalência verdes; `poetry run pytest` verde.

## Phase 4: User Story 1 - A equipe muda uma regra num lugar só (P1)

**Goal**: uma mudança da matriz alcança os processos já criados, e nenhuma concessão fica copiada.

**Independent Test**: com a matriz trocada por `use_access_matrix`, o Patrocinador passa a ver o Plano Estatístico num processo já criado.

### Tests

- [X] T045 [US1] Jornada: o processo chega ao Plano Estatístico; o Patrocinador não vê a tarefa; a equipe concede `view` do Plano Estatístico ao Patrocinador na matriz; o Patrocinador vê a tarefa e os eventos; a equipe retira a concessão; a tarefa some, em `tests/integration/journeys/etapa_2_planejamento_preparacao/test_access_matrix_change_journey.py`
- [X] T046 [US1] Concessão de `view` nova aparece em `/tasks` e na linha do tempo do processo já criado, em `tests/api/routers/test_access_matrix_change.py`
- [X] T047 [US1] Concessão de `view` retirada some de `/tasks`, da linha do tempo e responde `404` na rota da atividade, em `tests/api/routers/test_access_matrix_change.py`
- [X] T048 [US1] Concessão de `edit` nova ao Grupo Gestor permite agir na atividade, em `tests/api/routers/test_access_matrix_change.py`
- [X] T049 [US1] Concessão de `edit` nova ao Grupo Gestor o inclui nos destinatários de `task_opened` quando a atividade abre, em `tests/api/routers/test_access_matrix_change.py`
- [X] T050 [US1] Retirar do Grupo Gestor o `edit` de `assign_statistician`: designar o Estatístico responde `403` e ele continua vendo todos os participantes, em `tests/api/routers/test_access_matrix_change.py`
- [X] T051 [US1] Retirar do Grupo Gestor o `edit` de todas as atribuições: `/participants` passa a mostrar só a própria designação, em `tests/api/routers/test_access_matrix_change.py`
- [X] T052 [US1] Mudar quem acompanha (`track`) não muda os destinatários de `task_opened`, em `tests/api/routers/test_access_matrix_change.py`
- [X] T053 [P] [US1] Migração: o upgrade remove `view_roles` e `edit_roles` de `activity_instances`; o downgrade as recria preenchidas com os valores da primeira versão por chave de atividade, em `tests/integration/migrations/test_drop_activity_access_columns_migration.py`
- [X] T054 [P] [US1] Processo criado depois da feature não guarda concessão: `ActivityInstance` não tem as colunas, e a criação funciona para os cinco templates, em `tests/integration/bootstrap/test_template_phase_2.py`

### Implementation

- [X] T055 [US1] Migração `migrations/versions/<rev>_drop_activity_access_columns.py`: upgrade remove as colunas; downgrade recria e preenche por `key` a partir de um dicionário fixo com os valores de [data-model.md](data-model.md) (R6)
- [X] T056 [US1] Remover `view_roles` e `edit_roles` de `ActivityInstance` em `src/pivma/core/database/models.py`
- [X] T057 [US1] Remover `resolve_activity_access` e a cópia em `instantiate_process`, em `src/pivma/core/process_engine.py` (FR-006)
- [X] T058 [US1] Remover o bloco `access` das atividades dos cinco templates, sem subir `version`, em `src/pivma/templates_data/0[1-5]_*.yaml`
- [X] T059 [US1] Apagar `tests/integration/database/test_activity_access_columns.py` e, em `tests/integration/bootstrap/test_template_phase_2.py`, trocar as asserções sobre `act.view_roles` e `act.edit_roles` pela leitura da matriz. Os testes de migração antigos (`test_decision_rejected_points_migration.py`, `test_per_laboratory_migration.py`, `test_process_lifecycle_migration.py`, `test_triage_proponent_view_migration.py`, em `tests/integration/migrations/`) leem as colunas nas revisões deles e não mudam

**Checkpoint**: jornada da US1 e testes focados verdes; caracterização ainda verde.

## Phase 5: User Story 3 - Negação por padrão (P1)

**Goal**: nada fora da matriz aparece, e um template fora da matriz não carrega.

**Independent Test**: carregar um template com atividade nova sem linha na matriz e ver a falha nomeando a atividade.

### Tests

- [X] T060 [US3] Jornada: num ambiente novo (`bootstrap_fresh_deploy`), a equipe tenta carregar um template com uma atividade sem linha na matriz; a carga falha; com a linha incluída por `use_access_matrix`, a carga passa e o proponente cria o processo, em `tests/integration/journeys/etapa_1_submissao_triagem/test_access_matrix_deny_by_default_journey.py`
- [X] T061 [US3] Carga do YAML recusa atividade fora da matriz com `Template '<template>': atividade '<atividade>' fora da matriz de acesso.`, em `tests/integration/bootstrap/test_access_matrix_bootstrap.py`
- [X] T062 [US3] Carga do YAML recusa bloco `access` com `Template '<template>': atividade '<atividade>' declara 'access'; as concessões ficam na matriz de acesso.`, em `tests/integration/bootstrap/test_access_matrix_bootstrap.py`
- [X] T063 [US3] `bootstrap_all_templates` falha quando uma versão salva tem atividade fora da matriz, com `Template '<template>' v<n>: atividade '<atividade>' fora da matriz de acesso.`, em `tests/integration/bootstrap/test_access_matrix_bootstrap.py`
- [X] T064 [US3] Versão salva excluída (`deleted_at`) com atividade fora da matriz não bloqueia a inicialização, em `tests/integration/bootstrap/test_access_matrix_bootstrap.py`
- [X] T065 [US3] Cargo só com `track` recebe `404` ao abrir a atividade e não a vê em `/tasks`, em `tests/api/routers/test_access_matrix_cells.py`
- [X] T066 [US3] Atividade de um processo sem linha na matriz não aparece em `/tasks`, no andamento nem na linha do tempo para nenhum cargo, inclusive Admin e BraCVAM, em `tests/api/routers/test_access_matrix_cells.py`
- [X] T067 [US3] Com `use_access_matrix` tirando o Colaborador do `track` do Plano Estatístico, o Colaborador não vê a atividade no andamento, no `/tasks` nem na linha do tempo, e a rota da atividade responde `404`, em `tests/api/routers/test_access_matrix_cells.py`

### Implementation

- [X] T068 [US3] Em `src/pivma/bootstrap_process_templates.py`, `sync_template_from_dict` recusa atividade fora da matriz e bloco `access`, no lugar de `_validate_activity_access` (FR-010)
- [X] T069 [US3] Em `src/pivma/bootstrap_process_templates.py`, `bootstrap_all_templates` confere as chaves de toda `ProcessTemplateVersion` não excluída depois de carregar os YAMLs (FR-010, R7)

**Checkpoint**: jornada da US3 e testes focados verdes.

## Phase 6: User Story 4 - A equipe e o BraCVAM leem a matriz no manual (P2)

**Goal**: a página do manual sai da matriz.

**Independent Test**: a jornada da US4 passa, e `poe docs-build` gera a página.

### Tests

- [X] T070 [US4] A função do hook gera uma tabela por fase com atividade, cargos de cada nível e escopo de laboratório, mais a tabela de identidade e a `version`, em `tests/unit/test_mkdocs_access_matrix.py`
- [X] T071 [US4] Jornada (exceção ao princípio V no plano): a equipe troca uma célula com `use_access_matrix`, gera a página pelo hook e lê a célula nova na tabela; volta a matriz e a página volta ao original, em `tests/unit/test_mkdocs_access_matrix.py`

### Implementation

- [X] T072 [US4] Trocar o marcador `<!-- MATRIZ -->` pelas tabelas em `scripts/mkdocs_hooks.py` (R10)
- [X] T073 [US4] Criar `manual/referencia/matriz-de-acesso.md` com o marcador e o texto sobre os níveis, o escopo de laboratório e a identidade, e incluí-la em `mkdocs.yml`

## Phase 7: Polish

- [X] T074 [P] Atualizar `manual/explicacao/autorizacao.md`, `manual/referencia/perfis-permissoes-cargos.md`, `manual/referencia/templates.md`, `manual/referencia/templates-yaml.md` e `manual/explicacao/escopo.md`: a matriz é a fonte das concessões, e o template não declara `access` (FR-016)
- [X] T075 [P] Atualizar docstrings e comentários que citam `view_roles`, `edit_roles` ou os grupos fixos, em `src/pivma/core/authorization.py`, `src/pivma/core/process_engine.py`, `src/pivma/core/process_progress.py`, `src/pivma/core/alert_service.py`, `src/pivma/routers/processes.py` e `src/pivma/templates_data/README.md`
- [X] T076 Conferir a seção "Matriz de acesso central (issue #87)" de `docs/observacoes-e-pendencias.md` contra o que foi implementado
- [X] T077 Rodar `poe test`, `poe lint` e `poe docs-build` na raiz do repositório e registrar o resultado numa seção "Resultado da validação" ao fim de `specs/051-access-matrix/quickstart.md`
- [X] T078 Rascunhar a descrição da PR com o resumo da decisão de 2026-12-02 (diferença entre cópia e leitura na consulta, por que a leitura pela versão do template não alcança processos em andamento, motivos e riscos tratados, e o limite de auditoria: o evento não grava a versão da matriz, e quem via o quê numa data passada sai do histórico do git), citando que a PR fecha #87 e #84, no corpo da PR aberta com `gh pr create --base develop` a partir de `feat/051-access-matrix`

## Notas da implementação

Desvios do plano, cada um com o motivo:

- T001: o processo de teste fica em `tests/factories/access_matrix_factory.py` (`matrix_process`), porque a caracterização, as células, a equivalência e o alert usam o mesmo processo.
- T019: a cláusula SQL (`matrix_grant_clause` e `matrix_laboratory_clause`) fica em `src/pivma/core/authorization.py`. Ela usa `process_cargos_scope` e `laboratory_member_clause`, e `authorization.py` lê a matriz: no módulo da matriz, as duas importações formariam um ciclo. `ACTIVITY_CARGOS` passou para `pivma.core.access_matrix`.
- T042: `_events_of_visible_activities` e `_events_of_visible_laboratories` viraram uma função só, `_events_of_visible_runs`, porque a matriz decide atividade e laboratório na mesma regra. A dispensa (`LABORATORY_WAIVED`) continua com `is_process_manager`, e não com `can_manage_participants` como pedia a tarefa: num template sem atividades de atribuição, o Grupo Gestor dispensaria um laboratório sem ver o próprio evento (`test_per_laboratory_journey.py`). Nos templates reais os dois grupos são os mesmos.
- T044: os templates de sondagem dos testes têm atividades que a matriz do repositório não tem (`receipt`, `upload` e outras). Uma fixture `autouse` em `tests/conftest.py` acrescenta essas linhas (`PROBE_ACTIVITIES`), com as regras de antes da matriz, e `use_access_matrix` parte da mesma base. `LAB_ACCESS_TEMPLATE` deu lugar a `selector_views_receipt`, aplicada por `use_access_matrix`.
- T059: também saiu `tests/unit/core/test_activity_access_definition.py`, que testava `resolve_activity_access`; os casos foram para `tests/unit/test_access_matrix.py`. Em `test_triage_proponent_view_migration.py`, saiu o teste que usava `activity_view_clause` sobre as colunas: a regra não lê mais as colunas.
- T050 e T051: em `test_group_manager_governance.py`, os testes da "versão anterior" passaram a trocar a matriz, e o que conferia `/participants` saiu, coberto por T051.
- T069: a conferência das versões salvas pula o filtro global de soft delete, para alcançar as versões de templates aposentados, que ainda servem a processos.

## Dependencies

- Setup (T001 a T006) antes de tudo. A caracterização precisa ficar verde no código atual.
- Foundational (T007 a T021) antes das histórias.
- US2 (T022 a T044) antes de US1 e US3: as duas dependem das funções lendo a matriz. Dentro da US2, T035 antes de T044, porque as duas mexem em `tests/api/routers/test_alerts_task_opened.py`.
- US1 e US3 mexem em arquivos diferentes, exceto `test_access_matrix_cells.py` (T065, T066, T067) e os templates (T058, T068). Fazer US1 antes de US3 evita conflito no YAML. Na US1, T054 antes de T059, porque as duas mexem em `tests/integration/bootstrap/test_template_phase_2.py`.
- US4 depende só do Foundational e pode correr em paralelo com US2, US1 e US3.
- Polish por último.

## Parallel Example

```text
# US2: a equivalência e o alert correm em paralelo com os testes por célula
T026 tests/integration/database/test_access_matrix_sql.py
T035 tests/api/routers/test_alerts_task_opened.py

# US1: a migração e o teste de criação correm em paralelo com os testes de mudança
T053 tests/integration/migrations/test_drop_activity_access_columns_migration.py
T054 tests/integration/bootstrap/test_template_phase_2.py

# US4 inteira em paralelo com US2, US1 e US3 (arquivos próprios)
T070 a T073

# Polish
T074 manual/
T075 docstrings em src/pivma/
```

## Implementation Strategy

1. **MVP**: Setup, Foundational e US2. Com isso, todas as rotas leem a matriz e respondem como hoje. Já dá para apresentar a matriz ao BraCVAM, mesmo com as colunas copiadas ainda no banco.
2. **US1**: tira a cópia. Uma mudança da matriz passa a valer para os processos em andamento.
3. **US3**: fecha a negação por padrão na carga e na inicialização.
4. **US4 e Polish**: página do manual, documentação e PR.

## Phase 8: Convergence

- [X] T079 Reescrever `manual/explicacao/isolamento-por-laboratorio.md` pela matriz: a execução de um laboratório é visível ao próprio laboratório e aos cargos em `all_laboratories` do nível; a tabela "Quem lê / age" sai de `all_laboratories.view` e `.edit` (o `group_manager` não lê `sample_receipt`, e "se o template der edição" deixa de existir) per FR-016 (partial)
- [X] T080 Atualizar o fluxograma e as notas de `manual/referencia/eventos.md`: "Usuário vê a atividade?" passa a ser o nível ver da matriz, e "de outro laboratório e não é gestor" passa a ser "de outro laboratório e sem ver em todos os laboratórios" per FR-016 (partial)
- [X] T081 Registrar em `docs/observacoes-e-pendencias.md`, seção "Matriz de acesso central (issue #87)", a decisão de manter `LABORATORY_WAIVED` com `is_process_manager`, divergente de research R11 e da linha do tempo em `contracts/access-matrix.md`, com o motivo (o Grupo Gestor dispensaria sem ver o próprio evento num template sem atribuições) per plan: research R11 (contradicts)
- [X] T082 Tipar `cargos` como `Collection[str]` em `matrix_grant_clause` e `matrix_laboratory_clause`, em `src/pivma/core/authorization.py`, porque as funções testam pertinência mais de uma vez per Constitution VI (partial)
- [X] T083 Evitar a segunda leitura de `user_cargos` em `require_laboratory_run_access`, em `src/pivma/core/process_engine.py`, sem mudar status nem mensagens; a caracterização e `test_access_matrix_cells.py` continuam verdes per plan: R12 desempenho (partial)
- [X] T084 Incluir um visualizador só `lead_laboratory` (sem designação de `participating_laboratory`) nos casos por célula de `tests/api/routers/test_access_matrix_cells.py`, para que a célula do cargo não dependa da união com o laboratório participante per SC-003 (partial)
- [X] T085 Corrigir a quebra de linha da docstring do módulo em `src/pivma/core/process_progress.py` ("A lista" / "(`GET /processes`)") per Constitution VII (partial)

## Phase 9: Revisão externa

- [X] T086 Recusar na carga da matriz edição em `sample_definition` e `sample_receipt_resolution` para cargo além de `bracvam` e `sample_selection_group`, com teste em `tests/unit/test_access_matrix.py`, em `src/pivma/core/access_matrix.py` per Constitution III (partial)
- [X] T087 Aplicar o escopo `all_laboratories` da matriz à lista, ao registro e às fotos do recebimento, com testes para Admin e BraCVAM em `tests/api/routers/test_sample_receipt_isolation.py`, em `src/pivma/core/sample_receipt_service.py` per FR-007, FR-008 (partial)
- [X] T088 Esconder cada autor da linha do tempo pela regra de identidade da matriz (`sees_person`), com teste do proponente diante do avaliador cego em `tests/api/routers/test_timeline_blind_review.py`, em `src/pivma/routers/processes.py` per FR-007 (contradicts)
- [X] T089 Remover o teste que comparava o downgrade da migração `f3b5d7e9a1c4` com a matriz em vigor, que quebraria na primeira `version` nova, em `tests/integration/migrations/test_drop_activity_access_columns_migration.py` per plan: migração (partial)
