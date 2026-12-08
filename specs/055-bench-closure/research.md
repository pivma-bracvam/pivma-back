# Research: Fechamento da bancada (Spec 055)

Código de referência: `develop` em `8d5407a`.

## R1. Onde as atividades entram

- **Decision**: `results_upload` e `sample_disposal` entram na fase `phase_3_validation_execution` dos cinco YAMLs de `src/pivma/templates_data/`, depois de `sample_receipt_resolution`, com `execution_scope: "per_laboratory"` e `assigned_role: "participating_laboratory"`. `results_upload` depende de `sample_receipt` (`COMPLETED`); `sample_disposal` depende de `results_upload` (`COMPLETED`) e declara `custody: true`. A `version` de cada template sobe 1.
- **Rationale**: o motor já resolve dependência por laboratório pela execução `COMPLETED` ou `WAIVED` (`RESOLVED_RUN_STATUSES`) e abre atividade de custódia para o laboratório dispensado (`_try_start_laboratory_run`). `validate_execution_scopes` aceita as duas, porque ambas alcançam `sample_definition` pela cadeia de dependências e `participating_laboratory` as edita na matriz. Nenhum `CHECK` restringe `activity_type`.
- **Alternatives considered**: um tipo genérico de "formulário por laboratório" nas rotas de `forms.py`. Recusado: o upload não é formulário de campos, e a destinação tem itens por frasco. Estender `forms.py` mexeria no contrato de rotas que hoje respondem `409` e não ganharia nada.

## R2. Matriz de acesso

- **Decision**: duas linhas novas em `src/pivma/access_matrix.yaml`, `version: 2`:

  ```yaml
  results_upload:
    track: *participants
    view: [admin, bracvam, statistician, group_manager, study_manager]
    edit: [participating_laboratory]
    all_laboratories:
      track: [admin, bracvam, group_manager, study_manager, sponsor, statistician]
      view: [admin, bracvam, statistician, group_manager, study_manager]
      edit: []

  sample_disposal:
    track: *participants
    view: [admin, bracvam, group_manager, study_manager, sample_selection_group]
    edit: [participating_laboratory]
    all_laboratories:
      track: [admin, bracvam, group_manager, study_manager, sponsor, sample_selection_group]
      view: [admin, bracvam, group_manager, study_manager, sample_selection_group]
      edit: []
  ```

- **Rationale**: o carregador exige que todo cargo de `all_laboratories.<nível>` tenha a concessão do nível; quem vê de todos os laboratórios precisa estar nas duas listas. O `track` de todos os laboratórios repete o de `sample_receipt` e acrescenta quem passa a ver.
- **Alternatives considered**: deixar o Estatístico só no `view`. Recusado: sem `all_laboratories`, o cargo sem laboratório não alcança execução nenhuma.

## R3. Caracterização da matriz

- **Decision**: a referência `tests/api/routers/data/access_matrix_characterization.json` é gerada de novo. Um teste unitário curto não cabe aqui; a revisão confere, com o mesmo script usado no merge da 052, que a diferença está só nas entradas de `results_upload` e `sample_disposal`.
- **Rationale**: o processo da caracterização usa o template 1 real (`tests/factories/access_matrix_factory.py`). As atividades novas aparecem no andamento e nas tarefas de cada cargo.

## R4. Vínculo do template de coleta

- **Decision**: `PUT /processes/{id}/collection-template`, corpo `{"collection_template_id": "<uuid>"}`, só com `collection_templates.manage`. Sob `_lock_process`, a rota confere processo mutável e a Etapa 3 do processo sem execução (a mesma consulta de `locked_template_ids`, filtrada pelo processo), grava o vínculo e `COLLECTION_TEMPLATE_LINKED` (sem execução, `context_data` com `previous_collection_template_id` e `collection_template_id`). Etapa 3 começada responde `409 stage_3_started`; template inexistente, `404`.
- **Rationale**: a aprovação da homologação, que abre a Etapa 3, também trava o processo; as duas se serializam. Vincular não muda a estrutura do template, então a rota não trava a linha dele. Evento sem execução passa por `_visible_events` como os demais eventos de processo.
- **Alternatives considered**: `PATCH /processes/{id}` com o campo. Recusado: a rota de alteração do processo tem regras próprias de proponente e submissão; misturar o vínculo nelas acopla permissões diferentes.

## R5. Pendência na homologação

