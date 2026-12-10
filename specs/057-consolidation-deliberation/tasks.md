# Tasks: Consolidação técnica e deliberação final

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/conclusion-api.md](contracts/conclusion-api.md), [quickstart.md](quickstart.md)

**Testes**: obrigatórios (AGENTS.md, constituição V, skill `testing-methodology`). Regras que valem para toda tarefa de teste:

- Teste antes do código. Rode o teste novo e confirme que ele falha pelo motivo esperado.
- Um comportamento por teste, com nome que diz o desfecho. Teste parametrizado só quando muda o dado, e não o comportamento.
- Confira o `code` do erro, nunca a mensagem. Leia o schema de entrada antes de montar a chamada.
- A jornada usa só a API pública, com a descrição na docstring, passos numerados e troca de ator explícita.
- Confira a suíte com `poetry run pytest`. O `poe test` devolve sucesso mesmo com teste falhando (`ignore_fail`).
- Sem horário real, ordem implícita ou rede: e-mail por substituto, anexos em `tmp_path` (`ATTACHMENTS_DIR`).
- **"Nada muda"**: `conclusion_snapshot` igual antes e depois (consolidação, pedidos, deliberação, artefatos, eventos, alerts e envios do processo, e o `status` do processo, das atividades e das execuções).
- **Concorrência**: conexões reais, como em `tests/api/routers/test_adhoc_evaluation_concurrency.py`. O teste confere o estado final no banco, e que nenhuma resposta é `500`. Um teste de deadlock só vale depois de falhar com `DeadlockDetected` sem a correção.

`[P]`: pode ser escrita em paralelo com as outras `[P]` da mesma seção.

**Fora do código desta spec**: o `stash@{0}` tem uma implementação descartada. Não usar como base.


---

## Phase 1: Setup

**Purpose**: confirmar o ponto de partida.

- [X] T001 Confirmar que `e4014af` é ancestral de `HEAD` e que `poetry run alembic heads` devolve só `64e10c070af7`; rodar `poe lint` e `poetry run pytest` e anotar o resultado em Notas de execução, no fim de `specs/057-consolidation-deliberation/tasks.md`

---

## Phase 2: Foundational

**Purpose**: atividades, matriz, tabelas e factory. Nenhuma história começa antes.


### Testes da fundação

- [X] T002 [P] Em `tests/integration/bootstrap/test_template_phase_4.py`, ajustar `test_phase_4_declares_adhoc_evaluation` para três atividades e criar o teste que confere, nas duas novas, ordem, `assigned_role`, `activity_type`, escopo de processo e dependências de research R1, iguais nos cinco templates
- [X] T003 [P] Em `tests/integration/bootstrap/test_template_phase_4.py`, teste da matriz: `technical_consolidation` e `final_deliberation` com os cargos exatos de `view` e `edit` de research R1, e os demais só em `track`
- [X] T004 [P] Em `tests/integration/bootstrap/test_template_phase_4.py`, teste: um processo novo do template 1 nasce com as duas atividades `BLOCKED`, sem execução nem tarefa
- [X] T005 [P] Em `tests/integration/bootstrap/test_template_phase_4.py`, teste: um processo criado na versão anterior do template continua sem as duas atividades depois do bootstrap da versão nova
- [X] T006 Criar `tests/integration/migrations/test_conclusion_migration.py` com o teste de ida: as três tabelas existem e são iguais aos modelos, e a head é única (tirar a checagem de head de `tests/integration/migrations/test_adhoc_evaluation_migration.py`)
- [X] T007 [P] Em `tests/integration/migrations/test_conclusion_migration.py`: o downgrade remove as três tabelas
- [X] T008 [P] Em `tests/integration/migrations/test_conclusion_migration.py`: o banco recusa `status` e `verdict` fora da lista (parametrizado)
- [X] T009 [P] Em `tests/integration/migrations/test_conclusion_migration.py`: o banco recusa consolidação `SUBMITTED` sem `divergences`, sem `limitations` ou sem `submitted_at` (parametrizado)
- [X] T010 [P] Em `tests/integration/migrations/test_conclusion_migration.py`: o banco recusa resposta sem data e data sem resposta (parametrizado)
- [X] T011 [P] Em `tests/integration/migrations/test_conclusion_migration.py`: o banco recusa a segunda consolidação ativa na execução e a segunda deliberação ativa no processo, e aceita a repetição quando a anterior tem `deleted_at` (parametrizado por tabela)
- [X] T012 [P] Em `tests/integration/migrations/test_conclusion_migration.py`: `is_public` nasce falso

### Implementação da fundação

- [X] T013 Nos cinco YAMLs de `src/pivma/templates_data/`, acrescentar as duas atividades (research R1) e somar 1 à `version`; atualizar `src/pivma/templates_data/README.md`
- [X] T014 Em `src/pivma/access_matrix.yaml`, acrescentar as duas linhas (research R1) e subir para `version: 4`
- [X] T015 Em `src/pivma/core/database/models.py`, criar `TechnicalConsolidation`, `ClarificationRequest` e `FinalDeliberation` com as colunas, `CHECK`s e índices de data-model.md (`status` "`DRAFT` ou `SUBMITTED`"; `verdict` "`validated`, `validated_with_restrictions` ou `not_validated`"; `is_public` "nasce `false`"; `recipient_user_id` sem FK para a designação)
- [X] T016 Criar a migração `migrations/versions/<rev>_conclusion.py` com `down_revision = '64e10c070af7'` e o downgrade (depende de T015)
- [X] T017 Em `src/pivma/core/adhoc_evaluation_service.py`, generalizar sem mudar comportamento: `_activity` recebe a chave; `_store_pdf` vira `store_pdf` com a chave do artefato e o código de erro; extrair a função que devolve os destinatários do alert de encerramento. Os testes da 056 passam sem alteração
- [X] T018 Regenerar `tests/api/routers/data/access_matrix_characterization.json` e conferir que só mudam as entradas das duas atividades
- [X] T019 Rodar `poetry run pytest` e ajustar só a asserção que mudou de verdade, com comentário "Spec 057": versões de template e da matriz em `tests/api/routers/test_process_references.py`, `tests/api/routers/test_activity_type_extension.py` e `tests/unit/test_mkdocs_access_matrix.py`; listar cada ajuste nas Notas de execução
- [X] T020 Criar `tests/factories/conclusion_factory.py` sobre `evaluation_process`: processo com a avaliação encerrada (pareceres iguais ou divergentes), com a consolidação enviada e com a deliberação aberta (amostras destinadas) ou registrada; um usuário por cargo da matriz, um de fora e um com conflito vigente; ações pela API com nome de ação; `conclusion_snapshot`

