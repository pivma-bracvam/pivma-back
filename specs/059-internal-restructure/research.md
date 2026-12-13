# Research: Reestruturação interna (Spec 059)

Diagnóstico feito em 2026-12-12 sobre `develop` em `aa034d2` (Specs até 058). Os números vêm de buscas no código; cada etapa do [tasks.md](tasks.md) deve repetir a busca antes de começar, porque specs de feature podem entrar no meio.

## Diagnóstico

### O motor não é uma máquina de estados

O motor libera atividades por um grafo de pré-requisitos e trata o resto com handlers imperativos.

1. O YAML do template declara fases, atividades e `dependencies` (`required_activity_key`, `required_status`, `condition_type`).
2. `instantiate_process` cria tudo `BLOCKED`. Atividade sem dependência abre na hora; os tipos de `EVENT_OPENED_ACTIVITY_TYPES` esperam um evento; as demais viram linhas de `ActivityDependency`.
3. `_complete_activity_run` marca execução, atividade e tarefas `COMPLETED`. O chamador decide se chama `_advance_dependent_activities`, que trava o dependente, confere as dependências e chama `_activate_activity`.
4. Execuções por laboratório (Spec 036) têm um ramo próprio com `BLOCKED`, `WAIVED` e `SUPERSEDED`.
5. Retorno, triagem, pré-avaliação, homologação, recebimento e deliberação mudam status no próprio serviço.

Sinais de que o grafo não expressa o fluxo:

| Sinal | Onde |
|---|---|
| Status forçado para o motor andar: a revisão direta cancela a execução aberta da submissão e marca a atividade `COMPLETED` "para o motor destravar a triagem" | `pre_evaluation_service.py`, perto da linha 975 |
| Transição escondida: a triagem com `NEEDS_REVISION` conclui a atividade e a devolve a `BLOCKED` na mesma transação | `process_engine.py`, `execute_triage_decision` e `_handle_needs_revision` |
| Abertura de atividade reimplementada cinco vezes | `_init_first_activity`, `_activate_activity`, `_open_new_submission_run`, `_start_laboratory_run`, `sample_receipt_service._open_resolution_run` |
| `condition_type` gravado e nunca lido; `required_status` só comparado por igualdade | `ActivityDependency`, `_dependency_satisfied` |
| Status de fase escrito caso a caso | triagem aprovada, homologação aprovada, `deliberation_service._close_process` |
| Ramos por chave de atividade no motor genérico | `'proposal_submission'` 13 vezes e `'triage_evaluation'` 7 vezes em `core/` |
| Encerramento marca todas as fases `COMPLETED`, com atividades `BLOCKED` dentro | `deliberation_service._close_process` |

### Acoplamento e tamanho

- `process_engine.py` tem 4.163 linhas; `schemas.py`, 3.180 (285 classes); `models.py`, 2.631 (58 classes).
- 29 arquivos importam `process_engine`; 9 módulos de `core/` chamam `_complete_activity_run` ou `_advance_dependent_activities`; o `src/` tem 60 `noqa: PLC2701`.
- 12 arquivos atribuem `.status`; só `process_instances` e as três tabelas novas das Specs 055 a 057 têm `CHECK` de status.
- ~44 `session.commit()` em `core/` e 36 em `routers/`.
- 84 blocos `except` de erro de domínio nos routers; `routers/results.py` importa `_DOMAIN_ERRORS` e `_http_error` de `routers/samples.py`.
- 12 dos 27 routers consultam o banco direto.
- `ai/` e `notifications/` só importam settings, logging e banco: já cabem em `infra/`.
- Sete módulos de `core/` importam de `schemas.py`; cinco importam `UploadFile`; `listing.py` importa `Query`.

### Rede de segurança

354 arquivos de teste, a maioria em `tests/api/routers` e `tests/integration/journeys`, pela API pública. `test_error_openapi.py` já gera o OpenAPI em memória.

## Decisões

### R1. Grafo de dependências + tabela de transições por entidade

- **Decisão**: o grafo continua liberando atividades. Fase, atividade, execução e tarefa ganham cada uma um enum e uma tabela de transições em `core/workflow/states.py`. Uma função interna `_transition` aplica toda mudança.
- **Por quê**: o processo tem várias atividades abertas ao mesmo tempo. A Spec 030 já tirou a "etapa atual" do processo pelo mesmo motivo.
- **Alternativas rejeitadas**: máquina de estados global do processo (explosão de estados); biblioteca de state machine (cinquenta linhas de tabela resolvem); motor BPMN (peso operacional sem ganho).

### R2. Handlers por `activity_type`, registrados de forma explícita

- **Decisão**: `core/workflow/handlers.py` define o `Protocol` `ActivityHandler` com `on_open` e `should_advance`. `core/services/__init__.py` monta o dicionário `ACTIVITY_HANDLERS`; `app.py` o entrega ao workflow na inicialização, e `definition.py` confere os YAMLs contra ele.
- **Por quê**: o workflow não pode importar serviços (FR-004), e registro por efeito colateral de import esconde quem está registrado.
- **Alternativas rejeitadas**: decorator de registro (depende da ordem de import); entry points (complexidade sem uso externo).

### R3. Tipos próprios para submissão e triagem

