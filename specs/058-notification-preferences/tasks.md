# Tasks: Preferências de notificação por categoria

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/notification-preferences-api.md](contracts/notification-preferences-api.md), [quickstart.md](quickstart.md)

**Testes**: obrigatórios (AGENTS.md, constituição V, skill `testing-methodology`). Regras para toda tarefa de teste:

- Teste antes do código. Rode e confirme que ele falha pelo motivo esperado. Os testes marcados **(proteção)** já passam quando são escritos: guardam um comportamento que a entrega não pode mudar.
- Um comportamento por teste, com nome que diz o desfecho. Parametrize só quando muda o dado.
- Confira o `code` do erro, nunca a mensagem.
- A jornada usa só a API pública, com a descrição na docstring, passos numerados e troca de ator explícita.
- E-mail pelo canal falso (`use_settings(email_settings())`), sem rede nem horário real.
- Rode `poetry run pytest`. O `poe test` devolve sucesso mesmo com teste falhando (`ignore_fail`).
- Teste de aviso suprimido tem sempre um segundo destinatário com a categoria ligada, que recebe. Sem ele, o teste passaria se ninguém recebesse.
- Concorrência com conexões reais e dados commitados, como em `tests/api/routers/test_alerts_concurrency.py`.

`[P]`: arquivo diferente das outras `[P]` da seção e sem dependência de tarefa incompleta.

---

## Phase 1: Setup

- [X] T001 Confirmar que `7e21dea` é ancestral de `HEAD` e que `poetry run alembic heads` devolve só `7c2e5a91d4b8`; rodar `poe lint` e `poetry run pytest` e anotar o resultado em Notas de execução, no fim de `specs/058-notification-preferences/tasks.md`

---

## Phase 2: Foundational

**Purpose**: tabela e categorias. Nenhuma história começa antes.

### Testes da fundação

- [X] T002 Criar `tests/integration/migrations/test_notification_preferences_migration.py` com o teste de ida: a tabela existe e é igual ao modelo, e a head é única (tirar a checagem de head de `tests/integration/migrations/test_conclusion_migration.py`)
- [X] T003 Em `tests/integration/migrations/test_notification_preferences_migration.py`: o downgrade remove a tabela
- [X] T004 Em `tests/integration/migrations/test_notification_preferences_migration.py`: o banco aceita `tasks`, `progress` e `bench` e recusa `assignments` e categoria inventada (parametrizado)
- [X] T005 Em `tests/integration/migrations/test_notification_preferences_migration.py`: o banco recusa a segunda linha ativa da mesma pessoa e categoria, e aceita a repetição quando a anterior tem `deleted_at`
- [X] T006 [P] Criar `tests/unit/core/test_alert_categories.py`: todo `kind` declarado em `alert_service` tem uma das quatro categorias, e o dicionário não tem `kind` a mais (FR-012, SC-006). Os `kind` são as constantes de texto do módulo, menos as `TARGET_*`

### Implementação da fundação

- [X] T007 Em `src/pivma/core/database/models.py`, criar `NotificationPreference` (`AuditMixin`) conforme data-model.md: `user_id` "FK `users.id`, obrigatório"; `category` `String(16)` com "`CHECK` em `tasks`, `progress`, `bench`"; `enabled` "obrigatório"; índice único parcial `uq_notification_preferences_active` em "(`user_id`, `category`) onde `deleted_at IS NULL`"
- [X] T008 Criar a migração `migrations/versions/<rev>_notification_preferences.py` com `down_revision = '7c2e5a91d4b8'` e o downgrade (depende de T007)
- [X] T009 [P] Criar `src/pivma/core/notification_preference_service.py` com as quatro categorias e, em `src/pivma/core/alert_service.py`, o dicionário `kind` → categoria com os 14 tipos de data-model.md. O serviço novo nunca importa `alert_service`, para não fechar um ciclo (research R3)
- [X] T010 Criar `tests/factories/notification_preference_factory.py`: `turn_off(session, user, *categories)`, que grava a preferência no banco para os testes focados

**Checkpoint**: suíte verde; nenhum comportamento mudou.

---

## Phase 3: User Story 1 - Desligar avisos que não interessam (P1)

**Goal**: a pessoa desliga uma categoria e deixa de receber os avisos dela.

