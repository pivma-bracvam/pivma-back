# Research: Matriz de acesso central

Base: `develop` em `8f208bf`. Cada decisão aponta o requisito da [spec](spec.md) que atende.

## R1. Onde a matriz mora

- **Decisão**: um arquivo só, `src/pivma/access_matrix.yaml`, lido uma vez por um módulo novo, `pivma.core.access_matrix`. O módulo valida o arquivo ao carregar e guarda o resultado em estruturas imutáveis. O formato está em [contracts/access-matrix.md](contracts/access-matrix.md).
- **Motivo**: FR-001 e FR-005. A matriz não depende da versão do template, e quem muda uma regra edita um arquivo revisado numa PR. A PR mostra a diferença célula a célula, e o git guarda o que valia em cada data.
- **Alternativas**:
  - Tabela no banco editável por tela: pede rota, permissão e auditoria novas, e a mudança deixaria de passar pela revisão de código e pelos testes gerados. Nenhuma fonte pede edição pela interface.
  - Bloco `access` em cada template, como hoje: prende a regra à versão do template, o oposto da decisão de 2026-12-02.

## R2. Níveis e fecho

- **Decisão**: cada atividade declara `track`, `view` e `edit`. Ao carregar, o módulo completa o fecho: quem edita também vê, e quem vê também acompanha. Admin e BraCVAM aparecem por extenso no `view` de cada atividade, sem regra implícita.
- **Motivo**: FR-002, FR-003 e FR-009. Com Admin e BraCVAM por extenso, a página do manual mostra a regra inteira, e a negação por padrão vale para todo cargo. O fecho evita uma célula contraditória, como editar sem ver.
- **Alternativa**: incluir Admin e BraCVAM por código, como `GLOBAL_ACTIVITY_CARGOS` em `resolve_activity_access`. A regra sumiria da página e do teste gerado.

## R3. Escopo de laboratório

- **Decisão**: nas atividades `per_laboratory`, a chave `all_laboratories` lista, por nível, os cargos que alcançam as execuções de todos os laboratórios. Os demais cargos com a concessão alcançam só a execução do próprio laboratório, isto é, onde têm designação efetiva de `participating_laboratory`. Execução única (`laboratory_id` nulo) não tem escopo.
- **Valores da primeira versão**: `track` em todos os laboratórios para `admin`, `bracvam`, `group_manager`, `study_manager` e `sponsor`, como `FULL_VIEW_ROLES` mais os globais. `view` em todos os laboratórios para `admin` e `bracvam`. `laboratory_run_visibility_clause` inclui o `group_manager`, mas ele não vê `sample_receipt`, então o `/tasks` de hoje não lhe mostra a execução; a matriz registra esse resultado, e a validação recusaria o `group_manager` em `all_laboratories.view` sem o `view` da atividade. `edit` só no próprio laboratório, como `require_laboratory_run_access`.
- **Motivo**: FR-002 e FR-013. Hoje o andamento e o `/tasks` usam listas diferentes de quem vê todos os laboratórios. Com o escopo por nível, as duas listas viram dado, e a diferença fica explícita: acompanhar não é ver.

## R4. Identidade e restrições

