# Research: Avaliação independente do Comitê ad hoc (Spec 056)

Código de referência: `feat/055-bench-closure` em `be98921`.

## R1. Fase e atividade

- **Decision**: os cinco YAMLs de `src/pivma/templates_data/` ganham, depois da fase 3, a fase `phase_4_evaluation_conclusion` ("Avaliação e Conclusão", `order_index: 4`) com uma atividade:

  ```yaml
  - key: "adhoc_evaluation"
    name: "Avaliação Independente do Comitê ad hoc"
    order_index: 1
    assigned_role: "adhoc_evaluator"
    activity_type: "adhoc_evaluation"
    dependencies:
      - required_activity_key: "results_upload"
        required_status: "COMPLETED"
        condition_type: "ACTIVITY_COMPLETED"
  ```

  A `version` de cada template sobe 1. Sem `sla_hours` e sem `form_template_key`.
- **Rationale**: `_refresh_laboratory_activity` põe `results_upload` em `COMPLETED` quando todo laboratório congelado tem a execução vigente concluída ou dispensada e chama `_advance_dependent_activities`. Para um dependente de escopo de processo, o motor trava, confere as dependências e chama `_activate_activity`, que abre a execução, cria a tarefa do cargo e manda `task_opened` a quem pode agir (FR-003). `validate_execution_scopes` aceita a atividade, que é de processo. Nenhum `CHECK` restringe `activity_type`. A fase começa em `_activate_activity`, que põe a fase `IN_PROGRESS`.
- **Alternatives considered**: a atividade na fase 3. Recusado: o andamento mostraria a avaliação como parte da bancada, e a Etapa 4 do manual e das issues E4 ficaria sem fase. Escopo por parecerista no motor (como o por laboratório). Recusado: exigiria um modo de execução novo, com congelamento de lista, dispensa e reabertura próprios, para o que uma tabela de pareceres por execução resolve.

## R2. Matriz de acesso

- **Decision**: linha nova em `src/pivma/access_matrix.yaml`, `version: 3`:

  ```yaml
  # Fase 4: avaliação do Comitê ad hoc
  adhoc_evaluation:
    track: *participants
    view: [admin, bracvam, group_manager, study_manager]
    edit: [adhoc_evaluator]
  ```

  A referência `tests/api/routers/data/access_matrix_characterization.json` é gerada de novo, e a revisão confere que a diferença está só nas entradas de `adhoc_evaluation`.
- **Rationale**: `edit` dá a tarefa e o alert de abertura só ao comitê. `view` dá à gestão a tarefa, os eventos da execução e as rotas de acompanhamento e de leitura dos pareceres (FR-021, FR-022). Atividade de processo dispensa `all_laboratories`. O Patrocinador, que identifica todos, fica só com o acompanhamento: a #32 não o coloca na leitura dos pareceres.
- **Alternatives considered**: dar `view` ao Estatístico. Recusado: nenhuma fonte o põe na avaliação, e a decisão 3 da spec lista quem lê.

## R3. Rótulos cegos

- **Decision**: tabela `blind_labels` (data-model). `ensure_labels(session, process_id, user_id)` roda no início das rotas de estrutura, dados e métricas da avaliação aberta, antes de qualquer rótulo sair na resposta:
  1. lê os laboratórios com resultado confirmado na execução vigente (R4) e as substâncias dos códigos dessas linhas;
  2. se falta rótulo para algum, trava o processo (`_lock_process`), relê e cria os que faltam com números sorteados (`secrets.SystemRandom().shuffle`) a partir do maior número já usado;
  3. quando cria algum rótulo, grava `ADHOC_LABELS_DRAWN` na execução da avaliação, com `laboratory_count` e `substance_count` (os rótulos criados agora), sem ids nem o mapa entre rótulo e sujeito.

  As leituras comitam a criação na mesma requisição. Sem rótulo novo, nada é gravado. O sorteio fica numa função que os testes trocam por uma ordem fixa.
- **Rationale**: é a primeira abertura do ponto de vista de quem lê: nenhum parecerista vê dado antes de o rótulo existir. O sorteio decide o mascaramento da avaliação, e o motor já registra passos automáticos (`ACTIVITY_UNBLOCKED`), então o sorteio também grava evento (constituição II). O evento leva só contagens, porque o mapa revelaria os laboratórios. Criar no `_activate_activity` exigiria um gancho por tipo de atividade no motor genérico. A trava do processo serializa dois primeiros acessos simultâneos, e os índices únicos garantem um rótulo por sujeito e um número por rótulo. Reabertura reusa os rótulos (FR-004).
- **Alternatives considered**: rótulo derivado de um hash (processo, laboratório). Recusado: a ordem dos números dependeria dos ids, e quem tivesse os ids recalcularia o mapa. Rótulo por execução. Recusado: os pareceres de execuções diferentes falariam de laboratórios diferentes com o mesmo nome.

