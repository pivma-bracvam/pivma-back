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

[[tool.importlinter.contracts]]
name = "Camadas api -> core -> infra"
type = "layers"
layers = ["pivma.api", "pivma.core", "pivma.infra"]

[[tool.importlinter.contracts]]
name = "O workflow não conhece os serviços"
type = "forbidden"
source_modules = ["pivma.core.workflow"]
forbidden_modules = ["pivma.core.services"]

[[tool.importlinter.contracts]]
name = "O core não conhece HTTP"
type = "forbidden"
source_modules = ["pivma.core"]
forbidden_modules = ["fastapi", "starlette"]
ignore_imports = [
    # tipo do arquivo enviado; não traz comportamento HTTP
    "pivma.core.** -> fastapi.UploadFile",
]
```

Se o `import-linter` não aceitar a exceção do `UploadFile` nesse formato, a etapa troca o tipo por um `Protocol` mínimo em `core` (nome, tipo de conteúdo, `read`) e registra a troca na mensagem do commit.

## Regras do `ruff`

- `PLC2701` (import de nome privado) sem nenhum `noqa` em `src/`.
- Nenhuma regra nova além dessa.

## Verificações por busca

O CI não cobre estas regras com ferramenta; quem conclui a etapa roda as buscas e cola o resultado na mensagem do commit:

| Regra | Busca que deve voltar vazia |
|---|---|
| Status só pelo workflow | `git grep -nE "\.status *= *" -- 'src/pivma/core/services' 'src/pivma/api'` filtrado para fase, atividade, execução e tarefa |
| Commit na borda | `git grep -n "session.commit()" -- 'src/pivma/core'`, exceto os workers listados no plano |
| Router não captura erro de domínio | `git grep -nE "except .*(Error|DOMAIN)" -- 'src/pivma/api/routers'` |
