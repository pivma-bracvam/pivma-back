# Acompanhar o andamento de um processo

Quem tem cargo num processo acompanha em que ponto ele está por duas leituras:
a lista de processos e o andamento de um processo. As duas mostram a fase
atual e as execuções em andamento, e o andamento lista também as atividades de
cada fase com a situação. Cada cargo vê só as pessoas e as execuções
que a [tabela de recorte](#o-que-cada-cargo-ve) libera. O acompanhamento não
muda o acesso às atividades: as rotas de amostras, de formulário e de execução
de laboratório seguem as regras de cada uma.

## Meus processos

```bash
curl -s "$API/processes?role=sponsor" -H "Authorization: Bearer $TOKEN"
```

`GET /processes` traz os processos que o usuário vê, com os filtros e o
envelope descritos em
[listagens](../referencia/listagens-e-referencias.md#processos). O filtro
`role` deixa só os processos em que o usuário tem aquele cargo efetivo. Além do
cabeçalho do processo, cada item traz:

| Campo | Conteúdo |
|---|---|
| `current_phase` | `key`, `name` e `order` da fase atual |
| `open_activity_count` | Quantas execuções em andamento o usuário vê; na Fase 3, uma por laboratório |
| `my_roles` | As designações efetivas do usuário no processo: `role_key`, `laboratory` e `assigned_at` |

O convite ainda não aceito e a designação revogada não contam em `role` nem
em `my_roles`. Os arquivados seguem a regra da lista: só aparecem com
`status=ARCHIVED`, para quem tem acesso de revisão.

## Andamento de um processo

```bash
curl -s "$API/processes/$PID/progress" -H "Authorization: Bearer $TOKEN"
```

A resposta traz:

- `my_roles`: as designações do usuário no processo, como na lista.
- `current_phase`: a fase de maior ordem que tem atividade em andamento.
- `phases`: todas as fases do processo, em ordem, com `key`, `name`, `order`,
  `status` (`NOT_STARTED`, `IN_PROGRESS`, `COMPLETED` ou `CANCELLED`) e
  `activities`.
- `phases[].activities`: as atividades da fase, na ordem do template, com
  `key`, `name`, `status`, `conditional` e `open_runs`.
- `roles`: os cargos que o usuário pode ver, na ordem do catálogo, com
  `occupied` e as pessoas que o ocupam (`user` sem e-mail e, nos cargos de
  laboratório, `laboratory`).

Cada atividade tem uma destas situações:

| `status` | Significado |
|---|---|
| `COMPLETED` | Concluída |
| `IN_PROGRESS` | Em andamento; na Fase 3, enquanto algum laboratório não concluiu |
| `BLOCKED` | Ainda espera outra atividade, ou, se `conditional`, o evento que a abre |
| `CANCELLED` | Cancelada com o processo |

`conditional: true` marca as atividades que só abrem se algo acontecer: a
revisão do retorno da submissão e a resolução de problemas no recebimento de
amostras. Com `BLOCKED`, elas não são uma etapa certa do processo.

`open_runs` traz as execuções em andamento da atividade que o usuário vê, com
`started_at` e `laboratory`. Na Fase 3 há uma por laboratório. Uma execução
reaberta aparece com a data da reabertura, e o laboratório dispensado não
aparece.

`occupied` diz se alguém ocupa o cargo, mesmo quando o usuário não pode ver
quem. O laboratório participante, por exemplo, vê `lead_laboratory` com
`occupied: true` e `people: []` quando o líder é de outro laboratório. Um
cargo sem ninguém vem com `occupied: false`.

`current_phase`, as fases e a situação das atividades são iguais para todos os
cargos. O item da lista e o andamento usam a mesma regra:
`open_activity_count` é igual ao total de `open_runs` do andamento para o
mesmo usuário.

`current_phase` vem nulo, e `open_runs` vazia em todas as atividades, quando o
processo está aberto sem atividade em andamento (no template 1, depois do
último recebimento confirmado) e quando está encerrado ou arquivado.

## O que cada cargo vê

| Quem | Pessoas | Execuções |
|---|---|---|
| Admin, BraCVAM, `group_manager`, `study_manager`, `sponsor` | Todos os cargos | Todas, de todos os laboratórios |
| `proponent`, `statistician`, `collaborator`, `sample_selection_group`, `regulatory_observer` | `group_manager`, `study_manager`, `sponsor`, `proponent` e o próprio cargo | As de atividade única |
| `participating_laboratory` | Os cargos acima e as pessoas do próprio laboratório | As de atividade única e as do próprio laboratório |
| `lead_laboratory` sem `participating_laboratory` | Os cargos de coordenação e a própria designação | As de atividade única |
| `adhoc_evaluator`, `peer_reviewer` | `group_manager`, `study_manager`, `sponsor` e a própria designação | As de atividade única |

A tabela resume a [matriz de acesso](../referencia/matriz-de-acesso.md):
o nível acompanhar decide as execuções, e a identidade decide as pessoas.
Quem tem mais de um cargo no processo vê a união do que cada cargo libera.
O avaliador não vê o proponente nem outro avaliador, por causa da revisão
cega. O proponente não vê avaliador nem laboratório. Cada laboratório vê só a
própria execução, a mesma regra de `/tasks` e da linha do tempo.

## O que não aparece

As respostas não trazem e-mail, prazos, tarefas, formulários, pareceres,
decisões, substâncias, códigos cegos, SDS, recebimentos nem contagens de
amostras, para nenhum cargo. As consultas não gravam evento na linha do
tempo.

## Quem recebe `404`

O andamento responde `404` (`not_found`, "Processo não encontrado.") a quem
não vê o processo em `GET /processes/{id}`: sem designação efetiva, com a
designação revogada, e ao processo inexistente ou excluído. Admin e BraCVAM
abrem qualquer processo, com `my_roles` vazio quando não têm cargo nele.