## R4. Dados confirmados

- **Decision**: `dataset` lê, para `results_upload`, a execução vigente de cada laboratório em `COMPLETED` e o `LaboratoryResultSubmission` `SUBMITTED` dessa execução. Cada linha sai com `laboratory`, `substance`, `experiment`, `replicate` e `values` (as colunas do template, sem `codigo_amostra`), numa listagem `ListPage[AdhocDatasetRow, NoFilters]`, com `sort` `{"by": "laboratory", "order": "asc"}` e desempate por substância, experimento e réplica. As colunas do template de coleta vinculado ao processo (`ResultsColumnPublic`, o mesmo schema da 055) e as listas de rótulos saem em `GET .../adhoc-evaluation/structure`, separadas das linhas, como `GET /processes/{id}/results/template` faz na 055.
- **Rationale**: `_latest_submitted` (055) devolve o último envio confirmado, que pode ser de uma execução substituída quando a gestão reabre e depois dispensa o laboratório. A execução vigente concluída é a fonte que o motor usa para resolver a atividade. O código cego sai porque a decisão 6 da spec o tira; a substância vem do `BlindSampleCode` do código, inclusive o excluído por reenvio, que pode estar nas linhas. O template trava quando a Etapa 3 começa (Spec 042), então as colunas não mudam depois dos resultados.
- **Alternatives considered**: reusar `submission_rows` da 055. Recusado: devolve o código cego e confere o acesso pela matriz de `results_upload`, que o parecerista não tem. Colunas e rótulos no corpo da listagem de linhas. Recusado: o envelope padrão não prevê campos extras, e a 055 já separa colunas e linhas.

## R5. Acesso

- **Decision**: uma função `_evaluator_run(session, process_id, user_id)` resolve as rotas do parecerista:
  1. `matrix.allows(cargos, 'adhoc_evaluation', 'view')` falso: `404` (o mesmo de processo invisível);
  2. sem `adhoc_evaluator` entre os cargos efetivos do usuário no processo (`user_cargos` já filtra revogada, excluída e conta desativada): `403 forbidden`;
  3. execução vigente: a atividade `IN_PROGRESS` tem como vigente a execução `IN_PROGRESS`, e a `COMPLETED` tem a execução `COMPLETED` mais recente. Atividade `BLOCKED` não tem execução vigente, mesmo com uma execução concluída de antes da reabertura (o motor mantém essa execução `COMPLETED` ao bloquear uma atividade de processo, `_reblock_dependents`): `409 invalid_transition`. Com a execução concluída, a leitura fica liberada e a escrita responde `409 adhoc_evaluation_closed`.

  A ordem das respostas segue o contrato: `401`, `403 invalid_origin`, `404`, `403`, `409 invalid_transition` (processo encerrado ou atividade bloqueada), `409 adhoc_evaluation_closed`, `409 adhoc_opinion_submitted`, `422`. O acesso (passos 1 e 2) vem antes de qualquer trava ou checagem de estado: quem não vê a atividade recebe `404` mesmo em processo arquivado, como em `results_service.lock_open_run`, que a Spec 055 chama depois de resolver o acesso. A validação do corpo pelo Pydantic (`422`) roda antes do handler, como em todas as rotas.

  As rotas da gestão (`_reader_run`) fazem o passo 1 e o passo 3; quem tem `view` sem `edit` passa, e o parecerista recebe `403 forbidden`. O encerramento exige `is_process_manager`, que já exclui o Grupo Gestor com conflito de interesse vigente; senão, `403`. A rota de estado faz só o passo 1 e responde `blocked`, `open` ou `closed` pelo status da atividade. A conta desativada não chega a esses passos: `CurrentUser` responde `401 not_authenticated` (`dependencies.py` filtra `deleted_at`).
- **Rationale**: a matriz já decide quem vê a atividade; o cargo efetivo separa o comitê da gestão, como pede FR-015. `invalid_transition` é o código que as rotas de atividade usam para "fora de andamento" (`manual/referencia/erros.md`), sem código novo.
- **Alternatives considered**: `404` também para a gestão nas rotas de dados. Recusado na revisão da spec: a gestão vê a atividade, e o `404` sugeriria processo invisível.

## R6. Parecer e rascunho

