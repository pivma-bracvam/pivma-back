# Contrato: rotas do fechamento da bancada

Todas as rotas ficam em `/processes/{id}` e exigem sessão. As escritas exigem origem confiável (`TrustedOrigin`: sessão por cookie sem `Origin` confiável recebe `403 invalid_origin`) e processo mutável. Erros no formato `{"detail": {"code", "message", "fields"}}`, com `fields` só nos erros que apontam campos. Processo que o usuário não vê responde `404`. Quem não alcança a execução do laboratório recebe a resposta de laboratório sem execução: `404 not_found` com a mensagem `LABORATORY_RUN_NOT_FOUND` de `process_engine` (Spec 037, FR-001).

Nas leituras por laboratório (`/results/{laboratory_id}`, `/rows`, `/file`, `/sample-disposal/{laboratory_id}` e `/mtr`), o laboratório fora do alcance e o laboratório sem envio confirmado ou sem registro recebem a mesma resposta: `404 not_found` com a mensagem `LABORATORY_RUN_NOT_FOUND`.

## Vínculo do template de coleta

### `PUT /processes/{id}/collection-template`

Permissão: `collection_templates.manage` (Admin, BraCVAM).

```json
{"collection_template_id": "b2a1..."}
```

`200`:

```json
{
  "process_id": "9f1c...",
  "collection_template": {"id": "b2a1...", "name": "Ensaio de irritação"},
  "previous_collection_template": null
}
```

| Status | `code` | Quando |
|---|---|---|
| `403` | `forbidden` | sem `collection_templates.manage` |
| `404` | `not_found` | processo ou template inexistente |
| `409` | `stage_3_started` | alguma atividade da fase 3 do processo já abriu execução |
| `409` | `invalid_transition` | processo encerrado, arquivado ou retirado (`ensure_process_mutable`) |

Vincular o mesmo template já vinculado responde `200` sem evento novo.

### Homologação

`GET /processes/{id}/structure-approval`: o ponto `sample_definition` pode trazer `{"code": "collection_template_missing", "laboratory": null}` em `pending`, ou `{"code": "results_rows_over_limit", "laboratory": {...}}` para cada laboratório cujos códigos × `min_experiments` × `min_replicates` passem de 10.000 linhas. A aprovação com essa pendência responde `409 structure_pending`, como as outras.

## Resultados

Leitura: quem vê `results_upload` na matriz; quem não vê recebe `404 not_found` em todas as leituras, inclusive na lista (`require_activity_access`). Escrita: `participating_laboratory`, na execução vigente do próprio laboratório; quem vê e não edita recebe `403 forbidden`.

### `GET /processes/{id}/results/template`

`200`:

```json
{
  "collection_template": {"id": "b2a1...", "name": "Ensaio de irritação"},
  "min_experiments": 2,
  "min_replicates": 3,
  "reserved_columns": ["codigo_amostra", "experimento", "replica"],
  "columns": [
    {"key": "absorbancia", "label": "Absorbância", "column_type": "decimal",
     "required": true, "options": null, "position": 1}
  ]
}
```

`409 collection_template_missing` quando o processo não tem template.

### `GET /processes/{id}/results/template/file?format=csv|xlsx`

O arquivo-modelo da Spec 041 (só o cabeçalho), `Content-Disposition: attachment`. Mesmos erros da rota acima.

### `PUT /processes/{id}/results/draft`

`multipart/form-data` com `file`. Cria ou substitui o rascunho do laboratório. `200`:

```json
{
  "id": "5e0a...",
  "status": "DRAFT",
  "run_number": 1,
  "laboratory": {"id": "...", "name": "Laboratório A", "active": true,
                 "institution": {"id": "...", "name": "...", "active": true}},
  "filename": "resultados.csv",
  "file_format": "csv",
  "row_count": 18,
  "error_count": 2,
  "errors": [
    {"line": 4, "column": "absorbancia", "code": "invalid_value",
     "message": "Valor decimal inválido."},
    {"line": null, "column": null, "code": "below_min_replicates",
     "message": "O código K7Q2M9XA tem 2 réplicas no experimento 1; o mínimo é 3."}
  ],
  "file_id": "9b1c...",
  "uploaded_at": "2026-12-07T14:03:00Z"
}
```

