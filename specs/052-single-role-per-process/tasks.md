# Tasks: Um cargo por pessoa em cada processo

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/participants-and-invites.md](contracts/participants-and-invites.md), [quickstart.md](quickstart.md)

**Tests**: obrigatórios (AGENTS.md, princípio V). Cada história tem uma tarefa de jornada. Em cada história, as tarefas de teste vêm antes das de implementação, e cada uma prova um comportamento observável. Nos testes de API, confira o `code` do erro; a mensagem só é conferida onde a spec fixa o texto (FR-008, FR-010).

**Ordem das histórias**: US5, US1, US2, US3, US4 e US6. A US5 vem primeiro porque troca o índice, que é a fundação das outras; enquanto o modelo muda sem a migração, o banco de produção e o da suíte divergem, então os dois mudam juntos. A US2 vem antes da US3 porque a conversão do convite usa a regra da US1 e a US3 não depende da US2.

**Ambiente de e-mail nos testes**: `email_settings()` de `tests/conftest.py` com o fixture `use_settings` liga o canal falso na API. Sem `use_settings`, o e-mail não está configurado. O envio é efeito que o usuário não observa: os testes conferem `Notification` no banco, com comentário, e decifram o payload com `pivma.notifications.crypto` como os testes da Spec 046.

**"Nada gravado"** (FR-011, FR-022, SC-002), nas tarefas abaixo, quer dizer: mesmas linhas de `assignments`, `role_assignment_invites`, `audit_events`, `alerts` e `notifications` do processo antes e depois da chamada, e o mesmo `status` e `completed_at` em `activity_runs` da atribuição do cargo, conferidos no banco com comentário.

**Fora dos testes, com motivo**:

- A corrida entre a criação de um convite e a criação da conta com o mesmo e-mail (Edge Cases) não tem teste determinístico; o resultado aceito pela spec (convite `pending`) é o fluxo de hoje, já coberto.
- O proponente revogado que recebe outro cargo (Edge Cases) segue a regra geral sem caminho de código próprio; T025 prova a designação depois da revogação.
- A falha do servidor de e-mail no envio da designação (Edge Cases) passa pelo mesmo worker e pelas mesmas tentativas dos demais envios, já cobertos pelos testes da Spec 036.

## Phase 1: Setup

**Purpose**: confirmar a base antes de qualquer mudança.

- [X] T001 Confirmar que a branch contém `92cf3c8` (`git merge-base --is-ancestor 92cf3c8 HEAD`) e que `poetry run alembic heads` devolve só `f3b5d7e9a1c4 (head)` em `migrations/versions/`
- [X] T002 Rodar `poe test` no código atual e anotar o total de testes e o resultado no fim de `specs/052-single-role-per-process/tasks.md` (seção Notas de execução), para comparar na Phase 9

---

## Phase 2: Foundational

Nenhuma tarefa: a fundação é o índice, entregue pela US5 (Phase 3), primeira história a implementar.

---

## Phase 3: User Story 5 - A migração barra uma base com acúmulo (Priority: P2)

**Goal**: o banco garante no máximo uma designação ativa por pessoa e processo; a migração falha com a lista dos conflitos numa base com acúmulo.

**Independent Test**: numa base migrada até `f3b5d7e9a1c4`, gravar duas designações ativas do mesmo usuário no mesmo processo, rodar a migração e conferir a falha e a lista; apagar uma, rodar de novo e conferir o índice novo.

### Tests for User Story 5

- [X] T003 [P] [US5] Jornada do operador, com a descrição em prosa na docstring do módulo (Spec 052, US5) e os passos numerados: (1) migra até `f3b5d7e9a1c4`; (2) grava duas designações ativas do mesmo usuário no mesmo processo (`sponsor` e `collaborator`); (3) `upgrade head` falha com `RuntimeError` cuja mensagem tem a linha `process=<id> user=<id> roles=collaborator,sponsor`; (4) `alembic_version` continua `f3b5d7e9a1c4` e o índice continua com três colunas; (5) apaga logicamente uma das designações (`deleted_at`); (6) `upgrade head` conclui. Em `tests/integration/migrations/test_single_role_per_process_migration.py`
- [X] T004 [P] [US5] A mensagem de falha não contém o e-mail, o `username` nem o `full_name` dos usuários em conflito (FR-005), em `tests/integration/migrations/test_single_role_per_process_migration.py`
- [X] T005 [P] [US5] Base com dois pares em conflito (processos ou usuários diferentes): uma só execução lista os dois, ordenados por processo e usuário (SC-007), em `tests/integration/migrations/test_single_role_per_process_migration.py`
- [X] T006 [P] [US5] Base sem acúmulo, com o mesmo par processo e usuário em vários cargos revogados (`revoked_at`) ou excluídos (`deleted_at`) e um ativo: `upgrade head` conclui sem alterar nenhuma designação, e `pg_indexes.indexdef` de `uq_assignments_active` é único, em (`process_instance_id`, `user_id`), com `WHERE ((revoked_at IS NULL) AND (deleted_at IS NULL))` (FR-004), em `tests/integration/migrations/test_single_role_per_process_migration.py`
- [X] T007 [P] [US5] `downgrade f3b5d7e9a1c4` restaura o índice em (`process_instance_id`, `user_id`, `role_key`) com o mesmo filtro e preserva as designações (FR-006), em `tests/integration/migrations/test_single_role_per_process_migration.py`
- [X] T008 [P] [US5] A migração tem `down_revision = 'f3b5d7e9a1c4'` e o repositório tem uma só head (`ScriptDirectory.from_config(Config('alembic.ini')).get_heads()` com um item) (FR-007); depois de `upgrade head`, o `indexdef` de `uq_assignments_active` é igual ao que `table_registry.metadata.create_all` gera, para o modelo e a migração não divergirem, em `tests/integration/migrations/test_single_role_per_process_migration.py`
- [X] T009 [P] [US5] Banco da suíte: ampliar `test_partial_unique_index_rejects_active_duplicate_across_labs`, que já recusa o segundo laboratório, com a recusa (`IntegrityError`) da segunda designação ativa do mesmo usuário no mesmo processo em cargo diferente (`sponsor` e `statistician`), em `tests/integration/database/test_participant_constraints.py`
- [X] T010 [P] [US5] Banco da suíte: o índice aceita nova designação em outro cargo depois de revogar ou excluir logicamente a anterior, e aceita o mesmo usuário em outro processo; ampliar `test_new_equivalent_cycle_is_accepted_after_revocation` onde couber, em `tests/integration/database/test_participant_constraints.py`

