# Data Model: Preferências de notificação (Spec 058)

## `notification_preferences` (nova)

Herda `AuditMixin`.

| Campo | Tipo | Regra |
|---|---|---|
| `id` | UUID | chave primária |
| `user_id` | UUID | FK `users.id`, obrigatório |
| `category` | `String(16)` | `CHECK` em `tasks`, `progress`, `bench` |
| `enabled` | `Boolean` | obrigatório |

- **Índice único parcial** `uq_notification_preferences_active`: (`user_id`, `category`) onde `deleted_at IS NULL`. Serve também à consulta de R1.
- **Escolha atual**: a linha ativa. Sem linha, ligada.
- **Histórico**: as linhas excluídas. `created_at` e `created_by` dizem quando e por quem; `deleted_at`, até quando valeu. Os dois guardam o horário da mudança, e não o do início da transação (R5).
- `assignments` não entra no `CHECK`: o banco também recusa uma preferência para ela.

### Mudança de escolha

| Situação | Efeito |
|---|---|
| Valor igual ao atual, com ou sem linha | nenhum |
| Valor diferente, sem linha | insere |
| Valor diferente, com linha | exclui a ativa, faz `flush` e insere |

O `flush` entre as duas escritas evita a violação do índice único.

## Categorias (constantes)

| `key` | Nome | `kind` | Pode desligar |
|---|---|---|---|
| `tasks` | Tarefas | `task_opened` | Sim |
| `progress` | Andamento do processo | `submission_status_changed`, `structure_approved`, `process_withdrawn`, `adhoc_evaluation_closed`, `clarification_answered` | Sim |
| `progress` | Andamento do processo | `clarification_requested`, `final_deliberation_recorded` | Não |
| `assignments` | Designações | `assignment_created`, `assignment_revoked`, `assignment_effectiveness_changed` | Não |
| `bench` | Bancada | `laboratory_run_completed`, `laboratory_run_waived`, `sample_nonconformity_decided` | Sim |

## Migração

Uma revisão, a partir de `7c2e5a91d4b8`. Cria a tabela; o downgrade a remove. Nenhum dado existente muda.
