# Feature Specification: Governança da Fase 2 com o Grupo Gestor

**Feature Branch**: `feat/050-group-manager-governance` (sobre `develop`, em `06922eb`)

**Created**: 2026-11-29

**Status**: Implemented

**Input**: User description: "Spec 050: governança da Fase 2 com o Grupo Gestor. (1) As oito designações de cargo da Fase 2 abrem juntas quando a triagem aprova (todas dependem só de triage_evaluation). (2) A partir da designação do Grupo Gestor, o Grupo Gestor faz o que o BraCVAM faz: designa, convida, reenvia, revoga e conclui os seis cargos (Grupo de Seleção de Amostras, Laboratório Líder, Laboratórios Participantes, Estatístico, Colaboradores, Comitê ADHOC) e decide a homologação da estrutura. Patrocinador e Grupo Gestor continuam só com o BraCVAM. O Grupo Gestor vê todos os participantes, como o BraCVAM. (3) Definição e Preparação das Amostras passa a ser editada por BraCVAM + Grupo de Seleção de Amostras. Processos já criados não mudam. Fora do escopo: atividades das issues #30 a #34; a #34 (deliberação final) será de BraCVAM + Grupo Gestor quando implementada."

## Contexto

**CONFIRMADO** (código em `develop`, `06922eb`): nos cinco templates, `assign_sponsor` e `assign_group_manager` dependem de `triage_evaluation`, e as outras seis atribuições de cargo dependem de `assign_group_manager`. As oito têm `access.edit: ["bracvam"]`.

**CONFIRMADO**: designar, convidar, reenviar, revogar e concluir um cargo exigem `process.participants.manage` (`can_manage_role_assignment`), que só Administrador e BraCVAM têm. A mesma regra decide quem vê todos os participantes em `GET /processes/{id}/participants` e quem vê todos os eventos de designação e convite na linha do tempo. A regra vem da decisão de 2026-11-18 em `docs/observacoes-e-pendencias.md` ("Quem designa os cargos da Fase 2"), que tirou do Grupo Gestor a designação e a visão dos participantes.

**CONFIRMADO**: `structure_approval` tem `access.edit: ["bracvam"]`, e a decisão da homologação confere só a concessão de edição da atividade (`require_activity_access`).

**CONFIRMADO**: `sample_definition` tem `access.edit: ["sample_selection_group"]`. Todas as rotas de amostras (substâncias, SDS, códigos, etiquetas e conclusão) conferem a concessão de edição da atividade. Os eventos de amostras guardam só ids e contagens, sem identidade química.

**CONFIRMADO**: a constituição 1.0.0, princípio III, restringe nome químico, CAS e SDS ao Grupo de Seleção de Amostras.

**CONFIRMADO**: as concessões de ver e editar e as dependências são copiadas para o processo na criação. Processos já criados guardam a versão do template em que nasceram.

**INFERÊNCIA**: com as concessões do template decidindo quem designa cada cargo, um processo criado antes desta versão continua com o BraCVAM como único executor das atribuições, sem migração.

## Clarifications

### Session 2026-11-29

- Q: Quais designações abrem quando a triagem aprova? → A: As oito, em paralelo. Nenhuma espera a do Grupo Gestor. Pedido do usuário em 2026-11-29.
- Q: O que o Grupo Gestor passa a fazer? → A: O que o BraCVAM faz a partir da designação do Grupo Gestor: designa, convida, reenvia, revoga e conclui os cargos Grupo de Seleção de Amostras, Laboratório Líder, Laboratórios Participantes, Estatístico, Colaboradores e Comitê ADHOC, e decide a homologação da estrutura. Patrocinador e Grupo Gestor continuam só com o BraCVAM, porque o Grupo Gestor ainda não existe quando essas designações abrem. A triagem continua só com o BraCVAM. Pedido do usuário em 2026-11-29; substitui em parte a decisão de 2026-11-18.
- Q: O Grupo Gestor vê quais participantes? → A: Todos, como o BraCVAM. Ele designa quase todos os cargos, então já sabe quem são. Escolha do usuário em 2026-11-29. Por consequência, ele também recebe todos os eventos de designação e convite na linha do tempo, que seguem a mesma regra de "quem gerencia participantes" (Spec 049).
- Q: Quem edita a Definição e Preparação das Amostras? → A: BraCVAM e Grupo de Seleção de Amostras. O Administrador continua sem acesso. Pedido do usuário em 2026-11-29.
- Q: Como fica o sigilo das substâncias na constituição? → A: A constituição passa para 1.1.0: nome químico, CAS e SDS ficam restritos ao Grupo de Seleção de Amostras e ao BraCVAM. Escolha do usuário em 2026-11-29.
- Q: Processos já criados mudam? → A: Não. A mudança vale para processos criados com a nova versão dos templates. Pedido do usuário em 2026-11-29.
- Q: E as atividades das issues #30 a #34? → A: Fora do escopo. A deliberação final (#34) será de BraCVAM e Grupo Gestor quando for implementada. Decisão do usuário em 2026-11-29, registrada em `docs/observacoes-e-pendencias.md`.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - O BraCVAM monta a equipe em paralelo (Priority: P1)

