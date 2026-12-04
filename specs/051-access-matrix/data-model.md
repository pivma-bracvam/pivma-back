# Data Model: Matriz de acesso central

## Banco

| Tabela | Mudança |
|---|---|
| `activity_instances` | Perde `view_roles` e `edit_roles`. O downgrade recria as duas com os valores da primeira versão ([R6](research.md#r6-fim-da-cópia)). |

Nenhuma tabela nova. `process_template_versions.definition_payload` deixa de ter o bloco `access` nas versões regravadas pelo bootstrap. Versões antigas que ainda o tenham são ignoradas: a concessão sai só da matriz.

## Matriz (arquivo, em memória)

O formato do arquivo está em [contracts/access-matrix.md](contracts/access-matrix.md).

### Concessão de atividade

| Campo | Regra |
|---|---|
| chave da atividade | Igual à `key` da atividade nos templates. Única na matriz. |
| `track`, `view`, `edit` | Listas de cargos do vocabulário `ACTIVITY_CARGOS`. Depois do fecho: `edit ⊆ view ⊆ track`. |
| `all_laboratories` | Só em atividade `per_laboratory`. Por nível, os cargos que alcançam todos os laboratórios. Cada cargo listado precisa ter a concessão daquele nível. |

### Identidade de cargo

| Campo | Regra |
|---|---|
| cargo | Do vocabulário `ACTIVITY_CARGOS`. Todo cargo do vocabulário tem linha. |
| `identifies` | `all` ou lista de cargos cujos ocupantes ele identifica. O próprio cargo entra sempre. |

### Regras globais

| Campo | Regra |
|---|---|
| `laboratory_isolated_roles` | Ocupantes visíveis só a quem identifica `all` ou tem designação efetiva de `participating_laboratory` no mesmo laboratório. |
| `blind_roles` | Ocupantes visíveis só a quem identifica `all` e a si mesmos. |

### Cargos do usuário

Os cargos com que a regra é consultada são os de hoje (`user_cargos`): as designações efetivas no processo mais `admin` e `bracvam`, vindos do perfil. Com mais de um cargo, vale a união.

## Primeira versão das concessões

Todos os cargos acompanham todas as atividades: `admin`, `bracvam` e os doze cargos de processo. Ver inclui sempre `admin` e `bracvam`, e o fecho acrescenta quem edita.

| Atividade | Ver (além de quem edita) | Editar |
|---|---|---|
| `proposal_submission` | `admin`, `bracvam` | `proponent` |
| `triage_evaluation` | `admin`, `proponent` | `bracvam` |
| `submission_return_review` | `admin`, `bracvam` | `proponent` |
| `assign_sponsor` | `admin` | `bracvam` |
| `assign_group_manager` | `admin` | `bracvam` |
| `assign_sample_selection_group` | `admin` | `bracvam`, `group_manager` |
| `assign_lead_laboratory` | `admin` | `bracvam`, `group_manager` |
| `assign_participating_laboratory` | `admin` | `bracvam`, `group_manager` |
| `assign_statistician` | `admin` | `bracvam`, `group_manager` |
| `assign_collaborator` | `admin` | `bracvam`, `group_manager` |
| `assign_adhoc_evaluator` | `admin` | `bracvam`, `group_manager` |
| `sample_definition` | `admin` | `bracvam`, `sample_selection_group` |
| `statistical_plan` | `admin`, `bracvam` | `statistician` |
| `structure_approval` | `admin` | `bracvam`, `group_manager` |
| `sample_receipt` | `admin`, `bracvam` | `participating_laboratory` |
| `sample_receipt_resolution` | `admin`, `bracvam` | `sample_selection_group` |

`sample_receipt` é a única atividade `per_laboratory`:

| Nível | Todos os laboratórios |
|---|---|
| `track` | `admin`, `bracvam`, `group_manager`, `study_manager`, `sponsor` |
| `view` | `admin`, `bracvam` (o `group_manager` não vê a atividade) |
| `edit` | nenhum |

Os valores repetem os cinco templates de hoje, que são iguais entre si nas concessões. O `group_manager` está em `laboratory_run_visibility_clause`, mas não vê `sample_receipt`, então o `/tasks` atual não lhe mostra a execução. A matriz registra o resultado observável.

## Primeira versão da identidade

`ProgressView` de hoje, célula a célula:

| Cargo | Identifica |
|---|---|
| `admin`, `bracvam`, `group_manager`, `study_manager`, `sponsor` | `all` |
| `proponent`, `statistician`, `collaborator`, `sample_selection_group`, `regulatory_observer` | `group_manager`, `study_manager`, `sponsor`, `proponent` |
| `lead_laboratory` | `group_manager`, `study_manager`, `sponsor`, `proponent` |
| `participating_laboratory` | `group_manager`, `study_manager`, `sponsor`, `proponent`, `lead_laboratory`, `participating_laboratory` |
| `adhoc_evaluator`, `peer_reviewer` | `group_manager`, `study_manager`, `sponsor` |

Regras globais: `laboratory_isolated_roles` = `lead_laboratory`, `participating_laboratory`; `blind_roles` = `adhoc_evaluator`, `peer_reviewer`.

A caracterização ([R8](research.md#r8-testes-caracterização-células-e-equivalência)) confere esta tabela contra o `ProgressView` atual antes da troca. Uma célula que divergir é corrigida na tabela, não no comportamento.

## Quem gerencia participantes

Derivado da matriz, sem campo próprio:

- gerencia participantes: tem `process.participants.manage` ou tem cargo no processo com `edit` em alguma atividade `role_assignment` do processo;
- gerencia o cargo X: tem `process.participants.manage` ou tem cargo no processo com `edit` na atividade `role_assignment` cujo `target_role_key` é X, sem conflito de interesse vigente.

A atividade de atribuição de cada cargo continua vindo da versão do template do processo (`target_role_key`). Só a concessão muda de fonte.
