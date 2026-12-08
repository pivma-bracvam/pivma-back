# Isolamento por laboratório

No ensaio interlaboratorial, cada laboratório executa o protocolo sem ver o
trabalho dos outros. O backend tem um motor para isso: uma atividade pode ser
executada uma vez por laboratório. Cada execução fica com o próprio
laboratório e com os cargos que a [matriz de acesso](../referencia/matriz-de-acesso.md)
põe em "todos os laboratórios".

!!! note "Estado atual"
    Nos templates padrão, `sample_receipt`, `results_upload` e
    `sample_disposal` são as atividades por laboratório. Não há atividade
    própria de execução do ensaio.

## Como uma atividade vira "por laboratório"

No template:

```yaml
execution_scope: "per_laboratory"   # padrão: "process"
custody: true                       # só para devolução ou descarte
```

A carga do template recusa: modo desconhecido; atividade por laboratório sem
dependência (direta ou transitiva) de `sample_definition`; atividade por
laboratório que `participating_laboratory` não edita; `custody` fora de
atividade por laboratório.

## Laboratórios congelados

Os laboratórios de um estudo são os que receberam código cego na conclusão de
`sample_definition`. Essa lista fica congelada: depois que a Etapa 3 abre,
quem for designado não ganha execução, e quem perder a designação mantém a
sua. Antes disso, a homologação da estrutura recusa a aprovação enquanto a
lista não bater com os laboratórios participantes.

## Uma cadeia por laboratório

```mermaid
flowchart LR
    subgraph Lab A
        A1[Recebimento A] --> A2[Execução A]
    end
    subgraph Lab B
        B1[Recebimento B] --> B2[Execução B]
    end
    A2 --> C[Consolidação<br/>execução única]
    B2 --> C
```

- Cada laboratório congelado ganha uma execução. Com as dependências
  resolvidas, ela nasce `IN_PROGRESS` com tarefa; senão `BLOCKED`, sem tarefa.
- Entre duas atividades por laboratório, a execução do laboratório A avança
  quando a anterior do laboratório A conclui ou é dispensada, sem esperar o
  laboratório B. O prazo conta desse momento.
- A atividade conclui quando todo laboratório congelado tem execução
  `COMPLETED` ou `WAIVED`. Só então abre a atividade de execução única que
  depende dela.

## Quem vê e quem age

A matriz de acesso decide, por atividade e por nível, quem alcança a execução
de um laboratório. O cargo precisa da concessão do nível na atividade. Além
disso, você precisa ser `participating_laboratory` efetivo pelo laboratório
da execução, ou ter um cargo listado em `all_laboratories` daquele nível.

No `sample_receipt`:

| Quem | Vê a execução no andamento | Lê a execução | Age nela |
|---|---|---|---|
| `participating_laboratory` efetivo pelo laboratório da execução | Sim | Sim | Sim |
| `participating_laboratory` de outro laboratório | Não | `404` | `404` |
| `group_manager`, `study_manager`, `sponsor` | Todos os laboratórios | `404` | `404` |
| Admin, BraCVAM | Todos os laboratórios | Sim | `403` |
| `lead_laboratory`, `sample_selection_group`, `statistician` e demais | Não | `404` | `404` |

- Exceção do recebimento: o `sample_selection_group` lê as inconformidades e
  as fotos do registro de cada laboratório, com o laboratório identificado,
  porque decide a inconformidade. Veja
  [Receber amostras](../guias/receber-amostras.md).
- O `404` de outro laboratório é idêntico ao de uma execução inexistente.
- Em `results_upload` e `sample_disposal`, a leitura em todos os
  laboratórios muda: o Estatístico lê os resultados, e o Grupo de Seleção de
  Amostras lê a destinação. O `sponsor` acompanha as duas sem ler o
  conteúdo. Quem pede um laboratório sem envio recebe o mesmo `404` de quem
  não o alcança. Veja [Fechar a bancada](../guias/fechar-a-bancada.md).
- `lead_laboratory` não dá acesso a execução nenhuma, nem à do próprio
  laboratório. O laboratório que lidera e também executa o estudo usa duas
  pessoas, uma em cada cargo.
- Cada pessoa ocupa no máximo um cargo ativo por processo, então responde
  por um laboratório só. Veja
  [Um cargo por pessoa no processo](../guias/designar-participantes.md#um-cargo-por-pessoa-no-processo).
- `GET /tasks`, `GET /tasks/{id}` e a linha do tempo aplicam a regra do nível
  ver; `can_act`, a do nível editar. O evento de dispensa só aparece para o
  gestor do processo, que é quem dispensa.

## Intervenções do gestor

| Ação | Rota | Efeito |
|---|---|---|
| Dispensar | `POST /processes/{id}/phases/{phase_key}/laboratory-waivers` com `laboratory_id`, `reason` | Marca `WAIVED` as execuções abertas ou bloqueadas do laboratório na fase, fora da custódia, e cancela as tarefas. A destinação (`sample_disposal`, de custódia) continua obrigatória e abre para o laboratório dispensado. Não pode ser desfeita |
| Reabrir | `POST /processes/{id}/activities/{activity_key}/laboratories/{laboratory_id}/reopen` com `reason` | A execução concluída vira `SUPERSEDED` (dados intactos) e abre a seguinte com formulário vazio. Dependentes de execução única voltam a `BLOCKED`; nas atividades por laboratório seguintes, só a cadeia desse laboratório volta a bloquear |

"Gestor do processo" é o `group_manager` efetivo, Admin ou BraCVAM.

| Erro | Quando |
|---|---|
| `409 sample_definition_not_frozen` | Dispensa antes de concluir as amostras |
| `422 laboratory_not_frozen` | Laboratório fora do conjunto congelado |
| `409 already_waived` | Segunda dispensa do mesmo laboratório na fase |
| `409` | Reabrir execução aberta, bloqueada ou de laboratório dispensado |

## O que ainda falta

- Formulários em atividade por laboratório respondem `409 invalid_transition`.
- Não há rota HTTP genérica para concluir a execução de um laboratório. O
  recebimento conclui a sua quando o lote do laboratório fica completo; uma
  nova atividade por laboratório precisa da própria regra de conclusão.
