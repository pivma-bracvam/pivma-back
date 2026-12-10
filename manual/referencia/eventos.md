# Eventos da linha do tempo

`GET /processes/{id}/timeline` lista os eventos de auditoria do processo, do
mais antigo ao mais recente, no [envelope de listagem](listagens-e-referencias.md).
Cada evento traz `event_type`, `user` (o autor, como
[referência de pessoa](listagens-e-referencias.md#referencias-resumidas)),
`activity_run_id`, `occurred_at` e `context_data`. `user_id` repete `user.id` e
está [obsoleto](listagens-e-referencias.md#campos-obsoletos).

Mudanças de perfis e do catálogo institucional não ficam aqui: elas têm os
próprios históricos (`GET /rbac/changes`, `GET /institutional/changes`). O
catálogo de templates de coleta guarda só quem criou, alterou e excluiu cada
registro, e quando.

## Quem vê cada evento

```mermaid
flowchart TD
    E[Evento] --> A{Ligado a uma atividade?}
    A -->|sim| B{"Matriz dá o nível ver<br/>na atividade e no<br/>laboratório da execução?"}
    B -->|não| X[Oculto]
    B -->|sim| P
    A -->|não| P{Evento de participante?}
    P -->|sim, de outra pessoa<br/>e não gere participantes| X
    P -->|não| V[Visível]
```

- `FIELD_REVIEWED` só aparece para quem tem a permissão `triage.review`.
- `INVITE_CREATED`, `INVITE_RESENT` e `INVITE_REVOKED` só aparecem para quem
  gerencia participantes. `INVITE_ACCEPTED` aparece também para quem aceitou.
- `NOTIFICATION_*` do envio de um convite, de uma designação ou de um pedido
  de esclarecimento por e-mail (`subject_type` `role_assignment_invite`,
  `participant_assignment` ou `clarification_request`) só
  aparece para quem gerencia participantes. O cancelamento no aceite traz o
  autor do aceite.

- A execução de outro laboratório só aparece para cargo listado em
  `all_laboratories.view` da [matriz de acesso](matriz-de-acesso.md).
- `LABORATORY_WAIVED` só aparece para o gestor do processo (Admin, BraCVAM ou
  `group_manager` efetivo), que é quem dispensa.
- `STRUCTURE_APPROVED` e `STRUCTURE_REJECTED` seguem a homologação da
  estrutura: só Admin e BraCVAM os veem. `ACTIVITY_REOPENED` segue o ponto
  reaberto: quem vê essa atividade vê o motivo.
- Os eventos da resolução de inconformidades (`SAMPLE_NONCONFORMITY_*`,
  `SAMPLE_VIAL_RESENT`, `SAMPLE_RECEIPT_RESOLUTION_OPENED`) seguem a atividade
  `sample_receipt_resolution`: Grupo de Seleção, Admin e BraCVAM. Nenhum
  laboratório os vê.
- Os eventos de `results_upload` (`RESULTS_*`) e de `sample_disposal`
  (`SAMPLE_DISPOSAL_*`) seguem a leitura da execução: o próprio laboratório
  e os cargos em `all_laboratories.view` da atividade. O Estatístico vê os
  dos resultados; o Grupo de Seleção, os da destinação. Outro laboratório
  não os vê.
- Os eventos da avaliação do Comitê ad hoc seguem a atividade
  `adhoc_evaluation`: o comitê, Admin, BraCVAM, Grupo Gestor e Gerente do
  Estudo. `ADHOC_OPINION_DRAFT_SAVED`, `ADHOC_OPINION_PDF_ATTACHED` e
  `ADHOC_OPINION_SUBMITTED` ficam escondidos de quem tem `adhoc_evaluator`
  no processo, menos do autor: um especialista nunca vê o andamento do
  parecer de outro, nem depois do encerramento.
- Os eventos da consolidação e dos pedidos de esclarecimento seguem
  `technical_consolidation`: Grupo Gestor, Admin, BraCVAM e Gerente do
  Estudo. Quem recebeu o pedido não os vê. Os da
  deliberação seguem `final_deliberation`, com os mesmos cargos.
- A paginação é feita depois do filtro: o total conta só o que o usuário vê.

## Quando o autor vem nulo

`user` e `user_id` vêm nulos nos eventos do sistema e nos casos abaixo.

| Quem lê | Eventos sem autor |
|---|---|
| Sem `triage.review` | `TRIAGE_APPROVED`, `TRIAGE_REJECTED`, `REVISION_REQUESTED`, `RETURN_REVIEW_OPENED` e `AI_CRITERION_FEEDBACK_RECORDED` |
| Só com `adhoc_evaluator` e `peer_reviewer` no processo | Todo evento cujo autor é o proponente ou outro avaliador cego do processo, com a designação ativa ou revogada |

Com outro cargo no processo, o avaliador cego recebe os autores que esse
cargo vê. Sem cargo efetivo no processo, quem não é Admin nem BraCVAM recebe
os eventos com o cegamento. O banco guarda o autor de todo evento; só a resposta o omite.

## Tipos

| Grupo | `event_type` |
|---|---|
| Processo | `PROCESS_CREATED`, `PROCESS_DELETED`, `PROCESS_ARCHIVED`, `PROCESS_WITHDRAWN` |
| Atividades | `ACTIVITY_UNBLOCKED`, `ACTIVITY_REOPENED` |
| Formulários | `FORM_DRAFT_SAVED`, `FORM_ATTACHMENT_UPLOADED`, `FORM_ATTACHMENT_REMOVED`, `FORM_SUBMITTED` |
| Submissão | `SUBMISSION_UPDATED`, `SUBMISSION_SUBMITTED` |
| Pré-avaliação por IA | `AI_PRE_EVALUATION_STARTED`, `AI_PRE_EVALUATION_COMPLETED`, `AI_PRE_EVALUATION_FAILED`, `AI_CRITERION_FEEDBACK_RECORDED`, `DIRECT_REVIEW_REQUESTED` |
| Triagem | `FIELD_REVIEWED`, `TRIAGE_APPROVED`, `TRIAGE_REJECTED`, `REVISION_REQUESTED` |
| Revisão do retorno | `RETURN_REVIEW_OPENED`, `RETURN_REVIEW_DECIDED`, `RETURN_REVIEW_CANCELLED` |
| Homologação da estrutura | `STRUCTURE_APPROVED`, `STRUCTURE_REJECTED` |
| Participantes | `PARTICIPANT_ASSIGNED`, `PARTICIPANT_REVOKED`, `ROLE_ASSIGNMENT_COMPLETED`, `CONFLICT_DECLARED`, `PARTICIPANT_EFFECTIVENESS_LOST`, `PARTICIPANT_EFFECTIVENESS_RESTORED` |
| Convites | `INVITE_CREATED`, `INVITE_RESENT`, `INVITE_REVOKED`, `INVITE_ACCEPTED` |
| Amostras cegas | `SAMPLE_SUBSTANCE_REGISTERED`, `SAMPLE_SUBSTANCE_UPDATED`, `SAMPLE_SUBSTANCE_REMOVED`, `SAMPLE_SDS_UPLOADED`, `SAMPLE_SDS_DOWNLOADED`, `SAMPLE_CODES_GENERATED`, `SAMPLE_DEFINITION_COMPLETED` |
| Execução por laboratório | `LABORATORY_RUN_COMPLETED`, `LABORATORY_WAIVED`, `LABORATORY_RUN_REOPENED` |
| Recebimento de amostras | `SAMPLE_RECEIPT_REGISTERED`, `SAMPLE_RECEIPT_PHOTO_ATTACHED`, `SAMPLE_RECEIPT_RESOLUTION_OPENED`, `SAMPLE_NONCONFORMITY_OPENED`, `SAMPLE_NONCONFORMITY_RESOLVED`, `SAMPLE_VIAL_RESENT` |
| Template de coleta | `COLLECTION_TEMPLATE_LINKED` |
| Resultados | `RESULTS_DRAFT_UPLOADED`, `RESULTS_SUBMITTED` |
| Destinação das amostras | `SAMPLE_DISPOSAL_MTR_ATTACHED`, `SAMPLE_DISPOSAL_SUBMITTED` |
| Avaliação do Comitê ad hoc | `ADHOC_LABELS_DRAWN`, `ADHOC_OPINION_DRAFT_SAVED`, `ADHOC_OPINION_PDF_ATTACHED`, `ADHOC_OPINION_SUBMITTED`, `ADHOC_EVALUATION_CLOSED` |
| Consolidação técnica | `CONSOLIDATION_DRAFT_SAVED`, `CONSOLIDATION_SUBMITTED`, `CLARIFICATION_REQUESTED`, `CLARIFICATION_ANSWERED` |
| Deliberação final | `FINAL_DELIBERATION_RECORDED`, `FINAL_DELIBERATION_PUBLICATION_CHANGED` |
| Notificações | `NOTIFICATION_SENT`, `NOTIFICATION_FAILED`, `NOTIFICATION_CANCELLED` |

Vários desses eventos também geram um [alert](../explicacao/alertas.md#tipos)
para quem precisa saber. Ler um alert não grava evento aqui.

## Contexto relevante

| Evento | `context_data` |
|---|---|
| `PROCESS_CREATED` | `code`, `title` e, se o processo nasce com template de coleta, `collection_template_id` |
| `REVISION_REQUESTED` | `source`: `AI_PRE_EVALUATION` ou `TRIAGE` |
| `TRIAGE_APPROVED` / `TRIAGE_REJECTED` | `justification` |
| `RETURN_REVIEW_OPENED` | `source`, `run_number` |
| `RETURN_REVIEW_CANCELLED` | `source`, `run_number`; o autor é o administrador que reprocessou a pré-avaliação |
| `STRUCTURE_APPROVED` | `decision_id`, `justification` |
| `STRUCTURE_REJECTED` | `decision_id`, `justification`, `rejected_points` (`[{activity_key, reason}]`) |
| `ACTIVITY_REOPENED` | `activity_key`, `previous_run_number`, `run_number`, `reason`; ligado à execução nova do ponto reprovado |
| `FORM_SUBMITTED` | `activity_key`, `run_number`; envio de formulário que não é a proposta, como o plano estatístico |
| `ROLE_ASSIGNMENT_COMPLETED` | `activity_key`, `role_key`, `run_number`; quem gere o cargo declarou concluída a atribuição reaberta |
| `PARTICIPANT_EFFECTIVENESS_LOST` / `_RESTORED` | `reason`: `affiliation_ended`, `laboratory_deactivated`, `institution_deactivated`, `affiliation_created` |
| `LABORATORY_*` | `laboratory_id` |
| `SAMPLE_*` | Só identificadores e contagens; nunca nome químico, CAS, código ou justificativa |
| `SAMPLE_RECEIPT_REGISTERED` | `laboratory_id`, `blind_sample_code_id`, `receipt_id`, `conforming`, `deviations` |
| `SAMPLE_NONCONFORMITY_RESOLVED` | `nonconformity_id`, `laboratory_id`, `decision` |
| `SAMPLE_VIAL_RESENT` | `nonconformity_id`, `laboratory_id`, `replacement_code_id`, `reserve_vials_count` |
| `COLLECTION_TEMPLATE_LINKED` | `previous_collection_template_id`, `collection_template_id` |
| `RESULTS_DRAFT_UPLOADED` | `laboratory_id`, `submission_id`, `artifact_id`, `row_count`, `error_count`; nunca valores do arquivo |
| `RESULTS_SUBMITTED` | `laboratory_id`, `submission_id`, `row_count` |
| `SAMPLE_DISPOSAL_MTR_ATTACHED` | `laboratory_id`, `artifact_id` |
| `SAMPLE_DISPOSAL_SUBMITTED` | `laboratory_id`, `disposal_id`, `item_count`, `term_version` |
| `ADHOC_LABELS_DRAWN` | `laboratory_count`, `substance_count` (rótulos criados); nunca ids nem o mapa entre rótulo e laboratório |
| `ADHOC_OPINION_DRAFT_SAVED` / `ADHOC_OPINION_SUBMITTED` | `opinion_id`; nunca o número do parecer, a classificação nem a justificativa |
| `ADHOC_OPINION_PDF_ATTACHED` | `opinion_id`, `artifact_id` |
| `ADHOC_EVALUATION_CLOSED` | `reason` (`all_submitted` ou `closed_by_manager`), `submitted_count` |
| `CONSOLIDATION_DRAFT_SAVED` / `CONSOLIDATION_SUBMITTED` | Vazio; nunca o texto da síntese |
| `CLARIFICATION_REQUESTED` / `CLARIFICATION_ANSWERED` | `clarification_id`; nunca o pedido nem a resposta |
| `FINAL_DELIBERATION_RECORDED` | `verdict` |
| `FINAL_DELIBERATION_PUBLICATION_CHANGED` | `is_public` |
| `INVITE_ACCEPTED` | `invite_id`, `role_key`, `assignment_id`; `existing_account: true` quando o convite designa na hora uma conta que comprovou a posse do e-mail, o que hoje não acontece |
| `NOTIFICATION_*` | `notification_id`, `kind`, `channel`, `subject_type`, `subject_id`; nunca destinatário ou conteúdo |

Eventos de efetividade só são gravados em processos em andamento.
