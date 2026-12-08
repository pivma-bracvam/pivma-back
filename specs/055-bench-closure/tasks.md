# Tasks: Fechamento da bancada (resultados e destinação das amostras)

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/bench-closure-api.md](contracts/bench-closure-api.md), [quickstart.md](quickstart.md)

**Tests**: obrigatórios (AGENTS.md, princípio V, skill `testing-methodology`). Cada história tem uma jornada pela API pública, a partir do bootstrap, com a descrição em prosa na docstring do módulo (ator, objetivo, estado inicial, passos e o que ele vê). Em cada história, as tarefas de teste vêm antes das de implementação, e cada uma prova um comportamento observável. Nos testes de API, confira o `code` do erro, nunca a mensagem.

**Ordem das histórias**: US2, US1 e US3. A US2 vem primeiro porque a homologação passa a exigir o template de coleta: sem a rota de vínculo, a jornada da US1 não consegue sair da Etapa 2. A US3 depende da US1 (a destinação abre depois dos resultados).

**Base dos testes focados**: `tests/factories/bench_closure_factory.py` (T012) monta o processo de `linked_process` (template de coleta vinculado, `RECEIPT_TEMPLATE` com a fase 3 real), registra o recebimento conforme de todos os frascos e deixa a execução de `results_upload` de cada laboratório em andamento. As jornadas usam `bootstrap_fresh_deploy`, `journey_client` e os passos de `tests/integration/journeys/sample_steps.py`.

**Anexos nos testes**: todo teste que grava arquivo usa `monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))`, como `test_sample_definition_journey.py`.

**"Nada gravado"**, nas tarefas abaixo: mesmas linhas de `laboratory_result_submissions`, `sample_disposals`, `sample_disposal_items`, `artifacts` e `audit_events` do processo antes e depois da chamada, e o mesmo `status` da execução, conferidos no banco com comentário.

**Sigilo** (constituição III), nas tarefas abaixo: o corpo da resposta não contém o `chemical_name` nem o `cas_number` de nenhuma substância do processo, nem o nome de outro laboratório.

**Fora dos testes, com motivo**:

- Fórmula do Excel sem valor gravado: o `openpyxl` com `data_only=True` devolve `None`, e o caso cai em `required_missing` ou em `null`, já cobertos (T030, T031). Gerar a planilha sem cache exige ferramenta externa.
- Usuário que perde a designação entre o upload e a confirmação: a confirmação passa pelo mesmo controle de acesso do upload, coberto por T040.

## Phase 1: Setup

**Purpose**: confirmar a base e a dependência nova.

- [X] T001 Confirmar que `8d5407a` é ancestral de `HEAD` (`git merge-base --is-ancestor 8d5407a HEAD`) e que `poetry run alembic heads` devolve só `b4d6f8a0c2e5 (head)`; rodar `poe test` e anotar total e resultado na seção Notas de execução no fim de `specs/055-bench-closure/tasks.md`
- [X] T002 Adicionar `defusedxml` (`>=0.7.1,<0.8.0`) em `[project] dependencies` de `pyproject.toml` e atualizar `poetry.lock` (`poetry lock`) e `uv.lock` (`uv lock`)

---

## Phase 2: Foundational

**Purpose**: tabelas, atividades, matriz e factory que as três histórias usam.

**⚠️ CRITICAL**: nenhuma história começa antes desta fase.

### Testes da fundação

- [X] T003 [P] Em `tests/integration/bootstrap/test_template_phase_3.py`, acrescentar `test_phase_3_declares_results_and_disposal`: no template 1, `results_upload` tem `execution_scope: per_laboratory`, `activity_type: results_upload`, dependência única de `sample_receipt` (`COMPLETED`) e sem `custody`; `sample_disposal` tem `per_laboratory`, `activity_type: sample_disposal`, dependência única de `results_upload` (`COMPLETED`) e `custody: true`; a matriz dá `edit` só a `participating_laboratory` nas duas. O teste existente `test_all_templates_share_the_same_phase_3` cobre os cinco templates
- [X] T004 [P] Em `tests/integration/bootstrap/test_template_phase_3.py`, acrescentar `test_access_matrix_grants_bench_closure_reads`: `current_access_matrix().roles('results_upload', 'view')` é `{admin, bracvam, statistician, group_manager, study_manager, participating_laboratory}` e `reaches_all_laboratories` vale para Estatístico, Grupo Gestor, Gerente do Estudo, Admin e BraCVAM e não para `participating_laboratory`, `proponent` nem `sample_selection_group`; em `sample_disposal`, o mesmo com `sample_selection_group` no lugar de `statistician`
- [X] T005 [P] Criar `tests/integration/migrations/test_bench_closure_migration.py`, no padrão de `test_collection_template_migration.py`: o upgrade cria `laboratory_result_submissions`, `sample_disposals` e `sample_disposal_items`; o banco recusa `status` fora de `DRAFT`/`SUBMITTED`, `file_format` fora de `csv`/`xlsx`, quantidade negativa, `method` fora da lista, `method = 'return'` sem `tracking_code`, item com `consumed + disposed <> received`, e um segundo registro ativo na mesma execução (um teste por restrição); o downgrade remove as três tabelas

### Implementação da fundação

