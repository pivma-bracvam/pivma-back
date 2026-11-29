# Research: Governança da Fase 2 com o Grupo Gestor

## R1: Quem gere cada cargo

- **Decisão**: `can_manage_role_assignment(user, process, role)` aceita quem tem `process.participants.manage` ou quem tem, no processo, um cargo em `edit_roles` da instância de `role_assignment` daquele cargo. A instância é achada pela `target_role_key` na definição da versão do template do processo, como já faz `_find_role_assignment_activity`.
- **Motivo**: a concessão é copiada para o processo na criação. Processos da versão anterior têm `edit_roles = ['bracvam']` nas atribuições e ficam como estavam, sem migração (FR-007). O template continua sendo o único lugar que diz quem executa cada atividade.
- **Alternativas**: (a) testar `role_key in {...}` e `'group_manager' in cargos` no código: duplica o template e muda processos antigos; (b) permissão nova para o Grupo Gestor: permissões são globais, e o Grupo Gestor é cargo por processo.
- **Detalhe**: `authorization.py` não importa `process_engine` (o contrário já acontece), então a busca da instância é uma consulta própria, curta, no módulo de autorização.

## R2: Quem vê todos os participantes

- **Decisão**: `can_manage_participants(user, process)` passa a aceitar também quem tem cargo no processo listado em `edit_roles` de alguma atribuição de cargo do processo. A função já decide o escopo `manager` de `GET /participants`, a visão completa dos eventos de designação e convite na linha do tempo e o `403` da revogação de designação inexistente.
- **Motivo**: o usuário escolheu que o Grupo Gestor veja todos os participantes (FR-004). A linha do tempo segue a mesma regra de "quem gerencia participantes" desde a Spec 049, e separar as duas criaria um gestor que designa mas não vê o evento da própria designação.
- **Alternativa**: só os cargos que ele designa. Rejeitada pelo usuário.

## R3: Conflito de interesse

- **Decisão**: para quem age pelo cargo (não pela permissão), `can_manage_role_assignment` exige que não haja conflito de interesse vigente. A homologação e as amostras já bloqueiam conflito em `require_activity_access`.
- **Motivo**: princípio III, "conflito de interesse vigente DEVE bloquear decisões do declarante". Quem age pela permissão segue a regra atual, sem mudança.

## R4: Homologação e amostras

- **Decisão**: só o YAML muda. `execute_structure_decision` e as rotas de amostras conferem `require_activity_access(..., 'edit')`, que lê `edit_roles` e o conflito de interesse.
- **Motivo**: `group_manager` em `structure_approval` e `bracvam` em `sample_definition` passam a editar sem código novo. O Admin tem o cargo `admin`, fora de `edit`, e continua recebendo `403` na decisão e nas amostras.

## R5: Dependências

- **Decisão**: as seis atribuições passam a depender de `triage_evaluation`, como `assign_sponsor` e `assign_group_manager`. `sample_definition`, `statistical_plan` e `structure_approval` mantêm as dependências atuais.
- **Motivo**: FR-001. A homologação continua esperando as dez atividades.

## R6: Versão dos templates

- **Decisão**: `version` sobe em um nos cinco arquivos (01, 02 e 03: 7 → 8; 04: 9 → 10; 05: 3 → 4). Formulários não mudam.
- **Motivo**: o bootstrap cria uma `ProcessTemplateVersion` nova quando a versão do YAML não existe; os processos ficam na versão em que nasceram.
