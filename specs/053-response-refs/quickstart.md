# Quickstart: Referências nas respostas da API (fase 1)

## Pré-requisitos

Ambiente de desenvolvimento do backend com o banco de testes, como no `README.md`.

## Validação automática

```bash
poe test -- tests/api/routers/test_response_conventions_openapi.py
poe test -- tests/api/routers/test_catalog_references.py tests/api/routers/test_participant_references.py tests/api/routers/test_process_references.py
poe lint
poe test
poe docs-build
```

Resultado esperado: tudo verde, e os testes de contrato que já existiam passam sem mudança nas asserções sobre os campos antigos.

## Cenários

| Cenário | Como conferir | Esperado |
|---|---|---|
| Autor na linha do tempo (US1) | Como responsável pela triagem, `GET /processes/{id}/timeline` | `user.full_name` preenchido; `user_id == user.id` |
| Autor cego (US1) | Como avaliador cego, a mesma rota | `user` e `user_id` nulos nos eventos de autor oculto |
| Detalhe da tarefa (US2) | `GET /tasks/{id}` e o mesmo item em `GET /tasks` | `process` e `phase` iguais; `process_id == process.id` |
| Detalhe × listagem (US3) | `GET /institutional/laboratories/{id}` e `GET /institutional/laboratories` | `created_by_user` no detalhe; ausente nos itens da lista |
| Trilha (US3) | `GET /rbac/changes` | `actor.username` em cada item |
| Código cego (US4) | Como Grupo de Seleção, `GET /processes/{id}/samples` | `blind_codes[].laboratory` com `institution` |
| Regra (US5) | Acrescentar `foo_id: UUID` a um schema de resposta e rodar o teste de convenção | O teste falha citando `Schema.foo_id` |
| OpenAPI | `/docs` | Campos obsoletos riscados, com a descrição do substituto |

Contratos: [contracts/response-refs.md](contracts/response-refs.md).
