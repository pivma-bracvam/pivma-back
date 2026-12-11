# Tasks: Avaliação independente do Comitê ad hoc

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/adhoc-evaluation-api.md](contracts/adhoc-evaluation-api.md), [quickstart.md](quickstart.md)

**Tests**: obrigatórios (AGENTS.md, princípio V, skill `testing-methodology`). Cada história tem uma jornada pela API pública, com a descrição em prosa na docstring do módulo (ator, objetivo, estado inicial, passos e o que ele vê), os passos numerados nos comentários e a troca de ator explícita (`authenticate`). Em cada história, as tarefas de teste vêm antes das de implementação, e cada tarefa prova um único comportamento observável: sucesso, cada erro, cada cargo negado, isolamento, auditoria, ordenação, paginação e concorrência ficam em tarefas separadas. Nos testes de API, confira o `code` do erro, nunca a mensagem. Leia o schema de entrada antes de escrever cada chamada. `[P]` marca testes independentes que podem ser escritos em paralelo, inclusive no mesmo arquivo de teste; tarefas de implementação no mesmo arquivo nunca levam `[P]`.

**Ordem das histórias**: US1, US3, US2 e US4. A US1 cria as rotas que as outras exercitam. A US3 (acesso) e a US2 (cegamento) são P1 e só testam o que a US1 entregou, mais o filtro da linha do tempo. A US4 (P2) depende do parecer enviado.

**Base dos testes focados**: `tests/factories/adhoc_evaluation_factory.py` (T013) monta, com o template de teste `EVALUATION_TEMPLATE` (o `RECEIPT_TEMPLATE` da Spec 055, com a fase de amostras e a fase 3 real do template 1, mais a fase 4 real do template 1), um processo com dois laboratórios, os resultados de todos confirmados e a avaliação aberta, com dois pareceristas (`ctx.evaluators`), Grupo Gestor (`ctx.group_manager`) e Gerente do Estudo (`ctx.study_manager`). As jornadas usam o template 1, o `bracvam_user` e os passos de `tests/integration/journeys/sample_steps.py`, como as jornadas da Spec 055; `complete_study_team` designa um especialista só (`team.adhoc`), e a jornada designa o segundo com `designate(..., 'adhoc_evaluator')` como BraCVAM, antes da homologação.

**Sorteio dos rótulos**: todo teste que confere número de rótulo troca `adhoc_evaluation_service._shuffle` por uma ordem fixa com `monkeypatch` (helper `fixed_label_order`, T013). Nenhum teste depende do sorteio real.

**Anexos nos testes**: todo teste que grava arquivo usa `monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))`.

**"Nada gravado"**, nas tarefas abaixo: mesmas linhas de `adhoc_opinions`, `blind_labels`, `artifacts`, `audit_events` e `alerts` do processo antes e depois da chamada, e o mesmo `status` da atividade e da execução de `adhoc_evaluation`, conferidos no banco com comentário (helper `evaluation_snapshot`, T013).

**"Cego"**, nas tarefas abaixo: o corpo da resposta, serializado, não contém nenhum id nem nome de laboratório do processo, nenhum código cego, id de substância, `chemical_name`, `cas_number`, lote, `reference_classification`, `sds_artifact_id` nem nome do arquivo da SDS, nem id, nome, username ou e-mail do proponente ou do outro parecerista (helper `assert_blind`, T013).

**Fora dos testes, com motivo**:

- Designação noutro processo gravada entre a leitura da lista e a trava da desativação: caso aceito na research R9; a gestão encerra pela rota própria.
- Mudança de efetividade sem ação de alguém: para `adhoc_evaluator`, que não é cargo laboratorial, efetiva é designação ativa com conta ativa (`effective_assignment_clause`). Revogação e desativação são ações e estão cobertas (T070, T071, T097, T100).
- Nome do parecerista dentro do PDF: o sistema não lê o conteúdo do arquivo (spec, Edge Cases).
- Coluna do template desativada depois dos resultados: o template trava quando a Etapa 3 começa (Spec 042), então o caso não acontece.

## Phase 1: Setup

**Purpose**: confirmar a base empilhada.

- [X] T001 Confirmar que `be98921` é ancestral de `HEAD` (`git merge-base --is-ancestor be98921 HEAD`) e que `poetry run alembic heads` devolve só `1843c029a03e (head)`; rodar `poe test` e anotar total e resultado na seção Notas de execução no fim de `specs/056-adhoc-evaluation/tasks.md`

---

## Phase 2: Foundational

**Purpose**: fase 4, matriz, tabelas e factory que as quatro histórias usam.

**⚠️ CRITICAL**: nenhuma história começa antes desta fase.

### Testes da fundação

- [X] T002 [P] Criar `tests/integration/bootstrap/test_template_phase_4.py` com `test_all_templates_share_the_same_phase_4`: os cinco YAMLs de `src/pivma/templates_data/` têm a fase `phase_4_evaluation_conclusion`, nome "Avaliação e Conclusão", `order_index: 4`, idêntica nos cinco
- [X] T003 [P] No mesmo arquivo, `test_phase_4_declares_adhoc_evaluation`: no template 1, `adhoc_evaluation` tem `activity_type: adhoc_evaluation`, `assigned_role: adhoc_evaluator`, escopo de processo (sem `execution_scope` ou `process`), sem `form_template_key`, sem `sla_hours`, sem `custody` e dependência única de `results_upload` (`COMPLETED`, `ACTIVITY_COMPLETED`)
- [X] T004 [P] No mesmo arquivo, `test_access_matrix_grants_adhoc_evaluation`: `current_access_matrix().roles('adhoc_evaluation', 'edit')` é `{adhoc_evaluator}`; `roles(..., 'view')` é `{admin, bracvam, group_manager, study_manager, adhoc_evaluator}`; `roles(..., 'track')` contém todos os participantes; `sponsor`, `statistician` e `proponent` não estão em `view`
- [X] T005 [P] No mesmo arquivo, `test_phase_4_passes_execution_scope_validation` (parametrizado pelos cinco templates) e `test_new_process_starts_with_adhoc_evaluation_blocked`: processo novo do template 1 tem `adhoc_evaluation` `BLOCKED`, sem execução e sem tarefa
- [X] T006 [P] Criar `tests/integration/migrations/test_adhoc_evaluation_migration.py`, no padrão de `test_bench_closure_migration.py`: o upgrade cria `blind_labels` e `adhoc_opinions`; o banco recusa, um teste por restrição: `subject_type` fora de `laboratory`/`substance`; `number` 0; segundo rótulo ativo para o mesmo (processo, tipo, sujeito); segundo rótulo ativo com o mesmo (processo, tipo, número); `status` fora de `DRAFT`/`SUBMITTED`; `classification` fora de `favorable`/`unfavorable`/`needs_adjustments`; `justification` com 20.001 caracteres; `SUBMITTED` sem `classification`, sem `justification` ou sem `submitted_at` (um teste cada); segundo parecer ativo do mesmo parecerista na execução; dois pareceres ativos com o mesmo `evaluator_number` na execução; o banco aceita a repetição quando a linha anterior tem `deleted_at`; o downgrade remove as duas tabelas

### Implementação da fundação

