# Feature Specification: Consolidação técnica e deliberação final

**Feature Branch**: `feat/057-consolidation-deliberation`

**Created**: 2026-12-09

**Status**: Draft

**Input**: User description: "Abrir outra spec para tratar as issues #33 e #34 juntas, com PR empilhada pela extensão do GitHub. Evitar lacunas, débitos técnicos, complexidade e abstrações desnecessárias. Sobre o bloqueio do veredito, adotar o que fizer mais sentido para o código atual, para o front e para plataformas do mesmo tipo."

## Contexto

**CONFIRMADO** (código em `feat/056-adhoc-evaluation`, `e4014af`):

- O processo guarda só o ciclo de vida (`OPEN`, `CLOSED`, `CANCELLED`, `ARCHIVED`, com `CHECK` no banco). `ARCHIVED` só vem de `CLOSED` ou `CANCELLED`.
- `adhoc_evaluation` (#32) é a última atividade dos templates e encerra com ao menos um parecer enviado. O parecer tem classificação, justificativa e PDF opcional; não tem nota numérica.
- `sample_disposal` (Spec 055) pode estar aberta em algum laboratório quando a avaliação encerra.
- Nenhum módulo publica dados fora da plataforma.

**CONFIRMADO** (`docs/plano-de-trabalho-fase-ii.md`): RF027, RF054, RF060, RF061 e RF062. **CONFIRMADO** (Spec 050, item 6): BraCVAM e Grupo Gestor fazem a deliberação final.

## Clarifications

### Session 2026-12-09

- Q: O veredito vira um estado terminal novo do processo ou fica à parte, com o processo `CLOSED`? → A: Fica à parte, em `verdict`. **Por quê**: `status` guarda o ciclo de vida (Spec 030), e arquivar um processo `VALIDATED` apagaria o veredito. O front do deploy já traduz `CLOSED` ("Encerrado") e não conhece um estado novo, e um campo a mais não quebra o que ele lê. O TSAR, do EURL ECVAM, também separa `Open`/`Closed` das etapas do método. Decidido pela equipe de backend, com a escolha delegada pelo usuário.
- Q: Quem pode publicar um método avaliado para consulta sem login? → A: Só o BraCVAM publica e despublica, e a publicação começa desligada. O Grupo Gestor delibera, mas não publica. **Por quê**: A #34 pede "conforme permissão configurada", e nem o código, nem o Plano de Trabalho, nem as decisões registradas dizem qual é. Publicar é um ato oficial para fora da plataforma, e o BraCVAM é o órgão responsável. Decidido pelo usuário.
- Q: Quantos pareceres precisam ter sido enviados para consolidar? → A: Basta a avaliação do Comitê ad hoc estar encerrada, mesmo com um parecer só. O painel mostra quantos enviaram, entre quantos. **Por quê**: A Spec 056 já deixa a gestão encerrar a avaliação com um parecer. Um mínimo maior travaria esse processo. Decidido pelo usuário.
- Q: A deliberação pode ser registrada enquanto algum laboratório não prestou contas das amostras? → A: Não. Ela abre depois da consolidação enviada e da destinação das amostras de todos os laboratórios. **Por quê**: A deliberação encerra o processo, que deixa de aceitar registros, e as amostras ficariam sem destino registrado. Se um laboratório parar de responder, a gestão designa outra pessoa vinculada a ele. Decidido pelo usuário.
- Q: O Grupo Gestor vê qual laboratório real corresponde a cada rótulo cego? → A: Sim, depois que a avaliação encerra, com Gerente do Estudo, BraCVAM e Admin. A substância continua só com o rótulo, e os pareceristas continuam sem ver os nomes. **Por quê**: Esses cargos já leem os resultados de todos os laboratórios (matriz de acesso), e o Grupo Gestor precisa saber a quem pedir esclarecimento. O cegamento protege o julgamento dos pareceristas, que já enviaram. O nome químico é só do Grupo de Seleção e do BraCVAM (constituição III). Decidido pelo usuário.
- Q: Um pedido de esclarecimento sem resposta impede o envio da consolidação? → A: Não. O envio fecha os pedidos pendentes, que não aceitam mais resposta e ficam registrados. **Por quê**: Uma pessoa que não responde travaria o processo inteiro. O Grupo Gestor decide se espera. Decidido pelo usuário.
- Q: A #33 pede "nota, voto e justificativa". O que é a nota? → A: Não há nota. O voto é a classificação do parecer. **Por quê**: O parecer entregue na Spec 056 tem classificação, justificativa e PDF opcional. Criar uma nota mudaria uma entrega pronta sem fonte que defina a escala. Decidido pela equipe de backend, com a escolha delegada pelo usuário.
- Q: Quem consolida? → A: Só o Grupo Gestor grava e vê o rascunho. Admin, BraCVAM e Gerente do Estudo leem o painel e, depois do envio, a síntese. **Por quê**: É critério de aceite da #33. A leitura segue quem já lê a avaliação na matriz de acesso. Decidido pela equipe de backend, com a escolha delegada pelo usuário.
- Q: Para quem vai o pedido de esclarecimento? → A: Para uma pessoa com designação efetiva no processo, fora quem pede e fora os cargos de revisão cega (`adhoc_evaluator`, `peer_reviewer`). Ela recebe alert e e-mail, lê só os próprios pedidos e responde uma vez. A resposta manda alert ao Grupo Gestor. **Por quê**: A #33 fala em "participantes do estudo". Conversar com o parecerista depois do parecer enviado abriria um canal fora da avaliação independente e mexeria num parecer que não muda mais (Spec 056). Decidido pela equipe de backend, com a escolha delegada pelo usuário.
- Q: O PDF e o veredito entram juntos? → A: Sim, num envio só. Sem o PDF, a API recusa e nada é gravado. **Por quê**: É critério de aceite da #34. Em duas etapas, o processo poderia ficar com veredito e sem relatório. Decidido pela equipe de backend, com a escolha delegada pelo usuário.
- Q: Como os participantes recebem o relatório homologado? → A: Toda pessoa com designação efetiva, menos quem deliberou, recebe alert e e-mail, sem anexo, e baixa o PDF na plataforma. Quem não vê a atividade pela matriz recebe `decided_by` nulo, e o arquivo sai com nome padronizado. O conteúdo do PDF é responsabilidade de quem delibera. **Por quê**: A #34 pede que todos sejam notificados, e a plataforma já manda e-mail e alert juntos, sem avisar o autor. O PDF na plataforma passa pela checagem de acesso a cada download; o anexo não passaria. Decidido pela equipe de backend, com a escolha delegada pelo usuário.
- Q: O que acontece com a consolidação se a gestão reabrir os resultados de um laboratório? → A: Consolidação e deliberação voltam a bloquear. O conteúdo fica gravado na execução antiga, a nova começa vazia e os pedidos em aberto da antiga não aceitam resposta. **Por quê**: É como o motor trata toda dependência (Spec 036), e a Spec 056 faz o mesmo com os pareceres: a síntese falava de dados que mudaram. Decidido pela equipe de backend, com a escolha delegada pelo usuário.
- Q: Os processos já criados ganham as atividades novas? → A: Não. Cada processo fica na versão do template em que nasceu. **Por quê**: O processo aponta para uma versão fixa do template. O banco do preview é descartável e a produção começa vazia, então não há processo a migrar. Decidido pela equipe de backend, com a escolha delegada pelo usuário.
- Q: Os pontos achados no planejamento (dois deadlocks que já existiam e o RF061 parcial) ficam para depois? → A: Não. A implementação investiga e corrige os três. **Por quê**: os deadlocks atingem o que a feature usa (desativação de conta e envio de e-mail), e deixá-los seria débito técnico. Para o RF061, a implementação compara o Plano de Trabalho com a #34 e leva a escolha ao usuário, porque as fontes divergem. Decidido pelo usuário.
- Q: O sistema gera o relatório final (RF061) ou recebe o PDF (#34)? → A: Recebe o PDF. **Por quê**: a #34 pede "upload obrigatório" e tem como critério de aceite bloquear a deliberação sem o arquivo. O RF061 pede um relatório com dados e análises, e as análises (RF055 a RF059) ainda não existem na plataforma: o relatório gerado sairia sem a parte estatística e não dispensaria a homologação do BraCVAM. Nenhuma decisão posterior muda isso. Gerar o relatório fica para depois do módulo de estatística. Investigado no `/speckit-implement` (T035), e levado ao usuário no relatório final.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Grupo Gestor consolida os pareceres (Priority: P1)

Encerrada a avaliação, o Grupo Gestor recebe a tarefa, vê os pareceres lado a lado, escreve a síntese em rascunho e a envia.

**Why this priority**: sem a síntese não há deliberação (RF054).

**Independent Test**: com dois pareceres divergentes, abrir o painel, salvar o rascunho, enviar e ler a síntese como BraCVAM.

**Acceptance Scenarios**:

1. **Given** dois pareceres com classificações diferentes, **When** o Grupo Gestor abre o painel, **Then** vê cada voto com autor e justificativa, a contagem por classificação e o aviso de divergência.
2. **Given** um rascunho salvo, **When** o BraCVAM abre o painel, **Then** não vê o rascunho.
3. **Given** divergências e limitações preenchidas, **When** o Grupo Gestor envia, **Then** a síntese não muda mais e o BraCVAM a lê.
4. **Given** a avaliação ainda aberta, **When** o Grupo Gestor tenta salvar, **Then** recebe `409 quorum_not_reached`.
5. **Given** três pareceristas e a avaliação encerrada pela gestão com um parecer, **When** o Grupo Gestor abre o painel, **Then** vê que um de três enviou e consegue consolidar.

### User Story 2 - Grupo Gestor pede esclarecimento (Priority: P2)

O Grupo Gestor pergunta algo a um participante, que responde na plataforma.

**Why this priority**: a #33 pede o despacho, mas a consolidação anda sem ele.

**Independent Test**: pedir a um laboratório, entrar como ele, responder e ler a resposta como Grupo Gestor.

**Acceptance Scenarios**:

1. **Given** a consolidação aberta, **When** o Grupo Gestor pede esclarecimento a um laboratório, **Then** só a pessoa pedida recebe alert e e-mail.
2. **Given** um pedido recebido, **When** a pessoa responde, **Then** o Grupo Gestor recebe o alert e lê a resposta.
3. **Given** um pedido a outra pessoa, **When** um participante lista os pedidos, **Then** não o vê.
4. **Given** um parecerista ad hoc, **When** o Grupo Gestor tenta pedir a ele, **Then** recebe `422 invalid_recipient`.
5. **Given** um pedido sem resposta, **When** o Grupo Gestor envia a consolidação, **Then** o envio é aceito e o pedido fecha sem resposta.

### User Story 3 - Deliberação final encerra o processo (Priority: P1)

BraCVAM ou Grupo Gestor registra o veredito, as recomendações e o relatório em PDF; o processo encerra e os participantes são avisados.

**Why this priority**: conclui o processo (RF027, RF060, RF061).

**Independent Test**: deliberar com PDF e conferir o processo encerrado, o veredito na listagem, o alert de um laboratório e o download do relatório por ele.

**Acceptance Scenarios**:

1. **Given** a deliberação aberta, **When** o BraCVAM envia sem PDF, **Then** recebe `422` e nada muda.
2. **Given** a deliberação aberta, **When** envia com PDF, **Then** o processo passa a `CLOSED` e a listagem mostra o veredito.
3. **Given** a deliberação registrada, **When** um participante entra, **Then** tem o alert, lê o veredito e baixa o relatório.
4. **Given** um laboratório sem a destinação das amostras, **When** o BraCVAM tenta deliberar, **Then** recebe `409 invalid_transition`.

### User Story 4 - Consulta pública dos métodos (Priority: P2)

Qualquer pessoa, sem conta, consulta os métodos que o BraCVAM publicou.

**Why this priority**: depende da deliberação.

**Independent Test**: publicar um método como BraCVAM, consultá-lo sem login, desligar a publicação e conferir que sumiu.

**Acceptance Scenarios**:

1. **Given** um método publicado, **When** um visitante consulta, **Then** vê o veredito e baixa o PDF, sem nome de pessoa nem justificativa.
2. **Given** um método não publicado, **When** o visitante consulta, **Then** ele não aparece e o PDF responde `404`.
3. **Given** um método publicado, **When** o BraCVAM desliga a publicação, **Then** ele some da consulta.
4. **Given** uma deliberação registrada, **When** o Grupo Gestor tenta publicar o método, **Then** recebe `403` e nada muda.

### Edge Cases

- Duas deliberações ao mesmo tempo: uma vale; a outra recebe `409`.
- Deliberação e reabertura de resultados ao mesmo tempo: uma vale. Se a reabertura vence, a deliberação recebe `409`; se a deliberação vence, a reabertura recebe `409`.
- Deliberação e exclusão do processo ao mesmo tempo: uma vale.
- Deliberação e nova designação ao mesmo tempo: ou a pessoa entra antes e recebe o aviso, ou a designação é recusada com `409`.
- Conflito de interesse vigente: quem declarou não consolida, não pede, não delibera e não muda a publicação (`403`).
- Problema de recebimento em aberto de um laboratório dispensado: a deliberação cancela a tarefa, que ninguém mais conseguiria concluir.
- Duas desativações de conta ao mesmo tempo, de um parecerista e de um integrante do Grupo Gestor: as duas concluem, sem deadlock.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Os cinco templates DEVEM ganhar, na fase 4, `technical_consolidation` (depende de `adhoc_evaluation`) e `final_deliberation` (depende de `technical_consolidation` e `sample_disposal`).
- **FR-002**: A matriz de acesso DEVE dar a edição da consolidação a `group_manager` e a da deliberação a `bracvam` e `group_manager`; a leitura, também a `admin`, `study_manager` e, na consolidação, `bracvam`. Os demais cargos só acompanham.
- **FR-003**: O painel DEVE mostrar votos, contagem por classificação, divergência, quórum e, depois que a avaliação encerra, o laboratório real de cada rótulo cego, sem o nome das substâncias. O parecerista ad hoc NÃO DEVE ver essa ligação.
- **FR-004**: Só o Grupo Gestor sem conflito vigente DEVE gravar a consolidação; o rascunho só aparece para ele.
- **FR-005**: O envio DEVE exigir divergências e limitações metodológicas; pedidos complementares são opcionais. Depois do envio, nada muda (`409 consolidation_submitted`).
- **FR-006**: O quórum é a avaliação do Comitê ad hoc encerrada (Spec 056), com ao menos um parecer. Antes dele, gravar DEVE responder `409 quorum_not_reached`.
- **FR-007**: O Grupo Gestor DEVE poder pedir esclarecimento a participante efetivo fora dos cargos cegos; o destinatário recebe alert e e-mail. Sem e-mail configurado, só o alert.
- **FR-008**: O destinatário DEVE ver só os próprios pedidos e responder cada um uma vez, enquanto a consolidação estiver aberta. A resposta DEVE gerar alert ao Grupo Gestor. Pedido sem resposta NÃO DEVE impedir o envio da consolidação, que fecha os pendentes.
- **FR-009**: A deliberação DEVE receber veredito (`validated`, `validated_with_restrictions`, `not_validated`), justificativa, recomendações e o PDF, todos obrigatórios. O método começa não publicado.
- **FR-010**: A deliberação só DEVE abrir depois da consolidação enviada e da destinação das amostras de todos os laboratórios; antes, gravar responde `409 invalid_transition`. Ela DEVE concluir fases e processo (`CLOSED`) numa transação, uma vez só.
- **FR-011**: Todo participante efetivo, menos quem deliberou, DEVE receber alert e e-mail, e poder ler a deliberação e baixar o relatório.
- **FR-012**: `GET /processes` e `GET /processes/{id}` DEVEM trazer `verdict`, e a listagem DEVE filtrar por ele.
- **FR-013**: A consulta pública DEVE listar, sem login, só os métodos publicados, sem pessoa nem justificativa.
- **FR-014**: Só o BraCVAM sem conflito vigente DEVE poder publicar e despublicar o método, depois da deliberação, inclusive com o processo encerrado ou arquivado.
- **FR-015**: Cada ação DEVE gravar evento na linha do tempo, sem o texto escrito.
- **FR-016**: Nenhuma combinação de escritas simultâneas desta feature DEVE terminar em deadlock ou em dois encerramentos.
- **FR-017**: Excluir um processo ou revogar um parecerista ad hoc enquanto a plataforma envia um e-mail ligado à ação NÃO DEVE terminar em deadlock. O e-mail que a ação cancela NÃO DEVE sair depois dela.

### Key Entities

- **Consolidação técnica**: síntese de uma execução; rascunho ou enviada.
- **Pedido de esclarecimento**: mensagem do Grupo Gestor a um participante e a resposta.
- **Deliberação final**: uma por processo; veredito, justificativa, recomendações, relatório e publicação.

## Success Criteria *(mandatory)*

- **SC-001**: O Grupo Gestor compara todos os pareceres numa consulta só.
- **SC-002**: 100% das tentativas de deliberar sem PDF são recusadas, sem nada gravado.
- **SC-003**: 100% dos participantes efetivos, fora quem deliberou, recebem o alert.
- **SC-004**: Nenhum dado de método não publicado aparece a quem não tem conta.
- **SC-005**: Nenhum teste de escrita simultânea termina em erro interno.

## Assumptions

- RF061: a #34 pede o envio do PDF; o Plano de Trabalho pede que o sistema gere o relatório. Vale a #34 (Clarifications): quem delibera envia o PDF.
- RF055 a RF059 (estatística) e RF062 (exportação) ficam fora.
- A issue não pede voto do Grupo Gestor entre si: uma pessoa registra a decisão.