### Implementation for User Story 5

- [X] T011 [US5] Em `src/pivma/core/database/models.py`, `Assignment.__table_args__`: `uq_assignments_active` passa a ter só `'process_instance_id', 'user_id'`, com o mesmo `unique=True` e `postgresql_where` (research R3)
- [X] T012 [US5] Criar `migrations/versions/b4d6f8a0c2e5_single_role_per_process.py` com `revision = 'b4d6f8a0c2e5'` e `down_revision = 'f3b5d7e9a1c4'`. `upgrade`: a consulta de conflitos de research R3; com resultado, `RuntimeError` com a frase `Designações ativas acumuladas no mesmo processo; resolva antes de migrar:` seguida de uma linha por conflito no formato `process=<id> user=<id> roles=<r1>,<r2>`; sem resultado, `drop_index` e `create_index` com o mesmo nome. `downgrade`: `drop_index` e `create_index` com as três colunas. Docstring em inglês, como as migrações recentes
- [X] T013 [US5] Rodar `poetry run pytest tests/integration/migrations/test_single_role_per_process_migration.py tests/integration/database/test_participant_constraints.py` e confirmar verde

### Ajuste dos testes que montam o acúmulo (FR-032, research R9)

- [X] T014 [US5] Ajustar os testes de laboratório que montam o acúmulo (research R9):
  - Em `tests/integration/database/test_laboratory_access_matrix.py`: remover `_lead_of_b_participant_of_a` e os testes que só provavam a união entre cargos de processo; o teste de isolamento que dependia dele passa a usar duas pessoas (líder por B e participante por A). `test_invite_for_second_participating_lab_is_duplicate` continua e a docstring passa a citar a regra de um cargo por processo.
  - Em `tests/api/routers/test_laboratory_access_matrix.py`: remover o perfil `lead_of_b_participant_of_a` do teste parametrizado e `test_lead_and_participant_sees_own_lab_completion`; trocar `test_lead_of_a_can_be_designated_participant_of_b` por `test_lead_of_a_designated_participant_of_b_returns_409`, que espera `409 role_already_held` e nenhuma designação nova (este caso falha até T028, junto dos de T029).
  - Em `tests/factories/laboratory_run_factory.py`: remover `lead_and_participant`, sem uso depois dos dois ajustes; `rg lead_and_participant tests` sem resultado.
- [X] T015 [US5] Em `tests/integration/journeys/etapa_1_submissao_triagem/test_user_profile.py` (Spec 045, US2): a designação como estatística passa a ser num processo criado por outra pessoa; a docstring e os passos continuam provando a ordenação dos processos, o cargo ativo e o revogado com a data
- [X] T016 [US5] Rodar `poe test` com o índice novo. Cada falha causada pelo acúmulo de cargos de processo é ajustada pela regra da FR-032 (duas pessoas, ou remoção quando o teste só provava a união entre cargos de processo) e acrescentada à tabela de research R9 em `specs/052-single-role-per-process/research.md`. Falhas que esperam `409 duplicate` na designação ficam para T029; anotar quais são nas Notas de execução deste arquivo. Os testes de convite para conta existente ainda passam aqui, porque a conversão só chega na T061; eles são tratados na T056

**Checkpoint**: migração e índice prontos; a suíte só falha nos testes listados para T029 e em `test_lead_of_a_designated_participant_of_b_returns_409` (T014), que passa com T028.

---

## Phase 4: User Story 1 - Designar recusa o segundo cargo (Priority: P1) 🎯 MVP

**Goal**: a designação recusa com `409 role_already_held` quem já tem cargo ativo no processo, nomeando o cargo, sem gravar nada.

**Independent Test**: designar um usuário como `sponsor`, tentar designá-lo como `statistician` no mesmo processo e conferir o `409 role_already_held` e que nada foi gravado.

### Tests for User Story 1