- [X] T007 Nos cinco YAMLs de `src/pivma/templates_data/` (`01_pre_validated_method.yaml` a `05_test_short_form.yaml`), acrescentar depois da fase 3 a fase `phase_4_evaluation_conclusion` com a atividade `adhoc_evaluation` exatamente como em research R1; somar 1 à `version` de cada template (ler o valor atual de cada arquivo); acrescentar um comentário acima da fase citando a Spec 056 e a Etapa 4, e o parágrafo da fase 4 em `src/pivma/templates_data/README.md`
- [X] T008 Em `src/pivma/access_matrix.yaml`, acrescentar a linha `adhoc_evaluation` exatamente como em research R2, sob o comentário "Fase 4: avaliação do Comitê ad hoc", e subir `version` para 3
- [X] T009 Em `src/pivma/core/database/models.py`, acrescentar `BlindLabel` e `AdhocOpinion` (`AuditMixin`, `@table_registry.mapped_as_dataclass`) com as colunas de data-model.md: `subject_type` `String(16)` "`laboratory` ou `substance`"; `number` `Integer` "`>= 1`"; únicos parciais em `deleted_at IS NULL` (`process_instance_id`, `subject_type`, `subject_id`) e (`process_instance_id`, `subject_type`, `number`); `evaluator_number` "`>= 1`"; `status` "`DRAFT` ou `SUBMITTED`", padrão `DRAFT`; `classification` "nulo ou `favorable`, `unfavorable`, `needs_adjustments`"; `justification` `Text` "até 20.000 caracteres (`CHECK char_length`)"; `CHECK status <> 'SUBMITTED' OR (classification IS NOT NULL AND justification IS NOT NULL AND submitted_at IS NOT NULL)`; únicos parciais (`activity_run_id`, `evaluator_user_id`) e (`activity_run_id`, `evaluator_number`); FKs de data-model.md (`subject_id` sem FK)
- [X] T010 Criar a migração em `migrations/versions/<rev>_adhoc_evaluation.py` com `down_revision = '1843c029a03e'`, as duas tabelas, restrições e índices de T009 e o downgrade que as remove; conferir `poetry run alembic heads` com uma head só (depende de T009)
- [X] T011 Regenerar `tests/api/routers/data/access_matrix_characterization.json` (apagar e rodar `tests/api/routers/test_access_matrix_characterization.py` duas vezes) e conferir, com um script no scratchpad (fora do repositório), que a diferença para a versão anterior está só em entradas de `adhoc_evaluation`; anotar o resultado nas Notas de execução (depende de T007, T008)
- [X] T012 Rodar `poe test` e, para cada teste que falhar por causa da fase nova (contagem de fases ou atividades no andamento, por exemplo), ajustar só a asserção que mudou de verdade, com um comentário citando a Spec 056; listar cada teste ajustado e o motivo nas Notas de execução (depende de T007 a T011)
- [X] T013 Preparar a factory (depende de T007, T009):
  - em `tests/factories/sample_receipt_factory.py`, `receipt_process` ganha o parâmetro `template=RECEIPT_TEMPLATE`, repassado a `sample_process`; em `tests/factories/collection_template_factory.py`, `linked_process` ganha `template=RECEIPT_TEMPLATE` e o repassa; em `tests/factories/bench_closure_factory.py`, `results_process` e `disposal_process` ganham o mesmo parâmetro; os testes da Spec 055 continuam sem mudança;
  - criar `tests/factories/adhoc_evaluation_factory.py` com: `EVALUATION_TEMPLATE` (o `RECEIPT_TEMPLATE` mais a fase 4 copiada do template 1, com `order_index: 3`, porque o `RECEIPT_TEMPLATE` tem duas fases); `evaluation_process(session, *, lab_count=2, evaluator_count=2, open=True)`, que dá `adhoc_evaluator` a `evaluator_count` usuários novos e `group_manager` e `study_manager` com `grant_cargo` antes dos resultados e, com `open`, chama `disposal_process(template=EVALUATION_TEMPLATE)` para abrir a avaliação (sem `open`, para antes da confirmação do último laboratório); `fixed_label_order(monkeypatch, order)`; `save_opinion` (manda sempre os dois campos, porque o `PUT` substitui o rascunho inteiro), `attach_pdf`, `submit_opinion`, `close_evaluation` (chamadas à API com `ORIGIN`); `add_evaluator(session, ctx)`, que designa um parecerista novo com `grant_cargo`; `pdf_bytes()`; `evaluation_snapshot(session, process_id)`; `assert_blind(ctx, response, *, viewer)`, que aplica a definição de "Cego" do topo deste arquivo

**Checkpoint**: suíte verde com a fase 4, a matriz e as tabelas.

---

## Phase 3: User Story 1 - Parecerista avalia os dados mascarados e envia o parecer (Priority: P1) 🎯 MVP

**Goal**: a avaliação abre quando os resultados de todos os laboratórios se resolvem; o parecerista lê os dados mascarados e as métricas, salva o rascunho, anexa o PDF e envia.

**Independent Test**: com os resultados de dois laboratórios confirmados, o parecerista lê dados e métricas, salva, anexa, envia e recebe `409 adhoc_opinion_submitted` ao tentar editar.

### Tests for User Story 1

Unitários das métricas, em `tests/unit/test_adhoc_metrics.py` (`compute_metrics` sem banco):

- [X] T014 [P] [US1] Conjunto de referência calculado à mão (dois laboratórios, duas substâncias, uma coluna `decimal`, três réplicas cada): `n`, `mean`, `sd` amostral e `cv_percent` por laboratório e o bloco interlaboratorial (`laboratory_count`, média das médias, desvio das médias, CV) batem até a sexta casa (SC-005); os valores esperados ficam escritos no teste, com o cálculo num comentário
- [X] T015 [P] [US1] Uma medida só no laboratório: `n` 1, `mean` igual ao valor, `sd` e `cv_percent` `None`
- [X] T016 [P] [US1] Média zero: `cv_percent` `None` e `sd` calculado; média negativa: `cv_percent` usa o valor absoluto da média
- [X] T017 [P] [US1] Um laboratório só com a substância: interlaboratorial com `laboratory_count` 1, `sd` e `cv_percent` `None`
- [X] T018 [P] [US1] Célula vazia fica fora e `n` conta só os valores presentes; laboratório sem nenhum valor da coluna para a substância não aparece no bloco, e a entrada some se nenhum laboratório tiver valor
- [X] T019 [P] [US1] Coluna `integer` entra; colunas `text`, `date` e `select` não geram entrada
- [X] T020 [P] [US1] Substância ausente num laboratório: o interlaboratorial usa só os laboratórios que têm a substância
- [X] T021 [P] [US1] Ordem e arredondamento: entradas pela posição da coluna e pelo número da substância; laboratórios pelo número do rótulo; arredondamento a 6 casas com `ROUND_HALF_EVEN` (caso de empate escrito no teste)

Jornada:

- [X] T022 [US1] Jornada em `tests/integration/journeys/etapa_4_avaliacao_conclusao/test_adhoc_evaluation_journey.py` (Spec 056, US1; criar `__init__.py`), estado inicial como `_bancada_pronta` da jornada de resultados, com dois laboratórios e dois especialistas designados pelo BraCVAM: (1) os dois laboratórios enviam e confirmam os resultados pelas rotas da Spec 055; (2) o especialista A entra e vê a tarefa "Avaliação Independente do Comitê ad hoc" `READY` em `GET /tasks` e o alert `task_opened`; (3) consulta o estado e vê `open`; (4) lê a estrutura e vê as colunas e os rótulos "Laboratório Cego #1" e "#2", depois lê os dados com as substâncias rotuladas e os valores, com as respostas cegas; (5) lê as métricas da coluna numérica; (6) salva o rascunho só com a classificação e o lê de volta; (7) salva a classificação e a justificativa juntas e anexa o PDF; (8) envia e vê `submitted`; (9) tenta editar e recebe `409 adhoc_opinion_submitted`; (10) o especialista B entra e não vê nada do parecer de A

Contrato, em `tests/api/routers/test_adhoc_evaluation_dataset.py`:

- [X] T023 [P] [US1] Estado: com um laboratório ainda sem resultado (`evaluation_process(open=False)`), `GET /adhoc-evaluation` como parecerista responde `200` com `status: blocked` e `run_number`, `opened_at` e `closed_at` nulos; depois da última confirmação, `status: open`, `run_number: 1`, `opened_at` preenchido e `closed_at` nulo; a resposta não tem campo de contagem
- [X] T024 [P] [US1] Abertura: a confirmação do primeiro laboratório não abre a avaliação; a do último põe a atividade e a fase 4 em `IN_PROGRESS`, cria uma tarefa `READY` com `assigned_role: adhoc_evaluator` e grava um alert `task_opened` para cada parecerista e nenhum para Grupo Gestor, Gerente do Estudo e laboratórios
- [X] T025 [P] [US1] Abertura com dispensa: com o laboratório B dispensado antes dos resultados, a confirmação de A abre a avaliação, e os dados trazem só um laboratório rotulado
- [X] T026 [P] [US1] Estrutura: `GET /adhoc-evaluation/structure` traz `columns` no schema `ResultsColumnPublic`, na ordem de `position`, e `laboratories` e `substances` com os rótulos em ordem crescente de número; a resposta é cega
- [X] T027 [P] [US1] Conteúdo das linhas: em `GET /adhoc-evaluation/dataset`, cada linha traz `laboratory`, `substance`, `experiment`, `replicate` e `values` com as chaves das colunas normalizadas (decimal com ponto, data `AAAA-MM-DD`, vazio `null`) e sem `codigo_amostra`; a resposta é cega
- [X] T028 [P] [US1] Execução vigente: com o laboratório A reaberto pela gestão em `results_upload` e depois dispensado, `dataset` não traz linhas de A, embora o envio `SUBMITTED` da execução substituída continue no banco (conferido com comentário)
- [X] T029 [P] [US1] Frasco reenviado (`resend=True` na factory): as linhas do código novo saem com o mesmo rótulo de substância das linhas do outro laboratório para a mesma substância
- [X] T030 [P] [US1] Ordenação: com dois laboratórios, duas substâncias, dois experimentos e duas réplicas, `data` vem por número do laboratório, número da substância, experimento e réplica, crescentes
- [X] T031 [P] [US1] Paginação: sem `per_page`, a página tem até 20 linhas; `per_page=1` devolve uma linha por página, `total_items` igual ao total de linhas confirmadas, `has_next` verdadeiro, e a segunda página traz a linha seguinte da ordem de T030; o envelope traz `filters_applied: {}` e `sort: {"by": "laboratory", "order": "asc"}`
- [X] T032 [P] [US1] `per_page=101` responde `422 validation_error`
- [X] T033 [P] [US1] Rótulos sorteados: com `fixed_label_order` invertendo a ordem de designação, o laboratório designado por último sai como "Laboratório Cego #1", e o mesmo vale para as substâncias; nenhum nome de laboratório aparece
- [X] T034 [P] [US1] Rótulos estáveis: os dois pareceristas e duas leituras seguidas recebem os mesmos rótulos; `blind_labels` tem uma linha por laboratório com resultado e por substância com resultado, e nenhuma para o laboratório dispensado sem resultado
- [X] T035 [P] [US1] Evento do sorteio: o primeiro acesso à estrutura grava um `ADHOC_LABELS_DRAWN` com `laboratory_count` e `substance_count`, sem ids no contexto; uma segunda leitura, de qualquer parecerista, não grava outro
- [X] T036 [P] [US1] Métricas pela API: `GET /adhoc-evaluation/metrics` traz `entries`, sem `data` nem `pagination`, com uma entrada por coluna numérica e substância, com os laboratórios rotulados, e os números de uma entrada batem com o cálculo de `compute_metrics` sobre as mesmas linhas; a resposta é cega