**Independent Test**: duas pessoas do BraCVAM, uma desliga tarefas; a triagem abre, só a outra recebe o aviso, e as duas veem a tarefa.

### Testes da US1

- [X] T011 [P] [US1] Jornada em `tests/integration/journeys/etapa_1_submissao_triagem/test_notification_preferences_journey.py`, sobre `bootstrap_fresh_deploy`: a triadora desliga tarefas; o proponente envia a proposta; só a colega vê o aviso; as duas veem a triagem em `GET /tasks`; a triadora religa, não vê o aviso perdido e recebe o da proposta seguinte
- [X] T012 [P] [US1] Em `tests/integration/database/test_alert_service.py`: com a categoria desligada, o aviso não chega à pessoa e chega à outra (parametrizado pelos 9 `kind` que podem ser desligados)
- [X] T013 [US1] Em `tests/integration/database/test_alert_service.py` **(proteção)**: com as outras categorias desligadas, o aviso chega (parametrizado por uma amostra de cada categoria desligável)
- [X] T014 [US1] Em `tests/integration/database/test_alert_service.py` **(proteção)**: com uma preferência desligada e depois excluída logicamente, o aviso chega
- [X] T015 [US1] Em `tests/integration/database/test_alert_service.py`: com todos os destinatários desligados, `add_alerts` devolve lista vazia e não falha. Exceção à regra do segundo destinatário: o caso é justamente ninguém receber
- [X] T016 [P] [US1] Em `tests/integration/notifications/test_submission_returned_email.py`: de dois proponentes, o que desligou tarefas não recebe o e-mail de devolução, e o outro recebe
- [X] T017 [US1] Em `tests/integration/notifications/test_submission_returned_email.py` **(proteção)**: o e-mail que já estava na fila sai mesmo que a pessoa desligue tarefas depois
- [X] T018 [P] [US1] Em `tests/integration/notifications/test_sample_nonconformity_email.py`: de duas pessoas do Grupo de Seleção, a que desligou tarefas não recebe o e-mail, e a outra recebe
- [X] T019 [P] [US1] Em `tests/integration/notifications/test_sample_decision_email.py`: de duas pessoas do laboratório, a que desligou bancada não recebe o e-mail, e a outra recebe
- [X] T020 [US1] Em `tests/integration/notifications/test_sample_decision_email.py` **(proteção)**: quem desligou tarefas recebe o e-mail da decisão, que é de bancada
- [X] T021 [P] [US1] Criar `tests/api/routers/test_notification_preferences_router.py`: `PATCH` com uma categoria devolve `200` e os quatro itens do contrato, com a mudança aplicada e as demais iguais
- [X] T022 [US1] Em `tests/api/routers/test_notification_preferences_router.py`: `PATCH` muda duas categorias de uma vez
- [X] T023 [US1] Em `tests/api/routers/test_notification_preferences_router.py`: `{}` e `{"tasks": null}` não mudam nada (parametrizado)
- [X] T024 [US1] Em `tests/api/routers/test_notification_preferences_router.py`: `PATCH` com campo desconhecido ou valor não booleano (`"false"`, `0`) devolve `422 validation_error` (parametrizado)
- [X] T025 [US1] Em `tests/api/routers/test_notification_preferences_router.py`: pedido com uma categoria válida e um campo recusado não muda a válida (parametrizado: campo desconhecido e `assignments`)
- [X] T026 [US1] Em `tests/api/routers/test_notification_preferences_router.py`: `PATCH` sem sessão devolve `401`
- [X] T027 [US1] Em `tests/api/routers/test_notification_preferences_router.py`: `PATCH` por cookie sem origem confiável devolve `403` e não muda nada
- [X] T028 [US1] Em `tests/api/routers/test_notification_preferences_router.py`: desligar a categoria mantém os avisos antigos e o `unread_count` de `GET /alerts`
- [X] T029 [US1] Em `tests/api/routers/test_notification_preferences_router.py`: cada mudança guarda a anterior, com autor e momento, e mantém uma linha ativa. Consulta o banco, porque nenhuma rota mostra o histórico, e usa `skip_soft_delete_filter=True`, porque a sessão esconde as linhas excluídas
- [X] T030 [US1] Em `tests/api/routers/test_notification_preferences_router.py`: repetir o valor atual não grava linha, com e sem preferência anterior (parametrizado)
- [X] T031 [US1] Em `tests/integration/database/test_alert_service.py` **(proteção)**: suprimir um aviso não grava evento na linha do tempo do processo (FR-010). Consulta `audit_events`, porque prova uma ausência
- [X] T032 [P] [US1] Criar `tests/api/routers/test_notification_preferences_concurrency.py`: dois `PATCH` simultâneos da mesma pessoa, na mesma categoria, respondem `200` e deixam uma linha ativa
- [X] T033 [US1] Em `tests/api/routers/test_notification_preferences_concurrency.py`: com uma transação aberta que acabou de inserir um alert para a pessoa, o `PATCH` dela conclui sem esperar (research R5)
- [X] T034 [US1] Em `tests/api/routers/test_notification_preferences_concurrency.py`: com a categoria desligada e uma transação aberta que a religou sem confirmar, gerar o alert conclui sem esperar e o aviso não chega; um segundo destinatário recebe

