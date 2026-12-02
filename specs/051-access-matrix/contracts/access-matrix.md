# Contrato: matriz de acesso

## Arquivo

`src/pivma/access_matrix.yaml`. Exemplo com duas atividades:

```yaml
version: 1

participants: &participants
  - admin
  - bracvam
  - group_manager
  - study_manager
  - statistician
  - adhoc_evaluator
  - peer_reviewer
  - lead_laboratory
  - participating_laboratory
  - proponent
  - sponsor
  - sample_selection_group
  - regulatory_observer
  - collaborator

activities:
  triage_evaluation:
    track: *participants
    view: [admin, proponent]
    edit: [bracvam]

  sample_receipt:
    track: *participants
    view: [admin, bracvam]
    edit: [participating_laboratory]
    all_laboratories:
      track: [admin, bracvam, group_manager, study_manager, sponsor]
      view: [admin, bracvam]
      edit: []

roles:
  sponsor: {identifies: all}
  proponent: {identifies: [group_manager, study_manager, sponsor]}
  adhoc_evaluator: {identifies: [group_manager, study_manager, sponsor]}

laboratory_isolated_roles: [lead_laboratory, participating_laboratory]
blind_roles: [adhoc_evaluator, peer_reviewer]
```

- `version` sobe a cada mudança de célula. A página do manual mostra a versão.
- `participants` é só uma âncora YAML. O módulo não lê a chave.
- Ausência de cargo numa lista nega. Não existe curinga além de `identifies: all`.

## Validação ao carregar

O módulo recusa o arquivo, e a aplicação não sobe, quando:

| Caso | Mensagem (forma) |
|---|---|
| cargo fora de `ACTIVITY_CARGOS` | `Matriz: cargo 'x' inválido em '<atividade>.<nível>'.` |
| atividade sem `edit` | `Matriz: atividade '<atividade>' não concede edição a nenhum cargo.` |
| `all_laboratories` com cargo sem a concessão do nível | `Matriz: '<cargo>' em '<atividade>.all_laboratories.<nível>' sem a concessão do nível.` |
| cargo do vocabulário sem linha em `roles` | `Matriz: cargo '<cargo>' sem identidade.` |
| chave desconhecida | `Matriz: chave '<chave>' desconhecida.` |

## Validação dos templates

| Momento | Caso | Mensagem (forma) |
|---|---|---|
| carga do YAML | atividade sem linha na matriz | `Template '<template>': atividade '<atividade>' fora da matriz de acesso.` |
| carga do YAML | bloco `access` na atividade | `Template '<template>': atividade '<atividade>' declara 'access'; as concessões ficam na matriz de acesso.` |
| carga do YAML | atividade `per_laboratory` que `participating_laboratory` não edita na matriz | mensagem atual de `validate_execution_scopes` |
| `bootstrap_system` | versão salva com atividade sem linha na matriz | `Template '<template>' v<n>: atividade '<atividade>' fora da matriz de acesso.` |

## Rotas HTTP

Nenhum contrato muda (FR-014). Cada rota passa a ler a matriz, com o nível abaixo:

| Rota | Nível | Escopo de laboratório |
|---|---|---|
| `GET /processes/{id}/progress` e os campos de andamento de `GET /processes` | `track` para atividades e execuções; identidade para pessoas e cargos | `all_laboratories.track` |
| `GET /tasks` | `view` para listar; `edit` para `can_act` e `actionable` | `all_laboratories.view` e `.edit` |
| `GET /processes/{id}/timeline` | `view` para eventos de execução; identidade para autores cegos; gestão de participantes para designação, convite e dispensa | `all_laboratories.view` |
| `GET /processes/{id}/participants` | gestão de participantes, derivada de `edit` em `role_assignment` | não se aplica |
| rotas de atividade (formulário, triagem, amostras, recebimento, homologação, atribuição) | `view` para ler, `edit` para agir | `all_laboratories` do nível |
| destinatários de `task_opened` | `edit` | `all_laboratories.edit` |

Status de erro iguais aos de hoje: sem `view`, `404`; com `view` e sem `edit`, `403`; conflito de interesse vigente no `edit`, `403`.
