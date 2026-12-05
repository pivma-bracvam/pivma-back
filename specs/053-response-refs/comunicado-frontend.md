# Comunicado ao frontend: referências nas respostas da API

**De**: equipe de backend da pi\*VMA
**Para**: equipe de frontend da pi\*VMA
**Data**: 2026-12-04
**Assunto**: campos novos nas respostas (Spec 053) e remoção dos campos obsoletos (Spec 054)
**Contato no backend**: _a preencher_
**Prazo pedido para a migração**: _a preencher_

## Resumo

A API passa a entregar referências resumidas (`{id, username, full_name}` para pessoas, `{id, name, active, institution}` para laboratórios e assim por diante) nos lugares onde hoje entrega só um identificador. A mudança acontece em duas entregas:

1. **Spec 053 (agora)**: só acrescenta campos. Nada sai e nada muda de tipo. Os campos que vão sair aparecem no OpenAPI como `deprecated` (riscados no `/docs`).
2. **Spec 054 (depois da migração de vocês)**: remove os campos obsoletos e troca o tipo dos campos de auditoria `*_by`, de UUID para referência de pessoa. Essa entrega quebra quem ainda lê os campos antigos. Por isso, backend e frontend publicam juntos, numa data combinada.

## Por que mudamos

Com o identificador solto, vocês precisam de outra chamada para mostrar um nome, ou a tela fica sem o dado. Exemplos de hoje: a linha do tempo da triagem não mostra o autor de cada evento; o detalhe da tarefa traz menos que o item da mesma tarefa em `GET /tasks`; a auditoria dos catálogos chega como UUID e nenhuma tela a exibe.

Ao mesmo tempo, não queremos aumentar as listagens. O item de listagem continua enxuto, e a resposta de um objeto só (consulta por id, criação, alteração) traz a auditoria com nome. As regras completas estão no manual do backend, em `manual/referencia/listagens-e-referencias.md`, seções "Formato das respostas" e "Campos obsoletos".

## O que muda agora (Spec 053)

| Resposta | Campo novo | Substitui (obsoleto) | Onde vocês usam hoje |
|---|---|---|---|
| Linha do tempo, `GET /processes/{id}/timeline` | `user: {id, username, full_name} \| null` | `user_id` | `types/Triagem.ts` (`TriageTimelineEvent.user_id`) |
| Detalhe da tarefa, `GET /tasks/{id}` | `process: {id, code, title}`, `phase: {key, order}` | `process_id` | `services/Tarefa.ts:48` (validador), `types/Tarefa.ts:37` |
| Códigos cegos da substância, `GET/POST/PATCH /processes/{id}/samples…` | `blind_codes[].laboratory: {id, name, active, institution}` | `laboratory_id`, `laboratory_name` | BFF `app/(paginas)/api/processes/[processId]/samples/route.ts:48` (lista fixa de campos) |
| Atribuição de perfil, `POST /rbac/users/{user_id}/profiles/{profile_id}` | `user`, `profile: {id, name, active}`, `created_by_user`, `deleted_by_user` | `user_id`, `profile_id`, `created_by`, `deleted_by` | Nenhum uso encontrado |
| Trilhas, `GET /rbac/changes` e `GET /institutional/changes` | `actor: {id, username, full_name} \| null` | `actor_user_id` | `types/Observabilidade.ts:11` |
| Designações, `GET/POST /processes/{id}/participants` e histórico | `assigned_by_user` | `assigned_by` | `services/ParticipacaoProcesso.ts:475` (validador) |
| Convites do processo e `POST /invites/{token}/accept` (`invite`) | `created_by_user`, `accepted_by_user`, `revoked_by_user` | `created_by`, `accepted_by`, `revoked_by` | `services/ParticipacaoProcesso.ts:504-522`, `types/ParticipacaoProcesso.ts:49`, `app/(paginas)/processos/composition-workspace.tsx:612` (compara `accepted_by` com `participant.user.id`) |
| Instituição, laboratório, perfil e vínculo: consulta por id, criação e alteração | `created_by_user`, `updated_by_user`, `deleted_by_user` | `created_by`, `updated_by`, `deleted_by` | `services/Institucional.ts:234-236`, `types/Institucional.ts`, `types/Rbac.ts` (`PermissionProfile`) |
| Template de coleta: consulta por id, criação e alteração | `created_by_user`, `updated_by_user` | `created_by`, `updated_by` | Nenhum uso encontrado |
| Itens das listagens de instituições, laboratórios, perfis, vínculos e templates de coleta | nenhum | `created_by`, `updated_by`, `deleted_by` | `services/Institucional.ts:234-236` valida esses campos também nos itens da lista |

