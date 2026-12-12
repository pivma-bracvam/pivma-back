# Data Model: Reestruturação interna (Spec 059)

A spec não cria tabela nem coluna. Ela muda três coisas no banco: o `activity_type` de duas atividades, os `CHECK` das colunas de status e a divisão dos modelos em arquivos.

## Estados e transições

Ficam em `core/workflow/states.py`. Os valores são as strings de hoje, então nada muda para o frontend. As tabelas abaixo vêm das escritas de status em `develop` (`aa034d2`). A etapa 6 do [tasks.md](tasks.md) confirma cada linha com um teste de caracterização antes de ligar a validação; uma transição que o código fizer e a tabela não tiver entra na tabela com o arquivo e a linha de origem anotados na mensagem do commit.

### Processo (`process_instances.status`)

Já tem `CHECK` (`ck_process_instances_status`). A tabela entra no workflow para `close_process` e `cancel_process` validarem a origem.

| De | Para | Quem pede |
|---|---|---|
| `OPEN` | `CLOSED` | triagem `REJECTED`, retorno `WITHDRAW`, deliberação final |
| `OPEN` | `CANCELLED` | exclusão |
| `CLOSED` | `ARCHIVED` | arquivamento |
| `CANCELLED` | `ARCHIVED` | arquivamento |

### Fase (`phases.status`)

| De | Para | Quem pede |
|---|---|---|
| `NOT_STARTED` | `IN_PROGRESS` | abertura da primeira atividade da fase |
| `IN_PROGRESS` | `COMPLETED` | triagem aprovada, homologação aprovada, encerramento |
| `NOT_STARTED` | `COMPLETED` | encerramento pela deliberação (comportamento atual preservado) |
| `NOT_STARTED`, `IN_PROGRESS` | `CANCELLED` | exclusão do processo; desistência do proponente |

`COMPLETED` e `CANCELLED` são finais.

### Atividade (`activity_instances.status`)

| De | Para | Quem pede |
|---|---|---|
| `BLOCKED` | `IN_PROGRESS` | dependências satisfeitas; evento (retorno, resolução de recebimento) |
| `IN_PROGRESS` | `COMPLETED` | conclusão da execução, quando o handler libera; cancelamento da execução de revisão quando a anterior está concluída (revisão direta, research R4) |
| `IN_PROGRESS` | `BLOCKED` | triagem `NEEDS_REVISION`; fim da revisão do retorno; homologação reprovada |
| `COMPLETED` | `IN_PROGRESS` | ponto reprovado na homologação; reabertura de execução por laboratório |
| `COMPLETED` | `BLOCKED` | rebloqueio dos dependentes de uma execução por laboratório reaberta |
| `BLOCKED`, `IN_PROGRESS` | `CANCELLED` | exclusão do processo; encerramento cancela as execuções abertas |

`CANCELLED` é final.

### Execução (`activity_runs.status`)

Estado inicial: `IN_PROGRESS`, ou `BLOCKED` para execução por laboratório que espera a anterior do mesmo laboratório.

| De | Para | Quem pede |
|---|---|---|
| `BLOCKED` | `IN_PROGRESS` | dependências do laboratório resolvidas |
| `IN_PROGRESS` | `COMPLETED` | conclusão |
| `BLOCKED`, `IN_PROGRESS` | `WAIVED` | laboratório dispensado |
| `BLOCKED`, `IN_PROGRESS` | `CANCELLED` | exclusão do processo; encerramento; revisão direta; rebloqueio |
| `COMPLETED` | `SUPERSEDED` | reabertura da execução por laboratório |

`COMPLETED` só sai para `SUPERSEDED`. `WAIVED`, `CANCELLED` e `SUPERSEDED` são finais (hoje `IMMUTABLE_RUN_STATUSES`).

### Tarefa (`tasks.status`)

| De | Para | Quem pede |
|---|---|---|
| `READY` | `COMPLETED` | conclusão da execução |
| `READY` | `CANCELLED` | execução cancelada ou dispensada; exclusão do processo |

## API pública do workflow

`core/workflow/engine.py`. Toda função recebe a sessão e o autor (`actor_id`, ou `None` para ação automática) e grava os mesmos `AuditEvent` de hoje.