`errors` traz até 500 itens; `error_count` traz o total. A mensagem nomeia código cego e números do próprio laboratório, nunca o valor de uma célula. `line` é a linha do arquivo em que o registro começa. `file_id` identifica o arquivo desta prévia; cada envio gera outro.

| Status | `code` | Quando |
|---|---|---|
| `409` | `invalid_transition` | execução não está `IN_PROGRESS` (inclui resultado já confirmado) |
| `409` | `collection_template_missing` | processo sem template |
| `413` | `file_too_large` | acima de 5 MB |
| `422` | `extension_not_allowed` | extensão fora de `csv`/`xlsx` (inclui `.xls`) |
| `400` | `empty_file` | arquivo vazio |
| `422` | `invalid_results_file` | arquivo que não abre (planilha corrompida, `.xlsx` com outro conteúdo), sem nem o cabeçalho ou com mais de 10.000 linhas de dados |

Códigos de erro da prévia: `header_mismatch`, `invalid_value`, `required_missing`, `unknown_code`, `duplicate_row`, `missing_code`, `below_min_experiments`, `below_min_replicates`.

### `GET /processes/{id}/results/draft`

Só o próprio laboratório. `200` com o corpo do `PUT`, com o registro da execução vigente em qualquer estado (`DRAFT` ou `SUBMITTED`). `404 results_draft_not_found` sem registro na execução vigente.

### `GET /processes/{id}/results/draft/rows?file_id=&page=&per_page=`

`file_id` é obrigatório: o da prévia em revisão. Envelope paginado, ordem `line asc`. Item: `{"line": 2, "values": {"codigo_amostra": "K7Q2M9XA", "experimento": 1, "replica": 1, "absorbancia": "0.153"}}`. Decimal vem como texto canônico; data, `AAAA-MM-DD`.

| Status | `code` | Quando |
|---|---|---|
| `404` | `results_draft_not_found` | sem rascunho, ou rascunho de outro laboratório |
| `409` | `results_draft_changed` | `file_id` não é o do rascunho vigente: outro envio substituiu o arquivo entre as páginas |
| `422` | `validation_error` | sem `file_id` |

### `POST /processes/{id}/results/draft/submit`

Corpo `{"file_id": "<file_id da prévia revisada>"}`. `200`: o resumo de `GET /results/{laboratory_id}`.

| Status | `code` | Quando |
|---|---|---|
| `404` | `results_draft_not_found` | sem rascunho |
| `409` | `results_draft_changed` | `file_id` não é o do rascunho vigente: outro envio substituiu o arquivo depois da prévia |
| `409` | `results_draft_invalid` | rascunho com `error_count > 0` |
| `422` | `validation_error` | corpo sem `file_id` |
| `409` | `invalid_transition` | execução não está `IN_PROGRESS` |

### `GET /processes/{id}/results`

Envelope paginado dos laboratórios com resultado confirmado que o usuário alcança, ordem `laboratory.name asc`. Item:

```json
{
  "id": "5e0a...",
  "laboratory": {"id": "...", "name": "Laboratório A", "active": true,
                 "institution": {"id": "...", "name": "...", "active": true}},
  "run_number": 1,
  "row_count": 18,
  "submitted_at": "2026-12-07T14:10:00Z"
}
```

### `GET /processes/{id}/results/{laboratory_id}`

O último envio confirmado do laboratório: os campos do item acima, mais `file_format`, `filename` e `submitted_by` (`UserRef`). Sem envio confirmado ou fora do alcance: a resposta comum descrita no início.

### `GET /processes/{id}/results/{laboratory_id}/rows?page=&per_page=`

Linhas do envio confirmado, no formato das linhas do rascunho.

### `GET /processes/{id}/results/{laboratory_id}/file`

O arquivo original confirmado.

## Destinação das amostras