**Checkpoint**: suíte verde com a fase 4 completa.


---

## Phase 3: Pontos achados no planejamento

**Purpose**: investigar e corrigir os três pontos que o usuário pediu (spec, Clarifications; research R9). O item do RF061 vem antes da US3 porque a resposta pode mudá-la.


### Deadlock da desativação de contas (FR-016)

- [X] T021 Em `tests/api/routers/test_adhoc_evaluation_concurrency.py`, teste que reproduz: um administrador desativa o último parecerista pendente e outro administrador desativa alguém do Grupo Gestor, com as travas intercaladas de propósito (padrão `_hold_admin`). Sem a correção, falha com `DeadlockDetected`; com ela, as duas contas ficam inativas e a avaliação encerra uma vez
- [X] T022 [P] Em `tests/api/routers/test_adhoc_evaluation_concurrency.py`, a variação com alguém do cargo `study_manager` no lugar do Grupo Gestor
- [X] T023 [P] Em `tests/api/routers/test_adhoc_evaluation_concurrency.py`, teste: com a conta de quem desativa (o autor) travada em `FOR NO KEY UPDATE` por outra transação (como um `UPDATE` comum da conta), a desativação conclui sem esperar. Sem a correção ela espera, porque a trava emitida hoje é `FOR NO KEY UPDATE`
- [X] T024 Corrigir em `src/pivma/dependencies.py` (`lock_accounts` recebe contas extras; as que não são o alvo usam `with_for_update(read=True, key_share=True)`) e em `src/pivma/routers/users.py` (`deactivate_user` passa os destinatários do alert, lidos depois de `lock_evaluator_processes`); o `401` ao autor desativado continua. Depende de T021 e T017
- [X] T025 Rodar `tests/api/routers/test_rbac_concurrency.py`, `tests/api/routers/test_user_concurrency.py` e `tests/api/routers/test_adhoc_evaluation_concurrency.py` cinco vezes seguidas, sem falha (depende de T024)

### Deadlock do envio de e-mail (FR-017)

- [X] T026 Criar `tests/integration/database/test_notification_lock_order.py` com o teste que reproduz a exclusão: o worker (`process_next`) segura o e-mail de devolução num canal falso; a exclusão do processo começa e espera a trava (conferir em `pg_stat_activity`); o canal libera. Anotar nas Notas de execução se reproduz `DeadlockDetected`
- [X] T027 Em `tests/integration/database/test_notification_lock_order.py`, o mesmo teste com a revogação de um parecerista ad hoc e o e-mail de designação
- [X] T028 Se algum dos dois reproduzir, corrigir em `src/pivma/notifications/worker.py` conforme research R9: confirmar o resultado do envio e gravar o evento em outra transação. O caminho que não reproduzir fica registrado em `specs/057-consolidation-deliberation/research.md`; se nenhum reproduzir, não mudar o código (depende de T026 e T027)
- [X] T029 [P] Em `tests/integration/database/test_notification_lock_order.py`: a exclusão que vence primeiro cancela o e-mail, e o worker não o envia (depende de T028)
- [X] T030 [P] Em `tests/integration/database/test_notification_lock_order.py`: a revogação que vence primeiro cancela o e-mail de designação, e o worker não o envia (depende de T028)
- [X] T031 [P] Em `tests/integration/database/test_notification_lock_order.py`: falha temporária de entrega durante a exclusão não deixa e-mail pendente de processo excluído (depende de T028)
- [X] T032 [P] Em `tests/integration/database/test_notification_lock_order.py`: com outra transação segurando o processo, o envio fica `SENT` sem esperar por ela, e o evento é gravado quando ela termina. Só se a correção foi feita (depende de T028)
- [X] T033 [P] Em `tests/integration/notifications/test_notification_worker.py`: dois workers não pegam o mesmo envio (depende de T028)
- [X] T034 [P] Em `tests/integration/notifications/test_notification_worker.py`: um envio sem processo (redefinição de senha) sai e não grava evento (depende de T028)

### RF061: relatório final

- [X] T035 Investigar se o sistema deve gerar o relatório: comparar o RF061 em `docs/plano-de-trabalho-fase-ii.md`, a issue #34 e `docs/observacoes-e-pendencias.md`; levar ao usuário a diferença, o custo e uma recomendação. Sem resposta que mude o escopo, vale o envio do PDF (#34). Se a resposta for gerar, atualizar `spec.md`, `plan.md` e este arquivo antes da US3; registrar a decisão em `specs/057-consolidation-deliberation/spec.md`

**Checkpoint**: nenhum deadlock conhecido; escopo do relatório decidido.


---

## Phase 4: User Story 1 - Grupo Gestor consolida os pareceres (P1) 🎯 MVP

**Goal**: comparar os pareceres, salvar o rascunho e enviar a síntese.

**Independent Test**: com dois pareceres divergentes, abrir o painel, salvar, enviar e ler como BraCVAM.


### Testes da US1

