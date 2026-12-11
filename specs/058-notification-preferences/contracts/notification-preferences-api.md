# Contrato: preferências de notificação (Spec 058)

As duas rotas valem para a pessoa logada. Não existe rota para a preferência de outra pessoa.

## `GET /notification-preferences`

`200`:

```json
{
  "categories": [
    {"key": "tasks", "enabled": true, "mandatory": false},
    {"key": "progress", "enabled": true, "mandatory": false},
    {"key": "assignments", "enabled": true, "mandatory": true},
    {"key": "bench", "enabled": false, "mandatory": false}
  ]
}
```

- Sempre quatro itens, nesta ordem.
- `mandatory: true`: a categoria não pode ser desligada. Mostre a chave travada.
- Em `progress`, os avisos `clarification_requested` e `final_deliberation_recorded` chegam mesmo com `enabled: false`.

| Erro | Quando |
|---|---|
| `401` | sem sessão |

## `PATCH /notification-preferences`

Envie só o que muda. `null` ou campo ausente mantém o valor.

```json
{"tasks": false, "bench": true}
```

`200`: o mesmo corpo do `GET`, já atualizado.

| Erro | Quando |
|---|---|
| `401` | sem sessão |
| `403` | origem não confiável |
| `422 validation_error` | campo desconhecido, `assignments` ou valor que não seja booleano |

Com erro, nada muda.

## Efeito nas outras rotas

- `GET /alerts`: deixa de receber os avisos novos da categoria desligada. Os antigos e o `unread_count` ficam.
- `GET /tasks`: não muda.
