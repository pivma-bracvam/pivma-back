# Quickstart: validar a avaliação do Comitê ad hoc (Spec 056)

Rotas e erros: [contracts/adhoc-evaluation-api.md](contracts/adhoc-evaluation-api.md). Tabelas, eventos e alert: [data-model.md](data-model.md).

## Pré-requisitos

```bash
poetry install
poe test -- tests/integration/journeys/etapa_4_avaliacao_conclusao
```

Os testes sobem o PostgreSQL da suíte (testcontainers). Nenhum provedor externo é chamado. As jornadas partem do bootstrap e usam o template 1, com a fase 4 real. Os testes focados usam a fábrica `tests/factories/adhoc_evaluation_factory.py`: ela usa o template de teste `EVALUATION_TEMPLATE`, que é o template curto da Spec 055 com a fase 4 copiada do template 1. Com as rotas da Spec 055, a fábrica leva um processo até os resultados confirmados de dois laboratórios, com dois pareceristas designados.

## Jornadas (uma por história)

| História | Teste | O que prova |
|---|---|---|
| US1 | `tests/integration/journeys/etapa_4_avaliacao_conclusao/test_adhoc_evaluation_journey.py` | O último laboratório confirma os resultados e a avaliação abre com `task_opened` aos dois pareceristas. O parecerista A lê a estrutura, os dados e as métricas, salva o rascunho, anexa o PDF e envia. Ao tentar editar, recebe `409 adhoc_opinion_submitted`. |
| US2 | `tests/api/routers/test_adhoc_blinding_sweep.py` | A varredura das rotas que o parecerista alcança, com a avaliação aberta e encerrada, não encontra: id ou nome de laboratório, código cego, id de substância, nome químico, CAS, lote, gabarito, SDS, proponente ou o outro parecerista. |
| US3 | `tests/api/routers/test_adhoc_evaluation_access.py` | Cada cargo fora do comitê recebe `404` ou `403` nas rotas do comitê. O parecerista revogado recebe `404`, a conta desativada `401`, e a avaliação bloqueada responde `409 invalid_transition`. |
| US4 | `tests/integration/journeys/etapa_4_avaliacao_conclusao/test_adhoc_closure_journey.py` | Com um parecer enviado, a gestão vê o acompanhamento sem o conteúdo. O segundo envio encerra a avaliação, grava `ADHOC_EVALUATION_CLOSED` e manda `adhoc_evaluation_closed` ao Grupo Gestor e ao Gerente do Estudo. A gestão lê os pareceres com a identidade; o parecerista lê o do outro como `Parecerista #n`. |

## Testes focados (matriz de risco)

