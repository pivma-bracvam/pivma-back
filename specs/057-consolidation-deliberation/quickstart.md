# Quickstart: validar a consolidação e a deliberação (Spec 057)

Rotas e erros em [contracts/conclusion-api.md](contracts/conclusion-api.md); tabelas e eventos em [data-model.md](data-model.md).

## Pré-requisitos

Docker ativo, porque a suíte sobe o PostgreSQL, e dependências instaladas com `poetry install`.

```bash
poetry run pytest tests/integration/journeys/etapa_4_avaliacao_conclusao
```

## Jornadas

| História | O que prova |
|---|---|
| US1 | O Grupo Gestor compara dois pareceres divergentes, salva o rascunho, que o BraCVAM não vê, e envia. O BraCVAM lê a síntese. |
| US2 | O Grupo Gestor pergunta a um laboratório. A pessoa recebe o alert, responde, e o Grupo Gestor lê. |
| US3 | O BraCVAM tenta deliberar sem PDF e é recusado. Com o PDF, o processo encerra, a listagem mostra o veredito, e o laboratório recebe o alert e baixa o relatório. |
| US4 | O BraCVAM publica; um visitante sem login vê o método e baixa o PDF. O BraCVAM despublica, e o método some. O Grupo Gestor não consegue publicar. |

## Riscos que os testes focados cobrem

| Risco | Casos |
|---|---|
| Acesso | cada cargo em cada rota; conflito vigente; destinatário cego, o próprio e de fora |
| Sigilo | rascunho; pedidos de outra pessoa; laboratório real fora do alcance do parecerista; substância; autor da decisão; nome do arquivo; dados na consulta pública |
| Estado | quórum, reabertura, espera pelas amostras, processo encerrado e arquivado |
| Avisos | quem recebe, quem não recebe e sem e-mail configurado |
| Concorrência | duas deliberações; deliberação com reabertura, exclusão, revogação e desativação de conta; rascunho com envio; dois primeiros rascunhos; duas respostas; resposta com envio; última destinação com envio; desativação do parecerista com a do Grupo Gestor |
| Migração | tabelas, restrições, modelos iguais e downgrade |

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

O `poe test` serve para ver a cobertura, mas devolve sucesso mesmo com teste falhando (`ignore_fail`). Esperado: lint, testes e documentação sem erro, e uma head só.