Com a triagem aprovada, o BraCVAM recebe as oito designações abertas ao mesmo tempo e pode designar o Estatístico ou os laboratórios antes do Grupo Gestor.

**Why this priority**: é a mudança de fluxo que destrava o restante. Sem ela, o Grupo Gestor vira gargalo da Fase 2.

**Independent Test**: aprovar a triagem de um processo novo e conferir, como BraCVAM, as tarefas abertas; designar o Estatístico sem ter designado o Grupo Gestor.

**Acceptance Scenarios**:

1. **Given** um processo novo com a triagem aprovada, **When** o BraCVAM consulta as tarefas do processo, **Then** as oito designações estão em andamento.
2. **Given** o Grupo Gestor ainda sem designação, **When** o BraCVAM designa o Estatístico, **Then** a designação é aceita e o Plano Estatístico abre.
3. **Given** o Grupo Gestor ainda sem designação, **When** o BraCVAM designa o Grupo de Seleção de Amostras e os Laboratórios Participantes, **Then** a Definição e Preparação das Amostras abre.

---

### User Story 2 - O Grupo Gestor compõe a equipe e homologa (Priority: P1)

Designado no processo, o Grupo Gestor vê todos os participantes, designa e convida os seis cargos que lhe cabem, conclui a correção de um cargo reaberto e decide a homologação da estrutura.

**Why this priority**: é o pedido central. Divide com o BraCVAM o trabalho de composição e aprovação.

**Independent Test**: designar um Grupo Gestor; como ele, listar participantes, designar e revogar um Estatístico, convidar um colaborador, aprovar a homologação; conferir os `403` no Patrocinador e no próprio Grupo Gestor.

**Acceptance Scenarios**:

1. **Given** um Grupo Gestor designado, **When** ele designa alguém em um dos seis cargos, **Then** a designação é criada e a atribuição fecha como quando o BraCVAM designa.
2. **Given** um Grupo Gestor designado, **When** ele revoga uma designação de um dos seis cargos, **Then** a revogação é aceita.
3. **Given** um Grupo Gestor designado, **When** ele convida, reenvia ou revoga um convite de um dos seis cargos, **Then** a ação é aceita.
4. **Given** um Grupo Gestor designado, **When** ele tenta designar, convidar ou revogar o Patrocinador ou o Grupo Gestor, **Then** recebe `403`.
5. **Given** um Grupo Gestor designado, **When** ele lista os participantes, **Then** recebe todos os participantes do processo, com o mesmo conteúdo que o BraCVAM recebe.
6. **Given** um Grupo Gestor designado, **When** ele consulta a linha do tempo, **Then** recebe os eventos de designação e convite de todos os cargos.
7. **Given** a homologação aberta, **When** o Grupo Gestor aprova, **Then** a Fase 3 abre como na aprovação do BraCVAM.
8. **Given** a homologação aberta, **When** o Grupo Gestor reprova pontos, **Then** os pontos reabrem como na reprovação do BraCVAM.
9. **Given** um cargo reaberto pela homologação, **When** o Grupo Gestor declara o cargo concluído, **Then** a atribuição conclui.
10. **Given** um Grupo Gestor com conflito de interesse vigente, **When** ele tenta designar ou decidir a homologação, **Then** recebe `403`.
11. **Given** um processo criado com a versão anterior dos templates, **When** o Grupo Gestor tenta designar um dos seis cargos ou decidir a homologação, **Then** recebe `403` ou `404`, como hoje.

---

### User Story 3 - O BraCVAM prepara as amostras com o Grupo de Seleção (Priority: P2)

O BraCVAM vê e edita substâncias, SDS, códigos cegos e etiquetas da Definição e Preparação das Amostras, e pode concluí-la, como o Grupo de Seleção de Amostras.

