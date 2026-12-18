# Contrato: arquitetura do código (Spec 059)

Este arquivo define o que o CI verifica. O `poe lint` roda `ruff check` e `lint-imports`.

## Camadas

```
api  →  core  →  infra
```

- `api` pode importar `core` e `infra.settings`.
- `core` pode importar `infra`.
- `infra` não importa `core` nem `api`.

## Contratos do `import-linter`

Configuração em `pyproject.toml`:

```toml
[tool.importlinter]
root_package = "pivma"
include_external_packages = true

[[tool.importlinter.contracts]]
name = "Camadas api -> core -> infra"
type = "layers"
layers = ["(pivma.api)", "pivma.core", "(pivma.infra)"]

[[tool.importlinter.contracts]]
name = "O workflow não conhece os serviços"
type = "layers"
layers = ["(pivma.core.services)", "(pivma.core.workflow)"]

[[tool.importlinter.contracts]]
name = "O core não conhece HTTP"
type = "forbidden"
source_modules = ["pivma.core"]
forbidden_modules = ["fastapi", "starlette"]
```

Decisões da Etapa 0, depois de testar a ferramenta:

- **Parênteses**: marcavam a camada como opcional. Sem eles, o `import-linter` parava com erro enquanto `api`, `infra`, `core/workflow` e `core/services` não existiam. A Etapa 7 tirou os parênteses.
- **Workflow e serviços**: o contrato é do tipo `layers`, e não `forbidden`, porque só `layers` aceita módulo que ainda não existe. A regra é a mesma.
- **`UploadFile`**: a ferramenta enxerga o pacote externo inteiro (`fastapi`), não o nome importado. Uma exceção para `fastapi.UploadFile` liberaria também `HTTPException`. Vale a alternativa prevista: a Etapa 5 troca o tipo por um `Protocol` mínimo em `core` (nome, tipo de conteúdo, `read`).
- **`__init__.py`**: a ferramenta ignora, sem avisar, o diretório que não tem esse arquivo. Todo pacote novo em `api/`, `core/` e `infra/` precisa dele. A Etapa 0 criou o de `core/`; `routers/` também não tem, e ganha o seu ao ir para `api/routers/`.

## Regras do `ruff`

- `PLC2701` (import de nome privado) sem nenhum `noqa` em `src/`. A regra ignora imports dentro do mesmo pacote de topo e não pega `from pivma.x import _nome`; quem confere isso é `tests/unit/test_project_structure.py` (research R10).
- Nenhuma regra nova além dessa.

## Verificações por busca

O CI não cobre estas regras com ferramenta; quem conclui a etapa roda as buscas e cola o resultado na mensagem do commit:

| Regra | Busca que deve voltar vazia |
|---|---|
| Status só pelo workflow | `git grep -nE "\.status *= *" -- 'src/pivma/core/services' 'src/pivma/api'` filtrado para fase, atividade, execução e tarefa |
| Commit na borda | `git grep -n "session.commit()" -- 'src/pivma/core'`, exceto os workers listados no plano e os comandos de `core/bootstrap/`, que rodam fora da API e fazem o próprio commit |
| Router não captura erro de domínio | `git grep -nP "except .*\b(DomainError|NotFoundError|AuthorizationError|ConflictError|ValidationError|UnavailableError|AttachmentError|Sample\w*Error)\b" -- 'src/pivma/api/routers'` vazio. `IntegrityError` e os erros de `infra/pubchem` não são de domínio e continuam no router |
