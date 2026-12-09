# Amostras cegas

Num ensaio interlaboratorial, o laboratório não pode saber qual substância
está testando. O backend separa quem conhece a identidade das substâncias de
quem só manipula frascos codificados.

```mermaid
flowchart LR
    SSG[Grupo de Seleção<br/>de Amostras e BraCVAM] -->|conhece| ID[Nome químico, CAS, SDS,<br/>classificação de referência]
    SSG -->|gera| COD[Código cego<br/>por laboratório]
    COD --> FR[Frasco com etiqueta e QR]
    LAB[Laboratório] -->|recebe e registra<br/>só os próprios| FR
    LAB -.->|frasco com problema| SSG
```

## Quem sabe o quê

| Quem | Nome, CAS, SDS, classificação de referência, todos os códigos | Visão cega do frasco |
|---|---|---|
| `sample_selection_group` do processo, BraCVAM | Sim | Todos os frascos |
| Laboratório participante | Não (`404`) | Só os do próprio laboratório; os demais respondem `404` |
| Grupo Gestor | Não (`404`) | Não (`404`) |
| Avaliador ad hoc | Não (`404`); na avaliação, só "Substância #n" | Não (`404`) |
| Admin | Não (`403` no conteúdo; vê a tarefa e seu status) | Não (`403`) |
| Qualquer um com conflito de interesse vigente | Não | Não |

Mesmo a leitura exige a concessão de **edição** da atividade
`sample_definition`, que o Grupo de Seleção de Amostras e o BraCVAM têm.
Isso impede que um cargo com permissão só de ver, como o Admin, acesse a
identidade das substâncias. Em processos criados com a versão anterior dos
templates, só o Grupo de Seleção tem a edição.

## O código

- 8 caracteres do alfabeto `23456789ABCDEFGHJKMNPQRSTUVWXYZ`, sem `0`, `O`,
  `1`, `I` e `L`, para não confundir na leitura.
- Aleatório e único no processo.
- Um por substância e por laboratório participante. O mesmo frasco tem
  códigos diferentes em laboratórios diferentes.
- Não carrega informação sobre a substância nem sobre o laboratório.
- O laboratório líder não recebe código por ser líder.

## O QR do frasco

O QR contém só `{SAMPLE_QR_BASE_URL}/amostras/{process_id}/frascos/{code}`,
uma página do frontend que chama `GET /processes/{id}/samples/vials/{code}`.
Essa rota devolve só o necessário para manusear e conservar o frasco:
código, lote, instruções de manuseio, pictogramas GHS, regime e faixa de
temperatura, quantidade e unidade, tipo de recipiente e validade. Nunca o
nome químico, o CAS, a SDS ou a classificação de referência.

O laboratório usa a faixa para conferir a temperatura de chegada. A tela
pode avisar o analista antes do envio que a temperatura medida está fora
dela; o backend refaz a conta no registro.

## A classificação de referência

`reference_classification` é o gabarito do estudo: o desfecho conhecido da
substância no ensaio (ex.: *Severamente irritante / Categoria 1*). É
obrigatória no cadastro, e só o Grupo de Seleção e o BraCVAM a leem. A estatística da
Etapa 4 vai compará-la com os resultados dos laboratórios; a leitura por
outros cargos entra com ela.

## O reenvio troca o código

Quando o Grupo de Seleção reenvia um frasco com problema, o sistema debita
um frasco da reserva da substância e gera um código novo para a mesma
substância e o mesmo laboratório. Com o código antigo, o analista poderia
associar o frasco reenviado ao que chegou avariado. O vínculo "código novo
substitui o anterior" fica gravado e só o Grupo de Seleção o vê. O registro
do frasco anterior continua guardado.

## Auditoria sem vazamento

Os eventos `SAMPLE_*` da linha do tempo guardam só identificadores e
contagens, nunca o código em texto nem a justificativa de uma decisão. A linha do tempo é visível a outros participantes, então ela não
pode carregar a identidade das substâncias.

## Rótulos da avaliação ad hoc

O Comitê ad hoc não vê o código cego. Na avaliação, cada laboratório vira
"Laboratório Cego #n" e cada substância, "Substância #n". O primeiro acesso
do comitê sorteia os números e grava `ADHOC_LABELS_DRAWN` só com as
contagens, sem o mapa entre rótulo e laboratório. O frasco reenviado
continua com o rótulo da substância, e a reabertura dos resultados mantém
os rótulos. Veja [Avaliar como Comitê ad hoc](../guias/avaliar-como-comite-ad-hoc.md).

## O congelamento

Ao concluir `sample_definition`, a lista de laboratórios com código fica
congelada. Ela define quem ganha execução nas atividades por laboratório.
Antes da Etapa 3, o BraCVAM confere essa lista na homologação da estrutura:
um laboratório participante sem código, ou código de laboratório que saiu,
impede a aprovação. Reprovar as amostras reabre a atividade, e a nova
conclusão gera e descarta os códigos que faltam.
Veja [Isolamento por laboratório](isolamento-por-laboratorio.md#laboratorios-congelados).

Como fazer: [Definir amostras cegas](../guias/definir-amostras-cegas.md) e
[Receber amostras](../guias/receber-amostras.md).