| Função | Faz | Substitui |
|---|---|---|
| `instantiate(session, process, payload, actor_id)` | cria fases, atividades e dependências; abre as sem dependência | parte de `instantiate_process`, `_create_phases_and_activities`, `_init_first_activity` |
| `open_activity(session, act, *, reason, actor_id, task_title=None)` | `BLOCKED` → `IN_PROGRESS`, nova execução com `run_number` seguinte, tarefa e alerta; chama `handler.on_open` | `_activate_activity`, `_init_first_activity`, `_open_new_submission_run`, `open_return_review` (parte), `_open_resolution_run` |
| `complete_run(session, run, *, actor_id, advance=True)` | conclui execução e tarefas; se `advance` e `handler.should_advance`, conclui a atividade e libera os dependentes | `_complete_activity_run` + `_advance_dependent_activities` |
| `advance_from(session, act, *, actor_id)` | libera os dependentes de uma atividade já concluída | chamadas soltas de `_advance_dependent_activities` |
| `block_activity(session, act, *, reason, actor_id)` | `IN_PROGRESS` → `BLOCKED` | escritas diretas em triagem, retorno e homologação |
| `reopen_activity(session, act, *, reason, actor_id)` | `COMPLETED` → `IN_PROGRESS` com execução nova | reabertura de pontos na homologação |
| `cancel_run(session, run, *, actor_id)` | cancela a execução e as tarefas; a atividade volta ao status da última execução não cancelada | revisão direta (research R4), `_close_open_run` |
| `cancel_open_work(session, process, *, actor_id)` | cancela fases, atividades, execuções e tarefas não finais | `_cancel_pending_children` |
| `close_process(session, process, *, reason, actor_id, outcome)` | fecha o processo e aplica às fases e atividades o resultado de hoje para cada encerramento (tabela abaixo) | `deliberation_service._close_process`, `_handle_rejected_decision` (parte), desistência em `decide_return_review` |

`outcome` preserva o que cada encerramento faz hoje (Clarifications):

