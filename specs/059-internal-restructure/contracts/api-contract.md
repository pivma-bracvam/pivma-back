# Contrato: API pública inalterada (Spec 059)

A reestruturação não muda nenhuma rota, corpo, status HTTP, código de erro ou nome de schema.

## Snapshot do OpenAPI

- A etapa 0 grava `tests/api/routers/data/openapi-snapshot.json` a partir de `app.openapi()` em `develop`, com as chaves ordenadas.
- O teste `tests/api/routers/test_openapi_snapshot.py` compara o OpenAPI gerado com o snapshot e mostra a diferença quando falha.
- Nenhuma etapa regrava o snapshot, salvo a correção de um erro decidida nas Clarifications da spec. Nesse caso, o commit regrava o snapshot, cita a decisão e mostra a diferença na mensagem.

## O que conta como mudança de contrato

- Rota nova, removida ou com método ou caminho diferente.
- Campo de requisição ou resposta novo, removido, renomeado ou com tipo diferente.
- Nome de schema diferente em `components.schemas`. Os nomes vêm das classes Pydantic; por isso as classes mudam de arquivo e não de nome.
- Código de erro (`detail.code`) ou status HTTP diferente para a mesma situação.
- Evento de auditoria (`event_type`) diferente na linha do tempo.

## O que não conta

- Ordem de rotas ou de chaves no JSON do OpenAPI (o snapshot é gravado com chaves ordenadas).
- Mensagens de log.
