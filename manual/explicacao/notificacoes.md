# Notificações

Usos atuais: convite por e-mail, aviso de designação, recuperação de senha,
aviso de problema no recebimento de amostras, aviso da decisão sobre esse
problema, aviso de devolução da submissão, pedido de esclarecimento e aviso
da deliberação final.

Esta página trata do e-mail. O aviso dentro da plataforma, com estado de
leitura, é o [alert](alertas.md).

## Gravar junto, enviar depois

```mermaid
sequenceDiagram
    participant API
    participant DB as Banco
    participant W as Worker
    participant S as SMTP
    API->>DB: operação de negócio + pedido de envio<br/>(mesma transação)
    W->>DB: pega um pendente (FOR UPDATE SKIP LOCKED)
    W->>S: envia
    W->>DB: grava o resultado, apaga o conteúdo
```

A operação de negócio e o pedido de envio são gravados na mesma transação.
Se a operação for desfeita, nada é enviado. Se o servidor de e-mail estiver
fora do ar, a operação não falha: o envio fica pendente e o worker tenta
depois.

O worker pega um envio por vez com `FOR UPDATE SKIP LOCKED`, então vários
workers podem rodar sem enviar a mesma mensagem duas vezes.

## Tentativas

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> sent: SMTP aceitou
    pending --> pending: erro temporário<br/>espera e tenta de novo
    pending --> failed: erro permanente, prazo vencido,<br/>tentativas esgotadas, chave errada
    pending --> cancelled: convite aceito ou revogado,<br/>novo pedido de senha,<br/>reprocessamento da IA, exclusão do processo
```

| Erro | Tratamento |
|---|---|
| Temporário (4xx do SMTP, conexão, timeout) | Tenta de novo após 30 s, 60 s, 120 s… até 900 s, no máximo 5 vezes |
| Permanente (5xx, destinatário recusado) | Falha na hora |
| Prazo do convite ou do link vencido | Falha como `expired`, sem enviar |

## Conteúdo protegido

O conteúdo da mensagem fica cifrado no banco com `NOTIFICATION_ENCRYPTION_KEY`
(Fernet) enquanto está pendente, e é apagado quando o envio termina. Logs e
auditoria registram só identificadores, o tipo e o canal.

## Exclusão do processo

Excluir um processo cancela todos os envios pendentes ligados a ele, com
`error_code` `process_deleted`. O aviso de devolução usa um código próprio
(ver [Devolução da submissão](#devolucao-da-submissao)).

## Preferências

Três e-mails seguem a categoria que a pessoa liga ou desliga nas
[preferências](alertas.md#preferencias):

| E-mail | Categoria |
|---|---|
| `submission_returned_email` | Tarefas |
| `sample_receipt_nonconformity_email` | Tarefas |
| `sample_receipt_decision_email` | Bancada |

Convite, designação, recuperação de senha, pedido de esclarecimento e
deliberação final saem sempre. Um e-mail que já está na fila sai, mesmo que a
pessoa desligue a categoria depois.

## Problema no recebimento

Quando um laboratório registra um frasco fora de ordem, cada pessoa com
designação ativa no Grupo de Seleção de Amostras do processo recebe um e-mail
(`sample_receipt_nonconformity_email`) com o código do processo, o
laboratório, o código cego e o motivo. O e-mail nunca traz nome químico, CAS
nem SDS.

Quando o Grupo decide, cada pessoa com designação efetiva pelo laboratório
do frasco recebe um e-mail (`sample_receipt_decision_email`) com o código do
processo, o laboratório, o código cego, a situação resultante e a orientação
do Grupo, quando houver. O e-mail nunca traz a justificativa nem o código do
frasco novo.

Sem `NOTIFICATION_EMAIL_BACKEND`, o registro do laboratório e a decisão do
Grupo seguem: o Grupo recebe só a tarefa e o laboratório lê a orientação na
lista de frascos. Ao contrário do convite, esses avisos não são recusados,
porque ninguém pode ficar travado por uma configuração da implantação.

## Devolução da submissão

Quando a triagem pede revisão ou a pré-avaliação por IA devolve a submissão,
por resultado negativo ou por falha, cada pessoa com o cargo `proponent` ativo
no processo e conta ativa recebe um e-mail (`submission_returned_email`). O
aviso traz código e título do processo, a origem (`Triagem` ou `Pré-avaliação
por IA`), o prazo da tarefa e a orientação de acessar a pi\*VMA. O e-mail nunca
traz justificativa, pareceres, resultado da IA, indicação de falha da IA nem o
nome de quem avaliou.

O envio fica ligado à execução do retorno (`subject_type`
`submission_return_review`). O reprocessamento da IA e a exclusão do processo
cancelam o envio pendente, com `error_code` `return_review_cancelled`. Nas
decisões do proponente, inclusive a desistência, o envio segue.

Sem `NOTIFICATION_EMAIL_BACKEND`, a devolução conclui e a tarefa abre, sem
pedido de envio.

## Designação

Quando alguém designa uma pessoa para um cargo do processo, ela recebe um
e-mail (`assignment_email`) junto com o alert. O aviso traz código e título do
processo, o cargo e, nos cargos de laboratório, o nome do laboratório. Ele
não traz link nem o nome de quem designou.

O e-mail não sai para quem designa a si mesmo, para o proponente quando cria
o processo, nem para quem aceita um convite. Sem o canal de e-mail
configurado, só o alert sai.

O envio fica ligado à designação (`subject_type`
`participant_assignment`). Revogar a designação cancela o envio pendente, com
`error_code` `cancelled_revoked`. Os eventos `NOTIFICATION_*` desse envio só
aparecem na linha do tempo de quem gerencia participantes.

## Pedido de esclarecimento

Quem recebe um pedido do Grupo Gestor recebe um e-mail
(`clarification_requested_email`) junto com o alert, com o código e o título
do processo. O e-mail não traz o texto do pedido nem quem pediu. A resposta
gera só alert. Os eventos `NOTIFICATION_*` desse envio aparecem na linha do
tempo de quem gerencia participantes.

## Deliberação final

Quando o BraCVAM ou o Grupo Gestor delibera, cada participante com
designação efetiva, menos quem deliberou, recebe um e-mail
(`final_deliberation_email`) junto com o alert. O aviso traz código, título e
resultado. O relatório não vai anexo: a plataforma confere o acesso a cada
download. O e-mail também não traz a justificativa, as recomendações nem quem
deliberou.

Sem o canal de e-mail configurado, só os alerts saem, nos dois casos.

## Rastro

Envios ligados a um processo (convites, designações, avisos de recebimento, de devolução, de esclarecimento e de deliberação) gravam `NOTIFICATION_SENT`,
`NOTIFICATION_FAILED` ou `NOTIFICATION_CANCELLED` na linha do tempo. O convite
mostra a situação em `delivery`.

## Limite conhecido

Se o worker cair depois que o servidor SMTP aceitou a mensagem e antes de
gravar o resultado, a mensagem pode sair de novo.

## Estender

Um novo tipo de aviso precisa de um `kind`, um renderizador em
`src/pivma/infra/notifications/renderers.py` (assunto, texto e HTML) e uma
chamada a `enqueue_notification` dentro da transação da operação.
