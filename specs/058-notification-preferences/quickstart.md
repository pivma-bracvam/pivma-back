# Quickstart: validar as preferências de notificação (Spec 058)

Rotas em [contracts/notification-preferences-api.md](contracts/notification-preferences-api.md); tabela e categorias em [data-model.md](data-model.md).

## Pré-requisitos

Docker ativo, porque a suíte sobe o PostgreSQL, e `poetry install`.

## Jornadas

| História | O que prova |
|---|---|
| US1 | De duas pessoas do BraCVAM, uma desliga tarefas. Um proponente envia a proposta, e a triagem abre: só a outra recebe o aviso, e as duas veem a tarefa. Ela religa e recebe o aviso da tarefa seguinte. |
| US2 | Uma pessoa desliga as três categorias, e ainda recebe a designação, o pedido de esclarecimento e a deliberação final. |
| US3 | Uma conta nova vê quatro categorias ligadas, desliga bancada, sai, entra e encontra bancada desligada. Outra conta vê as suas intactas. |

## Riscos que os testes focados cobrem

| Risco | Casos |
|---|---|
| Regra | cada `kind` desligável com a categoria desligada; cada `kind` obrigatório com tudo desligado; categoria desligada não afeta as demais; os 14 tipos têm categoria |
| E-mail | devolução, problema no recebimento e decisão respeitam a escolha; designação, esclarecimento e deliberação saem sempre; senha e convite não mudam |
| Validação | campo desconhecido, `assignments`, valor não booleano; nada muda quando um pedido mistura válido e inválido |
| Acesso | sem sessão; sem origem confiável; a escolha de uma pessoa não afeta a outra |
| Histórico | cada mudança gera uma linha; valor repetido não gera |
| Estado | avisos antigos e contador ficam; todos os destinatários desligados e a operação conclui |
| Concorrência | dois `PATCH` da mesma pessoa; `PATCH` durante a geração de alerts |
| Migração | tabela, índice, `CHECK`, modelo igual e downgrade |

## Verificação final

```bash
poe lint
```

```bash
poetry run pytest
```

```bash
poe docs-build
```

```bash
poetry run alembic heads
```

Esperado: lint, testes e documentação sem erro, e uma head só. O `poe test` devolve sucesso mesmo com teste falhando, por isso a verificação usa `pytest`.