- [X] T036 [US1] Jornada em `tests/integration/journeys/etapa_4_avaliacao_conclusao/test_consolidation_journey.py`: o último parecer encerra a avaliação; o Grupo Gestor vê a tarefa em `GET /tasks` e o alert; abre o painel e vê os dois votos com autor, a contagem e a divergência; salva o rascunho e o relê; o BraCVAM entra e não vê o rascunho; o Grupo Gestor envia, e a tarefa some; o BraCVAM lê a síntese; o Grupo Gestor tenta mudar e recebe `409 consolidation_submitted`
- [X] T037 [P] [US1] Em `tests/api/routers/test_consolidation.py`: painel com pareceres iguais: `divergent` falso e a contagem por classificação certa
- [X] T038 [P] [US1] Em `tests/api/routers/test_consolidation.py`: painel com a avaliação encerrada por um de três pareceristas: `submitted_count` 1 e `evaluator_count` 3, e a consolidação aceita gravar; parecerista que enviou e saiu continua na contagem
- [X] T039 [P] [US1] Em `tests/api/routers/test_consolidation.py`: painel antes do quórum: `reached` falso, sem pareceres nem laboratórios
- [X] T040 [P] [US1] Em `tests/api/routers/test_consolidation.py`: painel mostra o laboratório real de cada rótulo, e nenhum nome químico, CAS, id de substância ou código cego na resposta
- [X] T041 [P] [US1] Em `tests/api/routers/test_consolidation.py`: `PUT` antes do quórum: `409 quorum_not_reached` e nada muda
- [X] T042 [P] [US1] Em `tests/api/routers/test_consolidation.py`: envio antes do quórum: `409 quorum_not_reached` e nada muda
- [X] T043 [P] [US1] Em `tests/api/routers/test_consolidation.py`: `PUT` substitui os três textos juntos; campo omitido fica nulo; o segundo `PUT` não cria outra linha
- [X] T044 [P] [US1] Em `tests/api/routers/test_consolidation.py`: envio sem divergências, sem limitações, e sem as duas: `422 validation_error` com os `fields` que faltam, e nada muda (parametrizado)
- [X] T045 [P] [US1] Em `tests/api/routers/test_consolidation.py`: envio com divergências ou limitações só de espaços: `422` e nada muda (parametrizado)
- [X] T046 [P] [US1] Em `tests/api/routers/test_consolidation.py`: `PUT` com texto de 20.001 caracteres ou campo desconhecido: `422` e nada muda (parametrizado)
- [X] T047 [P] [US1] Em `tests/api/routers/test_consolidation.py`: envio sem pedidos complementares é aceito
- [X] T048 [P] [US1] Em `tests/api/routers/test_consolidation.py`: envio sem rascunho salvo: `422 validation_error`, e nada muda
- [X] T049 [P] [US1] Em `tests/api/routers/test_consolidation.py`: `PUT` e segundo envio depois do envio: `409 consolidation_submitted`, e nada muda
- [X] T050 [P] [US1] Em `tests/api/routers/test_consolidation.py`: reabrir os resultados de um laboratório depois do envio: estado `blocked`; resolvida de novo a avaliação, a execução nova começa vazia e a síntese antiga continua gravada
- [X] T051 [P] [US1] Em `tests/api/routers/test_consolidation.py`: `CONSOLIDATION_DRAFT_SAVED` e `CONSOLIDATION_SUBMITTED` na linha do tempo de quem vê a atividade, com `context_data` vazio; quem só acompanha não os vê
- [X] T052 [P] [US1] Em `tests/api/routers/test_consolidation.py`: processo arquivado ou cancelado: `PUT` e envio respondem `409 invalid_transition`
- [X] T053 [P] [US1] Em `tests/api/routers/test_conclusion_access.py`: leitura do painel, um caso por cargo da matriz: `200` a Admin, BraCVAM, Gerente do Estudo e Grupo Gestor; `404` aos demais e a quem é de fora; `401` sem sessão
- [X] T054 [P] [US1] Em `tests/api/routers/test_conclusion_access.py`: parecerista que também tem perfil Admin ou BraCVAM recebe `403` no painel, sem nenhum nome de laboratório
- [X] T055 [P] [US1] Em `tests/api/routers/test_conclusion_access.py`: `PUT` e envio, um caso por cargo: `403` a Admin, BraCVAM e Gerente do Estudo; `404` a quem não vê; nada muda
- [X] T056 [P] [US1] Em `tests/api/routers/test_conclusion_access.py`: Grupo Gestor com conflito vigente: `403` nas escritas da consolidação, e nada muda
- [X] T057 [P] [US1] Em `tests/api/routers/test_conclusion_access.py`: Grupo Gestor com a designação revogada: `404` nas escritas da consolidação, e nada muda
- [X] T058 [P] [US1] Em `tests/api/routers/test_conclusion_access.py`: rascunho de um integrante aparece a outro do Grupo Gestor, e `consolidation` é nulo para Admin, BraCVAM e Gerente do Estudo até o envio
- [X] T059 [P] [US1] Em `tests/api/routers/test_conclusion_access.py`: escrita sem origem confiável: `403 invalid_origin`, e nada muda
- [X] T060 [P] [US1] Em `tests/api/routers/test_conclusion_concurrency.py`: rascunho e envio simultâneos: ou o rascunho vale antes, ou recebe `409`; a síntese enviada nunca muda depois
- [X] T061 [P] [US1] Em `tests/api/routers/test_conclusion_concurrency.py`: dois primeiros rascunhos simultâneos: uma linha só, e nenhum `500`
- [X] T062 [P] [US1] Em `tests/api/routers/test_conclusion_concurrency.py`: dois envios simultâneos: um `200`, um `409`, e um evento de envio
- [X] T063 [P] [US1] Em `tests/api/routers/test_conclusion_concurrency.py`: última destinação de amostras com o envio da consolidação: a deliberação abre uma vez, com uma execução e uma tarefa
- [X] T064 [P] [US1] Em `tests/api/routers/test_conclusion_concurrency.py`: envio com a reabertura de resultados: ou os dois valem e a consolidação fica bloqueada, ou o envio recebe `409`
- [X] T065 [P] [US1] Em `tests/api/routers/test_conclusion_concurrency.py`: envio com a revogação da designação de quem envia: estado final coerente, sem `500`

### Implementação da US1

- [X] T066 [US1] Criar `src/pivma/core/consolidation_service.py` com painel (research R6), rascunho e envio, seguindo a ordem de travas de research R9: acesso, `_lock_process`, acesso e execução conferidos de novo, escrita. O envio conclui a execução com `_complete_activity_run` e avança as dependentes
- [X] T067 [US1] Criar os schemas em `src/pivma/schemas.py` e as rotas de consolidação do contrato em `src/pivma/routers/consolidation.py`, e registrar em `src/pivma/__init__.py` (depende de T066)

**Checkpoint**: a US1 funciona sozinha.


---

## Phase 5: User Story 3 - Deliberação final encerra o processo (P1)

**Goal**: registrar o veredito com o PDF, encerrar o processo e avisar os participantes.

**Independent Test**: deliberar com PDF e conferir processo encerrado, veredito na listagem, alert e download por um laboratório.


### Testes da US3

