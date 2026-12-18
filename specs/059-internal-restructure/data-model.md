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
| `open_activity(session, act, *, reason, actor_id, task_title=None, automatic=False, a_data=None, recipients_filter=None)` | `BLOCKED` ou `COMPLETED` → `IN_PROGRESS`, nova execução com `run_number` seguinte, tarefa e alerta; chama `handler.on_open`. `recipients_filter` restringe os destinatários do alerta | `_activate_activity`, `_init_first_activity`, `open_return_review` (parte), `_open_resolution_run` |
| `complete_run(session, run, act, *, actor_id, complete_activity=True)` | conclui a execução e as tarefas `READY`; com `complete_activity`, conclui a atividade. Não libera os dependentes | `_complete_activity_run` |
| `advance_from(session, process, act, *, actor_id, task_titles=None, automatic=False)` | libera os dependentes de uma atividade já concluída | `_advance_dependent_activities` |
| `block_activity(act, *, reason, actor_id)` | `IN_PROGRESS` → `BLOCKED`, sem consulta ao banco | escritas diretas em triagem, retorno e homologação |
| `reopen_activity(session, act, *, reason, actor_id, a_data=None, task_title=None)` | exige `COMPLETED`; abre com `open_activity` | reabertura de pontos na homologação, `_open_new_submission_run` |
| `complete_phase(session, act, *, actor_id)` | conclui a fase da atividade | triagem e homologação aprovadas |
| `close_run(session, run, status, actor_id)` | encerra a execução no status dado e cancela as tarefas `READY` | `laboratory.close_open_run` |
| `cancel_run(session, run, act, *, actor_id)` | cancela a execução e as tarefas `READY`. Sem outra execução aberta, a atividade aberta por evento volta a `BLOCKED` com o `initial_blocked_reason` do handler, e as demais vão a `COMPLETED` se já tiveram execução concluída | revisão direta (research R4), cancelamento do retorno da IA |
| `cancel_open_work(session, process, *, actor_id)` | cancela fases, atividades, execuções e tarefas não finais | `_cancel_pending_children` |
| `close_process(session, process, *, closure, reason, actor_id)` | fecha o processo e aplica às fases e atividades o efeito de cada encerramento (tabela abaixo); na desistência, devolve as contagens de `cancel_open_work` | `deliberation_service._close_process`, `_handle_rejected_decision` (parte), desistência em `decide_return_review` |

`closure` (`Closure.TRIAGE_REJECTED`, `WITHDRAWN`, `DELIBERATED`) preserva o que cada encerramento faz hoje (Clarifications):

