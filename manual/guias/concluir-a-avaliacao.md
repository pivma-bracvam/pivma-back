# Concluir a avaliação

Com os pareceres do Comitê ad hoc enviados, o Grupo Gestor escreve a síntese
(`technical_consolidation`). Depois dela, o BraCVAM ou o Grupo Gestor
registra o resultado do estudo (`final_deliberation`), e o processo encerra.
O BraCVAM decide se o método aparece na consulta pública.

```mermaid
flowchart TD
    A[Avaliação ad hoc encerrada] --> B[Grupo Gestor lê o painel]
    B --> C[Pede esclarecimentos,<br/>se precisar]
    B --> D[Salva e envia a síntese]
    C --> D
    D --> F{Todos os laboratórios<br/>destinaram as amostras?}
    F -->|sim| G[Deliberação aberta]
    G --> H[Resultado e relatório em PDF]
    H --> I[Processo CLOSED,<br/>participantes avisados]
    I --> J[BraCVAM publica o método]
```

## Ler o painel da consolidação

```bash
curl -s $API/processes/$PID/technical-consolidation -H "Authorization: Bearer $TOKEN"
```

Grupo Gestor, Admin, BraCVAM e Gerente do Estudo leem o painel. Os outros
cargos recebem `404`.

| Campo | Conteúdo |
|---|---|
| `status` | `blocked`, `open` ou `closed` |
| `quorum` | `reached`, e quantos enviaram (`submitted_count`) entre quantos (`evaluator_count`) |
| `opinions` | Os pareceres enviados, com o nome de cada especialista |
| `votes`, `divergent` | A contagem por classificação, e se há mais de uma |
| `blind_laboratories` | O laboratório real de cada rótulo cego |
| `consolidation` | A síntese; nula para quem só lê, enquanto for rascunho |

`quorum.reached` fica verdadeiro quando a avaliação encerra, mesmo com um
parecer só. Antes disso, `opinions` e `blind_laboratories` vêm vazios. O
painel mostra as substâncias só pelo rótulo.

## Pedir esclarecimento

O Grupo Gestor pergunta a uma pessoa do processo enquanto a consolidação
está aberta:

```bash
curl -s -X POST $API/processes/$PID/clarifications \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"recipient_id":"...","message":"Qual lote vocês usaram?"}'
```

A pessoa precisa ter designação efetiva e não pode ser quem pede, avaliador
ad hoc nem revisor por pares. Fora disso, a API responde
`422 invalid_recipient`. Ela recebe alert e e-mail, e responde uma vez:

```bash
curl -s $API/processes/$PID/clarifications -H "Authorization: Bearer $TOKEN"
curl -s -X POST $API/processes/$PID/clarifications/$PEDIDO/answer \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"answer":"Lote 42."}'
```

Quem vê a consolidação lista todos os pedidos. Os demais participantes
listam só os próprios, com `requested_by` nulo. A resposta manda um alert
ao Grupo Gestor.

Um pedido sem resposta não segura o envio da síntese: o envio o deixa
`closed`, e a resposta passa a receber `409 invalid_transition`.

## Escrever e enviar a síntese

```bash
curl -s -X PUT $API/processes/$PID/technical-consolidation \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"divergences":"...","limitations":"...","complementary_requests":null}'
curl -s -X POST $API/processes/$PID/technical-consolidation/submit \
  -H "Authorization: Bearer $TOKEN"
```

Só o Grupo Gestor escreve e vê o rascunho. Cada `PUT` substitui o rascunho
inteiro: o campo omitido fica nulo. O envio exige `divergences` e
`limitations`; sem uma delas, a API responde `422 validation_error` com o
campo em `fields`. Cada texto vai até 20.000 caracteres. Depois do envio, as
duas rotas respondem `409 consolidation_submitted`.

## Deliberar

A deliberação abre quando o Grupo Gestor envia a síntese e todos os
laboratórios destinam as amostras. O laboratório dispensado também
confirma a destinação.

```bash
curl -s -X POST $API/processes/$PID/final-deliberation \
  -H "Authorization: Bearer $TOKEN" \
  -F verdict=validated_with_restrictions \
  -F justification='...' -F recommendations='...' \
  -F report=@relatorio.pdf
```

BraCVAM e Grupo Gestor deliberam. Os quatro campos são obrigatórios. `verdict`
aceita `validated`, `validated_with_restrictions` e `not_validated`. O
relatório é um PDF que a equipe prepara fora da plataforma. Se a API recusar
o envio, o processo não muda.

O registro encerra o processo:

- o processo fica `CLOSED`, e o resultado fica em `verdict`;
- as fases ficam `COMPLETED`;
- a plataforma cancela a resolução de problema de recebimento que tiver
  sobrado aberta;
- todos os participantes, menos quem deliberou, recebem alert e e-mail, sem
  o PDF.

A deliberação não muda depois de gravada: um segundo envio recebe
`409 invalid_transition`.

## Ler o resultado

```bash
curl -s $API/processes/$PID/final-deliberation -H "Authorization: Bearer $TOKEN"
curl -s $API/processes/$PID/final-deliberation/report \
  -H "Authorization: Bearer $TOKEN" -o relatorio.pdf
```

Antes do registro, Admin, BraCVAM, Grupo Gestor e Gerente do Estudo leem o
estado. Depois, todo participante com designação efetiva lê o resultado e
baixa o relatório, inclusive o avaliador ad hoc. `decided_by` vem nulo a quem
não é desses quatro cargos, e o arquivo sai como
`relatorio-tecnico-final-<código>.pdf`.

!!! warning "O PDF sai como foi enviado"

    A plataforma não confere o conteúdo do PDF. Quem delibera garante que ele
    não expõe o que deve ficar cego.

`GET /processes` e `GET /processes/{id}` também trazem `verdict`, e a
listagem aceita o filtro `?verdict=`.

## Publicar o método

```bash
curl -s -X PATCH $API/processes/$PID/final-deliberation/publication \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"is_public":true}'
```

Só o BraCVAM publica e recolhe, inclusive com o processo arquivado. O método
começa não publicado. Publicado, ele aparece sem login:

```bash
curl -s "$API/public/methods?verdict=validated"
curl -s $API/public/methods/$CODIGO/report -o relatorio.pdf
```

A lista traz `code`, `title`, `template`, `verdict`, `recommendations` e
`decided_at`. O método não publicado e o código inexistente recebem o mesmo
`404`.

## Reabertura dos resultados

Se a gestão reabre os resultados de um laboratório antes da deliberação, a
consolidação e a deliberação voltam a `blocked`. A síntese anterior fica
gravada, os pedidos sem resposta fecham, e a consolidação seguinte começa
vazia.