- [X] T068 [US3] Jornada em `tests/integration/journeys/etapa_4_avaliacao_conclusao/test_deliberation_journey.py`: o BraCVAM vê a tarefa; tenta sem PDF e é recusado; envia com PDF; a tarefa some, o processo aparece `CLOSED` com o veredito na listagem e as fases concluídas no andamento; um laboratório entra, vê o alert, lê o resultado sem o nome de quem deliberou e baixa o relatório; quem deliberou não tem alert
- [X] T069 [P] [US3] Em `tests/api/routers/test_deliberation.py`: cada um dos três vereditos, por BraCVAM e por Grupo Gestor: `201` e o valor gravado (parametrizado)
- [X] T070 [P] [US3] Em `tests/api/routers/test_deliberation.py`: sem veredito, justificativa, recomendações ou relatório, um caso cada: `422` e nada muda
- [X] T071 [P] [US3] Em `tests/api/routers/test_deliberation.py`: veredito desconhecido: `422` e nada muda
- [X] T072 [P] [US3] Em `tests/api/routers/test_deliberation.py`: justificativa ou recomendações com um texto em branco, só com espaços ou com 20.001 caracteres: `422` e nada muda (parametrizado)
- [X] T073 [P] [US3] Em `tests/api/routers/test_deliberation.py`: relatório com outra extensão, `422 extension_not_allowed`: nada muda no banco e nenhum arquivo sobra no disco
- [X] T074 [P] [US3] Em `tests/api/routers/test_deliberation.py`: relatório `.pdf` sem a assinatura `%PDF-`, `422 invalid_report_file`: nada muda no banco e nenhum arquivo sobra no disco
- [X] T075 [P] [US3] Em `tests/api/routers/test_deliberation.py`: relatório vazio, `400`: nada muda no banco e nenhum arquivo sobra no disco
- [X] T076 [P] [US3] Em `tests/api/routers/test_deliberation.py`: relatório acima do limite, `413`: nada muda no banco e nenhum arquivo sobra no disco
- [X] T077 [P] [US3] Em `tests/api/routers/test_deliberation.py`: antes da consolidação enviada: `409 invalid_transition` e nada muda, nem arquivo no disco
- [X] T078 [P] [US3] Em `tests/api/routers/test_deliberation.py`: consolidação enviada e um laboratório sem destinação: `409 invalid_transition`; depois da última destinação, aceita
- [X] T079 [P] [US3] Em `tests/api/routers/test_deliberation.py`: laboratório dispensado segura a abertura até confirmar a destinação (inventário vazio, `items: []`), e então abre
- [X] T080 [P] [US3] Em `tests/api/routers/test_deliberation.py`: segunda deliberação: `409`, e a primeira não muda
- [X] T081 [P] [US3] Em `tests/api/routers/test_deliberation.py`: encerramento: processo `CLOSED` com `closed_at`, fases `COMPLETED`, nenhuma execução nem tarefa aberta, `closure_reason` fixo e sem a justificativa
- [X] T082 [P] [US3] Em `tests/api/routers/test_deliberation.py`: problema de recebimento aberto de laboratório dispensado: a execução é cancelada e a tarefa some
- [X] T083 [P] [US3] Em `tests/api/routers/test_deliberation.py`: depois de encerrado, as escritas do estudo respondem `409`: reabrir resultados, consolidar e excluir (parametrizado)
- [X] T084 [P] [US3] Em `tests/api/routers/test_deliberation.py`: arquivar depois mantém `verdict` em `GET /processes/{id}`
- [X] T085 [P] [US3] Em `tests/api/routers/test_deliberation.py`: método nasce não publicado, e enviar `is_public` no formulário não o publica
- [X] T086 [P] [US3] Em `tests/api/routers/test_deliberation.py`: relatório baixado é idêntico ao enviado, com nome padronizado e sem o nome original do arquivo
- [X] T087 [P] [US3] Em `tests/api/routers/test_deliberation.py`: `FINAL_DELIBERATION_RECORDED` só com `verdict`, visível a quem vê a atividade
- [X] T088 [P] [US3] Em `tests/api/routers/test_deliberation.py`: reabertura antes de deliberar: estado `blocked` e `409`
- [X] T089 [P] [US3] Em `tests/api/routers/test_conclusion_access.py`: `POST` por cargo: `403` a Admin e Gerente do Estudo, `404` aos demais e a quem é de fora, `401` sem sessão; nada muda
- [X] T090 [P] [US3] Em `tests/api/routers/test_conclusion_access.py`: `POST` com conflito vigente: `403`, e nada muda (BraCVAM e Grupo Gestor)
- [X] T091 [P] [US3] Em `tests/api/routers/test_conclusion_access.py`: leitura antes do registro, um caso por cargo: `200` só a quem vê pela matriz, `404` aos demais
- [X] T092 [P] [US3] Em `tests/api/routers/test_conclusion_access.py`: relatório antes do registro: `404`
- [X] T093 [P] [US3] Em `tests/api/routers/test_conclusion_access.py`: leitura e relatório depois do registro: `200` a todo participante efetivo, inclusive o parecerista (parametrizado)
- [X] T094 [P] [US3] Em `tests/api/routers/test_conclusion_access.py`: leitura e relatório depois do registro: `404` a quem foi revogado, perdeu o vínculo com o laboratório ou é de fora (parametrizado)
- [X] T095 [P] [US3] Em `tests/api/routers/test_conclusion_access.py`: participante lê a deliberação e baixa o relatório com o processo arquivado
- [X] T096 [P] [US3] Em `tests/api/routers/test_conclusion_access.py`: `decided_by` vem preenchido a quem vê a atividade e nulo aos demais, também na linha do tempo
- [X] T097 [P] [US3] Em `tests/api/routers/test_listing_processes.py`: filtro `?verdict=`: só os processos com aquele veredito, `filters_applied` e `total_items` certos; valor inválido, `422`
- [X] T098 [P] [US3] Em `tests/api/routers/test_listing_processes.py`: `verdict` nulo, na listagem e no detalhe, sem deliberação
- [X] T099 [P] [US3] Em `tests/api/routers/test_listing_processes.py`: o filtro não mostra processo que a pessoa não vê
- [X] T100 [P] [US3] Em `tests/api/routers/test_listing_processes.py`: a listagem faz o mesmo número de consultas com um e com vários processos
- [X] T101 [P] [US3] Em `tests/api/routers/test_conclusion_notifications.py`: alert `final_deliberation_recorded` e e-mail a todos os efetivos, uma vez por pessoa, menos quem deliberou; revogado, convite pendente e conta desativada não recebem
- [X] T102 [P] [US3] Em `tests/api/routers/test_conclusion_notifications.py`: sem e-mail configurado, só os alerts; a deliberação conclui
- [X] T103 [P] [US3] Em `tests/api/routers/test_conclusion_notifications.py`: `params` do alert com as chaves exatas; o e-mail não traz justificativa, recomendações, autor nem anexo (também em `tests/api/routers/test_alerts_security.py`)
- [X] T104 [P] [US3] Em `tests/api/routers/test_deliberation.py`: falha no encerramento, nos avisos ou no commit desfaz tudo: sem alert, sem e-mail, processo aberto e sem arquivo no disco
- [X] T105 [P] [US3] Criar `tests/unit/notifications/test_final_deliberation_email_renderer.py`: assunto e corpo com código, título e resultado por extenso nos três vereditos; título com HTML sai escapado
- [X] T106 [P] [US3] Em `tests/api/routers/test_conclusion_concurrency.py`: duas deliberações simultâneas, de pessoas diferentes: um `201`, um `409`, uma linha, um evento e um alert por pessoa; o arquivo da que perdeu não fica no disco
- [X] T107 [P] [US3] Em `tests/api/routers/test_conclusion_concurrency.py`: deliberação com reabertura de resultados: uma vale; a outra recebe `409`
- [X] T108 [P] [US3] Em `tests/api/routers/test_conclusion_concurrency.py`: deliberação com exclusão do processo: uma vale; a outra recebe `409` ou `404`
- [X] T109 [P] [US3] Em `tests/api/routers/test_conclusion_concurrency.py`: deliberação com a revogação de quem delibera: ou vale, ou é recusada; sem `500`
- [X] T110 [P] [US3] Em `tests/api/routers/test_conclusion_concurrency.py`: deliberação com a desativação de um participante que receberia o alert: as duas concluem
- [X] T111 [P] [US3] Em `tests/api/routers/test_conclusion_concurrency.py`: deliberação com a desativação de quem delibera: estado final coerente, sem deadlock
- [X] T112 [P] [US3] Em `tests/api/routers/test_conclusion_concurrency.py`: deliberação com o worker enviando um e-mail do mesmo processo: os dois concluem
- [X] T113 [P] [US3] Em `tests/api/routers/test_conclusion_concurrency.py`: deliberação que vence uma nova designação: a designação recebe `409 process_closed`, e o processo encerrado não ganha participante
- [X] T114 [P] [US3] Em `tests/api/routers/test_conclusion_concurrency.py`: nova designação que vence a deliberação: a pessoa entra, recebe o alert, e a deliberação conclui
- [X] T115 [P] [US3] Em `tests/api/routers/test_conclusion_concurrency.py`: deliberação com o aceite de um convite: ou a pessoa entra antes e recebe o alert, ou o aceite é recusado