- [X] T017 [P] [US1] Jornada, com a descrição na docstring (Spec 052, US1): num ambiente novo (`bootstrap_fresh_deploy`), (1) o BraCVAM designa a pessoa como `sponsor` e ela aparece em `GET .../participants`; (2) o BraCVAM tenta designá-la como `statistician` e recebe `409 role_already_held`; (3) a lista de participantes continua com uma designação dela; (4) a pessoa entra e vê em `GET /auth/me` o processo com `roles == ['sponsor']`; (5) o BraCVAM a designa como `statistician` num segundo processo e recebe `201`; (6) o Administrador tenta designar o proponente do primeiro processo como `collaborator` e recebe `409 role_already_held`. Em `tests/integration/journeys/etapa_2_planejamento_preparacao/test_single_role_journey.py`
- [X] T018 [P] [US1] Outro cargo já ativo: `409`, `code == 'role_already_held'`, mensagem exatamente `O usuário já tem o cargo sponsor neste processo.`, e nada gravado (designação, `PARTICIPANT_ASSIGNED`, alert, envio) (FR-008, FR-011), em `tests/api/routers/test_participant_router.py`
- [X] T019 [P] [US1] Proponente criador do processo: Admin e BraCVAM, cada um, recebem `409 role_already_held` ao designá-lo em outro cargo (US1-2), em `tests/api/routers/test_participant_router.py`
- [X] T020 [P] [US1] Cargos de laboratório: designado `participating_laboratory` por A, recebe `409 role_already_held` ao ser designado de novo por A e como `lead_laboratory` por B, com vínculo vigente nos dois laboratórios (US1-4). O caso `participating_laboratory` por B fica em `test_second_participating_lab_designation_returns_409` (T029) e o de líder por A designado participante por B em T014. Em `tests/api/routers/test_participant_router.py`
- [X] T021 [P] [US1] Designação ativa e não efetiva (vínculo laboratorial vencido): outra designação recebe `409 role_already_held` (US1-5), em `tests/api/routers/test_participant_router.py`
- [X] T022 [P] [US1] Mesmo usuário com cargo em P1 é designado em P2: `201` (US1-6, FR-003), em `tests/api/routers/test_participant_router.py`
- [X] T023 [P] [US1] Usuário com perfil BraCVAM e outro com perfil Administrador, sem designação no processo, recebem um cargo de processo: `201` (US1-7, FR-002), em `tests/api/routers/test_participant_router.py`
- [X] T024 [P] [US1] Ordem das checagens (FR-009, Edge Cases): com o cargo já ocupado, usuário inexistente responde `404`; conta desativada com designação ativa responde `409 inactive_entity`; cargo de laboratório sem vínculo responde `role_already_held` (a regra vem antes do laboratório); quem não gere o cargo recebe `403 forbidden`; processo encerrado responde `409 process_closed`. Um teste por caso, em `tests/api/routers/test_participant_router.py`
- [X] T025 [P] [US1] Designação revogada e designação excluída logicamente não ocupam cargo: depois de cada uma, nova designação em outro cargo responde `201` (Edge Cases), em `tests/api/routers/test_participant_router.py`
- [X] T026 [P] [US1] Corrida: duas designações simultâneas do mesmo usuário no mesmo processo, em cargos diferentes, respondem uma `201` e outra `409 role_already_held` com a mensagem nomeando o cargo da que venceu; o processo fica com uma designação ativa dele (US1-8, FR-010). Seguir `run_concurrently` em `tests/api/routers/test_participant_concurrency.py`
- [X] T027 [P] [US1] Corrida em que a vencedora já foi revogada: com `session.flush` forçado a levantar `IntegrityError` uma vez e nenhuma designação ativa do par, `create_assignment` levanta `ConflictError` com `code == 'role_already_held'` e mensagem `O usuário já tem um cargo neste processo.`; com uma designação ativa gravada pela "vencedora", a mensagem nomeia o cargo dela (FR-010, research R2), em `tests/integration/database/test_participant_rule.py`

### Implementation for User Story 1

- [X] T028 [US1] Em `src/pivma/core/participant_service.py`: função privada que devolve a chave do cargo ativo do par (processo, usuário), com `revoked_at` e `deleted_at` nulos, ou `None`; a conferência entre as checagens do usuário e as do laboratório, com `ConflictError(f'O usuário já tem o cargo {role_key} neste processo.', code='role_already_held')`; no `except IntegrityError`, os ids guardados antes do `flush`, o `rollback`, a nova consulta e a mensagem com o cargo ou `O usuário já tem um cargo neste processo.`. O texto de `duplicate` sai da função. Atualizar a docstring do módulo, que hoje diz não haver regra nova (research R1, R2)
- [X] T029 [US1] Atualizar para `role_already_held` os testes que esperam `duplicate` na designação: `test_sequential_active_duplicate_returns_409` e `test_rejected_duplicate_assignment_does_not_record_new_event` em `tests/api/routers/test_participant_router.py`, `test_second_participating_lab_designation_returns_409` em `tests/api/routers/test_laboratory_access_matrix.py` (com a docstring citando a regra de um cargo), e os demais anotados em T016
- [X] T030 [US1] Rodar `poetry run pytest tests/api/routers/test_participant_router.py tests/api/routers/test_participant_concurrency.py tests/integration/database/test_participant_rule.py tests/integration/journeys/etapa_2_planejamento_preparacao/test_single_role_journey.py` e confirmar verde

**Checkpoint**: designação direta cumpre a regra; o MVP fecha o bug da issue.

---

## Phase 5: User Story 2 - Quem já tem conta é designado e avisado nos dois canais (Priority: P1)

**Goal**: a designação direta de outra pessoa envia e-mail além do alert; o convite para o e-mail de uma conta ativa vira designação e volta `accepted` no formato de hoje.

**Independent Test**: com o e-mail configurado, o Grupo Gestor convida como `statistician` o e-mail de uma conta existente; conferir o `201` com `status` `accepted` e `accepted_by` igual à conta, a designação ativa, o envio para o e-mail da conta e o alert, e nenhum envio de convite.

### Tests for User Story 2

