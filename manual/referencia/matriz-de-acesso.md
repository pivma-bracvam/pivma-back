# Matriz de acesso

O build do site gera as tabelas abaixo de `src/pivma/core/access/access_matrix.yaml`, a
fonte única de quem acompanha, vê e edita cada atividade do processo. A API
consulta a matriz a cada requisição, então uma mudança vale para todos os
processos, inclusive os em andamento, no deploy seguinte. Para mudar uma
regra, edite o arquivo numa PR e suba `version`.

## Níveis

| Nível | Libera | Onde aparece |
|---|---|---|
| Acompanha | Ver que a atividade existe, a situação dela e as execuções em andamento | [Andamento do processo](../guias/acompanhar-andamento.md) e a contagem da lista de processos |
| Vê | Abrir o conteúdo da atividade | `GET /tasks`, a linha do tempo e as rotas de leitura da atividade |
| Edita | Agir na atividade e receber o alert de abertura | `can_act` de `GET /tasks` e as rotas de ação da atividade |

Quem edita também vê, e quem vê também acompanha. Cargo fora de uma lista não
tem a concessão, e atividade sem linha na matriz não aparece para ninguém,
nem para Admin e BraCVAM. Sem o nível ver, a rota da atividade responde
`404`; com ver e sem editar, `403`. O conflito de interesse vigente bloqueia
a edição acima da matriz, e as rotas de amostras recusam o Administrador com
`403` mesmo com o nível ver. Essas rotas mostram nome químico, CAS e SDS a
quem edita `sample_definition` e `sample_receipt_resolution`, então a
aplicação não sobe se a matriz der edição nelas a um cargo além de `bracvam`
e `sample_selection_group`.

A coluna "Todos os laboratórios" vale para as atividades executadas por
laboratório: `sample_receipt`, `results_upload` e `sample_disposal`. Os
cargos listados alcançam a execução de qualquer laboratório naquele nível. Os demais cargos com a concessão alcançam só a execução do
laboratório em que você tem designação efetiva de
`participating_laboratory`.

Quem gerencia participantes também sai da matriz: quem edita alguma
atividade de atribuição de cargo vê todos os participantes, e quem edita a
atribuição de um cargo designa, convida e revoga esse cargo. Veja
[Perfis, permissões e cargos](perfis-permissoes-cargos.md#quem-designa-cada-cargo).

## Concessões por atividade

Nas tabelas, "todos" quer dizer os catorze cargos: `admin`, `bracvam` e os
doze cargos de processo.

<!-- MATRIZ -->

A tabela "Quem identifica quem" vale para o andamento e para o autor dos
eventos da linha do tempo. Você sempre identifica quem ocupa o seu próprio
cargo. Ocupante de cargo isolado por laboratório só aparece para quem
identifica todos ou é do mesmo laboratório. Ocupante de cargo de revisão
cega só aparece para quem identifica todos e para ele mesmo.

## Validação

A API não sobe quando o arquivo foge do formato: cargo fora do vocabulário,
atividade sem nenhum cargo que edita, cargo em "todos os laboratórios" sem a
concessão do nível, cargo sem linha de identidade ou chave desconhecida. A
carga dos templates recusa atividade sem linha na matriz e atividade que
declara `access`. A inicialização recusa versão de template salva no banco
com atividade fora da matriz, salvo versão excluída.
