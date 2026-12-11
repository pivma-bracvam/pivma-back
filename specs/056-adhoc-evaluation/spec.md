# Feature Specification: Avaliação independente do Comitê ad hoc

**Feature Branch**: `feat/056-adhoc-evaluation`

**Created**: 2026-12-07

**Status**: Draft

**Input**: User description: "Fazer a próxima spec, a da issue #32, com a PR futura empilhada na PR aberta (#94, Spec 055). Evitar débitos e lacunas técnicas. A spec deve ser redonda para evitar vários achados na review futura."

## Contexto

**CONFIRMADO** (código em `feat/055-bench-closure`, `be98921`):

| Ponto | Comportamento atual |
|---|---|
| Cargo | `adhoc_evaluator` ("Especialistas Temáticos (Comitê ADHOC)") existe. A atividade `assign_adhoc_evaluator` da Fase 2 designa os especialistas e é pendência da homologação da estrutura. Nenhuma atividade é editada por esse cargo. |
| Cegamento | Na matriz de acesso, `adhoc_evaluator` está em `blind_roles` e identifica só Grupo Gestor, Gerente do Estudo e Patrocinador: não vê o proponente, os laboratórios nem outro avaliador. A Spec 052 impede que a mesma pessoa tenha outro cargo no processo. |
| Etapa 3 | Os cinco templates terminam na fase `phase_3_validation_execution`. `results_upload` é por laboratório e fica `COMPLETED` quando todo laboratório tem a execução concluída ou dispensada. Um dependente de escopo de processo abre nesse momento. |
| Resultados | `LaboratoryResultSubmission` (Spec 055) guarda, por execução, as linhas normalizadas com `codigo_amostra`, `experimento`, `replica` e as colunas do template de coleta (`text`, `integer`, `decimal`, `date`, `select`). Os resultados confirmados (`SUBMITTED`) da execução vigente são os que valem. |
| Amostras | Cada código cego (`BlindSampleCode`) liga um frasco a uma substância (`StudySubstance`) e a um laboratório. A substância guarda nome químico, CAS e o gabarito (`reference_classification`), que só o Grupo de Seleção lê. |
| Reabertura | A gestão reabre a execução concluída de um laboratório (Spec 036). O motor volta a bloquear, em cadeia, as atividades que dependiam dela: uma atividade de processo em andamento ou concluída volta a `BLOCKED`; a execução aberta é cancelada, e a concluída fica `COMPLETED` (`_reblock_dependents`). |
| Gestão do processo | `is_process_manager`: Admin, BraCVAM ou `group_manager` efetivo, sem conflito de interesse vigente (Specs 037 e 050). |
| Duplicidade de domínio | `DirectReviewRequest` e `ReviewerFeedback` pertencem à esteira de IA (Specs 010 e 013) e não se misturam com esta feature. |

**CONFIRMADO** (`docs/plano-de-trabalho-fase-ii.md`, seção 3.6): RF050 (revisão cega), RF051 (preenchimento, edição e submissão dos pareceres) e RF052 (anexos aos pareceres). RF054 (consolidação) fica com a #33.

## Clarifications

### Session 2026-12-07

