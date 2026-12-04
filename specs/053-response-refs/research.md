# Research: Referências nas respostas da API (fase 1)

## R1. Marcar campos obsoletos

**Decision**: `Field(deprecated=True, description='Obsoleto: use <substituto>. Sai na Spec 054.')`.

**Rationale**: Verificado com Pydantic 2.13.4 e FastAPI 0.141.1. O campo continua serializado igual, o OpenAPI o publica com `deprecated: true`, e o Swagger o mostra riscado. A serialização não emite aviso. Ler o atributo no código Python emite `DeprecationWarning`, por isso os builders passam o valor no construtor e nunca leem o atributo obsoleto. Os testes leem o JSON da resposta. O pytest roda com `-p no:warnings`. (FR-010)

**Alternatives considered**: só descrição em texto (o OpenAPI não marca, e o frontend não vê no Swagger); cabeçalho `Deprecation` por rota (a deprecação é por campo, não por rota).

## R2. Nome da referência de auditoria

**Decision**: `<campo>_user: UserRef | None` ao lado de cada `*_by`. A Spec 054 troca o tipo de `*_by` para `UserRef` e remove `*_by_user`, num deploy sincronizado com o frontend.

**Rationale**: Decisão do usuário (Clarifications). O nome final `*_by: UserRef` segue `decided_by` e `waived_by`, que já são assim. (FR-006, FR-007, FR-008)

**Alternatives considered**: `*_by_user` como nome definitivo (deixaria dois padrões no contrato); trocar o tipo já na fase 1 (quebra os validadores do frontend).

## R3. Resumo e detalhe nos catálogos

**Decision**: `InstitutionDetail(InstitutionPublic)`, `LaboratoryDetail(LaboratoryPublic)`, `ProfileDetail(ProfilePublic)` e `AffiliationDetail(AffiliationPublic)`, cada um com os `*_by_user` dos `*_by` do pai. Esses são o `response_model` de GET por id, POST e PATCH. `CollectionTemplatePublic` já é o detalhe e ganha `created_by_user` e `updated_by_user` (o template não tem `deleted_by`). As listagens continuam com `*Public` e `CollectionTemplateSummary`.

**Rationale**: A listagem não cresce (FR-009, SC-004). Herdar mantém os campos atuais no detalhe (SC-001). Na Spec 054, a listagem perde a auditoria, e o detalhe troca o tipo.

**Alternatives considered**: acrescentar `*_by_user` no schema compartilhado (aumenta cada item da listagem); separar já `*Summary` sem auditoria (remove campo na fase 1).

## R4. Carga em lote

**Decision**: Reusar `user_refs` e `laboratory_refs` de `pivma.core.references`. Um helper novo, `audit_user_refs(refs, **ids)`, monta o dicionário `{'<nome>_user': UserRef | None}` a partir de um mapa já carregado. Em listas (convites, designações, trilhas), o builder junta os ids da página e chama `user_refs` uma vez. No detalhe, uma chamada com os três ids do objeto.

**Rationale**: Uma consulta de pessoas por resposta, o padrão da Spec 033 (R6). (FR-012)

**Alternatives considered**: `selectinload` de relacionamentos de auditoria (o modelo não tem esses relacionamentos e teria de ignorar a exclusão lógica em cada um).

**Observação**: `affiliation_public` já faz consultas por item na listagem de vínculos. Isso vem de antes e fica fora desta spec. O detalhe acrescenta uma consulta.

## R5. Autor na linha do tempo

**Decision**: O builder calcula `author_id` uma vez com a regra atual (nulo em `hidden_authors` e em `TRIAGE_AUTHOR_EVENTS` sem `triage.review`) e usa o mesmo valor para `user_id` e para `user = refs.get(author_id)`. Os refs saem de `user_refs` com os autores visíveis da página.

**Rationale**: Uma regra só para os dois campos impede que `user` vaze o que `user_id` esconde. (FR-001, FR-013)

**Alternatives considered**: carregar o autor por relacionamento do evento (cada caminho de cegamento teria de ser repetido).

## R6. Alerta de tarefa

**Decision**: `AlertTarget` não muda.

**Rationale**: `task_opened` é o único tipo de alerta com destino de tarefa e já grava `activity_key` em `params` (`alert_service.py`). A chamada do frontend a `GET /tasks/{id}` ao abrir o alerta também serve para conferir se a tarefa ainda está acessível. O comunicado indica `params.activity_key`.

