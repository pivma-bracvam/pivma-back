# Quickstart: verificar uma etapa da Spec 059

Rode tudo a partir da raiz do repositório, na worktree da etapa.

## Antes de começar uma etapa

1. Atualize a base e confira se entrou spec nova desde a etapa anterior:

   ```bash
   git fetch origin && git log --oneline origin/develop -10
   ```

2. Repita as buscas do diagnóstico ([research.md](research.md)) na área da etapa. Código novo de outra spec entra no mapeamento antes de mover.

## Ao terminar uma etapa

```bash
poe lint
```

```bash
poetry run pytest
```

Em série, a suíte leva horas. Para dividi-la em dez processos, cada um com o próprio banco (18 minutos em 12 núcleos):

```bash
git ls-files -co --exclude-standard 'tests/**/test_*.py' | xargs -P 10 -n 5 poetry run pytest -q --no-cov -p no:cacheprovider
```

O `xargs` sai com código diferente de zero se algum lote falhar. O `pytest-xdist` não funciona aqui: alguns testes geram UUIDs nos parâmetros, e cada processo coleta nomes diferentes.

```bash
poe docs-build
```

```bash
poetry run pytest tests/api/routers/test_openapi_snapshot.py -q
```

E as buscas de [contracts/architecture.md](contracts/architecture.md), com o resultado colado na mensagem do commit.

## Etapas que movem modelos ou criam migração (3 e 6)

```bash
poetry run alembic upgrade head
```

```bash
poetry run alembic revision --autogenerate -m "check"
```

A revisão gerada precisa sair vazia (só `pass` em `upgrade` e `downgrade`). Apague o arquivo depois de conferir.

## Etapa 6: banco de stage antes do deploy

A M2 cria `CHECK` nas colunas de status sem conferir os valores gravados, e os status passam a maiúsculas. Antes do deploy da PR única, recrie o banco de stage do zero (Clarifications de 2026-12-13).

## Jornadas que mais exercitam o motor

Rode estas antes e depois das etapas 6 e 7:

```bash
poetry run pytest tests/integration/journeys -q
```

```bash
poetry run pytest tests/api/routers/test_direct_review.py tests/api/routers -k "concurrency" -q
```