Contrato, em `tests/api/routers/test_adhoc_evaluation_opinion.py`:

- [X] T037 [P] [US1] `GET /adhoc-evaluation/opinion` sem nada salvo responde `404 not_found`
- [X] T038 [P] [US1] `PUT .../opinion` só com `classification` responde `200` com `status: draft`, `evaluator_number: 1` e `justification` nula, e grava um `ADHOC_OPINION_DRAFT_SAVED` com `opinion_id` e `evaluator_number`, sem classificação nem justificativa no contexto
- [X] T039 [P] [US1] Substituição inteira: depois de salvar os dois campos, um `PUT` só com `justification` mantém o número, deixa `classification` nula e grava um segundo `ADHOC_OPINION_DRAFT_SAVED`; um `PUT` com `justification: null` também a deixa nula
- [X] T040 [P] [US1] Auditoria do parecer próprio: `GET`, `PUT`, anexo e envio trazem `id`, `created_at`, `updated_at` e `created_by` e `updated_by` como `UserRef` do próprio parecerista
- [X] T041 [P] [US1] `PUT .../opinion` com campo desconhecido responde `422 validation_error`, com nada gravado
- [X] T042 [P] [US1] Número do parecerista: A salva primeiro e recebe `1`, B recebe `2`; novos salvamentos não mudam os números
- [X] T043 [P] [US1] `PUT` com `classification` fora da lista responde `422 validation_error`, com nada gravado
- [X] T044 [P] [US1] `PUT` com `justification` de 20.001 caracteres responde `422 validation_error`, com nada gravado; 20.000 caracteres responde `200`
- [X] T045 [P] [US1] `POST .../opinion/attachment` com PDF responde `200` com `attachment.filename` e `attachment.size`; grava `Artifact` com `key='adhoc_opinion_pdf'` e `metadata_payload` sem id de usuário, e o evento `ADHOC_OPINION_PDF_ATTACHED` com `opinion_id` e `artifact_id`
- [X] T046 [P] [US1] Segundo PDF substitui o primeiro: a resposta traz o novo, e o `Artifact` anterior fica `SUPERSEDED` e continua no banco
- [X] T047 [P] [US1] Anexo sem rascunho cria o rascunho com `classification` e `justification` nulas
- [X] T048 [P] [US1] Anexo `.docx` responde `422 extension_not_allowed`, com nada gravado
- [X] T049 [P] [US1] Anexo `.pdf` sem a assinatura `%PDF-` responde `422 invalid_opinion_file`, com nada gravado e o arquivo removido do disco
- [X] T050 [P] [US1] Anexo acima do limite (`ATTACHMENT_MAX_SIZE_MB` reduzido por `monkeypatch`) responde `413 file_too_large`, com nada gravado
- [X] T051 [P] [US1] Anexo vazio responde `400 empty_file`, com nada gravado
- [X] T052 [P] [US1] `GET .../opinion/attachment` devolve `application/pdf` com os mesmos bytes enviados e o nome original; sem parecer ou sem PDF, `404 not_found`
- [X] T053 [P] [US1] `POST .../opinion/submit` com rascunho completo responde `200` com `status: submitted` e `submitted_at`; grava `ADHOC_OPINION_SUBMITTED` com `opinion_id` e `evaluator_number` e sem classificação nem justificativa no contexto; com o outro parecerista pendente, a avaliação continua `open`
- [X] T054 [P] [US1] Envio sem rascunho responde `404 not_found`, com nada gravado
- [X] T055 [P] [US1] Envio sem `classification` responde `422 validation_error` com `fields` apontando `classification`, com nada gravado
- [X] T056 [P] [US1] Envio sem `justification` responde `422 validation_error` com `fields` apontando `justification`, com nada gravado
- [X] T057 [P] [US1] Envio com `justification` só de espaços responde `422 validation_error` com `fields` apontando `justification`, com nada gravado
- [X] T058 [P] [US1] Depois do envio, `PUT .../opinion`, `POST .../opinion/attachment` e `POST .../opinion/submit` respondem `409 adhoc_opinion_submitted` (um teste por rota), com nada gravado
- [X] T059 [P] [US1] Sessão por cookie sem `Origin` confiável recebe `403 invalid_origin` em `PUT .../opinion`, no anexo e no envio (um teste por rota)
- [X] T060 [P] [US1] Processo arquivado: `PUT .../opinion`, anexo e envio respondem `409 invalid_transition` (um teste por rota), com nada gravado

### Implementation for User Story 1

- [X] T061 [US1] Em `src/pivma/schemas.py`, acrescentar os schemas do contrato, com `extra='forbid'` nas entradas: `AdhocEvaluationStatePublic`; `AdhocStructurePublic` (`columns: list[ResultsColumnPublic]`, `laboratories`, `substances`); `AdhocDatasetRow` e `AdhocDatasetPage(ListPage[AdhocDatasetRow, NoFilters])`; `AdhocMetricLaboratory`, `AdhocMetricInterlaboratory`, `AdhocMetricEntry`, `AdhocMetricsReport` (`entries`); `AdhocOpinionUpdate` (`classification: Literal['favorable','unfavorable','needs_adjustments'] | None = None`, `justification: str | None = Field(None, max_length=20000)`); `AdhocAttachmentPublic`; `AdhocOpinionPublic` (`id`, campos do contrato, `created_at`, `updated_at`, `created_by` e `updated_by` como `UserRef`); rodar `tests/api/routers/test_response_conventions_openapi.py` sem acrescentar exceção em `ALLOWED` nem em `LIST_AUDIT_ALLOWED`
- [X] T062 [US1] Criar `src/pivma/core/adhoc_evaluation_service.py` com o acesso de research R5 (`_evaluator_run`, `_reader_run`, com a execução vigente definida pelo status da atividade: `BLOCKED` não tem execução vigente), `state`, `_shuffle` (sorteio com `secrets.SystemRandom().shuffle`, trocado nos testes), `ensure_labels` (research R3, com o evento `ADHOC_LABELS_DRAWN` quando cria rótulo), `structure` e `dataset` paginado (research R4); toda leitura da execução vigente filtra `deleted_at` de atividade, execução e envio de forma explícita
- [X] T063 [US1] No mesmo arquivo, `compute_metrics(rows, columns)` pura e `metrics`, como em research R8, com `Decimal`, `statistics.mean` e `statistics.stdev` e arredondamento `ROUND_HALF_EVEN` a 6 casas
- [X] T064 [US1] No mesmo arquivo, `get_own_opinion`, `save_draft`, `attach_pdf`, `own_pdf_file` e `submit_opinion`, como em research R6 e R7: toda escrita resolve primeiro o acesso (`404`, `403`; research R5), depois trava o processo (`_lock_process`), confere `ensure_process_mutable` e resolve de novo, sob a trava, o acesso, a execução e o parecer, na ordem de respostas do contrato; `save_draft` substitui os dois campos e grava `ADHOC_OPINION_DRAFT_SAVED`, `attach_pdf` grava `ADHOC_OPINION_PDF_ATTACHED` e `submit_opinion` grava `ADHOC_OPINION_SUBMITTED` (research R10); `submit_opinion` chama `maybe_close` (no início, uma função que não faz nada; a US4 a completa); erros com os códigos do contrato e mensagens sem valores enviados; sem commit
- [X] T065 [US1] Criar `src/pivma/routers/adhoc_evaluation.py` com as rotas de estado, estrutura, dados, métricas e parecer próprio do contrato (`CurrentUser`; `TrustedOrigin` nas escritas; `PageQuery` e `PerPageQuery` na listagem; commit no router) e incluí-lo em `src/pivma/__init__.py`