### Implementação da US1

- [X] T035 [US1] Em `src/pivma/core/notification_preference_service.py`, criar a cláusula SQL de research R1 sobre `User.id`: não existe preferência ativa com `enabled` falso na categoria
- [X] T036 [US1] Em `src/pivma/core/alert_service.py`, aplicar a cláusula na consulta de contas ativas de `add_alerts`
- [X] T037 [P] [US1] Em `src/pivma/core/process_engine.py`, aplicar a cláusula de `tasks` em `_active_proponent_emails`
- [X] T038 [P] [US1] Em `src/pivma/core/sample_receipt_service.py`, aplicar a cláusula de `tasks` em `_selection_group_emails` e a de `bench` em `_laboratory_emails`
- [X] T039 [US1] Em `src/pivma/core/notification_preference_service.py`, ler as quatro categorias e mudar as pedidas: trava a conta com `with_for_update(key_share=True)`, ignora valor igual, exclui a linha ativa, faz `flush` e insere (data-model.md, "Mudança de escolha")
- [X] T040 [US1] Em `src/pivma/schemas.py`, criar os schemas do contrato: resposta com `key`, `enabled` e `mandatory`; corpo com `tasks`, `progress` e `bench` opcionais, `StrictBool | None`, `extra='forbid'`
- [X] T041 [US1] Criar `src/pivma/routers/notification_preferences.py` com o `PATCH` (`CurrentUser` e `TrustedOrigin`) e registrar o router em `src/pivma/__init__.py`

**Checkpoint**: T011 a T034 verdes. Não publicar sem a US2: os obrigatórios de andamento ainda seguem a chave.

---

## Phase 4: User Story 2 - Receber sempre o que é obrigatório (P1)

**Goal**: com tudo desligado, os obrigatórios chegam.

**Independent Test**: desligar as três categorias, designar a pessoa, pedir um esclarecimento e deliberar; conferir os três avisos.

### Testes da US2

- [X] T042 [P] [US2] Jornada em `tests/integration/journeys/etapa_4_avaliacao_conclusao/test_mandatory_notifications_journey.py`: com a avaliação encerrada, Lia, do laboratório, desliga as três categorias; o gestor pede um esclarecimento e ela vê o aviso; o processo é deliberado e ela vê o aviso; em outro processo, alguém a designa e ela vê o aviso
- [X] T043 [P] [US2] Em `tests/integration/database/test_alert_service.py`: com as três categorias desligadas, o aviso chega (parametrizado pelos 5 `kind` obrigatórios)
- [X] T044 [P] [US2] Em `tests/api/routers/test_conclusion_notifications.py` **(proteção)**: com as três desligadas, a pessoa recebe o e-mail do pedido de esclarecimento
- [X] T045 [US2] Em `tests/api/routers/test_conclusion_notifications.py`: com as três desligadas, a pessoa recebe o e-mail da deliberação, que sai da lista de alerts criados
- [X] T046 [US2] Em `tests/api/routers/test_conclusion_notifications.py` **(proteção)**: com andamento desligado, o gestor não recebe o aviso de esclarecimento respondido, e o outro gestor recebe
- [X] T047 [P] [US2] Em `tests/api/routers/test_assignment_email.py` **(proteção)**: com as três desligadas, a pessoa designada recebe alert e e-mail
- [X] T048 [P] [US2] Em `tests/api/routers/test_password_reset.py` **(proteção)**: com as três desligadas, o pedido de recuperação gera o e-mail
- [X] T049 [P] [US2] Em `tests/api/routers/test_invites_router.py` **(proteção)**: com as três desligadas, a pessoa com conta sem e-mail comprovado recebe o e-mail do convite
- [X] T050 [P] [US2] Em `tests/api/routers/test_notification_preferences_router.py` **(proteção)**: `PATCH` com `assignments` falso ou verdadeiro devolve `422 validation_error` (parametrizado)

