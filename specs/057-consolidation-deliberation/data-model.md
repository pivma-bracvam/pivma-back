# Data Model: Consolidação técnica e deliberação final (Spec 057)

Todo texto escrito (consolidação, pedido, resposta e deliberação) tem até 20.000 caracteres, conferidos na API.

Uma migração Alembic, depois da head `64e10c070af7`, cria três tabelas com `AuditMixin`. Nenhuma tabela existente muda. O downgrade as apaga.

## `technical_consolidations`

| Coluna | Tipo | Regra |
|---|---|---|
| `id` | UUID | PK |
| `process_instance_id` | UUID | FK `process_instances.id` |
| `activity_run_id` | UUID | FK `activity_runs.id`; uma linha não excluída por execução (índice único parcial) |
| `status` | `String(16)` | `DRAFT` ou `SUBMITTED` (`CHECK`), padrão `DRAFT` |
| `divergences`, `limitations`, `complementary_requests` | `Text` | nulos no rascunho |
| `submitted_at` | `DateTime` | nulo até o envio |

`CHECK` de envio: `SUBMITTED` exige `divergences`, `limitations` e `submitted_at`.

Transições: (nenhum) → `DRAFT` no primeiro salvamento; `DRAFT` → `DRAFT`, que substitui os três textos juntos; `DRAFT` → `SUBMITTED`, que conclui a execução. `SUBMITTED` não muda.

## `clarification_requests`

| Coluna | Tipo | Regra |
|---|---|---|
| `id` | UUID | PK |
| `process_instance_id`, `activity_run_id` | UUID | FK; a execução é a da consolidação |
| `recipient_user_id` | UUID | FK `users.id`; sem FK para a designação (research R9) |
| `message` | `Text` | obrigatório |
| `answer`, `answered_at` | `Text`, `DateTime` | os dois nulos ou os dois preenchidos (`CHECK`) |

Quem pediu é `created_by`. Índice em (`process_instance_id`, `created_at`).

O estado é calculado: `answered`, com resposta; `open`, com a execução em andamento; `closed`, nos demais casos.

## `final_deliberations`

| Coluna | Tipo | Regra |
|---|---|---|
| `id` | UUID | PK |
| `process_instance_id` | UUID | FK; uma linha não excluída por processo (índice único parcial) |
| `activity_run_id` | UUID | FK `activity_runs.id` |
| `verdict` | `String(32)` | `validated`, `validated_with_restrictions` ou `not_validated` (`CHECK`) |
| `justification`, `recommendations` | `Text` | obrigatórios |
| `report_artifact_id` | UUID | FK `artifacts.id`, obrigatório |
| `is_public` | `Boolean` | nasce `false`; só o BraCVAM muda |
| `decided_by`, `decided_at` | UUID, `DateTime` | quem e quando |

## `artifacts` (sem mudança de esquema)

`key = 'final_report'`, na execução da deliberação, um por processo.

## Linha do tempo (`audit_events`)

| Evento | Execução | `context_data` |
|---|---|---|
| `CONSOLIDATION_DRAFT_SAVED` | consolidação | vazio |
| `CONSOLIDATION_SUBMITTED` | consolidação | vazio |
| `CLARIFICATION_REQUESTED`, `CLARIFICATION_ANSWERED` | consolidação | `clarification_id` |
| `FINAL_DELIBERATION_RECORDED` | deliberação | `verdict` |
| `FINAL_DELIBERATION_PUBLICATION_CHANGED` | deliberação | `is_public` |

Vê cada evento quem lê a atividade pela matriz. Nenhum contexto traz texto escrito nem destinatário.

## Alerts e e-mails

| Alert | Destinatário | E-mail |
|---|---|---|
| `clarification_requested` | a pessoa a quem se pediu | `clarification_requested_email` |
| `clarification_answered` | Grupo Gestor efetivo | não |
| `final_deliberation_recorded` (`params.verdict`) | participantes efetivos, menos quem deliberou | `final_deliberation_email` |

Os e-mails trazem código e título do processo (o segundo, também o resultado), sem o texto do pedido, sem quem deliberou e sem anexo.