**Checkpoint**: US1 completa e testável sozinha.

---

## Phase 4: User Story 3 - Só o comitê ativo acessa a avaliação (Priority: P1)

**Goal**: as rotas do comitê respondem só a quem tem `adhoc_evaluator` efetivo; os demais recebem `404` ou `403`.

**Independent Test**: cada cargo do processo, um parecerista revogado, uma conta desativada e um usuário de fora chamam as rotas do comitê e recebem a recusa do contrato.

### Tests for User Story 3

Em `tests/api/routers/test_adhoc_evaluation_access.py`:

- [X] T066 [P] [US3] Jornada da US3 (Spec 056), descrita na docstring do módulo e percorrida pelo teste `test_so_o_comite_le_os_dados_mascarados`, com a troca de ator explícita: (1) o laboratório A tenta ler os dados mascarados e recebe `404`; (2) o Grupo Gestor tenta e recebe `403`; (3) o especialista lê os dados e recebe `200`
- [X] T067 [P] [US3] Cargos sem `view` na matriz, calculados no teste como os cargos de `current_access_matrix()` menos `roles('adhoc_evaluation', 'view')` (hoje `proponent`, `lead_laboratory`, `participating_laboratory`, `statistician`, `peer_reviewer`, `sample_selection_group`, `sponsor`, `collaborator`, `regulatory_observer`), mais o usuário sem cargo; parametrizado: `404 not_found` em `GET /adhoc-evaluation`, `/structure`, `/dataset` e `/metrics`
- [X] T068 [P] [US3] Os mesmos cargos: `404 not_found` em `GET`, `PUT`, anexo e envio do parecer próprio, com nada gravado
- [X] T069 [P] [US3] Admin, BraCVAM, Grupo Gestor e Gerente do Estudo (parametrizado): `403 forbidden` em `/structure`, `/dataset`, `/metrics` e nas quatro rotas do parecer próprio; `GET /adhoc-evaluation` responde `200`
- [X] T070 [P] [US3] Parecerista com rascunho salvo e designação revogada: `404 not_found` em todas as rotas do comitê, inclusive `GET .../opinion`, e o rascunho continua no banco
- [X] T071 [P] [US3] Parecerista com a conta desativada (`DELETE /users/{id}` como administrador): as rotas do comitê respondem `401 not_authenticated` (`get_current_user` filtra `deleted_at`), e nada é gravado
- [X] T072 [P] [US3] Avaliação bloqueada (`evaluation_process(open=False)`): `409 invalid_transition` em `/structure`, `/dataset`, `/metrics`, `GET`, `PUT`, anexo e envio do parecer próprio (um teste por rota), sem dados no corpo
- [X] T073 [P] [US3] Processo arquivado e usuário sem `view` (o Colaborador): `404 not_found`, e não `409`, em `PUT .../opinion`, anexo e envio (um teste por rota), com nada gravado

### Implementation for User Story 3

- [X] T074 [US3] Rodar os testes desta fase; se algum falhar, corrigir só em `_evaluator_run` e `_reader_run` de `src/pivma/core/adhoc_evaluation_service.py` e anotar a correção nas Notas de execução

**Checkpoint**: US1 e US3 testáveis sozinhas.

---

## Phase 5: User Story 2 - Nada revela o laboratório nem os outros pareceres durante a avaliação (Priority: P1)

**Goal**: nenhuma rota que o parecerista alcança revela laboratório, substância real, proponente, outro parecerista ou o parecer de outro.

**Independent Test**: varredura das respostas de todas as rotas do parecerista, com dois laboratórios e dois pareceristas, sem nenhuma ocorrência proibida.

### Tests for User Story 2

- [X] T075 [US2] Em `tests/api/routers/test_adhoc_blinding_sweep.py` (docstring com a jornada da US2): com a avaliação aberta e o parecerista B com parecer enviado, o parecerista A chama `GET /processes`, `GET /processes/{id}`, `/progress`, `GET /tasks` (global e filtrado pelo processo), a linha do tempo (`per_page=100`), `/participants`, `GET /alerts` e todas as rotas de leitura da avaliação (estado, estrutura, dados, métricas e parecer próprio); cada resposta é cega; o teste lista as rotas numa constante, e uma rota nova de leitura de processo que o parecerista alcance entra nela
- [X] T076 [P] [US2] Em `tests/api/routers/test_adhoc_evaluation_timeline.py`: A não vê `ADHOC_OPINION_DRAFT_SAVED`, `ADHOC_OPINION_PDF_ATTACHED` nem `ADHOC_OPINION_SUBMITTED` de B na linha do tempo
- [X] T077 [P] [US2] No mesmo arquivo: A vê os próprios eventos de rascunho, anexo e envio
- [X] T078 [P] [US2] No mesmo arquivo: Grupo Gestor, Gerente do Estudo, Admin e BraCVAM veem os eventos de rascunho, anexo e envio dos dois pareceristas (parametrizado)
- [X] T079 [P] [US2] No mesmo arquivo: os contextos de `ADHOC_OPINION_DRAFT_SAVED`, `ADHOC_OPINION_PDF_ATTACHED` e `ADHOC_OPINION_SUBMITTED` não trazem laboratório, substância, classificação nem justificativa
- [X] T080 [P] [US2] No mesmo arquivo: `ADHOC_LABELS_DRAWN` aparece aos dois pareceristas e à gestão; ao parecerista que não abriu os dados primeiro, o evento chega sem a identidade do autor
- [X] T081 [P] [US2] Em `tests/api/routers/test_adhoc_evaluation_opinion.py`: antes do encerramento, a resposta de `GET /adhoc-evaluation` que A recebe é igual, byte a byte, antes e depois do envio de B, e `GET .../opinion` de A nunca traz dados de B
- [X] T082 [P] [US2] No mesmo arquivo: o alert `task_opened` de cada parecerista não traz nome de laboratório nos `params`
- [X] T083 [P] [US2] No mesmo arquivo: depois do envio de B, o item da tarefa da avaliação em `GET /tasks` de A e de B continua `READY` e igual ao de antes do envio

### Implementation for User Story 2

- [X] T084 [US2] Em `src/pivma/routers/processes.py`, `_visible_events`: esconder `ADHOC_OPINION_DRAFT_SAVED`, `ADHOC_OPINION_PDF_ATTACHED` e `ADHOC_OPINION_SUBMITTED` de quem tem `adhoc_evaluator` entre os cargos no processo, exceto quando `event.user_id` é o próprio usuário (research R10); constante com os três tipos no topo do módulo, ao lado de `LABORATORY_WAIVED_EVENT`
- [X] T085 [US2] Para cada vazamento que T075 encontrar numa rota existente (e, na US4, a T119), corrigir a rota de origem e acrescentar um teste de regressão com o nome da rota em `tests/api/routers/test_adhoc_blinding_sweep.py`; listar cada vazamento e a correção nas Notas de execução (ou "nenhum vazamento")

**Checkpoint**: US1, US3 e US2 testáveis sozinhas.

---

## Phase 6: User Story 4 - A avaliação encerra e os pareceres ficam disponíveis (Priority: P2)

**Goal**: encerramento automático e pela gestão, acompanhamento sem conteúdo, leitura dos pareceres depois do encerramento.

**Independent Test**: com dois pareceristas, o primeiro envio mantém a avaliação aberta, o segundo a encerra com o alert, e a gestão e os pareceristas leem os pareceres conforme a regra.

### Tests for User Story 4

- [X] T086 [US4] Jornada em `tests/integration/journeys/etapa_4_avaliacao_conclusao/test_adhoc_closure_journey.py` (Spec 056, US4), estado inicial da jornada da US1 com os resultados confirmados: (1) o especialista A envia o parecer; (2) o Grupo Gestor consulta o acompanhamento e vê A `submitted` e B `not_started`, sem conteúdo; (3) tenta ler os pareceres e recebe `409 adhoc_evaluation_in_progress`; (4) B salva, anexa o PDF e envia; (5) o Grupo Gestor vê o alert `adhoc_evaluation_closed`, o estado `closed` e `ADHOC_EVALUATION_CLOSED` na linha do tempo; (6) lê os dois pareceres com o nome de cada especialista e baixa o PDF de B; (7) A entra e lê o próprio parecer como seu e o de B como "Parecerista #2", sem nome; (8) A tenta editar e recebe `409 adhoc_evaluation_closed`

