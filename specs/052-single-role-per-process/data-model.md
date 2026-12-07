# Data Model: Um cargo por pessoa em cada processo

Nenhuma tabela ou coluna nova. Mudam um índice, o uso de dois valores
existentes e a regra de criação de duas entidades.

## Assignment (`assignments`)

| Item | Antes | Depois |
|---|---|---|
| `uq_assignments_active` | Único em (`process_instance_id`, `user_id`, `role_key`) onde `revoked_at IS NULL AND deleted_at IS NULL` | Único em (`process_instance_id`, `user_id`), mesmo filtro, mesmo nome (FR-004) |

**Regra de criação** (`create_assignment`, ordem das checagens):

1. Usuário existe → senão `404`.
2. Conta ativa → senão `409 inactive_entity`.
3. **Nenhuma designação ativa da pessoa no processo** → senão
   `409 role_already_held`, com o cargo ativo na mensagem (FR-008, FR-009).
4. Cargo de laboratório: laboratório existe, está ativo e a pessoa tem
   vínculo vigente → erros de hoje.
5. Inserção; violação do índice → `409 role_already_held` (FR-010, research
   R2).

Designação revogada (`revoked_at`) ou excluída (`deleted_at`) não ocupa cargo.
A efetividade não entra na regra.

**Transições**: nenhuma nova. Trocar o cargo de uma pessoa é revogar
(`revoked_at` preenchido) e criar outra designação (FR-026).

## RoleAssignmentInvite (`role_assignment_invites`)

Sem mudança de esquema. Novo caminho de criação:

| E-mail do convite | Estado gravado | `accepted_by` / `accepted_at` | Designação | E-mail registrado |
|---|---|---|---|---|
| Sem conta ativa, ou de conta sem a posse do e-mail comprovada (hoje, toda conta; R11) | `pending` | nulos | nenhuma | convite (canal `email`), como hoje |
| De conta ativa (`lower(email)`, `deleted_at` nulo) com a posse comprovada | `accepted` | conta / momento da criação | criada na mesma transação | designação (R4), se o e-mail estiver configurado e quem convida não for a própria conta |

Os estados e as transições de hoje (`pending` → `accepted` | `revoked`) não
mudam. O convite convertido nunca passa por `pending`. O índice
`uq_role_assignment_invites_pending` não muda (FR-025).

## Notification (`notifications`)

Sem mudança de esquema. Valores novos:

| Campo | Valor | Uso |
|---|---|---|
| `kind` | `assignment_email` | E-mail da designação (FR-014) |
| `subject_type` | `participant_assignment` | Liga o envio à designação (`subject_id` = `assignments.id`) |
| `error_code` na revogação | `cancelled_revoked` (já existe) | Cancelamento do envio pendente da designação revogada (FR-017) |

**Payload cifrado**: `role_key`, `process_code`, `process_title`,
`laboratory_name` (nulo fora dos cargos de laboratório). Sem quem designou e
sem link.

## AuditEvent (`audit_events`)

Nenhum tipo novo. Contexto acrescido:

| Evento | Campo novo | Quando |
|---|---|---|
| `INVITE_ACCEPTED` | `existing_account: true` | Só no convite convertido. No aceite comum o campo não aparece. |

Eventos do convite convertido, todos com quem convidou como autor:
`PARTICIPANT_ASSIGNED` (`source: invite`), `INVITE_CREATED` e
`INVITE_ACCEPTED`. Com e-mail configurado e envio, o worker gera depois os
`NOTIFICATION_*` com `subject_type` `participant_assignment`.
