# Escopo atual

O que o backend resolve hoje, comparado aos requisitos RF001–RF062 do
[Plano de Trabalho da Fase II](https://github.com/pivma-bracvam/pivma-back/blob/develop/.specify/memory/plano-de-trabalho-fase-ii.md).
O plano é a fonte de requisitos; esta página só descreve o estado do código.

Legenda: **Sim** atende; **Parcial** atende parte, com o limite descrito;
**Não** não existe no backend.

```mermaid
flowchart LR
    E1[Etapa 1<br/>Submissão e triagem]:::sim --> E2[Etapa 2<br/>Governança e amostras]:::sim
    E2 --> E3[Etapa 3<br/>Ensaio interlaboratorial]:::parcial
    E3 --> E4[Etapa 4<br/>Avaliação, estatística e conclusão]:::parcial
    classDef sim fill:#2e7d32,color:#fff
    classDef parcial fill:#f9a825,color:#000
    classDef nao fill:#9e9e9e,color:#fff
```

## Gestão de usuários (RF001–RF006)

| RF | Requisito | Estado | Como |
|---|---|---|---|
| RF001 | Cadastro e autenticação | Sim | Cadastro público, login por cookie ou Bearer, recuperação de senha |
| RF002 | Perfis de acesso | Sim | Perfis globais com permissões; Administrador e BraCVAM oficiais. O perfil de cada conta mostra os cargos globais vigentes e os cargos locais por processo |
| RF003 | Vinculação institucional | Sim | Instituições, laboratórios e vínculos de usuários |
| RF004 | Controle de acesso | Sim | Permissão global, cargo no processo, matriz de acesso central (acompanhar, ver, editar e identidade), isolamento por laboratório |
| RF005 | Designação de participantes | Sim | Designação direta e convite por link ou e-mail, pelo BraCVAM e, nos seis cargos que vêm depois dele, pelo Grupo Gestor. Cada pessoa ocupa no máximo um cargo ativo por processo. Sem verificação de e-mail no cadastro, quem já tem conta também aceita o convite pelo link |
| RF006 | Conflito de interesse | Sim | Declaração por designação; bloqueia decisões no processo |

## Submissão de métodos (RF007–RF014)

| RF | Requisito | Estado | Como |
|---|---|---|---|
| RF007 | Submissão estruturada | Sim | Quatro tipos de submissão, cada um com seu formulário dinâmico, e um tipo temporário de teste com formulário curto; código sequencial por ano (`VAL-2026-0001`) |
| RF008 | Anexos | Sim | Campos de arquivo, com tipo e tamanho validados |
| RF009 | Edição durante a elaboração | Sim | Rascunho; reabertura pela revisão do retorno |
| RF010 | Versionamento | Sim | Cada reenvio é uma nova execução; as versões devolvidas ficam guardadas com a justificativa (`submission-versions`) |
| RF011 | Notificação dos retornos | Sim | A devolução vira tarefa, alert e e-mail ao proponente, pela triagem e pela IA; aprovação e rejeição da triagem e ida para a triagem pela IA viram [alert](alertas.md) |
| RF012 | Gestão eletrônica de documentos | Parcial | Anexos guardados por campo; sem classificação ou busca de documentos |
| RF013 | Verificação por IA | Sim | Pré-avaliação por critérios |
| RF014 | Envio para análise | Sim | O envio abre a pré-avaliação ou a triagem |

## Base de conhecimento da IA (RF015–RF023)

| RF | Requisito | Estado | Como |
|---|---|---|---|
| RF015 | Base de conhecimento | Parcial | Avaliações e critérios configuráveis; não há documentos indexados nem busca semântica (o pgvector está instalado, mas sem uso) |
| RF016 | Taxonomia de validação | Parcial | Tipos de verificação e severidade fixos; sem taxonomia própria |
| RF017 | Critérios de análise | Sim | Critérios em linguagem natural por avaliação |
| RF018 | Fontes documentais | Parcial | Referências normativas como metadados (identificador, versão), sem o arquivo |
| RF019 | Versionamento da configuração | Sim | Versões publicadas imutáveis |
| RF020 | Checklist de completude | Parcial | Critérios do tipo `presence` |
| RF021 | Inconsistências | Parcial | Critérios `conformity` e `cross_field_consistency` |
| RF022 | Registro das análises | Sim | Resultado por critério guardado em cada execução |
| RF023 | Validação humana | Sim | Retorno do triador por item e contestação pelo proponente |

## Aprovação e gestão do processo (RF024–RF034)

| RF | Requisito | Estado | Como |
|---|---|---|---|
| RF024 | Configuração do fluxo | Parcial | Fases e atividades em YAML no repositório; pela API, só os campos dos formulários |
| RF025 | Análise inicial | Sim | Triagem |
| RF026 | Aprovar, devolver, rejeitar | Sim | Triagem: `APPROVED`, `NEEDS_REVISION`, `REJECTED`. Homologação da estrutura: aprovar ou reprovar pontos da Etapa 2, que voltam para nova execução |
| RF027 | Registro de deliberações | Parcial | Decisões da triagem e da homologação da estrutura com autor, data e justificativa; a homologação guarda os pontos reprovados e os motivos; a deliberação final guarda resultado, justificativa e recomendações; sem deliberações colegiadas |
| RF028 | Reuniões e atas | Não | |
| RF029 | Prazos | Parcial | Prazo por atividade no template; não há prazo por participante nem ajuste manual |
| RF030 | Visualização do fluxo | Sim | `GET /processes/{id}/progress` mostra a todo cargo do processo as fases com a situação (concluída, em andamento ou não iniciada), a fase atual, as atividades em andamento e quem ocupa os cargos, com recorte por cargo ([guia](../guias/acompanhar-andamento.md)) |
| RF031 | Painel de monitoramento | Parcial | Contagens e resumo em `GET /tasks` |
| RF032 | Comentários | Não | Só comentários nos pareceres de campo da triagem |
| RF033 | Notificações | Parcial | Caixa de [alerts](alertas.md) por usuário com tarefas novas, decisões, designações, laboratórios e desistência; e-mail em convites, designações, recuperação de senha, problemas no recebimento de amostras, decisão sobre eles e devolução da submissão; cada pessoa [liga ou desliga](alertas.md#preferencias) os avisos por categoria; sem lembrete de prazo nem aviso em tempo real |
| RF034 | Logs e auditoria | Sim | Linha do tempo por processo, históricos de RBAC e catálogo, logs estruturados |

Na homologação, o BraCVAM ou o Grupo Gestor confere as designações ativas, o plano
estatístico e a consistência das amostras. Um convite adicional criado após a conclusão do cargo não
reabre a atividade nem bloqueia a aprovação. Veja
[Designar participantes](../guias/designar-participantes.md).

## Ensaio interlaboratorial (RF035–RF047)

| RF | Requisito | Estado | Como |
|---|---|---|---|
| RF035 | Configuração do ensaio | Não | |
| RF036 | Formulários dinâmicos | Sim | Mesmo motor de formulários e editor de campos; templates de coleta definem as colunas do arquivo de resultados e o arquivo-modelo em CSV e Excel |
| RF037 | Gestão dos laboratórios | Sim | Catálogo, vínculos e designação de laboratórios |
| RF038 | Codificação de amostras | Sim | Substâncias com gabarito, faixa térmica, frasco, reserva e GHS; SDS; sugestões pelo PubChem; códigos cegos por laboratório; etiquetas com QR |
| RF039 | Despacho | Não | |
| RF040 | Check-in das amostras | Sim | Registro por frasco (data e hora, temperatura, embalagem, observação, fotos); inconformidade decidida pelo Grupo de Seleção: aceitar com ressalva, reenviar com código novo ou desclassificar |
| RF041 | Registro da execução | Parcial | Motor de execução por laboratório pronto; nos templates, o recebimento, o envio dos resultados e a destinação das amostras, sem atividade própria do ensaio |
| RF042 | Ingestão de resultados | Sim | O laboratório envia o arquivo de resultados em CSV ou Excel no formato do template de coleta, vê a prévia dos erros por linha e coluna e confirma |
| RF043 | Dados brutos | Parcial | O arquivo de resultados original fica guardado para download; sem anexo de imagens ou laudos do ensaio |
| RF044 | Acesso por laboratório | Sim | Cada laboratório vê só a própria execução |
| RF045 | Submissão dos resultados | Sim | A confirmação conclui a execução do laboratório; Estatístico, Grupo Gestor, Gerente do Estudo, Admin e BraCVAM leem os resultados por código cego |
| RF046 | Monitoramento interlaboratorial | Parcial | Gestor vê as tarefas de todos os laboratórios e recebe alert a cada execução concluída; o Grupo de Seleção vê as inconformidades do recebimento e a destinação dos frascos; sem painel de recebimento ou resultados |
| RF047 | Reprodutibilidade | Não | |

O template de coleta não tem colunas calculadas, registro de ensaio
fracassado, reordenação em lote nem exclusão do template. O laboratório
baixa o arquivo-modelo do template vinculado ao processo e envia os
resultados nele; depois presta contas de cada frasco recebido, com o MTR
opcional e o aceite do termo. O aceite é o da conta autenticada, sem
assinatura pelo gov.br. Veja [Fechar a bancada](../guias/fechar-a-bancada.md).

## Avaliação ad hoc, estatística e conclusão (RF048–RF062)

| RF | Requisito | Estado | Como |
|---|---|---|---|
| RF048 | Designação de avaliadores ad hoc | Sim | Cargo `adhoc_evaluator` designável; os designados recebem a tarefa da avaliação quando ela abre |
| RF049 | Distribuição dos materiais | Parcial | O comitê lê os dados brutos confirmados e as métricas descritivas na plataforma, com rótulos cegos. O formulário de submissão, o plano estatístico e o protocolo não chegam ao comitê |
| RF050 | Revisão cega | Sim | O gabarito das substâncias fica restrito ao Grupo de Seleção. Na avaliação ad hoc, laboratórios e substâncias aparecem como "Laboratório Cego #n" e "Substância #n". Na linha do tempo e no andamento, avaliador ad hoc e revisor por pares não veem o proponente nem os outros avaliadores, e um especialista não vê o parecer de outro antes do encerramento |
| RF051 | Registro de pareceres | Sim | Cada especialista salva, edita e envia o parecer, com classificação e justificativa. Veja [Avaliar como Comitê ad hoc](../guias/avaliar-como-comite-ad-hoc.md) |
| RF052 | Anexação de arquivos | Parcial | Um PDF por parecer; um novo substitui o anterior |
| RF053 | Avaliação com apoio de IA | Não | |
| RF054 | Consolidação das recomendações | Sim | O Grupo Gestor lê os pareceres lado a lado, pede esclarecimentos e envia a síntese. Veja [Concluir a avaliação](../guias/concluir-a-avaliacao.md) |
| RF055–RF059 | Análise estatística | Não | O Estatístico envia o plano estatístico na Etapa 2, e o BraCVAM o confere na homologação da estrutura; não há tratamento estatístico dos resultados |
| RF060 | Validação final | Sim | Deliberação do BraCVAM ou do Grupo Gestor, com resultado, justificativa e recomendações; encerra o processo |
| RF061 | Relatório final | Parcial | Quem delibera envia o relatório em PDF, e os participantes o baixam; a plataforma não gera o relatório |
| RF062 | Exportação | Parcial | Download do relatório final em PDF; sem exportação de dados nem planilha |

## Fora do backend

- Telas, layout e impressão de etiquetas: frontend.
- Hospedagem de arquivos em serviço externo: os anexos ficam no disco da API.