Acompanhamento, em `tests/api/routers/test_adhoc_evaluation_closure.py`:

- [X] T087 [P] [US4] `GET /adhoc-evaluation/evaluators` com a avaliação aberta: cada parecerista com `evaluator` (`UserRef`: `id`, `username`, `full_name`), `status` (`not_started`, `draft` e `submitted`, um parecerista em cada estado), `submitted_at` só no enviado e `active: true`; nenhum item tem `classification`, `justification` nem `attachment`
- [X] T088 [P] [US4] Ordenação por `full_name` crescente, com `full_name` vazio por último e desempate por `username`
- [X] T089 [P] [US4] Envelope e paginação do acompanhamento: `filters_applied: {}`, `sort: {"by": "full_name", "order": "asc"}`, `per_page=1`, `total_items` e segunda página
- [X] T090 [P] [US4] Parecerista que enviou e foi revogado aparece com `active: false`; o revogado sem envio some da lista
- [X] T091 [P] [US4] Com a avaliação bloqueada (`evaluation_process(open=False)`), `GET .../evaluators` e `POST .../close` respondem `409 invalid_transition` para o Grupo Gestor (um teste por rota)
- [X] T092 [P] [US4] Em `tests/api/routers/test_adhoc_evaluation_access.py`, parecerista nas rotas da gestão: `403 forbidden` em `GET /adhoc-evaluation/evaluators` e em `POST /adhoc-evaluation/close`

Encerramento automático, no mesmo arquivo:

- [X] T093 [P] [US4] Com um enviado e outro pendente, a avaliação continua `open` e nenhum `ADHOC_EVALUATION_CLOSED` é gravado
- [X] T094 [P] [US4] O último envio encerra na mesma resposta: atividade `COMPLETED`, execução com `completed_at`, tarefa `COMPLETED`, `ADHOC_EVALUATION_CLOSED` com `reason: all_submitted` e `submitted_count: 2`
- [X] T095 [P] [US4] O encerramento automático grava `adhoc_evaluation_closed` para o Grupo Gestor e o Gerente do Estudo, com `reason` e `submitted_count` nos `params`, e nenhum para pareceristas, laboratórios e proponente
- [X] T096 [P] [US4] O encerramento não grava nenhuma `Notification` (FR-026, conferido no banco com comentário)
- [X] T097 [P] [US4] Revogação do único pendente, com um enviado, encerra com `reason: all_submitted`; `DELETE /processes/{id}/participants/{assignment_id}` continua respondendo `204`; o Grupo Gestor que revogou não recebe o alert, e o Gerente do Estudo recebe
- [X] T098 [P] [US4] Revogação de um parecerista sem nenhum parecer enviado no processo mantém a avaliação `open`
- [X] T099 [P] [US4] Revogação de designação de outro cargo (o Colaborador) não muda a avaliação
- [X] T100 [P] [US4] Desativação da conta do único pendente (`DELETE /users/{id}` como administrador), com um enviado, encerra com `reason: all_submitted`; a rota continua respondendo `204`
- [X] T101 [P] [US4] Desativação de conta de quem não é parecerista não muda a avaliação
- [X] T102 [P] [US4] Parecerista novo com a avaliação aberta: com A enviado e B pendente, um terceiro designado com `add_evaluator` vê a tarefa `READY` e salva o rascunho; o envio de B não encerra a avaliação
- [X] T103 [P] [US4] Sem parecerista efetivo e sem parecer: a revogação dos dois pareceristas, sem nenhum envio, deixa a avaliação `open` e não grava `ADHOC_EVALUATION_CLOSED`

Encerramento pela gestão, no mesmo arquivo:

- [X] T104 [P] [US4] Grupo Gestor encerra com um enviado: `200` com `status: closed`; `ADHOC_EVALUATION_CLOSED` com `reason: closed_by_manager`; o rascunho do pendente continua `DRAFT`; o alert vai ao Gerente do Estudo e não ao Grupo Gestor
- [X] T105 [P] [US4] Admin e BraCVAM encerram (parametrizado), com `200`
- [X] T106 [P] [US4] Encerrar sem nenhum enviado responde `409 adhoc_opinion_missing`, com nada gravado
- [X] T107 [P] [US4] Grupo Gestor com conflito de interesse vigente recebe `403 forbidden`, com nada gravado
- [X] T108 [P] [US4] Gerente do Estudo recebe `403 forbidden` ao encerrar (não é gestão do processo), com nada gravado
- [X] T109 [P] [US4] Encerrar de novo responde `409 adhoc_evaluation_closed`
- [X] T110 [P] [US4] Encerrar sem `Origin` confiável responde `403 invalid_origin`; em processo arquivado, `409 invalid_transition`
- [X] T111 [P] [US4] Processo arquivado e usuário sem `view` (o Colaborador): `POST .../close` responde `404 not_found`, e não `409`, com nada gravado
- [X] T112 [P] [US4] Depois do encerramento, o pendente recebe `409 adhoc_evaluation_closed` em `PUT .../opinion`, anexo e envio (um teste por rota), com nada gravado

Leitura dos pareceres, no mesmo arquivo:

- [X] T113 [P] [US4] Antes do encerramento, `GET .../opinions` responde `409 adhoc_evaluation_in_progress` para a gestão e para o parecerista (dois testes), e o download pelo número também
- [X] T114 [P] [US4] Depois do encerramento, a gestão recebe só os pareceres enviados, por `evaluator_number`, cada um com `evaluator` (`UserRef`), `classification`, `justification`, `attachment` e `submitted_at`, sem campos de auditoria; o rascunho do pendente não aparece
- [X] T115 [P] [US4] O parecerista recebe os mesmos itens sem `evaluator` e sem `id`, com `is_mine: true` só no próprio; duas leituras seguidas trazem os mesmos números; o anexo de outro vem como `parecer-<n>.pdf` e o próprio com o nome original
- [X] T116 [P] [US4] Envelope e paginação de `GET .../opinions`: `filters_applied: {}`, `sort: {"by": "evaluator_number", "order": "asc"}`, `per_page=1`, `total_items` e segunda página
- [X] T117 [P] [US4] Download do PDF de outro pelo número depois do encerramento devolve os bytes enviados; número inexistente e parecer sem PDF respondem `404 not_found` (dois testes)
- [X] T118 [P] [US4] Parecerista designado depois do encerramento lê os dados e os pareceres e recebe `409 adhoc_evaluation_closed` ao salvar
- [X] T119 [US4] Em `tests/api/routers/test_adhoc_blinding_sweep.py`: a varredura da T075 depois do encerramento, incluindo `GET .../opinions` e o download do PDF de B pelo número; cada resposta é cega; um vazamento encontrado segue a regra da T085
- [X] T120 [P] [US4] `ADHOC_EVALUATION_CLOSED` aparece na linha do tempo dos pareceristas e da gestão, com contexto sem laboratório nem conteúdo de parecer

Reabertura dos resultados, no mesmo arquivo:

- [X] T121 [P] [US4] Com a avaliação aberta e um parecer enviado, a gestão reabre `results_upload` do laboratório A: a atividade volta a `BLOCKED`, a execução da avaliação fica `CANCELLED`, e o estado responde `blocked`
- [X] T122 [P] [US4] Depois de A confirmar de novo, abre a execução 2: `GET .../opinion` do parecerista responde `404`, os rótulos são os mesmos da execução 1, e o parecer da execução 1 continua no banco (conferido com comentário)
- [X] T123 [P] [US4] Reabertura depois do encerramento: a atividade volta a `BLOCKED`, o estado responde `blocked` com `run_number` nulo, e a execução encerrada continua `COMPLETED` no banco com os pareceres (conferido com comentário)
- [X] T124 [P] [US4] Com a avaliação reaberta depois do encerramento, `GET .../opinions`, `GET .../evaluators` e `GET .../opinion` respondem `409 invalid_transition` (um teste por rota)
- [X] T125 [P] [US4] Depois da nova confirmação, abre a execução 2: o estado responde `open` com `run_number: 2`, `GET .../opinion` responde `404`, e os rótulos são os mesmos da execução 1

Concorrência, em `tests/api/routers/test_adhoc_evaluation_concurrency.py`, com duas sessões como em `test_results_upload_concurrency.py`:

- [X] T126 [P] [US4] Os dois últimos envios simultâneos deixam os dois pareceres `SUBMITTED`, um `ADHOC_EVALUATION_CLOSED` e um alert por destinatário
- [X] T127 [P] [US4] Envio e encerramento pela gestão simultâneos terminam num de dois estados, conferidos no banco com comentário: envio primeiro (dois enviados, encerramento automático, o encerramento da gestão recebe `409 adhoc_evaluation_closed`) ou encerramento primeiro (um enviado, `closed_by_manager`, o envio recebe `409 adhoc_evaluation_closed`); nunca dois eventos de encerramento
- [X] T128 [P] [US4] Revogação do pendente e envio do pendente simultâneos deixam um único `ADHOC_EVALUATION_CLOSED`
- [X] T129 [P] [US4] Dois primeiros acessos simultâneos aos dados criam um rótulo por laboratório e por substância, sem número repetido, e um único `ADHOC_LABELS_DRAWN`
- [X] T130 [P] [US4] Desativação da conta do parecerista B e salvamento do rascunho de B simultâneos terminam sem deadlock nem `500`, num de dois estados conferidos no banco com comentário: rascunho gravado antes da desativação, ou desativação primeiro e o `PUT` com `401` ou `404` e nada gravado
- [X] T131 [P] [US4] Duas revogações simultâneas (`evaluation_process(evaluator_count=3)`, A enviado, a gestão revoga B e C ao mesmo tempo) terminam sem deadlock nem `500`, com as duas designações revogadas e um único `ADHOC_EVALUATION_CLOSED`

### Implementation for User Story 4

- [X] T132 [US4] Em `src/pivma/core/alert_service.py`, acrescentar `ADHOC_EVALUATION_CLOSED = 'adhoc_evaluation_closed'`
- [X] T133 [US4] Em `src/pivma/schemas.py`, acrescentar `AdhocEvaluatorProgressItem` e `AdhocEvaluatorProgressPage(ListPage[AdhocEvaluatorProgressItem, NoFilters])`, e os itens de parecer da gestão e do parecerista (`AdhocOpinionManagerItem`, `AdhocOpinionPeerItem`, sem campos de auditoria) com `AdhocOpinionManagerPage` e `AdhocOpinionPeerPage` (`ListPage[..., NoFilters]`), como no contrato; rodar de novo `tests/api/routers/test_response_conventions_openapi.py` sem exceção nova
- [X] T134 [US4] Em `src/pivma/core/adhoc_evaluation_service.py`, completar `maybe_close` e acrescentar `_close`, `close_by_manager`, `evaluator_progress`, `list_opinions` e `opinion_pdf_file`, como em research R9 e R11; `maybe_close(session, process, actor_id)` recebe o processo já travado; `_close` usa `_complete_activity_run` e `_advance_dependent_activities`, grava `ADHOC_EVALUATION_CLOSED` com o autor do encerramento e chama `alert_process`; sem commit
- [X] T135 [US4] Em `src/pivma/routers/adhoc_evaluation.py`, acrescentar as rotas de acompanhamento, encerramento, lista de pareceres e download pelo número
- [X] T136 [US4] Em `src/pivma/routers/process_participants.py`, na revogação de designação `adhoc_evaluator`: logo depois da autorização e antes de qualquer gravação, travar o processo com `_lock_process`; depois de gravar `revoked_at`, o evento e o alert, fazer `flush` e chamar `adhoc_evaluation_service.maybe_close`, antes do commit (research R9)
- [X] T137 [US4] Em `src/pivma/routers/users.py`, na desativação: antes do `with_for_update` da linha do usuário, travar com `_lock_process`, em ordem de id, os processos em que a conta tem designação ativa de `adhoc_evaluator`; depois de `ensure_administrator_remains`, chamar `maybe_close` em cada um, antes do commit (research R9)

**Checkpoint**: as quatro histórias completas.

---

## Phase 7: Polish & Cross-Cutting Concerns

- [X] T138 [P] Criar `manual/guias/avaliar-como-comite-ad-hoc.md` (parecerista e gestão: abertura, dados, métricas, parecer, encerramento, leitura) e incluí-lo na navegação de `mkdocs.yml`
- [X] T139 [P] Atualizar `manual/referencia/rotas.md`, `erros.md` (`adhoc_opinion_submitted`, `adhoc_evaluation_closed`, `adhoc_evaluation_in_progress`, `adhoc_opinion_missing`, `invalid_opinion_file`), `eventos.md` (cinco eventos e a regra de visibilidade), `matriz-de-acesso.md` (linha `adhoc_evaluation`) e `templates.md` (fase 4); confirmar que `listagens-e-referencias.md` não precisa de exceção nova
- [X] T140 [P] Atualizar `manual/explicacao/alertas.md` (`adhoc_evaluation_closed`), `modelo-de-processo.md` (fase 4 e encerramento), `amostras-cegas.md` (rótulos cegos na avaliação) e `escopo.md` (Etapa 4 parcial; RF050, RF051 e RF052)
- [X] T141 Revisar com a skill `stop-slop` toda a prosa nova do manual e de `docs/observacoes-e-pendencias.md`
- [X] T142 Conferir a tabela de rastreabilidade abaixo: cada FR e cada SC com o teste que o prova e o teste passando
- [X] T143 Rodar `poe lint`, `poe test` e `poe docs-build` e anotar total e resultado nas Notas de execução

---

## Rastreabilidade (requisito e critério de sucesso → testes)

| Requisito | Testes |
|---|---|
| FR-001 | T002, T003, T005 |
| FR-002 | T004, T011, T067, T069 |
| FR-003 | T022, T024, T025 |
| FR-004 | T033, T034, T035, T122, T129 |
| FR-005 | T026, T027, T028, T029, T030, T031, T032, T145, T154, T162 |
| FR-006 | T026, T027, T036, T075, T119, T082, T145, T154, T162 |
| FR-007 | T014, T019, T020, T021, T036 |
| FR-008 | T015, T016, T017, T018, T151 |
| FR-009 | T036, T122 |
| FR-010 | T038, T039, T040, T041, T042, T043, T044 |
| FR-011 | T045 a T052 |
| FR-012 | T053 a T057 |
| FR-013 | T058, T112 |
| FR-014 | T076, T081, T083, T149 |
| FR-015 | T066 a T071, T073, T111 |
| FR-016 | T072, T091, T123, T124 |
| FR-017 | T059, T060, T110 |
| FR-018 | T093, T094, T097 a T101, T102, T103 |
| FR-019 | T104 a T109 |
| FR-020 | T094, T095, T126 a T128, T130, T131 |
| FR-021 | T092, T087, T088, T089, T090 |
| FR-022 | T114, T115, T116, T117, T118, T150 |
| FR-023 | T113 |
| FR-024 | T121, T122, T123, T124, T125 |
| FR-025 | T076 a T079, T080, T120 |
| FR-026 | T095, T096 |
| FR-027 | T138 a T140, T143, T152 |
| FR-028 | T146, T147, T148, T155, T156, T157, T158, T159, T163, T164, T165, T168, T169, T170, T171, T174, T175 |
| SC-001 | T022, T086 |
| SC-002 | T075, T119 |
| SC-003 | T067, T068, T069 |
| SC-004 | T058, T112 |
| SC-005 | T014 |
| SC-006 | T126, T127 |
| SC-007 | T011 |

## Dependencies & Execution Order

- **Setup (T001)** → **Foundational (T002–T013)** → **US1 (T014–T065)** → **US3 (T066–T074)** e **US2 (T075–T085)**, em qualquer ordem entre si → **US4 (T086–T137)** → **Polish (T138–T143)**.
- Dentro de cada história, os testes vêm antes da implementação e devem falhar antes dela.
- T010 depende de T009; T011 de T007 e T008; T012 de T007 a T011; T013 de T007 e T009.
- T064 depende de T062; T065 de T061 a T064. T134 depende de T132 e T133; T135 de T134; T136 e T137 de T134.
- T085 depende de T075 rodando contra o código da US1. T092 e T119 ficam na US4 porque usam as rotas de gestão e o encerramento (T134, T135).

## Parallel Opportunities

- Fundação: T002 a T006 em paralelo (arquivos diferentes ou testes independentes no mesmo arquivo novo).
- US1: os unitários T014 a T021 em paralelo; os contratos T023 a T036 (`test_adhoc_evaluation_dataset.py`) e T037 a T060 (`test_adhoc_evaluation_opinion.py`) em dois fluxos paralelos.
- US3 e US2 podem correr em paralelo depois da US1.
- US4: acompanhamento, encerramento, leitura, reabertura e concorrência em fluxos paralelos de teste; a implementação T132 a T137 é sequencial.
- Polish: T138 a T140 em paralelo.

Exemplo de paralelismo na US1:

```text
Fluxo A: T014–T021 (tests/unit/test_adhoc_metrics.py)
Fluxo B: T023–T036 (tests/api/routers/test_adhoc_evaluation_dataset.py)
Fluxo C: T037–T060 (tests/api/routers/test_adhoc_evaluation_opinion.py)
```

