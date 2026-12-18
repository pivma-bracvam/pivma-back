# Feature Specification: Reestruturação interna em camadas e workflow com transições explícitas

**Feature Branch**: `feat/059-internal-restructure`

**Created**: 2026-12-12

**Status**: Draft

**Input**: Pedido do usuário em 2026-12-12: avaliar o motor de geração de atividades, propor uma estrutura para o projeto e refatorar sem mudar o que o frontend consome, salvo erros encontrados no caminho. Objetivo declarado: acabar com contornos e gambiarras para o código funcionar.

## Contexto

**CONFIRMADO** (código em `develop`, `aa034d2`; detalhes em [research.md](research.md)):

- O motor não é uma máquina de estados. Ele libera atividades por um grafo de dependências declarado nos YAMLs e trata os desvios (retorno, reprovação, reabertura) em código imperativo espalhado.
- O status de fase, atividade, execução e tarefa é uma string sem `CHECK` no banco. Há atribuições diretas de `.status` em 12 arquivos.
- Nove módulos de `core/` chamam funções privadas do motor (`_complete_activity_run`, `_advance_dependent_activities`, `_close_open_run`); o `src/` tem 60 importações com `noqa: PLC2701`.
- A pré-avaliação força `proposal_submission` a `COMPLETED` para o motor destravar a triagem (`pre_evaluation_service.py`, revisão direta). A triagem com `NEEDS_REVISION` passa a atividade por `COMPLETED` e depois a devolve a `BLOCKED` na mesma transação.
- Três arquivos somam 28% do código: `process_engine.py` (4.163 linhas), `schemas.py` (3.180) e `models.py` (2.631).
- Os routers repetem a tradução de erro (84 blocos `except`), e o commit acontece ora no serviço (~44), ora no router (36).
- A suíte tem 354 arquivos de teste, a maioria pela API pública. Ela é o contrato com o frontend.

**CONFIRMADO** (constituição 2.0.0): a subseção "Arquitetura do código" define as regras que esta spec implementa e diz que elas valem para o código migrado e, ao fim desta spec, para todo o código.

## Clarifications

### Session 2026-12-12

- Q: O motor deve virar uma máquina de estados global? → A: Não. Um processo tem várias atividades abertas ao mesmo tempo, e uma máquina global multiplicaria os estados. O grafo de dependências continua liberando atividades; cada entidade (fase, atividade, execução, tarefa) ganha uma tabela de transições, e um único ponto do código aplica essas transições. Decidido pelo usuário.
- Q: Qual estrutura de pastas? → A: Três camadas em `src/pivma/`: `api`, `core` e `infra` (a "opção A"). A organização por features e a organização pelo ciclo de vida do processo foram descartadas. **Por quê**: o usuário achou a opção A mais simples de ler e entender. Decidido pelo usuário.
- Q: Quantas pastas no primeiro nível? → A: Três (`api`, `core`, `infra`) mais `app.py`. O usuário não quer muitas pastas no topo. Decidido pelo usuário.
- Q: Os serviços ficam num nível só? → A: Não. Ficam em nove grupos já nesta spec, porque o projeto vai passar de 40 arquivos de serviço: `accounts`, `catalog`, `notifications`, `processes`, `submission`, `governance`, `samples`, `execution` e `conclusion`. Os mesmos grupos se repetem em `api/routers/`, `core/schemas/` e `infra/db/models/`. Decidido pelo usuário.
- Q: Onde ficam os schemas Pydantic? → A: Em `core/schemas/`. **Por quê**: sete módulos de `core` montam schemas hoje; em `api/`, o `core` teria de importar a camada de cima. Decidido pela equipe de backend.
- Q: A submissão e a triagem ganham `activity_type` próprio? → A: Sim: `submission` e `triage`. Os processos existentes recebem o tipo novo por migração de dados em `activity_instances.activity_type`, sem fallback por chave dentro do motor. Decidido pelo usuário.
- Q: O frontend pode perceber a mudança? → A: Não. Rotas, corpos, códigos de erro e nomes de schema no OpenAPI ficam iguais. A exceção é um erro encontrado no caminho: cada correção visível exige uma decisão registrada nesta seção antes de entrar. Decidido pelo usuário.
- Q: Entram camada de repositórios, barramento de eventos ou motor BPMN? → A: Não. O SQLAlchemy assíncrono já serve de acesso a dados; os handlers são chamadas diretas na mesma transação. Decidido pela equipe de backend.
- Q: Os arquivos movidos deixam módulos de reexportação no lugar antigo? → A: Não. Cada etapa atualiza todos os imports de uma vez, testes incluídos. Decidido pela equipe de backend.
- Q: Onde ficam as decisões e pendências desta spec? → A: As decisões nesta seção; as pendências em issues. `docs/` saiu do repositório na constituição 2.0.0. Decidido pelo usuário.
- Q: Cada etapa vira uma PR? → A: Não. As etapas entram na `develop` local, sem push durante a implementação. No fim, uma branch de feature leva tudo numa PR única para `develop`. O usuário aprovaria as próprias PRs e prefere assim neste caso; é uma exceção à regra de PR por entrega da constituição. O que iria para a descrição da PR de cada etapa vai para a mensagem do commit. Decidido pelo usuário.
- Q: Os três encerramentos (rejeição na triagem, desistência e deliberação final) passam a deixar as fases no mesmo estado? → A: Não. `GET /processes/{id}/progress` mostra o status das fases, então cada encerramento preserva o resultado de hoje. A correção das fases do processo rejeitado fica fora desta spec, na issue #111. Decidido pelo usuário.
- Q: Como rodar a suíte? → A: Com `poetry run pytest`. O `poe test` ignora a falha do Pytest (`ignore_fail = true`). Decidido pelo usuário.

