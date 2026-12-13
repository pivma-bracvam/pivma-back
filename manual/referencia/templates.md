# Templates de processo

Cinco templates vêm com o sistema, em `src/pivma/core/bootstrap/data/templates/`, e são
carregados pelo provisionamento: quatro tipos de submissão oficiais e um tipo
temporário de teste. Cada template é um tipo de submissão. Um
processo usa a versão publicada mais recente do template na criação e fica
nela até o fim.

`GET /processes/templates` lista os tipos pela `display_order` declarada em
cada YAML, nesta ordem:

| Ordem | `key` | Nome | Versão | Formulário de submissão |
|---|---|---|---|---|
| 1 | `pre_validated_method` | Método Novo | 12 | `submission_pre_validated_v1` (56 campos) |
| 2 | `validated_method_dossier` | Método Novo – Dossiê Completo | 14 | `submission_validated_dossier_v1` (64 campos) |
| 3 | `scope_extension` | Extensão do Domínio de Aplicação | 12 | `submission_scope_extension_v1` (56 campos) |
| 4 | `me_too_validation` | Método Similar | 12 | `submission_me_too_v1` (56 campos) |
| 5 | `test_short_form` | [TESTE] Formulário Curto | 8 | `submission_test_short_v1` (8 campos) |

Cada formulário de submissão se chama "Formulário de Submissão - <nome do
tipo>". Um template sem `display_order`, criado direto no banco, aparece
depois dos cinco.

## Tipo de teste

`test_short_form` serve para a equipe testar a Fase 1 (envio, triagem,
devolução e reenvio) sem preencher o formulário oficial. A equipe vai
removê-lo. Não o use para propostas reais. As fases e atividades são as dos
tipos oficiais; só o formulário de submissão muda. Ele tem um campo de cada
tipo, e só o título é obrigatório:

| `field_key` | Pergunta | Tipo |
|---|---|---|
| `method_title` | Título do teste | `text`, obrigatório |
| `free_text` | Escreva qualquer coisa | `textarea`, aceita avaliação de IA |
| `sum_integer` | Quanto é 3 + 4? | `integer` |
| `sum_decimal` | Quanto é 1,5 + 2,25? | `float` |
| `yes_no` | O céu é azul? | `boolean` |
| `any_date` | Data de hoje | `date` |
| `banana_color` | Qual a cor da banana madura? | `select`: `yellow`, `green`, `blue` |
| `any_file` | Envie qualquer arquivo | `file_upload` |

## Tipos oficiais

Os formulários reproduzem o formulário de submissão do BraCVAM: 48 perguntas
em 12 seções e 8 anexos na seção 13. O Dossiê Completo acrescenta a seção 14,
com 8 anexos baseados no OECD GD 34. Cada anexo aceita um arquivo. Só o campo
`method_description` do Dossiê aceita avaliação de IA de início; os demais
precisam ser habilitados no editor.

Os 12 campos abaixo são obrigatórios no envio. Os demais, incluindo os anexos,
são opcionais.

| Pergunta | `field_key` | Tipo |
|---|---|---|
| 1 | `institution_name` | `text` |
| 2 | `institution_nature` | `text` |
| 3 | `proposal_owner` | `text` |
| 4 | `owner_position` | `text` |
| 5 | `contact_email` | `text` |
| 6 | `contact_phone` | `text` |
| 7 | `country` | `text` |
| 10 | `method_title` | `text` |
| 11 | `method_kind` | `select`: `new_method`, `adapted_endpoint`, `validated_method` |
| 12 | `application_area` | `text` |
| 13 | `method_description` | `textarea` |
| 47 | `submission_objective` | `textarea` |

Os quatro têm as mesmas fases e atividades. Muda o formulário de submissão;
todos trazem também o formulário `statistical_plan_v1`, do plano
estatístico. Os processos criados com a versão anterior de cada template não
têm a homologação da estrutura nem o plano estatístico: neles, o
recebimento abre quando as amostras concluem.

## Fases e atividades

```mermaid
flowchart TD
    subgraph F1[Fase 1: Submissão e Triagem]
        PS[proposal_submission<br/>proponent · 7 dias] --> TE[triage_evaluation<br/>bracvam · 3 dias]
        RR[submission_return_review<br/>proponent · 7 dias]
    end
    subgraph F2[Fase 2: Composição da Governança]
        AS[assign_sponsor]
        AG[assign_group_manager]
        AX[assign_sample_selection_group<br/>assign_lead_laboratory<br/>assign_participating_laboratory<br/>assign_statistician<br/>assign_collaborator<br/>assign_adhoc_evaluator<br/>bracvam + group_manager]
        AX --> SD[sample_definition<br/>bracvam + sample_selection_group]
        AX --> SP[statistical_plan<br/>statistician]
        AS & AG & AX & SD & SP --> SA[structure_approval<br/>bracvam + group_manager]
    end
    subgraph F3[Fase 3: Execução da Validação]
        SR[sample_receipt<br/>por laboratório]
        RS[sample_receipt_resolution<br/>sample_selection_group]
        RU[results_upload<br/>por laboratório]
        DS[sample_disposal<br/>por laboratório, custódia]
    end
    subgraph F4[Fase 4: Avaliação e Conclusão]
        AE[adhoc_evaluation<br/>adhoc_evaluator]
        TC[technical_consolidation<br/>group_manager]
        FD[final_deliberation<br/>bracvam + group_manager]
    end
    TE --> AS
    TE --> AG
    TE --> AX
    SA --> SR
    SR -.->|frasco fora de ordem| RS
    SR --> RU --> DS
    RU --> AE --> TC --> FD
    DS --> FD
```