| Encerramento | Fases | Atividades |
|---|---|---|
| Rejeição na triagem | não mudam (issue #111) | não mudam |
| Desistência | as não concluídas viram `CANCELLED` | as não concluídas viram `CANCELLED` |
| Deliberação final | todas viram `COMPLETED` | as que têm execução aberta viram `CANCELLED`; as `BLOCKED` não mudam |

As execuções por laboratório ficam em `core/workflow/laboratory.py`, com funções públicas equivalentes (`start_laboratory_run`, `waive_laboratory`, `reopen_laboratory_run`, `complete_laboratory_run`). `engine.py` delega a elas quando a atividade tem `execution_scope = per_laboratory`.

### Handler

```python
class ActivityHandler(Protocol):
    async def on_open(self, session: AsyncSession, run: ActivityRun) -> None:
        """Cria o que a execução precisa: formulário, artefatos."""

    async def should_advance(self, session: AsyncSession, run: ActivityRun) -> bool:
        """False quando a conclusão espera um evento (ex.: pré-avaliação por IA)."""
```

| `activity_type` | Handler em |
|---|---|
| `form` | `core/services/processes/forms.py` |
| `submission` | `core/services/submission/submission.py` |
| `triage` | `core/services/submission/triage.py` |
| `return_review` | `core/services/submission/return_review.py` |
| `role_assignment` | `core/services/governance/role_assignment.py` |
| `structure_approval` | `core/services/governance/structure_approval.py` |
| `sample_definition` | `core/services/samples/definition.py` |
| `sample_receipt`, `sample_receipt_resolution` | `core/services/samples/receipt.py` |
| `sample_disposal` | `core/services/samples/disposal.py` |
| `results_upload` | `core/services/execution/results.py` |
| `adhoc_evaluation` | `core/services/conclusion/adhoc_evaluation.py` |
| `technical_consolidation` | `core/services/conclusion/consolidation.py` |
| `final_deliberation` | `core/services/conclusion/deliberation.py` |

`EVENT_OPENED_ACTIVITY_TYPES` sai do motor: o handler declara `opened_by_event = True` e o motivo do bloqueio inicial.

## Migrações

As duas migrações entram na etapa 6, nesta ordem.

### M1. `activity_type` da submissão e da triagem

```sql
UPDATE activity_instances SET activity_type = 'submission'
 WHERE key = 'proposal_submission' AND activity_type = 'form';
UPDATE activity_instances SET activity_type = 'triage'
 WHERE key = 'triage_evaluation' AND activity_type = 'form';
```

Os cinco YAMLs declaram os tipos novos e sobem de versão. O `downgrade` volta as duas linhas para `form`.

### M2. `CHECK` nas colunas de status

Antes de criar cada `CHECK`, a migração conta as linhas fora dos valores aceitos e falha com a contagem por valor. Ela não converte nem apaga nada.

| Tabela | Valores aceitos |
|---|---|
| `phases` | `NOT_STARTED`, `IN_PROGRESS`, `COMPLETED`, `CANCELLED` |
| `activity_instances` | `BLOCKED`, `IN_PROGRESS`, `COMPLETED`, `CANCELLED` |
| `activity_runs` | `BLOCKED`, `IN_PROGRESS`, `COMPLETED`, `CANCELLED`, `WAIVED`, `SUPERSEDED` |
| `tasks` | `READY`, `COMPLETED`, `CANCELLED` |
| `artifacts` | levantar no código (`SUBMITTED`, `SUPERSEDED` vistos) e no banco do preview |
| `field_reviews` | levantar no código e no banco do preview |
| `role_assignment_invites` | levantar (`pending`, `accepted`, `revoked` vistos) |
| `sample_receipt_nonconformities` | levantar (`OPEN`, `RESOLVED` vistos) |
| `evaluation_versions` | levantar (`draft`, `published` vistos) |
| `evaluation_runs` | levantar (`in_progress`, `completed`, `failed` vistos) |
| `notifications` | levantar (`pending`, `sent`, `failed`, `cancelled` vistos) |

"Levantar" quer dizer: buscar no código todos os valores escritos na coluna e rodar `SELECT status, count(*) ... GROUP BY status` no preview. A lista final entra no commit da etapa 6.

## Divisão dos modelos

`core/database/models.py` vira `infra/db/`. `migrations/env.py` importa `infra.db.models`, cujo `__init__` importa todos os arquivos, para o Alembic enxergar a mesma metadata.

| Arquivo | Classes |
|---|---|
| `base.py` | `table_registry`, `AuditMixin` |
| `models/accounts.py` | `User`, `AccessProfile`, `Permission`, `AccessProfilePermission`, `UserAccessProfile`, `RbacChange`, `PasswordResetToken` |
| `models/catalog.py` | `Institution`, `Laboratory`, `UserInstitutionalAffiliation`, `InstitutionalChange`, `ProcessTemplate`, `ProcessTemplateVersion`, `FormTemplate`, `FormField`, `CollectionTemplate`, `CollectionTemplateColumn`, `EvaluationDefinition`, `EvaluationVersion`, `EvaluationCriterion`, `EvaluationReference`, `EvaluationAssignment`, `EvaluationTestRun` |
| `models/notifications.py` | `NotificationPreference`, `Notification`, `Alert` |
| `models/workflow.py` | `Phase`, `ActivityInstance`, `ActivityDependency`, `ActivityRun`, `Task` |
| `models/processes.py` | `ProcessInstance`, `ProcessCodeSequence`, `FormInstance`, `FormValue`, `FieldReview`, `Artifact`, `Decision` |
| `models/audit.py` | `AuditEvent` |
| `models/submission.py` | `EvaluationRun`, `EvaluationRunItem`, `DirectReviewRequest`, `ReviewerFeedback` |
| `models/governance.py` | `Assignment`, `ConflictInterestDeclaration`, `RoleAssignmentInvite` |
| `models/samples.py` | `StudySubstance`, `BlindSampleCode`, `BlindLabel`, `SampleReceipt`, `SampleReceiptNonconformity`, `SampleDisposal`, `SampleDisposalItem` |
| `models/execution.py` | `LaboratoryWaiver`, `LaboratoryResultSubmission` |
| `models/conclusion.py` | `AdhocOpinion`, `TechnicalConsolidation`, `ClarificationRequest`, `FinalDeliberation` |

Relacionamentos entre arquivos usam o nome da classe em string, como já fazem hoje. O critério de pronto da divisão: `alembic revision --autogenerate` gera uma migração vazia.