- [X] T006 Nos cinco YAMLs de `src/pivma/templates_data/` (`01_pre_validated_method.yaml` a `05_test_short_form.yaml`), acrescentar à fase `phase_3_validation_execution`, depois de `sample_receipt_resolution`: `results_upload` ("Envio dos Resultados Obtidos", `order_index: 3`, `assigned_role: participating_laboratory`, `activity_type: results_upload`, `execution_scope: per_laboratory`, depende de `sample_receipt` `COMPLETED` `ACTIVITY_COMPLETED`) e `sample_disposal` ("Devolução ou Descarte das Amostras", `order_index: 4`, mesmos papel e escopo, `activity_type: sample_disposal`, `custody: true`, depende de `results_upload` `COMPLETED`); somar 1 à `version` de cada um (hoje 8, 8, 8, 10 e 4); atualizar o comentário da fase 3 e o parágrafo da fase 3 em `src/pivma/templates_data/README.md`
- [X] T007 Em `src/pivma/access_matrix.yaml`, acrescentar as linhas `results_upload` e `sample_disposal` exatamente como em research R2, sob o comentário "Fase 3: fechamento da bancada, por laboratório", e subir `version` para 2
- [X] T008 Em `src/pivma/core/database/models.py`, acrescentar `LaboratoryResultSubmission`, `SampleDisposal` e `SampleDisposalItem` (todos `AuditMixin`, `@table_registry.mapped_as_dataclass`) com as colunas, tipos, `CHECK` e índices de data-model.md: `file_format` "`csv` ou `xlsx`", `status` "`DRAFT` ou `SUBMITTED`", padrão `DRAFT`; `uq_result_submissions_run_active` e `uq_sample_disposals_run_active` parciais em `deleted_at IS NULL`; quantidades `Numeric(18, 6)` "`>= 0`"; `unit` `String(16)` "não vazio"; `method` "`certified_disposal`, `autoclaving`, `incineration`, `return`"; `tracking_code` `String(64)` "obrigatório com `method = 'return'`, opcional nos outros métodos" (`CHECK method <> 'return' OR tracking_code IS NOT NULL`); `CHECK` da igualdade `consumed_quantity + disposed_quantity = received_quantity`; único (`disposal_id`, `blind_sample_code_id`); índice (`process_instance_id`, `laboratory_id`, `status`)
- [X] T009 Criar a migração em `migrations/versions/<rev>_bench_closure.py` com `down_revision = 'b4d6f8a0c2e5'`, as três tabelas, restrições e índices de T008 e o downgrade que as remove; conferir `poetry run alembic heads` com uma head só (depende de T008)
- [X] T010 Regenerar `tests/api/routers/data/access_matrix_characterization.json` (apagar e rodar `tests/api/routers/test_access_matrix_characterization.py` duas vezes) e conferir, com um script no scratchpad (fora do repositório), que a diferença para a versão anterior está só em entradas de `results_upload` e `sample_disposal`; anotar o resultado nas Notas de execução (depende de T006, T007)
- [X] T011 Rodar `poe test` e, para cada teste que falhar por causa das atividades novas (contagem de atividades, tarefas ou alerts depois do lote do recebimento fechar, por exemplo), ajustar só a asserção que mudou de verdade, com um comentário citando a Spec 055; listar cada teste ajustado e o motivo nas Notas de execução (depende de T006 a T010)
- [X] T012 Criar `tests/factories/bench_closure_factory.py` com: `results_process(session, *, columns=DEFAULT_COLUMNS, lab_count=2)`, que cria o template com `collection_template` (`tests/factories/collection_template_factory.py`), monta `linked_process(..., complete_definition=True)`, registra o recebimento conforme de todos os frascos de cada laboratório com `sample_receipt_service.register_receipt` e devolve o contexto com os códigos por laboratório; `DEFAULT_COLUMNS` com uma coluna de cada tipo (`text`, `integer`, `decimal`, `date`, `select`), a `decimal` obrigatória; `valid_rows(codes, template)`, que gera as linhas mínimas válidas; `csv_bytes(header, rows, *, sep=';', encoding='utf-8-sig')` e `xlsx_bytes(header, rows)` (depende de T006, T008)

**Checkpoint**: suíte verde com as atividades novas, matriz e tabelas.

---

## Phase 3: User Story 2 - Processo recebe o template de coleta antes da Etapa 3 (Priority: P1)

**Goal**: Admin e BraCVAM vinculam ou trocam o template de coleta antes da Etapa 3; a homologação não aprova processo com `results_upload` sem template.

**Independent Test**: processo criado pelo proponente mostra `collection_template_missing` na homologação; o BraCVAM vincula; a homologação aprova; o vínculo depois responde `409 stage_3_started`.

### Tests for User Story 2

- [X] T013 [US2] Jornada em `tests/integration/journeys/etapa_2_planejamento_preparacao/test_collection_template_link_journey.py` (Spec 055, US2): o proponente se cadastra e cria o processo sem template; a equipe da Etapa 2 é montada pelos passos de `sample_steps.py`; (1) o BraCVAM abre o painel da homologação e vê `collection_template_missing` no ponto `sample_definition`; (2) tenta aprovar e recebe `409 structure_pending`; (3) cria um template no catálogo e o vincula pela rota nova (`200`, `collection_template` com id e nome); (4) o painel não traz mais a pendência e a aprovação passa; (5) o BraCVAM tenta trocar o template e recebe `409 stage_3_started`; (6) o proponente vê `COLLECTION_TEMPLATE_LINKED` na linha do tempo
- [X] T014 [P] [US2] Em `tests/api/routers/test_process_collection_template.py`, acrescentar: vínculo num processo sem template responde `200` com `previous_collection_template: null` e grava `COLLECTION_TEMPLATE_LINKED` com `previous_collection_template_id` nulo e `collection_template_id` do template
- [X] T015 [P] [US2] No mesmo arquivo: troca do template responde `200` com `previous_collection_template` igual ao anterior, e o detalhe do processo passa a trazer o novo `collection_template_id`
- [X] T016 [P] [US2] No mesmo arquivo: vincular o template já vinculado responde `200` e não grava evento novo
- [X] T017 [P] [US2] No mesmo arquivo: Grupo Gestor do processo e proponente recebem `403 forbidden` (um teste por cargo) e nada é gravado
- [X] T018 [P] [US2] No mesmo arquivo: template inexistente responde `404`; processo inexistente responde `404`
- [X] T019 [P] [US2] No mesmo arquivo: com uma execução aberta numa atividade da fase 3 (recebimento aberto), o vínculo responde `409 stage_3_started` e nada é gravado
- [X] T020 [P] [US2] No mesmo arquivo: processo arquivado responde `409 invalid_transition`; sessão por cookie sem `Origin` confiável responde `403 invalid_origin`
- [X] T021 [P] [US2] Em `tests/api/routers/test_structure_approval_pending.py`: processo com `results_upload` e sem template traz `collection_template_missing` no ponto `sample_definition` (o processo é desvinculado no banco, com comentário, depois da factory); com template, a pendência some
- [X] T022 [P] [US2] No mesmo arquivo: processo da versão anterior do template (`previous_version=True`, sem `results_upload`) não traz a pendência
- [X] T023 [P] [US2] No mesmo arquivo: com só essa pendência, a aprovação responde `409 structure_pending` e a homologação continua aberta
- [X] T024 [P] [US2] Em `tests/api/routers/test_collection_template_concurrency.py`: vínculo e aprovação da homologação simultâneos terminam num de dois estados, conferidos no banco com comentário: vínculo primeiro e aprovação aprovada com o template novo travado, ou aprovação primeiro e vínculo `409 stage_3_started`

