# Comandos

## Tarefas (`poe`)

Definidas em `[tool.poe.tasks]` do `pyproject.toml`. Rode com
`poetry run poe <tarefa>` ou `uv run poe <tarefa>`.

| Tarefa | Faz |
|---|---|
| `serve` | `fastapi dev src/pivma/app.py` (recarrega ao salvar) |
| `lint` | `ruff check` e `lint-imports`, que confere as camadas do código. Falha com qualquer violação |
| `format` | `ruff check`, `ruff check --fix`, `ruff format` |
| `test` | `pytest -s -x -vv`. Argumentos extras vão para o pytest |
| `test-cov` | `pytest --cov=src/pivma -s -x -vv` e relatório HTML de cobertura em `htmlcov/`. Argumentos extras vão para o pytest |
| `docs-serve` | Este site em `http://localhost:8008` |
| `docs-build` | Gera o site em `site/` (modo estrito) |

As tarefas `docs-*` exigem o grupo `docs`: `poetry install --with docs` ou
`uv sync --group docs`.

## Scripts

| Comando | Faz |
|---|---|
| `alembic upgrade head` | Aplica as migrações |
| `alembic revision --autogenerate -m "<descrição>"` | Gera uma migração a partir dos modelos |
| `python -m pivma.core.bootstrap.system` | Provisiona perfis, permissões, templates, o administrador inicial e, com `demo_accounts.yaml`, as [contas de demonstração](../guias/administrar-usuarios-e-acessos.md#contas-de-demonstracao). Idempotente |
| `python -m pivma.core.bootstrap.templates` | Só os templates |
| `python -m pivma.core.bootstrap.rbac --user-id <UUID>` | Torna uma conta existente a administradora inicial |
| `python -m pivma.infra.notifications.worker` | Worker de envio de notificações |

Prefixe com `poetry run` ou `uv run`.

## Dependências

| Ação | Comando |
|---|---|
| Instalar | `poetry install` ou `uv sync` |
| Mudar uma dependência | Edite `pyproject.toml` e rode `poetry lock && uv lock` |

Os dois lockfiles são versionados, e o CI falha se um deles estiver
desatualizado.
