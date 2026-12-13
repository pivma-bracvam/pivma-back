# Tasks: Reestruturação interna em camadas e workflow com transições explícitas

**Input**: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/](contracts/)

**Tests**: a suíte atual é a verificação principal; ela não muda de asserção. Os testes novos cobrem o contrato (snapshot), a estrutura, o workflow e as migrações.

**Organização**: uma fase por etapa do plano, e cada etapa entra na `develop` local, sem push; a PR é única, no fim. Dentro de cada fase, os testes vêm antes da implementação. Marque cada tarefa ao concluir: este arquivo também diz o que já foi migrado (ver `AGENTS.md`, "Estrutura do código").

## Formato: `[ID] [P?] [Story] Descrição`

- **[P]**: pode rodar em paralelo (arquivos diferentes, sem dependência)
- **[Story]**: US1 a US5 da spec

## Regras para toda etapa

- Antes de começar: `git fetch` e repetir as buscas de [research.md](research.md) na área da etapa ([quickstart.md](quickstart.md)).
- Nenhum módulo de reexportação; cada etapa atualiza todos os imports, testes incluídos (research R9).
- Ao terminar: `poe lint`, `poetry run pytest`, `poe docs-build` e o snapshot do OpenAPI verdes; buscas de [contracts/architecture.md](contracts/architecture.md) coladas na mensagem do commit.
- `AGENTS.md`, `README.md` e `manual/` atualizados quando a etapa move um caminho que eles citam (FR-016).

---

## Fase 1: Etapa 0, rede de segurança (US1, US5)

**Objetivo**: travar o contrato com o frontend e medir as violações de arquitetura antes de mover qualquer coisa.

### Testes

- [X] T001 [US1] Jornada de linha de base: rodar `tests/integration/journeys` e `tests/api` em `develop` e registrar na mensagem do commit a contagem de testes e o tempo. É a jornada de US1: o frontend percorre o fluxo inteiro, das Etapas 1 a 4, e vê as mesmas respostas.
- [X] T002 [US1] Escrever `tests/api/routers/test_openapi_snapshot.py`: gera `app.openapi()`, ordena as chaves e compara com `tests/api/routers/data/openapi-snapshot.json`; na falha, mostra a diferença ([api-contract.md](contracts/api-contract.md)).
- [X] T003 [US1] Gravar `tests/api/routers/data/openapi-snapshot.json` a partir de `develop` e confirmar que T002 passa.

### Implementação

- [X] T004 [US5] Adicionar `import-linter` às dependências de desenvolvimento com `poetry add --group dev import-linter` e atualizar `poetry.lock` e `uv.lock`.
- [X] T005 [US5] Configurar os contratos de [architecture.md](contracts/architecture.md) em `pyproject.toml` e a tarefa `poe lint-imports` em modo relatório (não falha o `poe lint` ainda). Registrar a saída inicial na mensagem do commit.
- [X] T005a [US5] Rodar `poe lint` em `.github/workflows/deploy-dev.yaml`, no job `tests`, antes do deploy (FR-014). Hoje o workflow roda só o Pytest.

**Checkpoint**: snapshot gravado; violações de arquitetura medidas.

---

## Fase 2: Etapa 1, `infra/` (US2)

**Objetivo**: tudo que fala com banco e serviços externos em `src/pivma/infra/`.

### Testes

- [X] T006 [P] [US2] Escrever `tests/unit/test_project_structure.py` com o teste de que `src/pivma/infra/` não importa `pivma.core` nem `pivma.api` (análise dos imports com `ast`) e de que todo pacote de `api/`, `core/` e `infra/` tem `__init__.py`, sem o qual o `import-linter` ignora o diretório. O teste das outras camadas entra nas fases seguintes.

### Implementação