**Alternatives considered**: `target.activity_key` (duplica um dado que já existe e não elimina a checagem de acesso).

## R7. Teste de convenção

**Decision**: `tests/api/routers/test_response_conventions_openapi.py` percorre os schemas alcançáveis pelas respostas 2xx do OpenAPI e:

1. falha em propriedade UUID, ou lista de UUID, diferente de `id`, que não está em `ALLOWED` nem marcada `deprecated`;
2. falha em `*_by` sem `deprecated` dentro do item (`data[]`) de uma listagem;
3. falha em entrada de `ALLOWED` que não existe mais, para a lista não apodrecer.

`ALLOWED` é um dicionário `{'Schema.campo': 'motivo'}`, com os motivos das categorias do manual: recurso próprio, pai na URL, eco de filtro, escopo de acesso, alvo polimórfico e dívida registrada.

**Rationale**: O teste faz a regra da constituição valer sem revisão manual. A jornada da US5 é a da pessoa que mantém a API. (FR-014)

**Alternatives considered**: lint estático sobre `schemas.py` (não vê herança nem schemas genéricos de listagem).

## R8. Testes

**Decision**: Jornadas pela API nas histórias 1 a 4, estendendo os arquivos de referência existentes. Testes focados para cegamento da linha do tempo, igualdade entre campo obsoleto e substituto, ausência de `*_by_user` na listagem, `deprecated` no OpenAPI e e-mail fora de `UserRef`. Os testes atuais continuam sem mudança nas asserções sobre os campos antigos (SC-001).

**Rationale**: `testing-methodology`: jornada primeiro e, depois, a matriz de risco. Os riscos são cegamento, compatibilidade e tamanho da listagem.

## R9. Impacto no frontend

**Decision**: O comunicado lista cada campo obsoleto com o lugar onde o `pivma-front` o usa hoje:

- `services/Tarefa.ts` (validador de `TaskDetail.process_id`);
- `services/Institucional.ts` e `types/Institucional.ts`, `types/Rbac.ts` (auditoria dos catálogos);
- `services/ParticipacaoProcesso.ts` e `types/ParticipacaoProcesso.ts` (`assigned_by`, `created_by`, `accepted_by`, `revoked_by`);
- `app/(paginas)/processos/composition-workspace.tsx` (compara `accepted_by` com `participant.user.id`);
- `types/Triagem.ts` e a tela da triagem (linha do tempo);
- `types/Observabilidade.ts` (`actor_user_id`);
- `app/(paginas)/api/processes/[processId]/samples/route.ts` (BFF com lista fixa de campos dos códigos cegos).

**Rationale**: O frontend escreve os tipos à mão e não percebe mudança de contrato sozinho.

## R10. Fora do escopo

Compressão das respostas; consultas por item em `available_lifecycle_actions` na listagem de processos; consultas por item em `can_manage_role_assignment` na listagem de convites (achado durante a implementação: o número de consultas cresce com os convites; o teste da Spec 053 mede só as consultas de pessoas); enums em texto livre e a caixa de `Nonconformity`; objetos sem schema (`dict[str, Any]`); paginação em memória (`paginate_items`); consultas por item na listagem de vínculos. Os IDs de `EvaluationAssignmentPublic`, `ProcessInstanceDetail.collection_template_id`, `ReferenceImpactVersion.definition_id` e `criterion_id` entram em `ALLOWED` como dívida registrada.

## R11. Achados da implementação

- **Entidades sem detalhe**: convites e designações não têm consulta por id. A listagem é a única resposta e mantém a auditoria no item. O teste de convenção registra a exceção em `LIST_AUDIT_ALLOWED`, e a emenda 1.2.0 limita a regra da listagem às entidades com detalhe.
- **`AlertTarget.process_id`**: o teste de convenção o encontrou. Fica em `ALLOWED` como destino de navegação; código e título do processo já vêm em `params`.
- **Caracterização da Spec 051**: os snapshots de `timeline` e `participants` em `tests/api/routers/data/access_matrix_characterization.json` foram regravados. Um script comparou o arquivo antigo com o novo sem as chaves novas (`user` nos eventos, `assigned_by_user` nas designações): as quatro rotas ficaram idênticas.
