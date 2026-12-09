# Avaliar como Comitê ad hoc

A Etapa 4 começa com a atividade `adhoc_evaluation` (Avaliação Independente
do Comitê ad hoc). Ela abre quando todos os laboratórios concluem o envio
dos resultados ou são dispensados. Cada especialista lê os dados com
laboratórios e substâncias mascarados, escreve o próprio parecer e o envia.
A gestão acompanha quem já enviou e lê os pareceres depois do encerramento.

```mermaid
flowchart TD
    A[results_upload conclui<br/>em todos os laboratórios] --> B[Avaliação aberta<br/>tarefa para o comitê]
    B --> C[Especialista lê estrutura,<br/>dados e métricas]
    C --> D[Salva rascunho e anexa PDF]
    D --> E[Envia o parecer]
    E --> F{Todos os efetivos<br/>enviaram?}
    F -->|não| B
    F -->|sim| G[Avaliação encerrada<br/>alert à gestão]
    H[Gestão encerra com<br/>ao menos um enviado] --> G
    G --> I[Gestão e comitê leem os pareceres]
```

Todas as rotas ficam em `/processes/{id}/adhoc-evaluation`. Quem tem o
cargo `adhoc_evaluator` usa as rotas do comitê. O especialista não pode
ter permissão de perfil de acesso: toda permissão vale na plataforma
inteira, e várias abrem o proponente e os laboratórios, como
`process.participants.manage` e `triage.review`. Responde
`409 adhoc_evaluator_permission_conflict`:

- a designação de quem tem perfil com permissão, como Administrador,
  BraCVAM ou um perfil personalizado;
- a concessão de perfil com permissão a um especialista de processo em
  andamento;
- a edição que dá permissão a um perfil que ele tem;
- as rotas do comitê, se o especialista ganhou permissão por outro caminho.

O provisionamento da conta inicial e das contas de demonstração pula o
perfil de quem é especialista e registra o erro no log. Perfil sem
permissão não conta. Admin, BraCVAM, Grupo
Gestor e Gerente do Estudo consultam o estado e o acompanhamento e, depois
do encerramento, os pareceres. Os outros cargos recebem `404 not_found`.
A [matriz de acesso](../referencia/matriz-de-acesso.md) define essas
permissões na linha `adhoc_evaluation`.

## Consultar o estado

```bash
curl -s $API/processes/$PID/adhoc-evaluation -H "Authorization: Bearer $TOKEN"
```

`status` vale `blocked`, `open` ou `closed`. Com `blocked`, `run_number`,
`opened_at` e `closed_at` vêm nulos. A resposta não conta pareceres: um
especialista não sabe quantos colegas já enviaram.

## Especialista: ler os dados mascarados

```bash
curl -s $API/processes/$PID/adhoc-evaluation/structure -H "Authorization: Bearer $TOKEN"
curl -s "$API/processes/$PID/adhoc-evaluation/dataset?per_page=100" \
  -H "Authorization: Bearer $TOKEN"
curl -s $API/processes/$PID/adhoc-evaluation/metrics -H "Authorization: Bearer $TOKEN"
```

A estrutura traz as colunas `integer`, `decimal` e `date` do template de
coleta e os rótulos em uso:
"Laboratório Cego #1", "Laboratório Cego #2" e "Substância #1",
"Substância #2". O primeiro acesso do comitê sorteia os rótulos dos
laboratórios e das substâncias com resultado confirmado e grava
`ADHOC_LABELS_DRAWN`, só com as contagens. Os acessos seguintes, de qualquer
especialista, recebem os mesmos rótulos. Em processo encerrado, cancelado ou
arquivado, a API não sorteia: sem os rótulos gravados, a estrutura, os dados
e as métricas respondem `409 invalid_transition`.

Os dados listam as linhas confirmadas da execução vigente de cada
laboratório, por laboratório, substância, experimento e réplica. Nenhuma
linha traz id, nome de laboratório, código cego nem a substância real. As
colunas `text` e `select` ficam fora: o texto livre e o rótulo de uma
opção são escritos à mão e podem nomear o laboratório ou a substância. Pelo
mesmo motivo, as colunas que ficam chegam sem a chave e o rótulo do
catálogo: a estrutura, os dados e as métricas usam `coluna_1`, `coluna_2`
e assim por diante, com os rótulos "Coluna #1", "Coluna #2", pela ordem
das colunas no template.

