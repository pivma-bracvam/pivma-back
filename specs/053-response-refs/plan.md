# Implementation Plan: Referências nas respostas da API (fase 1)

**Branch**: `feat/053-response-refs` | **Date**: 2026-12-04 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/053-response-refs/spec.md`

## Summary

As respostas ganham referências resumidas ao lado dos identificadores que já trazem. Os identificadores substituídos ficam marcados com `Field(deprecated=True)` e chegam ao OpenAPI como `deprecated: true`. Os catálogos ganham um schema de detalhe (`InstitutionDetail`, `LaboratoryDetail`, `ProfileDetail`, `AffiliationDetail`) com a auditoria como `UserRef`, usado só nas respostas de um objeto. A listagem continua com o schema atual. As referências saem em lote pelos helpers de `pivma.core.references`. Um teste de OpenAPI passa a barrar UUID solto fora das exceções. O manual recebe a convenção e a lista de campos obsoletos, e a spec traz o comunicado ao frontend ([research](research.md)).

## Technical Context

**Language/Version**: Python 3.14

**Primary Dependencies**: FastAPI 0.141, Pydantic 2.13 (`Field(deprecated=True)`), SQLAlchemy assíncrono, MkDocs

**Storage**: PostgreSQL, sem mudança de modelo nem migração

**Testing**: Pytest em `tests/api/routers/` (referências, OpenAPI, linha do tempo, tarefas, amostras, RBAC, catálogo, participantes e convites)

**Target Platform**: serviço web em Linux (Docker)

**Project Type**: web-service (backend)

**Performance Goals**: nenhuma rota com consulta por item a mais. Cada resposta ganha no máximo uma consulta de pessoas e uma de laboratórios ([R4](research.md#r4-carga-em-lote))

**Constraints**: nenhum campo atual some nem muda de tipo (SC-001); itens das listagens dos catálogos com o mesmo tamanho (SC-004); visibilidade de autores igual à de hoje (FR-013)

**Scale/Scope**: 9 schemas com campos novos, 4 schemas de detalhe novos, 28 campos obsoletos, 1 teste de convenção, 1 página do manual, 1 comunicado

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

A emenda 1.2.0 (regra de formato das respostas e de deprecação) está em PR próprio, `docs/constitution-1.2.0`. Esta spec a cumpre e depende dela no merge.

| Princípio | Antes | Depois do desenho |
|---|---|---|
| I. Requisitos e evidência | PASS: decisões do usuário de 2026-12-04 em Clarifications e em `docs/observacoes-e-pendencias.md` | PASS: cada decisão de [research](research.md) aponta o FR que atende |
| II. Rastreabilidade e auditoria | PASS: a auditoria ganha nome sem mudar o que é gravado | PASS: nenhum evento muda; `*_by` continua com o valor gravado |
| III. Segurança, autorização e sigilo | PASS: uma referência só aparece onde o identificador já aparece (FR-013) | PASS: `user` da linha do tempo sai do mesmo valor de `user_id`, já filtrado por cegamento ([R5](research.md#r5-autor-na-linha-do-tempo)); `UserRef` sem e-mail; os testes de cegamento cobrem o campo novo |
| IV. IA como apoio, decisão humana | PASS: não toca IA | PASS: não toca IA |
| V. Testes orientados a jornadas | PASS: jornada pela API em US1 a US4 | PASS com exceção: **US5** não tem ator na API. A jornada da US5 é a da pessoa que mantém a API: acrescentar um UUID solto e ver o teste de convenção falhar ([R7](research.md#r7-teste-de-convenção)) |
| VI. Simples e cirúrgico | PASS: só acréscimos; sem rota, tabela ou permissão nova | PASS: os schemas de detalhe herdam dos atuais; um helper novo em `references.py`; o alerta fica de fora ([R6](research.md#r6-alerta-de-tarefa)) |
| VII. Documentação do estado atual | PASS: FR-015 pede o manual | PASS: páginas listadas abaixo |
| Restrições técnicas (1.2.0) | PASS: a spec aplica a regra nova | PASS: campos obsoletos com `deprecated` e comunicado versionado |

## Project Structure

### Documentation (this feature)

```text
specs/053-response-refs/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── comunicado-frontend.md
├── contracts/
│   └── response-refs.md
├── checklists/
│   └── requirements.md
└── tasks.md
```

### Source Code (repository root)

```text
src/pivma/
├── schemas.py                      # campos novos, deprecated, schemas de detalhe
├── core/
│   ├── references.py               # audit_user_refs
│   ├── invite_service.py           # _invite_fields com *_by_user
│   └── sample_service.py           # blind_codes com laboratory
└── routers/
    ├── processes.py                # linha do tempo com user
    ├── tasks.py                    # TaskDetail com process e phase
    ├── rbac.py                     # ProfileDetail, atribuição, trilha
    ├── institutional.py            # InstitutionDetail, LaboratoryDetail, AffiliationDetail, trilha
    ├── process_participants.py     # assigned_by_user
    └── collection_templates.py     # *_by_user no detalhe

tests/api/routers/
├── test_response_conventions_openapi.py   # novo
├── test_catalog_references.py             # detalhe × listagem, trilhas
├── test_participant_references.py         # designações e convites
├── test_process_references.py             # linha do tempo, tarefa
└── (testes de cegamento da linha do tempo e de amostras, estendidos)

manual/referencia/listagens-e-referencias.md
docs/observacoes-e-pendencias.md
```

**Structure Decision**: backend único, a mesma estrutura das Specs 033 e 051.

## Páginas do manual

- `manual/referencia/listagens-e-referencias.md`: "Referências resumidas" sem a frase sobre auditoria como identificador; seções novas "Formato das respostas" e "Campos obsoletos".
- Páginas de guia que citam `user_id` da linha do tempo, `laboratory_name` dos códigos ou a auditoria dos catálogos, se houver (conferir com `grep` na implementação).