### Implementação da US2

- [X] T051 [US2] Em `src/pivma/core/alert_service.py`, criar o conjunto com os 5 `kind` obrigatórios de data-model.md e pular a cláusula em `add_alerts` para eles

**Checkpoint**: US1 e US2 juntas são o MVP.

---

## Phase 5: User Story 3 - Consultar as próprias preferências (P2)

**Goal**: a pessoa vê a situação das quatro categorias.

**Independent Test**: conta nova consulta e vê quatro ligadas, com designações obrigatória.

### Testes da US3

- [X] T052 [P] [US3] Jornada em `tests/integration/journeys/etapa_1_submissao_triagem/test_notification_preferences_settings_journey.py`: uma conta recém-cadastrada vê as quatro ligadas, desliga bancada, sai, entra e a encontra desligada; outra conta vê as suas intactas
- [X] T053 [P] [US3] Em `tests/api/routers/test_notification_preferences_router.py`: conta sem preferência recebe os quatro itens ligados, na ordem do contrato, com `mandatory` só em `assignments`
- [X] T054 [US3] Em `tests/api/routers/test_notification_preferences_router.py`: religar uma categoria aparece como ligada no `GET`
- [X] T055 [US3] Em `tests/api/routers/test_notification_preferences_router.py`: `GET` sem sessão devolve `401`
- [X] T056 [US3] Em `tests/api/routers/test_notification_preferences_router.py` **(proteção)**: `PATCH` de um administrador com `user_id` no corpo devolve `422`, e a preferência da outra pessoa não muda
- [X] T057 [US3] Em `tests/api/routers/test_notification_preferences_router.py`: `GET` de um administrador com `?user_id=` de outra pessoa devolve as preferências dele mesmo

### Implementação da US3

- [X] T058 [US3] Em `src/pivma/routers/notification_preferences.py`, criar o `GET` (`CurrentUser`)

**Checkpoint**: as três histórias verdes.

---

## Phase 6: Polish

- [X] T059 [P] Em `manual/explicacao/alertas.md`, acrescentar as categorias, os obrigatórios, o efeito só daqui em diante e como consultar e mudar. Ajustar as frases que deixam de valer sempre, como a dos onze alerts de cada pessoa do BraCVAM
- [X] T060 [P] Em `manual/explicacao/notificacoes.md`, dizer quais e-mails seguem a escolha e quais saem sempre
- [X] T061 [P] Em `manual/explicacao/escopo.md`, atualizar o RF033: há preferência por categoria; seguem faltando lembrete de prazo e tempo real
- [X] T062 Revisar com `stop-slop` o texto de T059 a T061 e conferir que a seção da Spec 058 em `docs/observacoes-e-pendencias.md` bate com o que foi entregue
- [X] T063 Rodar `poe lint`, `poetry run pytest`, `poe docs-build` e `poetry run alembic heads`; anotar os resultados nas Notas de execução de `specs/058-notification-preferences/tasks.md`

### Revisão da implementação

