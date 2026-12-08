# Feature Specification: Fechamento da bancada (resultados e destinação das amostras)

**Feature Branch**: `feat/055-bench-closure`

**Created**: 2026-12-07

**Status**: Draft

**Input**: User description: "Fazer as issues #30 (upload de resultados obtidos) e #31 (confirmação de devolução/descarte de amostras) numa spec só, a segunda do roteiro das issues abertas. Evitar débitos e lacunas técnicas, complexidade e abstração desnecessárias."

## Contexto

**CONFIRMADO** (código em `develop`, `8d5407a`):

| Ponto | Comportamento atual |
|---|---|
| Etapa 3 | A fase `phase_3_validation_execution` dos cinco templates de processo tem `sample_receipt` (por laboratório, editada por `participating_laboratory`, depende de `structure_approval`) e `sample_receipt_resolution` (do `sample_selection_group`, aberta por evento). Nenhuma atividade vem depois do recebimento. |
| Execução por laboratório | O motor abre uma execução por laboratório (Spec 036) e isola cada laboratório nos dados dele (Spec 037). `complete_laboratory_run` (`src/pivma/core/process_engine.py`) conclui a execução vigente e destrava a próxima atividade do mesmo laboratório. Uma dependência por laboratório se resolve com a execução `COMPLETED` ou `WAIVED`. Uma atividade com `custody: true` abre também para o laboratório dispensado. |
| Alert de conclusão | Concluir a execução de um laboratório grava `LABORATORY_RUN_COMPLETED` na linha do tempo e manda o alert `laboratory_run_completed` ao Grupo Gestor e ao Gerente do Estudo. |
| Formulários | As rotas de formulário de atividade respondem `409 invalid_transition` em atividade por laboratório. |
| Template de coleta | O catálogo (`/collection-templates`, Spec 041) guarda colunas (`text`, `integer`, `decimal`, `date`, `select`), `min_experiments` e `min_replicates`. O arquivo-modelo (CSV UTF-8 com BOM e `;`, ou `.xlsx`) começa com `codigo_amostra`, `experimento` e `replica` e segue com as chaves técnicas das colunas. Só quem tem `collection_templates.manage` (Admin e BraCVAM) lê o catálogo. |
| Vínculo do template | `POST /processes` aceita `collection_template_id` só de quem gere o catálogo. Nenhuma rota vincula depois. A estrutura do template trava quando a Etapa 3 de um processo vinculado começa. |
| Homologação | `structure_approval` lista pendências por ponto e recusa a aprovação com `409 structure_pending` enquanto houver alguma (Specs 042 e 050). |
| Frascos | Cada frasco é um código cego (`BlindSampleCode`) de uma substância para um laboratório. O recebimento (`SampleReceipt`, Spec 040) grava abertura, temperatura, estado e conformidade, sem quantidade. A substância tem `vial_nominal_quantity` e `vial_unit` opcionais. O reenvio cria um código novo e exclui o antigo; o recebimento do frasco antigo continua gravado. |
| Matriz de acesso | `src/pivma/access_matrix.yaml` (Spec 051) diz quem acompanha, vê e edita cada atividade, e quem alcança as execuções de todos os laboratórios. Atividade sem linha na matriz fica invisível. |

**CONFIRMADO** (`docs/observacoes-e-pendencias.md`, seção do template de coleta): a leitura do arquivo-modelo pelo laboratório ficou para a #30, e a #30 precisa decidir como o processo sem template recebe um.

## Clarifications

### Session 2026-12-07

