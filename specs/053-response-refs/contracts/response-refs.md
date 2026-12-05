# Contrato: referências nas respostas (fase 1)

Só acréscimos. Nenhum campo atual some nem muda de tipo. Cada campo obsoleto continua com o valor de hoje e aparece no OpenAPI com `deprecated: true`.

## Campos novos e campos obsoletos

| Schema | Rotas | Campo novo | Campo obsoleto (sai na Spec 054) | Na Spec 054 |
|---|---|---|---|---|
| `TimelineEvent` | `GET /processes/{id}/timeline` | `user: UserRef \| null` | `user_id` | sai |
| `TaskDetail` | `GET /tasks/{id}` | `process: ProcessRef`, `phase: PhaseRef` | `process_id` | sai |
| `SampleBlindCode` | `GET /processes/{id}/samples`, `POST /processes/{id}/samples`, `PATCH .../samples/{substance_id}`, `PUT .../sds` | `laboratory: LaboratoryRef` | `laboratory_id`, `laboratory_name` | saem |
| `ProfileAssignmentPublic` | `POST /rbac/users/{user_id}/profiles/{profile_id}` | `user: UserRef`, `profile: ProfileRef`, `created_by_user`, `deleted_by_user` | `user_id`, `profile_id`, `created_by`, `deleted_by` | `*_id` saem; `*_by` vira `UserRef`; `*_by_user` sai |
| `RbacChangePublic` | `GET /rbac/changes` | `actor: UserRef \| null` | `actor_user_id` | sai |
| `InstitutionalChangePublic` | `GET /institutional/changes` | `actor: UserRef \| null` | `actor_user_id` | sai |
| `ParticipantAssignmentPublic` | `GET/POST /processes/{process_id}/participants`, histórico | `assigned_by_user: UserRef \| null` | `assigned_by` | vira `UserRef`; `assigned_by_user` sai |
| `InvitePublic`, `InviteCreatedResponse` | convites do processo, `POST /invites/{token}/accept` (`invite`) | `created_by_user`, `accepted_by_user`, `revoked_by_user` | `created_by`, `accepted_by`, `revoked_by` | viram `UserRef`; `*_by_user` saem |
| `InstitutionDetail` (novo) | `GET/PATCH /institutional/institutions/{id}`, `POST /institutional/institutions` | `created_by_user`, `updated_by_user`, `deleted_by_user` | `created_by`, `updated_by`, `deleted_by` | viram `UserRef`; `*_by_user` saem |
| `LaboratoryDetail` (novo) | `GET/PATCH /institutional/laboratories/{id}`, `POST /institutional/laboratories` | idem | idem | idem |
| `ProfileDetail` (novo) | `POST /rbac/profiles`, `PATCH /rbac/profiles/{id}` | idem | idem | idem |
| `AffiliationDetail` (novo) | `POST /institutional/users/{user_id}/affiliations` | idem | idem | idem |
| `CollectionTemplatePublic` | `GET/PATCH /collection-templates/{id}`, `POST /collection-templates` | `created_by_user`, `updated_by_user` | `created_by`, `updated_by` | viram `UserRef`; `*_by_user` saem |
| `InstitutionPublic`, `LaboratoryPublic`, `ProfilePublic`, `AffiliationPublic` (itens de listagem) | listagens dos catálogos | — | `created_by`, `updated_by`, `deleted_by` | saem da listagem |
| `CollectionTemplateSummary` (item de listagem) | `GET /collection-templates` | — | `created_by`, `updated_by` | saem da listagem |

`*_by_user` vem nulo quando o `*_by` correspondente é nulo.

## Regras

- `user` da linha do tempo é nulo exatamente quando `user_id` é nulo: autor oculto pelo cegamento, triagem sem `triage.review` ou evento sem autor.
- `TaskDetail.process` e `TaskDetail.phase` têm os mesmos valores do item da mesma tarefa em `GET /tasks`.
- `UserRef` traz `id`, `username` e `full_name`. Nunca o e-mail.
- Pessoa ou laboratório desativado aparece na referência com `active` (laboratório) ou com os dados atuais (pessoa).

## Exemplo: evento da linha do tempo

```json
{
  "id": "…",
  "event_type": "TRIAGE_DECISION",
  "user_id": "6f1c…",
  "user": {"id": "6f1c…", "username": "ana.triagem", "full_name": "Ana Souza"},
  "activity_run_id": "…",
  "occurred_at": "2026-12-04T13:00:00Z",
  "context_data": {}
}
```

## Exemplo: detalhe de laboratório

```json
{
  "id": "…",
  "name": "Laboratório de Toxicologia",
  "active": true,
  "institution": {"id": "…", "name": "Instituto X", "active": true},
  "created_by": "9a2e…",
  "created_by_user": {"id": "9a2e…", "username": "admin", "full_name": "Admin"},
  "created_at": "2026-11-01T10:00:00Z",
  "updated_by": null,
  "updated_by_user": null,
  "updated_at": null,
  "deleted_by": null,
  "deleted_by_user": null,
  "deleted_at": null
}
```