| Atividade | Fase | Tipo | Edita | Depende de | Prazo |
|---|---|---|---|---|---|
| `proposal_submission` | 1 | `submission` | `proponent` | — | 168 h |
| `triage_evaluation` | 1 | `triage` (sem formulário; decisão própria) | `bracvam` | `proposal_submission` | 72 h |
| `submission_return_review` | 1 | `return_review` | `proponent` | aberta pela IA ou pela triagem | 168 h |
| `assign_sponsor` | 2 | `role_assignment` | `bracvam` | `triage_evaluation` | — |
| `assign_group_manager` | 2 | `role_assignment` | `bracvam` | `triage_evaluation` | — |
| `assign_sample_selection_group` | 2 | `role_assignment` | `bracvam`, `group_manager` | `triage_evaluation` | — |
| `assign_lead_laboratory` | 2 | `role_assignment` | `bracvam`, `group_manager` | `triage_evaluation` | — |
| `assign_participating_laboratory` | 2 | `role_assignment` | `bracvam`, `group_manager` | `triage_evaluation` | — |
| `assign_statistician` | 2 | `role_assignment` | `bracvam`, `group_manager` | `triage_evaluation` | — |
| `assign_collaborator` | 2 | `role_assignment` | `bracvam`, `group_manager` | `triage_evaluation` | — |
| `assign_adhoc_evaluator` | 2 | `role_assignment` | `bracvam`, `group_manager` | `triage_evaluation` | — |
| `sample_definition` | 2 | `sample_definition` | `bracvam`, `sample_selection_group` | `assign_sample_selection_group` e `assign_participating_laboratory` | — |
| `statistical_plan` | 2 | `form` (`statistical_plan_v1`) | `statistician` | `assign_statistician` | — |
| `structure_approval` | 2 | `structure_approval` | `bracvam`, `group_manager` | as dez atividades acima da fase 2 | — |
| `sample_receipt` | 3 | `sample_receipt`, por laboratório | `participating_laboratory` | `structure_approval` | — |
| `sample_receipt_resolution` | 3 | `sample_receipt_resolution` | `sample_selection_group` | aberta quando um laboratório registra um frasco fora de ordem | — |
| `results_upload` | 3 | `results_upload`, por laboratório | `participating_laboratory` | `sample_receipt` do mesmo laboratório | — |
| `sample_disposal` | 3 | `sample_disposal`, por laboratório, custódia | `participating_laboratory` | `results_upload` do mesmo laboratório | — |
| `adhoc_evaluation` | 4 | `adhoc_evaluation` | `adhoc_evaluator` | `results_upload` de todos os laboratórios | — |
| `technical_consolidation` | 4 | `technical_consolidation` | `group_manager` | `adhoc_evaluation` | — |
| `final_deliberation` | 4 | `final_deliberation` | `bracvam`, `group_manager` | `technical_consolidation` e `sample_disposal` de todos os laboratórios | — |

A coluna de edição repete a [matriz de acesso](matriz-de-acesso.md), que é a
fonte das concessões. O template não declara quem vê ou edita.

`sample_receipt`, `results_upload` e `sample_disposal` são executadas por
laboratório: cada laboratório congelado em `sample_definition` ganha a
própria execução de cada uma. `sample_disposal` é de custódia: a dispensa do
laboratório não a resolve. Veja
[Isolamento por laboratório](../explicacao/isolamento-por-laboratorio.md),
[Receber amostras](../guias/receber-amostras.md) e
[Fechar a bancada](../guias/fechar-a-bancada.md).

`adhoc_evaluation` tem uma execução para todo o comitê. Ela abre quando
`results_upload` conclui: todo laboratório congelado confirmou os
resultados ou saiu da fase por dispensa. Veja
[Avaliar como Comitê ad hoc](../guias/avaliar-como-comite-ad-hoc.md).
`final_deliberation` encerra o processo. Veja
[Concluir a avaliação](../guias/concluir-a-avaliacao.md).

## Provisionamento e edição

O provisionamento roda a cada início da API e aplica os YAMLs aos
formulários que ninguém editou. Cada gravação pelo editor soma 1 à versão do
formulário. Enquanto a versão no banco for maior que a do YAML, o
provisionamento deixa o formulário como o BraCVAM o salvou. A equipe impõe o
YAML subindo a versão do formulário no arquivo acima da do banco; os campos
que só existiam na edição são desativados.

## Consultar pela API

| Rota | Conteúdo |
|---|---|
| `GET /processes/templates` | Templates ativos, por `display_order` |
| `GET /processes/templates/{key}` | Definição da versão: fases, atividades, formulários |
| `GET /processes/templates/{key}/forms/{form_key}` | Campos de um formulário |
| `PUT /processes/templates/{key}/forms/{form_key}` | Edita os campos de um formulário. Restrita à gestão do BraCVAM |