- Q: De onde vêm as métricas analíticas que o parecerista vê? → A: O sistema calcula estatística descritiva a partir dos resultados confirmados, para cada coluna numérica e cada substância: n, média, desvio-padrão e coeficiente de variação por laboratório (intralaboratorial) e entre laboratórios (interlaboratorial). O cálculo não interpreta o significado da coluna: "viabilidade" é uma coluna como as outras. Decisão do usuário em 2026-12-07.
- Q: Quando a avaliação termina? → A: Sozinha, quando todo parecerista efetivo do processo tiver enviado o parecer e houver ao menos um parecer enviado. A gestão do processo pode encerrar antes, com ao menos um parecer enviado. O quórum para consolidar fica com a #33. Decisão do usuário em 2026-12-07.
- Q: Quem lê os pareceres, e a partir de quando? → A: Durante a avaliação, cada parecerista vê só o próprio parecer. Depois do encerramento, Admin, BraCVAM, Grupo Gestor e Gerente do Estudo veem todos, com a identidade do parecerista; os pareceristas veem os dos outros como "Parecerista #n", sem identidade. Decisão do usuário em 2026-12-07.
- Q: Onde a avaliação entra no processo? → A: Na fase `phase_4_evaluation_conclusion` ("Avaliação e Conclusão"), a Etapa 4 do manual e das issues E4-01 a E4-03, criada nos cinco templates por esta feature, com a atividade `adhoc_evaluation`: escopo de processo, editada por `adhoc_evaluator`, dependente de `results_upload` concluída. A destinação das amostras não bloqueia a avaliação, porque não altera os dados avaliados. A #33 e a #34 acrescentam as atividades delas nesta mesma fase. Decisão da equipe de backend em 2026-12-07.
- Q: Como o laboratório fica mascarado? → A: Na primeira abertura da avaliação, o sistema sorteia um rótulo por laboratório com resultados confirmados ("Laboratório Cego #1", "#2"...) e um rótulo por substância ("Substância #1", "#2"...). A ordem é aleatória, não segue a designação nem o nome. Os rótulos ficam gravados e valem para todos os pareceristas e para as reaberturas, para que os pareceres falem dos mesmos laboratórios. Decisão da equipe de backend em 2026-12-07.
- Q: O parecerista vê o código cego do frasco? → A: Não. As linhas chegam com o rótulo do laboratório, o rótulo da substância, o experimento, a réplica e os valores das colunas. O código cego está impresso no frasco e na remessa e não acrescenta nada à avaliação dos dados. Decisão da equipe de backend em 2026-12-07.
- Q: O rótulo da substância revela algo do gabarito? → A: Não. O parecerista não vê nome químico, CAS, SDS, lote nem `reference_classification`. O rótulo agrupa só os frascos da mesma substância, o que a reprodutibilidade interlaboratorial exige. Decisão da equipe de backend em 2026-12-07.
- Q: Como o parecer é preenchido? → A: Como pede a RF051: o parecerista salva e edita um rascunho e depois envia. O parecer tem a classificação (`favorable`, `unfavorable`, `needs_adjustments`), a justificativa (obrigatória, até 20.000 caracteres) e um PDF opcional (um só; o novo substitui o anterior antes do envio). O parecer enviado não muda. Decisão da equipe de backend em 2026-12-07, a partir da #32.
- Q: Quem é "membro ativo do Comitê ad hoc"? → A: Quem tem designação ativa e efetiva em `adhoc_evaluator` no processo, a mesma regra que a matriz usa para editar. Para um cargo sem laboratório, efetiva quer dizer designação não revogada e conta ativa (Spec 035). A designação revogada ou a conta desativada perde o acesso às rotas da avaliação, inclusive ao próprio rascunho. Decisão da equipe de backend em 2026-12-07.
- Q: O que acontece com o parecer de quem sai do comitê? → A: O parecer enviado fica e conta: o especialista o enviou quando era membro. O rascunho não enviado não conta e ninguém mais o lê. Decisão da equipe de backend em 2026-12-07.
- Q: O que dispara o encerramento automático? → A: As três ações que mudam a conta: o envio de um parecer, a revogação de uma designação de `adhoc_evaluator` e a desativação da conta de um parecerista. Decisão da equipe de backend em 2026-12-07.
- Q: A gestão acompanha o andamento antes do encerramento? → A: Sim, sem ler o conteúdo: vê, por parecerista efetivo e por quem enviou e saiu do comitê, se ainda não começou, se tem rascunho ou se enviou, e quando enviou. É o que a gestão precisa para decidir o encerramento antecipado. Os pareceristas não veem essa lista. Decisão da equipe de backend em 2026-12-07.
- Q: E se a gestão reabrir os resultados de um laboratório? → A: Vale a regra do motor (Spec 036): a avaliação volta a `BLOCKED`, a execução aberta é cancelada e, quando os resultados voltam a ficar concluídos, uma execução nova abre vazia, com os mesmos rótulos. Os pareceres da execução anterior ficam gravados e saem da leitura corrente. Decisão da equipe de backend em 2026-12-07: o parecer avaliou dados que mudaram.
- Q: A feature manda e-mail ou alert novo? → A: A abertura da avaliação manda o alert `task_opened` aos pareceristas, como qualquer tarefa. O encerramento manda um alert novo, `adhoc_evaluation_closed`, a Grupo Gestor e Gerente do Estudo, que consolidam na #33, exceto a quem encerrou. Nenhum e-mail sai, então a regra de e-mail com alert não se aplica. Decisão da equipe de backend em 2026-12-07.
- Q: Por que o número 056? → A: A 054 está reservada à remoção dos campos obsoletos, e a 055 é o fechamento da bancada. Roteiro das issues abertas, atualizado em 2026-12-07.

### Session 2026-12-08

Decisões tomadas na revisão do `/speckit-analyze`, registradas também em `docs/observacoes-e-pendencias.md` (itens 11 a 15).

- Q: Salvar o rascunho entra na linha do tempo? → A: Sim. Cada salvamento grava `ADHOC_OPINION_DRAFT_SAVED`, como `FORM_DRAFT_SAVED` e `RESULTS_DRAFT_UPLOADED` fazem hoje (constituição II). Os eventos de rascunho, anexo e envio aparecem só ao autor e a quem lê a atividade fora do comitê. Decisão da equipe de backend em 2026-12-08.
- Q: E se a gestão reabrir os resultados depois do encerramento? → A: O motor volta a atividade a `BLOCKED` e mantém a execução concluída. A avaliação responde como bloqueada até a execução nova abrir: estado `blocked` e `409` nas demais rotas. Os pareceres da execução encerrada ficam gravados e fora da leitura, como os da execução cancelada. Decisão da equipe de backend em 2026-12-08: os pareceres avaliaram dados que mudaram.
- Q: A tarefa conclui para quem já enviou? → A: Não. A tarefa da avaliação é uma só para o cargo e fica aberta até o encerramento, inclusive para quem enviou. Concluir a tarefa por parecerista mostraria aos outros quantos já enviaram. Decisão da equipe de backend em 2026-12-08.
- Q: Salvar o rascunho com um campo só apaga o outro? → A: Sim. Cada salvamento substitui o rascunho inteiro, e campo omitido fica vazio. O front manda os dois campos a cada salvamento. Decisão da equipe de backend em 2026-12-08.
- Q: O sorteio dos rótulos entra na linha do tempo? → A: Sim. O sorteio grava `ADHOC_LABELS_DRAWN` com o número de laboratórios e de substâncias rotulados, sem o mapa entre rótulo e laboratório, como o motor registra passos automáticos (`ACTIVITY_UNBLOCKED`). Decisão da equipe de backend em 2026-12-08.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Parecerista avalia os dados mascarados e envia o parecer (Priority: P1)

