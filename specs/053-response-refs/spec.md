# Feature Specification: Referências nas respostas da API (fase 1)

**Feature Branch**: `feat/053-response-refs` (sobre `develop`, em `8719706`)

**Created**: 2026-12-04

**Status**: Draft

**Input**: User description: "Trocar identificadores soltos das respostas por referências resumidas, em duas fases. A fase 1 só acrescenta campos, marca os antigos como obsoletos, separa resumo e detalhe nos catálogos e registra as regras de schema no repositório (constituição, manual e teste de OpenAPI). A fase 2 (Spec 054) remove os obsoletos num deploy sincronizado com o frontend. Campos de auditoria ganham `*_by_user: UserRef` na fase 1; na fase 2, `*_by` vira `UserRef` e `*_by_user` sai. Comunicado formal ao frontend em Markdown, versionado na spec."

## Contexto

**CONFIRMADO** (código em `develop`, `8719706`): 37 schemas de resposta trazem UUIDs além do `id`. A maioria tem motivo: é o identificador do próprio recurso, o pai que já está na URL ou o eco de um filtro. Os casos abaixo obrigam o frontend a fazer outra chamada ou deixam a tela sem o dado:

| Resposta | Hoje | Efeito no frontend |
|---|---|---|
| Linha do tempo (`TimelineEvent`) | `user_id` | A triagem não mostra quem fez cada evento |
| Detalhe da tarefa (`TaskDetail`) | `process_id` | O resumo da mesma tarefa já traz `process` e `phase`; o detalhe traz menos |
| Códigos cegos da substância (`SampleBlindCode`) | `laboratory_id`, `laboratory_name` | Formato achatado, diferente do `laboratory` das outras respostas |
| Atribuição de perfil (`ProfileAssignmentPublic`) | `user_id`, `profile_id` | A tela precisa cruzar com outras listas |
| Trilhas de alteração (RBAC e institucional) | `actor_user_id` | A trilha não mostra quem alterou |
| Auditoria (`created_by`, `updated_by`, `deleted_by`, `assigned_by`, `accepted_by`, `revoked_by`) | UUID | O frontend valida o tipo e não exibe nada |

**CONFIRMADO**: a Spec 033 (FR-015) decidiu manter os campos de auditoria como identificadores. Esta spec revoga essa decisão.

**CONFIRMADO** (código do `pivma-front`): os validadores do frontend checam o tipo de cada campo (`typeof value.created_by !== "string"`) e descartam o item inteiro quando o tipo muda. Os services copiam os campos um a um e ignoram os novos. Três rotas do BFF (`samples`, `sample-receipt/vials`, `nonconformities`) repassam só campos de uma lista fixa. Campo novo não quebra o frontend; troca de tipo e remoção quebram.

**CONFIRMADO**: os catálogos (instituições, laboratórios, perfis, vínculos) usam o mesmo schema na listagem e nas respostas de um objeto só. A auditoria aparece em cada item da listagem, e o frontend não a usa ali.

## Clarifications

### Session 2026-12-04

Decisões do usuário, registradas em `docs/observacoes-e-pendencias.md`, seção "Referências nas respostas (Specs 053 e 054)":