### Implementação da US3

- [X] T116 [US3] Em `src/pivma/core/participant_service.py`, `create_assignment` trava o processo em `FOR KEY SHARE` (`with_for_update(read=True, key_share=True)`, relendo o status) antes de gravar, e recusa processo encerrado com `409 process_closed`; vale para designação e convite, e as rotas de aceite e conversão de convite devolvem esse `409`, e não `500` (research R9)
- [X] T117 [US3] Em `src/pivma/core/alert_service.py` e `src/pivma/notifications/renderers.py`, criar o alert `final_deliberation_recorded` e o e-mail `final_deliberation_email` (data-model)
- [X] T118 [US3] Criar `src/pivma/core/deliberation_service.py` com estado, deliberação, encerramento (research R5), relatório e veredito em lote, na ordem de travas de research R9; em qualquer falha depois de gravar o PDF, remover o arquivo (depende de T117)
- [X] T119 [US3] Criar os schemas em `src/pivma/schemas.py` e as rotas do processo em `src/pivma/routers/deliberation.py`, e registrar em `src/pivma/__init__.py` (depende de T118)
- [X] T120 [US3] Em `src/pivma/routers/processes.py`, acrescentar `verdict` à listagem e ao detalhe, e o filtro (research R4) (depende de T118)

**Checkpoint**: o processo vai até o encerramento.


---

## Phase 6: User Story 2 - Grupo Gestor pede esclarecimento (P2)

**Goal**: perguntar a um participante e receber a resposta na plataforma.

**Independent Test**: pedir a um laboratório, responder como ele e ler como Grupo Gestor.


### Testes da US2

