# Research: Preferências de notificação (Spec 058)

Base: `feat/057-consolidation-deliberation` (`7e21dea`).

## R1. Onde a escolha é conferida

**Decisão**: uma cláusula SQL sobre `User.id`, "não existe preferência ativa desligada para esta categoria". Entra na consulta de contas ativas de `add_alerts`, por onde todo alert passa, e nas três consultas de e-mail que podem ser desligadas:

| Consulta | E-mail | Categoria |
|---|---|---|
| `process_engine._return_email_recipients` | devolução da submissão | `tasks` |
| `sample_receipt_service._selection_group_recipients` | problema no recebimento | `tasks` |
| `sample_receipt_service._laboratory_recipients` | decisão sobre o problema | `bench` |

**Motivo**: cada operação já calcula os destinatários numa consulta a `users`; a cláusula não cria consulta extra. Designação, pedido de esclarecimento, deliberação, convite e senha não mudam, porque são obrigatórios (FR-006).

**Leitura única por acontecimento** (revisão da implementação): devolução, problema no recebimento e decisão mandam alert e e-mail. Duas consultas em `READ COMMITTED` podiam ver escolhas diferentes, e a pessoa recebia um canal sem o outro. Cada um desses acontecimentos consulta antes os candidatos ao e-mail, já com a escolha de cada um (`email_recipients`). O e-mail vai a quem quer a categoria, e o alert repete essa escolha para as mesmas pessoas; quem só recebe alert segue a cláusula direta. As demais regras de destinatário continuam próprias de cada canal. A consulta é a que o e-mail já fazia, agora antes do alert, e só alcança os candidatos do acontecimento: ler todas as contas que desligaram a categoria estouraria o limite de parâmetros do PostgreSQL.

**Alternativas**:
- Conferir em `enqueue_notification`: a função recebe um endereço, não uma pessoa, e atende convites a quem não tem conta.
- Derivar o e-mail da lista de alerts criados: as regras de destinatário do alert e do e-mail diferem hoje, e a mudança alteraria quem recebe.
- Filtrar na leitura da caixa: o e-mail não passa por ela, e religar a categoria mostraria avisos antigos, contra a spec.

## R2. Como guardar a escolha e o histórico

**Decisão**: uma tabela, `notification_preferences`. Mudar a escolha exclui logicamente a linha ativa e insere outra. A linha ativa é a escolha; as excluídas são o histórico (FR-010).

**Motivo**: o projeto já guarda designações assim, e `AuditMixin` traz autor e momento. Sem linha, vale ligada: a migração não preenche nada, e conta nova não precisa de registro.

**Alternativas**: tabela de histórico à parte (duas escritas para o mesmo fato); coluna JSON em `users` (sem histórico nem `CHECK`); evento em `audit_events` (exige processo, e outros participantes leem).

## R3. Categorias no código

**Decisão**: as quatro categorias ficam em `notification_preference_service`. Em `alert_service`, ao lado das constantes `kind`, ficam um dicionário `kind` → categoria com os 14 tipos e um conjunto com os cinco obrigatórios. Um teste compara o dicionário com as constantes (FR-012). Um `kind` fora do dicionário falha com `KeyError`. `alert_service` importa o serviço novo para usar a cláusula, e o serviço novo não o importa: o inverso fecharia um ciclo.

**Motivo**: a lista é fixa, e quem criar um tipo vê o dicionário ao lado. Categoria em tabela ou YAML seria configuração que ninguém pediu.

## R4. Contrato

**Decisão**: `GET` e `PATCH /notification-preferences`, sempre da pessoa logada. O `PATCH` recebe só as categorias que mudam e recusa campo desconhecido, inclusive `assignments`, com `422 validation_error`.

**Motivo**: segue `/alerts`, em que o dono é implícito, e a rota sem id de usuário cumpre FR-009. O corpo é validado inteiro antes de gravar, então um erro não muda nada (FR-004).

**Alternativas**: `PATCH /auth/me` já trata identidade e senha; um `PUT` por categoria exigiria várias chamadas para uma tela.

## R5. Concorrência

**Decisão**: o `PATCH` trava a linha da própria conta com `FOR NO KEY UPDATE` (`with_for_update(key_share=True)`, já usado em `rbac.py`) antes de ler e gravar.

**Motivo**: dois `PATCH` simultâneos da mesma pessoa tentariam inserir duas linhas ativas, e um falharia no índice único. Essa trava não bloqueia a inserção de alerts, cuja chave estrangeira pede `FOR KEY SHARE`. O histórico usa `clock_timestamp()`, lido uma vez depois da trava, para uma escolha terminar no instante em que a outra começa: o `now()` da auditoria é o início da transação, e uma mudança que esperou registraria o fim da escolha anterior antes do começo dela. Se a conta foi desativada durante a espera, ele responde `401`, como `lock_accounts`. O `PATCH` não segura outra trava ao esperar, então não fecha ciclo com `lock_accounts` (Spec 057, R9).

A operação que gera o aviso não trava a preferência: lê o que está confirmado naquele momento, como a spec define.

## R6. Efeitos conferidos

- `deliberation_service._notify` monta os e-mails a partir dos alerts criados. O tipo é obrigatório, então a lista não muda. É o único uso do retorno de `add_alerts` fora de `alert_service`.
- `GET /tasks` não lê `alerts` (FR-008).
- A suíte atual não cria preferências, portanto prova o SC-003.
- Contratos do front: nenhum campo existente muda.
