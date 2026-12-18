# Estados

## Processo (`status`)

Guarda só o ciclo de vida. A posição no fluxo vem das fases e atividades.

```mermaid
stateDiagram-v2
    [*] --> OPEN
    OPEN --> CLOSED: triagem rejeita<br/>ou proponente desiste<br/>ou deliberação final
    OPEN --> CANCELLED: exclusão
    CLOSED --> ARCHIVED: arquivamento
    CANCELLED --> ARCHIVED: arquivamento
```

| Valor | Significado | Muda por |
|---|---|---|
| `OPEN` | Em andamento | Criação |
| `CLOSED` | Encerrado | `REJECTED` na triagem; `WITHDRAW` na revisão do retorno; deliberação final |
| `CANCELLED` | Excluído logicamente | `DELETE /processes/{id}` (proponente ou Admin/BraCVAM) |
| `ARCHIVED` | Arquivado | `PATCH /processes/{id}/archive` (`triage.review`) |

Um `CHECK` no banco aceita só esses quatro valores. `CLOSED`, `CANCELLED` e
`ARCHIVED` não aceitam mutações (`409`). A publicação do método é a exceção:
o BraCVAM publica e recolhe com o processo `CLOSED` ou `ARCHIVED`.

O resultado do estudo não é um estado do processo. Ele fica em `verdict`,
nulo até a deliberação final: `validated` (validado),
`validated_with_restrictions` (validado com restrições) ou `not_validated`
(não validado). O arquivamento preserva o `verdict`.

## Fase

| Valor | Significado |
|---|---|
| `NOT_STARTED` | Nenhuma atividade aberta ainda |
| `IN_PROGRESS` | Alguma atividade aberta |
| `COMPLETED` | Fase concluída |
| `CANCELLED` | Cancelada pela exclusão do processo, desistência ou rejeição na triagem |

## Atividade

| Valor | Significado |
|---|---|
| `BLOCKED` | Esperando dependências |
| `IN_PROGRESS` | Aberta; pode haver várias ao mesmo tempo no processo |
| `COMPLETED` | Concluída |
| `CANCELLED` | Cancelada pela exclusão do processo, desistência ou rejeição na triagem |

### Homologação da estrutura

A atividade `structure_approval` fecha a Etapa 2. Ela volta a `BLOCKED`
quando o BraCVAM reprova pontos, com `blocked_reason` "Aguardando a
reexecução dos pontos reprovados.".

```mermaid
stateDiagram-v2
    [*] --> BLOCKED
    BLOCKED --> IN_PROGRESS: os pontos concluem<br/>(execução nova)
    IN_PROGRESS --> COMPLETED: aprovação<br/>(fase 2 concluída, Etapa 3 abre)
    IN_PROGRESS --> BLOCKED: reprovação<br/>(pontos reabertos)
```

Um ponto reprovado volta de `COMPLETED` para `IN_PROGRESS` com uma execução
nova. A execução anterior continua `COMPLETED`. Cada ponto volta a
`COMPLETED` assim:

| Ponto | Conclui quando |
|---|---|
| Atribuição de cargo | Quem gere o cargo declara que terminou, com ao menos uma designação ativa e nenhum convite pendente. Designar e revogar não fecham a execução reaberta |
| Plano estatístico | O Estatístico envia o formulário novo com o anexo |
| Definição das amostras | O Grupo de Seleção conclui as amostras de novo |

## Execução de atividade

Cada atividade tem uma ou mais execuções (`run_number`). Uma revisão do
retorno, uma reabertura ou a reprovação de um ponto na homologação cria a
execução seguinte.

```mermaid
stateDiagram-v2
    [*] --> BLOCKED: dependências pendentes<br/>(por laboratório)
    [*] --> IN_PROGRESS
    BLOCKED --> IN_PROGRESS: dependências resolvidas
    BLOCKED --> WAIVED: laboratório dispensado
    IN_PROGRESS --> COMPLETED
    IN_PROGRESS --> WAIVED: laboratório dispensado
    IN_PROGRESS --> CANCELLED: processo excluído
    BLOCKED --> CANCELLED: processo excluído
    COMPLETED --> SUPERSEDED: reabertura
```

| Valor | Significado |
|---|---|
| `IN_PROGRESS` | Aberta, com tarefa |
| `BLOCKED` | Execução de laboratório esperando a anterior do mesmo laboratório; sem tarefa |
| `COMPLETED` | Concluída |
| `CANCELLED` | Cancelada |
| `WAIVED` | Laboratório dispensado pelo gestor |
| `SUPERSEDED` | Substituída por uma reabertura; dados preservados |

## Frasco no recebimento

A situação de cada frasco vem do registro do laboratório e da decisão do
Grupo de Seleção de Amostras. Ela não é gravada; a API a calcula.

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> received: registro em ordem
    pending --> awaiting_decision: registro fora de ordem
    awaiting_decision --> accepted_with_caveat: aceitar com ressalva
    awaiting_decision --> replaced: reenviar
    awaiting_decision --> disqualified: desclassificar
