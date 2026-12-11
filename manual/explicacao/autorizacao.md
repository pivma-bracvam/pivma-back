# Autorização

A API decide o acesso em camadas. Cada camada só restringe a anterior.

```mermaid
flowchart TD
    R[Requisição] --> A{Sessão válida?}
    A -->|não| E401[401 not_authenticated]
    A -->|sim| P{Rota exige permissão global?}
    P -->|sim, sem a permissão| E403[403 forbidden]
    P -->|não ou tem| V{Vê o processo?}
    V -->|não| E404[404 not_found]
    V -->|sim| C{Cargo na concessão de ver da atividade?}
    C -->|não| E404
    C -->|sim| L{Execução de laboratório alheio?}
    L -->|sim| E404
    L -->|não| M{É ação de edição?}
    M -->|não| OK[200]
    M -->|sim| D{Cargo na concessão de editar<br/>e sem conflito de interesse?}
    D -->|não| E403
    D -->|sim| OK
```

## As camadas

| Camada | Pergunta | Fonte |
|---|---|---|
| Permissão global | O usuário pode usar esta funcionalidade? | Perfis globais (`Administrador`, `BraCVAM`, perfis criados) |
| Visibilidade do processo | O usuário participa do processo? | Admin e BraCVAM veem todos; os demais, os processos em que têm atribuição ativa |
| Concessão da atividade | O cargo do usuário vê ou edita esta atividade? | [Matriz de acesso](../referencia/matriz-de-acesso.md), lida a cada requisição |
| Laboratório | A execução é do laboratório do usuário? | Designação de `participating_laboratory`, ou cargo que a matriz deixa alcançar todos os laboratórios |
| Conflito de interesse | O usuário declarou conflito neste processo? | Declarações vigentes |

Permissões e cargos são consultados no banco a cada requisição. O token não
carrega nada além da identidade, então tirar um perfil ou revogar uma
designação vale no pedido seguinte.

## Rotas sem login

`GET /public/methods` e `GET /public/methods/{code}/report` não pedem sessão.
Elas mostram os métodos que o BraCVAM publicou, sem id, pessoa, laboratório,
substância nem justificativa. As outras rotas do processo continuam pedindo
login. Veja
[Publicar o método](../guias/concluir-a-avaliacao.md#publicar-o-metodo).

## Concessões valem para cargos, não para pessoas

A matriz de acesso nunca lista usuários. Ela lista cargos por atividade e
nível (`triage_evaluation` edita: `bracvam`), e o usuário tem cargos no
processo:

- por designação ativa e efetiva;
- `admin` e `bracvam`, pelo perfil global, em qualquer processo.

Cada pessoa tem no máximo um cargo ativo por processo. Quem soma esse
cargo ao perfil Admin ou BraCVAM recebe a união do que cada um libera.
Admin e BraCVAM aparecem no nível ver de toda atividade da matriz. Editar exige o cargo no
nível editar. Por isso o Administrador lê a triagem, mas não decide: a
matriz só dá a edição da triagem a `bracvam`.

A matriz não depende do template nem da data de criação do processo. Mudar
uma célula e fazer o deploy muda o acesso em todos os processos.

## Ver o processo não é ver tudo

Quem tem atribuição no processo vê o cabeçalho dele. O andamento segue o
nível acompanhar da matriz. Formulários, versões, anexos, pré-avaliação,
tarefas e eventos da linha do tempo seguem o nível ver de cada atividade. O proponente, por exemplo, vê a própria submissão e
a triagem, mas não vê as atividades de designação da Fase 2.

## Quem aparece na linha do tempo

A linha do tempo guarda o autor de cada evento, mas a resposta o omite
(`user` e `user_id` nulos) em dois casos:

- Sem a permissão `triage.review`, você não vê quem decidiu a triagem:
  `TRIAGE_APPROVED`, `TRIAGE_REJECTED`, `REVISION_REQUESTED`,
  `RETURN_REVIEW_OPENED` e o retorno sobre a IA
  (`AI_CRITERION_FEEDBACK_RECORDED`) chegam sem autor. Os pareceres por campo
  (`FIELD_REVIEWED`) nem chegam.
- O autor designado no processo segue a regra de identidade da
  [matriz](../referencia/matriz-de-acesso.md), a mesma do andamento. Você não
  vê o ocupante de cargo cego (`adhoc_evaluator`, `peer_reviewer`), o de
  laboratório isolado de outro laboratório nem o de cargo que os seus não
  identificam. O avaliador cego, por exemplo, não vê o proponente, e o
  proponente não vê o avaliador. Vale também para a designação já revogada,
  e quem tem mais de uma designação, como a revogada e a atual, some se
  alguma delas o esconde. Seus próprios eventos trazem o seu id. Se você
  soma um cargo do processo ao perfil Admin ou BraCVAM, vale a união: você
  vê o que algum deles vê.

Os convites ficam com quem gerencia participantes, inclusive os eventos do
envio por e-mail (`NOTIFICATION_*`). Os demais recebem só o próprio
`INVITE_ACCEPTED`.

## `404` em vez de `403`

Quando o usuário não pode ver algo, a resposta é `404`, igual à de um recurso
inexistente. Assim a API não revela que um processo, uma atividade ou um
laboratório existem. O `403` aparece quando o usuário vê, mas não pode agir.

## Designação efetiva

Uma designação ativa só dá acesso quando é efetiva:

- o usuário está ativo; e
- nos cargos de laboratório, o usuário tem vínculo ativo com o laboratório da
  designação, e o laboratório e a instituição estão ativos.

```mermaid
stateDiagram-v2
    Efetiva --> Inefetiva: vínculo encerrado<br/>laboratório ou instituição inativados
    Inefetiva --> Efetiva: novo vínculo com o mesmo laboratório
```

A perda de efetividade não revoga a designação nem mexe em tarefas ou dados:
só retira o acesso enquanto durar. Nos processos em andamento, cada mudança
vira `PARTICIPANT_EFFECTIVENESS_LOST` ou `_RESTORED` na linha do tempo. A
mesma regra decide a autorização, o campo `effective` da listagem de
participantes, os escopos de `GET /auth/me` e a validação de novas
designações.

## Conflito de interesse

Uma declaração de conflito vigente, em qualquer cargo do processo, bloqueia o
usuário de decidir naquele processo: parecer e decisão de triagem, ação em
tarefas (`can_act` falso), arquivamento e leitura das amostras cegas.

Valores de perfis, permissões e cargos:
[Perfis, permissões e cargos](../referencia/perfis-permissoes-cargos.md).
