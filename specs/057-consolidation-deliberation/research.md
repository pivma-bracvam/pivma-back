# Research: Consolidação técnica e deliberação final (Spec 057)

Código de referência: `feat/056-adhoc-evaluation` em `e4014af`. As decisões de produto estão nas Clarifications da [spec](spec.md); aqui ficam as técnicas.

## R1. Atividades e matriz de acesso

- **Decision**: a fase `phase_4_evaluation_conclusion` dos cinco YAMLs ganha duas atividades de escopo de processo, e a `version` de cada template sobe 1:

  | Chave | `order_index` | `assigned_role` | Depende de (`COMPLETED`) |
  |---|---|---|---|
  | `technical_consolidation` | 2 | `group_manager` | `adhoc_evaluation` |
  | `final_deliberation` | 3 | `bracvam` | `technical_consolidation`, `sample_disposal` |

  A matriz sobe para `version: 4`:

  ```yaml
  technical_consolidation:
    track: *participants
    view: [admin, bracvam, study_manager]
    edit: [group_manager]

  final_deliberation:
    track: *participants
    view: [admin, study_manager]
    edit: [bracvam, group_manager]
  ```
- **Rationale**: o motor já abre a execução, cria a tarefa e manda `task_opened` a quem edita quando as dependências concluem. Ele também bloqueia em cadeia na reabertura dos resultados (`_reblock_dependents`). Com duas dependências concluindo juntas, `_advance_dependent_activities` trava e relê a atividade dependente, e só uma das transações a abre. Os demais cargos só acompanham e não ganham tarefa.
- **Alternatives considered**: uma atividade só, com consolidação e deliberação. Recusado: quem edita é diferente, e a espera por `sample_disposal` travaria também a consolidação.

## R2. Publicação

- **Decision**: `PATCH .../final-deliberation/publication` exige a edição da atividade (`require_activity_access`, que já confere o conflito de interesse) e, depois, o cargo `bracvam` em `user_cargos`; sem ele, `403`. Não exige processo mutável.
- **Rationale**: a matriz não separa "deliberar" de "publicar" na mesma atividade. Publicar muda quem consulta, não o estudo, e por isso vale com o processo encerrado ou arquivado.
- **Alternatives considered**: permissão de RBAC nova. Recusado: pede migração do catálogo para uma regra que já equivale a um cargo. Uma terceira atividade, "publicação". Recusado: a execução dela ficaria aberta num processo encerrado.

## R3. Consulta pública

- **Decision**: `GET /public/methods` e `GET /public/methods/{code}/report`, num router sem `CurrentUser`. A consulta parte de `final_deliberations` com `is_public` e do processo não excluído, e o schema de resposta lista campo a campo o que sai.
- **Rationale**: `ProcessInstance.code` é único e identifica o método sem expor o id. O arquivo sai como `relatorio-tecnico-final-<code>.pdf`, porque o nome original pode trazer o de uma pessoa. Método inexistente e método não publicado respondem o mesmo `404`.
- **Alternatives considered**: abrir `GET /processes` a quem não tem conta. Recusado: um filtro esquecido exporia processo em andamento.

## R4. Onde o veredito fica

- **Decision**: só em `final_deliberations.verdict`. `GET /processes` e `GET /processes/{id}` leem de lá, com uma consulta por página, e o filtro usa subconsulta.
- **Rationale**: um lugar só, sem cópia para divergir.
- **Alternatives considered**: coluna em `process_instances` (duplica); tabela `Decision` (guarda decisões de triagem e de estrutura, com outros resultados e sem PDF).

## R5. Encerramento do processo

- **Decision**: numa transação, a deliberação grava o registro, conclui a execução, cancela as execuções que ainda estejam `IN_PROGRESS`, põe as fases em `COMPLETED` e o processo em `CLOSED`, com `closed_at` e `closure_reason` fixo ("Deliberação final registrada.").
- **Rationale**: a única execução que pode sobrar é a de `sample_receipt_resolution`, quando o laboratório com problema aberto foi dispensado. `closure_reason` chega a todo participante, e por isso não leva a justificativa.