- Q: A mudança sai de uma vez ou em fases? → A: Em duas fases. A fase 1 (esta spec) só acrescenta campos e marca os antigos como obsoletos. A fase 2 (Spec 054) remove os obsoletos.
- Q: Como nomear a referência de auditoria, se `created_by` já existe como UUID? → A: Na fase 1, `created_by_user: UserRef` ao lado de `created_by`. Na fase 2, `created_by` passa a ser `UserRef` e `created_by_user` sai. Vale para todo campo `*_by`.
- Q: A fase 2 mantém um alias para o frontend migrar sem quebra? → A: Não. A fase 2 sobe num deploy sincronizado com o frontend, numa data combinada. A janela de quebra está aceita.
- Q: Onde ficam as regras de schema? → A: Em três lugares. Na constituição, a regra curta (emenda 1.2.0, PR próprio). No manual, a convenção completa com as exceções (`manual/referencia/listagens-e-referencias.md`). Num teste de OpenAPI, que falha quando aparece um UUID solto fora da lista de exceções.
- Q: Como o frontend fica sabendo? → A: Por um comunicado formal em Markdown, versionado nesta spec (`comunicado-frontend.md`).
- Q: A listagem dos catálogos ganha a auditoria com nome? → A: Não. A listagem fica como está, com a auditoria marcada como obsoleta, e perde a auditoria na fase 2. As respostas de um objeto só ganham a auditoria com nome.
- Q: O alerta de tarefa ganha `target.activity_key`? → A: Não. Todo alerta de tarefa (`task_opened`) já traz `activity_key` em `params`. A chamada que o frontend faz a `GET /tasks/{id}` ao abrir o alerta também confere se a tarefa ainda está acessível. O comunicado indica `params.activity_key` ao frontend. Decisão da equipe de backend em 2026-12-04, ao detalhar a spec.
- Q: O que fica fora desta spec? → A: Compressão das respostas, consultas por item na listagem de processos, enums em texto livre, objetos sem schema (`dict[str, Any]`) e paginação em memória. Os IDs de `EvaluationAssignmentPublic`, `ProcessInstanceDetail.collection_template_id`, `ReferenceImpactVersion.definition_id` e `criterion_id` ficam como exceções registradas, para uma spec futura.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Autor na linha do tempo (Priority: P1)

Quem conduz a triagem abre a linha do tempo do processo e vê o nome de quem registrou cada evento, sem outra chamada. O autor que a pessoa não pode ver continua oculto.

**Why this priority**: É o caso em que o identificador solto tira informação da tela hoje. A triagem decide com base no histórico.

**Independent Test**: Como responsável pela triagem, ler a linha do tempo de um processo com eventos de proponente e de triagem e conferir `user.full_name` em cada evento.

**Acceptance Scenarios**:

1. **Given** um evento registrado por uma pessoa que o usuário pode ver, **When** o usuário lê a linha do tempo, **Then** o evento traz `user` com `id`, `username` e `full_name`, e `user_id` igual a `user.id`.
2. **Given** um evento cujo autor o usuário não pode ver (autor cego ou triagem sem `triage.review`), **When** o usuário lê a linha do tempo, **Then** `user` e `user_id` vêm nulos.
3. **Given** um evento do sistema, sem autor, **When** o usuário lê a linha do tempo, **Then** `user` e `user_id` vêm nulos.

---

### User Story 2 - Detalhe da tarefa com processo e etapa (Priority: P1)

O usuário abre uma tarefa e vê o processo e a etapa no mesmo formato do resumo da tarefa, sem buscar o processo à parte.

**Why this priority**: O detalhe traz menos que o resumo da mesma tarefa, e o frontend precisa de outra chamada para mostrar o código e o título do processo.

**Independent Test**: Abrir uma tarefa visível e conferir `process` e `phase` iguais aos do item correspondente em `GET /tasks`.

**Acceptance Scenarios**:

1. **Given** uma tarefa visível ao usuário, **When** ele abre o detalhe, **Then** a resposta traz `process` (`id`, `code`, `title`) e `phase` (`key`, `order`), e `process_id` igual a `process.id`.
2. **Given** a mesma tarefa em `GET /tasks`, **When** o usuário compara, **Then** `process` e `phase` são iguais nas duas respostas.

---

### User Story 3 - Auditoria com nome no detalhe, listagem enxuta (Priority: P2)

A administração abre um laboratório, uma instituição, um perfil, um vínculo ou um template de coleta e vê quem criou, alterou e excluiu, com nome. Nas trilhas de alteração, vê quem fez cada mudança. Nos convites e designações do processo, vê quem convidou, aceitou, revogou e designou. As listagens dos catálogos não crescem.

**Why this priority**: Completa a regra de resumo e detalhe. Nenhuma tela depende disso hoje, mas a fase 2 depende de o frontend migrar antes.

**Independent Test**: Criar um laboratório, abri-lo pelo identificador e conferir `created_by_user`; listar os laboratórios e conferir que o item não traz `created_by_user`.

**Acceptance Scenarios**:

1. **Given** uma instituição, um laboratório ou um template de coleta, **When** a administração o abre pelo identificador, cria ou altera, **Then** a resposta traz `created_by_user`, `updated_by_user` e `deleted_by_user` (nulos quando o campo `*_by` for nulo), e cada `*_by` igual ao `id` da referência.
2. **Given** um perfil ou um vínculo, **When** a administração o cria ou altera, **Then** a resposta traz as mesmas referências de auditoria.
3. **Given** a listagem de qualquer desses catálogos, **When** a administração a consulta, **Then** os itens não trazem `*_by_user`, e os `*_by` continuam presentes.
4. **Given** uma atribuição de perfil, **When** a administração a cria, **Then** a resposta traz `user`, `profile`, `created_by_user` e `deleted_by_user`, além dos campos antigos.
5. **Given** as trilhas de alteração do RBAC e do catálogo institucional, **When** a administração as consulta, **Then** cada item traz `actor` (nulo quando `actor_user_id` for nulo).
6. **Given** um convite, **When** quem gere os convites o lista, cria, reenvia ou revoga, **Then** a resposta traz `created_by_user`, `accepted_by_user` e `revoked_by_user`.
7. **Given** uma designação, **When** quem pode vê-la lista ou cria designações, **Then** a resposta traz `assigned_by_user`.

---

### User Story 4 - Laboratório do código cego como referência (Priority: P2)

O Grupo de Seleção de Amostras vê, em cada código cego da substância, o laboratório no mesmo formato das outras respostas.

**Why this priority**: Remove o último formato achatado de laboratório. A tela já funciona com o formato atual.

**Independent Test**: Como Grupo de Seleção, ler as substâncias de um processo com códigos gerados e conferir `blind_codes[].laboratory`.

**Acceptance Scenarios**:

1. **Given** uma substância com códigos cegos, **When** quem pode ver as substâncias as lê, **Then** cada código traz `laboratory` (`id`, `name`, `active`, `institution`), `laboratory_id` igual a `laboratory.id` e `laboratory_name` igual a `laboratory.name`.

---

### User Story 5 - Regras e transição documentadas (Priority: P3)

Quem mantém a API encontra a convenção de schemas num lugar só. Quem desenvolve o frontend vê no OpenAPI quais campos vão sair e recebe um comunicado com o que trocar e quando. Um teste impede que um UUID solto novo entre sem justificativa.

**Why this priority**: Garante que a fase 2 aconteça e que a regra não se perca, mas não muda nenhuma resposta.

**Independent Test**: Acrescentar a um schema de resposta um UUID fora da lista de exceções e conferir que o teste de convenção falha.

**Acceptance Scenarios**:

1. **Given** o OpenAPI da API, **When** alguém o consulta, **Then** cada campo obsoleto aparece com `deprecated: true` e uma descrição que indica o substituto e a Spec 054.
2. **Given** um schema de resposta com um UUID diferente de `id`, fora da lista de exceções e não marcado como obsoleto, **When** a suíte roda, **Then** o teste de convenção falha e indica o schema e o campo.
3. **Given** o manual, **When** alguém procura a convenção, **Then** encontra resumo × detalhe, referência × identificador com as exceções, os nomes dos campos, a política de deprecação e a lista de campos obsoletos.
4. **Given** o comunicado ao frontend, **When** a equipe o lê, **Then** encontra cada campo obsoleto com o substituto, o lugar onde o frontend o usa, o que fazer agora e o que muda no deploy da fase 2.

---

### Edge Cases