### Implementation for User Story 2

- [X] T025 [US2] Em `src/pivma/schemas.py`, acrescentar `CollectionTemplateRef` (`id`, `name`, `extra='forbid'`), `ProcessCollectionTemplateUpdate` (`collection_template_id: UUID`, `extra='forbid'`) e `ProcessCollectionTemplatePublic` (`process_id`, `collection_template`, `previous_collection_template: CollectionTemplateRef | None`)
- [X] T026 [US2] Em `src/pivma/core/collection_template_service.py`, acrescentar `link_to_process(session, process_id, template_id, user_id)`: trava o processo (`_lock_process`), confere `ensure_process_mutable`, carrega o template (`NotFoundError`), recusa com `ConflictError(code='stage_3_started')` quando alguma atividade da fase `STAGE_3_PHASE_KEY` do processo tem execução (mesma junção de `locked_template_ids`, filtrada pelo processo), devolve sem mudança quando o template é o mesmo e, senão, grava o vínculo, `set_update_audit` e o `AuditEvent` `COLLECTION_TEMPLATE_LINKED` sem execução; sem commit
- [X] T027 [US2] Em `src/pivma/routers/processes.py`, acrescentar `PUT /processes/{id}/collection-template` com `CurrentUser`, `TrustedOrigin` e `has_permission(..., COLLECTION_TEMPLATES_MANAGE)` (`403` antes de qualquer consulta ao processo), chamando `link_to_process`, comitando e respondendo `ProcessCollectionTemplatePublic`; erros de domínio no formato do router
- [X] T028 [US2] Em `src/pivma/core/structure_approval_service.py`, em `_pending_by_point`, no ramo `SAMPLE_DEFINITION_ACTIVITY_TYPE`, acrescentar `_pending('collection_template_missing')` quando `'results_upload' in templates` (atividades do template do processo, já recebidas pela função) e o `collection_template_id` do processo é nulo
- [X] T029 [US2] Fazer os helpers que aprovam a homologação vincularem um template: `planning_process` em `tests/factories/structure_approval_factory.py` cria um com `collection_template` quando `collection_template_id` não é passado; `open_sample_definition` em `tests/integration/journeys/sample_steps.py` cria um pelo catálogo (como BraCVAM) quando não recebe; rodar os arquivos listados por `grep -rlE 'structure_process|approve_structure' tests` e confirmar que passam

**Checkpoint**: US2 completa e testável sozinha.

---

## Phase 4: User Story 1 - Laboratório envia os resultados (Priority: P1)

**Goal**: o laboratório baixa o arquivo-modelo, envia CSV ou Excel, vê a prévia com os erros e confirma; quem a matriz permite consulta os resultados por código cego.

**Independent Test**: com o recebimento do laboratório A concluído, enviar um CSV com `;` e vírgula decimal, conferir a prévia sem erro, confirmar e ler os resultados como laboratório A e como Estatístico.

### Tests for User Story 1