- [X] T031 [P] [US2] Jornada, com a descrição na docstring (Spec 052, US2), num ambiente novo (`bootstrap_fresh_deploy`) e com `use_settings(email_settings())`: (1) o BraCVAM designa a gestora como `group_manager`; (2) a gestora entra e convida como `statistician` o e-mail, em maiúsculas, de uma pessoa que já tem conta, e a resposta é `201` com `status` `accepted` e `accepted_by` igual à conta; (3) a gestora vê a pessoa em `GET .../participants` e o convite como aceito em `GET .../participants/invites`; (4) a pessoa entra, vê o alert `assignment_created` do processo e o cargo em `GET /auth/me`; (5) com comentário, o banco tem um envio `assignment_email` para o e-mail da conta e nenhum `invite_email`; (6) o `token` da resposta não abre (`GET /invites/{token}` → `404`). Em `tests/integration/journeys/etapa_2_planejamento_preparacao/test_existing_account_designation_journey.py`
- [X] T032 [P] [US2] Renderizador: assunto `Designação no processo <código> na pi*VMA`; texto e HTML com Processo (`<código> — <título>`), Cargo pelo rótulo de `ROLE_LABELS` e Laboratório só quando `laboratory_name` não é nulo; sem link (`http` ausente) e sem nome de quem designou; valores com `<` e `&` escapados no HTML (FR-014), em `tests/unit/notifications/test_assignment_email_renderer.py`
- [X] T033 [P] [US2] Designação direta com e-mail configurado: um `Notification` com `kind == 'assignment_email'`, `recipient` igual ao e-mail da conta, `subject_type == 'participant_assignment'`, `subject_id` igual ao id da designação, `process_instance_id` do processo e payload com `role_key`, `process_code`, `process_title` e `laboratory_name` nulo; e o alert `assignment_created` para a pessoa (US2-1, FR-013, FR-014, FR-017), em `tests/api/routers/test_assignment_email.py`
- [X] T034 [P] [US2] Designação direta de cargo de laboratório: payload com `laboratory_name` do laboratório (US2-1), em `tests/api/routers/test_assignment_email.py`
- [X] T035 [P] [US2] E-mail não configurado: `201`, alert `assignment_created` para a pessoa e nenhum `Notification` (US2-2, FR-016), em `tests/api/routers/test_assignment_email.py`
- [X] T036 [P] [US2] Admin designa a si mesmo com e-mail configurado: nenhum `Notification` e nenhum alert (US2-3, FR-015), em `tests/api/routers/test_assignment_email.py`
- [X] T037 [P] [US2] Criação de processo com e-mail configurado: a designação do proponente não gera `assignment_email` (US2-3, FR-015), em `tests/api/routers/test_assignment_email.py`
- [X] T038 [P] [US2] Aceite de convite com e-mail configurado: nenhum `assignment_email` (US2-3, FR-015), em `tests/api/routers/test_invite_acceptance.py`
- [X] T039 [P] [US2] Revogação com envio pendente: o envio fica `cancelled` com `error_code == 'cancelled_revoked'` e a linha do tempo ganha `NOTIFICATION_CANCELLED` com `subject_type == 'participant_assignment'` (US2-4, FR-017), em `tests/api/routers/test_assignment_email.py`
- [X] T040 [P] [US2] Revogação sem envio (e-mail não configurado): `204`, sem `NOTIFICATION_CANCELLED` (FR-017), em `tests/api/routers/test_assignment_email.py`
- [X] T041 [P] [US2] Corrida da T026 com e-mail configurado: um só `assignment_email` para o usuário (US1-8), em `tests/api/routers/test_participant_concurrency.py`
- [X] T042 [P] [US2] Convite canal `link`, conta ativa, e-mail configurado: `201` no formato de `InviteCreatedResponse`, `status == 'accepted'`, `accepted_by` igual à conta, `accepted_at` preenchido, `token` presente, `delivery` nulo; designação ativa da conta no cargo; alert `assignment_created`; um `assignment_email`; nenhum `invite_email` (US2-5, FR-019, FR-020), em `tests/api/routers/test_invites_router.py`
- [X] T043 [P] [US2] Convite canal `email`, conta ativa: mesmo resultado da T042, sem `invite_email` (US2-5, FR-020), em `tests/api/routers/test_invites_router.py`
- [X] T044 [P] [US2] E-mail do convite com maiúsculas e minúsculas diferentes das da conta: converte (US2-5, FR-019), em `tests/api/routers/test_invites_router.py`
- [X] T045 [P] [US2] Conversão com e-mail não configurado (canal `link`): `201` `accepted`, alert, nenhum `Notification` (FR-013, FR-016), em `tests/api/routers/test_invites_router.py`
- [X] T046 [P] [US2] Eventos da conversão: `PARTICIPANT_ASSIGNED` com `source == 'invite'`, `INVITE_CREATED` com o contexto de hoje e `INVITE_ACCEPTED` com `invite_id`, `role_key`, `assignment_id` e `existing_account is True`, todos com `user_id` de quem convidou e gravados na ordem `PARTICIPANT_ASSIGNED`, `INVITE_CREATED`, `INVITE_ACCEPTED`; o aceite comum não traz `existing_account` (FR-021), em `tests/api/routers/test_invites_router.py`
- [X] T047 [P] [US2] Token do convite convertido: `GET /invites/{token}` → `404`; `POST /invites/{token}/accept` pela conta → `409 invite_not_pending` (US2-6, FR-020), em `tests/api/routers/test_invites_router.py`
- [X] T048 [P] [US2] Conta ativa que já ocupa cargo no processo: `409 role_already_held` e nada gravado, nem convite (US2-7, FR-022), em `tests/api/routers/test_invites_router.py`
- [X] T049 [P] [US2] Conta ativa sem vínculo vigente com o laboratório do convite: `409` com `code == 'conflict'` e nada gravado (US2-8, FR-022), em `tests/api/routers/test_invites_router.py`
- [X] T050 [P] [US2] E-mail de conta desativada e e-mail sem conta: convite `pending`, como hoje (US2-9, FR-023), em `tests/api/routers/test_invites_router.py`
- [X] T051 [P] [US2] Antes da busca da conta (FR-019, Edge Cases), com o e-mail de uma conta ativa: quem não gere o cargo recebe `403`; processo encerrado `409 process_closed`; canal `email` sem configuração `409 channel_unavailable`; laboratório inexistente `404`; laboratório inativo `409 inactive_entity`. Nenhum dos casos grava designação. Um teste por caso, em `tests/api/routers/test_invites_router.py`
- [X] T052 [P] [US2] Convite pendente antigo para o mesmo cargo e e-mail, cuja conta foi criada depois: o novo convite converte (`201` `accepted`), o antigo continua `pending` e a atribuição do cargo continua aberta (Edge Cases); `POST .../invites/{id}/resend` do antigo funciona como hoje, sem conversão (FR-023), em `tests/api/routers/test_invites_router.py`
- [X] T053 [P] [US2] Primeira execução da atribuição, sem outro convite pendente: a conversão fecha a atribuição como a designação direta (US2-10), em `tests/api/routers/test_invites_router.py`
- [X] T054 [P] [US2] BraCVAM convida o próprio e-mail: converte, sem alert e sem `assignment_email` (FR-015), em `tests/api/routers/test_invites_router.py`
- [X] T055 [P] [US2] Linha do tempo (US2-11, FR-018): depois da designação direta e da conversão, e de `pivma.notifications.worker.process_next` com o canal falso gerar `NOTIFICATION_SENT`, quem gere participantes vê os `NOTIFICATION_*` com `subject_type` `participant_assignment` e os eventos da conversão; a pessoa designada, participante sem gestão, não vê nenhum `NOTIFICATION_*` de designação (nem o do próprio envio), nem `INVITE_CREATED` e `INVITE_ACCEPTED` da conversão, e vê o próprio `PARTICIPANT_ASSIGNED`, em `tests/api/routers/test_timeline_router.py`

