# Contrato: designação, convite e leituras de cargo

Nenhuma rota nova e nenhum formato de sucesso novo (SC-006). Este arquivo
lista só o que muda no comportamento das rotas existentes.

## Erro novo

```json
{"detail": {"code": "role_already_held", "message": "O usuário já tem o cargo sponsor neste processo."}}
```

- Status `409`.
- A mensagem nomeia o cargo ativo pela chave gravada. Na corrida em que a
  designação vencedora já foi revogada, a mensagem é
  `O usuário já tem um cargo neste processo.` (FR-010).
- Substitui `409 duplicate` na designação e no aceite. `duplicate` continua
  nos demais usos (perfis, vínculos, convite pendente repetido, nomes).

## `POST /processes/{process_id}/participants`

| Situação | Antes | Depois |
|---|---|---|
| Pessoa sem cargo ativo no processo | `201` | `201`, e um envio `assignment_email` para a conta quando o e-mail está configurado e quem designa não é a própria pessoa |
| Mesmo cargo já ativo | `409 duplicate` | `409 role_already_held` |
| Outro cargo já ativo (ativo e efetivo ou não) | `201` | `409 role_already_held` |
| Usuário inexistente / inativo | `404` / `409 inactive_entity` | igual, antes da regra |
| Sem vínculo laboratorial | `409 conflict` | igual, depois da regra |

Corpo e resposta sem mudança.

## `DELETE /processes/{process_id}/participants/{assignment_id}`

`204` como hoje. Passa a cancelar o envio `assignment_email` ainda pendente da
designação (`NOTIFICATION_CANCELLED`, `error_code` `cancelled_revoked`).

## `POST /processes/{process_id}/participants/invites`

Checagens antes da conversão, em ordem e sem mudança: permissão (`403`),
processo (`404`, `409 process_closed`), canal (`409 channel_unavailable`),
laboratório (`404`, `409 inactive_entity`).

| E-mail | Resposta |
|---|---|
| Sem conta ativa, ou de conta sem a posse do e-mail comprovada (hoje, toda conta; research R11) | `201`, `status` `pending`, como hoje |
| Com nome de exibição (`Maria <maria@x.org>`) | `422`; nada gravado (R12) |
| De conta ativa com posse comprovada, sem cargo no processo | `201`, mesmo formato, `status` `accepted`, `accepted_by` = id da conta, `accepted_at` preenchido, `delivery` nulo, `token` presente |
| De conta ativa com posse comprovada e cargo no processo | `409 role_already_held`; nada gravado |
| De conta ativa com posse comprovada, sem vínculo com o laboratório do convite | `409` atual da designação sem vínculo; nada gravado |

O `token` de um convite convertido não tem uso: `GET /invites/{token}`
responde `404` e `POST /invites/{token}/accept` responde
`409 invite_not_pending`.

## `POST /invites/{token}/accept`

Checagens de hoje primeiro: convite inexistente (`404`), e-mail diferente
(`403 invite_email_mismatch`), não pendente (`409 invite_not_pending`),
expirado (`409 invite_expired`). Depois a designação:

| Situação | Antes | Depois |
|---|---|---|
| Pessoa já tem cargo ativo no processo | `200` (cargo diferente) ou `409 duplicate` (mesmo cargo) | `409 role_already_held`; o convite continua `pending` e o envio pendente do convite não é cancelado |

O aceite nunca registra o e-mail da designação.

## `GET /processes/{process_id}/timeline` (linha do tempo)

`NOTIFICATION_*` com `subject_type` `participant_assignment` aparecem só para
quem gere participantes, como os de `role_assignment_invite`.

## `GET /auth/me` e `GET /users/{id}/process-roles`

Formato sem mudança. Garantia nova: com cargos ativos, `roles` tem no máximo
um item por processo. A listagem de revogados (`active=false`) pode ter
vários.
