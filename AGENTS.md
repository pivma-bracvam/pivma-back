# Guia para agentes — pi*VMA

## Contexto do repositório

Este repositório contém o backend da pi*VMA. A aplicação usa Python 3.14,
FastAPI, SQLAlchemy assíncrono, Alembic, PostgreSQL com pgvector, Poetry e
Pytest. O código de aplicação fica em `src/pivma/`, as migrações em
`migrations/`, os testes em `tests/` e os artefatos de feature em `specs/`.

Antes de alterar comportamento, leia o código, os testes e a documentação que
tratam da área afetada. Preserve contratos existentes, controles de autorização,
auditoria, isolamento de dados e cegamento quando aplicáveis.

## Fontes de requisitos

Use as fontes nesta ordem:

1. Instruções explícitas do usuário para a tarefa e decisões formais da equipe.
   Antes de especificar, leia a issue da tarefa e a seção Clarifications das
   specs da mesma área.
2. [`.specify/memory/plano-de-trabalho-fase-ii.md`](.specify/memory/plano-de-trabalho-fase-ii.md),
   a conversão em Markdown da documentação oficial de requisitos da Fase II. É
   a principal referência de negócio e registra os requisitos RF001 a RF062.
3. A especificação, o plano e as tarefas aprovados da feature em `specs/`.
4. A constituição em [`.specify/memory/constitution.md`](.specify/memory/constitution.md).
5. O código, as migrações e os testes atuais, que definem o comportamento já
   entregue e os contratos de regressão.

Parte dos requisitos do Plano de Trabalho pode estar desatualizada ou não se
aplicar mais ao produto. Quando uma implementação depender de requisito com
validade, interpretação ou prioridade incerta, registre o conflito e peça o
feedback do usuário antes de implementar. Não preencha essa lacuna com uma
suposição.

### Onde registrar decisões e pendências

- Decisão sobre uma feature: seção Clarifications da `spec.md`, com a data e
  quem decidiu.
- Decisão tomada fora do Spec Kit (mudança pontual, sem spec): descrição da PR
  que a aplica.
- Pendência, divergência ou dúvida ainda sem decisão: issue no GitHub.

Não crie arquivos Markdown de decisões ou pendências fora de `specs/`. Um
arquivo assim fica defasado sem que ninguém perceba.

## Fluxo de trabalho

O Spec Kit está instalado neste repositório. Para features e mudanças de
comportamento relevantes, siga o fluxo local: `speckit-specify` →
`speckit-plan` → `speckit-tasks` → `speckit-implement`. Mantenha a
rastreabilidade entre a fonte de requisito, `spec.md`, `plan.md`, `tasks.md`,
código e testes. Para uma alteração pequena e mecânica, não crie uma spec sem
valor prático.

Defina critérios de aceitação verificáveis antes de implementar. Faça mudanças
cirúrgicas, sem abstrações preventivas, refatorações não relacionadas ou
mudanças fora do escopo. Execute os testes e verificações proporcionais à
alteração e informe somente resultados que foram realmente executados.

### PRs empilhadas

Quando uma PR depende de outra ainda aberta, empilhe as duas como stack nativo
do GitHub, com a extensão oficial `gh stack` (`gh extension install
github/gh-stack`). Apontar a base da PR para a branch da anterior não basta: o
GitHub só mostra a pilha e muda a base sozinho depois do merge se ela estiver
registrada como stack.

- Branches novas: `gh stack init --base develop`, `gh stack add` e
  `gh stack submit`.
- PRs que já existem: `gh stack link --base develop <pr-de-baixo>
  <pr-de-cima>`.
- Passe sempre `--base develop`. Sem a opção, o `gh stack` usa a branch padrão
  (`main`) e troca a base da PR de baixo. Com a pilha criada, o GitHub recusa a
  troca de volta: desfaça com `gh stack unstack <número>`, corrija com
  `gh pr edit <pr> --base develop` e ligue de novo.
- Confira as bases com `gh pr view <pr> --json baseRefName`.

## Estrutura do código

A Spec 059 migra `src/pivma/` para a estrutura abaixo, por etapas. Até ela
terminar, siga a estrutura-alvo no código que a spec já migrou e a estrutura
atual no restante. O `tasks.md` da Spec 059 mostra o que já foi migrado.

```
src/pivma/
  app.py                 # create_app, lifespan, routers
  api/                   # HTTP
    deps.py              #   sessão, usuário, settings, paginação
    errors.py            #   único tradutor: exceção de domínio → resposta
    routers/<grupo>/
  core/                  # regra de negócio, sem HTTP
    errors.py  audit.py  listing.py  references.py
    workflow/            #   o motor: estados, transições, dependências, handlers
    access/              #   matriz de acesso, autorização, visibilidade, JWT
    services/<grupo>/
    schemas/             #   common.py + um arquivo por grupo
    bootstrap/           #   provisionamento e os YAMLs de templates
  infra/                 # banco e serviços externos
    settings.py  logging.py  storage.py  pubchem.py
    db/                  #   sessão, base, models/ (um arquivo por grupo)
    notifications/  ai/
```