- **Decision**: `_pending_by_point` (`structure_approval_service.py`) acrescenta `collection_template_missing` ao ponto `sample_definition` quando o processo tem atividade `results_upload` e `collection_template_id` nulo. A recusa usa o `409 structure_pending` existente.
- **Rationale**: o ponto `sample_definition` já carrega as pendências das amostras por laboratório, e o arquivo de resultados é indexado pelos códigos que ele gera. Processos de versões antigas (sem `results_upload`) não ganham a pendência.
- **Impacto nos testes**: os helpers que aprovam a homologação (`tests/factories/structure_approval_factory.py`, `tests/integration/journeys/sample_steps.py`) passam a criar o processo com template de coleta, como BraCVAM.

## R6. Laboratório de quem envia

- **Decision**: na escrita, o laboratório é o único de `effective_laboratory_ids(user, processo)`. A Spec 052 garante no máximo um cargo ativo por processo, e só `participating_laboratory` edita. Sem laboratório efetivo ou sem execução vigente, a rota responde `404` com `LABORATORY_RUN_NOT_FOUND`, como `complete_laboratory_run`.
- **Rationale**: o caminho não precisa de `laboratory_id` para quem envia, e ninguém consegue enviar em nome de outro laboratório.

## R7. Leitura do arquivo

- **Decision**: o arquivo vai para o disco pelo `store_upload` de `attachment_service`, com teto de 5 MB, como `Artifact` da execução (`key='results_file'`). O parser lê os bytes gravados:
  - **CSV**: decodifica `utf-8-sig`; em `UnicodeDecodeError`, `latin-1`. O separador é `;` quando a linha de cabeçalho tem `;`, senão `,`. `csv.reader` com o separador escolhido.
  - **XLSX**: `openpyxl.load_workbook(read_only=True, data_only=True)`, `worksheets[0]`, `iter_rows(values_only=True)`. Fórmula sem valor gravado chega como `None` e conta como vazia.
  - Linha toda vazia é pulada; a numeração segue a do arquivo (cabeçalho na linha 1).
  - Extensão, vazio e tamanho usam os erros de `attachment_service` (`extension_not_allowed`, `empty_file`, `file_too_large`). Mais de 10.000 linhas de dados, arquivo sem nem o cabeçalho ou falha ao abrir responde `422 invalid_results_file`. Nos dois casos a transação desfaz o `Artifact`; o arquivo já gravado no disco é removido com `remove_file_best_effort`, porque nenhum registro aponta para ele.
- **Dependência nova**: `defusedxml`. O `openpyxl` usa o parser protegido quando o pacote está instalado (`openpyxl.xml.DEFUSEDXML`); hoje está `False`, e o `.xlsx` vem de usuário. Um teste confere `DEFUSEDXML is True`.
- **Alternatives considered**: `pandas`. Recusado: dependência pesada para ler uma planilha; `csv` e `openpyxl` já resolvem.

## R8. Validação e normalização

- **Decision**: uma função pura `validate_results(header, rows, columns, codes, minimums)` devolve as linhas normalizadas e a lista de erros. Regras:
  - Cabeçalho igual a `RESERVED_COLUMN_KEYS + chaves das colunas ativas`, após `strip()`. Divergência gera um erro `header_mismatch` na linha 1 por coluna fora do lugar, faltando ou sobrando, e a validação para aí.
  - `codigo_amostra`: `strip()`, maiúsculas; precisa estar entre os códigos ativos do laboratório (`unknown_code`, sem dizer o dono).
  - `experimento`, `replica`, `integer`: inteiro sem casas, de 1 (reservadas) ou qualquer (`integer`) até `MAX_INTEGER`.
  - `decimal`: aceita `1.5`, `1,5`, sem separador de milhar; vira texto canônico com ponto (`Decimal` normalizado). Excel numérico entra direto.
  - `date`: `AAAA-MM-DD`, `DD/MM/AAAA` ou `datetime`/`date` do Excel; vira `AAAA-MM-DD`.
  - `select`: compara com `strip()` e `casefold()`; grava a opção como está no template.
  - Obrigatória vazia: `required_missing`. Opcional vazia: `null`.
  - Depois das células: `duplicate_row` por (código, experimento, réplica); por código ativo, `missing_code`, `below_min_experiments` e `below_min_replicates`.
  - Cada erro: `line` (ou `null` para erro de código inteiro), `column` (ou `null`), `code`, `message`. A mensagem não repete o valor enviado (constituição III).
- **Teto da resposta**: a prévia traz `error_count` e os 500 primeiros erros, por linha. O rascunho guarda o mesmo recorte.
- **Rationale**: função pura testa a matriz de casos sem banco nem HTTP. O recorte evita resposta de dezenas de MB num arquivo todo errado.