### Session 2026-12-13

- Q: O feedback da pré-avaliação em processo encerrado continua respondendo 500? → A: Não. A etapa 4 trata o erro, que antes escapava sem tratamento, e a rota passa a responder `409 invalid_transition`, como as outras escritas em processo encerrado. O OpenAPI não muda, porque o 500 não estava documentado. Decidido pelo usuário.
- Q: A Etapa 5 tira as consultas de todos os routers? → A: Não. Tira só as dos cinco routers da T035 (`users`, `rbac`, `auth`, `institutional` e `tasks`). A Etapa 6 cria os serviços `processes`, `forms`, `process_templates` e `laboratory_runs` ao desmontar o `process_engine.py`; nela saem as consultas desses routers, de `participants` e de `collection_templates`. O teste de estrutura lista os routers que ainda consultam o banco, e a lista fica vazia na Etapa 6. Decidido pelo usuário.
- Q: Como o workflow cria o alerta de tarefa aberta sem importar `core/services`? → A: Por uma porta registrada. O workflow define o Protocol `WorkflowNotifier` (`task_opened`); o serviço de alertas o implementa, e `core/services/__init__.py` o entrega junto com `ACTIVITY_HANDLERS`. Os alertas de execução de laboratório dispensada e concluída saem do motor para os serviços que o chamam. Decidido pelo usuário.
- Q: Onde os handlers e a porta de alertas são registrados? → A: No `lifespan` de `app.py`, como diz o research R2, e numa fixture autouse em `tests/conftest.py` para os testes que chamam serviços sem subir o app. A pré-avaliação roda em `BackgroundTasks`, dentro do processo da API, e usa o mesmo registro. Abrir uma atividade sem registro falha com erro claro. Decidido pelo usuário.
- Q: Os status que se comportam como enum mantêm a caixa de hoje? → A: Não. Todos passam a maiúsculas, como os do fluxo (`IN_PROGRESS`, `COMPLETED`). Hoje `evaluation_runs`, `role_assignment_invites`, `evaluation_versions` e `notifications` gravam minúsculas, e `evaluation_runs` mistura as duas caixas (`CANCELLED`). Onde a API devolve esses valores, o frontend percebe a mudança; a T051 lista os campos afetados. Decidido pelo usuário.
- Q: A M2 precisa levantar os valores gravados no preview e converter os que estão fora da tabela? → A: Não. A plataforma ainda não está em produção, e o banco de stage pode ser recriado do zero. A M2 só cria os `CHECK`; se sobrar um valor fora da tabela, a migração falha no próprio `CHECK`. Antes do deploy da PR única, o banco de stage é recriado. Decidido pelo usuário.
- Q: `field_reviews.status` continua aceitando texto livre? → A: Não. A M2 restringe o campo a um conjunto fechado de valores, e a API passa a recusar os demais. Decidido pelo usuário.
- Q: Cada `activity_type` precisa de um handler próprio no serviço do grupo? → A: Não. Enquanto nenhum tipo tiver comportamento próprio na abertura, os 14 tipos usam o `FormHandler` do workflow, montados em `core/services/__init__.py`; a revisão do retorno e a resolução de recebimento declaram só o motivo do bloqueio inicial. Decidido pelo usuário. **Atualização (2026-12-14)**: a Etapa 7 deu comportamento próprio à submissão. O tipo `submission` usa o `SubmissionHandler` de `core/services/submission/submission.py`, que copia os valores da execução anterior na abertura e, no envio, gera o Dossiê e segura a triagem enquanto houver pré-avaliação por IA. Os outros 13 tipos seguem com o `FormHandler`. Registrado com o usuário.
- Q: `ActivityHandler.should_advance` entra na Etapa 6? → A: Não. Na Etapa 6, `complete_run` conclui execução, atividade e tarefas, e quem avança chama `advance_from`. `should_advance` fica para a Etapa 7, com os casos tortos da submissão e da triagem (T054, T055). Decidido pelo usuário.
- Q: A caracterização das escritas de status (T039) precisa de um arquivo de teste próprio? → A: Não. Um gravador de transições rodou sobre a suíte inteira, e a jornada T038 e os testes T039a a T039c fixam os cenários pela API. O arquivo repetiria esses cenários. Decidido pelo usuário.

