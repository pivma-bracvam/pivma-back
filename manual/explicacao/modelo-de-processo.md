# Modelo de processo

Um processo de validação é uma instância de um template. O template define
fases e atividades; o processo guarda o andamento delas.

## Entidades

```mermaid
erDiagram
    TEMPLATE ||--|{ VERSAO : "publica"
    VERSAO ||--o{ PROCESSO : "instancia"
    PROCESSO ||--|{ FASE : ""
    FASE ||--|{ ATIVIDADE : ""
    ATIVIDADE ||--o{ EXECUCAO : "run_number"
    EXECUCAO ||--o{ TAREFA : ""
    EXECUCAO ||--o| FORMULARIO : "valores"
    PROCESSO ||--o{ DESIGNACAO : "cargos"
```

| Entidade | Papel |
|---|---|
| Template e versão | Definição declarativa (YAML). O processo fica na versão em que nasceu. Quando o YAML sai, o bootstrap aposenta o template: ele não aceita processos novos e não aparece em `GET /processes/templates`, mas a lista e o detalhe mostram o tipo dos processos já criados |
| Processo | Título, código, ciclo de vida (`OPEN`, `CLOSED`, `CANCELLED`, `ARCHIVED`) |
| Fase | Agrupa atividades em ordem |
| Atividade | Unidade de trabalho com cargo responsável, concessões de ver/editar, dependências e prazo |
| Execução | Uma tentativa da atividade. Reenvio, revisão ou reabertura criam a seguinte |
| Tarefa | O que aparece em `GET /tasks` para o cargo agir |
| Designação | Liga um usuário a um cargo no processo |

## O processo não guarda a etapa

O `status` do processo diz só se ele está vivo. Onde ele está no fluxo vem
das atividades: várias podem estar abertas ao mesmo tempo (as oito
designações da Fase 2, por exemplo). Por isso o frontend monta o quadro a
partir das tarefas, e não de um campo "etapa atual".

## Como uma atividade abre

```mermaid
stateDiagram-v2
    [*] --> BLOCKED
    BLOCKED --> IN_PROGRESS: todas as dependências COMPLETED
    IN_PROGRESS --> COMPLETED: ação concluída
    COMPLETED --> [*]
```

Ao concluir uma atividade, o motor verifica as que dependem dela. Cada uma
cujas dependências estão todas concluídas abre uma execução com tarefa, e o
evento `ACTIVITY_UNBLOCKED` vai para a linha do tempo. A primeira atividade
da primeira fase abre na criação do processo.

O prazo da tarefa é `sla_hours` somado à abertura da execução.

## Tipo de atividade

Cada atividade do template declara um `activity_type` (`form` quando omitido).
O tipo escolhe o handler que o motor chama em dois momentos:

- **Abertura**: o handler cria o que a execução precisa. O `form` cria o
  formulário de `form_template_key`, quando há um. O `submission` faz o
  mesmo e copia os valores da execução anterior, para o proponente ajustar
  a proposta devolvida.
- **Envio do formulário**: o handler registra o envio e diz se as
  dependentes abrem agora. O `form` grava `FORM_SUBMITTED` e libera as
  dependentes. O `submission` gera o Dossiê de Submissão e, quando o
  formulário tem avaliação por IA associada, segura a triagem até a
  pré-avaliação terminar.

| Tipo | Handler | Abre por |
|---|---|---|
| `form`, `triage`, `role_assignment`, `structure_approval` | `form` | dependências |
| `sample_definition`, `sample_receipt`, `sample_disposal`, `results_upload` | `form` | dependências |
| `adhoc_evaluation`, `technical_consolidation`, `final_deliberation` | `form` | dependências |
| `submission` | `submission` | criação do processo; depois, devolução |
| `return_review` | `form` | evento: a IA ou a triagem devolvem a submissão |
| `sample_receipt_resolution` | `form` | evento: frasco fora de ordem no recebimento |

