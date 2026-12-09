# Designar participantes

Com a triagem aprovada, a Fase 2 abre as oito atividades de atribuição de
cargo ao mesmo tempo. Cada uma fecha numa designação ou numa revogação, quando o cargo fica com ao
menos uma designação ativa e sem convite pendente. Revogar o último convite
de um cargo vazio não fecha a atividade.

Se a homologação da estrutura reprova um cargo, a atribuição volta
com uma execução nova e o motivo. Designar e revogar não fecham essa
execução, então você pode trocar pessoas em qualquer ordem. Quando terminar,
declare a conclusão (veja [Concluir uma atribuição reaberta](#concluir-uma-atribuicao-reaberta)).

Criar um convite adicional depois que a atribuição concluiu não reabre a
atividade nem impede, por si só, a homologação. O BraCVAM confere as
designações ativas e a consistência das amostras no momento da decisão.
Em atribuições abertas ou reabertas, os convites pendentes continuam
impedindo a conclusão.

```mermaid
flowchart TD
    T[triage_evaluation] --> S[assign_sponsor]
    T --> GM[assign_group_manager]
    T --> SSG[assign_sample_selection_group]
    T --> LL[assign_lead_laboratory]
    T --> PL[assign_participating_laboratory]
    T --> ST[assign_statistician]
    T --> CO[assign_collaborator]
    T --> AH[assign_adhoc_evaluator]
    SSG --> SD[sample_definition]
    PL --> SD
    ST --> SP[statistical_plan<br/>Estatístico]
```

Quando `assign_statistician` fecha, o Estatístico recebe a tarefa do plano
estatístico. Veja [Enviar o plano estatístico](enviar-o-plano-estatistico.md).

## Quem pode designar

Designar, convidar, reenviar, revogar e concluir um cargo exigem uma destas
condições:

- `process.participants.manage`, que o Administrador e o BraCVAM têm. Vale
  para qualquer cargo.
- Um cargo no processo que edita a atividade de atribuição daquele cargo,
  sem conflito de interesse vigente. O Grupo Gestor edita as atribuições de
  Grupo de Seleção de Amostras, Laboratório Líder, Laboratórios
  Participantes, Estatístico, Colaboradores e Comitê ADHOC.

| Cargo designado | Admin, BraCVAM | Grupo Gestor | Demais |
|---|---|---|---|
| `sponsor`, `group_manager` | sim | `403` | `403` |
| Os seis cargos acima | sim | sim | `403` |
| `study_manager`, `peer_reviewer`, `regulatory_observer` | sim | `403` | `403` |

Quem gere algum cargo do processo vê todas as designações, o histórico e os
eventos de designação e convite da linha do tempo. `GET .../invites`
devolve só os convites dos cargos que você gere.

Processos criados com a versão anterior dos templates mantêm o BraCVAM como
único executor das atribuições.

## Um cargo por pessoa no processo

Cada pessoa ocupa no máximo um cargo ativo em cada processo. O proponente
já ocupa o cargo `proponent` no processo que criou. Os perfis Admin e
BraCVAM não contam como cargo, e a mesma pessoa pode ter outro cargo em
outro processo.

O cargo `adhoc_evaluator` é a exceção: quem tem perfil de acesso com
alguma permissão, como Administrador, BraCVAM ou um perfil personalizado,
não pode ser parecerista ad hoc (`409 adhoc_evaluator_permission_conflict`).
Toda permissão de perfil vale na plataforma inteira, e várias abrem o
proponente e os laboratórios.

A regra vale para a designação direta, para o convite e para o aceite.
Designação revogada ou excluída libera a pessoa. Designação ativa sem
efeito, como a de usuário desativado ou de laboratório inativo, ainda ocupa
o cargo.

Para trocar o cargo de alguém, revogue a designação atual e designe a
pessoa no cargo novo. As duas ficam no histórico.

## Designar uma pessoa já cadastrada

```bash
curl -s -X POST $API/processes/$PID/participants -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"user_id":"…","role_key":"group_manager"}'
```

Cargos de laboratório (`lead_laboratory`, `participating_laboratory`) exigem
`laboratory_id`, e o usuário precisa de vínculo ativo com esse laboratório.
Veja [Administrar usuários e acessos](administrar-usuarios-e-acessos.md#vincular-a-um-laboratorio).

| Erro | Quando |
|---|---|
| `403 forbidden` | Quem chama não pode gerir o cargo |
| `409 inactive_entity` | Usuário ou laboratório inativo |
| `409 role_already_held` | O usuário já tem um cargo ativo no processo. A mensagem nomeia o cargo |
| `409 adhoc_evaluator_permission_conflict` | Designar `adhoc_evaluator` a quem tem perfil de acesso com permissão |
| `409` | Usuário sem vínculo com o laboratório; processo encerrado |

A API confere a conta antes da regra do cargo, e a regra antes do
laboratório.

### E-mail da designação

A pessoa designada recebe um alert e, com e-mail configurado, o e-mail da
designação. O e-mail diz o processo, o cargo e o laboratório, quando há, e
não traz link nem quem designou. Ele não sai quando:

- a pessoa designa a si mesma (também não há alert);
- o e-mail não está configurado (só o alert sai);
- o processo é criado (o proponente não recebe aviso);
- a designação vem do aceite de um convite.

Revogar a designação cancela o e-mail que ainda não saiu.

## Convidar por e-mail

Use o convite quando você só conhece o e-mail da pessoa, com ou sem conta:

```bash
curl -s -X POST $API/processes/$PID/participants/invites -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"email":"gestora@example.com","role_key":"group_manager","channel":"email"}'
```

| `channel` | Efeito |
|---|---|
| `link` (padrão) | A resposta traz o `token`; você compartilha o link |
| `email` | A API envia o link para o e-mail. Exige e-mail e `INVITE_URL_TEMPLATE` configurados, senão `409 channel_unavailable` |

O e-mail deve vir só com o endereço. A forma com nome
(`Maria <maria@example.com>`) responde `422`.

Quem já tem conta também recebe o convite `pending` e aceita pelo link. O
cadastro não confirma que a pessoa é dona do e-mail, e o token do convite,
que só chega a quem recebe o link, serve de prova. Por isso a criação não
diz se o e-mail tem conta nem se a pessoa já ocupa um cargo: o
`409 role_already_held` aparece no aceite.

!!! note "Estado atual"
    O backend já sabe designar na hora quem comprovou a posse do e-mail: o
    convite voltaria `accepted`, com `accepted_by` igual à conta, e a pessoa
    receberia o e-mail da designação no lugar do link. Nenhuma conta
    comprova a posse hoje, porque o canal de verificação ainda não foi
    escolhido.

O convite vale `INVITE_EXPIRATION_HOURS` (168 horas, ou 7 dias, por padrão).
`GET .../invites` lista os convites com `delivery` (situação do envio).
Reenviar (`.../invites/{id}/resend`) renova o token e o prazo; revogar
(`.../invites/{id}/revoke`) cancela o envio pendente.

Quem recebe:

1. Abre a página do convite, que chama `GET /invites/{token}` (pública) para
   mostrar processo e cargo.
2. Entra ou cria a conta com o mesmo e-mail do convite.
3. Aceita com `POST /invites/{token}/accept`. E-mail diferente:
   `403 invite_email_mismatch`; expirado: `409 invite_expired`; convite
   aceito ou revogado: `409 invite_not_pending`; cargo ativo no processo:
   `409 role_already_held`.

Na recusa por cargo ativo, o convite continua `pending`. Quem gere o cargo
decide se revoga o convite.

## Consultar e revogar

| Ação | Rota |
|---|---|
| Listar designações | `GET /processes/{id}/participants` |
| Histórico | `GET /processes/{id}/participants/history` |
| Revogar | `DELETE /processes/{id}/participants/{assignment_id}` |

Cada designação traz `effective`. Uma designação ativa deixa de dar acesso
quando o usuário é desativado ou, nos cargos de laboratório, quando o vínculo,
o laboratório ou a instituição deixam de estar ativos. Veja
[Autorização](../explicacao/autorizacao.md#designacao-efetiva).

## Concluir uma atribuição reaberta

Depois de corrigir um cargo reprovado na homologação, declare que terminou.
Pode declarar quem pode designar o cargo.

```bash
curl -s -X POST $API/processes/$PID/participants/roles/participating_laboratory/complete \
  -H "Authorization: Bearer $TOKEN"
```

A resposta traz `activity_key`, `run_number` e `status` `COMPLETED`. Se era o
último ponto reprovado, a homologação reabre para o BraCVAM e o Grupo
Gestor.

| Erro | Quando |
|---|---|
| `403 forbidden` | Sem gestão do cargo ou com conflito de interesse vigente no processo |
| `404 not_found` | Processo inexistente ou excluído, ou cargo sem atribuição no processo |
| `409 invalid_transition` | A atribuição não está em andamento |
| `409 pending_invites` | O cargo tem convite pendente |
| `409 role_without_designation` | O cargo não tem designação ativa |
| `409 process_closed` | Processo encerrado, cancelado ou arquivado |

## Declarar conflito de interesse

O próprio designado declara, sobre a sua designação:

```bash
curl -s -X POST $API/processes/$PID/participants/$ASSIGNMENT_ID/conflicts \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"has_conflict":true,"justification":"Fui coautor do método."}'
```

O histórico é só de inclusão. Conflito vigente bloqueia o parecer e a decisão
de triagem, a ação em tarefas e a leitura das amostras cegas no processo
inteiro. A justificativa só é visível ao declarante e aos gestores.