Os grupos se repetem em `api/routers/`, `core/services/`, `core/schemas/` e
`infra/db/models/`: `accounts`, `catalog`, `notifications`, `processes`,
`submission`, `governance`, `samples`, `execution` e `conclusion`. Um assunto
fica no mesmo grupo nas quatro pastas. Para criar um grupo novo, registre a
decisão na spec que o cria.

Regras (constituição, "Arquitetura do código"):

- `api` importa `core`; `core` importa `infra`; `infra` não importa nenhuma das
  duas. O `import-linter` confere isso no CI.
- `core/workflow` não importa `core/services`. Cada serviço registra o handler
  do seu `activity_type` em `core/services/__init__.py`.
- Só `core/workflow` muda status de fase, atividade, execução e tarefa.
- Só o router ou o worker faz commit.
- O serviço levanta exceção de domínio (`core/errors.py`); o router não a
  captura.
- Nenhum módulo importa nome privado (`_nome`) de outro.

## Testes

- Use `$testing-methodology` como regra obrigatória ao planejar,
  especificar, gerar, implementar, revisar ou refatorar testes. Leia o
  `SKILL.md` e consulte suas referências aplicáveis. Comece pela jornada:
  descreva o comportamento esperado do usuário e monte o teste sobre esse
  caminho. Ao definir os testes focados, use a matriz de risco e os critérios
  de parada da metodologia.
- Em features e mudanças de comportamento, inclua no `tasks.md` tarefas de
  teste para os critérios de aceitação e riscos aplicáveis, salvo quando o
  usuário dispensar testes explicitamente. Cada história de usuário tem ao
  menos uma tarefa de jornada. No fluxo Spec Kit, aplique
  `$testing-methodology` durante `$speckit-tasks`; a geração de testes não
  depende de um pedido separado de TDD.
- Granularize cada tarefa de teste por um comportamento observável ou critério
  da matriz de risco. Separe sucesso, cada erro/status, limite de autorização,
  isolamento de dados, auditoria, ordenação, paginação e concorrência quando
  forem aplicáveis. Não agrupe resultados distintos em uma única tarefa.
- Organize as tarefas de teste pela história de usuário correspondente e
  coloque-as antes das tarefas de implementação daquela história. Cada tarefa
  deve indicar um resultado verificável e o caminho do arquivo de teste.

## Skills obrigatórias

As skills do projeto ficam versionadas em `.agents/skills/`, com links em
`.claude/skills/` para o Claude Code. No Claude Code, carregue cada uma com a
ferramenta `Skill` antes da tarefa; citar o nome não basta.

- Use `$karpathy-guidelines` ao gerar, implementar, modificar, revisar ou
  refatorar código. Durante `$speckit-implement`, aplique a skill a cada
  tarefa de código: explicite suposições e critérios verificáveis, escolha a
  solução mais simples que atende ao pedido e mantenha as mudanças cirúrgicas
  e dentro do escopo. Se uma ambiguidade puder alterar o resultado, peça
  esclarecimento antes de implementar.
- Use `$stop-slop` somente ao redigir, editar ou revisar texto em prosa, como
  `README.md`, `manual/` e `specs/`. Não a aplique ao código.
- Use `$testing-methodology` nas tarefas de teste (ver "Testes").

`karpathy-guidelines` e `stop-slop` são cópias de projetos MIT; a origem e o
commit estão em `SOURCE.md` dentro de cada pasta.

## Documentação do repositório

A documentação do estado atual fica em [`manual/`](manual/index.md), um site
MkDocs organizado em tutorial, guias, referência e explicação. Após cada
implementação, atualize as páginas afetadas: contratos de API, erros, estados,
eventos, permissões, variáveis de ambiente e o escopo em
`manual/explicacao/escopo.md`. Descreva o comportamento atual, sem histórico
de mudanças; o histórico fica em `specs/`. Confirme com `poe docs-build`, que
falha em link ou âncora quebrados.

O [`README.md`](README.md) cobre só instalação, execução, tarefas,
dependências, Docker, testes e contribuição, e aponta para o manual. Não
duplique no README o que está no manual.

`.specify/memory/` guarda a constituição e o Plano de Trabalho. Os dois não
descrevem o estado do código.

[`brand/`](brand/README.md) é o pacote de marca da pi\*VMA (cores, fontes,
logotipos, [`DESIGN.md`](brand/DESIGN.md)). O manual usa cópias em
`manual/assets/brand/` e aplica os tokens em `manual/stylesheets/pivma.css`.
Ao mudar a marca, atualize `brand/` e as cópias juntos.