## User Scenarios & Testing *(mandatory)*

Os atores desta spec são o frontend, que consome a API, e quem desenvolve o backend (pessoas e agentes).

### User Story 1 - O frontend não percebe a reestruturação (Priority: P1)

A equipe do frontend continua chamando as mesmas rotas e recebendo os mesmos corpos durante e depois da reestruturação. Nenhuma etapa exige mudança no frontend.

**Why this priority**: o usuário pôs essa condição para aceitar a refatoração. Sem ela, nenhuma outra história pode entrar.

**Independent Test**: comparar o OpenAPI gerado com um snapshot gravado antes da primeira etapa, e rodar a suíte completa, em cada etapa.

**Acceptance Scenarios**:

1. **Given** o snapshot do OpenAPI gravado a partir de `develop` antes da reestruturação, **When** qualquer etapa desta spec termina, **Then** o OpenAPI gerado é idêntico ao snapshot.
2. **Given** a suíte de testes de `develop`, **When** qualquer etapa termina, **Then** todos os testes passam sem mudança de asserção; só imports e caminhos mudam.
3. **Given** uma etapa que encontra um erro cuja correção muda uma resposta, **When** a equipe decide corrigir, **Then** a decisão está nas Clarifications, o snapshot é regravado no mesmo commit e a mensagem do commit aponta a diferença.

---

### User Story 2 - Quem desenvolve acha o código pela camada e pelo grupo (Priority: P1)

Quem precisa mexer em "resultados da bancada" abre `execution/` em `api/routers/`, `core/services/`, `core/schemas/` e `infra/db/models/`, e encontra ali todo o código do assunto. Ninguém precisa procurar num arquivo de 4 mil linhas.

**Why this priority**: o tamanho e a mistura de `core/` tornam cada spec nova mais cara e incentivam o atalho de importar função privada.

**Independent Test**: conferir a árvore de `src/pivma/` contra o [plan.md](plan.md) e verificar que nenhum arquivo de `src/pivma/` passa de 1.500 linhas.

**Acceptance Scenarios**:

1. **Given** a estrutura do plano, **When** a reestruturação termina, **Then** `src/pivma/` tem só `app.py`, `__init__.py`, `api/`, `core/` e `infra/` no primeiro nível.
2. **Given** um assunto de um dos nove grupos, **When** alguém procura o router, o serviço, o schema e o modelo, **Then** os quatro estão no grupo de mesmo nome.
3. **Given** `process_engine.py`, `schemas.py` e `models.py`, **When** a reestruturação termina, **Then** os três não existem mais, e o conteúdo está nos destinos do plano.

---

### User Story 3 - O workflow controla toda mudança de estado (Priority: P1)

Quem implementa uma atividade nova escreve um handler para o seu `activity_type` e chama a API pública do workflow para abrir, concluir, bloquear ou cancelar. O workflow recusa uma transição que a tabela não permite, e a aplicação não sobe se um template declarar um tipo sem handler.

**Why this priority**: é a causa dos contornos que o usuário quer eliminar. Sem isso, cada spec nova continua forçando status para o motor andar.

**Independent Test**: testes unitários do workflow para cada transição permitida e recusada, e a suíte de jornadas inteira verde depois de migrar os casos tortos.

**Acceptance Scenarios**:

1. **Given** uma atividade `COMPLETED`, **When** um serviço pede uma transição que a tabela não tem (por exemplo, para `CANCELLED`), **Then** o workflow levanta erro de domínio e nada muda.
2. **Given** a revisão direta da pré-avaliação, **When** o proponente contesta a IA com uma execução de revisão aberta, **Then** a execução é cancelada, a atividade de submissão volta ao estado da última execução concluída, a triagem abre pelo grafo e nenhum status é escrito fora do workflow.
3. **Given** a triagem com `NEEDS_REVISION`, **When** a decisão é gravada, **Then** a execução da triagem conclui e a atividade vai de `IN_PROGRESS` direto para `BLOCKED`, sem passar por `COMPLETED`.
4. **Given** um YAML de template com um `activity_type` sem handler registrado, **When** a aplicação inicia, **Then** a inicialização falha com uma mensagem que nomeia o template, a atividade e o tipo.
5. **Given** os processos já criados, **When** a migração de dados roda, **Then** `proposal_submission` tem o tipo `submission`, `triage_evaluation` tem o tipo `triage`, e os processos seguem o fluxo de onde estavam.
6. **Given** um valor de status fora da tabela, **When** alguém tenta gravá-lo direto no banco, **Then** o `CHECK` da coluna recusa.

---

### User Story 4 - Erro e transação têm um lugar só (Priority: P2)

Quem escreve um serviço levanta uma exceção de domínio e não se preocupa com HTTP nem com commit. O router chama o serviço e faz o commit; um único handler traduz a exceção para o formato de erro da API.

**Why this priority**: elimina a repetição de 84 blocos `except` e a dúvida sobre quem faz commit, mas não muda o fluxo do negócio.

**Independent Test**: os testes de contrato de erro (`test_error_contract.py`, `test_error_openapi.py`) passam sem mudança, e uma busca em `core/` não encontra `session.commit()` nem `HTTPException`.

**Acceptance Scenarios**:

1. **Given** um serviço que levanta `NotFound`, **When** a rota responde, **Then** o corpo é `{"detail": {"code", "message"}}` com o mesmo código e status de hoje.
2. **Given** qualquer módulo de `core/services/`, **When** a reestruturação termina, **Then** ele não chama `session.commit()`, exceto os workers declarados no plano.
3. **Given** qualquer router, **When** a reestruturação termina, **Then** ele não captura exceção de domínio.

---

### User Story 5 - O CI barra a volta dos atalhos (Priority: P2)

Quem abre uma PR que importa `core` dentro de `infra`, `core/services` dentro de `core/workflow`, ou um nome privado de outro módulo, vê o CI falhar com a regra violada.

**Why this priority**: sem verificação automática, a estrutura se degrada em poucas specs.

**Independent Test**: uma PR de teste com cada violação falha no `poe lint`.

**Acceptance Scenarios**:

1. **Given** os contratos do `import-linter` em [contracts/architecture.md](contracts/architecture.md), **When** um módulo de `infra` importa `core`, **Then** `poe lint` falha.
2. **Given** a regra `PLC2701` do `ruff`, **When** a reestruturação termina, **Then** `src/` não tem nenhum `noqa: PLC2701`.

### Edge Cases

