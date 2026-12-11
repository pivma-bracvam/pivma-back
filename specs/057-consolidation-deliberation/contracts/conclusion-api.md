# Contrato: consolidação, deliberação e consulta pública (Spec 057)

Escritas exigem sessão e origem confiável (`403 invalid_origin`). Quem não vê a atividade recebe `404`; quem vê e não edita, ou tem conflito de interesse vigente, `403`. Erros no formato `{"detail": {"code", "message", "fields"?}}`.

## Consolidação

### `GET /processes/{id}/technical-consolidation`

Admin, BraCVAM, Gerente do Estudo e Grupo Gestor. Parecerista ad hoc: `403` se a matriz o deixar ver, `404` nos demais casos.

```json
{
  "status": "open",
  "run_number": 1,
  "opened_at": "2026-12-10T10:00:00",
  "closed_at": null,
  "quorum": {"reached": true, "submitted_count": 1, "evaluator_count": 3},
  "opinions": [
    {"evaluator_number": 1, "evaluator": {"id": "…", "username": "…", "full_name": "…"}, "classification": "favorable", "justification": "…", "attachment": null, "submitted_at": "…"}
  ],
  "votes": {"favorable": 1, "unfavorable": 0, "needs_adjustments": 0},
  "divergent": false,
  "blind_laboratories": [{"label": "Laboratório Cego #1", "laboratory": {"id": "…", "name": "…", "active": true, "institution": {"id": "…", "name": "…"}}}],
  "consolidation": null
}
```

- `status`: `blocked`, `open` ou `closed`.
- `evaluator_count`: pareceristas efetivos mais os que enviaram e saíram.
- Sem quórum, `opinions` e `blind_laboratories` vêm vazios.
- `consolidation`: `status` (`draft` ou `submitted`), os três textos, `submitted_at` e auditoria. Nulo para quem só lê, enquanto for rascunho.

### `PUT /processes/{id}/technical-consolidation`

Grupo Gestor. Corpo com `divergences`, `limitations` e `complementary_requests`, todos opcionais; campo omitido fica nulo. Responde `200` com a consolidação.

### `POST /processes/{id}/technical-consolidation/submit`

Grupo Gestor. Responde `200` com a consolidação. Sem divergências ou limitações: `422 validation_error`, com `fields`.

Nas duas escritas: `409 quorum_not_reached` antes do quórum e `409 consolidation_submitted` depois do envio.

## Pedidos de esclarecimento

Um pedido: `id`, `status`, `recipient`, `requested_by`, `message`, `answer`, `requested_at`, `answered_at`. `requested_by` vem nulo a quem não vê a consolidação.

| Rota | Quem | Erros próprios |
|---|---|---|
| `GET /processes/{id}/clarifications` (paginada, mais recente primeiro) | quem vê a consolidação lê todos; os demais participantes, os próprios | `404` a quem não participa |
| `POST /processes/{id}/clarifications` → `201`; corpo `recipient_id`, `message` | Grupo Gestor | `422 invalid_recipient`; `409 quorum_not_reached`; `409 consolidation_submitted` |
| `POST /processes/{id}/clarifications/{clarification_id}/answer` → `200`; corpo `answer` | o destinatário; os demais recebem `404` | `409 clarification_answered`; `409 invalid_transition` com a consolidação fechada |

## Deliberação

| Rota | Quem | Resposta e erros próprios |
|---|---|---|
| `GET /processes/{id}/final-deliberation` | quem vê a atividade; depois do registro, todo participante efetivo | estado e `deliberation` (nulo antes do registro) |
| `POST /processes/{id}/final-deliberation` (multipart) | BraCVAM, Grupo Gestor | `201` com o estado; `409 invalid_transition` bloqueada ou já registrada; `422` sem campo ou sem PDF; `422 extension_not_allowed`; `422 invalid_report_file`; `413` acima do limite |
| `GET /processes/{id}/final-deliberation/report` | os mesmos do `GET`, depois do registro | PDF |
| `PATCH /processes/{id}/final-deliberation/publication`; corpo `is_public` | BraCVAM | `200` com o estado; `403` ao Grupo Gestor; `409 invalid_transition` sem deliberação |

Campos do multipart: `verdict`, `justification`, `recommendations` e `report`, todos obrigatórios.

`deliberation`: `verdict`, `justification`, `recommendations`, `is_public`, `decided_at` e `decided_by` (nulo a quem não vê a atividade pela matriz).

## Consulta pública (sem login)

| Rota | Resposta |
|---|---|
| `GET /public/methods` (paginada, mais recente primeiro; filtro `verdict`) | `code`, `title`, `template`, `verdict`, `recommendations`, `decided_at` |
| `GET /public/methods/{code}/report` | PDF; `404` se não existe ou não está publicado |

## Rotas existentes

`GET /processes` e `GET /processes/{id}` ganham `verdict` (nulo sem deliberação), e a listagem, o filtro `?verdict=`. A mudança é aditiva.
