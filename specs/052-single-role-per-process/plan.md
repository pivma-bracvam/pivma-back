# Implementation Plan: Um cargo por pessoa em cada processo

**Branch**: `feat/052-single-role-per-process` (empilhada em `feat/051-access-matrix`, PR #90) | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/052-single-role-per-process/spec.md`

## Summary

Cada pessoa passa a ter no máximo uma designação ativa por processo (issue
#85). O índice `uq_assignments_active` passa a cobrir (processo, usuário), e
`create_assignment` confere a regra antes de inserir, com
`409 role_already_held`. A designação direta de outra pessoa envia um e-mail
além do alert que já existe. O convite para o e-mail de uma conta ativa que
comprovou a posse do e-mail vira designação na hora e volta `accepted` no
formato de hoje, então o front não muda. Como o cadastro não comprova a
posse, essa prova fica num ponto único que hoje sempre nega (R11). A migração falha e lista os conflitos numa base com acúmulo.

## Technical Context

**Language/Version**: Python 3.14

**Primary Dependencies**: FastAPI, SQLAlchemy 2 assíncrono, Pydantic v2, Alembic

**Storage**: PostgreSQL 17; um índice único parcial muda; nenhuma tabela nova

**Testing**: pytest (API, integração, jornadas, migração), PostgreSQL de teste da suíte

**Target Platform**: serviço web Linux (container)

**Project Type**: web-service (backend)

**Performance Goals**: uma consulta indexada a mais por designação e uma busca por e-mail (índice `uq_users_email_ci`) por convite; sem meta própria

**Constraints**: sem rota nova, sem formato de sucesso novo, sem mudança de código na matriz, no andamento e nos alerts (FR-027, FR-028, FR-031)

**Scale/Scope**: 4 arquivos de código de aplicação, 1 renderizador, 1 migração, o modelo, testes e 8 páginas do manual

## Constitution Check

*GATE: avaliado antes da pesquisa e de novo depois do desenho.*

| Princípio | Avaliação | Evidência |
|---|---|---|
| I. Requisitos e evidência | PASS | Issue #85 e decisões do usuário de 2026-12-02 nas Clarifications; o Contexto da spec separa o CONFIRMADO da INFERÊNCIA. Nenhum `NEEDS CLARIFICATION`. |
| II. Rastreabilidade e auditoria | PASS | Nenhum modelo novo. A conversão grava `PARTICIPANT_ASSIGNED`, `INVITE_CREATED` e `INVITE_ACCEPTED`; o envio e o cancelamento geram os `NOTIFICATION_*` de hoje. Nada é apagado: a migração falha em vez de sanear. |
| III. Segurança, autorização e sigilo | PASS | Autorização e processo encerrado continuam nos routers, antes da busca da conta (research R6). A existência da conta só chega a quem pode designar o cargo. O e-mail não traz quem designou nem link. A mensagem de erro repete só a chave do cargo gravado. Os `NOTIFICATION_*` da designação seguem o filtro dos de convite (R7). Conflito de interesse continua barrando em `can_manage_role_assignment`. |
| IV. IA como apoio | N/A | A feature não toca IA. |
| V. Testes orientados a jornadas | Exceção justificada | Cada história terá jornada; erros, concorrência, migração e visibilidade terão testes focados (quickstart). Os testes que provavam o acúmulo são ajustados (R9). Duas jornadas não passam pela API, porque o ator não usa rota: a do operador que migra a base (US5), pelo Alembic, e a de quem lê o manual (US6), pelas páginas de `manual/`, como a jornada do manual da Spec 051 (`tests/unit/test_mkdocs_access_matrix.py`). A exceção vai para a descrição do PR, para aprovação (Governança da constituição). |
| VI. Simples e cirúrgico | PASS | Uma conferência em `create_assignment` cobre os três caminhos. Uma função de envio chamada por dois chamadores, sem parâmetro-bandeira (R4). Sem rota nova. Mudança de contrato restrita à aprovada (SC-006). |
| VII. Documentação do estado atual | PASS | Páginas listadas em research R10; `poe docs-build` na entrega; prosa revisada com `stop-slop`. |

**Re-check pós-desenho**: PASS, com a exceção do princípio V registrada acima. O desenho não acrescentou tabela, rota,
evento nem permissão. Os dois valores novos (`assignment_email` e
`participant_assignment`) usam colunas de texto já existentes.

## Desenho

### Regra (US1, US3; FR-001 a FR-012, FR-024, FR-025)

- `create_assignment` confere a designação ativa do par (processo, usuário)
  entre as checagens do usuário e as do laboratório e levanta
  `ConflictError(code='role_already_held')` com o cargo ativo (research R1).
- A violação do índice depois da corrida vira o mesmo erro, com o cargo da
  vencedora consultado depois do `rollback` (R2). Os ids ficam em variáveis
  locais antes do `flush`.
- O texto e o código de `duplicate` saem de `create_assignment`.
- O aceite (`accept_invite`) não muda: a recusa sai de `create_assignment`
  antes de o convite mudar de estado, e o router não comita.

### Banco (US5; FR-004 a FR-007)

- `Assignment.__table_args__`: o índice perde `role_key`.
- Migração `b4d6f8a0c2e5` (revisa `f3b5d7e9a1c4`): confere os pares com
  acúmulo, falha com a lista, ou troca o índice; `downgrade` restaura as três
  colunas (R3).

### E-mail da designação (US2; FR-013 a FR-018)

- `renderers.py`: `ASSIGNMENT_EMAIL` e `render_assignment_email` (R4).
- `participant_service.py`: `ASSIGNMENT_SUBJECT` e `queue_assignment_email`,
  que pula a autodesignação e o e-mail não configurado (R4).
- `routers/process_participants.py`: `create_participant` recebe
  `SettingsDependency` e chama `queue_assignment_email` antes do `commit`;
  `revoke_participant` cancela o envio pendente da designação (R5).
- `routers/processes.py`: o filtro de `NOTIFICATION_*` cobre os dois tipos de
  objeto (R7).

### Convite para conta existente (US2; FR-019 a FR-023)

- `create_invite` busca a conta ativa pelo e-mail depois das checagens de
  canal e laboratório. Com conta e posse do e-mail comprovada
  (`contact_verification`, R11): designa, grava o convite `accepted`, os
  eventos e o envio da designação, e retorna como hoje (R6). Sem conta ou
  sem a prova: fluxo atual.
- `resend_invite`, `revoke_invite`, `accept_invite` e o router de convites
  não mudam.

### Leituras e alerts (FR-027, FR-028)

Sem mudança de código (R8).

### Testes e documentação (FR-029 a FR-032)

- Ajuste dos testes que montam o acúmulo ou o convite pendente para conta
  existente (R9), junto da mudança que o exige: o acúmulo com o índice (US5),
  o `duplicate` com a regra (US1) e o convite pendente com a conversão (US2).
- Testes novos previstos no [quickstart](quickstart.md).
- Manual (R10). `docs/observacoes-e-pendencias.md` já tem a seção da issue
  #85 (FR-029).

## Project Structure

### Documentation (this feature)

```text
specs/052-single-role-per-process/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── participants-and-invites.md
├── checklists/
│   └── requirements.md
└── tasks.md             # /speckit-tasks
```

### Source Code (repository root)

```text
src/pivma/
├── core/
│   ├── database/models.py          # índice de Assignment
│   ├── participant_service.py      # regra, corrida, ASSIGNMENT_SUBJECT, queue_assignment_email
│   └── invite_service.py           # conversão do convite para conta ativa
├── notifications/renderers.py      # assignment_email
└── routers/
    ├── process_participants.py     # envio na designação, cancelamento na revogação
    └── processes.py                # filtro de NOTIFICATION_* na linha do tempo

migrations/versions/b4d6f8a0c2e5_single_role_per_process.py

tests/
├── api/routers/                    # regra, erros, e-mail da designação, convite convertido, concorrência
├── integration/database/           # índice e corrida na regra (test_participant_rule.py)
├── integration/migrations/         # migração
├── unit/notifications/              # renderizador do e-mail da designação
├── unit/test_manual_single_role.py # jornada da US6 no manual
└── integration/journeys/           # uma jornada por história e as ajustadas

manual/                             # páginas de research R10
```

**Structure Decision**: projeto único de backend, nas pastas já existentes.
Nenhum módulo novo: a regra e o envio ficam em `participant_service`, que já
concentra a criação de designação.

## Riscos

| Risco | Mitigação |
|---|---|
| Conflito com ajustes da PR #90 em arquivos da Spec 051 | Nenhum arquivo da matriz muda (R8). Dos arquivos que a Spec 051 alterou, mudam só `models.py` (índice de `Assignment`), `processes.py` (filtro de notificações) e os testes da R9. Rebase pelo procedimento de PR empilhada. |
| Testes atuais que dependem do acúmulo não localizados pela busca | Tarefa de rodar a suíte com o índice novo antes das histórias (R9). |
| Front que trata `409 duplicate` na designação | Erro documentado no manual e no contrato; o front recebe uma mensagem legível com o mesmo status. |

## Complexity Tracking

| Exceção | Por que é necessária | Alternativa mais simples rejeitada |
|---|---|---|
| Princípio V: as jornadas da US5 e da US6 não passam pela API pública | O operador que migra a base usa o Alembic, e quem lê o manual usa as páginas de `manual/`. Nenhum dos dois chama rota. | Forçar uma rota para esses atores: criaria uma API sem uso só para o teste. |
