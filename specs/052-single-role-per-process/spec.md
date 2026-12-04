# Feature Specification: Um cargo por pessoa em cada processo

**Feature Branch**: `feat/052-single-role-per-process` (empilhada em `feat/051-access-matrix`, PR #90, em `92cf3c8`)

**Created**: 2026-12-02

**Status**: Draft

**Input**: User description: "Resolver a issue #85 numa branch empilhada sobre a #90. Evitar contradições, quebras, complexidade e abstrações desnecessárias, débitos e lacunas técnicas."

## Contexto

**CONFIRMADO** (código em `feat/051-access-matrix`, `92cf3c8`):

| Ponto | Comportamento atual |
|---|---|
| Banco | O índice único parcial `uq_assignments_active` (`Assignment`, `src/pivma/core/database/models.py`) cobre (processo, usuário, cargo) com `revoked_at` e `deleted_at` nulos. Ele barra a mesma designação ativa repetida e aceita cargos diferentes para a mesma pessoa. |
| Designação | `create_assignment` (`src/pivma/core/participant_service.py`) confere usuário ativo e vínculo laboratorial e traduz qualquer violação do índice em `409 duplicate`. A designação direta (`POST /processes/{id}/participants`, com `user_id` obrigatório) e o aceite de convite (`POST /invites/{token}/accept`) passam por ela. |
| Aviso da designação | A designação direta gera só o alert `assignment_created` dentro da plataforma (Spec 047). Nenhum e-mail sai. |
| Busca de pessoas | `GET /users` exige `users.read`, que só Admin e BraCVAM têm. O Grupo Gestor designa seis cargos (Spec 050) e não tem como descobrir o `user_id` de uma pessoa: na prática, convida pelo e-mail, mesmo quem já tem conta. |
| Convites | `create_invite` (`src/pivma/core/invite_service.py`) não consulta usuários. O convidado sem conta cria a conta com o e-mail do convite e aceita; o convidado com conta só entra e aceita. A resposta da criação (`InviteCreatedResponse`) já traz `status` (`pending`, `accepted`, `revoked`), `accepted_by` e `accepted_at`, e o front já lista convites aceitos. |
| E-mails | `enqueue_notification` (`src/pivma/notifications/service.py`) grava o envio com o objeto de origem (`subject`) e o processo, e o worker gera `NOTIFICATION_SENT`, `NOTIFICATION_FAILED` e `NOTIFICATION_CANCELLED` na linha do tempo. Sem e-mail configurado, os avisos de recebimento de amostras são pulados e a ação segue (Spec 040, R7). A linha do tempo mostra os `NOTIFICATION_*` de convite só a quem gere participantes (Spec 049). |
| Criação do processo | `instantiate_process` designa o criador como `proponent`. Depois disso, Admin ou BraCVAM podem dar a ele outro cargo no mesmo processo. |
| Cargos efetivos | `user_cargos` (`src/pivma/core/authorization.py`) devolve as designações ativas e efetivas no processo mais os cargos globais do perfil (`admin`, `bracvam`). A matriz da Spec 051 aplica a união das concessões desse conjunto. |
| Alerts | `participant_user_ids` (`src/pivma/core/alert_service.py`) exclui cargos por designação. Quem é `proponent` e `group_manager` recebe o alert de desistência que `return_review_service` tira do proponente. |
| Contratos de leitura | `GET /auth/me` (`access.scopes[].roles`) e `GET /users/{id}/process-roles` (`data[].roles`) trazem listas de cargos por processo. |

**CONFIRMADO**: as decisões 5 da Spec 048 e 4 da Spec 049 mantiveram a união das concessões e deixaram o acúmulo de cargos para a issue #85. A Spec 051 repete a regra "até a issue #85".

**CONFIRMADO**: a reexecução de uma atribuição de cargo não fecha sozinha na designação nem na revogação. Quem gere o cargo declara a conclusão (`docs/observacoes-e-pendencias.md`, decisão 5 da seção da homologação). A primeira execução fecha na designação ou na revogação quando o cargo fica com alguém e sem convite pendente.

**INFERÊNCIA**: com um cargo de processo por pessoa, a união das concessões só junta um cargo de processo aos cargos globais. Admin e BraCVAM já veem tudo pela matriz, então a união deixa de abrir brecha na revisão cega (RF050) e na exclusão de destinatários dos alerts.

## Clarifications

### Session 2026-12-02

- Q: Quantos cargos uma pessoa pode ter no mesmo processo? → A: No máximo um cargo ativo. Os cargos globais `admin` e `bracvam` vêm do perfil, não de designação, e ficam fora da regra. Decisão registrada na issue #85 e aprovada pelo usuário em 2026-12-02.
- Q: O que a migração faz com uma base que já tem acúmulo? → A: Falha e lista os conflitos, sem sanear. O banco do deploy de dev é descartável e a produção começa vazia. Decisão do usuário em 2026-12-02.
- Q: Que erro a regra devolve? → A: `409 role_already_held`, com uma mensagem que nomeia o cargo que a pessoa já ocupa. O código substitui o `409 duplicate` da designação, porque a mesma designação repetida é um caso da regra. Decisão da issue #85.
- Q: Uma designação ativa e não efetiva conta como cargo ocupado? → A: Conta. A regra usa o mesmo filtro do índice (`revoked_at` e `deleted_at` nulos), sem olhar a efetividade. Para dar outro cargo, quem gere revoga a designação atual. Decisão da equipe de backend em 2026-12-02: a efetividade muda sem ação de ninguém (vínculo laboratorial vencido, usuário desativado) e não pode liberar um segundo cargo que voltaria a acumular quando ela voltasse.
- Q: A designação direta avisa a pessoa? → A: Sim, nos dois canais. Quem gere o cargo escolhe a conta, e a pessoa recebe um e-mail com o cargo e o processo e o alert `assignment_created` que já existe na plataforma. O convite convertido em designação avisa pelos mesmos dois canais. Decisão do usuário em 2026-12-02: todo aviso por e-mail ao usuário acompanha um alert na plataforma.
- Q: O que acontece com o convite para o e-mail de uma conta ativa? → A: Vira designação direta da conta, como no GitHub, onde convidar quem já tem conta o coloca no lugar certo sem criar outra conta. A rota e o formato da resposta não mudam: o convite já volta `accepted`, com `accepted_by` apontando a conta, e esse é o aviso a quem convidou. A pessoa recebe o e-mail da designação no lugar do e-mail do convite. Decisão do usuário em 2026-12-02, com o pedido de não quebrar o front nem exigir muita mudança. Substitui o item 4 da issue #85, que pedia avaliar a recusa.
- Q: Por que não recusar o convite com um erro e designar por outra rota? → A: Porque o Grupo Gestor não tem `users.read` e só conhece o e-mail. A recusa exigiria uma rota nova de designação por e-mail e mudança na tela do front. Convertendo no backend, a tela atual de convite continua servindo. Decisão da equipe de backend em 2026-12-02.
- Q: O convite convertido revela algo a quem convidou? → A: Revela que o e-mail tem conta e o id dela, e, quando a pessoa já ocupa um cargo no processo, qual cargo (`409 role_already_held`). Só chega a quem pode designar o cargo (Admin, BraCVAM e Grupo Gestor sem conflito de interesse vigente), que já vê todos os participantes do processo (Spec 050). Nome e e-mail continuam fora das respostas de participante. Decisão do usuário em 2026-12-02 (o aviso pedido), com o limite definido pela equipe de backend.
- Q: O reenvio de um convite pendente cujo e-mail ganhou conta depois muda? → A: Não. O convite foi criado para quem não tinha conta e continua aceitável pelo fluxo de hoje; o aceite segue a regra do cargo. Decisão da equipe de backend em 2026-12-02, para não mexer em mais um caminho.
- Q: Quando o e-mail da designação sai? → A: Na designação direta de outra pessoa e no convite convertido em designação, com o e-mail configurado. Não sai no aceite de convite (a própria pessoa agiu), na designação do proponente ao criar o processo nem quando alguém designa a si mesmo, como o alert da Spec 047 (decisão 6). Sem e-mail configurado, a designação segue sem envio. A revogação cancela o envio ainda pendente da designação. Decisão da equipe de backend em 2026-12-02.
- Q: Quem vê na linha do tempo os eventos do e-mail da designação? → A: Só quem gere participantes, como os eventos do e-mail de convite. Decisão da equipe de backend em 2026-12-02.
- Q: Os contratos de `/auth/me` e de `/users/{id}/process-roles` mudam de formato? → A: Não. `roles` continua lista. Em cada processo, a lista de cargos ativos passa a ter no máximo um item. A listagem de cargos revogados continua podendo ter vários por processo. Decisão da equipe de backend em 2026-12-02, para não quebrar o front.
- Q: O código de união das concessões, de exclusão de destinatários e de deduplicação de alerts muda? → A: Não. Ele continua correto com um cargo de processo mais os cargos globais. Só o texto do manual que descreve o acúmulo muda. Decisão da equipe de backend em 2026-12-02.
- Q: Como se troca o cargo de alguém? → A: Quem gere os dois cargos revoga a designação atual e designa (ou convida) no cargo novo, nessa ordem. Nenhuma rota nova. A ordem livre da decisão 5 da homologação continua valendo para trocar a pessoa de um cargo; para trocar o cargo de uma pessoa, a revogação vem antes. Decisão da equipe de backend em 2026-12-02.

### Session 2026-12-03

- Q: O cadastro comprova que a pessoa é dona do e-mail? → A: Não. `POST /users` é público e ativa a conta com o e-mail informado, sem confirmação. Quem cadastrasse o e-mail de outra pessoa ganharia o cargo no momento do convite, sem o token. A designação imediata (FR-019) passa a exigir a posse do e-mail comprovada (FR-033). Achado da revisão da PR, decisão do usuário em 2026-12-03.
- Q: Como fica a comprovação enquanto não há canal? → A: Como um ponto único no código (`pivma.core.contact_verification`) que hoje responde que nenhuma conta comprovou. O convite para quem tem conta segue o fluxo pendente, e o aceite pelo link serve de prova. SMTP, WhatsApp e Telegram estão em análise, sem garantia de adoção: quem adotar um canal troca o corpo da função; quem desistir apaga o módulo e o ramo da conversão. Decisão do usuário em 2026-12-03.
- Q: O e-mail com nome de exibição (`Maria <maria@x.org>`) é aceito? → A: Não. O validador aceitava essa forma e gravava a string inteira, que nunca batia com o e-mail da conta no convite nem no login. Os quatro campos de e-mail (cadastro, edição, recuperação de senha e convite) respondem `422`. Achado da revisão da PR, decisão do usuário em 2026-12-03.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Designar recusa o segundo cargo (Priority: P1)

O BraCVAM, o Administrador ou o Grupo Gestor tenta designar a um usuário um cargo num processo onde esse usuário já tem cargo ativo. A API recusa, diz qual cargo ele já ocupa e não grava nada.

**Why this priority**: é o bug da issue. O acúmulo dá ao proponente as atividades e as identidades do avaliador cego e quebra a revisão cega do RF050.

**Independent Test**: criar um processo, designar um usuário como `sponsor` e tentar designá-lo como `statistician` no mesmo processo; conferir o `409 role_already_held` e que participantes, linha do tempo, alerts e e-mails não mudaram.

**Acceptance Scenarios**:

1. **Given** um usuário com cargo ativo no processo, **When** quem gere outro cargo o designa nesse cargo, **Then** a API responde `409 role_already_held`, a mensagem nomeia o cargo atual, e nenhuma designação, evento `PARTICIPANT_ASSIGNED`, alert ou e-mail é gravado.
2. **Given** o criador do processo, designado como `proponent`, **When** Admin ou BraCVAM o designam em qualquer outro cargo, **Then** a API responde `409 role_already_held`.
3. **Given** um usuário com designação ativa num cargo, **When** alguém o designa de novo no mesmo cargo, **Then** a API responde `409 role_already_held` (antes, `409 duplicate`).
4. **Given** um usuário designado como `participating_laboratory` pelo laboratório A, **When** alguém o designa como `participating_laboratory` ou `lead_laboratory` pelo laboratório B, ou pelo mesmo laboratório A, **Then** a API responde `409 role_already_held`.
5. **Given** um usuário com cargo ativo e não efetivo (vínculo laboratorial vencido), **When** alguém o designa em outro cargo, **Then** a API responde `409 role_already_held`.
6. **Given** um usuário com cargo ativo no processo P1, **When** alguém o designa em outro cargo no processo P2, **Then** a designação é criada (`201`).
7. **Given** um usuário com perfil BraCVAM ou Administrador e sem designação no processo, **When** alguém o designa num cargo de processo, **Then** a designação é criada (`201`).
8. **Given** duas designações simultâneas do mesmo usuário no mesmo processo, em cargos diferentes, **When** as duas chegam juntas, **Then** uma responde `201` e a outra `409 role_already_held`, a mensagem nomeia o cargo que venceu, e o processo fica com uma só designação ativa e um só e-mail de designação para o usuário.

---

### User Story 2 - Quem já tem conta é designado e avisado por e-mail (Priority: P1)

O BraCVAM ou o Grupo Gestor coloca no processo uma pessoa que já tem conta. Pela designação direta, ele escolhe a conta. Pela tela de convite, ele informa o e-mail, e o backend reconhece a conta e a designa na hora quando ela comprovou a posse do e-mail (FR-033); sem essa prova, que hoje nenhuma conta tem, o convite segue pendente até o aceite pelo link. Nos dois casos, a pessoa recebe um e-mail com o cargo e o processo, e quem designou vê que ela já está no processo.

**Why this priority**: sem isso, o convite para quem tem conta fica pendente à espera de um aceite que a pessoa não tem motivo para fazer, e o Grupo Gestor, que não lista usuários, não tem outro caminho para designá-la.

**Independent Test**: com o e-mail configurado, o Grupo Gestor convida como `statistician` o e-mail de uma conta existente. Sem a posse do e-mail comprovada (hoje), conferir o convite `pending` e o aceite pelo link; com a posse comprovada, conferir o `201` com `status` `accepted` e `accepted_by` igual à conta, a designação ativa, o envio para o e-mail da conta e o alert, e nenhum envio de convite.

**Acceptance Scenarios**:

1. **Given** o e-mail configurado, **When** quem gere o cargo designa outra pessoa pela designação direta, **Then** a pessoa recebe o alert `assignment_created` na plataforma e um envio para o e-mail da conta designada é registrado com o cargo, o código e o título do processo e, nos cargos de laboratório, o laboratório, sem o nome de quem designou e sem link.
2. **Given** o e-mail não configurado, **When** quem gere designa alguém, **Then** a designação é criada como hoje, com o alert `assignment_created`, sem envio e sem erro.
3. **Given** o Admin ou o BraCVAM designando a si mesmo, uma pessoa aceitando um convite ou a criação de um processo, **When** a designação é criada, **Then** nenhum e-mail de designação sai e o alert segue a regra atual (quem fez a ação não recebe alert).
4. **Given** uma designação com envio ainda pendente, **When** quem gere a revoga, **Then** o envio é cancelado e a linha do tempo registra `NOTIFICATION_CANCELLED`.
5. **Given** uma conta ativa sem cargo no processo e com a posse do e-mail comprovada (FR-033), **When** quem gere o cargo cria um convite para o e-mail dela (maiúsculas e minúsculas indiferentes), em qualquer canal, **Then** a API responde `201` no formato de hoje, com `status` `accepted`, `accepted_by` igual à conta e `accepted_at` preenchido; a conta fica designada no cargo; a pessoa recebe o alert `assignment_created` e o e-mail da designação do cenário 1; e nenhum e-mail de convite é registrado.
6. **Given** o convite convertido do cenário 5, **When** alguém abre o link do `token` da resposta, **Then** a pré-visualização (`GET /invites/{token}`) responde `404`, como para todo convite não pendente, e o aceite responde `409 invite_not_pending`.
7. **Given** uma conta ativa que já ocupa um cargo no processo, **When** quem gere outro cargo a convida, **Then** a API responde `409 role_already_held` e nenhum convite, designação, evento ou envio é gravado.
8. **Given** uma conta ativa sem vínculo vigente com o laboratório do convite, **When** quem gere a convida para um cargo de laboratório, **Then** a API responde o `409` atual da designação sem vínculo, e nada é gravado.
9. **Given** um e-mail sem conta ativa (inexistente ou de conta desativada), **When** quem gere o convida, **Then** o convite é criado `pending` como hoje.
10. **Given** a primeira execução da atribuição do cargo, sem outro convite pendente, **When** o convite é convertido, **Then** a atribuição fecha como numa designação direta.
11. **Given** um participante que não gere participantes, **When** ele lê a linha do tempo, **Then** não vê os eventos do e-mail de designação de ninguém, nem o do próprio, e não vê os eventos do convite convertido.
12. **Given** uma conta ativa sem a posse do e-mail comprovada, que hoje é toda conta, **When** quem gere o cargo a convida, **Then** o convite é criado `pending` como para quem não tem conta, sem designação, alert ou e-mail de designação e sem revelar se ela já ocupa um cargo; a conta só ganha o cargo ao aceitar pelo link.

---

### User Story 3 - Aceitar o convite recusa o segundo cargo (Priority: P1)

Uma pessoa recebe convites para dois cargos do mesmo processo, ou ganha um cargo por designação depois de convidada. Ela aceita um convite e tenta aceitar o outro. A API recusa, diz qual cargo ela já ocupa, e o convite continua pendente para quem o gere decidir.

**Why this priority**: o aceite é o segundo caminho que cria designação. Sem a regra nele, o acúmulo continua possível.

**Independent Test**: criar dois convites para o mesmo e-mail sem conta, em cargos diferentes; criar a conta, aceitar o primeiro e depois o segundo; conferir o `409 role_already_held`, o segundo convite `pending` e a ausência de um segundo `INVITE_ACCEPTED`.

**Acceptance Scenarios**:

1. **Given** um usuário com cargo ativo no processo e um convite pendente para outro cargo do mesmo processo com o e-mail dele, **When** ele aceita, **Then** a API responde `409 role_already_held`, o convite continua `pending`, nenhuma designação, evento (`PARTICIPANT_ASSIGNED`, `INVITE_ACCEPTED`) ou alert é gravado, e o envio de e-mail pendente do convite não é cancelado.
2. **Given** o convite recusado do cenário 1, **When** quem gere o cargo o revoga, **Then** a revogação segue a regra atual e a atribuição desse cargo fecha se cumprir as condições de hoje.
3. **Given** um convite revogado, aceito ou expirado, **When** a pessoa tenta aceitar, **Then** a API responde com o erro atual do convite (`invite_not_pending` ou `invite_expired`) antes de olhar os cargos dela.

---

### User Story 4 - Trocar o cargo de uma pessoa (Priority: P2)

Quem gere os dois cargos revoga a designação atual e designa a mesma pessoa no cargo novo. A troca funciona na primeira execução e na reexecução da atribuição.

**Why this priority**: com a regra, a troca de cargo deixa de ser uma designação a mais e vira revogar e designar. É preciso provar que esse caminho fica aberto.

**Independent Test**: designar um usuário como `collaborator`, revogar, designá-lo como `statistician` e conferir o `201`, o histórico com as duas designações e as atribuições dos dois cargos.

**Acceptance Scenarios**:

1. **Given** um usuário com cargo ativo, **When** quem gere os dois cargos revoga a designação e designa o usuário em outro cargo, **Then** a nova designação é criada (`201`) e o histórico (`GET .../participants/history`) mostra as duas.
2. **Given** um usuário com cargo ativo, **When** quem gere tenta designá-lo no cargo novo antes de revogar o atual, **Then** recebe `409 role_already_held`, e a revogação seguida da designação funciona.
3. **Given** a atribuição do cargo novo reaberta pela homologação, **When** quem gere revoga o cargo atual da pessoa, a designa no cargo novo e declara a conclusão, **Then** a atribuição conclui como hoje.
4. **Given** uma pessoa trocada de cargo, **When** ela consulta `GET /users/{id}/process-roles?active=false`, **Then** a designação revogada aparece; com `active=true`, só a nova.

---

### User Story 5 - A migração barra uma base com acúmulo (Priority: P2)

Quem aplica as migrações numa base que já tem pessoa com mais de um cargo ativo no mesmo processo vê a migração falhar com a lista dos conflitos. Numa base sem acúmulo, a migração troca o índice e pronto.

**Why this priority**: a regra só vale se o banco a garantir. O deploy de dev pode ter acúmulo criado antes da regra.

**Independent Test**: numa base migrada até a revisão anterior, gravar duas designações ativas do mesmo usuário no mesmo processo, rodar a migração e conferir a falha e a lista; apagar uma, rodar de novo e conferir o índice novo.

**Acceptance Scenarios**:

1. **Given** uma base com usuário em mais de um cargo ativo no mesmo processo, **When** a migração roda, **Then** ela falha antes de alterar o esquema e a mensagem lista, para cada conflito, o id do processo, o id do usuário e os cargos ativos, sem e-mail, nome ou outro dado pessoal.
2. **Given** uma base sem acúmulo, com designações revogadas ou excluídas em vários cargos para o mesmo par processo e usuário, **When** a migração roda, **Then** ela conclui e o índice único passa a cobrir (processo, usuário) com o mesmo filtro de antes.
3. **Given** a base migrada, **When** a migração é revertida, **Then** o índice volta a ser o de (processo, usuário, cargo).

---

### User Story 6 - O front e a equipe leem a regra no manual (Priority: P3)

O desenvolvedor do front e a equipe leem no manual que cada pessoa ocupa no máximo um cargo por processo, o erro novo, o e-mail da designação, o convite para quem tem conta, o caminho para trocar de cargo e o que `/auth/me` e `/users/{id}/process-roles` passam a garantir.

**Why this priority**: o front trata `409 duplicate`, usa o convite para todo mundo e exibe listas de cargos por processo. Ele precisa saber o que mudou e o que não mudou.

**Independent Test**: ler o guia de designação, a referência de erros e a explicação de autorização como o desenvolvedor do front; rodar `poe docs-build` e conferir que as páginas de designação, erros, autorização, andamento, eventos, e-mails e autenticação no front descrevem a regra, sem frase que ainda descreva o acúmulo de cargos de processo.

**Acceptance Scenarios**:

1. **Given** o manual publicado, **When** alguém procura os erros da designação e do convite, **Then** encontra `409 role_already_held` na referência de erros e no guia de designação, e `409 duplicate` deixa de citar designação.
2. **Given** o manual publicado, **When** alguém lê a explicação de autorização, o andamento ou os eventos, **Then** a união das concessões aparece só para quem combina um cargo de processo com o perfil Admin ou BraCVAM.
3. **Given** o manual publicado, **When** o desenvolvedor do front lê o guia de designação, **Then** encontra que quem já tem conta também recebe o convite `pending` e aceita pelo link enquanto a posse do e-mail não é comprovada, e que um convite criado com `status` `accepted` significaria que a pessoa já está designada, sem link a compartilhar.

### Edge Cases

- Usuário inexistente, desativado ou laboratório inválido junto com cargo já ocupado: a API devolve os erros atuais (`404`, `409 inactive_entity`), e a regra do cargo vem logo depois da checagem do usuário e antes da checagem do laboratório.
- Processo encerrado ou excluído: as rotas devolvem o `409 process_closed` atual antes de chegar à regra e à busca da conta pelo e-mail do convite.
- Quem chama não gere o cargo pedido: a rota devolve o `403 forbidden` atual antes de chegar à regra e à busca da conta. A existência da conta e o cargo ocupado nunca chegam a quem não pode designar.
- Designação excluída logicamente (`deleted_at`) ou revogada não ocupa cargo.
- Pessoa com convite pendente recebe outro cargo por designação direta: a designação é criada, e o aceite do convite responde depois `409 role_already_held`. Quem gere vê o convite pendente em `GET .../invites` e o revoga.
- Convite pendente recusado no aceite bloqueia a conclusão da atribuição do cargo dele, como qualquer convite pendente hoje, até ser revogado ou aceito.
- O proponente não tem tratamento especial: se Admin ou BraCVAM revogarem a designação dele pela rota atual, a regra geral vale para a designação seguinte.
- Pessoa com perfil BraCVAM ou Administrador e um cargo de processo: a união das concessões continua, e o perfil já libera tudo pela matriz.
- Concorrência entre a designação direta e o aceite de convite do mesmo usuário no mesmo processo: o índice deixa passar uma, a outra responde `409 role_already_held`, e o convite da que perdeu continua pendente.
- Concorrência entre a criação de um convite e a criação da conta com o mesmo e-mail: o convite pode ser criado `pending`; o aceite segue as regras de hoje e da User Story 3.
- Convite com `channel` `email` e e-mail não configurado: responde o `409 channel_unavailable` atual, antes da busca da conta, mesmo quando o e-mail tem conta.
- Já existe um convite pendente para o mesmo cargo e e-mail, e o e-mail ganhou conta com a posse comprovada depois: a criação de um novo convite converte em designação e não esbarra no índice de convites pendentes, porque o convite convertido já nasce `accepted`. O convite antigo continua pendente e bloqueia a conclusão da atribuição até ser revogado, como qualquer convite pendente.
- Envio de designação que falha no servidor de e-mail: segue as tentativas e o `NOTIFICATION_FAILED` da Spec 036. A designação continua válida.

## Requirements *(mandatory)*

### Functional Requirements

**Regra**

- **FR-001**: Uma pessoa NÃO DEVE ter mais de uma designação ativa (`revoked_at` e `deleted_at` nulos) no mesmo processo, com qualquer cargo, laboratório ou efetividade.
- **FR-002**: Os cargos globais do perfil (`admin`, `bracvam`) NÃO DEVEM contar para a regra. Quem tem um desses perfis DEVE poder receber um cargo de processo.
- **FR-003**: A mesma pessoa DEVE poder ter cargos em processos diferentes.

**Banco**

- **FR-004**: O banco DEVE garantir a regra com um índice único parcial em (processo, usuário), com o filtro do índice atual. O índice novo substitui `uq_assignments_active`.
- **FR-005**: A migração DEVE conferir, antes de alterar o esquema, se algum par (processo, usuário) tem mais de uma designação ativa. Se tiver, DEVE falhar e listar cada conflito com o id do processo, o id do usuário e os cargos ativos, sem dado pessoal. A migração NÃO DEVE revogar nem apagar designações.
- **FR-006**: A reversão da migração DEVE restaurar o índice de (processo, usuário, cargo).
- **FR-007**: A migração DEVE ter a migração da Spec 051 (`f3b5d7e9a1c4`) como antecessora e deixar uma única head.

**Designação**

- **FR-008**: A criação de designação DEVE recusar com `409 role_already_held` quando a pessoa já tem designação ativa no processo. A mensagem DEVE nomear o cargo ativo pela chave gravada no banco, como em "O usuário já tem o cargo sponsor neste processo.", sem repetir outro valor enviado.
- **FR-009**: A conferência da FR-008 DEVE acontecer depois das checagens do usuário (existência e conta ativa) e antes das checagens do laboratório. As checagens anteriores (permissão, processo encerrado) continuam como estão.
- **FR-010**: Quando duas criações simultâneas violarem o índice, a que perder DEVE responder `409 role_already_held`, com a mensagem da FR-008 nomeando o cargo da designação que venceu. Se essa designação já tiver sido revogada quando a perdedora consultar, a mensagem DEVE dizer que a pessoa já tem um cargo no processo, sem nomeá-lo.
- **FR-011**: Uma criação recusada NÃO DEVE gravar designação, evento na linha do tempo, alert, envio de e-mail nem mudança de situação de atividade.
- **FR-012**: A designação NÃO DEVE responder mais `409 duplicate`. Os demais usos de `duplicate` (perfis, vínculos, convites, nomes) continuam.

**E-mail da designação**

- **FR-013**: Todo aviso de designação DEVE sair nos dois canais: o alert `assignment_created` na plataforma, que a designação já gera, e o e-mail da FR-014. Os dois DEVEM seguir as mesmas exclusões (FR-015), salvo o e-mail não configurado, que corta só o e-mail (FR-016). O convite convertido (FR-019) DEVE gerar os dois, como a designação direta.
- **FR-014**: Com o e-mail configurado, a designação direta de outra pessoa e o convite convertido (FR-019) DEVEM registrar um envio para o e-mail da conta designada, com o cargo, o código e o título do processo e, nos cargos de laboratório, o nome do laboratório. O e-mail NÃO DEVE trazer quem designou nem link.
- **FR-015**: O envio NÃO DEVE sair no aceite de convite, na designação do proponente pela criação do processo nem quando quem designa é a própria pessoa designada.
- **FR-016**: Sem e-mail configurado, a designação DEVE seguir sem envio e sem erro.
- **FR-017**: O envio DEVE ficar ligado à designação e ao processo. A revogação da designação DEVE cancelar o envio ainda pendente dela.
- **FR-018**: Os `NOTIFICATION_*` dos envios de designação DEVEM aparecer na linha do tempo só para quem gere participantes, como os do convite.

**Convite**

- **FR-019**: Quando o e-mail do convite pertence a uma conta ativa (`deleted_at` nulo) com a posse do e-mail comprovada (FR-033), sem diferenciar maiúsculas e minúsculas, a criação do convite DEVE designar essa conta pelo caminho da designação direta, com as mesmas regras e erros (FR-008 a FR-011 e vínculo laboratorial), em qualquer canal. A busca da conta DEVE vir depois das checagens atuais de permissão, processo, canal e laboratório.
- **FR-020**: O convite convertido DEVE ser gravado já `accepted`, com `accepted_by` igual à conta e `accepted_at` preenchido, e a resposta DEVE manter o formato e o status `201` de hoje, `token` incluído. O token NÃO DEVE permitir aceite (`409 invite_not_pending`). O convite convertido NÃO DEVE registrar e-mail de convite.
- **FR-021**: O convite convertido DEVE gravar na linha do tempo, nesta ordem, `PARTICIPANT_ASSIGNED`, `INVITE_CREATED` e `INVITE_ACCEPTED`, com quem convidou como autor e, no contexto de `INVITE_ACCEPTED`, a designação criada e a marca de que a conta já existia. A visibilidade desses eventos segue a regra atual de convites e designações.
- **FR-022**: Se a conversão falhar por qualquer regra da designação, nada DEVE ser gravado: nem convite, nem designação, nem evento, nem envio.
- **FR-023**: O convite para e-mail sem conta ativa, ou de conta sem a posse do e-mail comprovada, e o reenvio de convite DEVEM continuar como hoje.
- **FR-024**: O aceite do convite DEVE seguir a FR-008 a FR-011, porque cria a designação pelo mesmo caminho. Com a recusa, o convite DEVE continuar `pending`, sem `INVITE_ACCEPTED`, sem cancelar o envio pendente do convite e sem mudar a atribuição do cargo.
- **FR-025**: As checagens atuais do aceite (convite inexistente, e-mail diferente, convite não pendente, convite expirado) DEVEM vir antes da regra do cargo, com os erros de hoje. O índice de convites pendentes NÃO DEVE mudar.

**Troca de cargo**

- **FR-026**: Depois de revogar a designação ativa de uma pessoa, quem gere o cargo novo DEVE poder designá-la nesse cargo, na primeira execução e na reexecução da atribuição, sem rota nova.

**Leitura e alerts**

- **FR-027**: `GET /auth/me` e `GET /users/{id}/process-roles` NÃO DEVEM mudar de formato. Com `active=true`, cada processo DEVE trazer no máximo um cargo. O histórico com `active=false` DEVE continuar podendo trazer vários.
- **FR-028**: A união das concessões da matriz, a exclusão de destinatários por cargo em `participant_user_ids` e a deduplicação de alerts da Spec 047 (FR-005) NÃO DEVEM mudar de código. O alert `assignment_created` continua como está.

**Registro e documentação**

- **FR-029**: `docs/observacoes-e-pendencias.md` DEVE ganhar a seção "Um cargo por processo (issue #85)" com as decisões da seção Clarifications.
- **FR-030**: O manual DEVE descrever a regra, o e-mail da designação, o convite para quem tem conta (pendente sem a posse do e-mail comprovada; `accepted` na criação com ela), o erro `409 role_already_held`, a troca de cargo pela revogação, o aceite recusado com convite pendente e a garantia de no máximo um cargo ativo por processo em `/auth/me` e em `/users/{id}/process-roles`. As frases que descrevem acúmulo de cargos de processo DEVEM passar a descrever a união só com o perfil Admin ou BraCVAM. `poe docs-build` DEVE passar.
- **FR-033**: A comprovação da posse do e-mail DEVE ficar num ponto único do código, fácil de trocar por um canal de verificação ou de remover. Enquanto nenhum canal for adotado, ela DEVE responder que nenhuma conta comprovou.
- **FR-034**: Os campos de e-mail do cadastro, da edição de conta, da recuperação de senha e do convite DEVEM recusar com `422` o endereço com nome de exibição.
- **FR-031**: As mudanças nos arquivos que a Spec 051 alterou DEVEM se limitar ao que esta feature exige, para reduzir conflito com ajustes da PR #90.

**Testes**

- **FR-032**: Os testes que hoje montam uma pessoa com dois cargos ativos no mesmo processo DEVEM passar a usar duas pessoas ou ser removidos quando só provavam a união entre cargos de processo. Os testes que convidam o e-mail de uma conta existente para provar o fluxo pendente DEVEM passar a convidar e-mail sem conta. Os testes de união entre cargo de processo e perfil global continuam.

### Key Entities

- **Designação ativa**: vínculo entre pessoa, processo e cargo (e laboratório nos cargos de laboratório) sem revogação nem exclusão. Passa a ser no máximo uma por pessoa e processo.
- **Cargo global**: cargo que vem do perfil (`admin`, `bracvam`), fora das designações e fora da regra.
- **Convite de cargo**: pedido para um e-mail ocupar um cargo no processo. Fica pendente até o aceite; com conta ativa que comprovou a posse do e-mail, já nasce aceito e cria a designação.
- **E-mail de designação**: envio que avisa a pessoa designada direto, ligado à designação e ao processo.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Em nenhum processo uma pessoa fica com duas designações ativas, nem por designação direta, nem por aceite de convite, nem por pedidos simultâneos. A suíte prova os três caminhos.
- **SC-002**: 100% das tentativas recusadas deixam o processo como estava: mesmas designações, mesma linha do tempo, mesmos alerts, mesmos envios e mesmo convite pendente.
- **SC-003**: Quem pode designar um cargo coloca no processo qualquer pessoa com conta numa só ação, pela designação direta ou, com a posse do e-mail comprovada, pelo convite com o e-mail dela, e a pessoa recebe o aviso por e-mail quando o e-mail está configurado.
- **SC-004**: Nenhum convite criado quando o e-mail já pertence a uma conta ativa com a posse comprovada fica pendente, e nenhuma conta sem essa prova ganha cargo sem o token do convite. O convite criado antes da conta, inclusive na corrida dos Edge Cases, segue o fluxo pendente de hoje.
- **SC-005**: Trocar o cargo de uma pessoa leva duas ações (revogar e designar) e funciona na primeira execução e na reexecução da atribuição.
- **SC-006**: Nenhuma rota nova e nenhuma resposta de sucesso com formato novo. As mudanças de contrato são o `role_already_held` no lugar do `duplicate` na designação e no aceite, e, quando a posse do e-mail for comprovada, o convite para conta existente voltando `accepted` na criação. O front funciona sem mudança; ajustar o texto exibido para o convite já aceito é opcional.
- **SC-007**: A migração falha em 100% das bases com acúmulo e lista todos os conflitos numa só execução.
- **SC-008**: Nenhuma página do manual descreve acúmulo de cargos de processo, e `poe docs-build` passa.

## Assumptions

- O banco do deploy de dev é descartável e a produção começa vazia: falhar a migração com a lista basta, e quem opera o dev apaga os conflitos ou recria o banco.
- O vocabulário de cargos não muda.
- A PR #90 entra em `develop` antes desta. Esta branch acompanha a `feat/051-access-matrix` até lá, pelo procedimento de PR empilhada do `AGENTS.md`.
- Nenhum cargo de processo pede, hoje, que a mesma pessoa o acumule com outro. O laboratório que lidera e também executa o estudo usa duas pessoas, uma em `lead_laboratory` e outra em `participating_laboratory`, como as contas de demonstração `demo.lab.lider` e `demo.lab.a`, ambas do Laboratório Demo A.
- O front não precisa mudar: a tela de convite recebe o convite já `accepted` no formato de hoje. Mostrar um texto próprio para esse caso ("a pessoa já tinha conta e foi designada") é melhoria opcional.
- A troca do proponente de um processo, um e-mail na revogação e um aviso a quem gere o cargo quando um aceite é recusado ficam fora desta feature. Nenhuma fonte pede essas mudanças.