- [X] T030 [P] [US1] Testes unitários do parser em `tests/unit/test_results_validation.py`, um por caso: CSV UTF-8 com BOM, UTF-8 sem BOM e ISO-8859-1 com acento chegam com o mesmo texto; separador `;` e `,`; linha toda vazia pulada com a numeração seguinte preservada; `.xlsx` com os mesmos dados dá o mesmo resultado que o CSV; célula de data do Excel vira `AAAA-MM-DD`; `openpyxl.xml.DEFUSEDXML is True`
- [X] T031 [P] [US1] Testes unitários da validação em `tests/unit/test_results_validation.py`, um por código: `header_mismatch` (coluna fora de ordem, faltando, sobrando, um teste cada, e a validação para no cabeçalho); `invalid_value` para `integer`, `decimal`, `date`, `select`, `experimento` zero e `replica` negativa (um teste cada); `required_missing`; opcional vazia vira `null`; `unknown_code` sem o nome do laboratório dono na mensagem; `duplicate_row`; `missing_code`; `below_min_experiments`; `below_min_replicates`; decimal `1,5` e `1.5` viram `"1.5"`; `DD/MM/AAAA` vira `AAAA-MM-DD`; `select` com caixa e espaços diferentes grava a opção do template; nenhuma mensagem contém o valor enviado; mais de 500 erros devolvem 500 itens ordenados por linha e `error_count` total
- [X] T032 [US1] Jornada em `tests/integration/journeys/etapa_3_execucao_validacao/test_results_upload_journey.py` (Spec 055, US1), estado inicial da jornada de recebimento com template de coleta vinculado: (1) o laboratório A vê a tarefa "Envio dos Resultados Obtidos" `READY` em `GET /tasks` depois de concluir o recebimento; (2) consulta as colunas do template e baixa o arquivo-modelo em CSV; (3) envia um CSV com `;` e vírgula decimal faltando uma réplica e vê `below_min_replicates` na prévia; (4) corrige, envia de novo e vê `error_count` zero e as linhas em `/results/draft/rows`; (5) confirma e vê o resumo; (6) vê a tarefa de destinação `READY`; (7) o Grupo Gestor tem o alert `laboratory_run_completed`; (8) o Estatístico lista os resultados, lê as linhas de A por código cego e baixa o arquivo original; (9) o laboratório B não vê os resultados de A
- [X] T033 [P] [US1] Em `tests/api/routers/test_results_upload_router.py`: `GET /results/template` devolve colunas, mínimos e as colunas reservadas; `GET /results/template/file` em `csv` e `xlsx` devolve o cabeçalho da Spec 041; processo sem template responde `409 collection_template_missing` nas duas
- [X] T034 [P] [US1] No mesmo arquivo: upload de CSV válido responde `200` com `status: DRAFT`, `error_count: 0`, `row_count` certo e grava `RESULTS_DRAFT_UPLOADED`; upload de `.xlsx` equivalente responde o mesmo
- [X] T035 [P] [US1] No mesmo arquivo: segundo upload substitui o rascunho (mesmo `id`), o `Artifact` anterior fica `SUPERSEDED` e continua no banco
- [X] T036 [P] [US1] No mesmo arquivo, um teste por caso e "nada gravado" em todos: `.xls` responde `422 extension_not_allowed`; vazio, `400 empty_file`; acima de 5 MB, `413 file_too_large`; planilha corrompida e CSV renomeado para `.xlsx`, `422 invalid_results_file`; 10.001 linhas de dados, `422 invalid_results_file`
- [X] T037 [P] [US1] No mesmo arquivo: arquivo só com o cabeçalho vira rascunho com `missing_code` para cada código do laboratório
- [X] T038 [P] [US1] No mesmo arquivo: confirmação sem rascunho responde `404 results_draft_not_found`; com rascunho com erro, `409 results_draft_invalid`; em ambos, nada gravado
- [X] T039 [P] [US1] No mesmo arquivo: confirmação válida responde `200`, marca `SUBMITTED` com `submitted_at` e `submitted_by`, grava `RESULTS_SUBMITTED`, conclui a execução de `results_upload` do laboratório e abre a de `sample_disposal` dele; a do outro laboratório não muda; nenhuma `Notification` nova é gravada (FR-024, conferido no banco com comentário)
- [X] T040 [P] [US1] No mesmo arquivo: depois da confirmação, novo upload e nova confirmação respondem `409 invalid_transition`; processo arquivado responde `409 invalid_transition` no upload; upload e confirmação sem `Origin` confiável respondem `403 invalid_origin`
- [X] T041 [P] [US1] No mesmo arquivo: depois de `POST /processes/{id}/activities/results_upload/laboratories/{lab}/reopen` pela gestão, o upload e a confirmação valem na execução nova (`run_number` 2), e `GET /results/{laboratory_id}` devolve o envio da execução 1 até a nova confirmação
- [X] T042 [P] [US1] Em `tests/api/routers/test_results_upload_security.py`: `GET /results/draft` do laboratório B nunca devolve o rascunho de A (B sem rascunho recebe `404 results_draft_not_found`); B recebe `404 not_found` em `GET /results/{lab_a}`; código de B na planilha de A vira `unknown_code`, e a resposta cumpre o sigilo
- [X] T043 [P] [US1] No mesmo arquivo (FR-023): o corpo do `404` que o laboratório B recebe em `GET /results/{lab_a}`, `/rows` e `/file` é igual, em status e corpo, ao que o Estatístico recebe para um laboratório sem envio confirmado (`404 not_found`, mensagem `LABORATORY_RUN_NOT_FOUND`)
- [X] T044 [P] [US1] No mesmo arquivo: Estatístico, Grupo Gestor, Gerente do Estudo, Admin e BraCVAM listam e leem os resultados confirmados de A e consultam `GET /results/template` (um teste parametrizado por cargo), e as respostas cumprem o sigilo
- [X] T045 [P] [US1] No mesmo arquivo: proponente, Grupo de Seleção e Patrocinador recebem `404` ao ler os resultados de A e ao consultar `GET /results/template` e `/results/template/file`, e também em `GET /results`, porque não têm `view` em `results_upload` e `require_activity_access` responde `404 not_found` (um teste parametrizado por cargo)
- [X] T046 [P] [US1] No mesmo arquivo: só o laboratório lê o próprio rascunho; o Estatístico recebe `404` em `/results/draft` e `/results/draft/rows`, e `GET /results` não lista rascunho
- [X] T047 [P] [US1] No mesmo arquivo: Estatístico e Grupo Gestor não enviam nem confirmam (`403`), e a linha do tempo mostra `RESULTS_SUBMITTED` de A ao Estatístico e não ao laboratório B
- [X] T048 [P] [US1] Em `tests/api/routers/test_results_upload_router.py`, ordenação: com três laboratórios confirmados, `GET /results` como Estatístico lista por `laboratory.name` crescente; `/results/draft/rows` e `/results/{laboratory_id}/rows` vêm por `line` crescente
- [X] T049 [P] [US1] No mesmo arquivo, paginação: `GET /results`, `/results/draft/rows` e `/results/{laboratory_id}/rows` com `per_page=1` devolvem um item por página, `total` certo e a segunda página com o item seguinte
- [X] T050 [P] [US1] Em `tests/api/routers/test_results_upload_concurrency.py`, com duas sessões como em `test_sample_receipt_concurrency.py`: dois uploads simultâneos do mesmo laboratório deixam um registro e um rascunho, conferido no banco com comentário
- [X] T051 [P] [US1] No mesmo arquivo: confirmação e dispensa simultâneas do mesmo laboratório deixam a execução `COMPLETED` com o envio `SUBMITTED` ou `WAIVED` sem envio confirmado, nunca as duas coisas

### Implementation for User Story 1

