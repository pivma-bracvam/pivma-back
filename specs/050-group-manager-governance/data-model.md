# Data Model: Governança da Fase 2 com o Grupo Gestor

Nenhuma tabela, coluna ou migração nova. Mudam só as concessões e as dependências na versão nova dos cinco templates, copiadas para `activity_instances` na criação do processo.

| Atividade | `edit` antes | `edit` depois | Depende de (depois) |
|---|---|---|---|
| `assign_sponsor` | `bracvam` | `bracvam` | `triage_evaluation` |
| `assign_group_manager` | `bracvam` | `bracvam` | `triage_evaluation` |
| `assign_sample_selection_group` | `bracvam` | `bracvam`, `group_manager` | `triage_evaluation` |
| `assign_lead_laboratory` | `bracvam` | `bracvam`, `group_manager` | `triage_evaluation` |
| `assign_participating_laboratory` | `bracvam` | `bracvam`, `group_manager` | `triage_evaluation` |
| `assign_statistician` | `bracvam` | `bracvam`, `group_manager` | `triage_evaluation` |
| `assign_collaborator` | `bracvam` | `bracvam`, `group_manager` | `triage_evaluation` |
| `assign_adhoc_evaluator` | `bracvam` | `bracvam`, `group_manager` | `triage_evaluation` |
| `sample_definition` | `sample_selection_group` | `bracvam`, `sample_selection_group` | sem mudança |
| `structure_approval` | `bracvam` | `bracvam`, `group_manager` | sem mudança |

`view` continua `[]` no YAML; o sistema soma `edit`, `admin` e `bracvam`.