| Risco | Onde | Casos |
|---|---|---|
| Métricas | `tests/unit/test_adhoc_metrics.py` | conjunto de referência calculado à mão (SC-005); n = 1; média zero e média negativa; um laboratório só; célula vazia fora; coluna `integer`; colunas `text`, `date` e `select` fora das métricas; substância ausente em um laboratório; ordem e arredondamento |
| Rótulos | `tests/api/routers/test_adhoc_evaluation_dataset.py` | sorteio controlado que não segue a ordem de designação; o primeiro acesso grava um `ADHOC_LABELS_DRAWN` só com contagens, e o segundo não grava outro; mesmo rótulo para os dois pareceristas; laboratório dispensado sem rótulo; reabertura reusa os rótulos; frasco substituído por reenvio entra na substância certa |
| Estrutura e dados | `tests/api/routers/test_adhoc_evaluation_dataset.py` | colunas como `coluna_n` e rótulos em `structure`, sem a chave e o rótulo do catálogo; só a execução vigente concluída; resultado de execução substituída fora; ordem; envelope com `filters_applied` e `sort`; paginação (`per_page=1`, segunda página, `total_items`) |
| Parecer | `tests/api/routers/test_adhoc_evaluation_opinion.py` | rascunho parcial aceito, substituído inteiro e com evento; auditoria no parecer próprio; justificativa acima de 20.000 (`422`); campo desconhecido (`422`); envio sem classificação, sem justificativa ou só com espaços (`422` com `fields`); envio sem rascunho (`404`); edição, anexo e envio depois do envio (`409 adhoc_opinion_submitted`) |
| PDF | `tests/api/routers/test_adhoc_evaluation_opinion.py` | PDF aceito e substituído (o anterior fica `SUPERSEDED`); outro formato (`422 extension_not_allowed`); `.pdf` sem `%PDF-` (`422 invalid_opinion_file`); acima do limite (`413`); vazio (`400`); anexo sem rascunho cria o rascunho |
| Isolamento entre pareceristas | `tests/api/routers/test_adhoc_evaluation_timeline.py` e `test_adhoc_evaluation_opinion.py` | antes do encerramento, A não lê o parecer de B nem vê os eventos de rascunho, anexo ou envio de B; a tarefa continua aberta igual para os dois; `GET .../opinions` responde `409 adhoc_evaluation_in_progress` |
| Acesso | `tests/api/routers/test_adhoc_evaluation_access.py` | `404` para todos os cargos sem `view` na matriz, inclusive Laboratório Líder e Revisor, e para usuário de fora; `403` para Admin, BraCVAM, Grupo Gestor e Gerente do Estudo nas rotas do comitê; `403` para o parecerista nas rotas da gestão; `404` para o revogado e `401` para a conta desativada; `403 invalid_origin` na escrita sem origem confiável; `409 invalid_transition` em processo arquivado para o parecerista, e `404` para quem não vê a atividade no mesmo processo arquivado |
| Encerramento | `tests/api/routers/test_adhoc_evaluation_closure.py` | um enviado e outro pendente mantêm a avaliação aberta; a revogação do pendente encerra com `all_submitted`; a desativação da conta do pendente encerra; um parecerista novo entra na conta; sem parecerista efetivo e sem parecer, a avaliação continua aberta; a gestão encerra com um enviado (`closed_by_manager`); sem nenhum enviado, `409 adhoc_opinion_missing`; Grupo Gestor com conflito de interesse recebe `403`; escrita depois do encerramento, `409 adhoc_evaluation_closed`; nenhuma `Notification` |
| Leitura após encerrar | `tests/api/routers/test_adhoc_evaluation_closure.py` | gestão com `UserRef`; parecerista com `is_mine` e sem `evaluator`; número estável entre consultas; PDF de outro como `parecer-<n>.pdf`; parecerista designado depois do encerramento lê e não escreve |
| Concorrência | `tests/api/routers/test_adhoc_evaluation_concurrency.py` | dois últimos envios simultâneos geram um evento e um alert de encerramento; com envio e encerramento simultâneos, só um vence; revogação e envio simultâneos geram um encerramento; duas revogações simultâneas terminam sem deadlock e com um encerramento; concessão do Administrador e desativação da mesma conta, e edição das permissões do Administrador e desativação de quem o tem, terminam sem deadlock; desativação e rascunho do mesmo parecerista terminam sem deadlock; dois primeiros acessos geram um rótulo por sujeito |
| Reabertura | `tests/api/routers/test_adhoc_evaluation_closure.py` | reabrir com a avaliação aberta deixa a atividade `BLOCKED` e cancela a execução; a nova confirmação abre execução nova, sem pareceres e com os mesmos rótulos; reabrir depois do encerramento deixa o estado `blocked` e as leituras com `409 invalid_transition`; os pareceres antigos ficam gravados |
| Matriz e templates | `tests/integration/bootstrap/test_template_phase_4.py` e os testes gerados da matriz | fase 4 igual nos cinco templates, dependente de `results_upload`; referência de caracterização com diferença só em `adhoc_evaluation` |
| Convenção de respostas | `tests/api/routers/test_response_conventions_openapi.py` (existente) | os schemas novos passam sem exceção nova em `ALLOWED` nem em `LIST_AUDIT_ALLOWED` |
| Migração | `tests/integration/migrations/test_adhoc_evaluation_migration.py` | o upgrade cria as duas tabelas, os `CHECK` e os índices únicos; o downgrade as remove |

## Verificação final

```bash
poe lint
poe test
poe docs-build
```
