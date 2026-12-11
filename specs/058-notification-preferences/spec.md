# Feature Specification: Preferências de notificação por categoria

**Feature Branch**: `feat/058-notification-preferences`

**Created**: 2026-12-11

**Status**: Draft

**Input**: Issue #66, no recorte aprovado pelo usuário em 2026-12-11: o usuário liga ou desliga os avisos por categoria, na caixa da plataforma. Contatos extras ficam para depois, porque a verificação depende de e-mail, e SMTP, WhatsApp (#50) e Telegram (#51) aguardam orçamento.

## Contexto

**CONFIRMADO** (código em `feat/057-consolidation-deliberation`, `7e21dea`):

- A caixa de avisos (alerts, Spec 047) tem 14 tipos, e toda pessoa recebe todos os que se aplicam a ela. Não há preferência.
- Seis e-mails a contas acompanham um alert: devolução da submissão, problema no recebimento, decisão sobre esse problema, designação, pedido de esclarecimento e deliberação final. A recuperação de senha e o convite não têm alert.
- A lista de tarefas pendentes não depende dos alerts. Quem não recebe o alert de uma tarefa continua a ver a tarefa.
- Cada pessoa do BraCVAM recebe cerca de onze alerts de tarefa por processo.

**CONFIRMADO** (código do front, `a9b185a`): o sino lista os alerts e, em outra seção, as tarefas que aguardam a pessoa.