## R9. Rascunho e confirmação

- **Decision**: uma linha de `laboratory_result_submissions` por execução de `results_upload`. O upload, sob `_lock_process`, cria ou substitui o rascunho da execução vigente (`status='DRAFT'`): novo `Artifact`, linhas, erros, contagens. O `Artifact` anterior fica com `status='SUPERSEDED'` e não é apagado (constituição II). A confirmação, sob a mesma trava, exige `status='DRAFT'` e `error_count == 0`, marca `SUBMITTED`, grava `submitted_at` e `submitted_by`, registra `RESULTS_SUBMITTED` e chama `complete_laboratory_run`, tudo numa transação.
- **Erros**: sem rascunho, `404 results_draft_not_found`; rascunho com erro, `409 results_draft_invalid`; execução não `IN_PROGRESS` (confirmada, dispensada, bloqueada), `409 invalid_transition`.
- **Concorrência**: `_lock_process` serializa upload, confirmação, dispensa e reabertura do mesmo processo. Índice único parcial em `activity_run_id` (`deleted_at` nulo) garante um registro por execução.
- **Reabertura**: `reopen_laboratory_run` cria execução nova; o upload seguinte cria registro novo nela. A consulta dos resultados devolve o último `SUBMITTED` do laboratório, com `run_number`.

## R10. Destinação

- **Decision**: `sample_disposals` (um por execução de `sample_disposal`) e `sample_disposal_items` (um por frasco). O inventário são os `SampleReceipt` do laboratório no processo, inclusive os de código excluído por reenvio (`skip_soft_delete_filter`). Quantidades em `Numeric(18, 6)`; o corpo usa `Decimal` com `ge=0`, `max_digits=18`, `decimal_places=6`. Balanço exato em `Decimal`: `consumed + disposed == received`.
- **Envio**: corpo com `term_accepted: true` (literal) e `items[]` (`code`, `received_quantity`, `consumed_quantity`, `disposed_quantity`, `unit`, `method`, `tracking_code`). O conjunto de códigos tem de ser igual ao do inventário. Erros de item voltam como `422` no formato padrão, com `fields` por índice do item.
- **Termo**: constantes `DISPOSAL_TERM_VERSION = 1` e `DISPOSAL_TERM_TEXT` no serviço. O registro copia texto e versão; o aceite é o `created_by` e o `created_at` do registro, mais `term_accepted_at` explícito.
- **MTR**: `PUT /processes/{id}/sample-disposal/mtr` grava um `Artifact` (`key='sample_disposal_mtr'`) na execução vigente; o anterior fica `SUPERSEDED`. Aceita só extensão `pdf` com os bytes iniciais `%PDF-`; teto `ATTACHMENT_MAX_SIZE_MB`. O envio liga o MTR vigente ao registro.
- **Alternatives considered**: envio multipart com o JSON e o PDF juntos. Recusado: o OpenAPI de formulário com JSON embutido é ruim para o front, e o padrão do repositório (fotos do recebimento) é a rota de anexo separada.

## R11. Respostas

- **Decision**: os schemas novos seguem `manual/referencia/listagens-e-referencias.md`: `laboratory` como `LaboratoryRef`, `submitted_by` e `accepted_by` como `UserRef`, `collection_template` como `CollectionTemplateRef` (novo: `id`, `name`). Listagens no envelope paginado. O `collection_template_id` do detalhe do processo é dívida já registrada no manual e não muda aqui.

## R12. Avisos

- **Decision**: nenhum e-mail nem tipo de alert novo. `_start_laboratory_run` já chama `alert_task_opened`, e `_finish_laboratory_run` já manda `laboratory_run_completed` ao Grupo Gestor e ao Gerente do Estudo.

## R13. Manual

- **Decision**: guia novo `manual/guias/fechar-a-bancada.md` (resultados e destinação, do ponto de vista do laboratório e de quem consulta). Linhas novas em `manual/referencia/rotas.md`, `erros.md`, `eventos.md` e `templates.md` (fase 3). As tabelas de `matriz-de-acesso.md` são geradas do YAML; o texto fixo ao redor é revisado. `manual/explicacao/modelo-de-processo.md` deixa de dizer que `sample_receipt` é a última atividade. O vínculo do template e a pendência da homologação vão para `manual/guias/montar-template-de-coleta.md`; o escopo, para `manual/explicacao/escopo.md`; as duas atividades novas, para `manual/explicacao/isolamento-por-laboratorio.md`. `poe docs-build` na entrega.