- [X] T052 [US1] Em `src/pivma/core/results_service.py`, implementar `parse_results_file(path, extension) -> tuple[list[str], list[tuple[int, list]]]` conforme research R7 (decodificação `utf-8-sig` com recuo para `latin-1`, separador pelo cabeçalho, `openpyxl.load_workbook(read_only=True, data_only=True)`, linhas vazias puladas com o número do arquivo, `ValidationError(code='invalid_results_file')` para arquivo ilegível, sem cabeçalho ou acima de 10.000 linhas de dados)
- [X] T053 [US1] No mesmo arquivo, implementar a função pura `validate_results(header, rows, columns, codes, min_experiments, min_replicates) -> tuple[list[dict], list[dict], int]` conforme research R8, com as constantes `MAX_PREVIEW_ERRORS = 500` e `MAX_RESULT_ROWS = 10_000` e mensagens sem o valor da célula
- [X] T054 [US1] Em `src/pivma/schemas.py`, acrescentar os schemas do contrato: `ResultsTemplatePublic`, `ResultsColumnPublic`, `ResultsErrorItem`, `ResultsDraftPublic`, `ResultRow`, `ResultRowListResponse`, `ResultSubmissionSummary`, `ResultSubmissionListResponse` e `ResultSubmissionPublic`, com `LaboratoryRef`, `UserRef` e `CollectionTemplateRef`
- [X] T055 [US1] Em `src/pivma/core/results_service.py`, implementar o acesso: `_results_access(session, process_id, user_id, level)` no padrão de `sample_receipt_service._receipt_access`, e `_own_run(session, process_id, user_id, level)`, nesta ordem: `require_activity_access(..., level)` (sem `view`: `404 not_found`; com `view` e sem `edit` numa escrita: `403 forbidden`, como pede a T047), depois o único laboratório de `effective_laboratory_ids` e a execução vigente dele (`NotFoundError(LABORATORY_RUN_NOT_FOUND)` sem eles, research R6) e `require_laboratory_run_access`
- [X] T056 [US1] No mesmo arquivo, implementar `template_for_process` e `template_file` (reusa `file_header`, `render_csv` e `render_xlsx`; `ConflictError(code='collection_template_missing')`)
- [X] T057 [US1] No mesmo arquivo, implementar `upload_draft(session, settings, process_id, user_id, upload)`: trava o processo, confere mutabilidade e execução `IN_PROGRESS`, confere a extensão com `validate_extension(upload.filename, {'csv', 'xlsx'})`, grava o `Artifact` `results_file` com `store_upload` (teto `5 * 1024 * 1024` bytes), lê e valida, cria ou atualiza o rascunho, marca o `Artifact` anterior `SUPERSEDED`, grava `RESULTS_DRAFT_UPLOADED`; em erro de arquivo, desfaz e remove o arquivo do disco com `remove_file_best_effort`
- [X] T058 [US1] No mesmo arquivo, implementar `get_draft`, `draft_rows` e `submit_draft` (trava, exige `DRAFT` e `error_count == 0`, marca `SUBMITTED`, grava `RESULTS_SUBMITTED` e chama `complete_laboratory_run` na mesma transação; códigos `results_draft_not_found`, `results_draft_invalid`, `invalid_transition`)
- [X] T059 [US1] No mesmo arquivo, implementar `list_submissions`, `get_submission`, `submission_rows` e `submission_file`: último `SUBMITTED` por laboratório alcançado, ordenado por nome do laboratório, paginação pelo envelope padrão; laboratório sem envio confirmado levanta `NotFoundError(LABORATORY_RUN_NOT_FOUND)`, a mesma resposta de `require_laboratory_run_access` para quem está fora do alcance
- [X] T060 [US1] Criar `src/pivma/routers/results.py` com as rotas de resultados do contrato (escritas com `TrustedOrigin`), tradução de erros como em `routers/sample_receipt.py`, e incluir o router em `src/pivma/__init__.py`

**Checkpoint**: US1 completa; o laboratório chega à destinação.

---

## Phase 5: User Story 3 - Laboratório presta contas dos frascos (Priority: P2)

**Goal**: o laboratório informa o balanço de cada frasco recebido, anexa o MTR opcional, aceita o termo e envia; o envio encerra a participação dele na bancada.

**Independent Test**: com os resultados do laboratório A confirmados, consultar o inventário, enviar o balanço fechado com o termo aceito e conferir a execução concluída e o registro com quem aceitou e quando.

### Tests for User Story 3

- [X] T061 [US3] Acrescentar a `tests/factories/bench_closure_factory.py` `disposal_process(session, *, lab_count=2)`, que parte de `results_process` e confirma os resultados de todos os laboratórios por `results_service`, e `disposal_payload(codes, **overrides)` com balanço fechado
- [X] T062 [US3] Jornada em `tests/integration/journeys/etapa_3_execucao_validacao/test_sample_disposal_journey.py` (Spec 055, US3), continuando o estado da jornada de resultados com dois laboratórios: (1) o laboratório A vê a tarefa "Devolução ou Descarte das Amostras" `READY`; (2) consulta o inventário com os frascos recebidos e o termo; (3) anexa o MTR em PDF; (4) envia com um frasco fora do balanço e recebe `422 mass_balance_mismatch`; (5) corrige e envia (`201`), e o registro traz o termo, quem aceitou e quando; (6) a tarefa some e o Grupo Gestor tem o alert `laboratory_run_completed`; (7) a gestão dispensa o laboratório B antes dos resultados; B vê a tarefa de destinação, envia o inventário com o termo e conclui; (8) o Grupo de Seleção lê os registros dos dois laboratórios
- [X] T063 [P] [US3] Em `tests/api/routers/test_sample_disposal_router.py`: o inventário traz cada frasco recebido com código, quantidade e unidade nominais, o frasco antigo de um reenvio com `replaced: true` e o termo vigente
- [X] T064 [P] [US3] No mesmo arquivo, um teste por caso: o Grupo Gestor (vê a atividade, sem laboratório efetivo) e o Estatístico (não vê a atividade) recebem `404 not_found` ao consultar o inventário; o laboratório A recebe `409 invalid_transition` depois de enviar a destinação
- [X] T065 [P] [US3] No mesmo arquivo: envio com balanço fechado responde `201`, grava registro e itens, `term_text`, `term_version`, `term_accepted_at` e `created_by`, grava `SAMPLE_DISPOSAL_SUBMITTED` e conclui a execução; um item `autoclaving` com `tracking_code` também é aceito; nenhuma `Notification` nova é gravada (FR-024)
- [X] T066 [P] [US3] No mesmo arquivo, um teste por caso e "nada gravado" em todos: item com consumido + destinado diferente do recebido responde `422 mass_balance_mismatch` com `fields` apontando `items.<i>`; quantidade negativa, `422 validation_error`; `term_accepted: false` e ausente, `422 validation_error`; `return` sem `tracking_code`, `422 validation_error`; método fora da lista, `422 validation_error`
- [X] T067 [P] [US3] No mesmo arquivo, um teste por caso e "nada gravado" em todos: frasco do inventário ausente, código repetido e código de outro laboratório respondem `422 inventory_mismatch`
- [X] T068 [P] [US3] No mesmo arquivo: MTR em PDF responde `200` e grava `SAMPLE_DISPOSAL_MTR_ATTACHED`; segundo MTR substitui o primeiro, que fica `SUPERSEDED`; o registro enviado aponta o MTR vigente
- [X] T069 [P] [US3] No mesmo arquivo, um teste por caso: arquivo `.pdf` sem `%PDF-` responde `422 invalid_mtr_file`; `.png`, `422 extension_not_allowed`; vazio, `400 empty_file`; acima de `ATTACHMENT_MAX_SIZE_MB` (reduzido no teste com `monkeypatch.setenv`), `413 file_too_large`; nada gravado em todos
- [X] T070 [P] [US3] No mesmo arquivo: depois do envio, novo envio e novo MTR respondem `409 invalid_transition`; processo arquivado responde `409 invalid_transition`; envio e MTR sem `Origin` confiável respondem `403 invalid_origin`
- [X] T071 [P] [US3] No mesmo arquivo: laboratório dispensado sem frasco recebido vê o inventário vazio e conclui com `items: []` e o termo aceito
- [X] T072 [P] [US3] No mesmo arquivo: o laboratório B recebe `404` ao ler o registro e o MTR do laboratório A; Admin, BraCVAM, Grupo Gestor, Gerente do Estudo e Grupo de Seleção leem (parametrizado por cargo); Estatístico e proponente recebem `404` (parametrizado); o `404` do laboratório B em `/sample-disposal/{lab_a}` e `/mtr` é igual, em status e corpo, ao de um laboratório sem registro (FR-023); todas as respostas cumprem o sigilo
- [X] T073 [P] [US3] No mesmo arquivo: depois de reabrir a execução de `sample_disposal`, um envio novo vale na execução 2, e a consulta devolve o registro mais recente
- [X] T074 [P] [US3] No mesmo arquivo: com três laboratórios com registro, `GET /sample-disposal` lista por `laboratory.name` crescente, e com `per_page=1` devolve um item por página, `total` certo e a segunda página com o item seguinte

