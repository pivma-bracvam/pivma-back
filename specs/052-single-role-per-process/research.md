# Research: Um cargo por pessoa em cada processo

Base: `feat/051-access-matrix` em `92cf3c8`. Cada decisão cita o código que a
sustenta.

## R1. Onde a regra é conferida

**Decision**: `create_assignment` (`src/pivma/core/participant_service.py`)
confere a regra logo depois das checagens do usuário (existência e conta
ativa) e antes das checagens do laboratório. Uma consulta busca a designação
ativa do par (processo, usuário), com `revoked_at` e `deleted_at` nulos. Se
houver uma, a função levanta
`ConflictError('O usuário já tem o cargo <role_key> neste processo.', code='role_already_held')`.

**Rationale**: a designação direta, o aceite de convite e o convite convertido
(R6) passam por `create_assignment`. Uma conferência só cobre os três caminhos
(FR-008, FR-019, FR-024). Os routers já traduzem `ConflictError` com
`e.code` (`domain_conflict` em `routers/process_participants.py` e o
`api_error` de `routers/invites.py`), então nenhum router muda para o erro.
A ordem atende a FR-009: permissão e processo encerrado ficam nos routers,
antes da chamada.

**Alternatives considered**:

- Só o índice, sem consulta prévia: na falta de corrida, a mensagem teria de
  vir da consulta depois do `rollback` de qualquer jeito, e o
  `IntegrityError` viraria o caminho comum. Rejeitado: a consulta prévia
  deixa o caminho comum sem exceção do banco.
- Travar a linha do usuário (`SELECT ... FOR UPDATE`) para serializar as
  designações dele: elimina a corrida, mas acrescenta uma trava que nenhuma
  outra rota usa e que esperaria por qualquer escrita na conta. Rejeitado:
  o índice já garante a regra (FR-004).

## R2. Corrida entre duas criações

**Decision**: o `except IntegrityError` de `create_assignment` continua. Antes
do `flush`, a função guarda `process.id` e `user_id` em variáveis locais.
Depois do `rollback`, ela repete a consulta de R1. Com a designação que
venceu, a mensagem nomeia o cargo dela. Sem designação ativa (a vencedora foi
revogada entre o `commit` dela e a consulta), a mensagem é
`'O usuário já tem um cargo neste processo.'`. O código é
`role_already_held` nos dois casos (FR-010).

**Rationale**: o índice parcial em (processo, usuário) é a única restrição
única de `assignments` que a inserção pode violar. As chaves estrangeiras
apontam para processo, usuário e laboratório já conferidos. Os ids ficam em
variáveis porque o `rollback` expira os objetos da sessão, e ler um atributo
expirado numa sessão assíncrona dispara um carregamento implícito, que falha.

**Alternatives considered**: tentar a inserção de novo depois da corrida.
Rejeitado: muda o resultado para `201` num caso que a spec define como `409`
e acrescenta um laço sem pedido.

## R3. Índice e migração

**Decision**: o índice mantém o nome `uq_assignments_active` e passa a cobrir
(`process_instance_id`, `user_id`), com o mesmo `postgresql_where`. A
migração nova (`b4d6f8a0c2e5`, `down_revision = 'f3b5d7e9a1c4'`) faz, em
ordem:

1. Consulta os pares com mais de uma designação ativa:
   `SELECT process_instance_id, user_id, array_agg(role_key ORDER BY role_key)
   FROM assignments WHERE revoked_at IS NULL AND deleted_at IS NULL
   GROUP BY process_instance_id, user_id HAVING count(*) > 1
   ORDER BY process_instance_id, user_id`.
2. Com algum par, levanta `RuntimeError` com uma linha por conflito
   (`process=<id> user=<id> roles=<r1>,<r2>`), sem alterar o esquema.
3. Sem conflito, apaga o índice e o recria com as duas colunas.

O `downgrade` apaga o índice e o recria com (processo, usuário, cargo). Ele
não precisa conferir dados: toda base válida para o índice novo é válida para
o antigo.

**Rationale**: mesmo nome evita mudar referências e testes que citam o
índice; o modelo (`Assignment.__table_args__`) muda só a lista de colunas.
A falha com lista segue o precedente de
`migrations/versions/2d7f9a4c6b81_secure_user_registration.py`, que confere
colisões e levanta `RuntimeError` antes de criar os índices. A lista leva só
ids e chaves de cargo (FR-005). A migração roda numa transação, então a
falha não deixa nada pela metade.

**Alternatives considered**: sanear (revogar as designações excedentes).
Rejeitado pela decisão do usuário registrada nas Clarifications.

## R4. E-mail da designação