## Implementation Strategy

1. **MVP**: Setup, Foundational e US1. O parecerista avalia e envia; a avaliação ainda não encerra (o `maybe_close` vazio de T064). Já dá para demonstrar com a varredura manual de cegamento.
2. **Segurança completa**: US3 e US2. Fecham os critérios de aceite da #32 sobre acesso e laboratório real.
3. **Encerramento**: US4. Libera a consolidação (#33).
4. **Polish**: manual, revisão de prosa e suíte completa.

## Notas de execução

- **T001**: `be98921` é ancestral de `HEAD`; `alembic heads` devolvia só `1843c029a03e (head)`. Referência antes da Spec 056 (`pytest -q --no-cov`): 2905 passaram, 1 pulado, em 17 min.
- **T010**: migração `64e10c070af7_adhoc_evaluation.py`, `down_revision = '1843c029a03e'`; `alembic heads` devolve só `64e10c070af7 (head)`.
- **T011**: referência regenerada (primeira execução falhou por falta do arquivo, como esperado; a segunda passou). O script do scratchpad comparou com a versão anterior: em cada um dos 15 cargos, `progress.phases` ganhou só a fase `phase_4_evaluation_conclusion` com `adhoc_evaluation` (`BLOCKED`); as fases anteriores, `tasks`, `participants` e `timeline` ficaram iguais.
- **T012**: a suíte com a fase 4 deu 8 falhas, todas da fase ou das versões novas. Ajustes, cada um com comentário citando a Spec 056:
  - `test_activity_type_extension.py`: o template 4 tem a fase 4 (`test_template_detail_declares_both_phases_with_activity_type`); `adhoc_evaluation` declara `activity_type` (`test_template_detail_defaults_activity_type_for_legacy_templates`); o template 4 está na versão 12 (`test_role_assignment_activities_unlock_on_triage_approval`).
  - `test_process_references.py` (dois testes): o template 1 está na versão 10.
  - `test_template_phase_2.py::test_bootstrap_publishes_new_versions_and_keeps_previous`: `NEW_VERSIONS` passou a 10, 10, 10 e 12.
  - `test_bench_closure_migration.py`: o teste da head única virou `test_follows_the_previous_revision`, que só confere o `down_revision`; a head única agora é conferida em `test_adhoc_evaluation_migration.py`.
  - `test_mkdocs_access_matrix.py`: a matriz está na versão 3.
  - Além disso, `test_alerts_security.py` ganhou `adhoc_evaluation_closed` em `ALLOWED_PARAMS` e um teste que percorre abertura e encerramento, para o tipo novo ficar sob o contrato de chaves fixas.
- **T013**: dois desvios do texto da tarefa. (1) Em `results_process`, o parâmetro chama `process_template`, porque `template` já é a variável local do template de coleta (`ctx.template`); `disposal_process` o recebe por `**options`. (2) `evaluation_process` abre a avaliação com `confirm_results` em cada laboratório, porque a confirmação dos resultados é o que conclui `results_upload`; passar por `disposal_process` exigiria a destinação, que a avaliação não espera. A confirmação ficou em `confirm_results`, que `disposal_process` também usa.
- **T061, T133**: `test_response_conventions_openapi.py` passa sem exceção nova em `ALLOWED` nem em `LIST_AUDIT_ALLOWED`.
- **T074**: os testes da US3 passaram sem correção em `_evaluator_run` e `_reader_run`. Os ajustes foram só nos testes: a revogação usa quem tem `process.participants.manage`, porque o template de teste não tem a atribuição da fase 2, e a desativação usa um administrador com todas as permissões administrativas, exigidas por `ensure_administrator_remains`.
- **T085**: nenhum vazamento. A varredura (13 rotas abertas e 15 depois do encerramento) recebeu conteúdo real em cada rota, conferido com uma sonda temporária, removida depois.
- **Concorrência (T126–T131)**: o arquivo passou seis vezes seguidas.
- **T139**: `rotas.md` e as tabelas de `matriz-de-acesso.md` são geradas no build e já trazem as rotas e a linha `adhoc_evaluation`; `listagens-e-referencias.md` não precisou de exceção.
- **T141**: prosa nova revisada com `stop-slop`; um "ou seja" cortado em `templates.md`.
- **T142**: cada FR e SC da tabela de rastreabilidade tem teste nos arquivos indicados, e todos passam na execução da T143.
- **T143**: `poe lint` sem erro; `poe test` com 3125 passaram e 1 pulado (18 min 24 s), cobertura total de 96%; `poe docs-build` (`mkdocs build --strict`) sem aviso. São 220 testes a mais que a referência da T001.

## Phase 8: Convergence

- [X] T144 Impedir que as leituras de estrutura, dados e métricas (`ensure_labels` em `src/pivma/core/adhoc_evaluation_service.py`) gravem `BlindLabel` e `ADHOC_LABELS_DRAWN` em processo encerrado, cancelado ou arquivado: com rótulo faltando nesse processo, responder `409 process_closed` sem gravar nada; cobrir com teste em `tests/api/routers/test_adhoc_evaluation_dataset.py` e registrar o erro em `manual/referencia/erros.md` per FR-017 e Constitution II (partial)

**Nota da T144**: o código do `409` ficou `invalid_transition`, não `process_closed`, porque `ensure_process_mutable` responde assim às escritas da avaliação em processo imutável (`test_writes_on_archived_process_are_refused`). Assim, a leitura e a escrita respondem igual. Com os rótulos já gravados, a leitura continua respondendo `200`. Testes em `tests/api/routers/test_adhoc_evaluation_dataset.py`; guia atualizado; `erros.md` já descrevia `invalid_transition` para processo terminal.

## Phase 9: Revisão do Codex

Quatro achados da revisão do Codex, com as decisões 16 a 19 de `docs/observacoes-e-pendencias.md` e a sessão 2026-12-09 da `spec.md`.

- [X] T145 [P] O parecerista não recebe as colunas `text`: `_columns` em `src/pivma/core/adhoc_evaluation_service.py` filtra `HIDDEN_COLUMN_TYPES`. Uma observação com o nome do laboratório não chega à estrutura nem aos dados (`test_structure_lists_columns_and_labels` e `test_rows_carry_labels_and_normalized_values` em `tests/api/routers/test_adhoc_evaluation_dataset.py`) per FR-005, FR-006
- [X] T146 [P] A designação de `adhoc_evaluator` a quem tem perfil Administrador ou BraCVAM responde `409 adhoc_evaluator_permission_conflict` e não grava nada (`test_global_profile_is_not_designated_evaluator` em `tests/api/routers/test_adhoc_evaluation_access.py`; `create_assignment` confere depois do `flush`) per FR-028
- [X] T147 [P] A concessão de Administrador ou BraCVAM a quem é parecerista em processo em andamento responde `409 adhoc_evaluator_permission_conflict`, e o perfil é concedido depois da revogação (`test_active_evaluator_does_not_receive_a_global_profile` e `test_global_profile_is_granted_once_the_designation_ends`; `grant_profile` em `src/pivma/routers/rbac.py`) per FR-028
- [X] T148 Designação e concessão simultâneas à mesma pessoa: uma responde `201`, a outra `409`, e só uma fica gravada (`test_designation_and_global_profile_never_both_land` em `tests/api/routers/test_adhoc_evaluation_concurrency.py`) per FR-028
- [X] T149 [P] O rascunho não recebe número, e os eventos de rascunho e envio trazem só `opinion_id`: o segundo parecerista vê `evaluator_number` nulo depois que o primeiro enviou (`test_number_stays_hidden_after_the_other_started` em `tests/api/routers/test_adhoc_evaluation_opinion.py`) per FR-014
- [X] T150 O encerramento sorteia o número de cada parecer enviado, e o rascunho de quem não enviou fica sem número (`test_closure_numbers_only_the_submitted_opinions` em `tests/api/routers/test_adhoc_evaluation_closure.py`; coluna `evaluator_number` anulável no modelo e na migração `64e10c070af7`) per FR-022
- [X] T151 [P] Decimal de 23 dígitos inteiros sai com seis casas, e a estatística acima de ~1,8 × 10³⁰⁸ volta nula sem derrubar o relatório (`test_large_decimal_keeps_six_places` e `test_statistic_past_the_float_range_is_null` em `tests/unit/test_adhoc_metrics.py`) per FR-007, FR-008
- [X] T152 Atualizar `spec.md`, `data-model.md`, o contrato, `docs/observacoes-e-pendencias.md` e o manual (guia do comitê, designação de participantes, usuários e acessos, erros e eventos) per FR-027
- [X] T153 Rodar `poe lint`, `poe test` e `poe docs-build`

**Nota da Phase 9**: os testes que dependiam do número por ordem de salvamento passaram a ler no banco o número sorteado (`opinion_number` em `tests/factories/adhoc_evaluation_factory.py`), porque o sorteio é aleatório e a rota do PDF recebe o número.

## Phase 10: Segunda revisão do Codex

Três brechas de cegamento da segunda revisão do Codex, com as decisões 20 e 21 de `docs/observacoes-e-pendencias.md` e a sessão 2026-12-09 da `spec.md`.

- [X] T154 [P] O parecerista não recebe as colunas `select`: `HIDDEN_COLUMN_TYPES` em `src/pivma/core/adhoc_evaluation_service.py` passa a `{'text', 'select'}`. Nem a chave, nem os rótulos de opção, nem o valor escolhido chegam à estrutura ou aos dados (`test_structure_lists_columns_and_labels` e `test_rows_carry_labels_and_normalized_values` em `tests/api/routers/test_adhoc_evaluation_dataset.py`) per FR-005, FR-006
- [X] T155 [P] A designação de `adhoc_evaluator` a quem tem perfil personalizado com `process.participants.manage` ou `triage.review` responde `409 adhoc_evaluator_permission_conflict` e não grava nada, e o perfil sem permissão não bloqueia (`test_custom_profile_with_permission_is_not_designated_evaluator` e `test_profile_without_permission_does_not_block_designation` em `tests/api/routers/test_adhoc_evaluation_access.py`; `ensure_without_permissions`) per FR-028
- [X] T156 [P] A concessão de perfil personalizado com permissão ao parecerista responde `409` (`test_active_evaluator_does_not_receive_a_custom_profile`), e a edição que dá permissão a um perfil do parecerista também, sem mudar as permissões (`test_profile_edit_does_not_give_permission_to_an_evaluator`; `grant_profile` e `update_profile` em `src/pivma/routers/rbac.py`) per FR-028
- [X] T157 Designação e edição de permissões simultâneas: uma passa, a outra responde `409`, e o parecerista não fica com permissão (`test_designation_and_profile_permission_never_both_land` em `tests/api/routers/test_adhoc_evaluation_concurrency.py`) per FR-028
- [X] T158 [P] O provisionamento não dá perfil ao parecerista: a conta inicial (`test_bootstrap_does_not_make_an_active_evaluator_administrator`), as contas de demonstração (`test_demo_accounts_skip_the_profile_of_an_active_evaluator`) e o comando do primeiro administrador (`test_admin_cli_refuses_an_active_evaluator`), por `may_receive_profile` em `src/pivma/bootstrap_system.py`, `src/pivma/bootstrap_demo_accounts.py` e `src/pivma/bootstrap_rbac.py` per FR-028
- [X] T159 [P] O parecerista que ganhou permissão por um caminho sem checagem recebe `409` na leitura dos dados e no salvamento do parecer, sem nada gravado (`test_evaluator_with_permission_is_refused_by_committee_routes`; `_evaluator` em `src/pivma/core/adhoc_evaluation_service.py`) per FR-028
- [X] T160 Atualizar `spec.md`, o contrato, `docs/observacoes-e-pendencias.md` e o manual (guia do comitê, designação de participantes, usuários e acessos e erros) per FR-027
- [X] T161 Rodar `poe lint`, `poe test` e `poe docs-build`

## Phase 11: Terceira revisão do Codex

Uma brecha de cegamento e um deadlock da terceira revisão do Codex, com a decisão 22 e o fim da decisão 21 de `docs/observacoes-e-pendencias.md`, e a sessão 2026-12-09 da `spec.md`.

- [X] T162 [P] O parecerista recebe as colunas como `coluna_n` e `Coluna #n`, pela ordem no template, na estrutura, nos dados e nas métricas: uma coluna chamada pelo nome da substância não chega a nenhuma das três rotas (`test_column_named_after_the_substance_does_not_reach_the_evaluator`, `test_structure_lists_columns_and_labels`, `test_rows_carry_labels_and_normalized_values` e `test_metrics_match_compute_metrics_over_the_same_rows` em `tests/api/routers/test_adhoc_evaluation_dataset.py`; `BlindColumn` e `_columns` em `src/pivma/core/adhoc_evaluation_service.py`) per FR-005, FR-006
- [X] T163 Conceder Administrador e desativar a mesma conta ao mesmo tempo termina sem `500`, em cinco rodadas (`test_admin_grant_and_deactivation_of_the_same_account_never_deadlock` em `tests/api/routers/test_adhoc_evaluation_concurrency.py`; `grant_profile` trava a conta antes do perfil) per FR-028
- [X] T164 Editar as permissões do Administrador e desativar quem o tem ao mesmo tempo termina sem `500` (`test_admin_permission_edit_and_holder_deactivation_never_deadlock`): a edição trava só o perfil, e a designação trava em `KEY SHARE` os perfis do usuário (`lock_held_profiles`), o que mantém `test_designation_and_profile_permission_never_both_land` per FR-028
- [X] T165 Renomear o código de erro para `adhoc_evaluator_permission_conflict` no serviço, nos testes, na `spec.md`, no `tasks.md` e no manual per FR-028
- [X] T166 Atualizar `spec.md`, o contrato, `docs/observacoes-e-pendencias.md` e o guia do comitê per FR-027
- [X] T167 Rodar `poe lint`, `poe test` e `poe docs-build`

## Phase 12: Quarta revisão do Codex

Um deadlock com a conta de quem concede e um teste que dependia da ordem das requisições, com o fim da decisão 21 de `docs/observacoes-e-pendencias.md` e a sessão 2026-12-09 da `spec.md`.

- [X] T168 Conceder Administrador enquanto outro administrador desativa quem concede termina sem `500`, em cinco rodadas; a concessão de quem já saiu responde `401` e não grava o perfil (`test_admin_grant_by_an_author_being_deactivated_never_deadlocks` em `tests/api/routers/test_adhoc_evaluation_concurrency.py`; `lock_accounts` em `src/pivma/dependencies.py` trava a conta alterada e a do autor, na ordem dos ids, antes do perfil) per FR-028
- [X] T169 Editar as permissões do Administrador enquanto outro administrador desativa o autor termina sem `500` (`test_admin_permission_edit_by_an_author_being_deactivated_never_deadlocks`); `update_profile`, `deactivate_profile` e `revoke_profile` travam o autor antes do perfil per FR-028
- [X] T170 Dois administradores que desativam um ao outro ao mesmo tempo: uma desativação passa e a outra responde `401` (`test_two_administrators_deactivating_each_other_never_deadlock`); `deactivate_user` trava as duas contas na ordem dos ids per FR-028
- [X] T171 As duas ordens da concessão e da desativação, uma depois da outra: desativação primeiro dá `409 inactive_entity` sem gravar o perfil, concessão primeiro mantém o perfil na conta desativada (`test_grant_to_an_account_deactivated_first_answers_inactive_entity` e `test_deactivation_after_the_grant_keeps_the_granted_profile`); `grant_profile` lê conta e perfil inativos per FR-028
- [X] T172 Atualizar `spec.md`, `docs/observacoes-e-pendencias.md` e o guia de usuários e acessos per FR-027
- [X] T173 Rodar `poe lint`, `poe test` e `poe docs-build`

## Phase 13: Quinta revisão do Codex

Um deadlock entre a revogação e a concessão do mesmo perfil e outro, achado na varredura, entre a edição de um perfil e a designação de quem tem esse perfil e o Administrador. Fim da decisão 21 de `docs/observacoes-e-pendencias.md` e sessão 2026-12-09 da `spec.md`.

- [X] T174 Revogar o Administrador de uma conta enquanto outro administrador o concede de novo à mesma conta termina sem `500`, em cinco rodadas; a revogação responde `204` e a concessão `201` ou `409`, e a conta tem o perfil só quando a concessão deu `201` (`test_admin_grant_and_revocation_of_the_same_account_never_deadlock` em `tests/api/routers/test_adhoc_evaluation_concurrency.py`; `lock_administrator_profile` em `src/pivma/core/authorization.py` trava o Administrador antes do vínculo em `revoke_profile`) per FR-028
- [X] T175 Designar parecerista quem tem o Administrador e outro perfil enquanto se editam as permissões desse outro perfil termina sem `500`: a edição responde `200` e a designação `409 adhoc_evaluator_permission_conflict` (`test_profile_edit_and_designation_of_an_administrator_never_deadlock`); `update_profile` e `deactivate_profile` travam o perfil e o Administrador na ordem dos ids per FR-028
- [X] T176 Atualizar `spec.md` e `docs/observacoes-e-pendencias.md` per FR-027
- [X] T177 Rodar `poe lint`, `poe test` e `poe docs-build`