## R6. Painel

- **Decision**: o painel chama `adhoc_evaluation_service.list_opinions`, na forma da gestão, e lê os rótulos de `blind_labels`. Antes do encerramento da avaliação, sai sem pareceres nem laboratórios. Quem tem o cargo `adhoc_evaluator` recebe `403`, mesmo que um perfil lhe dê a leitura.
- **Rationale**: reusa a regra de cegamento da 056 em vez de repeti-la. O bootstrap pode dar um perfil a quem já é parecerista, e esse caminho não passa pela checagem de permissão da 056.

## R7. Relatório em PDF

- **Decision**: `_store_pdf` da 056 vira `store_pdf`, com a chave do artefato e o código de erro como parâmetros. A deliberação usa `final_report` e `invalid_report_file`.
- **Rationale**: a gravação, o limite de tamanho e a checagem da assinatura `%PDF-` são as mesmas.
- **Alternatives considered**: copiar a função. Recusado: duas cópias da mesma regra de segurança. `_activity` ganha a chave como parâmetro pelo mesmo motivo.

## R8. Avisos

- **Decision**: três alerts e dois e-mails (ver [data-model](data-model.md)), gravados na mesma transação. O evento de envio do e-mail do pedido de esclarecimento entra em `PARTICIPANT_NOTIFICATION_SUBJECTS`.
- **Rationale**: todo e-mail a uma conta vem com alert e com as mesmas exclusões. Sem o item novo em `PARTICIPANT_NOTIFICATION_SUBJECTS`, a linha do tempo mostraria a todos que houve um pedido.

## R9. Travas e deadlock

**Ordem única**: processo → atividade → contas (só `FOR KEY SHARE`, pelas chaves estrangeiras).

1. **Processo primeiro.** Cada escrita confere o acesso, chama `_lock_process` antes de qualquer `INSERT` e confere de novo o acesso e a execução. Um `INSERT` antes pegaria `KEY SHARE` no processo, e duas transações esperariam uma pela outra para subir a `FOR UPDATE`.
2. **Sem travar `notifications`.** O worker trava o envio e depois insere um evento, que pede o processo. A 057 só insere envios novos.
3. **`clarification_requests` aponta para a conta, não para a designação.** O catálogo institucional trava `assignments` e depois pede o processo.
4. **Atividades alheias.** O encerramento só altera atividade com execução aberta, e as escritas de `sample_receipt_resolution` também travam o processo antes.

**Deadlock que já existe na 056**, reproduzido em teste (`DeadlockDetected`):

| Passo | Transação 1: desativa o último parecerista pendente | Transação 2: desativa alguém do Grupo Gestor |
|---|---|---|
| 1 | trava a conta do parecerista e o perfil Administrador | trava a conta do gestor |
| 2 | encerra a avaliação e insere o alert do gestor: espera a conta dele | espera o perfil Administrador |

- **Decision**: `deactivate_user` passa a `lock_accounts`, num parâmetro novo, as contas que receberão o alert (Grupo Gestor e Gerente do Estudo dos processos já travados). A lista é lida depois de travar os processos: daí em diante, uma designação nova espera, porque a chave estrangeira dela pede o processo. As contas travam na ordem dos ids, antes do perfil. A abertura da consolidação avisa só o Grupo Gestor, já incluído.
- **Decision**: as contas que não são o alvo passam a travar com `with_for_update(read=True, key_share=True)`. O código atual usa só `key_share=True`, que no SQLAlchemy emite `FOR NO KEY UPDATE`, e não o `FOR KEY SHARE` que a docstring descreve. Com a lista maior, a trava mais forte poria em fila desativações sem relação entre si.
- **Alternatives considered**: mandar o alert depois do commit. Recusado: perde o aviso se o processo cair no intervalo, e a constituição pede os envios na mesma transação. Repetir a transação ao detectar deadlock. Recusado: trata o efeito.