**Decision**: `participant_service` ganha:

- `ASSIGNMENT_SUBJECT = 'participant_assignment'`;
- `queue_assignment_email(session, settings, assignment, process, actor_id)`,
  que retorna sem fazer nada quando `actor_id == assignment.user_id` ou quando
  `email_channel_available(settings)` é falso; senão chama
  `enqueue_notification` com `kind=ASSIGNMENT_EMAIL`, `channel='email'`,
  `recipient` igual ao e-mail da conta designada,
  `subject=(ASSIGNMENT_SUBJECT, assignment.id)`,
  `process_instance_id=process.id` e o payload
  `{role_key, process_code, process_title, laboratory_name}`. Não comita.

`notifications/renderers.py` ganha `ASSIGNMENT_EMAIL = 'assignment_email'` e
`render_assignment_email`, no formato dos renderizadores da Spec 046: assunto
`Designação no processo <código> na pi*VMA`, frase de abertura, lista com
Processo, Cargo (por `ROLE_LABELS`) e Laboratório quando houver, e a frase
`Acesse a pi*VMA para ver o processo.`. Sem link e sem quem designou
(FR-014). Valores escapados no HTML, como nos demais.

Chamam `queue_assignment_email` só o router `create_participant` (designação
direta) e a conversão do convite (R6). O aceite de convite e
`instantiate_process` não chamam (FR-015).

**Rationale**: `create_assignment` não recebe `settings` hoje e é chamado
pelo aceite, que não deve enviar. Uma função separada, chamada por quem deve
enviar, evita um parâmetro-bandeira em `create_assignment`. A checagem de
`actor_id` dentro da função cobre quem designa a si mesmo nos dois chamadores
(FR-015). O alert continua em `create_assignment`, e `alert_process` já
exclui o autor (Spec 047), então os dois canais seguem as mesmas exclusões
(FR-013). Pular o envio sem e-mail configurado segue o padrão de
`sample_receipt_service` (Spec 040, R7) (FR-016).

**Alternatives considered**: enviar dentro de `create_assignment` com
`settings` opcional. Rejeitado: `None` passaria a significar "não enviar", uma
regra escondida no tipo do argumento.

## R5. Cancelamento na revogação

**Decision**: `revoke_participant` (`routers/process_participants.py`) chama
`cancel_pending_notifications(session, subject=(ASSIGNMENT_SUBJECT, assignment.id), reason='cancelled_revoked', actor_id=current_user.id)`
depois de gravar `PARTICIPANT_REVOKED` e antes do `commit`.

**Rationale**: é a única rota que revoga designação (`grep` por
`revoked_at = ` em `src/pivma`). `cancel_pending_notifications` já grava
`NOTIFICATION_CANCELLED` para envio com processo e não faz nada sem envio
pendente, então a chamada vale com ou sem e-mail configurado (FR-017). O
motivo `cancelled_revoked` já é usado pela revogação de convite.

## R6. Convite para e-mail de conta ativa

**Decision**: `create_invite` (`src/pivma/core/invite_service.py`), depois das
checagens atuais de canal e laboratório, busca
`User` com `func.lower(User.email) == email.lower()` e `deleted_at` nulo. O
índice `uq_users_email_ci` garante no máximo um resultado. Sem conta, o fluxo
de hoje segue sem mudança (FR-023). Com conta:

1. `assignment = await create_assignment(..., user_id=account.id, actor_id=actor_id, source='invite')`.
   Os erros da designação (R1, R2, vínculo laboratorial) saem daqui, antes de
   qualquer linha de convite (FR-022).
2. Cria o `RoleAssignmentInvite` com `status=ACCEPTED`,
   `accepted_at=datetime.utcnow()`, `accepted_by=account.id`, o token e o
   prazo de hoje, e a auditoria de criação de quem convidou; `flush`.
3. Grava `INVITE_CREATED`, com o contexto de hoje, e `INVITE_ACCEPTED`, com
   `user_id=actor_id` e contexto `invite_id`, `role_key`, `assignment_id` e
   `existing_account: true` (FR-021).
4. `await queue_assignment_email(session, settings, assignment, process, actor_id)`.
5. Retorna `(invite, token)`, como hoje. Não registra e-mail de convite.

O router `create_participant_invite` não muda: a resposta é a de hoje, com
`status` `accepted` (FR-020).

**Rationale**:

- A ordem designação → convite deixa a falha sair antes de qualquer
  `INSERT` de convite. Quando a designação falha por regra, a exceção sai do
  serviço e o router responde sem `commit`; quando falha pelo índice,
  `create_assignment` já faz `rollback`. Nos dois casos nada fica gravado.