- [X] T007 [US2] Mover `core/settings.py` e `core/logging.py` para `infra/` e atualizar os imports em `src/`, `tests/` e `migrations/env.py`.
- [X] T008 [US2] Mover `core/database/__init__.py` para `infra/db/session.py` e `core/database/models.py` para `infra/db/models/__init__.py` (a divisão por grupo é da Etapa 3) e atualizar os imports.
- [X] T009 [P] [US2] Mover `notifications/` para `infra/notifications/` (`service.py` → `outbox.py`) e atualizar os imports.
- [X] T010 [P] [US2] Mover `ai/` para `infra/ai/` (`evaluation_pipeline.py` → `pipeline.py`) e atualizar os imports.
- [X] T011 [P] [US2] Mover `core/pubchem.py` para `infra/pubchem.py`.
- [X] T012 [US2] Separar de `core/attachment_service.py` a gravação em disco para `infra/storage.py`; as regras ficam onde estão até a Etapa 5.
- [X] T013 [US2] Atualizar os caminhos citados em `AGENTS.md`, `README.md` e `manual/` (variáveis de ambiente, logging, notificações).

**Checkpoint**: T006 verde; suíte e snapshot iguais.

---

## Fase 3: Etapa 2, `api/` e `app.py` (US2)

### Testes

- [X] T014 [US2] Estender `tests/unit/test_project_structure.py`: o primeiro nível de `src/pivma/` só tem `__init__.py`, `app.py`, `api/`, `core/`, `infra/` e os pacotes ainda não migrados listados no próprio teste (a lista diminui a cada etapa e fica vazia na Fase 8).

### Implementação