- [X] T064 Em `tests/integration/notifications/test_submission_returned_email.py`, `test_sample_nonconformity_email.py` e `test_sample_decision_email.py`: trocar a escolha entre o alert e o e-mail, nos dois sentidos, não separa os canais (FR-007; os seis casos falharam antes de T065)
- [X] T065 Em `src/pivma/core/notification_preference_service.py`, ler a escolha uma vez e usá-la nos dois canais em `src/pivma/core/process_engine.py` e `src/pivma/core/sample_receipt_service.py`
- [X] T066 Em `tests/integration/notifications/test_submission_returned_email.py`: a devolução conclui com mais contas alheias que desligaram tarefas do que os parâmetros que uma consulta aceita (falhou antes de T068)
- [X] T067 Em `tests/integration/database/test_alert_service.py` e `tests/api/routers/test_notification_preferences_concurrency.py`: quem só recebe alert mantém a própria escolha; `PATCH` de conta desativada durante a espera responde `401` e não grava
- [X] T068 Em `src/pivma/core/notification_preference_service.py`, trocar a leitura de todas as contas por `email_recipients`, limitada aos candidatos do acontecimento, e recusar a conta desativada durante a espera
- [X] T069 Em `manual/guias/acompanhar-tarefas.md`, avisar que a tarefa pode não gerar alert
- [X] T070 Em `tests/api/routers/test_notification_preferences_concurrency.py` e `src/pivma/core/notification_preference_service.py`: o histórico segue a ordem das mudanças, com `clock_timestamp()` lido uma vez por `PATCH` (o teste falhou antes)

---

## Dependencies & Execution Order

- **Setup → Fundação → US1 → US2 → US3 → Polish**.
- T002 a T006 antes de T007 a T009. T008 depende de T007. T010 depende de T007.
- US1: T011 a T034 antes de T035. T036, T037 e T038 dependem de T035; T041 depende de T039 e T040.
- US2 depende do filtro da US1 (T036) e do `PATCH` (T041).
- US3 depende da leitura (T039) e do schema (T040). Pode correr em paralelo com a US2, menos no arquivo `test_notification_preferences_router.py`.

### Paralelo

- **US1**: T011, T012, T016, T018, T019, T021 e T032 abrem arquivos diferentes; depois, T037 com T038.
- **US2**: T042, T043, T044, T047, T048, T049 e T050.
- **US3**: T052 com T053.
- **Polish**: T059, T060 e T061.

## Implementation Strategy

1. **MVP**: Setup, Fundação, US1 e US2. As duas são P1 e saem juntas, para ninguém perder um aviso obrigatório.
2. **US3**: o front passa a montar a tela.
3. **Polish**: manual e verificação. Uma PR só, empilhada na #98 com `gh stack link --base develop`.

## Rastreabilidade

| Requisito | Tarefas |
|---|---|
| FR-001 | T053, T058 |
| FR-002 | T021, T022, T039, T041 |
| FR-003, SC-003 | T053; suíte atual em T063 |
| FR-004 | T024, T025, T050 |
| FR-005, SC-001 | T011 a T019, T036 a T038 |
| FR-006, SC-002 | T042 a T049, T051 |
| FR-007 | T016 a T020, T064 a T068 |
| FR-008, SC-004 | T011, T015, T028 |
| FR-009 | T052, T056, T057 |
| FR-010 | T029 a T031, T070 |
| FR-011 | testes de alerts da suíte atual, em T063 |
| FR-012, SC-006 | T006, T009 |
| FR-013 | T059 a T061 |
| SC-005 | T011, T021 |

## Notas de execução

### Base (T001)

- `7e21dea` é ancestral de `HEAD`; head do Alembic `7c2e5a91d4b8`; `poe lint` sem erro.
- A suíte completa na base foi interrompida em cerca de 20%, sem falha até ali, para não concorrer com a implementação. A prova de regressão é T063, com a suíte inteira depois da mudança.

### Vermelho antes do código

- Filtro, e-mails, rotas e migração falharam pelo motivo esperado antes da implementação. Com a US1 pronta e sem os obrigatórios, T042, T043 e T045 ainda falhavam.
- Concorrência: sem a trava da conta, T032 falha com violação de `uq_notification_preferences_active`; com `FOR UPDATE` no lugar de `FOR NO KEY UPDATE`, T033 falha por espera.

### Verificação final (T063)

- `poetry run pytest`: 3532 passaram, 1 pulado, nenhuma falha. `alert_service`, o serviço e o router novos com 100% de cobertura de linhas.
- `poe lint` e `poe docs-build` sem erro; `alembic heads` devolve só `b41f6d2c9e07`.

### Depois da revisão

- `poetry run pytest`: 3542 passaram, 1 pulado, nenhuma falha; `poe lint` e `poe docs-build` sem erro.