```

| Valor | Significado |
|---|---|
| `pending` | Sem registro |
| `received` | Registrado em ordem |
| `awaiting_decision` | Fora de ordem, com inconformidade aberta |
| `accepted_with_caveat` | Aceito com ressalva; conta como recebido |
| `replaced` | Substituído por um frasco com código novo |
| `disqualified` | Laboratório desclassificado na fase |

O recebimento do laboratório conclui quando todo frasco ativo dele está
`received` ou `accepted_with_caveat`.

## Inconformidade do recebimento

| Valor | Significado |
|---|---|
| `OPEN` | Esperando a decisão do Grupo de Seleção |
| `RESOLVED` | Decidida: `accept_with_caveat`, `resend` ou `disqualify` |

## Tarefa

| Valor | Significado |
|---|---|
| `READY` | Aberta, para o cargo da atividade |
| `COMPLETED` | Concluída |
| `CANCELLED` | Cancelada |

## Convite

| Valor | Significado |
|---|---|
| `PENDING` | Esperando aceite |
| `ACCEPTED` | Aceito; virou designação |
| `REVOKED` | Revogado |

Convite pendente com prazo vencido responde `409 invite_expired`.

## Envio de notificação

| Valor | Significado |
|---|---|
| `PENDING` | Na fila do worker |
| `SENT` | Aceito pelo servidor SMTP |
| `FAILED` | Falhou; ver `error_code` |
| `CANCELLED` | Cancelado (convite aceito ou revogado, novo pedido de senha) |

`error_code`: `smtp_permanent`, `smtp_temporary`, `connection`,
`max_attempts`, `expired`, `decrypt`, `cancelled_*`.

## Pré-avaliação por IA

| Execução | Resultado consolidado |
|---|---|
| `IN_PROGRESS`, `COMPLETED`, `FAILED`, `CANCELLED` (processo excluído) | `positive`, `negative` |

Conclusão de cada critério: `compliant`, `non_compliant`, `partial`,
`indeterminate`.

A versão de uma avaliação configurável é `DRAFT` ou `PUBLISHED`.

## Parecer de campo na triagem

| Valor | Significado |
|---|---|
| `CONFORME` | Campo em ordem |
| `NAO_CONFORME` | Campo precisa ser corrigido |
| `OBSERVACAO` | Campo aceito, com observação |
| `NAO_APLICAVEL` | Campo não se aplica ao método |

Outro valor em `POST /processes/{id}/triage/reviews` responde
`422 validation_error`.

## Artefato

| Valor | Significado |
|---|---|
| `DRAFT` | Anexo de formulário ainda não enviado |
| `SUBMITTED` | Enviado |
| `COMPLETED` | Gerado pelo sistema, como o relatório da pré-avaliação |
| `SUPERSEDED` | Substituído por um arquivo novo |

## Transições permitidas

O motor muda o status de processo, fase, atividade, execução e tarefa só
pelos pares abaixo. Um par fora da lista devolve `409 invalid_transition` e
não altera nada. Gravar o mesmo status não conta como transição.

| Entidade | De | Para |
|---|---|---|
| Processo | `OPEN` | `CLOSED`, `CANCELLED` |
| Processo | `CLOSED`, `CANCELLED` | `ARCHIVED` |
| Fase | `NOT_STARTED` | `IN_PROGRESS`, `COMPLETED`, `CANCELLED` |
| Fase | `IN_PROGRESS` | `COMPLETED`, `CANCELLED` |
| Atividade | `BLOCKED` | `IN_PROGRESS`, `CANCELLED` |
| Atividade | `IN_PROGRESS` | `COMPLETED`, `BLOCKED`, `CANCELLED` |
| Atividade | `COMPLETED` | `IN_PROGRESS`, `BLOCKED` |
| Execução | `BLOCKED` | `IN_PROGRESS`, `WAIVED`, `CANCELLED` |
| Execução | `IN_PROGRESS` | `COMPLETED`, `WAIVED`, `CANCELLED` |
| Execução | `COMPLETED` | `SUPERSEDED` |
| Tarefa | `READY` | `COMPLETED`, `CANCELLED` |

Execuções `COMPLETED`, `CANCELLED`, `WAIVED` e `SUPERSEDED` não mudam com a
exclusão do processo: o histórico de dispensa e substituição fica como está.
Ao cancelar a execução aberta, o motor também cancela as tarefas `READY`
dela.

## Valores aceitos pelo banco

Cada tabela com status tem um `CHECK` com os valores desta página: processo,
fase, atividade, execução, tarefa, artefato, parecer de campo, convite,
inconformidade do recebimento, versão de avaliação, execução da
pré-avaliação e notificação. Um valor fora do conjunto é recusado na
gravação. A situação do frasco é calculada pela API, sem coluna própria.