- **Decisão**: `proposal_submission` passa a `submission` e `triage_evaluation` a `triage`, nos YAMLs (com versão nova) e nos processos existentes por migração de dados. `statistical_plan` continua `form`.
- **Por quê**: elimina os ramos por chave no motor. O tipo vem de `activity_instances.activity_type`, que a migração corrige; o payload das versões antigas não é lido para isso.
- **Alternativa rejeitada**: fallback por chave quando o tipo for `form`, que seria um novo contorno.

### R4. Revisão direta sem forçar status

- **Decisão**: o workflow ganha `cancel_run(run)`. Ao cancelar a execução aberta de uma atividade, a atividade volta ao status que a última execução não cancelada implica (`COMPLETED`, no caso da submissão). Em seguida, a pré-avaliação chama `advance_from(submissão)`, e a triagem abre pelo grafo.
- **Por quê**: o estado final que a API mostra é o mesmo de hoje (submissão `COMPLETED`, triagem `IN_PROGRESS`), e nenhuma regra de dependência é contornada.
- **Alternativa rejeitada**: `open_activity(..., bypass_dependencies=True)`. Funciona, mas deixa a atividade de submissão `IN_PROGRESS` sem execução aberta.

### R5. Triagem `NEEDS_REVISION` direto para `BLOCKED`

- **Decisão**: `complete_run(run, advance=False)` conclui a execução e as tarefas sem mexer na atividade; em seguida, `block_activity(act, reason)` leva a atividade de `IN_PROGRESS` para `BLOCKED`. O retorno ao proponente (`return_review_service._complete_review_run`) segue o mesmo caminho.
- **Por quê**: o estado final é o de hoje; só some o `COMPLETED` intermediário, que nenhuma resposta da API mostra porque acontece na mesma transação.

### R6. Schemas em `core/schemas/`

- **Decisão**: `schemas.py` vira `core/schemas/common.py` (referências, erro, paginação, envelope) e um arquivo por grupo. Os nomes de classe não mudam, para o OpenAPI não mudar.
- **Por quê**: sete módulos de `core` montam schemas. Em `api/`, a regra de camadas nasceria com exceção.

### R7. Commit na borda

- **Decisão**: o router chama o serviço e faz `await session.commit()` no fim de cada rota de escrita. Os workers (pré-avaliação, varredura de execuções presas, envio de notificações) abrem a própria sessão e fazem o próprio commit. Serviço que precisa de valor gerado pelo banco usa `flush()`.
- **Por quê**: explícito, uma linha por rota, sem depender do momento em que o FastAPI fecha dependências com `yield`.
- **Alternativa rejeitada**: commit automático numa dependência com `yield`. Esconde o ponto do commit e depende da ordem de saída das dependências, que já mudou entre versões do FastAPI.

### R8. Um tradutor de erros

- **Decisão**: `core/errors.py` define `DomainError(code, message)` e as subclasses `NotFound`, `Forbidden`, `Conflict` e `Validation` (com `fields`), mais as que hoje têm tratamento próprio (anexo, formulário). `api/errors.py` registra um `exception_handler` para `DomainError` que produz o corpo da Spec 034.
- **Por quê**: remove os 84 `except` e o import cruzado entre routers. Os testes de contrato de erro conferem o resultado.

### R9. Sem reexportação no lugar antigo

- **Decisão**: cada etapa move os arquivos e atualiza todos os imports (código, testes, `migrations/env.py`, `pyproject.toml`, Dockerfile, `entrypoint.sh`) no mesmo commit.
- **Por quê**: um módulo de reexportação vira mais um caminho para o mesmo código e adia a quebra para alguém que não sabe do contexto.

### R10. `import-linter` e `PLC2701`

- **Decisão**: o `import-linter` entra em modo relatório na primeira etapa e em modo bloqueante na última. O `ruff` passa a aplicar `PLC2701` sem `noqa` quando o último import privado sair.
- **Contratos**: ver [contracts/architecture.md](contracts/architecture.md).
- **Revisão (Etapa 7)**: o `PLC2701` do `ruff` não dispara dentro de `pivma`, porque a regra ignora imports entre módulos do mesmo pacote de topo. Os `noqa: PLC2701` de `src/` nunca foram necessários. A regra FR-013 passa a ser conferida por `test_no_module_imports_a_private_name_from_another`, em `tests/unit/test_project_structure.py`, que o CI roda com a suíte.

### R11. Grupos

| Grupo | Assunto |
|---|---|
| `accounts` | usuários, perfil, autenticação, recuperação de senha, verificação de contato, RBAC, logs administrativos |
| `catalog` | instituições e laboratórios, templates de formulário, templates de coleta, configuração das avaliações por IA |
| `notifications` | alertas na plataforma e preferências de notificação |
| `processes` | criar, excluir e arquivar processo, formulários e anexos, andamento, tarefas |
| `submission` | submissão, pré-avaliação, retorno ao proponente, triagem |
| `governance` | participantes, convites, atribuição de cargos, homologação da estrutura |
| `samples` | definição das amostras e códigos cegos, recebimento, destinação |
| `execution` | resultados da bancada, execuções por laboratório |
| `conclusion` | comitê ad hoc, consolidação técnica, deliberação final |

- **Por quê**: o usuário pediu subpastas já nesta spec. Os grupos seguem os assuntos do produto, sem número de etapa, para não envelhecer quando um template mudar a ordem das fases.