- **Decision**: tabela `adhoc_opinions` (data-model), uma linha por (execução, parecerista). `PUT .../opinion` cria ou substitui o rascunho inteiro: `classification` e `justification` são opcionais, campo omitido ou `null` fica vazio, e a justificativa vai até 20.000 caracteres (`422` acima). Cada salvamento grava `ADHOC_OPINION_DRAFT_SAVED` (R10). O número do parecerista (`evaluator_number`) nasce no primeiro salvamento ou anexo, como o maior da execução mais 1, sob a trava do processo. O envio exige os dois campos (justificativa com `strip()` não vazio), grava `status`, `submitted_at`, `updated_by` e o evento, e chama `maybe_close` (R9). Toda escrita resolve o acesso (R5, passos 1 e 2), trava o processo, confere processo mutável e resolve de novo, sob a trava, o acesso, a execução e o parecer.
- **Rationale**: a trava do processo é a mesma das transições por laboratório e serializa envio, encerramento e revogação (R9). O número por ordem do primeiro salvamento é estável e não revela identidade a quem não identifica o parecerista. Substituir o rascunho inteiro segue a semântica do `PUT` e dispensa distinguir campo omitido de `null`. O evento do rascunho segue a constituição II e o precedente de `FORM_DRAFT_SAVED` e `RESULTS_DRAFT_UPLOADED`.
- **Alternatives considered**: guardar o parecer como `FormInstance` de um template de formulário. Recusado: a `FormInstance` é uma por execução, e a avaliação precisa de uma por parecerista; adaptar o motor de formulários mexeria nas rotas de `forms.py`.

## R7. PDF do parecer

- **Decision**: `POST .../opinion/attachment`, `multipart`, igual ao MTR da 055: `validate_extension(..., {'pdf'})`, `store_upload` com `ATTACHMENT_MAX_SIZE_MB`, assinatura `%PDF-` conferida (senão `422 invalid_opinion_file`). `Artifact` com `key='adhoc_opinion_pdf'`, ligado à execução, com `metadata_payload` sem o id do parecerista; o anterior fica `SUPERSEDED`. O primeiro anexo sem rascunho cria o rascunho vazio. Download: `GET .../opinion/attachment` (o próprio) e `GET .../opinions/{evaluator_number}/attachment` (depois do encerramento).
- **Rationale**: reusa o caminho já testado do MTR. O download dos outros vai pelo número, sem o id do artefato, para não expor `created_by` do artefato ao parecerista.
- **Alternatives considered**: vários anexos (RF052 fala em "documentos"). Recusado: a #32 pede "PDF opcional"; vários anexos ficam para quando alguém pedir.

## R8. Métricas

- **Decision**: `compute_metrics(rows, columns)` pura, sem banco. Para cada coluna `integer` ou `decimal` e cada substância:
  - por laboratório: `n`, `mean`, `sd` (`statistics.stdev`, amostral), `cv_percent` (`sd / |mean| * 100`);
  - entre laboratórios: `laboratory_count`, `mean` (média das médias), `sd` (desvio amostral das médias), `cv_percent`.

  O cálculo usa `Decimal` sobre os valores normalizados da 055 (texto com ponto) e arredonda a resposta para 6 casas (`ROUND_HALF_EVEN`), servida como número JSON. `sd` e `cv_percent` saem `null` com menos de duas medidas (ou dois laboratórios); `cv_percent` sai `null` com média zero. Célula vazia não entra.
- **Rationale**: média, desvio e CV por laboratório e entre laboratórios são a repetibilidade e a reprodutibilidade descritivas que a #32 cita (ISO 5725 usa as mesmas grandezas). `Decimal` evita erro de arredondamento binário no teste de referência (SC-005). Sem gravar: os resultados confirmados não mudam enquanto a avaliação está aberta, e a reabertura recalcula sozinha.
- **Alternatives considered**: ANOVA de componentes de variância (sr e sR da ISO 5725-2). Recusado: exige desenho balanceado e decisões estatísticas que são do plano estatístico e do módulo RF056; a spec fixou estatística descritiva. NumPy ou pandas: dependência pesada para quatro fórmulas.

## R9. Encerramento