### Implementation for User Story 2

- [X] T056 [US2] Ajustar os testes que convidam o e-mail de uma conta existente para provar o fluxo pendente (FR-032, research R9): `test_accept_with_existing_account_login_works` em `tests/api/routers/test_invite_acceptance.py` passa a convidar e-mail sem conta e a criar a conta antes do aceite; `tests/integration/journeys/etapa_2_planejamento_preparacao/test_invite_timeline_privacy.py` passa a ver a conversão da analista (`accepted` na criação) e mantém a prova de privacidade. Depois da T061, rodar `poe test` e ajustar do mesmo jeito cada outro teste que falhe por convidar o e-mail de uma conta existente (entre eles os helpers da R9 em `tests/api/routers/test_invites_router.py`, `test_invite_acceptance.py` e `tests/integration/notifications/test_invite_email_flow.py`), acrescentando cada um à tabela de research R9 e às Notas de execução
- [X] T057 [P] [US2] Em `src/pivma/notifications/renderers.py`: `ASSIGNMENT_EMAIL = 'assignment_email'`, `render_assignment_email` no formato dos renderizadores da Spec 046 (research R4) e o registro em `RENDERERS`
- [X] T058 [US2] Em `src/pivma/core/participant_service.py`: `ASSIGNMENT_SUBJECT = 'participant_assignment'` e `queue_assignment_email(session, settings, assignment, process, actor_id)`, que retorna sem efeito quando `actor_id == assignment.user_id` ou `not email_channel_available(settings)` e, senão, chama `enqueue_notification` com os campos de research R4. Não comita
- [X] T059 [US2] Em `src/pivma/routers/process_participants.py`: `create_participant` recebe `settings: SettingsDependency` e chama `queue_assignment_email` depois de `create_assignment` e antes do `commit`; `revoke_participant` chama `cancel_pending_notifications(subject=(ASSIGNMENT_SUBJECT, assignment.id), reason='cancelled_revoked', actor_id=current_user.id)` antes do `commit` (research R5)
- [X] T060 [US2] Em `src/pivma/routers/processes.py`: conjunto nomeado com `INVITE_SUBJECT` e `ASSIGNMENT_SUBJECT`, usado no filtro de `NOTIFICATION_EVENT_TYPES`; o comentário acima do filtro passa a citar os dois envios (research R7)
- [X] T061 [US2] Em `src/pivma/core/invite_service.py`, `create_invite`: depois das checagens de canal e laboratório, a busca da conta ativa por `func.lower(User.email) == email.lower()` e `User.deleted_at.is_(None)`; com conta, os cinco passos de research R6, na ordem (designação, convite `accepted` com `accepted_at` e `accepted_by`, `INVITE_CREATED`, `INVITE_ACCEPTED` com `existing_account: True`, `queue_assignment_email`), sem `invite_email`; sem conta, o fluxo atual. Atualizar a docstring do módulo e a de `create_invite` com a conversão
- [X] T062 [US2] Rodar `poetry run pytest tests/unit/notifications tests/api/routers/test_assignment_email.py tests/api/routers/test_invites_router.py tests/api/routers/test_invite_acceptance.py tests/api/routers/test_timeline_router.py tests/api/routers/test_participant_concurrency.py tests/integration/notifications tests/integration/journeys/etapa_2_planejamento_preparacao` e confirmar verde

**Checkpoint**: quem tem conta entra no processo numa ação, pelos dois caminhos, e é avisado nos dois canais.

---

## Phase 6: User Story 3 - Aceitar o convite recusa o segundo cargo (Priority: P1)

**Goal**: o aceite recusa com `409 role_already_held` quem já tem cargo no processo e deixa o convite pendente.

**Independent Test**: dois convites para o mesmo e-mail sem conta, em cargos diferentes; criar a conta, aceitar o primeiro e depois o segundo; conferir o `409 role_already_held`, o segundo convite `pending` e a ausência de um segundo `INVITE_ACCEPTED`.

### Tests for User Story 3

- [X] T063 [P] [US3] Jornada, com a descrição na docstring (Spec 052, US3), num ambiente novo (`bootstrap_fresh_deploy`): (1) o BraCVAM convida um e-mail sem conta como `sponsor` e como `collaborator`; (2) a pessoa se cadastra (`sign_up`) com esse e-mail e aceita o primeiro convite (`200`); (3) tenta aceitar o segundo e recebe `409 role_already_held`; (4) o BraCVAM vê em `GET .../participants/invites` o segundo convite `pending` e a atribuição de `collaborator` aberta; (5) revoga o convite, e a atribuição segue a regra atual de fechamento. Em `tests/integration/journeys/etapa_2_planejamento_preparacao/test_single_role_invite_acceptance_journey.py`
- [X] T064 [P] [US3] Aceite com cargo ativo no processo: `409 role_already_held`; o convite continua `pending` sem `accepted_at`/`accepted_by`; nenhum `PARTICIPANT_ASSIGNED`, `INVITE_ACCEPTED` ou alert novo; o envio `invite_email` pendente do convite (canal `email`) continua `pending`; a situação da atribuição não muda (US3-1, FR-024), em `tests/api/routers/test_invite_acceptance.py`
- [X] T065 [P] [US3] Pessoa designada direto depois de convidada para o mesmo cargo: o aceite responde `409 role_already_held` (antes, `duplicate`) (Edge Cases), em `tests/api/routers/test_invite_acceptance.py`
- [X] T066 [P] [US3] Com cargo ativo, convite revogado ou aceito responde `409 invite_not_pending` e convite expirado `409 invite_expired`: a checagem do convite vem antes da regra (US3-3, FR-025). Um teste por caso, em `tests/api/routers/test_invite_acceptance.py`
- [X] T067 [P] [US3] Corrida entre a designação direta e o aceite de convite do mesmo usuário no mesmo processo, em cargos diferentes: uma responde sucesso e a outra `409 role_already_held`; uma designação ativa; se o aceite perdeu, o convite continua `pending` (Edge Cases), em `tests/api/routers/test_participant_concurrency.py`