- O convite convertido nasce `accepted`, então o índice parcial de convites
  pendentes (`uq_role_assignment_invites_pending`) não o alcança, mesmo com
  um convite antigo pendente para o mesmo cargo e e-mail.
- `create_assignment` chama `_maybe_close_role_assignment_activity` antes de
  o convite existir. Como ele nasce `accepted`, não bloqueia a conclusão;
  o resultado é o mesmo da designação direta (US2-10), e nenhuma
  reavaliação extra é necessária.
- O token não aceita porque `accept_invite` exige `pending` antes de tudo
  (`invite_not_pending`), e a pré-visualização responde `404` para convite não
  pendente (`routers/invites.py`).
- A busca da conta acontece depois da autorização e da checagem de processo,
  que ficam no router; quem não pode designar não descobre se o e-mail tem
  conta (Edge Cases da spec).
- `source='invite'` no `PARTICIPANT_ASSIGNED` é o valor que o aceite já usa;
  a marca `existing_account` no `INVITE_ACCEPTED` distingue a conversão.

**Alternatives considered**:

- Gravar o convite antes da designação: na falha da designação por regra, o
  convite ficaria na sessão até o fim da requisição. Funciona sem `commit`,
  mas a ordem escolhida não depende disso.
- Recusar o convite com erro: descartado pelo usuário nas Clarifications.

## R7. Visibilidade dos envios na linha do tempo

**Decision**: em `routers/processes.py`, o filtro que esconde
`NOTIFICATION_*` de quem não gere participantes passa a comparar
`subject_type` com o conjunto `{INVITE_SUBJECT, ASSIGNMENT_SUBJECT}`, num
`frozenset` nomeado ao lado de `NOTIFICATION_EVENT_TYPES`. O comentário
acima dele é atualizado (FR-018).

**Rationale**: é o mesmo filtro da Spec 049, com um tipo de objeto a mais. Os
eventos `INVITE_*` e `PARTICIPANT_*` já seguem as regras atuais (FR-021):
`INVITE_ACCEPTED` da conversão tem quem convidou como autor, então a pessoa
designada não o vê; ela vê o próprio `PARTICIPANT_ASSIGNED`, como hoje.

## R8. Código sem mudança

**Decision**: `access_matrix.py`, `process_progress.py`,
`alert_service.participant_user_ids`, a deduplicação de alerts e
`routers/users.py` (`/auth/me`, `/users/{id}/process-roles`) não mudam
(FR-027, FR-028). As docstrings que falam em "mais de um cargo" continuam
verdadeiras, porque um cargo de processo ainda se soma aos cargos globais.

**Rationale**: FR-031 pede o mínimo de mudança nos arquivos da Spec 051.

## R9. Testes atuais que montam o acúmulo

**Decision**: a implementação roda a suíte com o índice novo e ajusta cada
falha que vier do acúmulo, pela regra da FR-032. Os casos já localizados:

| Arquivo | Caso | Ajuste |
|---|---|---|
| `tests/integration/database/test_laboratory_access_matrix.py` | `_lead_of_b_participant_of_a` e os três testes que o usam | O mesmo usuário como líder por B e participante por A deixa de existir. Os testes que provavam só a união de cargos de processo são removidos; o que provava o isolamento passa a usar duas pessoas. |
| `tests/integration/database/test_laboratory_access_matrix.py` | `test_invite_for_second_participating_lab_is_duplicate` | Continua com o nome `test_invite_for_second_participating_lab_is_refused`: a segunda designação de participante segue barrada, agora com `role_already_held`. Docstring passa a citar a regra de um cargo. |
| `tests/api/routers/test_laboratory_access_matrix.py` | O perfil `lead_of_b_participant_of_a` do teste parametrizado e `test_lead_and_participant_sees_own_lab_completion` | Saem: provavam só a união de cargos de processo. O isolamento continua provado pelos perfis de uma pessoa só. |
| `tests/api/routers/test_laboratory_access_matrix.py` | `test_lead_of_a_can_be_designated_participant_of_b` | Inverte: o líder por A designado participante por B recebe `409 role_already_held` e nada é gravado. Passa a se chamar `test_lead_of_a_designated_participant_of_b_returns_409`. |
| `tests/api/routers/test_laboratory_access_matrix.py` | `test_second_participating_lab_designation_returns_409` | Espera `role_already_held` no lugar de `duplicate`; a docstring passa a citar a regra de um cargo. |
| `tests/factories/laboratory_run_factory.py` | `lead_and_participant` | Sai: sem uso depois dos ajustes acima e de `_lead_of_b_participant_of_a`. |
| `tests/integration/database/test_participant_constraints.py` | `test_partial_unique_index_rejects_active_duplicate_across_labs` | Continua; ganha os casos de cargos diferentes (barrado) e de designação revogada ou excluída (aceito). |
| `tests/api/routers/test_participant_router.py` | `test_sequential_active_duplicate_returns_409`, `test_rejected_duplicate_assignment_does_not_record_new_event` | Esperam `role_already_held` no lugar de `duplicate`. |
| `tests/integration/journeys/etapa_1_submissao_triagem/test_user_profile.py` | US2 da Spec 045: a proponente designada estatística no próprio processo | A designação passa a ser num processo criado por outra pessoa; a jornada continua provando a ordenação, o cargo ativo e o revogado. |
| `tests/integration/journeys/etapa_2_planejamento_preparacao/test_invite_timeline_privacy.py` | Convida o e-mail da analista, que já tem conta, e depois aceita | A jornada passa a ver a conversão: o convite volta `accepted` e a analista já está designada. A privacidade da linha do tempo continua provada, agora também para os eventos da conversão (US2-11). |
| `tests/factories/structure_approval_factory.py` | `structure_process` designava `lab_users[0]` líder e participante do laboratório A | O líder passa a ser outra pessoa do laboratório A (`ctx.lead_user`). Os testes que usam a fábrica não dependem de o líder ser o participante. |
| `tests/factories/access_matrix_factory.py` e `tests/api/routers/data/access_matrix_characterization.json` | `lab_a` com `lead_laboratory` e `participating_laboratory` | `lab_a` fica só participante e entra a visão `lead_laboratory`. A referência da Spec 051 foi regravada; a diferença é só essa: `lab_a` perde o cargo de líder em `my_roles` e nas listagens, e a designação do líder nomeia a pessoa nova. |
| `tests/integration/journeys/sample_steps.py` e `test_structure_approval_journey.py`, `test_group_manager_governance_journey.py` | O analista do laboratório A designado líder e participante | Uma pessoa a mais, vinculada ao laboratório A, é a líder. |
| `tests/api/routers/test_access_matrix_cells.py` | `test_patrocinador_e_laboratorio_a_ve_a_uniao_dos_cargos` | Sai: provava só a união de cargos de processo. |
| `tests/api/routers/test_alerts_task_opened.py` | `test_two_qualifying_cargos_give_one_alert` | Sai: dois cargos de processo da mesma pessoa. |
| `tests/api/routers/test_lab_designation_validity.py` | `test_other_effective_cargo_keeps_its_access` | Sai: outro cargo de processo da mesma pessoa. |
| `tests/api/routers/test_laboratory_isolation.py` | `test_lab_user_who_is_also_group_manager_sees_every_lab` | Sai: laboratório e Grupo Gestor na mesma pessoa. |
| `tests/api/routers/test_tasks_laboratory.py` | `test_lab_user_with_other_edit_role_can_act` | Sai: idem. |
| `tests/api/routers/test_process_progress.py` | `test_lista_mostra_processo_uma_vez_com_dois_cargos` | Sai: dois cargos ativos no mesmo processo. |
| `tests/integration/database/test_participant_authorization.py` | `test_true_conflict_in_other_active_cycle_prevails_over_false` | Sai: dois ciclos ativos da mesma pessoa no processo. |
| `tests/integration/database/test_user_cargos.py` | `test_user_cargos_union_of_multiple_roles` | Passa a provar a união do cargo de processo com o perfil BraCVAM. |
| `tests/api/routers/test_activity_parallel_visibility.py` | `test_parallel_activities_both_in_progress_for_user_with_both_grants` | Duas pessoas, uma por cargo: cada uma vê a sua tarefa, e as duas atividades seguem em andamento. |
| `tests/api/routers/test_user_profile.py` | Cinco testes de `GET /users/{id}/process-roles` com dois cargos ativos no processo | Os cargos do mesmo item passam a ser revogados e a consulta usa `active=false`, onde o item ainda reúne vários cargos. |
| `tests/integration/migrations/test_participant_migration.py` | Sobe até `head` com um usuário proponente e gestor no mesmo processo | Sobe até `f3b5d7e9a1c4`, a revisão anterior: a migração nova recusa esse acúmulo de propósito. |
| `tests/api/routers/test_participant_timeline.py` | `_invite_flow` e `_email_invite_accepted` convidam contas já existentes | As contas nascem depois dos convites. |
| `tests/api/routers/test_invite_acceptance.py` | `test_accept_with_existing_account_login_works` e `test_accept_laboratory_role_with_affiliation_succeeds` | As contas nascem depois do convite; o primeiro passa a se chamar `test_accept_after_login_with_account_created_later`. |
| `tests/api/routers/test_participant_router.py` | Testes de histórico (ordem e paginação) que davam vários cargos ativos à mesma pessoa | Revogam o cargo anterior antes do próximo. |
| Demais testes de convite que usam o e-mail de uma conta existente para provar o fluxo pendente (helpers de `tests/api/routers/test_invites_router.py`, `test_invite_acceptance.py`, `tests/integration/notifications/test_invite_email_flow.py`) | Os que falharem com o índice e a conversão | Passam a convidar e-mail sem conta e a criar a conta antes do aceite (FR-032). |