- [X] T121 [US2] Jornada em `tests/integration/journeys/etapa_4_avaliacao_conclusao/test_clarification_journey.py`: o Grupo Gestor pede a um laboratório; a pessoa entra, vê o alert, abre o pedido e responde; o Grupo Gestor vê o alert e lê a resposta; o outro laboratório entra e não vê nada
- [X] T122 [P] [US2] Em `tests/api/routers/test_clarifications.py`: `201` com o pedido `open` e as referências de pessoa completas
- [X] T123 [P] [US2] Em `tests/api/routers/test_clarifications.py`: destinatário parecerista, Revisor, quem pede, de fora, revogado ou inexistente: `422 invalid_recipient` e nada muda (parametrizado)
- [X] T124 [P] [US2] Em `tests/api/routers/test_clarifications.py`: mensagem vazia ou com 20.001 caracteres: `422` e nada muda (parametrizado)
- [X] T125 [P] [US2] Em `tests/api/routers/test_clarifications.py`: pedido antes do quórum: `409 quorum_not_reached` e nada muda
- [X] T126 [P] [US2] Em `tests/api/routers/test_clarifications.py`: pedido depois do envio da consolidação: `409 consolidation_submitted` e nada muda
- [X] T127 [P] [US2] Em `tests/api/routers/test_clarifications.py`: pedido depois da deliberação: `409` e nada muda
- [X] T128 [P] [US2] Em `tests/api/routers/test_clarifications.py`: resposta vazia ou com 20.001 caracteres: `422` e nada muda
- [X] T129 [P] [US2] Em `tests/api/routers/test_clarifications.py`: segunda resposta: `409 clarification_answered`, e a primeira não muda
- [X] T130 [P] [US2] Em `tests/api/routers/test_clarifications.py`: pedido pendente não impede o envio, e o estado vira `closed`
- [X] T131 [P] [US2] Em `tests/api/routers/test_clarifications.py`: responder pedido `closed`: `409 invalid_transition` e nada muda
- [X] T132 [P] [US2] Em `tests/api/routers/test_clarifications.py`: pedido de execução substituída por reabertura: `closed` e sem resposta; o respondido continua `answered`
- [X] T133 [P] [US2] Em `tests/api/routers/test_clarifications.py`: pedido de outro processo na URL: `404`
- [X] T134 [P] [US2] Em `tests/api/routers/test_clarifications.py`: listagem: mais recente primeiro, duas páginas, total e estado certos
- [X] T135 [P] [US2] Em `tests/api/routers/test_clarifications.py`: dois eventos com `clarification_id` e sem texto, visíveis só a quem vê a consolidação
- [X] T136 [P] [US2] Em `tests/api/routers/test_conclusion_access.py`: pedir, por cargo: `403` a quem só vê a consolidação, `404` aos demais; nada muda
- [X] T137 [P] [US2] Em `tests/api/routers/test_conclusion_access.py`: pedir com conflito vigente: `403` e nada muda
- [X] T138 [P] [US2] Em `tests/api/routers/test_conclusion_access.py`: cada participante lista só os próprios pedidos
- [X] T139 [P] [US2] Em `tests/api/routers/test_conclusion_access.py`: quem vê a consolidação lista todos os pedidos
- [X] T140 [P] [US2] Em `tests/api/routers/test_conclusion_access.py`: quem é de fora do processo recebe `404` na listagem de pedidos
- [X] T141 [P] [US2] Em `tests/api/routers/test_conclusion_access.py`: responder pedido alheio: `404`, inclusive para o Grupo Gestor e Admin (parametrizado)
- [X] T142 [P] [US2] Em `tests/api/routers/test_conclusion_access.py`: responder depois de ter a designação revogada: `404` e nada muda
- [X] T143 [P] [US2] Em `tests/api/routers/test_conclusion_notifications.py`: o pedido avisa só o destinatário, por alert e e-mail
- [X] T144 [P] [US2] Em `tests/api/routers/test_conclusion_notifications.py`: pedido sem e-mail configurado: só o alert, e o pedido é gravado
- [X] T145 [P] [US2] Em `tests/api/routers/test_conclusion_notifications.py`: a resposta avisa por alert todo o Grupo Gestor efetivo, e ninguém mais; sem e-mail
- [X] T146 [P] [US2] Em `tests/api/routers/test_conclusion_notifications.py`: o evento de envio do e-mail do pedido não aparece na linha do tempo a quem não vê a consolidação
- [X] T147 [P] [US2] Em `tests/api/routers/test_conclusion_notifications.py`: alerts e e-mail sem o texto do pedido, sem a resposta e sem quem pediu (também em `tests/api/routers/test_alerts_security.py`)
- [X] T148 [P] [US2] Criar `tests/unit/notifications/test_clarification_requested_email_renderer.py`: assunto e corpo com código e título; título com HTML sai escapado
- [X] T149 [P] [US2] Em `tests/api/routers/test_conclusion_concurrency.py`: duas respostas simultâneas: um `200`, um `409`, um evento e um alert por pessoa
- [X] T150 [P] [US2] Em `tests/api/routers/test_conclusion_concurrency.py`: resposta com o envio da consolidação: ou a resposta vale antes, ou recebe `409`
- [X] T151 [P] [US2] Em `tests/api/routers/test_conclusion_concurrency.py`: pedido com a revogação do destinatário: ou o pedido vale, ou recebe `422`; sem deadlock
- [X] T152 [P] [US2] Em `tests/api/routers/test_conclusion_concurrency.py`: pedido com a desativação da conta do destinatário: sem deadlock nem `500`

### Implementação da US2

- [X] T153 [US2] Criar os alerts `clarification_requested` e `clarification_answered` em `src/pivma/core/alert_service.py`, o e-mail em `src/pivma/notifications/renderers.py` e o sujeito em `PARTICIPANT_NOTIFICATION_SUBJECTS` de `src/pivma/routers/processes.py`
- [X] T154 [US2] Em `src/pivma/core/consolidation_service.py`, pedir, listar e responder, com as travas de research R9 e o destinatário conferido depois da trava (depende de T153)
- [X] T155 [US2] Schemas em `src/pivma/schemas.py` e as três rotas em `src/pivma/routers/consolidation.py` (depende de T154)

**Checkpoint**: a US2 funciona sobre a US1.


---

## Phase 7: User Story 4 - Consulta pública dos métodos (P2)

**Goal**: o BraCVAM publica, e qualquer pessoa consulta sem login.

**Independent Test**: publicar, consultar sem login, despublicar e conferir que sumiu.


### Testes da US4

- [X] T156 [US4] Jornada em `tests/integration/journeys/etapa_4_avaliacao_conclusao/test_public_methods_journey.py`: um visitante sem login não vê o método; o BraCVAM publica; o visitante vê o resultado e baixa o PDF; o Grupo Gestor tenta despublicar e recebe `403`; o BraCVAM despublica, e o método e o PDF somem
- [X] T157 [P] [US4] Em `tests/api/routers/test_public_methods.py`: resposta da lista com as chaves exatas do contrato, e sem id, pessoa, justificativa, laboratório ou substância no corpo
- [X] T158 [P] [US4] Em `tests/api/routers/test_public_methods.py`: método não publicado, processo aberto e código inexistente ficam fora da lista, e o relatório responde o mesmo `404` nos três casos
- [X] T159 [P] [US4] Em `tests/api/routers/test_public_methods.py`: filtro `verdict` na lista pública, e valor inválido responde `422`
- [X] T160 [P] [US4] Em `tests/api/routers/test_public_methods.py`: lista pública em ordem de `decided_at`, em duas páginas, com `total_items` só dos publicados
- [X] T161 [P] [US4] Em `tests/api/routers/test_public_methods.py`: o relatório sai como `relatorio-tecnico-final-<code>.pdf`, idêntico ao enviado
- [X] T162 [P] [US4] Em `tests/api/routers/test_public_methods.py`: sessão inválida ou expirada não impede a consulta
- [X] T163 [P] [US4] Em `tests/api/routers/test_public_methods.py`: método publicado continua público depois de arquivado o processo
- [X] T164 [P] [US4] Em `tests/api/routers/test_public_methods.py`: publicar antes da deliberação: `409 invalid_transition`
- [X] T165 [P] [US4] Em `tests/api/routers/test_public_methods.py`: publicar com corpo sem `is_public`: `422` e nada muda
- [X] T166 [P] [US4] Em `tests/api/routers/test_public_methods.py`: publicar o que já está publicado: `200`, sem evento repetido
- [X] T167 [P] [US4] Em `tests/api/routers/test_public_methods.py`: `FINAL_DELIBERATION_PUBLICATION_CHANGED` com `is_public`, a cada mudança
- [X] T168 [P] [US4] Em `tests/api/routers/test_public_methods.py`: as demais rotas do processo continuam `401` sem login, com o método publicado (parametrizado)
- [X] T169 [P] [US4] Em `tests/api/routers/test_conclusion_access.py`: publicar por cargo: `200` só ao BraCVAM, `403` a Admin, Gerente do Estudo e Grupo Gestor, `404` aos demais; nada muda
- [X] T170 [P] [US4] Em `tests/api/routers/test_conclusion_access.py`: BraCVAM com conflito vigente publica: `403` e nada muda
- [X] T171 [P] [US4] Em `tests/api/routers/test_conclusion_access.py`: publicar sem origem confiável: `403 invalid_origin` e nada muda
- [X] T172 [P] [US4] Em `tests/api/routers/test_conclusion_concurrency.py`: publicar e despublicar ao mesmo tempo: sem `500`, e o valor final é o do último evento
- [X] T173 [P] [US4] Em `tests/api/routers/test_conclusion_concurrency.py`: publicar e arquivar ao mesmo tempo: os dois concluem