- **Processo em andamento durante o deploy**: a migração de `activity_type` e os `CHECK` rodam com processos abertos em qualquer etapa. A migração confere os valores existentes antes de criar cada `CHECK` e falha com a lista de linhas fora da tabela, em vez de apagar ou converter.
- **Versões antigas de template**: processos criados com versões anteriores guardam o `definition_payload` antigo, sem os tipos novos. O workflow lê o tipo de `activity_instances.activity_type`, nunca do payload.
- **Concorrência na liberação**: as travas de hoje (`FOR UPDATE` no dependente antes de conferir as dependências, Spec 042 R12; trava do processo nas execuções por laboratório) continuam no workflow com a mesma ordem.
- **Workers**: a pré-avaliação assíncrona e o envio de notificações abrem a própria sessão e fazem o próprio commit.
- **Encerramento do processo**: hoje a deliberação final marca todas as fases como `COMPLETED`, inclusive as que têm atividades `BLOCKED` que nunca abriram (`submission_return_review`). A reestruturação preserva esse resultado; mudá-lo exige uma decisão nas Clarifications.
- **Alembic**: com os modelos divididos, `alembic revision --autogenerate` não pode gerar diferença nenhuma além das migrações desta spec.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: O OpenAPI gerado DEVE ser idêntico ao snapshot gravado antes da primeira etapa, salvo correção decidida nas Clarifications.
- **FR-002**: `src/pivma/` DEVE ter só `__init__.py`, `app.py`, `api/`, `core/` e `infra/` no primeiro nível.
- **FR-003**: Routers, serviços, schemas e modelos DEVEM ficar nos nove grupos das Clarifications, com o mesmo nome de grupo nas quatro pastas.
- **FR-004**: A dependência entre camadas DEVE seguir `api` → `core` → `infra`, e `core/workflow` NÃO DEVE importar `core/services`.
- **FR-005**: O status de fase, atividade, execução e tarefa só DEVE mudar pela API pública de `core/workflow`, que confere a transição na tabela de [data-model.md](data-model.md).
- **FR-006**: Uma transição fora da tabela DEVE levantar erro de domínio sem alterar nada.
- **FR-007**: Cada `activity_type` usado nos templates DEVE ter um handler registrado; a inicialização DEVE falhar quando faltar um.
- **FR-008**: A submissão e a triagem DEVEM usar os tipos `submission` e `triage`, nos templates e nos processos existentes.
- **FR-009**: As colunas de status de `phases`, `activity_instances`, `activity_runs` e `tasks` DEVEM ter `CHECK` com os valores da tabela. As demais colunas de status DEVEM ter `CHECK` com os valores que o código usa.
- **FR-010**: A revisão direta da pré-avaliação, a triagem com `NEEDS_REVISION`, a reprovação da homologação, o encerramento pela deliberação e a abertura da resolução de recebimento DEVEM usar a API do workflow, sem escrever status.
- **FR-011**: Serviços NÃO DEVEM fazer commit; routers e workers DEVEM fazer.
- **FR-012**: Serviços DEVEM levantar exceções de domínio de `core/errors.py`; um único handler em `api/errors.py` DEVE traduzi-las, mantendo códigos e status atuais.
- **FR-013**: Nenhum módulo DEVE importar nome privado de outro módulo.
- **FR-014**: O CI DEVE verificar FR-004 e FR-013.
- **FR-015**: Cada mudança de estado DEVE continuar gravando os mesmos eventos de auditoria (`AuditEvent`) de hoje, com os mesmos `event_type` e campos de contexto.
- **FR-016**: O `AGENTS.md`, o `README.md` e o `manual/` DEVEM refletir a estrutura nova ao fim de cada etapa que move arquivos citados neles.

### Key Entities

- **Tabela de transições**: para cada entidade de fluxo (fase, atividade, execução, tarefa), os estados aceitos e as transições permitidas entre eles.
- **Handler de atividade**: o comportamento específico de um `activity_type`: o que criar ao abrir (formulário, artefatos) e se a conclusão libera os dependentes na hora.
- **Registro de handlers**: o mapa explícito de `activity_type` para handler, montado em `core/services/__init__.py` e entregue ao workflow na inicialização.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Zero diferença no OpenAPI entre o snapshot inicial e o fim da reestruturação, salvo as correções listadas nas Clarifications.
- **SC-002**: Zero atribuições a `.status` de fase, atividade, execução ou tarefa fora de `core/workflow/`.
- **SC-003**: Zero `noqa: PLC2701` em `src/`.
- **SC-004**: Zero `session.commit()` em `core/`, fora dos workers listados no plano.
- **SC-005**: Nenhum arquivo de `src/pivma/` com mais de 1.500 linhas.
- **SC-006**: 100% dos testes de `develop` passam em cada etapa, sem mudança de asserção.
- **SC-007**: Uma atividade nova (tipo, handler, YAML) entra sem editar nenhum arquivo de `core/workflow/`.

## Assumptions

- A suíte atual cobre o comportamento que o frontend usa. Onde ela não cobrir, a etapa que mexe na área escreve o teste de caracterização antes de mover o código.
- O `import-linter` entra como dependência de desenvolvimento.
- As etapas entram na `develop` local, sem push, na ordem do [tasks.md](tasks.md). Specs de feature podem entrar entre as etapas; a spec que vier depois de uma etapa segue a estrutura nova na parte já migrada.
- O preview e a produção podem ter valores de status que o código atual não grava mais. A migração dos `CHECK` os encontra antes de travar e para.

## Out of Scope

- Mudar regras de negócio, permissões, cegamento ou a matriz de acesso.
- Reorganizar `tests/`: os testes mudam só imports e caminhos.
- Corrigir as fases do processo rejeitado na triagem (issue #111).
- Corrigir as condições de corrida das issues #109 e #110, salvo decisão registrada nas Clarifications.
- Mudar o frontend.