Depois que todos os laboratórios confirmam os resultados (ou são dispensados), cada especialista do Comitê ad hoc recebe a tarefa de avaliação. Ele lê os resultados de cada laboratório sob um rótulo cego, com as métricas descritivas calculadas, escreve o parecer com classificação, justificativa e um PDF opcional, salva como rascunho e envia. O parecer enviado fica travado.

**Why this priority**: é o núcleo da #32 (RF050, RF051, RF052). Sem o parecer, a consolidação (#33) e a deliberação (#34) não têm o que usar.

**Independent Test**: levar um processo com dois laboratórios até os resultados confirmados, entrar como parecerista, ler os dados e as métricas, salvar o rascunho, anexar o PDF, enviar e conferir que uma nova edição responde `409`.

**Acceptance Scenarios**:

1. **Given** os resultados de todos os laboratórios resolvidos (concluídos ou dispensados), **When** o último se resolve, **Then** a atividade `adhoc_evaluation` abre, a fase "Avaliação e Conclusão" começa e cada parecerista efetivo recebe o alert `task_opened`.
2. **Given** a avaliação aberta, **When** o parecerista consulta os dados, **Then** recebe as linhas confirmadas de cada laboratório com `Laboratório Cego #n`, `Substância #n`, experimento, réplica e os valores das colunas, mais as colunas do template (rótulo, chave, tipo).
3. **Given** a avaliação aberta, **When** o parecerista consulta as métricas, **Then** recebe, para cada coluna `integer` ou `decimal` e cada substância, n, média, desvio-padrão e coeficiente de variação por laboratório cego e entre laboratórios.
4. **Given** a avaliação aberta e um parecerista sem parecer, **When** ele salva o rascunho com classificação e justificativa, ou só com uma delas, **Then** a API responde `200`, devolve o rascunho e registra `ADHOC_OPINION_DRAFT_SAVED`; salvar de novo substitui o rascunho inteiro, e o campo omitido fica vazio.
5. **Given** um rascunho, **When** o parecerista anexa um PDF, **Then** o anexo fica no rascunho; um segundo PDF substitui o primeiro; outro formato responde `422 extension_not_allowed` e arquivo acima do limite de anexos, `413 file_too_large`.
6. **Given** um rascunho com classificação e justificativa preenchidas, **When** o parecerista envia, **Then** a API responde `200`, grava quem enviou e quando, e registra `ADHOC_OPINION_SUBMITTED` na linha do tempo.
7. **Given** um rascunho sem classificação ou sem justificativa, ou com justificativa só de espaços, **When** o parecerista envia, **Then** a API responde `422` apontando o campo, e nada muda. Sem rascunho, a API responde `404`.
8. **Given** o parecer enviado, **When** o parecerista salva, anexa ou envia de novo, **Then** a API responde `409 adhoc_opinion_submitted`.
9. **Given** a avaliação aberta, **When** o parecerista consulta o próprio parecer, **Then** recebe o rascunho ou o parecer enviado, com o PDF, se houver.

---

### User Story 2 - Nada revela o laboratório nem os outros pareceres durante a avaliação (Priority: P1)

O parecerista não descobre, por nenhuma rota que alcança, qual laboratório gerou qual resultado, quem é o proponente, quem são os outros pareceristas ou o que eles escreveram.

**Why this priority**: são os critérios de aceite da #32 ("Nenhuma resposta da API expõe o laboratório real", isolamento dos pareceres) e a regra de cegamento da constituição. Um vazamento invalida a avaliação.

**Independent Test**: com dois pareceristas e dois laboratórios, percorrer como parecerista todas as rotas de processo que ele alcança e procurar nas respostas os ids e nomes dos laboratórios, do proponente e do outro parecerista, os códigos cegos, o nome químico e o CAS.

**Acceptance Scenarios**:

