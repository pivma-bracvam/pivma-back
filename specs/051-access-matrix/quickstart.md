# Quickstart: Matriz de acesso central

Guia para validar a feature. O formato da matriz está em [contracts/access-matrix.md](contracts/access-matrix.md) e os valores em [data-model.md](data-model.md).

## Pré-requisitos

- Docker em execução (os testes sobem o PostgreSQL por Testcontainers).
- Dependências instaladas: `poetry install --with docs`.

## Ordem de validação

1. **Caracterização antes da troca.** Na `develop` sem a feature, o teste de caracterização passa:

   ```bash
   poetry run pytest tests/api/routers/test_access_matrix_characterization.py
   ```

   O teste grava a referência em `tests/api/routers/data/access_matrix_characterization.json` na primeira execução. O mesmo arquivo de teste e a mesma referência, sem edição, passam de novo depois da troca. Esse é o critério SC-004.

2. **Matriz válida.** A aplicação carrega a matriz e os templates sem erro:

   ```bash
   poetry run pytest tests/unit/test_access_matrix.py tests/integration/bootstrap
   ```

3. **Células e equivalência.**

   ```bash
   poetry run pytest tests/api/routers/test_access_matrix_cells.py tests/integration/database/test_access_matrix_sql.py
   ```

   Esperado: um caso por cargo, atividade e nível, e a forma em Python igual à forma em SQL em cada caso.

4. **Jornadas.**

   ```bash
   poetry run pytest tests/integration/journeys -k access_matrix
   ```

5. **Suíte inteira e manual.**

   ```bash
   poetry run pytest
   poetry run poe docs-build
   ```

## Cenários

O processo de teste é um processo do template 1 na Fase 3, com dois laboratórios e todos os cargos designados. A base é `structure_process` em `tests/factories/structure_approval_factory.py`; o teste conclui a homologação para abrir o recebimento em A e B e designa direto no banco o Gerente do Estudo, o Revisor e o Observador Regulatório, que não têm atividade de atribuição.

| História | Cenário | Esperado |
|---|---|---|
| US1 | Com a matriz trocada para dar `view` do Plano Estatístico ao Patrocinador, o Patrocinador consulta `/tasks` e a linha do tempo do processo já criado | A tarefa e os eventos aparecem |
| US1 | A matriz volta ao original | A tarefa e os eventos somem |
| US1 | Com `edit` de uma atividade dado ao Grupo Gestor, a atividade abre | O Grupo Gestor pode agir e recebe o alert `task_opened` |
| US1 | Com `edit` de `assign_statistician` retirado do Grupo Gestor | Ele recebe `403` ao designar o Estatístico e continua vendo todos os participantes, porque edita outras atribuições |
| US2 | Cada cargo chama `/progress`, `/tasks`, a linha do tempo e `/participants` | Respostas iguais às de antes da troca |
| US2 | Jornada: o Patrocinador, o laboratório A, o avaliador ad hoc e o proponente entram um depois do outro | Cada um vê o que via antes da troca |
| US3 | Template com atividade fora da matriz | A carga falha e nomeia a atividade |
| US3 | Versão salva com atividade fora da matriz | O `bootstrap_system` falha e nomeia template, versão e atividade |
| US3 | Cargo só com `track` abre a atividade | `404` |
| US3 | Colaborador sem nenhuma concessão no Plano Estatístico | A atividade some do andamento, do `/tasks` e da linha do tempo; a rota responde `404` |
| US3 | Cargo com `view` e sem `edit` age | `403` |
| US4 | `poe docs-build` | A página `referencia/matriz-de-acesso.md` mostra a tabela da matriz |

## Conferência no deploy de dev

Depois do deploy, com o banco recriado:

1. Entrar como Patrocinador num processo na Fase 3: o acompanhamento mostra as execuções dos laboratórios, e a lista de tarefas fica vazia.
2. Entrar como laboratório participante: a lista de tarefas mostra só o recebimento do próprio laboratório.
3. Entrar como avaliador ad hoc: o acompanhamento e a linha do tempo não mostram o proponente.

## Resultado da validação

Execução de 2026-12-02, na branch `feat/051-access-matrix`, antes do commit:

| Comando | Resultado |
|---|---|
| `uv run poe test`, depois da Phase 9 (Revisão externa) | 2644 passaram, 1 pulado, em 13 min 47 s |
| `poe lint` | Sem erros |
| `poe docs-build` (`mkdocs build --strict`) | Gerado sem aviso; a página `referencia/matriz-de-acesso.md` sai da matriz |

A caracterização (`test_access_matrix_characterization.py`) gravou a referência no código anterior à troca e passou sem edição depois dela.

O projeto não tem typecheck configurado. O mypy (`--follow-imports=silent`) sobre os arquivos alterados acusa os mesmos erros da `develop` menos dois, e nenhum novo; `src/pivma/core/access_matrix.py` passa em `--strict`.