- **Decisão**: a seção `roles` diz, para cada cargo, de quais cargos ele identifica o ocupante (`identifies`: `all` ou uma lista). Duas regras globais da matriz completam: `laboratory_isolated_roles` (ocupantes visíveis só a quem identifica tudo ou é do mesmo laboratório) e `blind_roles` (ocupantes visíveis só a quem identifica tudo e a si mesmos). O próprio cargo é sempre identificado.
- **Valores da primeira versão**: os de `ProgressView` hoje, célula a célula, na tabela de [data-model.md](data-model.md#primeira-versão-da-identidade).
- **Motivo**: FR-004 e FR-013. `FULL_VIEW_ROLES`, `COORDINATION_ROLES` e `BLIND_REVIEW_ROLES` saem do código. A linha do tempo usa a mesma regra para esconder autores cegos (Spec 049), sem uma cópia.

## R5. Uma regra de verificação, em Python e em SQL

- **Decisão**: `pivma.core.access_matrix` expõe a regra em duas formas sobre os mesmos dados:
  - Python, para checar um item: dado o conjunto de cargos do usuário no processo, a chave da atividade, o nível e o laboratório da execução, responde se libera.
  - SQL, para listagens: uma cláusula sobre `ActivityInstance.key` e `ActivityRun.laboratory_id`. Para cada cargo, ela exige a designação efetiva do usuário naquele cargo e a chave dentro das atividades que o cargo alcança no nível. Os cargos globais do usuário entram como lista fixa de chaves.
- **Quem passa a chamar a regra**: `require_activity_access`, `require_laboratory_run_access`, `activity_view_clause`, `laboratory_run_visibility_clause`, `task_can_act_clause`, `_events_of_visible_activities`, `_events_of_visible_laboratories`, `_blind_hidden_authors`, `_role_assignment_editors`, `alert_task_opened`, `validate_execution_scopes` e `ProgressView`.
- **Motivo**: FR-007 e FR-008. As funções mantêm o nome e o contrato, e só a fonte da concessão muda. A troca fica local, e as rotas não mudam.
- **Alternativa**: carregar as concessões em Python e filtrar a lista depois da consulta. Quebraria a paginação de `/tasks`, que conta no banco.

## R6. Fim da cópia

- **Decisão**:
  - Uma migração remove `view_roles` e `edit_roles` de `activity_instances`. O downgrade recria as colunas e as preenche com os valores da primeira versão, por chave de atividade, a partir de um dicionário fixo na própria migração.
  - `resolve_activity_access` sai. `instantiate_process` deixa de copiar concessões.
  - Os cinco YAMLs perdem o bloco `access`, sem subir a versão: o bootstrap regrava o `definition_payload` da versão existente. A carga recusa um YAML com `access`, para ninguém achar que o bloco ainda vale.
- **Motivo**: FR-006. O banco do preview é descartável e a produção começa vazia, então não há dado a migrar.
- **Alternativa**: manter as colunas sem uso. Deixaria um segundo lugar com cara de regra, que é o problema que a feature resolve.

## R7. Carga e inicialização

- **Decisão**: `sync_template_from_dict` recusa a atividade sem linha na matriz e nomeia template e atividade. `bootstrap_all_templates`, que roda no `bootstrap_system` a cada deploy, confere depois as chaves de toda `ProcessTemplateVersion` não excluída e falha nomeando template, versão e atividade.
- **Motivo**: FR-010. A conferência das versões salvas cobre os processos antigos que ficam numa versão sem YAML.

## R8. Testes: caracterização, células e equivalência

- **Decisão**: três camadas, nesta ordem.
  1. **Caracterização**, escrita e verde contra o código atual antes da troca: num processo do template 1 na Fase 3, com dois laboratórios e todos os cargos designados, cada cargo chama `/progress`, `/tasks`, a linha do tempo e `/participants`, e o teste guarda a resposta inteira de hoje num arquivo de referência, com ids trocados por rótulos (`lab_a`, `sponsor`, `run_sample_receipt_lab_b`) e datas removidas. Depois da troca, o mesmo teste compara com o mesmo arquivo, sem edição. Prova SC-004 e FR-014. O Gerente do Estudo, o Revisor e o Observador Regulatório não têm atividade de atribuição em nenhum template, então o teste os designa direto no banco, com comentário.
  2. **Células**: um teste parametrizado lê a matriz e gera um caso por cargo, atividade e nível. Cada caso chama a rota real (`/tasks` para ver, a rota da atividade para ver e editar, `/progress` para acompanhar) e confere o resultado que a matriz prevê. Prova FR-015 e SC-003.
  3. **Equivalência**: para cada cargo, atividade, nível e laboratório do mesmo processo, a forma em Python e a forma em SQL dão a mesma resposta. Prova FR-008.
- **Motivo**: a feature troca a base da autorização. A caracterização é a única prova de que a primeira versão reproduz o comportamento atual.
- **Jornadas**: cada história tem a sua. US1: mudar a matriz e ver o efeito num processo em andamento. US2: num ambiente novo, o processo chega à Fase 3 e o Patrocinador, o laboratório A, o avaliador ad hoc e o proponente entram um depois do outro e veem o que veem hoje; a jornada passa no código atual e continua passando depois da troca. US3: atividade fora da matriz. US4: a equipe troca uma célula, gera a página e lê a célula nova; o ator não usa a API, e a exceção ao princípio V fica no Constitution Check do plano.

## R9. Trocar a matriz nos testes

- **Decisão**: uma fixture, `use_access_matrix`, troca a matriz carregada durante um teste e restaura a original no fim. Os testes da US1 e os da issue #86, que hoje alteram `edit_roles` direto no banco, passam a usá-la.
- **Motivo**: a US1 precisa provar que uma mudança da matriz alcança um processo já criado, sem deploy.

## R10. Página do manual

- **Decisão**: `manual/referencia/matriz-de-acesso.md` tem o marcador `<!-- MATRIZ -->`. O hook do MkDocs (`scripts/mkdocs_hooks.py`), que já gera a lista de rotas, troca o marcador por uma tabela por fase: atividade, cargos de cada nível e escopo de laboratório. Uma segunda tabela traz a identidade por cargo.
- **Motivo**: FR-016 e SC-005. A página sai da matriz, como a de rotas sai do OpenAPI.

## R11. O que não muda

- **Gestão do processo**: `is_process_manager` continua decidindo quem dispensa um laboratório e reabre uma execução (`laboratory_runs.py`). É autorização de ação de gestão, fora das atividades.
- **Evento de dispensa**: `LABORATORY_WAIVED` vai para quem gerencia participantes (FR-012). Na primeira versão, é o mesmo grupo de hoje (Admin, BraCVAM e Grupo Gestor).
- **Existência do processo**: `GET /processes` e `GET /processes/{id}` seguem a regra atual de participante.
- **Amostras**: as rotas de amostras continuam recusando ao Administrador com `403`, além da matriz.
- **Contratos**: nenhum campo de resposta muda (FR-014).

## R12. Desempenho

- **Decisão**: a matriz fica em memória. A cláusula SQL troca `any_(view_roles)` por `key IN (...)` por cargo, sem consulta extra. `_role_assignment_editors` deixa de ler `activity_instances`.
- **Motivo**: nenhuma rota pode ficar mais lenta. O número de cargos (14) e de atividades (16) mantém a cláusula pequena.
