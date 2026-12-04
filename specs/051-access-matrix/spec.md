# Feature Specification: Matriz de acesso central

**Feature Branch**: `feat/051-access-matrix` (sobre `develop`, em `8f208bf`)

**Created**: 2026-12-02

**Status**: Approved

**Input**: User description: "Matriz de acesso central para o que cada cargo vê no processo (issue #87). Decisões já tomadas: concessões resolvidas na consulta a partir de uma matriz central que não depende da versão do template (registro em docs/observacoes-e-pendencias.md, seção "Matriz de acesso central (issue #87)"). Nada fica como pendência: onde faltar resposta do BraCVAM, a equipe decide, implementa e ajusta depois do feedback."

## Contexto

**CONFIRMADO** (código em `develop`, `8f208bf`): quatro lugares decidem o que um cargo vê num processo, cada um com regra própria:

| Rota | Regra atual |
|---|---|
| `GET /tasks` | `activity_view_clause` (`view_roles` da atividade) e `laboratory_run_visibility_clause` (próprio laboratório; Admin, BraCVAM e Grupo Gestor veem todos) |
| Linha do tempo | `_visible_events`: eventos de execução pela `view_roles`; eventos de laboratório pelo gestor do processo ou pelo próprio laboratório; eventos de designação e convite por `can_manage_participants`; autores cegos pelo `ProgressView` |
| `GET /processes/{id}/participants` | `participant_read_scope`: quem gerencia participantes vê todos; os demais, só a própria designação |
| `GET /processes/{id}/progress` | `ProgressView`, com os grupos fixos `FULL_VIEW_ROLES` (Grupo Gestor, Gerente do Estudo, Patrocinador), `COORDINATION_ROLES` e `BLIND_REVIEW_ROLES` |

**CONFIRMADO**: `instantiate_process` copia `view_roles` e `edit_roles` do template para cada atividade (`resolve_activity_access`). Admin e BraCVAM entram em `view_roles` de toda atividade. `require_activity_access`, `task_can_act_clause` (destinatários dos alerts) e `can_manage_role_assignment` (Spec 050) leem essas colunas.

**CONFIRMADO**: os cinco templates declaram as mesmas concessões para as mesmas chaves de atividade. Nenhuma atividade declara `access.view` além de `triage_evaluation` (proponente).

**CONFIRMADO**: um processo fica na versão do template em que nasceu. Por isso a leitura "pela versão do template" não leva uma regra nova aos processos em andamento.

**CONFIRMADO**: as rotas já divergem. O Patrocinador vê no andamento as execuções de todos os laboratórios e recebe `/tasks` vazio. O andamento lista atividades que o `/tasks` esconde do mesmo cargo.

**INFERÊNCIA**: as divergências vêm de níveis de acesso misturados. O andamento mostra a situação da atividade, e o `/tasks` e a linha do tempo mostram o conteúdo. Com os níveis separados na matriz, as duas respostas continuam diferentes e passam a seguir a mesma regra.

## Clarifications

### Session 2026-12-02

- Q: As concessões ficam copiadas em cada processo ou são resolvidas na leitura? → A: Resolvidas na leitura, a partir de uma matriz central que não depende da versão do template. Uma mudança na matriz vale para todos os processos, inclusive os em andamento. As atividades deixam de guardar concessões. Decisão do usuário em 2026-12-02, registrada em `docs/observacoes-e-pendencias.md`.
- Q: O que fazer onde falta resposta do BraCVAM? → A: A equipe decide, implementa e apresenta. O BraCVAM dá o retorno sobre o que foi entregue, e o ajuste entra como mudança da matriz. Nada fica pendente nesta spec. Orientação do usuário em 2026-12-02.
- Q: A regra depende da fase ou da situação da atividade? → A: Não. A matriz cruza cargo, atividade e nível. Se o BraCVAM pedir uma regra por fase, a equipe muda o formato numa spec própria. Decisão da equipe de backend em 2026-12-02.
- Q: Quais níveis a matriz tem? → A: Três: acompanhar (ver que a atividade existe e a situação dela), ver (abrir o conteúdo) e editar (agir). Editar implica ver, e ver implica acompanhar. O nível de resumo por tipo de atividade fica para a issue do resumo, quando a execução nos laboratórios e a revisão por pares existirem. Decisão da equipe de backend em 2026-12-02.
- Q: Quais valores a primeira versão da matriz traz? → A: Os do comportamento atual. Acompanhar: todo cargo do processo acompanha todas as atividades, como no andamento de hoje. Ver e editar: as concessões dos templates, com Admin e BraCVAM vendo tudo. Identidade e restrições: as regras do `ProgressView` (coordenação visível a todos, isolamento por laboratório, revisão cega). Escopo de laboratório no acompanhar: Admin, BraCVAM, Grupo Gestor, Gerente do Estudo e Patrocinador acompanham todos os laboratórios; os demais, o próprio. Escopo de laboratório no ver: Admin e BraCVAM veem todos; os demais, o próprio. O Grupo Gestor acompanha todos os laboratórios e não vê o recebimento, e por isso o `/tasks` de hoje não lhe mostra execução de laboratório. Decisão da equipe de backend em 2026-12-02.
- Q: O que o `/participants` passa a mostrar a quem não gerencia participantes? → A: Continua só a própria designação. A rota traz dados de gestão, como a declaração de conflito, e o andamento já mostra quem ocupa cada cargo. Quem gerencia participantes passa a sair da matriz: tem `process.participants.manage` ou edita, pela matriz, alguma atribuição de cargo. Decisão da equipe de backend em 2026-12-02.
- Q: Os alerts mudam? → A: Não. Os destinatários continuam sendo quem pode agir na atividade, agora pelo nível editar da matriz. Mudar quem acompanha ou quem vê não muda quem recebe alerta. Decisão da issue #87.
- Q: E se um template tiver atividade fora da matriz? → A: A carga do template falha e diz qual atividade falta. Em leitura, cargo ou atividade fora da matriz não aparece. Decisão da equipe de backend em 2026-12-02.
- Q: E as atividades de versões antigas dos templates? → A: A matriz cobre toda chave de atividade presente em alguma versão de template salva no banco. A inicialização falha se faltar uma. Decisão da equipe de backend em 2026-12-02.
- Q: Um processo pode ter regra própria? → A: Não. Nenhuma fonte pede isso hoje. Decisão da equipe de backend em 2026-12-02.
- Q: E o acúmulo de cargos? → A: Vale a união do que cada cargo libera, como hoje. A issue #85 trata do acúmulo. Decisão da Spec 048, mantida.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A equipe muda uma regra num lugar só (Priority: P1)

Quando o BraCVAM pede para mudar quem vê uma atividade, alguém da equipe edita uma linha da matriz. O `/tasks`, a linha do tempo, o andamento e o `/participants` passam a seguir a regra nova em todos os processos, inclusive nos que já estão em andamento, sem migração de dados e sem mexer em código de rota.

**Why this priority**: é o motivo da feature. As respostas do BraCVAM vão chegar depois da apresentação, e cada uma hoje custa versão nova dos templates mais migração.

**Independent Test**: criar um processo, conceder na matriz a visão de uma atividade a um cargo que não a tinha e conferir, como esse cargo, o `/tasks` e a linha do tempo do processo já criado.

**Acceptance Scenarios**:

1. **Given** um processo em andamento com o Plano Estatístico aberto e um Patrocinador designado, **When** a matriz passa a conceder ao Patrocinador o nível ver no Plano Estatístico, **Then** o `/tasks` do Patrocinador lista a tarefa e a linha do tempo mostra os eventos dela.
2. **Given** o mesmo processo, **When** a matriz retira essa concessão, **Then** a tarefa e os eventos somem para o Patrocinador na próxima consulta.
3. **Given** um processo em andamento, **When** a matriz passa a conceder ao Grupo Gestor o nível editar numa atividade, **Then** o Grupo Gestor pode agir nela e passa a receber os alerts de abertura dela.
4. **Given** um processo em andamento, **When** a matriz retira de um cargo o nível editar de uma atribuição de cargo, **Then** esse cargo deixa de gerenciar aquele cargo e, se não editar nenhuma outra atribuição, deixa de ver todos os participantes.

---

### User Story 2 - Cada cargo continua vendo o que vê hoje (Priority: P1)

Depois da troca, cada cargo recebe nas quatro rotas a mesma resposta que recebia antes. A primeira versão da matriz reproduz o comportamento atual, e cada célula da matriz vira um teste.

**Why this priority**: a feature troca a base da autorização. Uma regressão de sigilo invalidaria o estudo (constituição III).

**Independent Test**: num processo do template 1 na Fase 3, com dois laboratórios e todos os cargos designados, cada cargo chama as quatro rotas, e a resposta bate com a matriz. Nenhum template tem atividade de atribuição para o Gerente do Estudo, o Revisor e o Observador Regulatório; o teste os designa direto no banco.

**Acceptance Scenarios**:

1. **Given** o processo de teste, **When** o Patrocinador consulta o andamento, **Then** vê as execuções dos dois laboratórios; **When** consulta o `/tasks`, **Then** não vê tarefa nenhuma, como hoje.
2. **Given** o processo de teste, **When** o laboratório A consulta o `/tasks`, a linha do tempo e o andamento, **Then** vê só a execução e as pessoas do próprio laboratório.
3. **Given** o processo de teste, **When** o avaliador ad hoc consulta o andamento e a linha do tempo, **Then** não vê o proponente nem outro avaliador.
4. **Given** o processo de teste, **When** o proponente consulta a triagem, **Then** abre o conteúdo e não edita.
5. **Given** o processo de teste, **When** o Administrador consulta as rotas de amostras, **Then** recebe `403`, como hoje.
6. **Given** o processo de teste, **When** um cargo sem gestão de participantes consulta o `/participants`, **Then** recebe só a própria designação.
7. **Given** o processo de teste, **When** o Grupo Gestor consulta o `/participants`, **Then** recebe todos os participantes, como hoje.

---

### User Story 3 - Negação por padrão (Priority: P1)

Cargo, atividade ou nível que a matriz não cobre não aparece em rota nenhuma. Um template com atividade fora da matriz não carrega.

**Why this priority**: com a matriz como fonte única, um esquecimento nela não pode abrir acesso.

**Independent Test**: carregar um template com uma atividade sem linha na matriz e conferir a falha; tirar de um cargo todas as concessões numa atividade e conferir que a atividade some para ele no andamento, no `/tasks` e na linha do tempo.

**Acceptance Scenarios**:

1. **Given** um template com uma atividade sem linha na matriz, **When** o sistema carrega os templates, **Then** a carga falha e a mensagem nomeia a atividade.
2. **Given** uma versão de template salva no banco com atividade sem linha na matriz, **When** o sistema inicia, **Then** a inicialização falha e nomeia a atividade.
3. **Given** um cargo sem nenhuma concessão numa atividade, **When** ele consulta o `/tasks`, a linha do tempo e a atividade direto, **Then** não a vê, e a rota da atividade responde `404`.
4. **Given** um cargo que só acompanha uma atividade, **When** abre o conteúdo dela, **Then** recebe `404`.
5. **Given** um cargo que vê e não edita, **When** tenta agir, **Then** recebe `403`.

---

### User Story 4 - A equipe e o BraCVAM leem a matriz no manual (Priority: P2)

O manual traz uma página com a tabela de quem acompanha, vê e edita cada atividade, e de quem vê o nome de quem. A página sai da matriz, e a equipe a usa na apresentação ao BraCVAM.

**Why this priority**: a página é o documento da conversa com o BraCVAM. O sistema funciona sem ela.

**Independent Test**: gerar o manual e conferir que a tabela bate com a matriz; mudar uma célula da matriz e conferir que a página muda.

**Acceptance Scenarios**:

1. **Given** a matriz atual, **When** a equipe gera o manual, **Then** a página mostra cada atividade com os cargos de cada nível e o escopo de laboratório.
2. **Given** uma mudança na matriz, **When** a equipe gera o manual de novo, **Then** a página mostra a mudança, sem edição manual.

### Edge Cases

- Uma regra nova libera a um cargo conteúdo cego: a mudança chega na hora aos processos em andamento. Os testes gerados da matriz cobrem o cegamento e o isolamento por laboratório, e uma mudança que quebre essas restrições falha nos testes.
- O cargo perde a designação durante a leitura: a checagem roda a cada requisição, e o cegamento falha fechado, como na Spec 049.
- Conflito de interesse vigente: bloqueia o nível editar acima de qualquer concessão da matriz, como hoje.
- Pessoa com dois cargos no processo: vale a união das concessões, até a issue #85.
- Atividade por laboratório sem execução ainda: quem acompanha vê a atividade e a situação, sem execução listada.
- O Administrador acompanha e vê toda atividade pela matriz, e as rotas de amostras continuam recusando a ele nome químico, CAS e SDS com `403`.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: O sistema DEVE ter uma matriz de acesso única, declarada como dado e versionada no repositório, com três partes: concessões por atividade, identidade por cargo e restrições por cargo.
- **FR-002**: As concessões por atividade DEVEM indicar, para cada chave de atividade, os cargos de cada nível (acompanhar, ver, editar) e, nas atividades por laboratório, o escopo de cada concessão (próprio laboratório ou todos).
- **FR-003**: Editar DEVE implicar ver, e ver DEVE implicar acompanhar. Acompanhar NÃO DEVE liberar o conteúdo.
- **FR-004**: A identidade por cargo DEVE indicar de quais cargos ele vê quem é o ocupante. As restrições por cargo DEVEM cobrir o isolamento por laboratório e a revisão cega.
- **FR-005**: A matriz NÃO DEVE depender da versão do template. Uma mudança DEVE valer para todos os processos na consulta seguinte.
- **FR-006**: As atividades dos processos NÃO DEVEM guardar concessões. Os templates NÃO DEVEM declarar concessões.
- **FR-007**: Uma única regra de verificação DEVE decidir as concessões por atividade em `/progress`, `/tasks`, na linha do tempo, em `/participants`, nas rotas de atividade e nos destinatários dos alerts. Nenhuma rota DEVE conceder ou negar acesso a uma atividade por conta própria. O sigilo de nome químico, CAS e SDS continua nas rotas de amostras, que recusam o Administrador com `403` mesmo com o nível ver da matriz (constituição III).
- **FR-008**: A regra de verificação DEVE ter uma versão para listagens e uma para checagem de um item, e as duas DEVEM dar o mesmo resultado para a mesma entrada.
- **FR-009**: Cargo, atividade ou nível fora da matriz NÃO DEVE aparecer em rota nenhuma.
- **FR-010**: A carga dos templates DEVE falhar quando uma atividade não tiver linha na matriz. A inicialização DEVE falhar quando uma versão de template salva no banco tiver atividade sem linha na matriz.
- **FR-011**: O andamento DEVE usar o nível acompanhar. O `/tasks`, a linha do tempo e as rotas de atividade DEVEM usar o nível ver. Agir e receber alert DEVEM usar o nível editar.
- **FR-012**: Quem gerencia participantes DEVE ser quem tem `process.participants.manage` ou edita, pela matriz, alguma atribuição de cargo. Quem gerencia um cargo DEVE ser quem tem `process.participants.manage` ou edita, pela matriz, a atribuição daquele cargo, sem conflito de interesse vigente.
- **FR-013**: A primeira versão da matriz DEVE reproduzir o comportamento atual das quatro rotas, com os valores da seção Clarifications.
- **FR-014**: Os contratos de resposta das rotas NÃO DEVEM mudar.
- **FR-015**: Cada célula da matriz DEVE gerar um caso de teste que chama as rotas reais e confere o resultado esperado.
- **FR-016**: O manual DEVE ter uma página gerada da matriz. As páginas de autorização, permissões e templates DEVEM descrever a matriz como fonte das concessões.

### Key Entities

- **Matriz de acesso**: conjunto único de regras de quem acompanha, vê e edita cada atividade, de quem vê o nome de quem e das restrições de cada cargo.
- **Concessão de atividade**: chave de atividade, nível, cargo e escopo de laboratório.
- **Identidade de cargo**: cargo e lista dos cargos cujos ocupantes ele identifica.
- **Restrição de cargo**: cargo e regra de sigilo que o acompanha (isolamento por laboratório, revisão cega).

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Mudar quem acompanha, vê ou edita uma atividade exige alterar só a matriz: nenhuma rota, migração de dados ou versão de template.
- **SC-002**: Uma mudança na matriz alcança 100% dos processos, inclusive os em andamento, na consulta seguinte ao deploy.
- **SC-003**: Para cada combinação de cargo, atividade e nível da matriz, as rotas dão a resposta que a matriz prevê, com 100% das células cobertas por teste.
- **SC-004**: Nenhuma resposta das quatro rotas muda para nenhum cargo no processo de teste, comparada com a `develop` antes da feature. A comparação usa a resposta inteira, com ids trocados por rótulos e datas removidas.
- **SC-005**: A página do manual e a matriz nunca divergem, porque a página sai da matriz.

## Assumptions

- O banco do deploy de dev é descartável e a produção começa vazia: remover as concessões das atividades dispensa migração de dados.
- O vocabulário de cargos não muda nesta feature.
- A existência do processo para o usuário (`GET /processes` e `GET /processes/{id}`) continua com a regra atual de participante. A matriz decide o que ele vê dentro do processo.
- O nível de resumo por tipo de atividade, a regra por fase e a exceção por processo ficam fora desta feature. Se o BraCVAM pedir algum deles, a equipe abre uma spec própria.
- Com esta feature, a linha do tempo passa a usar a matriz, e a issue #84 pode ser fechada com a PR.