### Implementation for User Story 3

- [X] T075 [US3] Em `src/pivma/schemas.py`, acrescentar `DisposalVial`, `DisposalTerm`, `DisposalInventory`, `DisposalAttachment`, `SampleDisposalItemIn` (quantidades `Decimal` com `ge=0`, `max_digits=18`, `decimal_places=6`; `unit` de 1 a 16 caracteres; `method` `Literal` dos quatro; `tracking_code` até 64), `SampleDisposalSubmit` (`term_accepted: Literal[True]`, `items`; validador de `tracking_code` com `return`), `SampleDisposalItemPublic`, `SampleDisposalSummary`, `SampleDisposalListResponse` e `SampleDisposalPublic`
- [X] T076 [US3] Em `src/pivma/core/sample_disposal_service.py`, implementar `DISPOSAL_TERM_VERSION = 1`, `DISPOSAL_TERM_TEXT` (texto provisório, sem nome químico), o acesso no padrão de `results_service` e `inventory` (os `SampleReceipt` do laboratório no processo, com o código, inclusive o excluído, via `skip_soft_delete_filter`)
- [X] T077 [US3] No mesmo arquivo, implementar `attach_mtr` (trava, execução `IN_PROGRESS`, `validate_extension(upload.filename, {'pdf'})`, `store_upload` com `settings.ATTACHMENT_MAX_SIZE_MB`, primeiros bytes `%PDF-` ou `ValidationError(code='invalid_mtr_file')` com remoção do arquivo, anterior `SUPERSEDED`, evento `SAMPLE_DISPOSAL_MTR_ATTACHED`)
- [X] T078 [US3] No mesmo arquivo, implementar `submit`: trava, confere o conjunto de códigos contra o inventário (`inventory_mismatch`), o balanço exato em `Decimal` (`SampleValidationError('mass_balance_mismatch', ..., fields=[...])` de `sample_service`, com um `FieldError` por item divergente, `field` = `items.<i>`, que o `_http_error` de `routers/samples.py` repassa), grava registro e itens com o termo e o MTR vigente, `SAMPLE_DISPOSAL_SUBMITTED` e `complete_laboratory_run` numa transação
- [X] T079 [US3] No mesmo arquivo, implementar `list_disposals`, `get_disposal` e `mtr_file` (último registro por laboratório alcançado, ordenado pelo nome do laboratório; laboratório sem registro, e registro sem MTR em `mtr_file`, levantam `NotFoundError(LABORATORY_RUN_NOT_FOUND)`, a mesma resposta de quem está fora do alcance)
- [X] T080 [US3] Criar `src/pivma/routers/sample_disposal.py` com as rotas de destinação do contrato (escritas com `TrustedOrigin`) e incluir o router em `src/pivma/__init__.py`

**Checkpoint**: as três histórias completas.

