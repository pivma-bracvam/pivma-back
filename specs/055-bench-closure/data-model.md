# Data Model: Fechamento da bancada (Spec 055)

Uma migração Alembic, depois da head atual (`b4d6f8a0c2e5`), cria três tabelas. Todas herdam `AuditMixin` (constituição II) e têm exclusão lógica. Nenhuma tabela existente muda.

## `laboratory_result_submissions`

Envio de resultados de um laboratório numa execução de `results_upload` (R9).

| Coluna | Tipo | Regra |
|---|---|---|
| `id` | UUID | PK |
| `process_instance_id` | UUID | FK `process_instances.id` |
| `activity_run_id` | UUID | FK `activity_runs.id`; único entre os não excluídos (`uq_result_submissions_run_active`) |
| `laboratory_id` | UUID | FK `laboratories.id`; o da execução |
| `artifact_id` | UUID | FK `artifacts.id`; arquivo do último upload |
| `file_format` | `String(8)` | `csv` ou `xlsx` (`CHECK`) |
| `status` | `String(16)` | `DRAFT` ou `SUBMITTED` (`CHECK`), padrão `DRAFT` |
| `row_count` | `Integer` | linhas de dados lidas |
| `error_count` | `Integer` | total de erros |
| `rows` | JSONB | lista de `{line, values}`; `values` tem as chaves do cabeçalho, já normalizadas (R8) |
| `errors` | JSONB | até 500 `{line, column, code, message}`, por linha |
| `submitted_at` | `DateTime` | nulo até a confirmação |
| `submitted_by` | UUID | FK `users.id`; nulo até a confirmação |

Transições: (nenhum) → `DRAFT` no primeiro upload; `DRAFT` → `DRAFT` em cada upload seguinte (troca arquivo, linhas e erros); `DRAFT` → `SUBMITTED` na confirmação, só com `error_count = 0`. `SUBMITTED` não muda. A reabertura da execução (Spec 036) cria execução nova e, no upload seguinte, registro novo.

Índice auxiliar: (`process_instance_id`, `laboratory_id`, `status`), para a consulta do último `SUBMITTED` por laboratório.

## `sample_disposals`

Registro da destinação de um laboratório numa execução de `sample_disposal` (R10).

| Coluna | Tipo | Regra |
|---|---|---|
| `id` | UUID | PK |
| `process_instance_id` | UUID | FK `process_instances.id` |
| `activity_run_id` | UUID | FK `activity_runs.id`; único entre os não excluídos (`uq_sample_disposals_run_active`) |
| `laboratory_id` | UUID | FK `laboratories.id` |
| `mtr_artifact_id` | UUID | FK `artifacts.id`; nulo sem MTR |
| `term_version` | `Integer` | versão do termo aceito |
| `term_text` | `Text` | texto aceito, copiado da constante |
| `term_accepted_at` | `DateTime` | momento do aceite |

Quem aceitou é o `created_by`. O registro nasce no envio aceito e não muda depois.

## `sample_disposal_items`

| Coluna | Tipo | Regra |
|---|---|---|
| `id` | UUID | PK |
| `disposal_id` | UUID | FK `sample_disposals.id` |
| `blind_sample_code_id` | UUID | FK `blind_sample_codes.id`; o frasco recebido, ativo ou substituído |
| `received_quantity` | `Numeric(18, 6)` | `>= 0` (`CHECK`) |
| `consumed_quantity` | `Numeric(18, 6)` | `>= 0` (`CHECK`) |
| `disposed_quantity` | `Numeric(18, 6)` | `>= 0` (`CHECK`) |
| `unit` | `String(16)` | não vazio |
| `method` | `String(32)` | `certified_disposal`, `autoclaving`, `incineration`, `return` (`CHECK`) |
| `tracking_code` | `String(64)` | obrigatório com `method = 'return'`, opcional nos outros métodos (`CHECK method <> 'return' OR tracking_code IS NOT NULL`) |

Único: (`disposal_id`, `blind_sample_code_id`). O serviço confere `consumed + disposed = received`; um `CHECK` com a mesma igualdade protege o banco.

## `artifacts` (sem mudança de esquema)

| `key` | Dono | Observação |
|---|---|---|
| `results_file` | execução de `results_upload` | um por upload; o substituído fica `status='SUPERSEDED'` |
| `sample_disposal_mtr` | execução de `sample_disposal` | um por anexo; o substituído fica `SUPERSEDED` |

## Linha do tempo (`audit_events`)

| Evento | Execução | `context_data` |
|---|---|---|
| `COLLECTION_TEMPLATE_LINKED` | nenhuma | `previous_collection_template_id`, `collection_template_id` |
| `RESULTS_DRAFT_UPLOADED` | `results_upload` | `laboratory_id`, `submission_id`, `artifact_id`, `row_count`, `error_count` |
| `RESULTS_SUBMITTED` | `results_upload` | `laboratory_id`, `submission_id`, `row_count` |
| `SAMPLE_DISPOSAL_MTR_ATTACHED` | `sample_disposal` | `laboratory_id`, `artifact_id` |
| `SAMPLE_DISPOSAL_SUBMITTED` | `sample_disposal` | `laboratory_id`, `disposal_id`, `item_count`, `term_version` |

Os eventos de execução seguem a leitura da matriz (`_events_of_visible_runs`). Nenhum contexto traz nome químico, CAS, substância ou valor de resultado.

## Configuração (sem mudança de esquema)

- `src/pivma/access_matrix.yaml`: linhas de `results_upload` e `sample_disposal`, `version: 2` (research R2).
- Cinco YAMLs de `src/pivma/templates_data/`: fase 3 com as duas atividades, `version` + 1 (research R1).