As métricas trazem, por coluna numérica e substância, a média, o desvio
padrão amostral e o coeficiente de variação de cada laboratório e entre os
laboratórios, com até 6 casas. Com uma medida só (ou um laboratório só),
desvio e CV vêm nulos. Com média zero, o CV vem nulo. Uma estatística
acima de ~1,8 × 10³⁰⁸, que o JSON numérico não representa, também vem nula.

## Especialista: escrever o parecer

```bash
curl -s -X PUT $API/processes/$PID/adhoc-evaluation/opinion \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"classification":"needs_adjustments","justification":"..."}'
```

`classification` aceita `favorable`, `unfavorable` e `needs_adjustments`.
A justificativa vai até 20.000 caracteres. Cada `PUT` substitui o rascunho
inteiro: o campo omitido fica vazio. O número do parecer
(`evaluator_number`) vem nulo até o encerramento, que sorteia um número
para cada parecer enviado.

Anexe o PDF assinado, se houver:

```bash
curl -s -X POST $API/processes/$PID/adhoc-evaluation/opinion/attachment \
  -H "Authorization: Bearer $TOKEN" -F file=@parecer.pdf
```

Só PDF. Um arquivo sem a assinatura `%PDF-` recebe
`422 invalid_opinion_file`. Um novo anexo substitui o anterior.
`GET .../opinion` relê o rascunho, e `GET .../opinion/attachment` baixa o
PDF.

## Especialista: enviar

```bash
curl -s -X POST $API/processes/$PID/adhoc-evaluation/opinion/submit \
  -H "Authorization: Bearer $TOKEN"
```

O envio exige classificação e justificativa; sem uma delas, a API responde
`422 validation_error` com `fields` apontando o campo. Depois do envio, o
parecer não muda: salvar, anexar ou enviar de novo responde
`409 adhoc_opinion_submitted`. Antes do encerramento, ninguém do comitê vê
o parecer de outro especialista nem os eventos de rascunho, anexo e envio
dele na linha do tempo.

## Encerramento

A avaliação encerra sozinha quando há ao menos um parecer enviado e todo
especialista efetivo já enviou. A API confere isso no envio, na revogação
de uma designação `adhoc_evaluator` e na desativação de uma conta. A gestão
também pode encerrar com ao menos um parecer enviado:

```bash
curl -s -X POST $API/processes/$PID/adhoc-evaluation/close \
  -H "Authorization: Bearer $TOKEN"
```

Admin, BraCVAM e Grupo Gestor sem conflito de interesse vigente encerram.
Sem nenhum parecer enviado, a API responde `409 adhoc_opinion_missing`.
O encerramento conclui a tarefa, grava `ADHOC_EVALUATION_CLOSED` com o
motivo (`all_submitted` ou `closed_by_manager`) e manda o alert
`adhoc_evaluation_closed` ao Grupo Gestor e ao Gerente do Estudo, menos a
quem encerrou. O rascunho de quem não enviou fica guardado e não entra na
leitura. Depois do encerramento, as escritas do comitê respondem
`409 adhoc_evaluation_closed`.

## Gestão: acompanhar

```bash
curl -s $API/processes/$PID/adhoc-evaluation/evaluators -H "Authorization: Bearer $TOKEN"
```

A lista mostra cada especialista com `not_started`, `draft` ou `submitted`,
sem classificação, justificativa nem PDF. Quem enviou e saiu do comitê
aparece com `active: false`; quem saiu sem enviar some da lista.

## Ler os pareceres

```bash
curl -s $API/processes/$PID/adhoc-evaluation/opinions -H "Authorization: Bearer $TOKEN"
curl -s $API/processes/$PID/adhoc-evaluation/opinions/2/attachment \
  -H "Authorization: Bearer $TOKEN" -o parecer-2.pdf
```

Antes do encerramento, as duas rotas respondem
`409 adhoc_evaluation_in_progress`. Depois, a gestão recebe os pareceres
enviados com o nome de cada especialista. O especialista recebe os mesmos
pareceres sem identidade: o próprio vem com `is_mine: true`, e o PDF de
outro vem como `parecer-<n>.pdf`.

## Reabertura dos resultados

Se a gestão reabre o envio dos resultados de um laboratório, a avaliação
volta a `blocked`. Uma execução aberta é cancelada; uma encerrada continua
no banco com os pareceres. Quando o laboratório confirma de novo, abre a
execução seguinte, sem pareceres e com os mesmos rótulos.