### Implementation for User Story 3

- [X] T068 [US3] Conferir que `accept_invite` em `src/pivma/core/invite_service.py` e `accept_invite_endpoint` em `src/pivma/routers/invites.py` não precisam de mudança: a recusa sai de `create_assignment` antes de o convite mudar e o router não comita (research R1). Rodar `poetry run pytest tests/api/routers/test_invite_acceptance.py tests/api/routers/test_participant_concurrency.py tests/integration/journeys/etapa_2_planejamento_preparacao/test_single_role_invite_acceptance_journey.py` e confirmar verde; se algum teste falhar, corrigir só o necessário e registrar a mudança no plano

**Checkpoint**: os três caminhos que criam designação cumprem a regra (SC-001).

---

## Phase 7: User Story 4 - Trocar o cargo de uma pessoa (Priority: P2)

**Goal**: revogar e designar troca o cargo, na primeira execução e na reexecução.

**Independent Test**: designar como `collaborator`, revogar, designar como `statistician` e conferir o `201`, o histórico e as atribuições.

### Tests for User Story 4

- [X] T069 [P] [US4] Jornada, com a descrição na docstring (Spec 052, US4), num ambiente novo (`bootstrap_fresh_deploy`): (1) o BraCVAM designa a pessoa como `collaborator`; (2) tenta designá-la como `statistician` e recebe `409 role_already_held`; (3) revoga a designação de `collaborator` e a designa como `statistician` (`201`); (4) vê as duas em `GET .../participants/history`; (5) a pessoa entra e vê em `GET /users/{id}/process-roles?active=true` só `statistician` no processo e, com `active=false`, a designação revogada de `collaborator`. Em `tests/integration/journeys/etapa_2_planejamento_preparacao/test_role_swap_journey.py`
- [X] T070 [P] [US4] Reexecução: com a atribuição do cargo novo reaberta pela homologação, revogar o cargo atual da pessoa, designá-la no cargo novo e declarar a conclusão (`POST .../participants/roles/{role_key}/complete`) conclui a atribuição (US4-3, FR-026), em `tests/api/routers/test_participant_router.py`
- [X] T071 [P] [US4] `GET /auth/me` depois da troca: o processo traz `roles` com um item, o cargo novo (FR-027), em `tests/api/routers/test_user_profile.py`

### Implementation for User Story 4

- [X] T072 [US4] Nenhum código novo (FR-026). Rodar `poetry run pytest tests/integration/journeys/etapa_2_planejamento_preparacao/test_role_swap_journey.py tests/api/routers/test_participant_router.py tests/api/routers/test_user_profile.py` e confirmar verde

**Checkpoint**: a troca de cargo funciona em duas ações (SC-005).

---

## Phase 8: User Story 6 - O front e a equipe leem a regra no manual (Priority: P3)

**Goal**: o manual descreve o estado atual, sem acúmulo de cargos de processo e sem convite pendente para quem tem conta.

**Independent Test**: a jornada do T073 verde, `poe docs-build` verde e a busca do T082 sem ocorrências.

As tarefas de página passam pela skill `stop-slop`.

### Tests for User Story 6

- [X] T073 [US6] Jornada de quem lê o manual, com a descrição na docstring (Spec 052, US6) e a exceção ao princípio V registrada no plano (o ator lê páginas, sem rota da API), no padrão de `tests/unit/test_mkdocs_access_matrix.py`: (1) o desenvolvedor do front abre `manual/referencia/erros.md` e encontra a linha de `role_already_held`, e a linha de `duplicate` não cita designação; (2) abre `manual/guias/designar-participantes.md` e encontra `role_already_held`, o e-mail da designação e o convite que volta `accepted` para quem já tem conta; (3) abre `manual/explicacao/autorizacao.md` e não encontra frase sobre mais de um cargo de processo para a mesma pessoa. Em `tests/unit/test_manual_single_role.py`. Escrito antes das páginas, falha até T074–T080

### Implementation for User Story 6