**Segundo deadlock a corrigir (FR-017)**, visto no código e reproduzido nos dois caminhos (`DeadlockDetected`, `tests/integration/database/test_notification_lock_order.py`). O worker trava o envio e depois insere o evento, que pede o processo. Dois caminhos fazem o inverso, travando o processo e depois o envio (`cancel_pending_notifications`):

| Caminho | E-mail |
|---|---|
| excluir o processo (`delete_process`) | devolução da proposta |
| revogar um parecerista ad hoc (`routers/process_participants.py`) | designação |

- **Decision**: entra na 057 por pedido do usuário. Os dois caminhos se reproduziram em teste e a correção vale para os dois.
- **Correção**: em `process_next`, o worker grava o resultado do envio e confirma; só depois, em outra transação, grava o evento `NOTIFICATION_SENT` ou `NOTIFICATION_FAILED`. Ele nunca segura o envio enquanto espera o processo, o que resolve os dois caminhos. A exclusão continua esperando a entrega em curso e cancela o que sobrou pendente.
- **Custo aceito**: se o worker cair entre as duas transações, o evento se perde. O resultado continua em `notifications` (`status`, `sent_at`, `error_code`).
- **Alternatives considered**: o worker travar o processo antes do envio. Recusado: a trava duraria a entrega inteira (até 15 s por operação de SMTP), e as escritas do processo esperariam. Pular, no cancelamento, o e-mail que o worker segura (`SKIP LOCKED`). Recusado: se a entrega falhasse de modo temporário, o e-mail cancelado voltaria à fila.

**Designação durante o encerramento**: hoje a designação confere se o processo está aberto sem travá-lo, e pode entrar logo depois do encerramento, sem aviso.

- **Decision**: `create_assignment` trava o processo em `FOR KEY SHARE` e relê o status antes de gravar; encerrado, responde `409 process_closed`. Vale para a designação direta e para o convite.
- **Rationale**: é a trava que a chave estrangeira já pega no `INSERT`, só que antes da checagem. Designações simultâneas não esperam umas pelas outras, e a deliberação, que usa `FOR UPDATE`, espera ou é esperada.

**Outras escritas da equipe durante o encerramento** (revisão da implementação): a revogação, a declaração de conflito e a conclusão da atribuição de um cargo liam o status sem travar o processo e podiam entrar depois do encerramento.

- **Decision**: as três usam a mesma checagem da designação, em `FOR KEY SHARE`, e responde `409 process_closed`.
- **Alternatives considered**: `FOR UPDATE`, como na revogação de parecerista. Recusado: o catálogo institucional trava a designação de laboratório e depois grava no processo, o que daria deadlock.

**E-mails de processo excluído** (revisão da implementação): a exclusão cancelava só o e-mail da devolução, e os demais saíam com o código e o título do processo.

- **Decision**: a exclusão cancela todo envio pendente do processo, com `error_code` `process_deleted`. A devolução mantém `return_review_cancelled`, contrato da Spec 046.

**Desativação do destinatário durante o pedido de esclarecimento** (revisão da implementação): o pedido conferia o destinatário sem travar a conta. Se a desativação entrasse antes da gravação, a resposta era `500` com e-mail ligado, ou `201` sem alert com e-mail desligado.

- **Decision**: o pedido trava a conta do destinatário em `FOR KEY SHARE`, depois do processo e antes de conferir os cargos. Se a desativação vier primeiro, responde `422 invalid_recipient`; se o pedido vier primeiro, a desativação espera.
- **Rationale**: é a trava que a chave estrangeira já pega no `INSERT`, só que antes da checagem, e mantém a ordem processo → contas.

## R10. Convenções de resposta

- **Decision**: pessoas como `UserRef`, laboratório como `LaboratoryRef`, tipo como `TemplateRef`. Pedido e método saem em listagem no envelope `ListPage`. Nenhuma exceção nova em `test_response_conventions_openapi.py`.
