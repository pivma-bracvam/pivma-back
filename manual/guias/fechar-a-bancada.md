# Fechar a bancada

Depois do recebimento, cada laboratório participante tem duas atividades na
Etapa 3: `results_upload` (envio dos resultados) e `sample_disposal`
(devolução ou descarte das amostras). As duas abrem uma execução por
laboratório. O envio confirmado dos resultados abre a destinação; o envio da
destinação encerra a participação do laboratório na bancada.

```mermaid
flowchart TD
    A[Recebimento do laboratório conclui] --> B[Laboratório envia o arquivo]
    B --> C{Prévia sem erro?}
    C -->|não| B
    C -->|sim| D[Laboratório confirma<br/>results_upload conclui]
    D --> E[Laboratório informa o balanço<br/>anexa o MTR e aceita o termo]
    E --> F[sample_disposal conclui]
    G[Gestão dispensa o laboratório] --> E
```

O processo precisa de um template de coleta vinculado. Sem ele a homologação
da estrutura fica pendente; veja
[Montar um template de coleta](montar-template-de-coleta.md#vincular-o-template-ao-processo).

## Laboratório: consultar o formato

```bash
curl -s $API/processes/$PID/results/template -H "Authorization: Bearer $TOKEN"
curl -s "$API/processes/$PID/results/template/file?format=csv" \
  -H "Authorization: Bearer $TOKEN" -o modelo.csv
```

A primeira chamada traz as colunas reservadas (`codigo_amostra`,
`experimento`, `replica`), as colunas do template com tipo e
obrigatoriedade e os mínimos de experimentos e réplicas. A segunda baixa o
arquivo-modelo em CSV ou XLSX, só com o cabeçalho.

## Laboratório: enviar e corrigir

```bash
curl -s -X PUT $API/processes/$PID/results/draft \
  -H "Authorization: Bearer $TOKEN" -F file=@bancada.csv
```

Cada envio cria ou substitui o rascunho da execução e devolve a prévia:
`row_count`, `error_count`, `file_id` e até 500 erros ordenados por linha.
Um erro traz `line`, `column`, `code` e uma mensagem que não repete o valor
da célula. `line` é a linha do arquivo em que o registro começa, contando a
célula entre aspas que ocupa mais de uma linha do CSV.

O leitor aceita:

- CSV em UTF-8 (com ou sem BOM) ou Latin-1, separado por `;` ou `,`,
  conforme o cabeçalho;
- XLSX, lido na primeira planilha;
- vírgula ou ponto decimal, com todos os dígitos enviados (a API só tira os
  zeros à direita), datas `AAAA-MM-DD` ou `DD/MM/AAAA` e opções de lista sem
  diferenciar maiúsculas;
- até 10.000 linhas de dados e 5 MB.

| `code` do erro | Quando |
|---|---|
| `header_mismatch` | Cabeçalho diferente do modelo; as linhas não são lidas |
| `invalid_value` | Valor fora do tipo da coluna |
| `required_missing` | Célula obrigatória vazia |
| `unknown_code` | Código que não é do laboratório |
| `duplicate_row` | Mesmo código, experimento e réplica repetidos |
| `missing_code` | Código do laboratório sem linha no arquivo |
| `below_min_experiments` | Código com menos experimentos que o mínimo |
| `below_min_replicates` | Experimento com menos réplicas que o mínimo |

`GET /results/draft` relê o rascunho e `GET /results/draft/rows?file_id=<file_id>`
pagina as linhas normalizadas. Mande em cada página o `file_id` da prévia:
se outro envio trocou o arquivo entre uma página e outra, a API responde
`409 results_draft_changed` e você recomeça pela prévia atual. Só o próprio
laboratório vê o rascunho.

## Laboratório: confirmar

```bash
curl -s -X POST $API/processes/$PID/results/draft/submit \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"file_id":"<file_id da prévia>"}'
```

Envie o `file_id` da prévia que você revisou. Se outro envio substituiu o
arquivo depois dela, a API responde `409 results_draft_changed` e não grava
nada: releia o rascunho e confirme a prévia atual. Só um rascunho sem erro é
confirmado. A confirmação grava o envio, conclui
a execução de `results_upload` do laboratório, avisa o Grupo Gestor e o
Gerente do Estudo por alert e abre a destinação. Depois dela, novos envios
respondem `409 invalid_transition`, até a gestão reabrir a execução.

## Laboratório: prestar contas dos frascos

```bash
curl -s $API/processes/$PID/sample-disposal/inventory \
  -H "Authorization: Bearer $TOKEN"
```

O inventário lista os frascos que o laboratório recebeu no processo, com a
quantidade e a unidade nominais quando o Grupo de Seleção as informou. O
frasco antigo de um reenvio aparece com `replaced: true`, porque continua no
laboratório. A resposta traz também o MTR anexado e o texto do termo
vigente.

Anexe o Manifesto de Transporte de Resíduos, se houver:

```bash
curl -s -X PUT $API/processes/$PID/sample-disposal/mtr \
  -H "Authorization: Bearer $TOKEN" -F file=@mtr.pdf
```

Só PDF. Um novo anexo substitui o anterior. Depois envie o balanço:

```bash
curl -s -X POST $API/processes/$PID/sample-disposal \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"term_accepted":true,"term_version":1,"items":[{"code":"K7Q2M9XA",
       "received_quantity":"5.0","consumed_quantity":"3.2",
       "disposed_quantity":"1.8","unit":"mL","method":"return",
       "tracking_code":"BR123456789"}]}'
```

| Campo | Regra |
|---|---|
| `term_accepted` | Tem de ser `true` |
| `term_version` | A `version` do termo que o inventário mostrou; se o termo mudou, `409 disposal_term_outdated` |
| `items` | Um por frasco do inventário, sem faltar nem repetir |
| quantidades | Decimais `>= 0`, até 6 casas; consumido mais destinado igual ao recebido |
| `unit` | De 1 a 16 caracteres |
| `method` | `certified_disposal`, `autoclaving`, `incineration` ou `return` |
| `tracking_code` | Obrigatório em `return`; até 64 caracteres |

O registro guarda o texto do termo, quem aceitou e quando, e conclui a
execução de `sample_disposal`. O laboratório dispensado antes do recebimento
recebe o inventário vazio e envia `items: []` com o termo aceito.

## Quem consulta

```bash
curl -s $API/processes/$PID/results -H "Authorization: Bearer $TOKEN"
curl -s $API/processes/$PID/results/$LAB/rows -H "Authorization: Bearer $TOKEN"
curl -s $API/processes/$PID/results/$LAB/file -H "Authorization: Bearer $TOKEN"
curl -s $API/processes/$PID/sample-disposal -H "Authorization: Bearer $TOKEN"
curl -s $API/processes/$PID/sample-disposal/$LAB/mtr \
  -H "Authorization: Bearer $TOKEN"
```

As listas trazem o envio confirmado mais recente e o registro de destinação
mais recente de cada laboratório que você alcança, por nome do laboratório.
A [matriz de acesso](../referencia/matriz-de-acesso.md) define quem lê:

| Atividade | Leem todos os laboratórios |
|---|---|
| `results_upload` | Admin, BraCVAM, Estatístico, Grupo Gestor, Gerente do Estudo |
| `sample_disposal` | Admin, BraCVAM, Grupo Gestor, Gerente do Estudo, Grupo de Seleção de Amostras |

O laboratório lê só o próprio registro. Quem não alcança o laboratório e
quem pede um laboratório sem envio recebem a mesma resposta, `404 not_found`,
para que a resposta não revele se o outro laboratório já enviou. As linhas
dos resultados mostram só códigos cegos.