- Q: Como o processo sem template de coleta recebe um? → A: Por uma rota nova, só para quem gere o catálogo (Admin e BraCVAM), que vincula ou troca o template enquanto a Etapa 3 do processo não começou. A homologação da estrutura passa a listar a pendência `collection_template_missing` quando o processo tem a atividade de resultados e nenhum template, e não aprova com ela. Decisão do usuário em 2026-12-07.
- Q: De onde vem a quantidade recebida do balanço de massa? → A: O laboratório informa, frasco a frasco, o recebido, o consumido e o destinado (descartado ou devolvido). A quantidade nominal da definição de amostras aparece só como referência. As Specs 031 e 040 não mudam. Decisão do usuário em 2026-12-07.
- Q: Como funciona a assinatura eletrônica do termo? → A: Pelo aceite explícito do termo pela conta autenticada, como no sistema PACTO da Fiocruz: o envio exige o aceite, e o sistema grava quem aceitou, quando e o texto aceito. Assinatura pelo gov.br fica fora: a validação externa não tem caminho definido. Decisão do usuário em 2026-12-07.
- Q: Quem vê os resultados de um laboratório? → A: O próprio laboratório vê os seus. Estatístico, Grupo Gestor, Gerente do Estudo, Admin e BraCVAM veem os de todos os laboratórios. Os resultados chegam identificados só pelo código cego. O acesso do avaliador ad hoc fica para a spec da avaliação ad hoc (#32). Decisão do usuário em 2026-12-07.
- Q: Por que as duas issues numa spec só? → A: As duas são as últimas atividades por laboratório da Etapa 3, encadeadas, com as mesmas regras de execução, isolamento e matriz. Roteiro das issues abertas, aprovado pelo usuário em 2026-12-02.
- Q: Por que o número 055? → A: A 053 é a das referências nas respostas, e a decisão 1 dessa seção reserva a 054 para a remoção dos campos obsoletos. Decisão da equipe de backend em 2026-12-07.
- Q: Como as atividades novas se encaixam na Etapa 3? → A: Duas atividades por laboratório, editadas por `participating_laboratory`, nos cinco templates de processo: `results_upload` depende de `sample_receipt`; `sample_disposal` depende de `results_upload` e tem `custody: true`. O laboratório dispensado pula os resultados e ainda presta contas dos frascos. Concluir `sample_disposal` encerra a participação do laboratório na bancada. Decisão da equipe de backend em 2026-12-07.
- Q: O upload grava os resultados de uma vez? → A: Não. Cada upload substitui o rascunho do laboratório e devolve a prévia com os erros por linha e coluna. Uma ação separada confirma o rascunho sem erros, grava os resultados e conclui a execução. Depois da confirmação, upload e confirmação respondem `409`. Decisão da equipe de backend em 2026-12-07, a partir do critério "prévia antes da confirmação final" da #30.
- Q: Quais códigos o arquivo precisa trazer? → A: Todos os códigos cegos ativos do laboratório no processo, e só eles. Cada código precisa de pelo menos `min_experiments` experimentos distintos, e cada experimento de pelo menos `min_replicates` réplicas distintas. A combinação (código, experimento, réplica) não se repete. Decisão da equipe de backend em 2026-12-07: o mínimo de réplicas só faz sentido se cada frasco tiver resultado.
- Q: Que formatos o parser aceita? → A: CSV em UTF-8 (com ou sem BOM) ou ISO-8859-1, com separador `;` ou `,`, e `.xlsx` (primeira planilha). Decimal aceita ponto ou vírgula. Data aceita `AAAA-MM-DD`, `DD/MM/AAAA` e a célula de data do Excel. O arquivo tem no máximo 5 MB e 10.000 linhas de dados. Decisão da equipe de backend em 2026-12-07; os limites protegem o servidor de arquivo gigante.
- Q: O método de destinação é por laboratório ou por frasco? → A: Por frasco: `certified_disposal`, `autoclaving`, `incineration` ou `return`. A devolução exige o código de rastreio. Substâncias diferentes pedem destinações diferentes. Decisão da equipe de backend em 2026-12-07.
- Q: Quais frascos entram no inventário? → A: Todos os frascos que o laboratório recebeu no processo, inclusive o frasco antigo de um reenvio, porque ele continua no laboratório. Laboratório sem frasco recebido (dispensado antes do recebimento) envia o inventário vazio com o aceite do termo. Decisão da equipe de backend em 2026-12-07.
- Q: O MTR é obrigatório? → A: Não. A #31 pede o MTR "quando aplicável", e nenhuma fonte diz quando. O laboratório anexa um PDF opcional antes de enviar. Decisão da equipe de backend em 2026-12-07.
- Q: A feature manda e-mail ou alert novo? → A: Não. As duas atividades concluem pela execução por laboratório, que já manda `laboratory_run_completed` ao Grupo Gestor e ao Gerente do Estudo, e a abertura da tarefa já avisa o laboratório (`task_opened`). Decisão da equipe de backend em 2026-12-07.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Laboratório envia os resultados (Priority: P1)

Depois de concluir o recebimento, o laboratório participante baixa o arquivo-modelo do processo, preenche os resultados brutos de cada frasco e faz o upload em CSV ou Excel. A API devolve a prévia com cada erro apontado por linha e coluna. Com o arquivo sem erros, o laboratório confirma, e os resultados ficam disponíveis para consulta.

**Why this priority**: é o dado que a Etapa 4 avalia (RF042, RF045). Sem ele, o processo para na bancada.

**Independent Test**: levar um processo até o recebimento concluído pelo laboratório A, baixar o arquivo-modelo, enviar um CSV com `;` e decimal com vírgula, conferir a prévia sem erros, confirmar e ler os resultados como laboratório A e como Estatístico.

**Acceptance Scenarios**:

1. **Given** o laboratório A com a tarefa de resultados aberta, **When** ele baixa o arquivo-modelo do processo em CSV ou Excel, **Then** recebe o cabeçalho do template de coleta vinculado.
2. **Given** um CSV válido (UTF-8 ou ISO-8859-1, `;` ou `,`), **When** o laboratório A faz o upload, **Then** a API responde `200` com a prévia das linhas, nenhum erro e o rascunho gravado.
3. **Given** um `.xlsx` equivalente ao CSV válido, **When** o laboratório A faz o upload, **Then** a prévia é igual à do CSV.
4. **Given** um arquivo com uma coluna fora de ordem, faltando ou sobrando, **When** o laboratório faz o upload, **Then** a prévia aponta o erro de cabeçalho com a coluna, e o rascunho fica com erro.
5. **Given** uma célula com valor fora do tipo da coluna (decimal, inteiro, data ou opção de `select`) ou uma coluna obrigatória vazia, **When** o laboratório faz o upload, **Then** a prévia aponta a linha do arquivo, a chave da coluna e o motivo, nos dois formatos.
6. **Given** uma linha com código cego de outro laboratório, código inexistente ou código excluído, **When** o laboratório A faz o upload, **Then** a prévia aponta a linha como código que não pertence ao laboratório, sem dizer a qual laboratório o código pertence.
7. **Given** um código do laboratório sem o mínimo de experimentos ou de réplicas, ou um código ausente do arquivo, **When** o laboratório faz o upload, **Then** a prévia aponta o código e o mínimo exigido.
8. **Given** uma combinação (código, experimento, réplica) repetida, **When** o laboratório faz o upload, **Then** a prévia aponta as linhas repetidas.
9. **Given** um rascunho sem erros, **When** o laboratório confirma, **Then** a API grava os resultados, conclui a execução do laboratório, abre a destinação das amostras para ele e manda o alert `laboratory_run_completed` ao Grupo Gestor e ao Gerente do Estudo.
10. **Given** um rascunho com erro, **When** o laboratório confirma, **Then** a API responde `409 results_draft_invalid` e não grava resultado. Sem rascunho, a API responde `404 results_draft_not_found`.
11. **Given** os resultados confirmados, **When** o laboratório faz novo upload ou confirma de novo, **Then** a API responde `409`.
12. **Given** os resultados confirmados do laboratório A, **When** o Estatístico, o Grupo Gestor, o Gerente do Estudo, o Admin ou o BraCVAM consultam, **Then** recebem as linhas por código cego, sem nome químico, CAS ou substância.
13. **Given** os resultados do laboratório A, **When** o laboratório B, o proponente ou o Grupo de Seleção consultam, **Then** a API responde `404` sem revelar se o laboratório A tem resultados: o laboratório B recebe a mesma resposta de um laboratório sem resultados, e quem não vê a atividade recebe `404` em todas as leituras.

---

### User Story 2 - Processo recebe o template de coleta antes da Etapa 3 (Priority: P1)

O BraCVAM ou o Admin vincula um template de coleta a um processo que nasceu sem ele, ou troca o vinculado, enquanto a Etapa 3 não começou. A homologação da estrutura não aprova processo sem template.

**Why this priority**: sem template, o laboratório não tem contra o que validar o arquivo. O proponente cria processo sem template, então a jornada principal depende deste vínculo.

**Independent Test**: criar o processo como proponente, tentar aprovar a homologação e ver a pendência; vincular o template como BraCVAM e aprovar.

**Acceptance Scenarios**:

1. **Given** um processo sem template de coleta e a Etapa 3 sem começar, **When** o BraCVAM ou o Admin vinculam um template do catálogo, **Then** a API responde `200`, o processo passa a mostrar o template e a linha do tempo registra o vínculo.
2. **Given** um processo com template e a Etapa 3 sem começar, **When** o BraCVAM troca o template, **Then** o processo passa a usar o novo.
3. **Given** a Etapa 3 do processo começou, **When** alguém tenta vincular ou trocar o template, **Then** a API responde `409`.
4. **Given** um usuário sem `collection_templates.manage` (inclusive o Grupo Gestor e o proponente), **When** tenta vincular, **Then** a API responde `403`.
5. **Given** um processo com a atividade de resultados e sem template, **When** a homologação da estrutura é consultada ou aprovada, **Then** o painel lista `collection_template_missing` e a aprovação responde `409 structure_pending`.

---

### User Story 3 - Laboratório presta contas dos frascos (Priority: P2)

Depois dos resultados (ou da dispensa), o laboratório informa, para cada frasco recebido, quanto recebeu, consumiu e destinou, e o método de destinação. Ele pode anexar o MTR em PDF, aceita o termo e envia. O envio encerra a participação do laboratório na bancada.

**Why this priority**: fecha a cadeia de custódia (#31), mas depende dos frascos recebidos e não bloqueia a avaliação dos resultados.

**Independent Test**: com os resultados do laboratório A confirmados, consultar o inventário, enviar o balanço fechado com o aceite do termo e conferir a execução concluída e o registro com quem aceitou e quando.

**Acceptance Scenarios**:

1. **Given** o laboratório A com a tarefa de destinação aberta, **When** consulta o inventário, **Then** recebe cada frasco recebido, com código cego, quantidade e unidade nominais (quando houver) e o texto do termo vigente.
2. **Given** um balanço em que consumido mais destinado é igual ao recebido em cada frasco, o método de cada frasco e o termo aceito, **When** o laboratório envia, **Then** a API responde `201`, grava o registro com o texto do termo, quem aceitou e quando, conclui a execução do laboratório e manda o alert `laboratory_run_completed`.
3. **Given** um frasco em que consumido mais destinado diverge do recebido, **When** o laboratório envia, **Then** a API responde `422` apontando o frasco, e nada é gravado.
4. **Given** uma quantidade negativa, **When** o laboratório envia, **Then** a API responde `422`.
5. **Given** o termo não aceito, um frasco recebido ausente do envio, um frasco que o laboratório não recebeu ou a devolução sem código de rastreio, **When** o laboratório envia, **Then** a API responde `422` com o motivo.
6. **Given** a tarefa aberta, **When** o laboratório anexa o MTR em PDF, **Then** o anexo fica no registro; outro formato responde `422` e arquivo acima do limite de anexos, `413`.
7. **Given** um laboratório dispensado, **When** a dispensa resolve os resultados dele, **Then** a destinação abre para ele, e o envio com inventário vazio e o termo aceito conclui a execução.
8. **Given** a destinação enviada, **When** o laboratório envia de novo ou anexa outro MTR, **Then** a API responde `409`.
9. **Given** o registro do laboratório A, **When** o laboratório B o consulta, **Then** a API responde como se o laboratório A não tivesse registro; Admin, BraCVAM, Grupo Gestor, Gerente do Estudo e Grupo de Seleção veem o de todos os laboratórios.

---

### Edge Cases

- Arquivo vazio, `.xls` antigo, planilha corrompida ou `.xlsx` cujo conteúdo não é uma planilha `.xlsx`: `400 empty_file` (vazio), `422 extension_not_allowed` (`.xls`) ou `422 invalid_results_file` (os outros), sem `500` e sem rascunho. Arquivo só com o cabeçalho abre e vira rascunho com o erro de código ausente.
- CSV em ISO-8859-1 com acento no texto: o texto chega correto na prévia.
- Célula do Excel com fórmula: vale o valor calculado gravado no arquivo; sem valor gravado, a célula conta como vazia.
- Linha toda vazia no meio do arquivo: ignorada, sem erro; a numeração das linhas da prévia segue a do arquivo.
- O laboratório perde a designação entre o upload e a confirmação: a confirmação responde como a de quem não tem acesso.
- Dois uploads simultâneos do mesmo laboratório: fica um só rascunho, o do último upload gravado.
- Confirmação e dispensa do mesmo laboratório ao mesmo tempo: uma vence; a execução não fica concluída e dispensada.
- Processo encerrado, arquivado ou retirado: upload, confirmação, vínculo e destinação respondem como as outras escritas em processo imutável.
- Gestão do processo reabre a execução de resultados de um laboratório (Spec 036): a execução nova recebe upload e confirmação do zero; os resultados da execução anterior continuam gravados e são os consultados até a nova confirmação. O mesmo vale para a destinação.
- Template de coleta com coluna `select`: o valor precisa ser uma das opções, comparado sem diferença de maiúsculas e espaços nas pontas.

## Requirements *(mandatory)*

### Functional Requirements

**Atividades e matriz**

- **FR-001**: Os cinco templates de processo MUST ganhar, na fase `phase_3_validation_execution`, `results_upload` (por laboratório, depende de `sample_receipt` concluída) e `sample_disposal` (por laboratório, `custody: true`, depende de `results_upload` concluída).
- **FR-002**: A matriz de acesso MUST ganhar as linhas das duas atividades: edição só por `participating_laboratory`, no próprio laboratório. Em `results_upload`, Estatístico, Grupo Gestor, Gerente do Estudo, Admin e BraCVAM veem as execuções de todos os laboratórios. Em `sample_disposal`, Admin, BraCVAM, Grupo Gestor, Gerente do Estudo e Grupo de Seleção veem as de todos os laboratórios. O acompanhamento segue o de `sample_receipt`.

**Vínculo do template de coleta**

- **FR-003**: Quem tem `collection_templates.manage` MUST poder vincular ou trocar o template de coleta de um processo enquanto nenhuma atividade da Etapa 3 do processo abriu execução. Depois disso, a API responde `409`.
- **FR-004**: O vínculo MUST gravar `COLLECTION_TEMPLATE_LINKED` na linha do tempo, com o template anterior e o novo, visível a quem vê a linha do tempo do processo.
- **FR-005**: A homologação da estrutura MUST listar `collection_template_missing` quando o processo tem `results_upload` e nenhum template de coleta, e recusar a aprovação enquanto a pendência existir.

**Resultados**

- **FR-006**: Quem vê `results_upload` na matriz MUST poder consultar, pelo processo, as colunas do template vinculado (rótulo, chave, tipo, obrigatoriedade, opções) e os mínimos de experimentos e réplicas, e baixar o arquivo-modelo em CSV ou Excel no formato da Spec 041, sem acesso ao catálogo.
- **FR-007**: O upload MUST aceitar CSV (UTF-8 com ou sem BOM, ou ISO-8859-1; separador `;` ou `,`) e `.xlsx` (primeira planilha), com até 5 MB e 10.000 linhas de dados. Extensão fora da lista, arquivo vazio e arquivo acima do limite respondem com os erros de anexo que já existem (`422 extension_not_allowed`, `400 empty_file`, `413 file_too_large`). O `.xls` antigo cai em `extension_not_allowed`. Arquivo que não abre (planilha corrompida, `.xlsx` cujo conteúdo não é `.xlsx`) ou com mais de 10.000 linhas responde `422 invalid_results_file`. Nenhum desses grava rascunho.
- **FR-008**: O upload MUST conferir o cabeçalho: as três colunas reservadas e depois as chaves técnicas das colunas ativas do template, na ordem e sem sobra.
- **FR-009**: O upload MUST conferir cada célula pelo tipo da coluna: `integer`; `decimal` com ponto ou vírgula; `date` em `AAAA-MM-DD`, `DD/MM/AAAA` ou célula de data do Excel; `select` entre as opções; obrigatória não vazia. `experimento` e `replica` são inteiros maiores ou iguais a 1.
- **FR-010**: O upload MUST recusar a linha com código que não é um código cego ativo do laboratório no processo, sem revelar o dono do código.
- **FR-011**: O upload MUST exigir todos os códigos ativos do laboratório, cada um com pelo menos `min_experiments` experimentos e cada experimento com pelo menos `min_replicates` réplicas, sem repetir (código, experimento, réplica).
- **FR-012**: O upload MUST gravar o arquivo como rascunho do laboratório, substituir o rascunho anterior e responder com a prévia: as linhas lidas, com os valores normalizados, e a lista de erros, cada um com linha do arquivo (ou cabeçalho), chave da coluna quando houver, código e mensagem.
- **FR-013**: A confirmação MUST aceitar só o rascunho sem erros, gravar os resultados, concluir a execução pelo motor (`complete_laboratory_run`) e registrar `RESULTS_SUBMITTED` na linha do tempo, na mesma transação.
- **FR-014**: Depois da confirmação, upload e confirmação MUST responder `409`.
- **FR-015**: A consulta dos resultados MUST devolver as linhas confirmadas por código cego a quem a matriz dá leitura sobre a execução do laboratório. O rascunho e a prévia ficam só com o próprio laboratório. Nenhuma resposta traz nome químico, CAS, SDS ou substância.

**Destinação das amostras**

- **FR-016**: O laboratório com a execução de `sample_disposal` aberta MUST poder consultar o inventário: os frascos que recebeu no processo, com código cego e quantidade e unidade nominais quando houver, e o texto do termo vigente.
- **FR-017**: O envio MUST trazer, para cada frasco do inventário e só para eles: recebido, consumido e destinado (decimais maiores ou iguais a zero), a unidade, o método (`certified_disposal`, `autoclaving`, `incineration`, `return`) e, na devolução, o código de rastreio.
- **FR-018**: O envio MUST recusar com `422` o frasco em que consumido mais destinado difere do recebido, sem tolerância, e o envio sem o aceite do termo.
- **FR-019**: O envio aceito MUST gravar o registro com os itens, o texto do termo aceito, quem aceitou e quando, concluir a execução pelo motor e registrar `SAMPLE_DISPOSAL_SUBMITTED` na linha do tempo, na mesma transação.
- **FR-020**: Antes do envio, o laboratório MUST poder anexar um MTR em PDF (um só; o novo substitui o anterior). Depois do envio, anexo e envio respondem `409`.
- **FR-021**: A consulta do registro MUST seguir a matriz: o laboratório vê o seu; os cargos de FR-002 veem o de todos.

**Regras comuns**

- **FR-022**: Toda escrita desta feature MUST exigir origem confiável quando a sessão vier do cookie e MUST respeitar processo imutável, como as demais escritas em processo.
- **FR-023**: Quem não alcança a execução do laboratório MUST receber a mesma resposta de um laboratório sem execução (Spec 037, FR-001). Na leitura de resultado ou de registro de outro laboratório, a resposta fora do alcance é igual, em status e corpo, à do laboratório sem envio confirmado ou sem registro.
- **FR-024**: A feature MUST NOT mandar e-mail nem criar tipo novo de alert; os avisos vêm da abertura de tarefa e da conclusão da execução, que já existem.
- **FR-025**: O manual MUST descrever as rotas, erros, eventos, permissões e o escopo novos.

### Key Entities

- **Envio de resultados do laboratório**: um por execução de `results_upload`. Guarda o arquivo original, o formato, as linhas normalizadas, os erros, o estado (rascunho ou confirmado) e quem confirmou e quando.
- **Registro de destinação**: um por execução de `sample_disposal`. Guarda os itens por frasco (recebido, consumido, destinado, unidade, método, rastreio), o MTR opcional, o texto do termo aceito, quem aceitou e quando.
- **Termo de destinação**: texto versionado no código, copiado para o registro no aceite.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Um laboratório leva um processo do recebimento concluído aos resultados confirmados e à destinação enviada só com as rotas desta feature, nos dois formatos de arquivo.
- **SC-002**: Cada arquivo divergente da matriz de testes (cabeçalho, tipo, código alheio, mínimo, repetição, codificação) recebe ao menos um erro com linha e coluna, sem `500`.
- **SC-003**: Nenhuma resposta desta feature traz nome químico, CAS, SDS ou o laboratório dono de um código alheio, conferido por teste para cada cargo.
- **SC-004**: Um laboratório não lê nem altera resultado ou registro de outro laboratório, conferido por teste.
- **SC-005**: Depois da confirmação ou do envio, nenhuma rota altera o que foi gravado.
- **SC-006**: Os testes da matriz de acesso cobrem as duas atividades novas. A referência de caracterização muda só nas entradas das duas atividades novas.

## Assumptions

- O banco do preview é descartável e a produção começa vazia: processos já criados nas versões antigas dos templates não ganham as atividades novas, e nada é migrado.
- O laboratório baixa o arquivo-modelo pelo processo, sem acesso ao catálogo.
- Colunas derivadas e a semântica de "ensaios fracassados" continuam fora (decisão 4 do template de coleta).
- A avaliação dos resultados, a quebra do cegamento e o acesso do avaliador ad hoc ficam para a #32.
- O texto do termo é provisório e vive no código; o BraCVAM pode pedir outro texto depois da apresentação.
