# Contrato: rotas da avaliação do Comitê ad hoc

Todas as rotas ficam em `/processes/{id}/adhoc-evaluation` e exigem sessão: conta desativada recebe `401 not_authenticated`, como em qualquer rota autenticada. As escritas exigem origem confiável (`TrustedOrigin`: sessão por cookie sem `Origin` confiável recebe `403 invalid_origin`) e processo mutável (`409 invalid_transition` em processo encerrado, arquivado ou retirado). Erros no formato `{"detail": {"code", "message", "fields"}}`, com `fields` só nos erros que apontam campos. Nenhuma mensagem repete valor enviado.

As listagens seguem o envelope de `manual/referencia/listagens-e-referencias.md`: `data`, `pagination`, `filters_applied` (sempre `{}`: nenhuma listagem desta feature tem filtro) e `sort`. `page` começa em 1; `per_page` vai de 1 a 100, padrão 20. A pessoa vem como `UserRef` (`id`, `username`, `full_name`).

## Acesso comum

O acesso vem antes de qualquer checagem de estado: quem não vê a atividade recebe `404` mesmo em processo encerrado ou com a avaliação bloqueada ou encerrada. Quando várias situações valem ao mesmo tempo, a resposta é a primeira desta ordem:

1. `401 not_authenticated`
2. `403 invalid_origin`
3. `404 not_found`
4. `403 forbidden`
5. `409 invalid_transition` (processo imutável, só nas escritas, ou atividade bloqueada)
6. `409 adhoc_evaluation_closed`
7. `409 adhoc_opinion_submitted`
8. erros de conteúdo da rota (`422`, `413`, `400`, `404` sem rascunho, `409 adhoc_opinion_missing`).

A exceção é a validação do corpo JSON pelo Pydantic (`422 validation_error`), que roda antes do handler, como em todas as rotas.

| Situação | Resposta |
|---|---|
| Processo invisível ao usuário, ou usuário sem `view` em `adhoc_evaluation` na matriz (inclusive o parecerista revogado) | `404 not_found` |
| Rota do comitê chamada por quem vê a atividade sem `adhoc_evaluator` efetivo (Admin, BraCVAM, Grupo Gestor, Gerente do Estudo) | `403 forbidden` |
| Rota da gestão chamada por parecerista | `403 forbidden` |
| Atividade `BLOCKED`, inclusive depois de um encerramento seguido de reabertura dos resultados (toda rota, menos a de estado) | `409 invalid_transition` |
| Escrita com a execução vigente concluída | `409 adhoc_evaluation_closed` |

"Rota do comitê": estrutura, dados, métricas e parecer próprio. "Rota da gestão": acompanhamento e encerramento. A lista de pareceres e o download do PDF de um parecer pelo número servem aos dois grupos depois do encerramento.

Execução vigente: com a atividade `IN_PROGRESS`, a execução aberta; com a atividade `COMPLETED`, a execução concluída mais recente. Atividade `BLOCKED` não tem execução vigente.

## Estado

### `GET /processes/{id}/adhoc-evaluation`

Quem vê a atividade. `200`:

```json
{
  "status": "open",
  "run_number": 1,
  "opened_at": "2026-12-10T13:00:00Z",
  "closed_at": null
}
```

`status` segue o status da atividade: `blocked` (`BLOCKED`), `open` (`IN_PROGRESS`) ou `closed` (`COMPLETED`). Com `blocked`, `run_number`, `opened_at` e `closed_at` vêm nulos. Não traz contagem de pareceres.

## Dados e métricas (comitê)

### `GET /processes/{id}/adhoc-evaluation/structure`

Colunas do template de coleta do processo e rótulos dos laboratórios e das substâncias com resultados confirmados. `200`:

```json
{
  "columns": [
    {"key": "coluna_1", "label": "Coluna #1", "column_type": "decimal",
     "required": true, "options": null, "position": 1}
  ],
  "laboratories": ["Laboratório Cego #1", "Laboratório Cego #2"],
  "substances": ["Substância #1", "Substância #2"]
}
```

`columns` usa o schema `ResultsColumnPublic` da Spec 055, sem as colunas `text` e `select`, escritas à mão. Quem monta o catálogo escreve também a chave e o rótulo de cada coluna, e eles podem nomear a substância: o parecerista recebe `coluna_n` e `Coluna #n`, com `n` e `position` pela ordem das colunas no template, a partir de 1. `options` vem sempre `null`. `laboratories` e `substances` vêm em ordem crescente de número.

Esta rota, `/dataset` e `/metrics` criam os rótulos que faltam no primeiro acesso do comitê à avaliação aberta. Quando criam algum, gravam `ADHOC_LABELS_DRAWN` (só as contagens).