### Implementação da US4

- [X] T174 [US4] Em `src/pivma/core/deliberation_service.py`, publicação (research R2: edição da atividade e depois o cargo `bracvam`, conferidos de novo após a trava) e consulta pública (R3)
- [X] T175 [US4] Schemas em `src/pivma/schemas.py`; rota de publicação e router público, sem `CurrentUser`, em `src/pivma/routers/deliberation.py`; registrar em `src/pivma/__init__.py` (depende de T174)

**Checkpoint**: as quatro histórias funcionam.


---

## Phase 8: Polish

**Purpose**: cegamento de ponta a ponta, documentação e verificação final.

- [X] T176 [P] Estender `tests/api/routers/test_adhoc_blinding_sweep.py` às rotas novas: o parecerista, antes e depois da deliberação, não encontra laboratório, substância nem identidade de outro parecerista
- [X] T177 [P] Conferir que `tests/api/routers/test_references_openapi.py`, `tests/api/routers/test_response_conventions_openapi.py` e `tests/api/routers/test_error_openapi.py` passam sem exceção nova
- [X] T178 [P] Manual: criar `manual/guias/concluir-a-avaliacao.md`, incluir em `mkdocs.yml` e `manual/guias/index.md`, e atualizar `manual/referencia/{erros,eventos,estados,templates}.md` e `manual/explicacao/{alertas,notificacoes,modelo-de-processo,autorizacao,escopo}.md` (em `autorizacao.md`, as rotas de consulta sem login); usar `stop-slop`
- [X] T179 [P] Registrar as decisões da Spec 057, com o motivo de cada uma, em `docs/observacoes-e-pendencias.md`
- [X] T180 Conferir os critérios de parada de `.agents/skills/testing-methodology/references/03-criterios-de-parada.md`: cada FR e SC com um teste que falha se a regra for removida; anotar a tabela FR → teste nas Notas de execução de `specs/057-consolidation-deliberation/tasks.md`
- [X] T181 Rodar `tests/api/routers/test_conclusion_concurrency.py` e os testes de concorrência da Fase 3 dez vezes seguidas, sem falha
- [X] T182 Rodar `poe lint`, `ruff format --check` nos arquivos alterados, `poetry run pytest`, `poe docs-build` e `poetry run alembic heads`, e anotar o resultado em `specs/057-consolidation-deliberation/tasks.md` (depende de T181)

---

## Cobertura dos requisitos

| Requisito | Testes |
|---|---|
| FR-001 | T002 a T005 |
| FR-002 | T003, T053, T089, T169 |
| FR-003, SC-001 | T036 a T040, T053 a T054, T176 |
| FR-004 | T055 a T058 |
| FR-005 | T044 a T045, T047, T049, T060 |
| FR-006 | T038, T041 a T042 |
| FR-007 | T123, T143 a T144 |
| FR-008 | T129 a T131, T138, T141, T145 |
| FR-009, SC-002 | T069 a T070, T072 a T076, T085 |
| FR-010 | T077 a T081, T106 |
| FR-011, SC-003 | T093 a T095, T101 |
| FR-012 | T097 a T100 |
| FR-013, SC-004 | T157 a T168 |
| FR-014 | T163 a T164, T169 a T170 |
| FR-015 | T051, T087, T135, T167 |
| FR-016, SC-005 | T021 a T023, T060 a T065, T106 a T115, T149 a T152, T172 a T173, T181 |
| FR-017 | T026 a T027, T029 a T034 |

## Dependencies

- Setup → Fundação → Fase 3 → histórias → Polish.
- **US1** depende só da Fundação. **US3** depende da US1 (a consolidação enviada abre a deliberação) e da decisão de T035. **US2** depende da US1, e o teste "pedido depois da deliberação" precisa também da US3. **US4** depende da US3.
- O código da US2 e o da US3 não dependem um do outro, mas os dois mexem em `schemas.py`, `alert_service.py`, `renderers.py`, `routers/processes.py` e nos testes `test_conclusion_access.py`, `test_conclusion_notifications.py` e `test_conclusion_concurrency.py`. Quem trabalha só faz uma de cada vez: US3 e depois US2.
- Em cada história: testes, depois serviço, depois rotas.

## Parallel Example

```text
US1: os testes de test_consolidation.py, test_conclusion_access.py e test_conclusion_concurrency.py
US3: os testes de test_deliberation.py, test_listing_processes.py e test_conclusion_notifications.py
US2: os testes de test_clarifications.py e os do e-mail
US4: os testes de test_public_methods.py
```

## Implementation Strategy

1. **MVP**: Fases 1 a 4. O Grupo Gestor já consolida.
2. US3 fecha o ciclo do processo.
3. US2 e US4 completam as issues #33 e #34.
4. Parar em cada checkpoint com a suíte verde antes de seguir.

## Notas de execução