| Encerramento | Fases | Atividades |
|---|---|---|
| Rejeição na triagem | não mudam (issue #111) | não mudam |
| Desistência | as não concluídas viram `CANCELLED` | as não concluídas viram `CANCELLED` |
| Deliberação final | todas viram `COMPLETED` | as que têm execução aberta viram `CANCELLED`; as `BLOCKED` não mudam |

A mecânica das execuções por laboratório fica em `core/workflow/laboratory.py` (`start_run`, `waive_run`, `reopen_run`, `finish_run`, `advance_activity`, `reblock_dependents`). `engine.advance_from` delega a `advance_activity` quando a atividade tem `execution_scope = per_laboratory`. Os casos de uso com checagem e alerta (`waive_laboratory`, `reopen_laboratory_run`, `complete_laboratory_run`) ficam em `core/services/execution/laboratory_runs.py`.

### Handler

`core/workflow/handlers.py`:

```python
class ActivityHandler(Protocol):
    # Motivo do bloqueio inicial da atividade que só abre por evento; None nas demais.
    initial_blocked_reason: str | None
    # Títulos das tarefas que o avanço depois do envio abre; None usa o nome da atividade.
    advance_task_titles: Mapping[str, str] | None

    async def on_open(self, session, act, run, a_data, actor_id) -> None:
        """Cria o que a execução precisa: formulário, artefatos."""

    async def on_submit(self, session, submitted: SubmittedForm, actor_id) -> tuple[Artifact | None, EvaluationRun | None]:
        """Registra o envio do formulário; devolve o dossiê e a avaliação por IA."""

    async def should_advance(self, session, run) -> bool:
        """Se o envio libera as dependentes agora."""


class WorkflowNotifier(Protocol):
    async def task_opened(
        self, session, task, actor_id, *, recipients_filter=None
    ) -> None: ...
```

`FormHandler`, no mesmo módulo, cria o `FormInstance` quando a atividade declara `form_template_key`, que é o que o motor fazia para todo tipo; `FormHandler.create_form` expõe esse passo. `core/services/__init__.py` monta `ACTIVITY_HANDLERS` com os 14 tipos abaixo e `NOTIFIER`, que chama `alerts.alert_task_opened`. Todos usam `FormHandler`, menos `submission`: o `SubmissionHandler` de `core/services/submission/submission.py` cria o formulário e copia os valores da execução anterior. Quando um tipo precisar de comportamento próprio na abertura, o serviço do grupo declara o handler dele e o mapa passa a apontar para lá.

| `activity_type` | Abre por |
|---|---|
| `form`, `submission`, `triage` | dependências |
| `return_review` | evento (`Sem retorno pendente.`) |
| `role_assignment`, `structure_approval` | dependências |
| `sample_definition`, `sample_receipt`, `sample_disposal` | dependências |
| `sample_receipt_resolution` | evento (`Sem problema de recebimento pendente.`) |
| `results_upload` | dependências |
| `adhoc_evaluation`, `technical_consolidation`, `final_deliberation` | dependências |

`EVENT_OPENED_ACTIVITY_TYPES` saiu do motor: `handlers.opened_by_event(activity_type)` responde pelo `initial_blocked_reason` do handler.

`forms.submit_activity_form` valida e grava o formulário, conclui a execução e chama o handler do `activity_type`: `on_submit` e, se `should_advance`, `advance_from` com `advance_task_titles`. `SubmittedForm` (em `handlers.py`) leva processo, atividade, execução, formulário, template, campos e o manifesto de anexos.

| Handler | `on_submit` | `should_advance` |
|---|---|---|
| `FormHandler` | evento `FORM_SUBMITTED` | sempre |
| `SubmissionHandler` | Dossiê de Submissão, `SUBMISSION_SUBMITTED` e, com avaliação por IA associada ao formulário, a `EvaluationRun` pendente, o motivo de bloqueio da triagem e `AI_PRE_EVALUATION_STARTED` | sem `EvaluationRun` na execução; a triagem abre com o título `Realizar Triagem da Proposta` |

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

Migração `4a2877dc4c45`. Não há conferência no preview: o banco de stage é recriado antes do deploy (Clarifications de 2026-12-13). Os status que se comportam como enum ficam em maiúsculas. As quatro tabelas que gravavam em minúsculas (convites, notificações, versões de avaliação e execuções da pré-avaliação) recebem um `UPDATE ... upper(status)`, para que um banco local antigo passe pelo `upgrade`. Os índices parciais `uq_role_assignment_invites_pending`, `ix_notifications_pending_due` e `uq_evaluation_versions_single_draft` são recriados com o valor novo. O `downgrade` remove os `CHECK` e volta os valores e os índices.

| Tabela | Valores aceitos |
|---|---|
| `phases` | `NOT_STARTED`, `IN_PROGRESS`, `COMPLETED`, `CANCELLED` |
| `activity_instances` | `BLOCKED`, `IN_PROGRESS`, `COMPLETED`, `CANCELLED` |
| `activity_runs` | `BLOCKED`, `IN_PROGRESS`, `COMPLETED`, `CANCELLED`, `WAIVED`, `SUPERSEDED` |
| `tasks` | `READY`, `COMPLETED`, `CANCELLED` |
| `artifacts` | `DRAFT`, `SUBMITTED`, `COMPLETED`, `SUPERSEDED` |
| `field_reviews` | `CONFORME`, `NAO_CONFORME`, `OBSERVACAO`, `NAO_APLICAVEL` (contrato da Spec 004) |
| `role_assignment_invites` | `PENDING`, `ACCEPTED`, `REVOKED` (antes em minúsculas) |
| `sample_receipt_nonconformities` | `OPEN`, `RESOLVED` |
| `evaluation_versions` | `DRAFT`, `PUBLISHED` (antes em minúsculas) |
| `evaluation_runs` | `IN_PROGRESS`, `COMPLETED`, `FAILED`, `CANCELLED` (antes em minúsculas, menos `CANCELLED`) |
| `notifications` | `PENDING`, `SENT`, `FAILED`, `CANCELLED` (antes em minúsculas) |

Os modelos declaram o mesmo `CHECK` com `status_check` (`infra/db/base.py`). O filtro `?status=open|resolved` da listagem de inconformidades continua em minúsculas: é parâmetro da API, não valor gravado.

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