Leitura: quem vê `sample_disposal` na matriz; quem não vê recebe `404 not_found` em todas as leituras, inclusive na lista. Escrita: `participating_laboratory`, na execução vigente do próprio laboratório; quem vê e não edita recebe `403 forbidden`.

### `GET /processes/{id}/sample-disposal/inventory`

Só o próprio laboratório, com a execução aberta. Quem não é laboratório do processo recebe `404 not_found`; o laboratório com a execução fora de `IN_PROGRESS` (inclui destinação já enviada), `409 invalid_transition`, como nas escritas. `200`:

```json
{
  "laboratory": {"id": "...", "name": "Laboratório A", "active": true,
                 "institution": {"id": "...", "name": "...", "active": true}},
  "run_number": 1,
  "vials": [
    {"code": "K7Q2M9XA", "nominal_quantity": "5.0", "unit": "mL",
     "replaced": false}
  ],
  "mtr": null,
  "term": {"version": 1, "text": "Declaro que ..."}
}
```

`mtr`, quando há: `{"id", "filename", "size", "uploaded_at"}`. `replaced: true` marca o frasco antigo de um reenvio.

### `PUT /processes/{id}/sample-disposal/mtr`

`multipart/form-data` com `file`. `200`: `{"id", "filename", "size", "uploaded_at"}`.

| Status | `code` | Quando |
|---|---|---|
| `409` | `invalid_transition` | execução não está `IN_PROGRESS` |
| `413` | `file_too_large` | acima de `ATTACHMENT_MAX_SIZE_MB` |
| `422` | `extension_not_allowed` | extensão diferente de `pdf` |
| `400` | `empty_file` | arquivo vazio |
| `422` | `invalid_mtr_file` | conteúdo sem a assinatura `%PDF-` |

### `POST /processes/{id}/sample-disposal`

```json
{
  "term_accepted": true,
  "term_version": 1,
  "items": [
    {"code": "K7Q2M9XA", "received_quantity": "5.0",
     "consumed_quantity": "3.2", "disposed_quantity": "1.8", "unit": "mL",
     "method": "return", "tracking_code": "BR123456789"}
  ]
}
```

Quantidades como texto ou número decimal, `>= 0`, até 6 casas. `201`: o corpo de `GET /sample-disposal/{laboratory_id}`.

| Status | `code` | Quando |
|---|---|---|
| `409` | `invalid_transition` | execução não está `IN_PROGRESS` (inclui destinação já enviada) |
| `409` | `disposal_term_outdated` | `term_version` diferente da versão vigente do termo |
| `422` | `validation_error` | `term_accepted` diferente de `true`, `term_version` ausente, quantidade negativa, método fora da lista, devolução sem `tracking_code` |
| `422` | `mass_balance_mismatch` | algum item com consumido + destinado diferente do recebido; `fields` aponta `items.<i>` |
| `422` | `inventory_mismatch` | código fora do inventário, repetido ou frasco do inventário ausente |

### `GET /processes/{id}/sample-disposal`

Envelope paginado dos registros que o usuário alcança, ordem `laboratory.name asc`. Item: `{"id", "laboratory", "run_number", "item_count", "submitted_at"}`.

### `GET /processes/{id}/sample-disposal/{laboratory_id}`

O último registro do laboratório:

```json
{
  "id": "...",
  "laboratory": {"...": "LaboratoryRef"},
  "run_number": 1,
  "items": [
    {"code": "K7Q2M9XA", "received_quantity": "5.000000",
     "consumed_quantity": "3.200000", "disposed_quantity": "1.800000",
     "unit": "mL", "method": "return", "tracking_code": "BR123456789"}
  ],
  "mtr": {"id": "...", "filename": "mtr.pdf", "size": 48211,
          "uploaded_at": "..."},
  "term": {"version": 1, "text": "Declaro que ..."},
  "accepted_by": {"id": "...", "username": "lab.a", "full_name": "..."},
  "accepted_at": "2026-12-07T15:00:00Z"
}
```

### `GET /processes/{id}/sample-disposal/{laboratory_id}/mtr`

O PDF anexado ao registro. Sem MTR, sem registro ou fora do alcance: a resposta comum descrita no início.