- [X] T074 [P] [US6] `manual/guias/designar-participantes.md`: regra de um cargo por processo; `409 role_already_held` na tabela de erros no lugar da linha de `409 duplicate`; e-mail da designação (quando sai e quando não sai); convite para quem tem conta volta `accepted`, já designa e não tem link a compartilhar; aceite recusado deixa o convite pendente para quem gere revogar; troca de cargo por revogar e designar
- [X] T075 [P] [US6] `manual/referencia/erros.md`: linha de `409 role_already_held`; a linha de `duplicate` deixa de citar designação
- [X] T076 [P] [US6] `manual/explicacao/autorizacao.md` (trechos das linhas 47 e 79) e `manual/guias/acompanhar-andamento.md` (linha 96): a união das concessões só aparece para quem combina um cargo de processo com o perfil Admin ou BraCVAM
- [X] T077 [P] [US6] `manual/referencia/eventos.md`: `existing_account` no contexto de `INVITE_ACCEPTED`; os `NOTIFICATION_*` do e-mail de designação só para quem gere participantes, como os do convite
- [X] T078 [P] [US6] `manual/explicacao/notificacoes.md`: seção do e-mail de designação (quando sai, exclusões, conteúdo sem quem designou e sem link, cancelamento na revogação, `subject_type` `participant_assignment`), no formato da seção "Devolução da submissão"
- [X] T079 [P] [US6] `manual/referencia/listagens-e-referencias.md` (`GET /users/{id}/process-roles`) e `manual/guias/autenticar-no-frontend.md` (`access.scopes`): no máximo um cargo ativo por processo em `roles`; a listagem de revogados pode ter vários
- [X] T080 [P] [US6] `manual/explicacao/escopo.md`: incluir a regra de um cargo por processo e o e-mail da designação no escopo entregue, sem histórico
- [X] T081 [US6] Conferir que a seção "Um cargo por processo (issue #85)" de `docs/observacoes-e-pendencias.md` traz cada decisão das Clarifications da spec: regra e cargos globais, migração sem saneamento, erro com a mensagem da corrida (FR-010), efetividade, aviso nos dois canais e quando o e-mail não sai, convite convertido e reenvio, limite do que a conversão revela, troca de cargo, contratos e código sem mudança (FR-029)
- [X] T082 [US6] `grep -rniE "mais de um cargo|acumul|duplicate" manual/` não encontra frase sobre acúmulo de cargos de processo nem `duplicate` ligado à designação; `poe docs-build` verde (SC-008)

**Checkpoint**: manual atualizado.

---

## Phase 9: Polish & Cross-Cutting Concerns

- [X] T083 Rodar `poe lint` e corrigir os apontamentos dos arquivos tocados
- [X] T084 Rodar `poe test` e comparar com o total anotado em T002: os testes removidos em T014 e T016 estão listados em research R9 e o resto passa; anotar o resultado nas Notas de execução
- [X] T085 `grep -rn "'duplicate'" src/pivma/core/participant_service.py src/pivma/core/invite_service.py`: só o convite pendente repetido usa `duplicate` (FR-012)
- [X] T086 Conferir com `git diff 92cf3c8 --stat`, cruzado com `git diff 8f208bf 92cf3c8 --stat` (arquivos da Spec 051), que nenhum arquivo da Spec 051 mudou além de `src/pivma/core/database/models.py` (índice de `Assignment`), `src/pivma/routers/processes.py` (filtro de notificações) e dos testes e fábricas listados em research R9 (FR-031); `src/pivma/core/access_matrix.py`, `process_progress.py`, `alert_service.py` e `src/pivma/routers/users.py` sem mudança (FR-028)
- [X] T087 Matriz de rastreabilidade: para cada FR-001 a FR-032 e SC-001 a SC-008, apontar a tarefa de teste que o prova (ou a tarefa de conferência, para FR-029 a FR-031) numa tabela nas Notas de execução deste arquivo; requisito sem teste vira tarefa nova antes do fechamento
- [X] T088 Rodar os passos do [quickstart.md](quickstart.md) e atualizar nele os nomes dos arquivos de teste que mudaram
- [X] T089 Na descrição do PR, registrar a exceção ao princípio V do Complexity Tracking do plano (jornadas da US5 e da US6 sem API), para aprovação de quem revisa

## Notas de execução

(preenchidas durante a implementação: T002, T016, T056, T084, T087)

### T002: suíte de partida

`poe test` rodou no começo da implementação, com o índice antigo no banco de
teste (a migração nova ainda fora de `migrations/versions/`): 2644 testes
aprovados e 1 ignorado.

### T016 e T056: ajustes da suíte

Com o índice novo e a conversão do convite, a suíte teve 38 falhas. Todas
vinham de testes que montavam a mesma pessoa em dois cargos ativos do mesmo
processo, ou que convidavam o e-mail de uma conta já existente para provar
o fluxo pendente. Cada ajuste está na tabela de research R9: duas pessoas,
remoção quando o teste só provava a união entre cargos de processo, conta
criada depois do convite ou revisão anterior de migração como alvo. A
referência de caracterização da Spec 051 foi regravada; a diferença é só o
líder do laboratório A passar a ser outra pessoa.

Os testes que esperavam `409 duplicate` na designação passaram a esperar
`role_already_held` (T029).

Achado fora do escopo: pela API, um laboratório excluído responde `404`
como o inexistente, porque o filtro global de soft delete o esconde de
`session.get`. O `409 inactive_entity` de laboratório só aparece quando o
objeto ainda está carregado na sessão, como em
`test_inactive_target_returns_409`. O teste novo de convite (T051) espera o
`404`. O comportamento é anterior a esta spec e não mudou.

### T084: suíte final

`poe test`: 2707 aprovados e 1 ignorado, cobertura de 95%. `poe lint` e
`poe docs-build` verdes. O total passa de 2644 para 2707: entram os testes
novos desta spec e saem os testes que a R9 lista como removidos.

### T087: rastreabilidade

| Requisito | Prova |
|---|---|
| FR-001 | T009, T017, T018, T020 |
| FR-002 | T023 |
| FR-003 | T010, T022 |
| FR-004 | T008, T009, T010 |
| FR-005 | T003, T004, T005 |
| FR-006 | T007 |
| FR-007 | T008 |
| FR-008 | T017, T018, T019 |
| FR-009 | T024 |
| FR-010 | T026, T027 |
| FR-011 | T018 |
| FR-012 | T029, T085 |
| FR-013 | T033, T035 |
| FR-014 | T032, T033, T034, T043 |
| FR-015 | T036, T037, T038, T054 |
| FR-016 | T035, T045 |
| FR-017 | T039, T040 |
| FR-018 | T055 |
| FR-019 | T031, T042, T043, T044, T051 |
| FR-020 | T042, T047 |
| FR-021 | T046 |
| FR-022 | T048, T049 |
| FR-023 | T050, T052 |
| FR-024 | T063, T064, T065, T067 |
| FR-025 | T066 |
| FR-026 | T069, T070 |
| FR-027 | T071, T069 |
| FR-028 | T086 (conferência) |
| FR-029 | T081 (conferência) |
| FR-030 | T073, T082 |
| FR-031 | T086 (conferência) |
| FR-032 | T016, T056 (research R9) |
| SC-001 | T017, T026, T067 |
| SC-002 | T018, T048, T064 |
| SC-003 | T031, T042 |
| SC-004 | T042, T052 |
| SC-005 | T069, T070 |
| SC-006 | T042, T086 |
| SC-007 | T005 |
| SC-008 | T073, T082 |

