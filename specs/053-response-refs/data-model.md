# Data Model: Referências nas respostas da API (fase 1)

Nenhuma tabela muda. Esta página descreve só os schemas de resposta. A lista completa de campos por rota está em [contracts/response-refs.md](contracts/response-refs.md).

## Referências reusadas (Spec 033)

| Referência | Campos | Origem |
|---|---|---|
| `UserRef` | `id`, `username`, `full_name` | `user_refs` |
| `ProfileRef` | `id`, `name`, `active` | perfil carregado na rota |
| `LaboratoryRef` | `id`, `name`, `active`, `institution` | `laboratory_refs` |
| `ProcessRef` | `id`, `code`, `title` | processo da tarefa |
| `PhaseRef` | `key`, `order` | etapa da atividade |

## Schemas de detalhe (novos)

Cada um herda o schema atual e acrescenta um `*_by_user: UserRef | None` por `*_by` do pai.

| Schema | Herda de | Acrescenta |
|---|---|---|
| `InstitutionDetail` | `InstitutionPublic` | `created_by_user`, `updated_by_user`, `deleted_by_user` |
| `LaboratoryDetail` | `LaboratoryPublic` | `created_by_user`, `updated_by_user`, `deleted_by_user` |
| `ProfileDetail` | `ProfilePublic` | `created_by_user`, `updated_by_user`, `deleted_by_user` |
| `AffiliationDetail` | `AffiliationPublic` | `created_by_user`, `updated_by_user`, `deleted_by_user` |

`CollectionTemplatePublic` já é o detalhe de `CollectionTemplateSummary` e ganha `created_by_user` e `updated_by_user` direto.

## Regras de valor

- `x_user` é `refs.get(x)` quando `x` não é nulo e é nulo quando `x` é nulo.
- Campo obsoleto e substituto saem do mesmo valor no builder: `user_id` e `user` vêm do mesmo `author_id`; `process_id` e `process.id` vêm do mesmo processo.
- O builder passa o campo obsoleto no construtor e não lê o atributo, porque a leitura emite `DeprecationWarning` ([R1](research.md#r1-marcar-campos-obsoletos)).

## Helpers (`pivma.core.references`)

- `audit_user_refs(refs, **ids) -> dict[str, UserRef | None]`: recebe o mapa já carregado por `user_refs` e devolve `{'<nome>_user': UserRef | None}` para cada id nomeado. `audit_user_refs(refs, created_by=x)` devolve `{'created_by_user': …}`. Usado em listas (convites) e em respostas montadas à mão (atribuição de perfil, template de coleta).
- `audit_detail(session, public, detail_cls, item)`: monta o schema de detalhe a partir do resumo, lendo do registro cada `<x>_by` que tem um `<x>_by_user` no detalhe, numa consulta só. Usado nos detalhes de instituição, laboratório, perfil e vínculo.

Em `pivma.schemas`, `obsolete(substituto)` e `obsolete_audit(nome)` criam o `Field(deprecated=True)` com a descrição padrão, e `CatalogAuditRefs` reúne os três `*_by_user` dos catálogos.