Valores de referência:

- Cada `*_by_user` vem `null` quando o `*_by` correspondente é `null`.
- `user` da linha do tempo vem `null` exatamente quando `user_id` vem `null`: evento do sistema, autor oculto pelo cegamento ou triagem lida sem `triage.review`.
- Nenhuma referência de pessoa traz e-mail.

**Alertas**: `AlertTarget` não muda. Todo alerta de tarefa (`task_opened`) já traz `activity_key` em `params`. Vocês podem usá-lo para montar a rota sem buscar a tarefa (`app/_components/alert-center.tsx:136`). Se a chamada a `GET /api/tasks/{id}` também serve para conferir se a tarefa ainda abre, ela pode continuar com esse papel.

## O que pedimos agora

1. Ler os campos novos nas telas e nos services listados acima.
2. Parar de exigir os campos obsoletos nos validadores. Hoje eles rejeitam o item inteiro quando o tipo muda (por exemplo, `typeof value.created_by !== "string"`). Na Spec 054, esse padrão esvazia listas inteiras.
3. Acrescentar `laboratory` à lista de campos repassados pelo BFF de amostras.
4. Preparar a versão que lê os campos `*_by` como referência de pessoa, porque essa é a forma final (detalhes abaixo).

## O que muda na Spec 054 (deploy combinado)

| Hoje (Spec 053) | Depois da Spec 054 |
|---|---|
| `user_id`, `process_id`, `laboratory_id`, `laboratory_name`, `profile_id`, `actor_user_id` obsoletos | Saem |
| `created_by`, `updated_by`, `deleted_by` nos itens das listagens de catálogo | Saem da listagem |
| `created_by` (UUID) e `created_by_user` (referência) no detalhe, nos convites, nas designações e nas atribuições de perfil, e o mesmo para `updated_by`, `deleted_by`, `assigned_by`, `accepted_by`, `revoked_by` | `created_by` passa a ser a referência `{id, username, full_name}`, e `created_by_user` sai. O mesmo vale para os demais `*_by` |

O nome final da auditoria é `*_by` como referência, o mesmo padrão de `decided_by` e `waived_by`, que já existem. Os campos `*_by_user` existem só durante a transição. Quem migrar direto para `*_by_user` precisa voltar para `*_by` na versão do deploy combinado.

Como a troca de tipo de `*_by` quebra a leitura atual, as duas versões sobem juntas. Antes da data, combinamos:

- a data e a janela do deploy;
- a branch do frontend que lê `*_by` como referência;
- quem confirma, depois do deploy, que as telas de catálogo, participantes, convites, linha do tempo e amostras abrem sem erro.

## Como saber que o frontend está pronto

Os nomes `process_id`, `user_id` e `laboratory_name` continuam válidos em outros lugares (escopos de `GET /auth/me`, filtro de `GET /tasks`, `params` dos alertas, payloads de requisição). Por isso, a conferência é por arquivo:

| Arquivo | Pronto quando |
|---|---|
| `services/Tarefa.ts`, `types/Tarefa.ts` | O detalhe da tarefa lê `process` e `phase`; o validador não exige `process_id` |
| `types/Triagem.ts` e a tela da triagem | O evento lê `user`; nada lê `TriageTimelineEvent.user_id` |
| `services/Institucional.ts`, `types/Institucional.ts`, `types/Rbac.ts` | O detalhe lê `*_by`; o item de lista não exige `created_by`, `updated_by`, `deleted_by` |
| `services/ParticipacaoProcesso.ts`, `types/ParticipacaoProcesso.ts` | Designação e convite leem `*_by` como referência; os validadores não exigem `*_by` como string |
| `app/(paginas)/processos/composition-workspace.tsx` | A comparação usa `invite.accepted_by.id` |
| `types/Observabilidade.ts` | A trilha lê `actor` |
| `app/(paginas)/api/processes/[processId]/samples/route.ts` | O BFF repassa `laboratory`, e não `laboratory_id` e `laboratory_name` |

Esta busca, na raiz do `pivma-front`, deve voltar vazia na versão do deploy combinado:

```bash
grep -rnE --include='*.ts' --include='*.tsx' --exclude-dir=node_modules --exclude-dir=.next '_by_user|actor_user_id|"laboratory_id", "laboratory_name"' app components services types
```

## Referências

- Spec 053: `pivma-back/specs/053-response-refs/` (spec, contrato em `contracts/response-refs.md`)
- Manual: `manual/referencia/listagens-e-referencias.md`, seções "Formato das respostas" e "Campos obsoletos"
- OpenAPI: `/docs`, onde os campos obsoletos aparecem riscados, com o substituto na descrição