- T079 contradizia a FR-010 e o código: `sample_disposal` é de custódia, e o laboratório dispensado também confirma a destinação, com inventário vazio. A tarefa foi corrigida.
- T021 a T034: os dois deadlocks se reproduziram em teste (`DeadlockDetected`) antes da correção.
- T001: suíte de base em `e4014af`: 3158 passaram, 1 pulado.
- T094: a plataforma não tem recusa de designação; o caso virou a perda do vínculo com o laboratório.
- T104: o teste ficou em `test_deliberation.py`, junto do caso que ele desfaz.
- T101: cada pessoa tem um cargo por processo (Spec 052), então "uma vez por pessoa" é conferido pela contagem.
- T181: na primeira rodada, a deliberação simultânea à desativação do autor falhou em nove de dez: a resposta era montada depois do commit e saía com erro, com o processo já encerrado. Corrigido em `deliberate`. Na segunda, dez de dez (52 testes cada).
- T182: suíte completa com 3441 passando, 1 pulado e 4 falhas, todas em `test_access_matrix_characterization.py` por um JSON de referência formatado por engano; com o JSON restaurado, os 4 passam. A suíte inteira não rodou de novo depois disso, porque só esse JSON mudou. `poe lint`, `ruff format --check`, `poe docs-build` e `alembic heads` (uma só) sem erro.

### FR → teste que falha se a regra sair

| Requisito | Teste |
|---|---|
| FR-001 | `test_template_phase_4.py` |
| FR-002 | `test_conclusion_access.py::test_only_the_group_manager_writes_the_consolidation`, `test_who_reads_the_consolidation`, `test_who_records_the_deliberation` |
| FR-003, SC-001 | `test_consolidation.py::test_panel_reveals_laboratories_and_not_substances`, `test_equal_opinions_do_not_diverge`; `test_adhoc_blinding_sweep.py::test_evaluator_reads_in_the_conclusion_reveal_nothing` |
| FR-004 | `test_conclusion_access.py::test_group_manager_in_conflict_does_not_write`, `test_draft_is_hidden_from_who_only_reads` |
| FR-005 | `test_consolidation.py::test_incomplete_draft_is_not_submitted`, `test_submitted_consolidation_never_changes` |
| FR-006 | `test_consolidation.py::test_one_opinion_of_three_reaches_the_quorum`, `test_write_before_the_quorum_is_refused` |
| FR-007 | `test_clarifications.py::test_invalid_recipient`; `test_conclusion_notifications.py::test_request_warns_only_the_recipient` |
| FR-008 | `test_conclusion_access.py::test_who_lists_the_clarifications`; `test_clarifications.py::test_second_answer_is_rejected`, `test_pending_request_does_not_hold_the_submission`; `test_conclusion_notifications.py::test_answer_warns_the_group_manager` |
| FR-009, SC-002 | `test_deliberation.py::test_every_field_is_required`, `test_method_is_born_unpublished` |
| FR-010 | `test_deliberation.py::test_opens_with_the_last_disposal`, `test_deliberation_closes_the_process`; `test_conclusion_concurrency.py::test_two_deliberations_record_once` |
| FR-011, SC-003 | `test_conclusion_notifications.py::test_deliberation_warns_each_participant_once`; `test_conclusion_access.py::test_every_participant_reads_the_deliberation` |
| FR-012 | `test_listing_processes.py` (filtro e campo `verdict`) |
| FR-013, SC-004 | `test_public_methods.py::test_method_shows_only_the_public_fields`, `test_what_is_not_published_does_not_exist` |
| FR-014 | `test_conclusion_access.py::test_only_bracvam_publishes`, `test_bracvam_in_conflict_does_not_publish`; `test_public_methods.py::test_archived_process_can_be_published` |
| FR-015 | `test_consolidation.py::test_consolidation_events_carry_no_text`; `test_clarifications.py::test_events_are_seen_by_who_sees_the_consolidation`; `test_deliberation.py::test_event_brings_only_the_verdict`; `test_public_methods.py::test_each_change_records_one_event` |
| FR-016, SC-005 | `test_conclusion_concurrency.py`; `test_adhoc_evaluation_concurrency.py::test_deactivating_evaluator_and_recipient_never_deadlock` |
| FR-017 | `test_notification_lock_order.py` |

## Phase 9: Convergence

- [X] T183 Em `tests/api/routers/test_public_methods.py`, testar que `GET /public/methods/%00/report`, sem login, responde o mesmo `404` de um código inexistente, e corrigir em `src/pivma/core/deliberation_service.py` ou `src/pivma/routers/deliberation.py`: hoje o caractere nulo chega ao PostgreSQL e vira erro interno per FR-013 e contracts/conclusion-api.md (partial)
- [X] T184 Em `tests/api/routers/test_consolidation.py`, `tests/api/routers/test_clarifications.py` e `tests/api/routers/test_deliberation.py`, testar que caractere nulo nos textos (consolidação, pedido, resposta, justificativa e recomendações) responde `422`, nada muda e nenhum PDF sobra no disco; corrigir em `src/pivma/schemas.py` (`ConclusionText` e `ConsolidationUpdate`): hoje a gravação vira erro interno per FR-005, FR-007, FR-008, FR-009 (partial)

## Phase 10: Revisão da implementação

- [X] T185 Testar, em `tests/api/routers/test_conclusion_concurrency.py`, que a revogação espera o encerramento e responde `409 process_closed`, que o laboratório revogado não é avisado da deliberação e que a revogação não entra em deadlock com o catálogo institucional
- [X] T186 Reler o status sob trava `FOR KEY SHARE` em `revoke_participant` (`src/pivma/routers/process_participants.py`) per research R9
- [X] T187 Testar, em `tests/api/routers/test_conclusion_notifications.py` e `tests/integration/notifications/test_notification_cancel.py`, que nenhum e-mail do processo sai depois da exclusão
- [X] T188 Cancelar, em `delete_process` (`src/pivma/core/process_engine.py`), todos os envios pendentes do processo per FR-017
- [X] T189 Testar, em `tests/api/routers/test_conclusion_concurrency.py`, que a declaração de conflito e a conclusão da atribuição de um cargo esperam o encerramento e respondem `409 process_closed`
- [X] T190 Reler o status sob trava `FOR KEY SHARE` em `declare_conflict` e `complete_participant_role` (`src/pivma/routers/process_participants.py`) per research R9
- [X] T191 Testar, em `tests/api/routers/test_conclusion_concurrency.py`, que o pedido de esclarecimento espera a desativação do destinatário e responde `422 invalid_recipient`, sem pedido, evento, alert nem e-mail, com e sem e-mail ligado
- [X] T192 Travar a conta do destinatário em `FOR KEY SHARE` antes de conferi-la em `request_clarification` (`src/pivma/core/consolidation_service.py`) per research R9