- Pessoa desativada ou excluída logicamente: a referência aparece com os dados dela, como nas outras referências.
- Campo de auditoria nulo (registro criado pelo sistema ou nunca alterado): `*_by_user` vem nulo.
- Autor oculto na linha do tempo: `user` segue a mesma regra de `user_id`, sem exceção.
- Convite ainda não aceito ou não revogado: `accepted_by_user` e `revoked_by_user` vêm nulos.
- Página com muitos itens: as referências de uma resposta saem em uma consulta por tipo, sem uma consulta por item.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: `TimelineEvent` DEVE trazer `user: UserRef | null`, preenchido exatamente quando `user_id` for preenchido.
- **FR-002**: `TaskDetail` DEVE trazer `process: ProcessRef` e `phase: PhaseRef`, com os mesmos valores do resumo da tarefa.
- **FR-003**: `SampleBlindCode` DEVE trazer `laboratory: LaboratoryRef`.
- **FR-004**: `ProfileAssignmentPublic` DEVE trazer `user: UserRef`, `profile: ProfileRef`, `created_by_user` e `deleted_by_user`.
- **FR-005**: `RbacChangePublic` e `InstitutionalChangePublic` DEVEM trazer `actor: UserRef | null`.
- **FR-006**: `ParticipantAssignmentPublic` DEVE trazer `assigned_by_user: UserRef | null`.
- **FR-007**: `InvitePublic` e `InviteCreatedResponse` DEVEM trazer `created_by_user`, `accepted_by_user` e `revoked_by_user`.
- **FR-008**: As respostas de um objeto só de instituição, laboratório, perfil, vínculo e template de coleta DEVEM trazer `created_by_user`, `updated_by_user` e `deleted_by_user` quando o objeto tiver o `*_by` correspondente.
- **FR-009**: Os itens das listagens desses catálogos NÃO DEVEM trazer `*_by_user`. Convites e designações, que não têm consulta por id, mantêm a auditoria no item da listagem.
- **FR-010**: Todo campo substituído DEVE continuar na resposta com o mesmo valor de hoje e DEVE aparecer no OpenAPI como `deprecated`, com descrição que cita o substituto e a Spec 054.
- **FR-011**: Toda referência DEVE seguir o formato fixo das referências da Spec 033. `UserRef` NUNCA traz e-mail.
- **FR-012**: As referências de uma resposta DEVEM ser carregadas em lote, uma consulta por tipo, sem consulta por item.
- **FR-013**: O cegamento e a visibilidade de autores NÃO DEVEM mudar: uma referência só aparece onde o identificador correspondente já aparece.
- **FR-014**: Um teste de convenção DEVE falhar quando um schema de resposta trouxer UUID diferente de `id` fora da lista de exceções e sem `deprecated`, ou quando um item de listagem trouxer `*_by` sem `deprecated`.
- **FR-015**: O manual DEVE trazer a convenção de schemas, as exceções e a lista de campos obsoletos, num lugar só.
- **FR-016**: A spec DEVE trazer o comunicado formal ao frontend (`comunicado-frontend.md`).

### Key Entities

- **Referência resumida**: objeto pequeno de formato fixo por tipo (`UserRef`, `ProfileRef`, `LaboratoryRef`, `ProcessRef`, `PhaseRef`), definido na Spec 033.
- **Campo obsoleto**: campo que continua na resposta com o valor atual, marcado `deprecated`, com substituto e spec de remoção.
- **Exceção**: UUID que continua solto por motivo registrado: o próprio recurso, o pai que já está na URL, o eco de filtro, o escopo de acesso, o alvo polimórfico ou uma dívida registrada.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Nenhuma resposta existente perde campo ou muda o tipo de um campo. Os testes de contrato atuais passam sem alteração nas asserções sobre os campos antigos.
- **SC-002**: O detalhe da tarefa traz o processo e a etapa com os mesmos valores do resumo, para toda tarefa visível.
- **SC-003**: O teste de convenção cobre todos os schemas de resposta e falha com um UUID novo não justificado.
- **SC-004**: O tamanho dos itens das listagens dos catálogos não muda.
- **SC-005**: Todos os campos que a Spec 054 vai remover aparecem como `deprecated` no OpenAPI e na lista do manual, e a lista do comunicado é a mesma.

## Assumptions

- O nome de quem designou um cargo, convidou, aceitou ou revogou pode aparecer para quem já vê o identificador. Quem designa e convida são cargos de coordenação (Admin, BraCVAM, Grupo Gestor), que o andamento já mostra a todos os cargos do processo (Spec 048). Quem aceita é a própria pessoa convidada.
- As trilhas de alteração e as respostas dos catálogos são vistas só pela administração, que já tem acesso ao diretório de usuários.
- A emenda constitucional 1.2.0 sai em PR próprio (`docs/constitution-1.2.0`) antes desta spec.

## Fase seguinte (Spec 054)

A Spec 054 é aberta quando o frontend confirmar a migração e houver data para o deploy conjunto. Ela:

- remove os campos `*_id` e os achatados marcados como obsoletos;
- remove `*_by` dos itens de listagem dos catálogos;
- faz `*_by` virar `UserRef` nas respostas de um objeto só, nos convites, nas designações e nas atribuições de perfil, e remove `*_by_user`;
- reduz a lista de exceções do teste de convenção e esvazia a lista de campos obsoletos do manual.