- **Decision**: `maybe_close(session, process, actor_id)`, chamada com o processo travado:
  1. execução vigente de `adhoc_evaluation` em `IN_PROGRESS`, senão nada;
  2. pareceristas efetivos (`participant_user_ids(..., role_keys=['adhoc_evaluator'])` mais conta ativa) e pareceres `SUBMITTED` da execução;
  3. com ao menos um enviado e todo efetivo entre os que enviaram: `_close(..., reason='all_submitted')`.

  `close_by_manager` confere `is_process_manager`, trava, exige um enviado (`409 adhoc_opinion_missing`) e chama `_close(..., reason='closed_by_manager')`. `_close` chama `_complete_activity_run` e `_advance_dependent_activities` (sem dependentes hoje, pronto para a #33), grava `ADHOC_EVALUATION_CLOSED` e manda `alert_process(kind='adhoc_evaluation_closed', user_ids=Grupo Gestor e Gerente do Estudo efetivos, actor_id=quem encerrou)`; `add_alerts` já tira o autor.

  A revogação (`routers/process_participants.py`) e a desativação de conta (`routers/users.py`) chamam `maybe_close` na mesma transação, com estas travas:

  - **revogação**: só para designação de `adhoc_evaluator`. Logo depois da autorização e antes de qualquer gravação, a rota trava o processo com `_lock_process`. Depois grava `revoked_at`, o evento e o alert como hoje, faz `flush` e chama `maybe_close`, que relê os pareceristas efetivos sob a trava;
  - **desativação**: a rota hoje trava a linha do usuário (`with_for_update`) logo no início. Ela passa a travar antes, em ordem de id, os processos em que a conta tem designação ativa de `adhoc_evaluator`, e só depois a linha do usuário. Depois da desativação e de `ensure_administrator_remains`, chama `maybe_close` em cada um desses processos.
- **Rationale**: as três ações que mudam a conta passam por uma função única e pela trava do processo, então dois envios simultâneos ou envio e encerramento simultâneos se serializam e o segundo vê a execução concluída (SC-006).

  A ordem das travas evita deadlock:
  - a escrita do parecer trava o processo e depois insere linhas com chave estrangeira para o usuário (`adhoc_opinions.evaluator_user_id`, as colunas de auditoria e `alerts.user_id`). Cada inserção pede `FOR KEY SHARE` na linha do usuário;
  - se a desativação travasse primeiro o usuário (`FOR UPDATE`, que bloqueia `FOR KEY SHARE`) e depois o processo, a desativação de um parecerista e o rascunho dele ao mesmo tempo esperariam um pelo outro. Travando primeiro o processo, as duas operações se serializam na mesma ordem;
  - a revogação trava o processo antes de gravar. `PARTICIPANT_REVOKED` aponta para o processo (`audit_events.process_instance_id`), e a inserção pede `FOR KEY SHARE` na linha do processo. Se a revogação gravasse primeiro e travasse depois, duas revogações simultâneas segurariam cada uma o `FOR KEY SHARE` e esperariam uma pela outra para o `FOR UPDATE`;
  - caso aceito: a desativação lê a lista de processos antes de travá-los. Uma designação da mesma pessoa noutro processo, gravada nesse intervalo, fica fora da conferência de encerramento daquele processo. A janela é estreita, e a gestão encerra pela rota própria quando houver parecer enviado. Fechar a janela exigiria travar o processo depois do usuário, a ordem que causa deadlock com a escrita do parecer.
- **Alternatives considered**: tarefa periódica que confere a condição. Recusado: o encerramento sairia atrasado e sem autor, e nada pede isso.

## R10. Linha do tempo

- **Decision**: eventos novos, todos na execução da avaliação: `ADHOC_LABELS_DRAWN` (contexto `laboratory_count`, `substance_count`; R3), `ADHOC_OPINION_DRAFT_SAVED` (contexto `opinion_id`, `evaluator_number`), `ADHOC_OPINION_PDF_ATTACHED` (contexto `opinion_id`, `artifact_id`), `ADHOC_OPINION_SUBMITTED` (contexto `opinion_id`, `evaluator_number`) e `ADHOC_EVALUATION_CLOSED` (contexto `reason`, `submitted_count`). `_visible_events` ganha um filtro: os três eventos de parecer só aparecem ao autor (`event.user_id`) e a quem não tem `adhoc_evaluator` entre os cargos no processo. `ADHOC_LABELS_DRAWN` e `ADHOC_EVALUATION_CLOSED` seguem só a matriz. O autor dos dois segue `_hidden_authors`: quando o autor é um parecerista (o primeiro a abrir os dados, ou o último a enviar), os outros pareceristas não o identificam.
- **Rationale**: o filtro da matriz (`_events_of_visible_runs`) mostra os eventos da execução a todo o comitê, que edita; sem o filtro, um parecerista contaria os rascunhos e os envios dos outros (FR-014). `_hidden_authors` já esconde o autor; o filtro esconde o evento. Nenhum contexto traz laboratório, classificação ou justificativa (FR-025).
- **Alternatives considered**: evento sem execução. Recusado: sairia do filtro da matriz e apareceria a todo participante.

## R11. Respostas

- **Decision**: os schemas novos seguem `manual/referencia/listagens-e-referencias.md`:
  - **pessoa**: `UserRef` (`id`, `username`, `full_name`), só nas respostas da gestão e na auditoria do parecer próprio;
  - **parecer próprio** (`GET`, `PUT`, anexo e envio): é a resposta de um objeto só, então traz o resumo mais a auditoria (`created_at`, `updated_at`, `created_by`, `updated_by` como `UserRef`). Só o próprio parecerista grava o parecer, então a auditoria aponta sempre para ele e não vaza ninguém;
  - **itens de pareceres** (`GET .../opinions`): itens de listagem, sem auditoria, porque a entidade tem resposta de detalhe (o parecer próprio). Para a gestão, `evaluator` (`UserRef`); para o parecerista, `evaluator_number` e `is_mine`, sem `evaluator` e sem `id` do parecer. A rota declara as duas formas (`AdhocOpinionManagerPage | AdhocOpinionPeerPage`);
  - **acompanhamento** (`GET .../evaluators`): item derivado (designação mais parecer), não uma entidade com consulta por id; traz `evaluator`, `status`, `submitted_at` e `active`, sem auditoria;
  - **listagens**: `ListPage[..., NoFilters]`, com `filters_applied: {}` e `sort`. Pareceres: `{"by": "evaluator_number", "order": "asc"}`. Acompanhamento: `{"by": "full_name", "order": "asc"}`, com `full_name` vazio por último e desempate por `username`. Linhas de dados: R4. `per_page` de 1 a 100, padrão 20;
  - **métricas**: relatório calculado, não listagem. O corpo é `{"entries": [...]}`, limitado pelo número de colunas numéricas vezes o de substâncias, sem paginação.
- **Rationale**: a convenção exige referência em vez de id solto, auditoria na resposta de um objeto só e o envelope único nas listagens (constituição, restrições técnicas). `tests/api/routers/test_response_conventions_openapi.py` confere identificadores soltos e auditoria em itens de listagem. A chave `entries` nas métricas evita que um relatório pareça uma listagem sem paginação. Nenhum campo novo é UUID solto além de `id`, então `ALLOWED` não muda.

## R12. Varredura de cegamento

- **Decision**: `tests/api/routers/test_adhoc_blinding_sweep.py` monta um processo com dois laboratórios, dois pareceristas e a avaliação aberta (e depois encerrada), chama como parecerista todas as rotas de leitura de processo que ele alcança (`GET /processes`, o detalhe, `/progress`, `/tasks` do processo e as globais, a linha do tempo, `/participants`, `/alerts` e as rotas da avaliação) e procura no corpo os ids e nomes dos laboratórios, os códigos cegos, os ids das substâncias, o nome químico, o CAS, o lote, o gabarito, o id e o nome do arquivo da SDS, e o id, o username, o nome e o e-mail do proponente e do outro parecerista. A rota de estrutura entra na varredura. Um vazamento encontrado vira correção na rota de origem dentro desta feature.
- **Rationale**: SC-002 pede a varredura, e é ela que pega um campo novo de uma rota antiga que vaze o laboratório.

## R13. Manual

- **Decision**: páginas:
  - nova `manual/guias/avaliar-como-comite-ad-hoc.md` (parecerista e gestão), na navegação do `mkdocs.yml`;
  - `manual/referencia/rotas.md`, `erros.md` (`adhoc_opinion_submitted`, `adhoc_evaluation_closed`, `adhoc_evaluation_in_progress`, `adhoc_opinion_missing`, `invalid_opinion_file`), `eventos.md` (os cinco eventos e a regra de visibilidade), `matriz-de-acesso.md`, `templates.md`;
  - `manual/explicacao/alertas.md` (`adhoc_evaluation_closed`), `modelo-de-processo.md` (fase 4), `amostras-cegas.md` (rótulos cegos) e `escopo.md` (Etapa 4 parcial; RF050, RF051 e RF052).
- **Rationale**: FR-027 e constituição VII. `poe docs-build` confere links e âncoras.

## R14. Migração

- **Decision**: uma revisão depois de `1843c029a03e` cria `blind_labels` e `adhoc_opinions` com `CHECK`, índices únicos parciais (`deleted_at IS NULL`) e chaves estrangeiras. `downgrade` remove as duas. Um teste de migração sobe e desce a revisão.
- **Rationale**: o banco do preview é descartável, e a produção começa vazia: sem migração de dados nem backfill.