1. **Given** a avaliação aberta, **When** o parecerista lê o processo, o andamento, as tarefas, a linha do tempo, os participantes, os alerts e as rotas da avaliação, **Then** nenhuma resposta traz id ou nome de laboratório, código cego, nome químico, CAS, SDS, lote, gabarito, nem id ou nome do proponente ou de outro parecerista.
2. **Given** o parecerista B com parecer enviado, **When** o parecerista A consulta a avaliação ou a linha do tempo antes do encerramento, **Then** não vê o parecer de B, os eventos de rascunho, anexo e envio de B, nem quantos pareceres foram enviados; a tarefa da avaliação continua aberta para A como antes do envio de B.
3. **Given** dois pareceristas, **When** cada um consulta os dados, **Then** os dois veem o mesmo rótulo para o mesmo laboratório e para a mesma substância.
4. **Given** a ordem de designação dos laboratórios, **When** os rótulos são sorteados, **Then** o rótulo não segue essa ordem nem o nome do laboratório (teste com sorteio controlado).
5. **Given** o laboratório dispensado sem resultados, **When** o parecerista consulta os dados, **Then** esse laboratório não aparece e não recebe rótulo.

---

### User Story 3 - Só o comitê ativo acessa a avaliação (Priority: P1)

As rotas de dados, métricas e parecer só respondem a quem tem designação ativa e efetiva de `adhoc_evaluator` no processo.

**Why this priority**: critério de aceite da #32 ("Só membro ativo do Comitê ADHOC acessa o módulo").

**Independent Test**: chamar as rotas de dados, métricas e parecer com cada cargo do processo, com um parecerista revogado, com um não efetivo e com um usuário de fora.

**Acceptance Scenarios**:

1. **Given** a avaliação aberta, **When** proponente, Laboratório Líder, laboratório participante, Estatístico, Revisor, Grupo de Seleção, Patrocinador, Colaborador, observador regulatório ou usuário de fora chamam as rotas de dados, métricas ou parecer, **Then** a API responde `404`, como para processo que a pessoa não vê.
2. **Given** a avaliação aberta, **When** Admin, BraCVAM, Grupo Gestor ou Gerente do Estudo chamam as rotas de dados, métricas ou escrita de parecer, **Then** a API responde `403`: elas veem a atividade, mas os dados mascarados e o parecer são só do comitê.
3. **Given** um parecerista revogado ou com a conta desativada, **When** chama qualquer rota da avaliação, inclusive a leitura do próprio rascunho, **Then** o revogado recebe `404`, como quem não vê a atividade, e a conta desativada recebe `401`, porque perde a sessão.
4. **Given** a avaliação bloqueada (resultados pendentes, ou reabertos depois de um encerramento), **When** o parecerista chama as rotas de dados, métricas ou parecer, **Then** a API responde `409` com o código de atividade fora de andamento, sem dados.
5. **Given** um processo encerrado, arquivado ou retirado, **When** o parecerista tenta salvar, anexar ou enviar, **Then** a API responde como nas outras escritas em processo imutável.

---

### User Story 4 - A avaliação encerra e os pareceres ficam disponíveis (Priority: P2)

A avaliação encerra sozinha quando todo parecerista efetivo enviou, ou a gestão a encerra antes, com ao menos um parecer. Antes do encerramento, a gestão acompanha quem já enviou, sem ler o conteúdo. Depois, a gestão lê todos os pareceres com identidade, e os pareceristas leem os dos outros sem identidade.