T089 fica para a descrição do PR, quando ele for aberto.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: sem dependência.
- **US5 (Phase 3)**: depende do Setup. Bloqueia todas as outras histórias, porque troca o índice.
- **US1 (Phase 4)**: depende da US5.
- **US2 (Phase 5)**: depende da US1 (a conversão usa a regra e o erro).
- **US3 (Phase 6)**: depende da US1. Pode correr em paralelo com a US2, mas T067 e T041 tocam o mesmo arquivo de concorrência: um por vez.
- **US4 (Phase 7)**: depende da US1.
- **US6 (Phase 8)**: depende das US1 a US5 terminadas, para descrever o comportamento final.
- **Polish (Phase 9)**: depende de tudo.

### Within Each User Story

- Testes primeiro, falhando antes da implementação (os da US5 de migração falham por falta do arquivo; os de regra recebem `201` ou `duplicate`).
- Modelo antes da migração; serviço antes do router; renderizador antes de `queue_assignment_email`.

### Parallel Opportunities

- Tarefas `[P]` do mesmo arquivo de teste podem ser escritas em paralelo se cada uma criar funções novas; a execução do arquivo é única.
- US3 e US4 podem andar em paralelo depois da US1.
- Todas as páginas da US6 são independentes (T074 a T080); a jornada T073 vem antes delas.

## Parallel Example: User Story 2

```text
T032 renderizador (tests/unit/notifications/test_assignment_email_renderer.py)
T033–T040 e-mail da designação (tests/api/routers/test_assignment_email.py)
T042–T054 conversão do convite (tests/api/routers/test_invites_router.py)
T055 linha do tempo (tests/api/routers/test_timeline_router.py)
T057 renderizador (src/pivma/notifications/renderers.py)
```

## Implementation Strategy

### MVP

Phases 1, 3 e 4 (US5 e US1): índice, migração e regra na designação direta. Isso fecha o bug da issue #85: a designação direta e o aceite passam pela mesma função, e o banco garante a regra nos dois.

### Entrega incremental

1. US5 + US1 → regra garantida.
2. US2 → avisos e convite para quem tem conta.
3. US3 + US4 → aceite e troca provados.
4. US6 + Polish → manual, rastreabilidade e suíte completa.

A PR só sai com todas as fases concluídas: as histórias são incrementos de implementação, não de entrega.

## Phase 10: Convergence

- [X] T090 Reescrever em `manual/explicacao/isolamento-por-laboratorio.md` (seção de regras, linhas 82-85) a frase "Quem é líder por um laboratório e participante por outro vê só as execuções do segundo", que descreve uma pessoa com `lead_laboratory` e `participating_laboratory` no mesmo processo, e trocar "no máximo uma designação ativa de `participating_laboratory` por processo" pela regra de um cargo ativo por processo, com link para `../guias/designar-participantes.md#um-cargo-por-pessoa-no-processo`; confirmar com `poe docs-build` per FR-030, SC-008 (partial)
- [X] T091 Ajustar em `manual/explicacao/alertas.md` (seção Regras) a frase "Quem tem dois cargos que qualificam recebe um alert só" para dizer que a soma é de um cargo de processo com o perfil Admin ou BraCVAM; confirmar com `poe docs-build` per FR-030, US6/AC2 (partial)

## Phase 11: Revisão da PR (posse do e-mail e e-mail com nome)

- [X] T092 [US2] Testar em `tests/api/routers/test_invites_router.py` que o convite para conta sem a posse do e-mail comprovada fica `pending`, sem designação, alert nem e-mail de designação, nos canais `link` e `email` per FR-033, SC-004
- [X] T093 [US2] Testar em `tests/api/routers/test_invites_router.py` que o convite para conta sem a posse comprovada e com cargo no processo responde `201 pending`, sem revelar o cargo per FR-033, R11
- [X] T094 [US2] Reescrever a jornada `tests/integration/journeys/etapa_2_planejamento_preparacao/test_existing_account_designation_journey.py`: a gestora convida quem tem conta, o link vai por e-mail e a pessoa aceita pelo link per US2/AC12
- [X] T095 [US2] Criar `src/pivma/core/contact_verification.py` (placeholder que sempre nega) e condicionar a conversão de `create_invite` a ele; marcar os testes da conversão com a fixture `verified_email_ownership` em `tests/conftest.py` e restaurar `test_invite_timeline_privacy.py` ao aceite pelo link per FR-019, FR-033, R11
- [X] T096 Testar em `tests/unit/schemas/test_user_schemas.py`, `tests/unit/schemas/test_invite_schemas.py` e `tests/api/routers/test_invites_router.py` que o e-mail com nome de exibição responde `422` no cadastro, na edição, na recuperação de senha e no convite per FR-034
- [X] T097 Concentrar os quatro validadores de e-mail em `plain_email` (`src/pivma/schemas.py`) com a recusa da forma com nome per FR-034, R12
- [X] T098 Atualizar o manual (`guias/designar-participantes.md`, `referencia/eventos.md`, `referencia/erros.md`, `explicacao/notificacoes.md`, `explicacao/escopo.md`), `tests/unit/test_manual_single_role.py` e a pendência em `docs/observacoes-e-pendencias.md`; confirmar com `poe docs-build` per FR-030
