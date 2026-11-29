# Quickstart: Governança da Fase 2 com o Grupo Gestor

## Pré-requisitos

Banco de testes do projeto (`poe test` sobe o que precisa). Os templates são carregados pelo bootstrap a cada início da API e pelos fixtures dos testes.

## Validação

1. Jornada da US1 e da US2: `poetry run pytest tests/integration/journeys/etapa_2_planejamento_preparacao/test_group_manager_governance_journey.py`. Percorre triagem aprovada → oito designações abertas → BraCVAM designa o Grupo Gestor → Grupo Gestor designa os seis cargos e aprova a homologação → recebimento abre.
2. Testes focados de autorização: `poetry run pytest tests/api/routers/test_group_manager_governance.py`.
3. Amostras com o BraCVAM (US3): `poetry run pytest tests/api/routers/test_samples_access.py`.
4. Templates: `poetry run pytest tests/integration/bootstrap/test_template_phase_2.py`.
5. Suíte completa e lint: `poe test` e `poe lint`.
6. Manual: `poe docs-build`.

## Resultado esperado

Tudo verde. Os testes de processo na versão anterior provam que o Grupo Gestor continua sem designar e o BraCVAM continua sem ver as amostras nesses processos.