**Rationale**: a lista completa só aparece com o índice novo no banco de
teste. Cada ajuste acompanha a mudança que o exige: o acúmulo vai com o
índice (US5), o `duplicate` com a regra (US1) e o convite pendente com a
conversão (US2).

## R10. Manual

**Decision**: páginas a atualizar (FR-030):

| Página | Mudança |
|---|---|
| `manual/guias/designar-participantes.md` | Regra de um cargo; `409 role_already_held` na tabela de erros (sai a linha de `duplicate`); e-mail da designação; convite para quem tem conta volta `accepted` e já designa; aceite recusado deixa o convite pendente; troca de cargo por revogar e designar. |
| `manual/referencia/erros.md` | Linha de `role_already_held`; `duplicate` deixa de citar designação. |
| `manual/explicacao/autorizacao.md` (linhas 47 e 79) | A união passa a ser só entre o cargo de processo e o perfil Admin ou BraCVAM. |
| `manual/guias/acompanhar-andamento.md` (linha 96) | Idem. |
| `manual/referencia/eventos.md` | `existing_account` no contexto de `INVITE_ACCEPTED`; `NOTIFICATION_*` do e-mail de designação só para quem gere participantes. |
| `manual/explicacao/notificacoes.md` | Seção do e-mail de designação: quando sai, quando não sai, conteúdo, cancelamento na revogação, `subject_type` `participant_assignment`. |
| `manual/referencia/listagens-e-referencias.md` (linha 90) e `manual/guias/autenticar-no-frontend.md` (linha 45) | No máximo um cargo ativo por processo em `roles`. |
| `manual/explicacao/escopo.md` | Conferir se cita o acúmulo; ajustar se citar. |

`poe docs-build` confirma links e âncoras.

## R11. Posse do e-mail antes da conversão

**Decision**: `create_invite` só converte o convite quando
`contact_verification.email_ownership_verified(account)` responde `True`. A
função fica em `src/pivma/core/contact_verification.py` e hoje responde
`False` para toda conta, então a conta encontrada é tratada como ausente e o
convite segue o fluxo pendente (FR-023, FR-033). O restante de R6 continua no
código, alcançável quando a função mudar.

**Rationale**: o cadastro é público e não confirma o e-mail. Sem a prova,
quem cadastrasse o e-mail de outra pessoa receberia o cargo no momento do
convite. O token do convite chega só a quem recebe o link e serve de prova
no aceite. Os canais de verificação (SMTP, WhatsApp, Telegram) estão em
análise e podem não ser adotados: a função isola essa decisão num ponto só.
Para adotar, troca-se o corpo; para desistir, apaga-se o módulo e o ramo
que o chama.

**Consequências**: a criação não revela se o e-mail tem conta nem o cargo
que a pessoa ocupa; o `409 role_already_held` fica para o aceite. Os testes
da conversão usam a fixture `verified_email_ownership`, que simula um canal
adotado; os testes do estado atual rodam sem ela.

**Alternatives considered**:

- Implementar agora a verificação de e-mail no cadastro: feature própria
  (token, envio, contas existentes, reenvio), fora do escopo da #85.
- Apagar a conversão: perderia o trabalho de R6, que volta a servir quando
  um canal for adotado.
- Coluna `email_verified` em `users`: exigiria migração para um campo que
  ninguém preenche. Rejeitado até existir canal.

## R12. E-mail com nome de exibição

**Decision**: `plain_email` em `src/pivma/schemas.py` concentra o validador
dos quatro campos de e-mail (`UserSchema`, `UserUpdate`,
`ForgotPasswordRequest`, `InviteCreate`) e recusa com `422` o valor que
contém `<` antes de validar com `EmailStr` (FR-034).

**Rationale**: `EmailStr` aceita `Maria <maria@x.org>` e devolve só o
endereço, mas o validador grava a string digitada para preservar as
maiúsculas. A string com o nome nunca bate com o e-mail da conta. Recusar é
mais simples que extrair o endereço, porque o `EmailStr` também troca o
domínio para minúsculas.