**Why this priority**: libera a consolidação (#33) e cumpre o isolamento "até o encerramento", mas depende da User Story 1.

**Independent Test**: com dois pareceristas, enviar o primeiro parecer e conferir a avaliação aberta e o acompanhamento da gestão; enviar o segundo e conferir o encerramento, o alert e a leitura dos pareceres por gestão e pareceristas.

**Acceptance Scenarios**:

1. **Given** dois pareceristas efetivos e um parecer enviado, **When** a gestão consulta o acompanhamento, **Then** vê os dois pareceristas, com nome, a situação de cada um (`not_started`, `draft`, `submitted`) e a data do envio, sem classificação, justificativa nem PDF.
2. **Given** um parecerista efetivo sem parecer enviado, **When** o outro envia, **Then** a avaliação continua aberta.
3. **Given** todos os pareceristas efetivos com parecer enviado, **When** o último envia, **Then** na mesma transação a atividade fica `COMPLETED`, a tarefa conclui, a linha do tempo registra `ADHOC_EVALUATION_CLOSED` com o motivo `all_submitted`, e Grupo Gestor e Gerente do Estudo recebem o alert `adhoc_evaluation_closed`.
4. **Given** um parecer enviado e um parecerista sem parecer, **When** a gestão do processo encerra a avaliação, **Then** a API responde `200`, a atividade conclui com o motivo `closed_by_manager`, e o rascunho de quem não enviou deixa de ser editável.
5. **Given** nenhum parecer enviado, **When** a gestão tenta encerrar, **Then** a API responde `409 adhoc_opinion_missing`.
6. **Given** um Grupo Gestor com conflito de interesse vigente, ou cargo fora da gestão, **When** tenta encerrar, **Then** a API responde `403`.
7. **Given** um parecer enviado e o único outro parecerista sem envio, **When** a gestão revoga a designação desse outro, **Then** a avaliação encerra com o motivo `all_submitted`.
8. **Given** a avaliação encerrada, **When** Admin, BraCVAM, Grupo Gestor ou Gerente do Estudo consultam os pareceres, **Then** recebem cada parecer enviado com o parecerista identificado, a classificação, a justificativa, o PDF e a data do envio.
9. **Given** a avaliação encerrada, **When** um parecerista efetivo consulta os pareceres, **Then** recebe o próprio identificado como seu e os dos outros como `Parecerista #n`, sem id, nome ou autor do PDF; o número de cada parecerista é o mesmo em todas as consultas.
10. **Given** a avaliação encerrada, **When** alguém salva, anexa, envia ou encerra, **Then** a API responde `409`.
11. **Given** a avaliação aberta, **When** a gestão ou um parecerista consultam a lista de pareceres, **Then** a API responde `409` com o código de avaliação em andamento, sem conteúdo.
12. **Given** a avaliação aberta, um parecer enviado e outro pendente, **When** a gestão designa um terceiro parecerista e o pendente envia, **Then** a avaliação continua aberta até o terceiro enviar ou sair do comitê.
13. **Given** a avaliação encerrada, **When** a gestão reabre os resultados de um laboratório, **Then** a avaliação responde como bloqueada, a leitura dos pareceres responde `409` com o código de atividade fora de andamento, e os pareceres encerrados continuam gravados.

---

### Session 2026-12-09

Decisões tomadas nas cinco rodadas de revisão do Codex, registradas também em `docs/observacoes-e-pendencias.md` (itens 16 a 22).

- Q: O parecerista recebe as colunas de texto livre? → A: Não. Ninguém garante que um texto livre esteja anônimo, e a revisão achou o nome do laboratório numa observação. As colunas `integer`, `decimal` e `date` continuam; a de seleção saiu na segunda rodada. Decisão da equipe de backend em 2026-12-09.
- Q: Admin ou BraCVAM podem ser pareceristas? → A: Não; a segunda rodada estendeu a regra a toda permissão de perfil. Esses perfis veem o proponente e os laboratórios no processo. A designação de `adhoc_evaluator` a quem tem um deles responde `409 adhoc_evaluator_permission_conflict`, e a concessão de um deles a quem é parecerista em processo que ainda muda também. Decisão da equipe de backend em 2026-12-09.
- Q: O parecerista recebe as colunas de seleção? → A: Não. O rótulo de cada opção é escrito à mão no catálogo, e a revisão achou o nome químico numa opção ao lado de `Substância #1`. As métricas usam só `integer` e `decimal` e não mudam. Decisão da equipe de backend em 2026-12-09.
- Q: Um perfil personalizado pode ser parecerista? → A: Só sem permissão. Toda permissão de perfil vale na plataforma inteira, e várias abrem identidades: `process.participants.manage` lista os participantes, `triage.review` mostra a proposta. A regra vale na designação, na concessão de perfil, na edição das permissões do perfil e no provisionamento (conta inicial, contas de demonstração e o comando do primeiro administrador). As rotas do comitê recusam o parecerista que tiver permissão por outro caminho. Decisão da equipe de backend em 2026-12-09.
- Q: O parecerista recebe a chave e o rótulo das colunas? → A: Não. Quem monta o catálogo escreve os dois, e a terceira revisão achou `Concentração de Formaldeído (mg/L)` ao lado de `Substância #1`. A estrutura, os dados e as métricas usam `coluna_n` e `Coluna #n`, pela ordem das colunas no template. Decisão da equipe de backend em 2026-12-09.
- Q: Em que ordem as escritas de RBAC travam contas e perfis? → A: As contas primeiro, na ordem dos ids: a alterada em `FOR UPDATE`, a do autor em `FOR KEY SHARE`; depois o perfil. A chave de autoria travava o autor depois do perfil, e a quarta revisão achou deadlock entre a concessão do Administrador e a desativação de quem concede. Se a desativação do autor vence, a escrita dele responde `401`. Decisão da equipe de backend em 2026-12-09.
- Q: Em que ordem travam os perfis e o vínculo entre conta e perfil? → A: Os perfis antes do vínculo, na ordem dos ids, com o Administrador entre eles. A revogação, a edição e a desativação de perfil travam o Administrador logo depois das contas, porque terminam conferindo que resta um administrador. A quinta revisão achou deadlock entre a revogação e a concessão do Administrador à mesma conta: a revogação travava o vínculo antes do perfil, e a concessão travava o perfil antes de esperar o vínculo. A edição de outro perfil travava esse perfil antes do Administrador e prendia a designação, que trava os perfis da pessoa na ordem dos ids. Se a concessão chega antes da revogação, o vínculo ainda ativo responde `409`. Decisão da equipe de backend em 2026-12-09.
- Q: Quando o parecer ganha o número de "Parecerista #n"? → A: No encerramento, por sorteio entre os pareceres enviados. Atribuído no primeiro rascunho, o número contava ao segundo parecerista que outro já tinha começado. Decisão da equipe de backend em 2026-12-09.
- Q: E se um valor decimal passar do que o JSON representa? → A: O arredondamento usa a precisão que o valor pede, e a estatística acima de ~1,8 × 10³⁰⁸ volta nula. A coleta aceita decimais de qualquer tamanho, e um valor desses não pode derrubar o relatório. Decisão da equipe de backend em 2026-12-09.

### Edge Cases

- Dois pareceristas enviam ao mesmo tempo os dois últimos pareceres: a avaliação encerra uma vez só, com um único evento e um único alert.
- Envio do parecer e encerramento pela gestão ao mesmo tempo: uma das duas ações vence; o parecer que chega depois do encerramento recebe `409`, e o que chega antes conta.
- A gestão designa um parecerista novo com a avaliação aberta: ele recebe acesso, vê a tarefa aberta e entra na conta do encerramento automático. Com a avaliação encerrada, ele lê os pareceres como os outros pareceristas, sem escrever.
- Nenhum parecerista efetivo e nenhum parecer: a avaliação continua aberta até a gestão designar alguém.
- A gestão reabre os resultados de um laboratório, com a avaliação aberta ou encerrada: a avaliação volta a `BLOCKED`, o rascunho e os pareceres dessa execução saem da leitura corrente, e a execução nova abre vazia, com os mesmos rótulos, quando os resultados voltam a ficar concluídos.
- Um parecerista envia e o outro ainda não: a tarefa da avaliação continua aberta para os dois, sem mostrar quem enviou.
- Laboratório sem frasco de uma substância: a substância aparece só nos laboratórios que têm resultado dela, e a métrica interlaboratorial usa só esses.
- Métrica com uma única medida: n = 1, média igual ao valor, desvio-padrão e coeficiente de variação nulos. Média zero: coeficiente de variação nulo. Interlaboratorial com um laboratório: desvio-padrão e coeficiente de variação nulos.
- Célula numérica vazia em coluna opcional: fica fora do cálculo daquela coluna, e n conta só os valores presentes.
- Colunas `date` aparecem nos dados e ficam fora das métricas. Colunas `text` e `select` ficam fora dos dados e da estrutura que o parecerista recebe, e as outras chegam como `coluna_n`, sem a chave e o rótulo do catálogo.
- A conta de um parecerista sem parecer enviado é desativada: ele sai da conta do encerramento automático, como na revogação.
- PDF do parecer com o nome do parecerista no conteúdo: o sistema não lê o PDF; a orientação de não se identificar fica com o front e o termo da avaliação.

## Requirements *(mandatory)*

### Functional Requirements

**Atividade e matriz**

- **FR-001**: Os cinco templates de processo MUST ganhar a fase `phase_4_evaluation_conclusion` ("Avaliação e Conclusão", ordem 4, a Etapa 4 do manual) com a atividade `adhoc_evaluation`: escopo de processo, `assigned_role` `adhoc_evaluator`, dependente de `results_upload` em `COMPLETED`, com a versão de cada template incrementada.
- **FR-002**: A matriz de acesso MUST ganhar a linha de `adhoc_evaluation`: acompanhamento por todos os participantes, leitura por Admin, BraCVAM, Grupo Gestor e Gerente do Estudo, edição só por `adhoc_evaluator`, com a versão da matriz incrementada.
- **FR-003**: A atividade MUST abrir quando `results_upload` fica `COMPLETED`, pelo mecanismo de dependências do motor, e mandar `task_opened` aos pareceristas efetivos.

**Mascaramento**

- **FR-004**: Na primeira abertura da avaliação do processo, o sistema MUST gravar um rótulo sorteado por laboratório com resultados confirmados (`Laboratório Cego #1` a `#n`) e por substância com resultados (`Substância #1` a `#n`), em ordem aleatória. O sorteio MUST registrar `ADHOC_LABELS_DRAWN` com o número de laboratórios e de substâncias rotulados, sem o mapa entre rótulo e sujeito. Reaberturas MUST reusar os rótulos gravados.
- **FR-005**: A consulta dos dados MUST devolver, ao parecerista, as linhas confirmadas da execução vigente de cada laboratório, com rótulo do laboratório, rótulo da substância, experimento, réplica e os valores das colunas, e as colunas do template (rótulo, chave, tipo), sem as colunas `text` e `select`, escritas à mão. A chave e o rótulo de cada coluna, também escritos no catálogo, MUST chegar como `coluna_n` e `Coluna #n`, pela ordem das colunas no template. Laboratório dispensado sem resultados MUST ficar fora.
- **FR-006**: Nenhuma resposta que o parecerista recebe no processo MUST trazer id ou nome de laboratório, código cego, id de substância, nome químico, CAS, SDS, lote, gabarito, nem id ou nome do proponente ou de outro parecerista. Isso vale para as rotas desta feature e para processo, andamento, tarefas, linha do tempo, participantes e alerts.

**Métricas**

- **FR-007**: A consulta das métricas MUST devolver, para cada coluna `integer` ou `decimal` e cada substância: por laboratório cego, n, média, desvio-padrão amostral e coeficiente de variação em porcentagem, sobre todas as réplicas e experimentos; entre laboratórios, o número de laboratórios, a média das médias dos laboratórios, o desvio-padrão amostral dessas médias e o coeficiente de variação.
- **FR-008**: O desvio-padrão e o coeficiente de variação MUST ser nulos com menos de duas medidas (ou de dois laboratórios, no interlaboratorial), e o coeficiente de variação MUST ser nulo com média zero. Toda estatística acima de ~1,8 × 10³⁰⁸ MUST voltar nula, sem derrubar o relatório. Célula vazia MUST ficar fora do cálculo.
- **FR-009**: O sistema MUST calcular as métricas na consulta, a partir dos resultados confirmados vigentes, sem gravá-las.

**Parecer**

- **FR-010**: O parecerista efetivo MUST poder salvar o próprio rascunho, com classificação (`favorable`, `unfavorable`, `needs_adjustments`) e justificativa (até 20.000 caracteres), ambas opcionais no rascunho. Cada salvamento MUST substituir o rascunho inteiro (campo omitido fica vazio) e registrar `ADHOC_OPINION_DRAFT_SAVED`. Cada parecerista tem no máximo um parecer por execução da avaliação.
- **FR-011**: O parecerista MUST poder anexar um PDF ao rascunho, com o limite de tamanho dos anexos, e o anexo MUST registrar `ADHOC_OPINION_PDF_ATTACHED`. Um PDF novo substitui o anterior. Outro formato MUST responder `422 extension_not_allowed`; arquivo `.pdf` sem a assinatura de PDF, `422 invalid_opinion_file`; arquivo grande, `413 file_too_large`; arquivo vazio, `400 empty_file`.
- **FR-012**: O envio MUST exigir classificação e justificativa não vazia (sem contar espaços), gravar quem enviou e quando e registrar `ADHOC_OPINION_SUBMITTED` na linha do tempo, na mesma transação.
- **FR-013**: Depois do envio, salvar, anexar e enviar MUST responder `409 adhoc_opinion_submitted`. Enquanto a execução encerrada é a vigente, toda escrita da avaliação MUST responder `409 adhoc_evaluation_closed`; com a atividade bloqueada, vale a FR-016.
- **FR-014**: Durante a avaliação, o parecerista MUST ler só o próprio parecer. Nenhuma rota MUST revelar a ele o conteúdo, a existência ou a contagem dos pareceres de outros, inclusive pela linha do tempo e pelas tarefas: a tarefa da avaliação MUST continuar aberta para todo o comitê até o encerramento.

**Acesso**

- **FR-015**: As rotas de dados, métricas e parecer MUST exigir designação ativa e efetiva de `adhoc_evaluator` no processo. A leitura vale também depois do encerramento. Quem não vê a atividade na matriz, inclusive o parecerista revogado, recebe `404`, como em processo invisível; Admin, BraCVAM, Grupo Gestor e Gerente do Estudo, que a veem, recebem `403`; a conta desativada recebe `401`, como em qualquer rota autenticada. A checagem de acesso MUST vir antes das checagens de estado: quem não vê a atividade recebe `404` mesmo em processo encerrado, arquivado ou retirado, ou com a avaliação bloqueada ou encerrada.
- **FR-016**: Com a atividade bloqueada, inclusive depois de um encerramento seguido de reabertura dos resultados, as rotas da avaliação MUST responder `409` com o código de atividade indisponível, exceto a consulta do estado, que responde `blocked`.
- **FR-017**: Toda escrita desta feature MUST exigir origem confiável quando a sessão vier do cookie e MUST respeitar processo imutável, como as demais escritas em processo.

**Encerramento e leitura dos pareceres**

- **FR-018**: A avaliação MUST encerrar sozinha quando houver ao menos um parecer enviado e todo parecerista efetivo tiver enviado. O sistema confere a condição no envio do parecer, na revogação de uma designação de `adhoc_evaluator` e na desativação da conta de um parecerista.
- **FR-019**: A gestão do processo (`is_process_manager`) MUST poder encerrar a avaliação com ao menos um parecer enviado; sem nenhum, a API responde `409 adhoc_opinion_missing`.
- **FR-020**: O encerramento MUST concluir a atividade e a tarefa pelo motor, registrar `ADHOC_EVALUATION_CLOSED` com o motivo (`all_submitted` ou `closed_by_manager`) e quem encerrou, e mandar o alert `adhoc_evaluation_closed` a Grupo Gestor e Gerente do Estudo, exceto a quem encerrou, na mesma transação. O encerramento acontece uma vez só por execução, mesmo com ações simultâneas.
- **FR-021**: Com a avaliação aberta ou encerrada, quem a matriz deixa ver a atividade fora do comitê (Admin, BraCVAM, Grupo Gestor e Gerente do Estudo) MUST poder consultar o acompanhamento: cada parecerista efetivo e cada um que enviou parecer e saiu do comitê (marcado como inativo), com nome, situação (`not_started`, `draft`, `submitted`) e data do envio, sem o conteúdo.
- **FR-022**: Depois do encerramento, quem a matriz deixa ver a atividade MUST ler todos os pareceres enviados, com o parecerista identificado. O parecerista efetivo MUST ler o próprio identificado como seu e os dos outros como `Parecerista #n`, sem id, nome ou referência de autoria, inclusive do PDF; a numeração MUST ser sorteada no encerramento, só entre os pareceres enviados, e estável entre consultas. Antes do encerramento, o número do próprio parecer é nulo. Rascunhos não enviados MUST ficar fora para todos.
- **FR-023**: Antes do encerramento, a leitura da lista de pareceres e o download do PDF de outro parecer MUST responder `409 adhoc_evaluation_in_progress`, para a gestão e para os pareceristas.
- **FR-024**: Os pareceres de uma execução cancelada pela reabertura dos resultados, ou encerrada antes dela, MUST continuar gravados e MUST sair das leituras correntes.

**Regras comuns**

- **FR-025**: Os eventos desta feature na linha do tempo MUST seguir a matriz. `ADHOC_OPINION_DRAFT_SAVED`, `ADHOC_OPINION_PDF_ATTACHED` e `ADHOC_OPINION_SUBMITTED` MUST ser visíveis só a quem lê a atividade fora do comitê e ao próprio autor. `ADHOC_LABELS_DRAWN` e `ADHOC_EVALUATION_CLOSED` são visíveis a quem lê a atividade, com o autor escondido de quem não o identifica. Nenhum contexto de evento MUST trazer laboratório, substância, classificação ou justificativa.
- **FR-026**: A feature MUST NOT mandar e-mail. O único tipo novo de alert é `adhoc_evaluation_closed`.
- **FR-027**: O manual MUST descrever as rotas, erros, eventos, alert, permissões, o cálculo das métricas e o escopo novos.
- **FR-028**: O parecerista ad hoc MUST NOT ter permissão de perfil de acesso. Quem tem perfil com permissão (Administrador, BraCVAM ou personalizado) MUST NOT ser designado `adhoc_evaluator`. Quem tem designação ativa de `adhoc_evaluator` em processo que ainda muda MUST NOT receber perfil com permissão nem ganhar permissão pela edição de um perfil que tem. Essas escritas respondem `409 adhoc_evaluator_permission_conflict`, inclusive quando duas chegam ao mesmo tempo, e travam sem deadlock, na ordem de toda escrita de RBAC: as contas (a alterada e a do autor, na ordem dos ids), depois os perfis (o alterado e o Administrador, na ordem dos ids), por último o vínculo entre conta e perfil. A concessão a conta ou perfil inativo responde `409 inactive_entity`. O provisionamento MUST NOT dar perfil a esse parecerista. As rotas do comitê MUST responder o mesmo `409` ao parecerista que tiver permissão.

### Key Entities

- **Rótulo cego**: por processo, liga um laboratório ou uma substância a um número sorteado. Gravado na primeira abertura, com o evento `ADHOC_LABELS_DRAWN`, e reusado depois.
- **Parecer ad hoc**: um por parecerista e por execução da avaliação. Guarda a classificação, a justificativa, o PDF opcional, o estado (rascunho ou enviado), o número do parecerista (`Parecerista #n`), quem enviou e quando.
- **Encerramento**: a conclusão da execução, mais o motivo e quem encerrou, registrados no evento `ADHOC_EVALUATION_CLOSED` (o autor do evento é quem encerrou).

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Um parecerista sai da tarefa aberta ao parecer enviado só com as rotas desta feature, e a gestão lê o parecer depois do encerramento.
- **SC-002**: Uma varredura das respostas de todas as rotas que o parecerista alcança, com dois laboratórios e dois pareceristas, encontra zero ocorrências dos dados que a FR-006 proíbe: ids e nomes de laboratório, códigos cegos, ids de substância, nome químico, CAS, SDS, lote, gabarito, proponente e outro parecerista.
- **SC-003**: Cada cargo do processo fora do comitê recebe recusa em 100% das rotas de dados, métricas e escrita de parecer, conferido por teste.
- **SC-004**: Depois do envio ou do encerramento, nenhuma rota altera o parecer.
- **SC-005**: As métricas de um conjunto de referência calculado à mão batem até a sexta casa decimal.
- **SC-006**: Com envios simultâneos dos últimos pareceres, a avaliação encerra uma vez só, conferido por teste de concorrência.
- **SC-007**: Os testes da matriz de acesso cobrem a atividade nova, e a referência de caracterização muda só na entrada dela.

## Assumptions

- O banco do preview é descartável e a produção começa vazia: processos já criados nas versões antigas dos templates não ganham a fase nova, e nada é migrado.
- A consolidação, o quórum, o painel comparativo e o pedido de esclarecimento ficam para a #33; a deliberação e a publicação, para a #34. A ligação entre rótulo cego e laboratório real, de que a #33 pode precisar no pedido de esclarecimento, fica com ela.
- Outros materiais da RF049 (formulário de submissão, plano estatístico, protocolo) ficam fora: o formulário identifica o proponente, e a #32 delimita a avaliação aos dados brutos e às métricas.
- O apoio de IA ao parecer (RF053) fica fora.
- As métricas são descritivas e provisórias. O módulo estatístico (RF055 a RF058) pode substituí-las por análises definidas no plano estatístico.
- A avaliação não tem prazo (`sla_hours`): nenhuma fonte define um.