- [X] T015 [US2] Mover o conteúdo de `src/pivma/__init__.py` para `src/pivma/app.py`; atualizar `poe serve`, `Dockerfile`, `entrypoint.sh`, `compose.yaml` e qualquer `pivma:app` em `tests/`.
- [X] T016 [US2] Mover `dependencies.py` para `api/deps.py`, levando `PageQuery` e `PerPageQuery` de `core/listing.py`.
- [X] T017 [US2] Mover `errors.py` e a parte HTTP de `core/errors.py` para `api/errors.py`.
- [X] T018 [US2] Mover os routers para `api/routers/<grupo>/` conforme o [plano](plan.md#routers); separar de `processes.py` as rotas `/processes/templates*` (`catalog/process_templates.py`) e `/processes/{id}/submission-versions*` (`submission/submission_versions.py`).
- [X] T019 [US2] Registrar os routers em `app.py` com `catalog/process_templates.py` antes de `processes/processes.py` e conferir no snapshot que a ordem de rotas não mudou o OpenAPI.
- [X] T020 [US2] Trocar o import cruzado `routers.samples._DOMAIN_ERRORS` / `_http_error` por funções públicas em `api/errors.py` (a remoção dos `except` é da Etapa 4).
- [X] T021 [US2] Atualizar `AGENTS.md`, `README.md` e `manual/referencia/comandos.md` com `app.py`.

**Checkpoint**: T014 verde; suíte e snapshot iguais.

---

## Fase 4: Etapa 3, schemas e modelos divididos (US2)

### Testes

- [X] T022 [US2] Teste de metadata em `tests/integration/database/test_models_metadata.py`: `alembic upgrade head` seguido de comparação da metadata com o banco não encontra diferença (equivalente ao `--autogenerate` vazio). **Atenção**: em `aa034d2`, antes desta spec, a comparação já aponta 117 chaves estrangeiras de auditoria (`created_by`, `updated_by`, `deleted_by`) ausentes no banco e 13 tipos de coluna diferentes. A correção está na issue #112. Até lá, o teste compara com essa linha de base, e a divisão dos modelos não pode acrescentar diferença.

### Implementação

- [X] T023 [US2] Dividir `infra/db/models/__init__.py` em `base.py` e nos arquivos de [data-model.md](data-model.md#divisão-dos-modelos); o `__init__` importa todos; atualizar os imports.
- [X] T024 [US2] Dividir `schemas.py` em `core/schemas/common.py` e um arquivo por grupo, sem renomear nenhuma classe; atualizar os imports.
- [X] T025 [US2] Conferir que nenhum arquivo novo de schema ou modelo passa de 1.500 linhas (SC-005) e registrar o maior na mensagem do commit.

**Checkpoint**: T022 verde; snapshot igual (os nomes de schema não mudaram).

---

## Fase 5: Etapa 4, erros e commit na borda (US4)

### Testes

- [X] T026 [US4] Jornada de US4 em `tests/integration/journeys/etapa_1_submissao_triagem/test_errors_and_commit_journey.py`: o proponente tenta enviar uma proposta incompleta (recebe `422` `validation_error`, com o campo na mensagem), salva um rascunho com campo desconhecido (`422` `invalid_form_values` com `fields`), corrige e envia (`200`), e quem não participa tenta ler o processo (`404`). Cada passo confere o corpo `{"detail": {"code", "message"}}` atual.
- [X] T027 [P] [US4] Teste focado em `tests/api/routers/test_unit_of_work.py`: uma rota de escrita cujo serviço levanta erro depois de um `flush` não deixa nada gravado.
- [X] T028 [P] [US4] Confirmar que `tests/api/routers/test_error_contract.py` e `test_error_openapi.py` passam sem mudança.

### Implementação

- [X] T029 [US4] Criar `DomainError` e as subclasses em `core/errors.py` (research R8), mapeando as exceções atuais (`ProcessEngineError`, `AttachmentError` e as dos serviços) sem mudar `code` nem status.
- [X] T030 [US4] Registrar em `api/errors.py` um único `exception_handler` para `DomainError` e remover os blocos `except` de erro de domínio dos routers, grupo por grupo.
- [X] T031 [US4] Tirar `session.commit()` dos serviços e pôr no fim de cada rota de escrita; manter nos workers do [plano](plan.md#workers); trocar por `flush()` onde o serviço precisa de valor gerado pelo banco.

**Checkpoint**: busca de commit e de `except` vazias; suíte e snapshot iguais.

---

## Fase 6: Etapa 5, `core/access`, `core/services/<grupo>`, `core/bootstrap` (US2)

### Testes

- [X] T032 [US2] Estender `tests/unit/test_project_structure.py`: cada grupo existe em `api/routers/`, `core/services/` e `core/schemas/`, e só os routers listados em `ROUTERS_WITH_QUERIES` têm `select(` ou `session.execute` (Clarifications de 2026-12-13).

### Implementação

- [X] T033 [US2] Mover `core/access_matrix.py`, `core/authorization.py`, `core/security.py` e `access_matrix.yaml` para `core/access/`.
- [X] T034 [US2] Mover os serviços para `core/services/<grupo>/` conforme o [plano](plan.md#núcleo), sem o sufixo `_service`.
- [X] T035 [US2] Levar as consultas de `api/routers/accounts/{users,rbac,auth}.py`, `catalog/institutional.py` e `processes/tasks.py` para os serviços do grupo.
- [X] T036 [US2] Mover os `bootstrap_*.py`, `templates_data/` e `demo_accounts.yaml` para `core/bootstrap/`; atualizar `entrypoint.sh`, `poe` e os avisos de remoção das issues #100 e #101 com os caminhos novos. Os textos das issues mudam quando a PR final subir, para não apontar caminhos que ainda não existem no GitHub.
- [X] T036a [US5] Trocar `fastapi.UploadFile` por um `Protocol` mínimo em `core/` nos sete módulos que o importam ([architecture.md](contracts/architecture.md), Decisões da Etapa 0). O contrato "O core não conhece HTTP" passa a valer.
- [X] T037 [US2] Atualizar `AGENTS.md`, `README.md`, `manual/referencia/templates-yaml.md` e `src/pivma/core/bootstrap/data/templates/README.md`.

**Checkpoint**: T032 verde; só `process_engine.py` continua fora da estrutura.

---

## Fase 7: Etapa 6, workflow com transições (US3)

**Objetivo**: estados, API pública e handlers no workflow; tipos próprios; `CHECK` no banco.

### Testes (antes da implementação)

- [x] T038 [US3] Jornada de US3 em `tests/integration/journeys/etapa_1_submissao_triagem/test_workflow_transitions_journey.py`: o proponente envia, a IA devolve, o proponente contesta (revisão direta), a triagem pede ajustes, o proponente reenvia e a triagem aprova. Em cada passo, o andamento (`GET /processes/{id}/progress`) e as tarefas mostram o mesmo que hoje.
- [x] T039 [US3] (Feita com o gravador sobre a suíte; sem arquivo próprio, Clarifications de 2026-12-13.) Caracterização em `tests/integration/core/test_status_writes_characterization.py`: para cada escrita de status listada em [data-model.md](data-model.md), um cenário pela API grava a transição de origem e destino observada em `develop`. As transições observadas viram a tabela de `states.py`.
- [x] T039a [P] [US3] Caracterização em `tests/api/routers/test_process_closure_progress.py`: depois da rejeição na triagem, `GET /processes/{id}/progress` devolve os status de fases e atividades de hoje ([data-model.md](data-model.md#api-pública-do-workflow)).
- [x] T039b [P] [US3] No mesmo arquivo: o mesmo para a desistência do proponente.
- [x] T039c [P] [US3] No mesmo arquivo: o mesmo para a deliberação final, incluindo a atividade `BLOCKED` que não abriu.
- [x] T040 [P] [US3] Testes unitários em `tests/unit/core/workflow/test_states.py`: cada transição da tabela é aceita; uma transição fora dela (ex.: atividade `COMPLETED` → `CANCELLED`) levanta erro de domínio e não muda nada.
- [x] T041 [P] [US3] Teste em `tests/unit/core/workflow/test_handler_registry.py`: um template com `activity_type` sem handler faz a inicialização falhar com a mensagem que nomeia template, atividade e tipo.
- [x] T042 [P] [US3] Teste de migração em `tests/integration/migrations/test_activity_type_migration.py`: um processo criado antes da M1 fica com `submission` e `triage` e continua o fluxo de onde estava; o `downgrade` volta para `form`.
- [X] T043 [P] [US3] Teste de migração em `tests/integration/migrations/test_status_check_migration.py`: depois da M2, gravar um status inválido direto no banco é recusado; o `downgrade` remove os `CHECK`.
- [x] T044 [P] [US3] Confirmar que os testes de concorrência (`tests/api/routers/*concurrency*`) passam sem mudança: a liberação do dependente trava a linha antes de conferir as dependências (Spec 042 R12).

### Implementação

- [x] T045 [US3] Criar `core/workflow/states.py` com os enums e as tabelas de [data-model.md](data-model.md), ajustadas pela caracterização de T039.
- [x] T046 [US3] Criar `core/workflow/handlers.py` (`ActivityHandler`, `opened_by_event`) e `core/workflow/definition.py` (leitura e validação dos templates, prazo, cargo, `validate_execution_scopes`, conferência dos handlers).
- [x] T047 [US3] Criar `core/workflow/dependencies.py` e `core/workflow/engine.py` com a API pública de [data-model.md](data-model.md#api-pública-do-workflow), movendo o código de `process_engine.py` e preservando travas e eventos de auditoria.
- [x] T048 [US3] Criar `core/workflow/laboratory.py` com as execuções por laboratório de `process_engine.py`; os casos de uso com permissão vão para `core/services/execution/laboratory_runs.py`.
- [x] T049 [US3] Montar `ACTIVITY_HANDLERS` em `core/services/__init__.py` com os 14 tipos de [data-model.md](data-model.md#handler) e entregá-lo ao workflow no `lifespan` de `app.py`.
- [x] T050 [US3] Migração M1 (`activity_type` da submissão e da triagem) e os cinco YAMLs com os tipos novos e versão nova.
- [X] T051 [US3] Levantar no código os valores de status das colunas da M2 e padronizá-los em maiúsculas; registrar a lista e os campos da API afetados na mensagem do commit; migração M2 só com os `CHECK` (sem conferência no preview, Clarifications de 2026-12-13); `CheckConstraint` correspondentes nos modelos.
- [X] T059a [US2] Levar as consultas de `api/routers/processes/{processes,forms}.py`, `catalog/{process_templates,collection_templates}.py`, `execution/laboratory_runs.py` e `governance/participants.py` para os serviços do grupo e esvaziar `ROUTERS_WITH_QUERIES` em `tests/unit/test_project_structure.py` (Clarifications de 2026-12-13).

**Checkpoint**: T038 a T044 verdes; suíte e snapshot iguais.

---

## Fase 8: Etapa 7, casos tortos e fim do `process_engine.py` (US3, US5)

### Testes

- [X] T052 [US3] Confirmar que `tests/api/routers/test_direct_review.py` e as jornadas `test_return_review_via_ai.py`, `test_return_review_via_triage.py` e `test_structure_approval_journey.py` passam sem mudança depois de cada migração abaixo.
- [X] T053 [US5] Verificar localmente, sem commit, que `poe lint` falha com uma violação de cada contrato (import de `core` em `infra`, de `core.services` em `core.workflow`, nome privado de outro módulo) e registrar a saída na mensagem do commit.

### Implementação

- [X] T054 [US3] Revisão direta pela API do workflow: `cancel_run` + `advance_from` (research R4), sem escrever status em `core/services/submission/pre_evaluation.py`.
- [X] T055 [US3] Triagem `NEEDS_REVISION` e fim da revisão do retorno com `complete_run(advance=False)` + `block_activity` (research R5).
- [X] T056 [US3] Reprovação da homologação com `block_activity` e `reopen_activity` em `core/services/governance/structure_approval.py`.
- [X] T057 [US3] Encerramento pela deliberação com `close_process` em `core/services/conclusion/deliberation.py`; rejeição na triagem e desistência no retorno também por `close_process`, cada um com o seu `outcome`. T039a a T039c passam sem mudança.
- [X] T058 [US3] Abertura da resolução de recebimento com `open_activity` em `core/services/samples/receipt.py`.
- [X] T059 [US3] Distribuir o restante de `process_engine.py` conforme o [plano](plan.md#desmonte-de-coreprocess_enginepy) e apagar o arquivo.
- [X] T060 [US5] Remover os `noqa: PLC2701` restantes trocando cada import privado por uma função pública; ligar `PLC2701` sem exceção e o `import-linter` em modo bloqueante no `poe lint`, sem os parênteses das camadas opcionais; no workflow do CI, instalar o projeto (tirar `--no-root`) para o `import-linter` achar o pacote `pivma`.
- [X] T061 [US2] Esvaziar a lista de pacotes não migrados em `tests/unit/test_project_structure.py` e adicionar o limite de 1.500 linhas por arquivo (SC-005).
- [X] T062 [US3] Atualizar `manual/explicacao/modelo-de-processo.md` e `manual/referencia/estados.md` com a tabela de transições e a regra de handler por `activity_type`.
- [X] T063 Atualizar `AGENTS.md` ("Estrutura do código"): tirar o aviso de migração em andamento.

**Checkpoint**: SC-001 a SC-007 conferidos e registrados na descrição da PR única.

---

## Dependências e ordem

- As fases rodam em ordem: cada etapa parte da anterior já na `develop` local.
- Fase 7 depende das Fases 5 e 6 (erros de domínio e serviços nos grupos).
- Fase 8 depende da Fase 7.
- Dentro de uma fase, as tarefas marcadas [P] tocam arquivos diferentes.

## Estratégia

- **Primeiro valor**: Fases 1 a 4 entregam a estrutura legível sem tocar no motor.
- **Maior risco**: Fases 7 e 8. A caracterização (T039) vem antes de qualquer mudança no motor, e cada caso torto (T054 a T058) entra num commit próprio, com a suíte verde entre um e outro.
- **Spec de feature no meio**: se outra spec entrar em `develop` durante a migração, a etapa seguinte repete as buscas de [research.md](research.md) e leva o código novo para a estrutura antes de seguir.