**Why this priority**: amplia quem trabalha nas amostras, mas o fluxo já funciona com o Grupo de Seleção sozinho.

**Independent Test**: abrir a definição de amostras de um processo novo; como BraCVAM, cadastrar uma substância, enviar a SDS, gerar códigos e concluir; conferir o `403` do Administrador e o `404` do Grupo Gestor.

**Acceptance Scenarios**:

1. **Given** a definição de amostras aberta, **When** o BraCVAM cadastra uma substância e consulta a lista, **Then** recebe a substância com nome químico e CAS.
2. **Given** uma substância com SDS, **When** o BraCVAM baixa a SDS, **Then** recebe o arquivo.
3. **Given** a definição pronta, **When** o BraCVAM conclui, **Then** a atividade conclui como na conclusão do Grupo de Seleção.
4. **Given** a definição de amostras aberta, **When** o Administrador acessa qualquer rota de amostras, **Then** recebe `403`, como hoje; o Grupo Gestor recebe `404`.
5. **Given** um processo criado com a versão anterior dos templates, **When** o BraCVAM acessa as rotas de amostras, **Then** recebe `403`, como hoje.

### Edge Cases

- O Grupo Gestor é revogado: perde a designação, os convites e a visão de todos os participantes no mesmo instante, porque a checagem é feita a cada requisição.
- O BraCVAM e o Grupo Gestor agem ao mesmo tempo na mesma atribuição ou na homologação: vale a trava atual; a segunda decisão encontra a execução concluída.
- Os cargos `study_manager`, `peer_reviewer` e `regulatory_observer` não têm atividade de atribuição: só quem tem `process.participants.manage` os designa.
- A homologação reprovada reabre a definição de amostras: o ponto volta para BraCVAM e Grupo de Seleção de Amostras.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Nos cinco templates, as oito atividades de atribuição de cargo da Fase 2 DEVEM depender só de `triage_evaluation`.
- **FR-002**: As atribuições dos seis cargos (Grupo de Seleção de Amostras, Laboratório Líder, Laboratórios Participantes, Estatístico, Colaboradores, Comitê ADHOC) DEVEM conceder edição a BraCVAM e Grupo Gestor. As do Patrocinador e do Grupo Gestor continuam só com o BraCVAM.
- **FR-003**: Designar, revogar, convidar, reenviar e revogar convite e concluir um cargo DEVEM ser permitidos a quem tem `process.participants.manage` ou a quem tem, no processo, um cargo com edição na atividade de atribuição daquele cargo e sem conflito de interesse vigente.
- **FR-004**: Quem tem cargo com edição em alguma atividade de atribuição do processo DEVE ver todos os participantes e todos os eventos de designação e convite, como quem tem `process.participants.manage`.
- **FR-005**: `structure_approval` DEVE conceder edição a BraCVAM e Grupo Gestor.
- **FR-006**: `sample_definition` DEVE conceder edição a BraCVAM e Grupo de Seleção de Amostras. Nas rotas de amostras, o Administrador continua recebendo `403` e os demais cargos, `404`.
- **FR-007**: Processos criados com versões anteriores dos templates NÃO DEVEM mudar.
- **FR-008**: A constituição DEVE passar para 1.1.0, com o sigilo das substâncias estendido ao BraCVAM.
- **FR-009**: O manual DEVE descrever as novas regras, e `docs/observacoes-e-pendencias.md` DEVE registrar a decisão e a decisão sobre a #34.

### Key Entities

- **Concessão de atividade**: cargos que veem e editam cada atividade, copiados do template para o processo. Passa a decidir também quem gerencia cada cargo.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Num processo novo, as oito designações ficam disponíveis no mesmo momento em que a triagem é aprovada.
- **SC-002**: O Grupo Gestor completa a composição dos seis cargos e a homologação sem nenhuma ação do BraCVAM depois da própria designação.
- **SC-003**: Nenhuma rota entrega nome químico, CAS ou SDS a quem não é BraCVAM nem Grupo de Seleção de Amostras.
- **SC-004**: Processos criados antes da mudança respondem às mesmas ações com os mesmos resultados de antes.

## Assumptions

- A regra de quem gerencia cada cargo sai das concessões de edição da atividade de atribuição, para que processos antigos fiquem como estavam sem migração.
- O Grupo Gestor não ganha permissão global nova: o acesso vale só no processo em que ele está designado.
- O andamento do processo (`/progress`) e o `/tasks` seguem as concessões de cada atividade, sem regra nova.