A aplicação não sobe se um template declarar um tipo sem handler. A
mensagem de erro nomeia o template, a atividade e o tipo. As mudanças de
status que o motor aceita estão em
[Estados](../referencia/estados.md#transicoes-permitidas).

## Fase 1: submissão e triagem

```mermaid
flowchart LR
    S[proposal_submission] -->|com avaliação de IA| IA{Pré-avaliação}
    S -->|sem avaliação| T[triage_evaluation]
    IA -->|positiva| T
    IA -->|negativa ou falha| R[submission_return_review]
    T -->|NEEDS_REVISION| R
    T -->|REJECTED| X[CLOSED]
    T -->|APPROVED| F2[Fase 2]
    R -->|REVISE| S
    R -->|CONTEST_AI| T
    R -->|WITHDRAW| X
```

`submission_return_review` não tem dependências: nasce bloqueada e o motor a
abre por evento, quando a IA ou a triagem devolvem a submissão.

## Fase 2: composição da governança

A triagem aprovada abre as oito atribuições de cargo ao mesmo tempo. O
BraCVAM executa todas. O Grupo Gestor, depois de designado, também executa
as seis que vêm depois da dele. Na
primeira execução, uma atividade de atribuição fecha sozinha numa
designação ou numa revogação, quando o cargo fica com ao menos uma
designação ativa e sem convite pendente. `sample_definition` abre quando o
Grupo de Seleção de Amostras e os laboratórios participantes estão
designados. `statistical_plan` abre quando o Estatístico é designado: ele
envia o plano por um formulário com anexo obrigatório. Detalhes em
[Templates de processo](../referencia/templates.md).

Processos criados antes dessa versão dos templates seguem a regra da versão
em que nasceram: as seis designações esperam a do Grupo Gestor, só o
BraCVAM designa e homologa, e só o Grupo de Seleção de Amostras edita as
amostras.

### Homologação da estrutura

A fase termina em `structure_approval`, o portão entre a Etapa 2 e a Etapa
3. Ela abre para o BraCVAM e o Grupo Gestor quando as dez atividades
anteriores concluem. Qualquer um dos dois decide. Essas dependências são os
pontos que eles conferem no painel
(`GET /processes/{id}/structure-approval`), com as pessoas designadas e as
contagens das amostras.

```mermaid
flowchart LR
    P[Dez pontos concluídos] --> H[structure_approval]
    H -->|APPROVED| E3[Etapa 3]
    H -->|REJECTED| R[Pontos reabertos]
    R -->|último ponto conclui| H
```

- **Pendências**: o painel e a aprovação as calculam no momento. Um ponto
  não concluído, um cargo sem designação ativa, um laboratório participante
  sem códigos cegos ou códigos de um laboratório que saiu impedem a
  aprovação (`409 structure_pending`).
- **Aprovação**: conclui a fase 2 e abre o recebimento em cada laboratório.
- **Reprovação**: quem decide escolhe os pontos e escreve um motivo para
  cada um. Cada ponto ganha uma execução nova, com a tarefa de volta para quem o
  executa; a execução anterior continua concluída. A homologação fica
  bloqueada e reabre sozinha, numa execução nova, quando o último ponto
  reprovado conclui. Dependentes de um ponto reaberto que já tinham
  concluído não mudam.
- **Cargo reaberto**: designar e revogar não fecham a execução reaberta de
  uma atribuição. Quem gere o cargo declara que terminou a correção
  (`POST /processes/{id}/participants/roles/{role_key}/complete`). Assim a
  gestora pode designar a pessoa nova antes de revogar a antiga sem que a
  homologação reabra com as duas no cargo.
- **Plano reaberto**: o Estatístico recebe um formulário novo. O anterior
  continua enviado na execução anterior.
- **Decisões**: ficam em `decisions` com autor, data, justificativa e os
  pontos reprovados, e aparecem no painel e na linha do tempo.

Os processos criados com a versão anterior de cada template não têm a
homologação nem o plano estatístico: neles, a conclusão de
`sample_definition` abre a Etapa 3.

## Fase 3: execução da validação

A aprovação da homologação abre `sample_receipt`, que cada laboratório
participante executa à parte. A execução de um laboratório fecha quando o lote
dele fica completo. Se um frasco chega fora de ordem, o motor abre
`sample_receipt_resolution` para o Grupo de Seleção de Amostras decidir. Veja
[Isolamento por laboratório](isolamento-por-laboratorio.md) e
[Receber amostras](../guias/receber-amostras.md).

Depois do recebimento, cada laboratório envia os resultados
(`results_upload`) e presta contas dos frascos (`sample_disposal`), também
uma execução por laboratório. A destinação é de custódia: a dispensa do
laboratório resolve o recebimento e os resultados, mas abre a destinação.
Veja [Fechar a bancada](../guias/fechar-a-bancada.md).

## Fase 4: avaliação e conclusão

`adhoc_evaluation` abre quando `results_upload` conclui em todos os
laboratórios. Ela tem uma execução para todo o comitê, e cada especialista
envia o próprio parecer nela. A avaliação encerra quando todo especialista
efetivo enviou, ou quando a gestão a encerra com ao menos um parecer. A
reabertura dos resultados de um laboratório devolve a avaliação a
`BLOCKED`, e a confirmação seguinte abre uma execução nova. Veja
[Avaliar como Comitê ad hoc](../guias/avaliar-como-comite-ad-hoc.md).

Encerrada a avaliação, o Grupo Gestor escreve a síntese dos pareceres
(`technical_consolidation`). Com a síntese enviada e as amostras de todos os
laboratórios destinadas, o BraCVAM ou o Grupo Gestor registra a deliberação
final (`final_deliberation`), que encerra o processo. A reabertura dos
resultados bloqueia as duas. Veja
[Concluir a avaliação](../guias/concluir-a-avaliacao.md).

## Encerramento

| Ação | Quem | Efeito |
|---|---|---|
| Rejeitar na triagem | BraCVAM | `CLOSED` |
| Desistir na revisão do retorno | Proponente | `CLOSED` |
| Deliberar | BraCVAM ou Grupo Gestor, sem conflito de interesse | `CLOSED`, com o resultado em `verdict`; fases concluídas |
| Excluir | Proponente ou Admin/BraCVAM, com o processo `OPEN` | `CANCELLED`; fases, atividades, execuções, tarefas e pré-avaliações abertas são canceladas; documentos ficam |
| Arquivar | Quem tem `triage.review`, sem conflito de interesse | `ARCHIVED`, a partir de `CLOSED` ou `CANCELLED` |

Processo encerrado não aceita mutações (`409`), fora a publicação do método
pelo BraCVAM.
