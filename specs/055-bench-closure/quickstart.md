# Quickstart: validar o fechamento da bancada (Spec 055)

Rotas e erros: [contracts/bench-closure-api.md](contracts/bench-closure-api.md). Tabelas e eventos: [data-model.md](data-model.md).

## Pré-requisitos

```bash
poetry install
poe test -- tests/integration/journeys/etapa_3_execucao_validacao
```

Os testes sobem o PostgreSQL da suíte (testcontainers). Nenhum provedor externo é chamado.

## Jornadas (uma por história)

| História | Teste | O que prova |
|---|---|---|
| US1 | `tests/integration/journeys/etapa_3_execucao_validacao/test_results_upload_journey.py` | Laboratório A baixa o arquivo-modelo, envia CSV com `;` e decimal com vírgula, vê a prévia sem erro, confirma; o Estatístico lê as linhas; a destinação abre para A; o Grupo Gestor recebe `laboratory_run_completed`. |
| US2 | `tests/integration/journeys/etapa_2_planejamento_preparacao/test_collection_template_link_journey.py` | Processo criado pelo proponente mostra `collection_template_missing` na homologação; o BraCVAM vincula o template; a homologação aprova; o vínculo depois da Etapa 3 responde `409 stage_3_started`. |
| US3 | `tests/integration/journeys/etapa_3_execucao_validacao/test_sample_disposal_journey.py` | Laboratório A consulta o inventário, anexa o MTR, envia o balanço fechado com o termo aceito; o registro traz quem aceitou e quando; o laboratório B dispensado envia o inventário vazio e conclui. |

## Testes focados (matriz de risco)

| Risco | Onde | Casos |
|---|---|---|
| Parser e validação | `tests/unit/test_results_validation.py` | um caso por código de erro da prévia; UTF-8 com e sem BOM, ISO-8859-1, `;` e `,`; decimal com ponto e vírgula; as duas formas de data e a célula de data do Excel; `select` sem diferença de caixa; linha vazia pulada com numeração preservada; recorte em 500 erros com `error_count` total |
| Arquivo | `tests/api/routers/test_results_upload_router.py` | `.xlsx` igual ao CSV; `.xls` (`extension_not_allowed`), CSV renomeado para `.xlsx`, planilha corrompida, vazio, acima de 5 MB, 10.001 linhas; nenhum grava rascunho |
| XML do Excel | `tests/unit/test_results_validation.py` | `openpyxl.xml.DEFUSEDXML` é `True` |
| Transições | `tests/api/routers/test_results_upload_router.py` | confirmar sem rascunho (`404`), com erro (`409 results_draft_invalid`), duas vezes (`409`); upload depois da confirmação (`409`); processo encerrado (`409`) |
| Isolamento | `tests/api/routers/test_results_upload_security.py` | laboratório B não lê rascunho nem resultado de A (`404` igual ao de laboratório sem envio); código de B na planilha de A vira `unknown_code` sem nomear B; proponente e Grupo de Seleção não leem resultados; Estatístico, Gestor, Gerente, Admin e BraCVAM leem; nenhuma resposta traz nome químico, CAS ou substância |
| Ordem e paginação | `tests/api/routers/test_results_upload_router.py` e `test_sample_disposal_router.py` | listas por nome do laboratório, linhas por número; `per_page=1` com `total` e segunda página |
| Concorrência | `tests/api/routers/test_results_upload_concurrency.py` | dois uploads simultâneos deixam um rascunho; confirmação e dispensa simultâneas não deixam a execução concluída e dispensada |
| Reabertura | `tests/api/routers/test_results_upload_router.py` | depois de `reopen`, upload e confirmação valem na execução nova; a consulta mostra o envio anterior até a nova confirmação |
| Vínculo | `tests/api/routers/test_process_collection_template.py` | `403` sem a permissão (Grupo Gestor, proponente); `404` template inexistente; mesmo template sem evento novo; `COLLECTION_TEMPLATE_LINKED` na linha do tempo |
| Homologação | `tests/api/routers/test_structure_approval_pending.py` | pendência só em processo com `results_upload`; processo de versão antiga sem a pendência; `results_rows_over_limit` por laboratório, inclusive com os maiores mínimos do catálogo |
| Balanço | `tests/api/routers/test_sample_disposal_router.py` | divergência por frasco (`422 mass_balance_mismatch` com `fields`); negativo; termo não aceito; devolução sem rastreio; inventário incompleto, repetido ou com código alheio (`422 inventory_mismatch`); frasco antigo de reenvio no inventário |
| MTR | `tests/api/routers/test_sample_disposal_router.py` | PDF aceito e substituído; `.pdf` sem `%PDF-` (`422 invalid_mtr_file`); acima do limite (`413`); anexo depois do envio (`409`) |
| Matriz | `tests/integration/bootstrap/test_template_phase_3.py` e os testes gerados da matriz | as duas atividades nos cinco templates, iguais; custódia só em `sample_disposal`; referência de caracterização com diferença só nas duas atividades novas |
| Migração | `tests/integration/migrations/test_bench_closure_migration.py` | upgrade cria as três tabelas e os `CHECK`; downgrade as remove |

## Verificação manual pela API

1. Como BraCVAM, `PUT /processes/{id}/collection-template` num processo do proponente e aprovar a homologação.
2. Como laboratório A (depois do recebimento), `GET /processes/{id}/results/template/file?format=csv`, preencher e `PUT /processes/{id}/results/draft`.
3. Guardar o `file_id` da prévia, ler as linhas com `GET /processes/{id}/results/draft/rows?file_id=<file_id>`, conferir `error_count = 0` e `POST /processes/{id}/results/draft/submit` com `{"file_id": "<file_id>"}`.
4. Como Estatístico, `GET /processes/{id}/results/{laboratory_id}/rows`.
5. Como laboratório A, `GET /processes/{id}/sample-disposal/inventory`, `PUT .../mtr` e `POST /processes/{id}/sample-disposal` com o `term_version` do inventário.
6. `GET /processes/{id}/progress`: as duas atividades de A aparecem concluídas.

## Fechamento

```bash
poe lint
poe test
poe docs-build
```