---

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T081 [P] Carregar `stop-slop` e escrever `manual/guias/fechar-a-bancada.md` (resultados e destinação, para o laboratório e para quem consulta) e incluí-lo na navegação de `mkdocs.yml` e em `manual/guias/index.md`
- [X] T082 [P] Atualizar `manual/referencia/rotas.md`, `manual/referencia/erros.md` (`stage_3_started`, `collection_template_missing`, `invalid_results_file`, `results_draft_not_found`, `results_draft_invalid`, `invalid_mtr_file`, `mass_balance_mismatch`, `inventory_mismatch`), `manual/referencia/eventos.md` (os cinco eventos e quem vê os eventos de cada atividade nova, junto da lista de `sample_receipt`) e `manual/referencia/templates.md` (fase 3: diagrama, tabela e o parágrafo que diz que `sample_receipt` é a única atividade por laboratório)
- [X] T083 [P] Atualizar `manual/guias/montar-template-de-coleta.md` (vínculo e pendência da homologação), `manual/explicacao/isolamento-por-laboratorio.md` (as duas atividades; hoje diz que `sample_receipt` é a única por laboratório), `manual/explicacao/modelo-de-processo.md` (hoje diz que `sample_receipt` é a última atividade dos templates), `manual/referencia/matriz-de-acesso.md` (o texto fixo ao redor das tabelas geradas) e `manual/explicacao/escopo.md` (#30 e #31 entregues)
- [X] T084 Rodar `poe lint`, `poe test` e `poe docs-build`; conferir `poetry run alembic heads` com uma head; anotar totais e resultados nas Notas de execução
- [X] T085 Conferir os critérios de parada da `testing-methodology` contra spec.md: cada FR com ao menos um teste (FR-001 a FR-025), cada história com jornada, cada erro do contrato com teste próprio; anotar nas Notas de execução qualquer critério que não se aplique, com o motivo

## Phase 7: Revisão do Codex

Achados da revisão externa feita depois do converge. Cada correção tem um teste que falha sem ela.

- [X] T086 [US1] Exigir na confirmação o `file_id` da prévia revisada e responder `409 results_draft_changed` quando outro envio substituiu o arquivo; `ResultsDraftPublic.file_id` e `ResultsDraftSubmit` em `src/pivma/schemas.py`, `submit_draft` em `src/pivma/core/results_service.py`; testes `test_submit_of_a_replaced_preview_records_nothing` e `test_submit_without_the_reviewed_file_is_refused` em `tests/api/routers/test_results_upload_router.py`
- [X] T087 [US2] Pendência `results_rows_over_limit` por laboratório quando códigos × `min_experiments` × `min_replicates` passam de `MAX_RESULT_ROWS`, com o template travado antes do cálculo das pendências, em `src/pivma/core/structure_approval_service.py`; testes no limite e acima dele em `tests/api/routers/test_structure_approval_pending.py`
- [X] T088 [US3] Exigir `term_version` no envio da destinação e responder `409 disposal_term_outdated` quando o termo mudou, em `src/pivma/schemas.py` e `src/pivma/core/sample_disposal_service.py`; testes `test_term_changed_after_reading_is_refused` e `_no_term_version` em `tests/api/routers/test_sample_disposal_router.py`
- [X] T089 [US1] Normalizar decimais sem arredondar (contexto local com a precisão dos dígitos recebidos) em `_parse_decimal`; teste `test_decimal_keeps_every_digit_sent` em `tests/unit/test_results_validation.py`
- [X] T090 [US1] Numerar cada registro CSV pela linha física em que começa (`reader.line_num`); teste `test_line_is_where_the_record_starts_after_a_multiline_cell` em `tests/unit/test_results_validation.py`
- [X] T091 Alinhar o cenário 10 da US1 em `spec.md` ao contrato (`404 results_draft_not_found` sem rascunho) e atualizar `contracts/bench-closure-api.md`, `manual/guias/fechar-a-bancada.md`, `manual/guias/montar-template-de-coleta.md`, `manual/referencia/erros.md` e `manual/referencia/listagens-e-referencias.md`; registrar `ResultsDraftPublic.file_id` em `ALLOWED` de `tests/api/routers/test_response_conventions_openapi.py`

Verificação: a suíte completa deu 2901 testes aprovados e 1 falha, a da convenção do OpenAPI pelo `file_id` novo; depois do registro em `ALLOWED`, o arquivo da convenção passa. `ruff check` e `poe docs-build` passam. O `ty` não acusa nada novo nas linhas alteradas.

## Phase 8: Segunda revisão do Codex

- [X] T092 [US2] Comparar a contagem de frascos com `MAX_RESULT_ROWS // linhas_por_frasco` em `_rows_over_limit`, para que mínimos altos aceitos pelo catálogo não estourem o inteiro do PostgreSQL no painel da homologação; teste `test_highest_minimums_in_the_catalog_still_show_the_pending` em `tests/api/routers/test_structure_approval_pending.py`, que falha com o produto
- [X] T093 [US1] Exigir `file_id` em `GET /results/draft/rows` e responder `409 results_draft_changed` quando outro envio substituiu o arquivo entre as páginas, em `src/pivma/routers/results.py` e `draft_rows` de `src/pivma/core/results_service.py`; testes `test_next_page_of_a_replaced_preview_is_refused` e `test_preview_rows_without_the_file_are_refused` em `tests/api/routers/test_results_upload_router.py`
- [X] T094 Indicar `file_id` e `term_version` na verificação manual de `quickstart.md`; documentar o parâmetro em `contracts/bench-closure-api.md`, `manual/guias/fechar-a-bancada.md` e `manual/referencia/erros.md`

Verificação: a suíte completa deu 2905 testes aprovados e 1 pulado. `ruff check` e `poe docs-build` passam. O `ty` não acusa nada nas linhas alteradas.

---

## Dependencies & Execution Order

- **Setup (T001, T002)** → **Foundational (T003 a T012)** → **US2 (T013 a T029)** → **US1 (T030 a T060)** → **US3 (T061 a T080)** → **Polish (T081 a T085)**.
- Dentro da fundação: T008 → T009; T006 e T007 → T010 → T011; T006 e T008 → T012.
- US1 usa a factory de T012 e, na jornada, o vínculo da US2 (T027, T029).
- US3 depende de `submit_draft` (T058) para a factory de T061.
- Dentro de cada história: testes → schemas → serviço → router.

### Parallel Opportunities

- T003, T004 e T005 (arquivos distintos).
- US2: T014 a T024 (testes focados em três arquivos) depois de T013.
- US1: T030 e T031 (unitários) em paralelo com T033 a T051 (API); T052 e T053 são independentes de T054.
- US3: T063 a T074 em paralelo.
- Polish: T081, T082 e T083.

### Parallel Example: User Story 1

```text
T030, T031  →  tests/unit/test_results_validation.py
T033 a T041, T048, T049 →  tests/api/routers/test_results_upload_router.py
T042 a T047 →  tests/api/routers/test_results_upload_security.py
T050, T051  →  tests/api/routers/test_results_upload_concurrency.py
```

## Implementation Strategy

### MVP

US2 e US1: o processo recebe o template e o laboratório envia e confirma os resultados. É o dado que a Etapa 4 usa.

### Incremental Delivery

1. Setup e fundação: suíte verde com as atividades novas.
2. US2: o vínculo e a pendência. Validar pela jornada de T013.
3. US1: resultados. Validar pela jornada de T032.
4. US3: destinação. Validar pela jornada de T062.
5. Polish: manual e verificação final.

## Notas de execução

### Base (T001)

- `8d5407a` é ancestral de `HEAD`; antes da feature, `alembic heads` devolvia
  só `b4d6f8a0c2e5 (head)`.
- `poe test` no `HEAD` limpo (worktree à parte): 2741 passed, 1 skipped.

### Caracterização da matriz (T010)

Comparação com a versão do `HEAD` por script no scratchpad. As entradas novas
citam `results_upload` e `sample_disposal`. Fora delas, as diferenças são
efeito dos dois eventos `ACTIVITY_UNBLOCKED` novos (as duas atividades
desbloqueadas no nível da instância, como o `sample_receipt` já fazia): o
`total_items` da linha do tempo de cada cargo sobe 2 e o id do último evento
desloca. Nenhuma concessão de atividade antiga mudou. O processo do cenário nasce com template de
coleta (a factory da homologação passou a criá-lo), então o `PROCESS_CREATED`
traz `collection_template_id` no contexto.

### Testes ajustados (T011)

| Teste | Motivo |
|---|---|
| `tests/api/routers/test_activity_type_extension.py` (3 testes) | Fase 3 com `results_upload` e `sample_disposal`; o template 4 está na versão 11 |
| `tests/api/routers/test_process_references.py` (2 testes) | `pre_validated_method` na versão 9 |
| `tests/integration/bootstrap/test_execution_scope_bootstrap.py` | As três atividades por laboratório; teste renomeado para `test_standard_templates_declare_bench_per_laboratory` |
| `tests/integration/bootstrap/test_template_phase_2.py` | `NEW_VERSIONS` com as versões atuais (9, 9, 9, 11) |
| `tests/integration/migrations/test_single_role_per_process_migration.py` (2 testes) | A revisão da Spec 052 deixou de ser a head: o alvo passa a ser a própria revisão e a head única segue conferida; a head é conferida em `test_bench_closure_migration.py` |
| `tests/unit/test_mkdocs_access_matrix.py` | Matriz na versão 2 |
| `tests/integration/journeys/etapa_2_planejamento_preparacao/test_structure_approval_journey.py` (4 testes) e `test_group_manager_governance_journey.py` | A homologação exige template de coleta: o BraCVAM o vincula logo após a triagem |
| `tests/api/routers/test_response_conventions_openapi.py` | `ProcessCollectionTemplatePublic.process_id` entra nos identificadores permitidos como processo pai, como `LaboratoryWaiverPublic.process_id` |

Também mudaram, por pedido das tarefas, `tests/api/routers/test_process_collection_template.py` (o teste da Spec 041 aceita a rota nova de vínculo) e os auxiliares de teste `collection_template_factory.py`, `structure_approval_factory.py` e `sample_steps.py` (processos de teste passam a ter template de coleta vinculado, exigido pela homologação).

### Decisões de implementação

- O "último registro" da destinação de um laboratório é o da execução de maior
  `run_number` (um registro por execução); `created_at` empata dentro de uma
  transação.
- `results_process` aceita `resend=True` para montar, pelos serviços reais,
  um reenvio no laboratório 0, e repassa dados da substância (quantidade
  nominal) a `receipt_process`.
- O texto do termo (`DISPOSAL_TERM_TEXT`, versão 1) é provisório, sem nome de
  substância ou laboratório, até a redação do BraCVAM.

### Verificação final (T084)

- `poe lint`: sem erros. `ruff format --check` aponta só
  `src/pivma/core/settings.py` e um `.md` da Spec 028, já fora do formato
  antes desta feature.
- `poe test`: 2890 passed, 1 skipped; cobertura total 95%
  (`results_service` 96%, `sample_disposal_service` 99%, routers novos 100%).
- `poe docs-build`: sem link ou âncora quebrados.
- `alembic heads`: só `1843c029a03e (head)`.
- Typecheck: o projeto não configura um; rodamos `ty` 1.3.0 nos serviços,
  routers, testes e factory novos. Corrigimos o tratamento de `None` em
  `laboratory_id`, artefatos e autores, o tipo do nível de acesso
  (`AccessLevel`), o tipo das células lidas e os testes que usavam
  `SimpleNamespace` ou `sa.exc` sem import. Sobra só `unknown-argument` nos
  construtores dos modelos (`mapped_as_dataclass`), falso positivo que o
  `ty` também acusa no código anterior, como `sample_receipt_service`.
  Depois das correções, os 139 testes da feature passaram de novo.

### Critérios de parada (T085)

- FR-001 e FR-002: `test_template_phase_3.py`, caracterização da matriz.
- FR-003 a FR-005: `test_process_collection_template.py`,
  `test_structure_approval_pending.py`, `test_collection_template_concurrency.py`
  e a jornada da US2.
- FR-006 a FR-015: `test_results_validation.py` (leitura e cada código de
  erro), `test_results_upload_router.py`, `test_results_upload_security.py`,
  `test_results_upload_concurrency.py` e a jornada da US1.
- FR-016 a FR-021: `test_sample_disposal_router.py` e a jornada da US3.
- FR-022: testes de origem e de processo arquivado nos dois routers.
- FR-023: um teste por leitura por laboratório (resultados: detalhe, linhas,
  arquivo; destinação: detalhe, MTR), com corpo igual ao do laboratório sem
  envio.
- FR-024: contagem de `Notification` inalterada na confirmação dos resultados
  e no envio da destinação; os alerts vêm de `laboratory_run_completed`.
- FR-025: manual atualizado (guia `fechar-a-bancada.md`, erros, eventos,
  templates, isolamento, modelo de processo, matriz, escopo); as rotas saem
  do OpenAPI no build.
- Cada história tem jornada; cada `code` de erro do contrato tem teste
  próprio. O MTR em processo arquivado não tem teste à parte: passa pela
  mesma trava (`lock_open_run`) testada no envio.
- Não se aplica: teste de concorrência da destinação, que usa a mesma trava
  do processo já coberta em `test_results_upload_concurrency.py`.

### Depois do `/speckit-converge`

O converge não achou lacuna. Dois testes entraram em
`test_bench_closure_migration.py` para fechar pontos que a T005 não listava:

- `test_rejects_blank_unit`: o banco recusa a unidade só com espaços
  (`ck_sample_disposal_items_unit`).
- `test_models_match_the_migration`: o autogenerate do Alembic não acha
  diferença entre os modelos e a migração nas três tabelas novas. O
  autogenerate não compara `CHECK`, que os outros testes do arquivo cobrem.
  Para conferir que o teste falha de verdade, trocamos `unit` para
  `String(20)` no modelo: ele acusou `modify_type`, e o modelo voltou ao
  original.