**CONFIRMADO** (issue #66): a lista de categorias, o padrão, os avisos obrigatórios e a caixa no front eram decisões em aberto. A caixa já existe desde a Spec 047.

## Clarifications

### Session 2026-12-11

- Q: Quais são as categorias? → A: Tarefas, andamento do processo, designações e bancada. Decidido pelo usuário.
- Q: O que recebe quem não configurou nada? → A: Todos os avisos. **Por quê**: ninguém perde um aviso sem ter escolhido. Decidido pelo usuário.
- Q: Quais avisos não podem ser desligados? → A: Designações, pedido de esclarecimento, deliberação final e recuperação de senha. Decidido pelo usuário.
- Q: A escolha vale por canal? → A: Não. Cada categoria tem uma chave só, que vale para o alert e para o e-mail. **Por quê**: só a caixa da plataforma funciona hoje, e o e-mail que tem chave sai junto com um alert. Decidido pelo usuário.
- Q: Contatos extras, verificação e lembretes de prazo entram? → A: Não. A #66 continua aberta para os contatos. Decidido pelo usuário.
- Q: Se as tarefas estão entre os avisos que o RF033 pede, por que podem ser desligadas? → A: Porque a pendência continua na lista de tarefas. A pessoa desliga o aviso, e a tarefa segue visível. Decidido pela equipe de backend.
- Q: Pedido de esclarecimento e deliberação final ficam em qual categoria? → A: Em andamento do processo, como exceções: chegam mesmo com a categoria desligada. **Por quê**: mantém as quatro categorias escolhidas. Decidido pela equipe de backend.
- Q: A escolha muda avisos já recebidos? → A: Não. Vale para os acontecimentos seguintes, nos dois sentidos. **Por quê**: apagar avisos tiraria da pessoa um histórico que ela já tinha. Decidido pela equipe de backend.
- Q: Como rastrear um aviso que não saiu? → A: Pelo histórico das escolhas, com quem mudou, o quê e quando. A linha do tempo do processo não registra nada. **Por quê**: a issue pede rastro, e a preferência é pessoal: na linha do tempo, outros participantes a veriam. Decidido pela equipe de backend.

## Categorias

| Categoria | Avisos | Pode desligar |
|---|---|---|
| Tarefas | Tarefa aberta, inclusive devolução da submissão e problema no recebimento | Sim |
| Andamento do processo | Submissão mudou de situação; estrutura homologada; proponente desistiu; avaliação ad hoc encerrada; esclarecimento respondido | Sim |
| Andamento do processo | Pedido de esclarecimento; deliberação final | Não |
| Designações | Designação criada ou revogada; designação que deixou de valer ou voltou a valer | Não |
| Bancada | Laboratório concluiu a execução; laboratório dispensado; decisão sobre problema no recebimento | Sim |

A recuperação de senha e o convite ficam fora das categorias e saem sempre.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Desligar avisos que não interessam (Priority: P1)

Uma pessoa do BraCVAM recebe muitos avisos de tarefa. Ela desliga a categoria, e os avisos de tarefa param de chegar. As tarefas continuam na lista de pendências.

**Why this priority**: é o valor da feature.

**Independent Test**: com duas pessoas do BraCVAM, uma desliga tarefas. Abrir uma triagem e conferir que só a outra recebeu o aviso e que as duas veem a tarefa.

**Acceptance Scenarios**:

1. **Given** tarefas desligada, **When** uma tarefa abre para a pessoa, **Then** ela não recebe alert nem e-mail, e a tarefa aparece na lista de pendências.
2. **Given** duas pessoas que receberiam o mesmo aviso, **When** só uma desliga a categoria, **Then** a outra recebe.
3. **Given** tarefas desligada e avisos não lidos na caixa, **When** a pessoa abre a caixa, **Then** os avisos antigos e o contador estão como antes.
4. **Given** tarefas desligada, **When** a pessoa liga de novo, **Then** recebe os avisos seguintes e nenhum dos que perdeu.
5. **Given** tarefas desligada, **When** ocorre um aviso de bancada, **Then** a pessoa recebe.

---

### User Story 2 - Receber sempre o que é obrigatório (Priority: P1)

A pessoa desliga tudo o que pode e ainda recebe designações, pedidos de esclarecimento e a deliberação final.

**Why this priority**: sem essa garantia, alguém poderia deixar de saber que entrou num estudo ou que ele acabou.

**Independent Test**: desligar as três categorias, designar a pessoa, pedir um esclarecimento a ela, deliberar e conferir os três avisos.

**Acceptance Scenarios**:

1. **Given** as três categorias desligadas, **When** alguém designa a pessoa, **Then** ela recebe o aviso.
2. **Given** as três categorias desligadas, **When** o Grupo Gestor pede um esclarecimento à pessoa, **Then** ela recebe o aviso.
3. **Given** as três categorias desligadas, **When** a deliberação final é registrada, **Then** ela recebe o aviso.
4. **Given** as três categorias desligadas, **When** a pessoa pede a recuperação de senha, **Then** o pedido segue como hoje.
5. **Given** qualquer escolha salva, **When** a pessoa tenta desligar designações, **Then** o sistema recusa e nada muda.

---

### User Story 3 - Consultar as próprias preferências (Priority: P2)

A pessoa abre as preferências e vê as quatro categorias, a situação de cada uma e quais não pode desligar.

**Why this priority**: a tela do front precisa disso para montar as chaves.

**Independent Test**: com uma conta nova, consultar e conferir quatro categorias ligadas, com designações marcada como obrigatória.

**Acceptance Scenarios**:

1. **Given** uma conta que nunca configurou, **When** consulta, **Then** vê as quatro categorias ligadas.
2. **Given** bancada desligada, **When** a pessoa consulta em outra sessão, **Then** vê bancada desligada.
3. **Given** duas contas, **When** uma muda as preferências, **Then** as da outra não mudam.
4. **Given** um administrador, **When** procura as preferências de outra pessoa, **Then** não há como ver nem alterar.
5. **Given** uma visita sem login, **When** tenta consultar ou alterar, **Then** o sistema recusa.

### Edge Cases

- Categoria inexistente no pedido: o sistema recusa, e nenhuma categoria do mesmo pedido muda.
- Pedido com uma categoria válida e designações desligada: o sistema recusa o pedido inteiro.
- Salvar o valor que já valia: o sistema aceita e não acrescenta nada ao histórico.
- Categoria desligada enquanto um acontecimento é processado: vale a escolha confirmada quando o sistema calcula os destinatários.
- Escolha trocada entre o alert e o e-mail do mesmo acontecimento: os dois seguem a mesma escolha.
- E-mail já na fila quando a pessoa desliga a categoria: ele sai.
- Todos os destinatários com a categoria desligada: a operação conclui, sem aviso.
- Tipo de aviso criado no futuro: precisa entrar numa categoria.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: A pessoa logada DEVE conseguir consultar as quatro categorias, com a situação de cada uma e se pode desligá-la.
- **FR-002**: A pessoa logada DEVE conseguir ligar e desligar tarefas, andamento do processo e bancada, uma ou mais por vez.
- **FR-003**: Quem nunca configurou DEVE ter todas as categorias ligadas.
- **FR-004**: O sistema DEVE recusar o desligamento de designações e categorias inexistentes, sem mudar nada.
- **FR-005**: Com a categoria desligada, o sistema NÃO DEVE gerar o alert nem o e-mail dos avisos dela para aquela pessoa.
- **FR-006**: Designações, pedido de esclarecimento, deliberação final, recuperação de senha e convite DEVEM sair qualquer que seja a escolha.
- **FR-007**: O e-mail que acompanha um alert DEVE seguir a categoria desse alert. O e-mail de problema no recebimento e o de devolução seguem tarefas; o da decisão sobre o problema segue bancada.
- **FR-008**: A preferência NÃO DEVE mudar a lista de tarefas, as permissões, os avisos já recebidos nem o resultado da operação que gerou o aviso.
- **FR-009**: Ninguém DEVE ver nem alterar a preferência de outra pessoa, inclusive administradores.
- **FR-010**: O sistema DEVE guardar cada mudança de preferência com a pessoa, a categoria, o novo valor e o momento. A linha do tempo do processo NÃO DEVE mostrar a mudança nem o aviso que deixou de sair.
- **FR-011**: As regras atuais de destinatário (autor não recebe, conta desativada não recebe, cegamento e isolamento por laboratório) DEVEM continuar.
- **FR-012**: Todo tipo de alert DEVE pertencer a uma categoria, e a ausência DEVE ser detectada nos testes.
- **FR-013**: O manual DEVE descrever as categorias, os obrigatórios e o contrato para o front.

### Key Entities

- **Preferência de notificação**: escolha de uma pessoa para uma categoria, ligada ou desligada. Sem registro, vale ligada.
- **Histórico de preferência**: cada mudança de uma preferência, com o novo valor e o momento.
- **Categoria**: grupo fixo de avisos. A pessoa não cria nem renomeia.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Com uma categoria desligada, a pessoa recebe zero avisos dela, e os demais destinatários recebem todos os seus.
- **SC-002**: Com tudo desligado, a pessoa recebe 100% dos avisos obrigatórios.
- **SC-003**: Uma pessoa sem preferência salva recebe os mesmos avisos que recebia antes desta entrega.
- **SC-004**: Com tarefas desligada, a lista de pendências mostra as mesmas tarefas que mostraria com ela ligada.
- **SC-005**: A pessoa muda uma categoria em uma única ação, e a mudança vale no acontecimento seguinte.
- **SC-006**: Os 14 tipos de alert pertencem a uma das quatro categorias.

## Assumptions

- O front monta a tela de preferências a partir da consulta. Até lá, todos seguem no padrão.
- Os nomes das categorias na tela são do front; o backend define os identificadores.

### Fora do escopo

- Contatos extras e verificação (#66, aberta).
- WhatsApp (#50), Telegram (#51) e configuração do SMTP.
- Escolha por canal.
- Lembretes de prazo (RF033).
- Preferência por processo ou por tipo de aviso.

### Dependências

- Specs 047 (alerts), 036 (e-mail) e 057 (pedido de esclarecimento e deliberação final). A PR empilha sobre a #98.