### `GET /processes/{id}/adhoc-evaluation/dataset`

Lista paginada das linhas confirmadas. `200`:

```json
{
  "data": [
    {"laboratory": "Laboratório Cego #1", "substance": "Substância #2",
     "experiment": 1, "replicate": 1, "values": {"coluna_1": "87.5"}}
  ],
  "pagination": {"page": 1, "per_page": 20, "total_items": 240, "total_pages": 12, "has_next": true, "has_prev": false},
  "filters_applied": {},
  "sort": {"by": "laboratory", "order": "asc"}
}
```

Ordem: número do laboratório, depois número da substância, experimento e réplica, todos crescentes. `values` traz as chaves `coluna_n` de `structure`, com os valores normalizados da Spec 055 (decimal como texto com ponto, data `AAAA-MM-DD`, célula vazia como `null`). Nenhum campo traz id, nome de laboratório, código cego ou substância real.

### `GET /processes/{id}/adhoc-evaluation/metrics`

Relatório calculado na consulta, sem paginação (uma entrada por coluna numérica e substância). `200`:

```json
{
  "entries": [
    {
      "column": "coluna_1",
      "substance": "Substância #1",
      "laboratories": [
        {"laboratory": "Laboratório Cego #1", "n": 6, "mean": 85.25,
         "sd": 2.130141, "cv_percent": 2.498699}
      ],
      "interlaboratory": {"laboratory_count": 2, "mean": 84.1,
                          "sd": 1.626346, "cv_percent": 1.933824}
    }
  ]
}
```

Uma entrada por coluna `integer` ou `decimal` (`column` é a chave `coluna_n` de `structure`) e por substância com ao menos um valor, ordenadas pela posição da coluna e pelo número da substância; laboratórios pelo número do rótulo. Números com até 6 casas (`ROUND_HALF_EVEN`). `sd` e `cv_percent` são `null` com menos de duas medidas (ou de dois laboratórios); `cv_percent` é `null` com média zero e usa o valor absoluto da média. Toda estatística, `mean` inclusive, é `null` acima de ~1,8 × 10³⁰⁸, que o JSON numérico não representa.

## Parecer próprio (comitê)

As quatro rotas abaixo respondem com o parecer próprio, que é a resposta de um objeto só e traz a auditoria. Só o próprio parecerista grava o parecer, então `created_by` e `updated_by` apontam para ele:

```json
{
  "id": "8a41...",
  "evaluator_number": null,
  "status": "draft",
  "classification": "needs_adjustments",
  "justification": "A variação do Laboratório Cego #2...",
  "attachment": {"filename": "parecer.pdf", "size": 182044},
  "submitted_at": null,
  "created_at": "2026-12-10T14:00:00Z",
  "updated_at": "2026-12-10T15:30:00Z",
  "created_by": {"id": "5d1e...", "username": "ana.souza", "full_name": "Ana Souza"},
  "updated_by": {"id": "5d1e...", "username": "ana.souza", "full_name": "Ana Souza"}
}
```

`status`: `draft` ou `submitted`. `attachment` é `null` sem PDF. `evaluator_number` é `null` até o encerramento, que sorteia um número para cada parecer enviado.

### `GET /processes/{id}/adhoc-evaluation/opinion`

`200` com o parecer do usuário na execução vigente, ou `404 not_found` se ele ainda não salvou nada nessa execução.

### `PUT /processes/{id}/adhoc-evaluation/opinion`

Cria ou substitui o rascunho inteiro. Corpo (campos opcionais; campo omitido ou `null` fica vazio):

```json
{"classification": "favorable", "justification": "..."}
```

`200` com o parecer. Grava `ADHOC_OPINION_DRAFT_SAVED`. Erros: `422 validation_error` (classificação fora da lista, justificativa acima de 20.000 caracteres, campo desconhecido), `409 adhoc_opinion_submitted`.

### `POST /processes/{id}/adhoc-evaluation/opinion/attachment`

`multipart/form-data`, campo `file`. Cria o rascunho se não houver e substitui o PDF anterior. `200` com o parecer. Grava `ADHOC_OPINION_PDF_ATTACHED`. Erros: `422 extension_not_allowed`, `422 invalid_opinion_file` (sem assinatura `%PDF-`), `413 file_too_large`, `400 empty_file`, `409 adhoc_opinion_submitted`.

### `GET /processes/{id}/adhoc-evaluation/opinion/attachment`

Download do PDF do próprio parecer (`application/pdf`, `Content-Disposition: attachment`, com o nome original). `404 not_found` sem parecer ou sem PDF.

### `POST /processes/{id}/adhoc-evaluation/opinion/submit`

Sem corpo. `200` com o parecer `submitted`. Grava `ADHOC_OPINION_SUBMITTED`. Pode encerrar a avaliação (ver Encerramento). Erros:

| Status | `code` | Quando |
|---|---|---|
| `404` | `not_found` | sem rascunho |
| `422` | `validation_error` | sem classificação ou sem justificativa (inclusive só espaços); `fields` aponta o campo |
| `409` | `adhoc_opinion_submitted` | parecer já enviado |

## Gestão

### `GET /processes/{id}/adhoc-evaluation/evaluators`

Quem vê a atividade sem ser do comitê, com a avaliação aberta ou encerrada. Lista paginada dos pareceristas efetivos e dos que enviaram parecer na execução vigente e saíram do comitê. `200`:

```json
{
  "data": [
    {"evaluator": {"id": "5d1e...", "username": "ana.souza", "full_name": "Ana Souza"},
     "status": "submitted", "submitted_at": "2026-12-11T10:02:00Z",
     "active": true}
  ],
  "pagination": {"page": 1, "per_page": 20, "total_items": 2, "total_pages": 1, "has_next": false, "has_prev": false},
  "filters_applied": {},
  "sort": {"by": "full_name", "order": "asc"}
}
```

Ordem: `full_name` crescente, vazio por último, depois `username`. `status`: `not_started`, `draft` ou `submitted`. `active: false` marca quem enviou e saiu do comitê; quem saiu sem enviar não aparece. Sem classificação, justificativa nem PDF. O item é derivado (designação mais parecer) e não traz auditoria.

### `POST /processes/{id}/adhoc-evaluation/close`

Gestão do processo (`is_process_manager`). Sem corpo. `200` com o estado `closed`. Erros: `403 forbidden` (fora da gestão ou Grupo Gestor com conflito de interesse vigente), `409 adhoc_opinion_missing` (nenhum parecer enviado), `409 adhoc_evaluation_closed`.

## Pareceres (depois do encerramento)

### `GET /processes/{id}/adhoc-evaluation/opinions`

Lista paginada dos pareceres enviados da execução vigente, com `sort` `{"by": "evaluator_number", "order": "asc"}`. Antes do encerramento: `409 adhoc_evaluation_in_progress`, para a gestão e para o parecerista. Os itens não trazem auditoria: a entidade tem resposta de detalhe (o parecer próprio).

Para a gestão (`AdhocOpinionManagerPage`):

```json
{
  "data": [
    {"evaluator_number": 1,
     "evaluator": {"id": "5d1e...", "username": "ana.souza", "full_name": "Ana Souza"},
     "classification": "favorable", "justification": "...",
     "attachment": {"filename": "parecer.pdf", "size": 182044},
     "submitted_at": "2026-12-11T10:02:00Z"}
  ],
  "pagination": {"page": 1, "per_page": 20, "total_items": 2, "total_pages": 1, "has_next": false, "has_prev": false},
  "filters_applied": {},
  "sort": {"by": "evaluator_number", "order": "asc"}
}
```

Para o parecerista (`AdhocOpinionPeerPage`): o mesmo item sem `evaluator`, com `is_mine` (`true` no próprio). O nome do arquivo de outro parecerista vem como `parecer-<n>.pdf`, para não repetir um nome escolhido por ele; o próprio vem com o nome original.

### `GET /processes/{id}/adhoc-evaluation/opinions/{evaluator_number}/attachment`

Download do PDF de um parecer enviado, depois do encerramento, para quem lê a lista. O nome segue a regra da lista. `404 not_found` sem PDF ou com número inexistente; `409 adhoc_evaluation_in_progress` antes do encerramento.

## Encerramento

A avaliação encerra sozinha, na mesma transação, quando há ao menos um parecer enviado e todo parecerista efetivo enviou. O sistema confere isso em três momentos:
- no envio do parecer;
- na revogação de designação de `adhoc_evaluator` (`DELETE /processes/{id}/participants/{assignment_id}`);
- na desativação de conta (`DELETE /users/{id}`).

As respostas dessas rotas não mudam: as duas últimas continuam respondendo `204`. O encerramento grava `ADHOC_EVALUATION_CLOSED` e manda o alert `adhoc_evaluation_closed` (ver [data-model.md](../data-model.md)). A tarefa da avaliação fica aberta para todo o comitê até o encerramento, que a conclui.

## Linha do tempo

`ADHOC_LABELS_DRAWN` e `ADHOC_EVALUATION_CLOSED` seguem a matriz, com o autor escondido de quem não o identifica. `GET /processes/{id}/timeline` passa a esconder `ADHOC_OPINION_DRAFT_SAVED`, `ADHOC_OPINION_PDF_ATTACHED` e `ADHOC_OPINION_SUBMITTED` de quem tem `adhoc_evaluator` no processo, exceto o autor do evento. As outras regras não mudam.
