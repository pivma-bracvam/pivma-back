# Data Model: Avaliação independente do Comitê ad hoc (Spec 056)

Uma migração Alembic, depois da head atual (`1843c029a03e`), cria duas tabelas. As duas herdam `AuditMixin` (constituição II) e têm exclusão lógica. Nenhuma tabela existente muda.

## `blind_labels`

Rótulo cego de um laboratório ou de uma substância no processo (research R3).

| Coluna | Tipo | Regra |
|---|---|---|
| `id` | UUID | PK |
| `process_instance_id` | UUID | FK `process_instances.id` |
| `subject_type` | `String(16)` | `laboratory` ou `substance` (`CHECK`) |
| `subject_id` | UUID | id do `Laboratory` ou da `StudySubstance`, conforme `subject_type`; sem FK, porque aponta para duas tabelas |
| `number` | `Integer` | `>= 1` (`CHECK`); o `n` de "Laboratório Cego #n" ou "Substância #n" |

Únicos entre os não excluídos: (`process_instance_id`, `subject_type`, `subject_id`) e (`process_instance_id`, `subject_type`, `number`).

O rótulo nasce no primeiro acesso do comitê aos dados da avaliação aberta, com o evento `ADHOC_LABELS_DRAWN`, e não muda depois. A resposta monta o texto ("Laboratório Cego #2"); a tabela guarda só o número.

## `adhoc_opinions`

Parecer de um especialista numa execução de `adhoc_evaluation` (research R6).

| Coluna | Tipo | Regra |
|---|---|---|
| `id` | UUID | PK |
| `process_instance_id` | UUID | FK `process_instances.id` |
| `activity_run_id` | UUID | FK `activity_runs.id` |
| `evaluator_user_id` | UUID | FK `users.id`; o parecerista |
| `evaluator_number` | `Integer`, nulo | `>= 1` (`CHECK`); o `n` de "Parecerista #n", sorteado no encerramento entre os pareceres enviados; nulo antes disso e no rascunho |
| `status` | `String(16)` | `DRAFT` ou `SUBMITTED` (`CHECK`), padrão `DRAFT` |
| `classification` | `String(32)` | nulo ou `favorable`, `unfavorable`, `needs_adjustments` (`CHECK`) |
| `justification` | `Text` | nulo; até 20.000 caracteres (`CHECK char_length`) |
| `pdf_artifact_id` | UUID | FK `artifacts.id`; nulo sem PDF |
| `submitted_at` | `DateTime` | nulo até o envio |

Únicos entre os não excluídos: (`activity_run_id`, `evaluator_user_id`) e (`activity_run_id`, `evaluator_number`).

`CHECK` de envio: `status <> 'SUBMITTED' OR (classification IS NOT NULL AND justification IS NOT NULL AND submitted_at IS NOT NULL)`. O serviço confere a justificativa sem espaços nas pontas; o banco confere a presença.

Transições: (nenhum) → `DRAFT` no primeiro salvamento ou anexo; `DRAFT` → `DRAFT` a cada salvamento ou anexo; `DRAFT` → `SUBMITTED` no envio. `SUBMITTED` não muda. Cada salvamento substitui `classification` e `justification` juntas: campo omitido fica nulo. A execução encerrada trava os rascunhos que sobraram, que continuam `DRAFT` e ficam fora de toda leitura de terceiros. A execução cancelada pela reabertura dos resultados, e a concluída que fica para trás quando a reabertura bloqueia a atividade depois do encerramento, mantêm as linhas fora das leituras; a execução nova começa sem pareceres.

Quem enviou é o `evaluator_user_id`; `updated_by` registra o envio. Não há coluna `submitted_by`.

## `artifacts` (sem mudança de esquema)

| `key` | Dono | Observação |
|---|---|---|
| `adhoc_opinion_pdf` | execução de `adhoc_evaluation` | um por anexo; o substituído fica `status='SUPERSEDED'`; `metadata_payload` sem id de usuário |

## Linha do tempo (`audit_events`)

| Evento | Execução | `context_data` | Quem vê |
|---|---|---|---|
| `ADHOC_LABELS_DRAWN` | `adhoc_evaluation` | `laboratory_count`, `substance_count` | quem lê a atividade (matriz) |
| `ADHOC_OPINION_DRAFT_SAVED` | `adhoc_evaluation` | `opinion_id` | autor e quem lê a atividade fora do comitê |
| `ADHOC_OPINION_PDF_ATTACHED` | `adhoc_evaluation` | `opinion_id`, `artifact_id` | autor e quem lê a atividade fora do comitê |
| `ADHOC_OPINION_SUBMITTED` | `adhoc_evaluation` | `opinion_id` | autor e quem lê a atividade fora do comitê |
| `ADHOC_EVALUATION_CLOSED` | `adhoc_evaluation` | `reason` (`all_submitted`, `closed_by_manager`), `submitted_count` | quem lê a atividade (matriz) |

Nenhum contexto traz laboratório, substância, classificação ou justificativa. O autor do evento segue `_hidden_authors`; o autor de `ADHOC_LABELS_DRAWN` é o parecerista que abriu os dados primeiro, e o de `ADHOC_EVALUATION_CLOSED` é quem encerrou (o último a enviar, quem revogou, quem desativou a conta ou a gestão). O motivo do encerramento fica só no evento: a execução não ganha coluna.

## Alert

| Tipo | Gatilho | Destinatários | Alvo | `params` |
|---|---|---|---|---|
| `adhoc_evaluation_closed` | encerramento da avaliação | Grupo Gestor e Gerente do Estudo efetivos, exceto quem encerrou | `process` | `reason`, `submitted_count` (mais `process_code` e `process_title`) |

## Configuração (sem mudança de esquema)

- `src/pivma/access_matrix.yaml`: linha `adhoc_evaluation`, `version: 3` (research R2).
- Cinco YAMLs de `src/pivma/templates_data/`: fase `phase_4_evaluation_conclusion` com `adhoc_evaluation`, `version` + 1 (research R1).
