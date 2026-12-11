# Observações e pendências

Este documento reúne divergências entre fontes, ambiguidades e perguntas para a equipe, como pedem a constituição do Spec Kit e o [índice da documentação](README.md). Nenhum item altera as fontes oficiais.

## Recuperação de senha (issue #45, Spec 039)

### DIVERGÊNCIA REGISTRADA

- **Fonte**: a issue #45 admite "imprimir o token em logs em ambiente local/desenvolvimento".
- **Conflito**: a Spec 036 proíbe o link bruto em logs. O backend de e-mail falso e o Mailpit do compose, ambos da Spec 036, já entregam o link em testes e em desenvolvimento.
- **Decisão**: o token nunca vai para log, em nenhum ambiente. Em desenvolvimento, o link é lido no Mailpit (`http://localhost:8025`).
- **Validação**: confirmada pelo usuário em 2026-10-02. Registrada em `specs/039-password-reset/spec.md` (Clarifications, FR-004 e Assumptions) e citada na descrição da PR.

## Template de coleta de dados (issue #26)

### DIVERGÊNCIA REGISTRADA

- **Fonte**: a issue #26 pede o construtor de colunas, os parâmetros de experimentos e réplicas e o arquivo-modelo em CSV e Excel. O [guia do protótipo](guia-prototipo.md) (seção 4) descreve um template mais amplo: oito tipos de coluna, colunas derivadas, colunas reservadas, flag de ensaios fracassados e configuração dentro do processo pelo Estatístico. O Plano de Trabalho não tem RF específico; o mais próximo é o RF036.
- **Conflito**: a issue e o protótipo divergem em tipos, colunas e momento de configuração. Nenhum documento define quando a "Etapa 3 começa" nem como o template chega ao processo.
- **Decisão**: o protótipo está descontinuado e não vale como fonte. Valem as decisões abaixo, que complementam a issue #26 e têm precedência sobre o guia do protótipo.
- **Validação**: confirmada pelo usuário em 2026-10-09.

### DECISÕES VIGENTES

Regra geral: implementar com a menor complexidade que cumpra os critérios de aceite da issue. Não adicionar recurso fora desta lista.

1. **Modelo de dados**: tabelas novas e próprias, sem reaproveitar `FormTemplate` nem `FormField`. Duas tabelas: `collection_templates` (nome, descrição, `min_experiments`, `min_replicates`) e `collection_template_columns` (rótulo, chave técnica, tipo, obrigatoriedade, opções, posição). Ambas usam o `AuditMixin`.
2. **Tipos de coluna**: exatamente `text`, `integer`, `decimal`, `date` e `select`. `select` exige opções não vazias; os outros tipos rejeitam opções.
3. **Colunas reservadas**: toda saída (CSV e Excel) começa com três colunas fixas: `codigo_amostra`, `experimento` e `replica`. São constantes no código e não ficam no banco. Essas chaves são reservadas e a criação de coluna com elas é rejeitada, como acontece com chave duplicada. Laboratório, operador e datas não entram, porque o laboratório vem da autenticação.
4. **Fora de escopo**: colunas derivadas (cálculo entre colunas) e a flag "permitir ensaios fracassados" com o `Status de Execução`. Nenhuma fonte define a fórmula nem a semântica, e a #30 é quem as consumiria. Não implementar nesta issue.
5. **Etapa 3**: é a fase `phase_3_validation_execution` dos templates de processo (Spec 040). Ela começa quando a atividade `sample_definition` do processo fica `COMPLETED`. A issue #27 mudou o início da Etapa 3 e a trava do template; ver a seção "Homologação da estrutura".
6. **Catálogo global**: o template de coleta não pertence a um processo. Ele é criado antes e escolhido na criação do processo.
    - `POST /processes` ganha o campo opcional `collection_template_id`. É opcional para não quebrar processos e testes existentes.
    - `process_instances` ganha uma coluna anulável com o vínculo. Não existe rota para trocar o template depois.
    - **Travamento estrutural**: o template fica travado se algum processo vinculado a ele tem `sample_definition` concluída. Substituído pela issue #27: o template trava quando a Etapa 3 de algum processo vinculado começa. O estado se calcula por consulta, sem flag armazenada. Um template travado continua selecionável por processos novos.
    - **Gestão do catálogo**: permissão nova, nos moldes de `form_templates.manage`, concedida a Admin e BraCVAM.
7. **Protótipo**: descontinuado. Não usar o guia como evidência.
8. **Biblioteca Excel**: `openpyxl`. Ela lê e escreve `.xlsx`, e a #30 precisa dos dois. Na leitura da #30, usar `read_only=True`.
9. **Réplicas**: `min_experiments` e `min_replicates` são mínimos, inteiros maiores ou iguais a 1.
10. **Registro de decisões**: este arquivo guarda as decisões e divergências de issues futuras, no formato das seções acima.

Decisões menores, também vigentes:

- **Posição da coluna**: inteiro maior ou igual a 1, único dentro do template. Sem posição informada, a coluna vai para o fim. Reordenar fica fora de escopo.
- **Chave técnica**: deve casar com `^[a-z][a-z0-9_]{0,63}$` e ser única dentro do template.
- **CSV gerado**: UTF-8 com BOM e separador `;`. O arquivo-modelo traz só o cabeçalho, em CSV e em Excel, sem validação de lista no Excel.
- **Vínculo na criação do processo**: só quem tem a permissão de gestão do catálogo informa `collection_template_id` em `POST /processes`. Os demais recebem 403 ao enviar o campo; sem o campo, a criação segue aberta (usuário, 2026-10-09).
- **Leitura do catálogo**: listar, consultar e baixar o arquivo-modelo exigem a mesma permissão. O acesso do laboratório ao arquivo-modelo do seu processo fica para a #30 (usuário, 2026-10-09).
- **Cabeçalho do arquivo-modelo**: as colunas vêm identificadas pela chave técnica. O rótulo aparece só na consulta do template (usuário, 2026-10-09).
- **Origem confiável em processos**: as seis rotas de escrita de `routers/processes.py` (criar, substituir, alterar, excluir e arquivar processo, e alterar a definição de formulário do template de processo) e as duas de formulário de atividade em `routers/forms.py` (salvar rascunho e enviar) passam a exigir `Origin` confiável quando a sessão vem do cookie, como manda a constituição (III). A revisão desta entrega apontou a falta em `POST /processes` (usuário, 2026-10-09).

### GLOSSÁRIO

O termo "template" tem três sentidos no repositório. Use sempre a forma qualificada em código, rotas, testes e textos:

- **Template de processo** (`ProcessTemplate`): fases e atividades de um processo.
- **Formulário** (`FormTemplate`): campos preenchidos numa atividade.
- **Template de coleta** (`CollectionTemplate`): estrutura da planilha de resultados brutos. O arquivo que o laboratório baixa é o **arquivo-modelo**.

Nomes no código: tabelas `collection_templates` e `collection_template_columns`; rota `/collection-templates`.

### PENDÊNCIAS

- Colunas derivadas e semântica de "ensaios fracassados" (decisão 4): decidir quando a #30 ou outra issue as exigir.
- Vínculo do processo criado sem template de coleta: resolvido na seção "Fechamento da bancada (issues #30 e #31, Spec 055)", item 2.

## Homologação da estrutura (issue #27)

### DIVERGÊNCIA REGISTRADA

- **Fonte**: a issue #27 lista três insumos para auditar: papéis, amostras e plano estatístico. A atualização de 2026-10-04 retirou a Análise Estatística (#25) do escopo e pediu que se definisse se a homologação exige plano estatístico.
- **Conflito**: a homologação pode reabrir a definição das amostras, e a decisão 5 da #26 trava o template de coleta pela conclusão dessas amostras. Com a reabertura, o template destravaria no meio do estudo.
- **Decisão**: as decisões abaixo complementam a issue #27 e substituem a decisão 5 da #26 no início da Etapa 3 e na trava do template.
- **Validação**: confirmada pelo usuário em 2026-10-14. A revisão do PR #76, em 2026-10-16, mudou as decisões 1, 2 e 5. Registrada em `specs/042-structure-approval/spec.md` (Clarifications).

### DECISÕES VIGENTES

1. **Plano estatístico**: a homologação o exige. A Etapa 2 ganha a atividade `statistical_plan`, do Estatístico, que abre quando a atribuição do estatístico conclui. O Estatístico envia um formulário com o plano em anexo (obrigatório) e um resumo (opcional). O plano é um ponto da homologação e pode ser reprovado como os outros; a nova execução traz um formulário novo e guarda o anterior. O plano não tem avaliação por IA nesta entrega. O envio de formulário só gera o Dossiê de Submissão, a pré-avaliação por IA e a triagem na submissão da proposta.
2. **Pendências obrigatórias**: as dez atividades da Etapa 2 bloqueiam a aprovação, inclusive Colaboradores, Comitê ad hoc e o plano estatístico.
3. **Início da Etapa 3**: nos processos criados depois desta feature, a Etapa 3 começa na aprovação da homologação. Os processos antigos mantêm o início na conclusão das amostras.
4. **Trava do template de coleta**: o template trava quando a Etapa 3 de algum processo vinculado começa. Para os processos antigos o momento não muda.
5. **Reexecução de atribuição de cargo**: a atividade reaberta não conclui sozinha. Quem gere o cargo declara que terminou a correção por `POST /processes/{id}/participants/roles/{role_key}/complete`, aceito quando o cargo tem ao menos uma designação ativa e nenhum convite pendente, e recusado para quem tem conflito de interesse vigente. Assim a ordem entre designar a pessoa nova e revogar a antiga não importa. Na primeira execução, a atividade continua concluindo na designação ou na revogação.
6. **Convite adicional após a conclusão**: criar um convite depois que a atribuição de cargo concluiu não reabre a atividade nem bloqueia, por si só, a homologação. O BraCVAM aprova com base nas designações ativas e na consistência das amostras no momento da decisão. Em atribuições abertas ou reabertas, os convites pendentes continuam impedindo a conclusão. Decisão confirmada pelo usuário em 2026-10-14.

### PENDÊNCIAS

- Avaliação por IA do plano estatístico: fora desta entrega. Se entrar, não pode travar o envio nem mexer na triagem.

## Terminologia dos tipos e código da submissão (documento do BraCVAM, Spec 043)

### DIVERGÊNCIA REGISTRADA

- **Fonte**: o documento "Sugestões de ajustes no sistema PiVMA", que o BraCVAM enviou em outubro de 2026, seção 1 (tipos de submissão) e seção 2.1, item 3 (código da submissão). Não há issue no GitHub.
- **Conflito**: os nomes atuais dos tipos vêm da Spec 015 e misturam termos em inglês. O BraCVAM pede a terminologia do OECD GD 34, outra ordem e a remoção da Prova de Conceito. `GET /processes/templates` ordena por nome, e a ordem alfabética dos nomes novos não coincide com a pedida. O Plano de Trabalho (seção 3.2, "crCode") só exige um código único, e o código atual termina em 16 caracteres aleatórios que ninguém consegue citar.
- **Decisão**: as decisões abaixo. Os demais pedidos do documento (título único, explicação do envio para análise e Formulário Preliminar em toda submissão) seguem em discussão na equipe.
- **Validação**: confirmada pelo usuário em 2026-10-24.

### DECISÕES VIGENTES

1. **Nomes e descrições**: os tipos passam a ser, nesta ordem:

    | Ordem | Chave | Nome | Descrição |
    |---|---|---|---|
    | 1 | `pre_validated_method` | Método Novo | Método em desenvolvimento ou já desenvolvido, cujo processo de validação ainda não foi executado. |
    | 2 | `validated_method_dossier` | Método Novo – Dossiê Completo | Método novo já desenvolvido, com protocolo estabelecido e processo de validação concluído, cujo dossiê está disponível para avaliação por pares. |
    | 3 | `scope_extension` | Extensão do Domínio de Aplicação | Proposta de ampliação do domínio de aplicação de um método já validado, incluindo uma nova finalidade de uso ou aplicação regulatória. |
    | 4 | `me_too_validation` | Método Similar | Método de ensaio estrutural e funcionalmente semelhante a um método de referência já validado e aceito, podendo ser candidato a um processo de validação baseado em padrões de desempenho (performance standards). |

    A expressão "Fitness for Purpose Validation" sai da descrição da Extensão.
2. **Chaves técnicas**: as chaves dos tipos e dos formulários continuam as mesmas. O frontend e os testes dependem delas. Esconder as chaves da tela cabe ao frontend.
3. **Ordem**: `GET /processes/templates` devolve os tipos na ordem da tabela. O template de processo passa a declarar a própria ordem de exibição, e a lista deixa de ordenar pelo nome. A ordem é obrigatória no YAML: o bootstrap recusa o arquivo sem ela (usuário, 2026-10-24).
4. **Prova de Conceito**: sai por completo. Removemos o YAML, o formulário `submission_proof_of_concept_v1`, os testes que cobrem só esse tipo e as menções no manual e no `templates_data/README.md`. A Spec 015 fica como está, por ser histórico. O mapeamento do Formulário Preliminar continua em `specs/015-first-deploy-baseline/data-model.md` e no histórico do git, caso a equipe aceite o pedido de levá-lo a toda submissão.
5. **Código da submissão**: o formato passa a `VAL-<ano>-<sequencial>`, como `VAL-2026-0001`. A sequência recomeça em 1 a cada ano e usa no mínimo quatro dígitos, com zeros à esquerda; acima de 9999, o número só cresce (`VAL-2026-10000`). O ano é o da criação no horário de Brasília (`America/Sao_Paulo`), onde a plataforma terá a maior parte dos usuários. Duas criações simultâneas nunca recebem o mesmo número, e uma criação que falha não consome número.
6. **Dados existentes**: o banco do preview só tem dados de teste, e a produção vai começar vazia. Não migramos os códigos antigos nem tratamos processos abertos da Prova de Conceito.

### PENDÊNCIAS

- Título único e explicação do botão "Enviar para análise": aguardam decisão da equipe. O pedido do Formulário Preliminar em toda submissão foi resolvido na seção "Conteúdo dos formulários de submissão".
- O frontend ainda mostra as chaves técnicas (`PRE_VALIDATED_METHOD`) nos cartões dos tipos.

## Bootstrap e o editor de formulários (revisão da Spec 043)

### DIVERGÊNCIA REGISTRADA

- **Fonte**: a Spec 012 (Q4) diz que a definição salva pelo editor passa a valer para os novos processos. O `entrypoint.sh` roda `python -m pivma.bootstrap_system` a cada início do contêiner da API, e esse comando sincroniza os formulários a partir dos YAMLs de `src/pivma/templates_data/`.
- **Conflito**: a cada deploy ou reinício da API, o bootstrap desfaz o que o BraCVAM salvou no editor. Uma reprodução em 2026-10-24, editando dois formulários de `pre_validated_method` e rodando o bootstrap de novo, mostrou que:
  - o nome do formulário volta ao do YAML e a versão volta de 2 para 1;
  - o rótulo, a obrigatoriedade e a configuração de IA dos campos do YAML voltam aos valores do YAML;
  - um campo que o editor removeu volta a aparecer;
  - um campo que o editor criou continua na tabela de campos, mas some da definição da versão do template, e as duas fontes passam a divergir.
- **Opções**:
  1. O bootstrap só cria o que falta e nunca altera formulário existente. Uma mudança de YAML num formulário que já existe, como os nomes novos da Spec 043, deixa de chegar ao banco e passa a precisar de migração.
  2. O bootstrap preserva o formulário que o editor alterou. O editor já soma 1 à versão do formulário a cada gravação: quando a versão no banco é maior que a do YAML, o bootstrap deixa o formulário e a entrada dele na definição da versão como estão. Para impor uma mudança de YAML a um formulário editado, a equipe sobe a `version` no YAML. Os demais formulários seguem o YAML como hoje.
  3. Os YAMLs são a única fonte, e o editor fica restrito a ambientes de teste. Contraria as Specs 012 e 013.
- **Decisão**: opção 2. O bootstrap compara a versão de cada formulário no banco com a do YAML:
  - versão do banco maior: o bootstrap não toca no formulário, nos campos dele nem na entrada dele na definição da versão do template;
  - versão igual ou menor: o YAML prevalece. O bootstrap aplica o YAML, desativa os campos que não estão nele e retira esses campos das avaliações de IA associadas, como o editor faz ao remover um campo.

  Para impor uma mudança de YAML a um formulário editado, a equipe sobe a `version` do formulário no YAML acima da versão do banco. A edição do BraCVAM nesse formulário se perde.
- **Validação**: confirmada pelo usuário em 2026-10-24.

## Processos de tipo aposentado (Spec 044)

### DIVERGÊNCIA REGISTRADA

- **Fonte**: o `GET /processes` do preview respondeu 500 em 2026-10-31. O banco tem 3 processos `OPEN` de `proof_of_concept`, tipo que o bootstrap aposentou em 2026-10-26.
- **Conflito**: a decisão 6 da Spec 043 dispensou o tratamento desses processos. A equipe não previu que um deles derrubaria a lista inteira de quem o enxerga.
- **Decisão**: a lista e o detalhe mostram o tipo aposentado dos processos existentes, sem mudar o formato da resposta. O tipo continua fora de `GET /processes/templates` e não aceita processos novos.
- **Validação**: confirmada pelo usuário em 2026-10-31.

### PENDÊNCIAS

- Destino dos 3 processos do preview: a equipe decide se os cancela. O formulário `submission_proof_of_concept_v1` também saiu, e ninguém testou se esses processos ainda avançam.

## Conteúdo dos formulários de submissão (formulário do BraCVAM para as opções 1, 2 e 3)

### DIVERGÊNCIA REGISTRADA

- **Fonte**: a equipe repassou em 2026-10-24 a [pasta do BraCVAM no Google Drive](https://drive.google.com/drive/folders/1i3RI2f-P7SvJh9abQIqbAq4BFHYzo4ki), com dois arquivos:
  - "etapas sistema NPAI gerenciamento validação.pptx" lista cinco opções de submissão: (1) método novo com validação por executar; (2) método já validado com nova aplicação; (3) método já validado com novo sistema teste; (4) método novo com validação concluída e dossiê pronto; (5) ideia de método ainda a desenvolver.
  - "Formulario_BraCVAM SISTEMA - Novos métodos, métodos já validados ou novos desfechos - opções 1,2 e 3.docx" traz o formulário de submissão dessas três opções, com 48 perguntas em 13 seções: proponente, método, necessidade e impacto, fundamentação científica, sistema teste, protocolo, controle de qualidade, desempenho, capacidade preditiva, limitações, propriedade intelectual, interesse regulatório e anexos.
- **Conflito**: os formulários de submissão em `src/pivma/templates_data/` são provisórios. A Spec 015 os definiu "só para haver algo na tela":
  - Método Novo, Extensão do Domínio de Aplicação e Método Similar têm um campo, "Título do método" (SC-007 da Spec 015);
  - o Dossiê Completo tem o título e um campo de terminologia com avaliação de IA, feito para demonstrar a IA;
  - o único formulário que reproduzia um formulário real do BraCVAM era o Formulário Preliminar da Prova de Conceito, com 81 campos, que a Spec 043 removeu junto com o tipo.

  As cinco opções da apresentação não coincidem com os quatro tipos do sistema. A opção 5 corresponde à Prova de Conceito, removida. A opção 3 não tem tipo equivalente, e o Método Similar não aparece na apresentação. A numeração da apresentação também difere da ordem de exibição: o Dossiê Completo é a opção 4 lá e o 2º tipo na tela.
- **Fontes adicionais (2026-11-06)**: Gleidson indicou esse formulário de 48 perguntas como o correto. A [pasta do projeto](https://drive.google.com/drive/folders/1hhf4X1acU_cCv61Rd7yyZwbLiJKoiRMU) traz também o Formulário Preliminar `BraCVAM.F0001-v1` e o OECD GD 34. Na reunião de 18/09/2026, Filipe descreveu o Método Similar como "método já validado, sendo proposto um novo sistema teste", o que liga esse tipo à opção 3.
- **Decisão**: o formulário de 48 perguntas substitui os formulários provisórios, sem spec própria e sem validar antes com o BraCVAM, que dará feedback sobre a entrega:
  1. **Tipos**: Método Novo (opção 1), Extensão do Domínio de Aplicação (opção 2) e Método Similar (opção 3) usam os mesmos 56 campos: as 48 perguntas e 8 anexos da seção 13.
  2. **Dossiê Completo**: o BraCVAM não enviou o formulário da opção 4. O tipo usa os mesmos 56 campos e uma seção 14 com 8 anexos, baseada na seção VII do OECD GD 34. Esta é uma proposta da equipe.
  3. **Formulário Preliminar**: o formulário de 48 perguntas atende ao pedido de levar um formulário a toda submissão. O Formulário Preliminar não entra no sistema.
  4. **Obrigatórios**: 12 campos, as perguntas 1 a 7, 10 a 13 e 47. Os demais e todos os anexos são opcionais, porque a apresentação trata os documentos como "caso tenha" e um método pode ainda não ter esses dados.
  5. **Forma dos campos**: a pergunta 10 usa a chave `method_title`, a 11 vira seleção com as três opções do próprio texto, e a 8 fica em um campo. Perguntas fechadas sem opções definidas ficam em texto livre. A seção 1 pede os dados de novo, sem trazê-los do cadastro. Cada anexo aceita um arquivo.
  6. **Campos em YAML**: a equipe mantém os formulários nos YAMLs. Eles sobem para a versão 2, e os templates de processo sobem de versão. Edições anteriores feitas no editor do preview são substituídas.
  7. **IA**: nenhum campo dispara IA por padrão, porque a pré-avaliação só roda com uma avaliação atribuída. O campo de demonstração `terminology_notes` sai do Dossiê Completo, e `method_description` do Dossiê assume a marca `ai_evaluation_enabled`, que só permite atribuir uma avaliação. O BraCVAM habilita outros campos pelo editor.
- **Validação**: confirmada pelo usuário em 2026-11-06. Obrigatórios, opções e a seção 14 são provisórios até o feedback do BraCVAM.

### PENDÊNCIAS

1. **Formulário da opção 4**: quando o BraCVAM o enviar, ele substitui a proposta da seção 14. A decisão atual deixa os anexos do dossiê opcionais.
2. **Fluxo do Dossiê Completo**: a apresentação aplica as etapas C, D e E só às opções 1, 2 e 3. O template do Dossiê ainda repete as fases 2 e 3 dos outros tipos, e o proponente cairia em uma validação já concluída.
3. **Título duplicado**: o título do processo continua separado da pergunta 10. A pendência do título único segue aberta.
4. **Feedback do BraCVAM**: obrigatórios, opções das perguntas fechadas, separação da pergunta 8, reuso dos dados do cadastro e formato dos anexos.
5. **Avaliação de IA**: quais campos a IA avalia na triagem, e com quais critérios. A apresentação diz que os critérios ainda precisam ser definidos.

## Perfil do usuário (Spec 045)

### DIVERGÊNCIA REGISTRADA

- **Fonte**: a equipe decidiu em reunião criar o perfil do usuário, a partir de um pedido indireto do BraCVAM. O frontend apontou que `GET /users/{user_id}` não existe e que a API não expõe a data de criação da conta, as datas dos cargos globais nem os cargos locais por pessoa.
- **Conflito**: o Plano de Trabalho não descreve uma página de perfil. Os cargos locais de outra pessoa revelam em quais processos ela atua, e a constituição proíbe contornar o cegamento.
- **Decisão**: o perfil mostra os dados da conta sem `username` e os cargos globais vigentes, com datas. Os cargos locais ficam numa listagem própria, paginada por processo. A própria pessoa vê tudo o que é seu. `users.read` dá acesso ao perfil e a todos os cargos locais de outras contas, porque continua restrita a perfis administrativos; uma consulta mais restrita, se for necessária, terá permissão própria. `GET /auth/me` não muda.
- **Validação**: decisões da equipe repassadas pelo usuário em 2026-11-04. Registradas em `specs/045-user-profile/spec.md` (Clarifications).

### PENDÊNCIAS

- Visão do perfil de outras pessoas por membros comuns, sem e-mail e `username`: a equipe ainda vai decidir se cria a permissão.

## Listas de submissões do proponente

### DIVERGÊNCIA REGISTRADA

- **Fonte**: em 2026-11-06, a tela de Submissões do preview mostrou "Não foi possível carregar suas submissões". O frontend chama `/api/submissions/sent` e `/api/submissions/drafts`, e as duas respondem `404`. O backend nunca teve essas rotas, e a API publicada estava igual à `develop`.
- **Conflito**: `GET /processes` só filtrava por `status`. A lista não informava quem é o proponente nem se a submissão já foi enviada, e `GET /tasks` devolve tarefas e mistura rascunhos com submissões devolvidas.
- **Decisão**: `GET /processes` ganha os filtros `mine` e `submission_state` (`draft` ou `submitted`), sem spec própria, por ser uma mudança pontual. `mine=true` exige o cargo `proponent` ativo. `draft` significa que a submissão nunca foi enviada, e `submitted`, que foi enviada ao menos uma vez. A submissão devolvida continua em `submitted`, para o proponente responder ao retorno.
- **Validação**: confirmada pelo usuário em 2026-11-06.

### PENDÊNCIAS

- O proxy do frontend precisa passar a chamar `GET /processes` com esses filtros. A equipe do frontend ainda não confirmou quais URLs `sent` e `drafts` chamam.

## Retorno ao proponente (Spec 046)

### DIVERGÊNCIA REGISTRADA

- **Fonte**: a issue #73 pede pareceres por campo acessíveis depois da escolha `REVISE`, "atribuídos à respectiva rodada e autor", e pede avaliar a consulta histórica em `GET /processes/{id}/return-review`. O RF011 pede notificação dos retornos da IA e da validação, sem definir texto nem gatilhos.
- **Conflito**: a API não mostra ao proponente quem fez a triagem, e a issue fala em autor. O Plano de Trabalho só trata de cegamento na revisão ad hoc (RF050), sem orientar a triagem.
- **Decisão**:
  1. **Autor**: o proponente vê rodada, data, status e comentário, sem o autor, que fica guardado para auditoria. Segue a revisão por pares comum, em que o autor do trabalho não conhece o revisor.
  2. **Pareceres**: `GET .../form` ganha `previous_reviews`, com os pareceres da execução imediatamente anterior. `reviews` mantém o significado.
  3. **Consulta histórica**: `GET .../submission-versions/{run_number}` ganha `reviews`. `GET .../return-review` continua só para retorno pendente e mantém o `404`.
  4. **E-mail**: toda devolução avisa o proponente, pela triagem, pela IA negativa ou pela falha da IA. O e-mail traz código, título, origem e prazo, sem justificativa, pareceres ou nome de quem avaliou.
  5. **Cancelamento do retorno**: o reprocessamento da IA e a exclusão do processo cancelam o e-mail ainda pendente, inclusive o de um retorno já decidido. Nas decisões do proponente, inclusive a desistência, o envio segue.
- **Validação**: confirmada pelo usuário em 2026-11-06. Registrada em `specs/046-proponent-return/spec.md` (Clarifications).

### DECISÃO TÉCNICA

- **Reprocessamento da IA**: `POST /admin/pre-evaluations/{run_id}/retry` passa a aceitar só a execução mais recente, com status `failed` e retorno da IA aberto, e responde `409` nos demais casos. Um retorno aberto pela triagem depois de uma contestação não conta, porque o reprocessamento cancelaria uma decisão humana. Hoje `retry_run` não trava a execução e aceita `in_progress`, o que permite dois reprocessamentos e o reprocessamento depois da contestação. O manual já descreve a rota como reprocessar "uma pré-avaliação que falhou". Saiu do plano da Spec 046 e foi aprovada pelo usuário em 2026-11-06.
- **Autor na linha do tempo**: `GET /processes/{id}/timeline` expunha ao proponente o `user_id` do triador em `RETURN_REVIEW_OPENED`, ao contrário do que a spec dava como confirmado. O campo agora vem nulo para quem não tem `triage.review`, e o autor segue gravado. Saiu da revisão da implementação da Spec 046. `RETURN_REVIEW_CANCELLED` e `NOTIFICATION_CANCELLED` mantêm o administrador, que não avaliou a submissão.
- **Autoria do reprocessamento**: a rota descartava o administrador e passava `run.created_by`, sem nenhum evento para o cancelamento do retorno. O cancelamento passa a gravar `RETURN_REVIEW_CANCELLED` com o administrador como autor. A nova `EvaluationRun` mantém o `created_by` da anterior, para não mudar a autoria dos eventos da IA. Saiu do `/speckit-analyze` da Spec 046 e foi aprovada pelo usuário em 2026-11-06.

- **Pareceres em edição na versão devolvida**: `GET .../submission-versions/{run_number}` só mostra pareceres de execução da triagem concluída. Depois de uma contestação da IA, a versão já consta como devolvida, e sem o filtro mostraria o rascunho do triador. Decidido pelo usuário em 2026-11-06, por ser a opção de melhor prática com um filtro na leitura, sem campo nem estado novo.
- **Chave de notificação**: `NOTIFICATION_ENCRYPTION_KEY` malformada impede a inicialização. Com o e-mail pedido dentro da devolução, ela deixava a triagem com erro e a pré-avaliação presa em `in_progress`. Saiu do `/speckit-converge` da Spec 046, por SC-004.

### PENDÊNCIAS

- A varredura de execuções presas (`_sweep_stale_runs`) lê `in_progress` sem travar a execução. Ela roda só na inicialização e pega execuções com mais de 15 minutos, então disputa com `_execute` só se outra instância seguir rodando essa execução. Fica fora da Spec 046.
- `GET .../form` devolve `reviews` sem conferir se a triagem já decidiu. Decidida em 2026-11-27 e levada à Spec 049 (seção "Visibilidade da triagem e cegamento na linha do tempo").
- `_execute` lê o processo sem trava, e a exclusão do processo não trava a `EvaluationRun`. Se as duas operações se cruzarem no fim da pré-avaliação, o retorno pode abrir em um processo excluído e o aviso sair. A janela é curta e a corrida já existia; a correção mudaria a decisão R8 da Spec 030. Fica fora da Spec 046.

## Formulário de teste

### DECISÃO TÉCNICA

- **Pedido**: o desenvolvedor do front pediu um formulário menor para testar a Fase 1 (envio ao BraCVAM, triagem, devolução e reenvio) sem mexer nos formulários oficiais, que aguardam o feedback do BraCVAM. Os formulários oficiais já aceitam o envio com os 12 obrigatórios, e a equipe avisou isso a ele.
- **Decisão**: em 2026-11-17, o usuário aprovou um tipo temporário, `test_short_form` ("[TESTE] Formulário Curto"), em `src/pivma/templates_data/05_test_short_form.yaml`, fora do Spec Kit. O tipo aparece em 5º na lista e copia as fases dos tipos oficiais. O formulário `submission_test_short_v1` tem um campo de cada tipo (`text`, `textarea`, `integer`, `float`, `boolean`, `date`, `select` e `file_upload`), com perguntas de resposta óbvia, como "Quanto é 3 + 4?". Só o título é obrigatório. O `textarea` tem a marca de IA, para permitir a atribuição de avaliação. Com isso o front vê cada componente e confere se os valores enviados voltam iguais.
- **Ambiente**: a `develop` e o deploy dela servem só ao desenvolvimento. O tipo não deve chegar à produção.

### PENDÊNCIAS

1. **Remoção**: antes do merge da `develop` na `main`, apague o YAML 05 e tire `test_short_form` dos testes que listam os tipos (busque `test_short_form` e `submission_test_short_v1` em `tests/`), da [referência de templates](../manual/referencia/templates.md), do README de `templates_data` e do escopo. Quando o YAML sai, o bootstrap desativa o tipo e o formulário no banco na próxima inicialização.

## Contas de demonstração

### DECISÃO TÉCNICA

- **Pedido**: em 2026-11-18, o usuário pediu contas para uma apresentação ponta a ponta ao orientador, com a visão de cada cargo, criadas pelo back para o deploy de desenvolvimento receber pelo CI/CD.
- **Decisão**: `src/pivma/demo_accounts.yaml` lista 12 contas `demo.*` (proponente, BraCVAM, administrador e uma por cargo da Fase 2 e da Fase 3), a "Instituição de Demonstração" e os laboratórios Demo A e Demo B. O passo 6 do `bootstrap_system` (`bootstrap_demo_accounts.py`) cria o que faltar e não altera contas existentes. O YAML guarda só hashes argon2 de senhas aleatórias; as senhas ficam com a equipe, fora do repositório, que é público. Os e-mails usam `example.com`, que não recebe mensagens.

### PENDÊNCIAS

1. **Remoção**: antes do merge da `develop` na `main`, apague `src/pivma/demo_accounts.yaml`, `src/pivma/bootstrap_demo_accounts.py`, o passo 6 de `bootstrap_system.py`, `tests/integration/bootstrap/test_demo_accounts_bootstrap.py` e a seção "Contas de demonstração" do [guia de usuários](../manual/guias/administrar-usuarios-e-acessos.md), além da menção em `manual/referencia/comandos.md`. As contas já criadas no banco de dev continuam lá até a limpeza do banco.

## Quem designa os cargos da Fase 2

### DIVERGÊNCIA REGISTRADA

- **Fonte**: a matriz de atribuição da Spec 028 (Issue #41) fazia o Proponente designar o Patrocinador e o Grupo Gestor, e o Grupo Gestor designar Grupo de Seleção de Amostras, laboratórios e Estatístico. Colaboradores e especialistas ad hoc ficavam com o BraCVAM. O Plano de Trabalho não diz quem designa esses cargos.
- **Conflito**: na reunião de feedback de 2026-11-18, a equipe pediu que o BraCVAM designe todos os cargos da Fase 2.
- **Decisão**: as oito atividades `role_assignment` dos templates têm o BraCVAM como executor. Só quem tem `process.participants.manage` (Administrador e BraCVAM, que têm todas as permissões) designa, convida, reenvia e revoga cargos. O Proponente e o Grupo Gestor deixam de designar. O Grupo Gestor também deixa de ver todos os participantes e os eventos de designação de terceiros. As dependências entre atividades não mudam: as demais designações continuam esperando a do Grupo Gestor.
- **Validação**: confirmada pelo usuário em 2026-11-18, fora do Spec Kit. Substitui a FR-003 e a matriz de executores da Spec 028.

## Prazo do convite de designação

### DECISÃO TÉCNICA

- **Fonte**: o pedido que abriu a Spec 028 fixou o prazo do convite em 1 hora, configurável por `INVITE_EXPIRATION_HOURS`.
- **Decisão**: em 2026-11-18, o usuário pediu 7 dias. O padrão de `INVITE_EXPIRATION_HOURS` passa a ser 168. Uma implantação que defina a variável continua usando o próprio valor.

## Alerts na plataforma (Spec 047)

### DIVERGÊNCIA REGISTRADA

- **Fonte**: o RF033 pede notificações sobre "solicitações, pendências, prazos, devolutivas e mudanças de status", e o RF011 pede notificações dos retornos da IA e da validação. O Plano de Trabalho não define canal, texto nem gatilhos.
- **Conflito**: a base de notificações da Spec 036 só envia e-mail. Os usuários pediram um lugar dentro da plataforma que mostre o que precisa da atenção de cada um, como uma tarefa nova ainda não vista.
- **Decisão**:
  1. **Nome e separação**: o aviso dentro da plataforma se chama `alert` e fica fora da tabela `notifications`, que continua sendo a fila de e-mail. Um acontecimento pode gerar e-mail, alert, os dois ou nenhum.
  2. **Destino**: o alert traz o tipo do objeto e os identificadores, e o front monta a rota. O backend não guarda URL do front.
  3. **Texto**: o front escreve o texto a partir do tipo e de parâmetros mínimos, só com identificadores e códigos que o destinatário já vê. Os parâmetros seguem as regras de cegamento, de isolamento por laboratório e de autoria oculta.
  4. **Acesso**: o alert não dá acesso. A rota do destino confere a permissão como hoje.
  5. **Tarefa concluída**: concluir a tarefa não muda os alerts dela, que seguem lidos ou não lidos como estavam.
  6. **Autor**: quem fez a ação nunca recebe alert, em nenhum tipo.
  7. **Primeira entrega**: lista paginada com contador de não lidos, marcar um como lido e marcar todos. Lembretes de prazo, preferências por tipo e e-mail para os novos tipos ficam para depois.
- **Validação**: confirmada pelo usuário em 2026-11-21. Registrada em `specs/047-alerts/spec.md` (Clarifications).

### DECISÃO TÉCNICA

- **Alcance do BraCVAM**: cada pessoa com o perfil BraCVAM recebe o alert de toda tarefa de triagem, de designação e de homologação, em todos os processos, cerca de onze por processo. A regra é a mesma de `can_act` em `GET /tasks`. A pergunta ficou aberta no `/speckit-clarify` de 2026-11-21, e o usuário decidiu em 2026-11-22 manter a regra até alguém do BraCVAM usar a caixa com dados reais. Um corte futuro fica dentro de `alert_task_opened`, sem mudar o contrato. Detalhe em `specs/047-alerts/research.md` (R13).

## Andamento do processo (Spec 048)

### DIVERGÊNCIA REGISTRADA

- **Fonte**: em 2026-11-21, o desenvolvedor do front descreveu o item de menu "Acompanhamento" do Patrocinador. A tela lista os processos em que a pessoa é patrocinadora e, no detalhe, mostra código, título, estado, proponente, data da designação, início do processo, fase atual e atividade atual. O Plano de Trabalho não cita o Patrocinador em nenhum RF.
- **Conflito**: a API não entrega ao Patrocinador o proponente, a fase nem as atividades em andamento. Em `GET /processes/{id}/participants`, quem não gere participantes vê só a própria designação, e nenhuma rota expõe a posição do processo no fluxo a quem não executa a atividade. No deploy de dev, a tela mostra "Não atribuído" e "Ainda não disponível".
- **Decisão**:
  1. **Visibilidade**: o Patrocinador pode ver quem ocupa os cargos do processo, inclusive o proponente, porque as pessoas envolvidas se conhecem. O sigilo continua nos dados internos do estudo: amostras, nomes químicos, CAS, SDS, códigos cegos e resultados.
  2. **Duração**: o acompanhamento vale do início ao fim do processo, inclusive na Fase 3, com o mesmo limite de sigilo.
  3. **Posição no fluxo**: a API entrega a fase atual e a lista das atividades em andamento. O front decide como exibir.
  4. **Cartão da lista**: em 2026-11-23, o front pediu "informações úteis no cartão" da lista. Cada item da lista traz a fase atual e a quantidade de atividades em andamento, calculadas pela mesma regra do detalhe, para o front não chamar o detalhe de cada processo.
  5. **Acesso**: na mesma conversa, o front disse que a tela "é só pra informações" e "não impede de ver nada". A equipe de backend lê isso como tela informativa: o acompanhamento não bloqueia nem libera ação, e o sigilo do item 1 continua.
- **Validação**: itens 1 a 3 confirmados pelo usuário em 2026-11-23, com o aval da equipe sobre a visibilidade. Itens 4 e 5 decididos pela equipe de backend em 2026-11-23, por serem desenho da API. Registrados em `specs/048-process-progress/spec.md` (Clarifications).

### DIVERGÊNCIA REGISTRADA

- **Fonte**: na revisão da PR #83, em 2026-11-25, o coordenador da equipe apontou que outros cargos também precisam acompanhar o processo, a começar pelo proponente. Rotas próprias de cada cargo multiplicariam os endpoints. O Plano de Trabalho prevê páginas de monitoramento para a BraCVAM, os laboratórios, o estatístico, os especialistas "e às demais partes interessadas", e o RF030 pede a visão das etapas sem restringir o cargo.
- **Conflito**: a primeira versão da Spec 048 criou `/sponsor-tracking`, só para o Patrocinador, porque a decisão de 2026-11-23 não dizia o que os outros cargos podem ver.
- **Decisão**:
  1. **Rotas**: a lista fica em `GET /processes`, com o filtro `role` e os campos `current_phase`, `open_activity_count` e `my_roles`. O andamento fica em `GET /processes/{id}/progress`, aberto a quem vê o processo. `/sponsor-tracking` sai.
  2. **Recorte por cargo**: uma regra só, em `pivma.core.process_progress`, decide as pessoas e as execuções que cada cargo vê. Admin, BraCVAM, Grupo Gestor, Gerente do Estudo e Patrocinador veem tudo. Proponente, Estatístico, Colaborador, Grupo de Seleção e Observador regulatório veem a coordenação (Grupo Gestor, Gerente do Estudo, Patrocinador e proponente), o próprio cargo e as execuções de atividade única. O laboratório participante vê também a própria equipe e a própria execução. Avaliador ad hoc e revisor por pares não veem o proponente nem outro avaliador. Com mais de um cargo, vale a união.
  3. **Fases**: o andamento traz todas as fases com a situação, igual para todos os cargos.
  4. **Arquivados**: a lista segue a regra de `GET /processes` e esconde os arquivados de quem não tem acesso de revisão. O Patrocinador deixa de ver o processo arquivado na lista.
- **Validação**: o usuário pediu em 2026-11-25 que o backend liberasse todos os cargos relevantes pelas práticas usuais de sigilo. Os critérios vieram das regras já vigentes: isolamento por laboratório (constituição III, RF044), revisão cega (RF050) e autoria oculta da triagem (Spec 046). Registrado em `specs/048-process-progress/spec.md` (Clarifications).

### DIVERGÊNCIA REGISTRADA

- **Fonte**: na segunda revisão da PR #83, em 2026-11-27, o coordenador da equipe registrou cinco pontos em `specs/048-process-progress/revisao-acompanhamento.md`: quatro regras de visibilidade divergentes, regras fixas no código, próximos passos ausentes (RF030), detalhe por cargo e correções pontuais. A proposta central é uma matriz de acesso declarada como dado, lida por `/progress`, `/tasks`, linha do tempo e `/participants`.
- **Conflito**: o andamento listava só as execuções abertas, e o RF030 pede também as etapas pendentes e futuras. Um cargo visível vinha com `people: []` quando o usuário não via quem o ocupava, como o líder de outro laboratório.
- **Decisão**:
  1. **Atividades por fase**: cada fase do andamento lista as próprias atividades com a situação e a marca `conditional`, iguais para todos os cargos. As execuções abertas ficam em `open_runs`, dentro da atividade, e `open_activities` sai.
  2. **Cargo ocupado**: cada cargo traz `occupied`, sem contagem de pessoas, que identificaria laboratórios.
  3. **Exclusão lógica**: as consultas do andamento filtram `deleted_at` de fase, atividade e execução de forma explícita, além do filtro global do ORM.
  4. **Alerts**: o argumento de que os alerts usam a regra de `/tasks` sai da justificativa da Spec 048. Os destinatários saem de `can_act`, que parte de `edit_roles`.
  5. **Acúmulo de cargos**: fica com a issue #85. A união em `ProgressView` continua, porque é correta com um cargo só, e o teste do avaliador com outro cargo sai.
  6. **Matriz de acesso**: fica para uma spec própria, registrada na issue #87. Ela reescreve a autorização de `/tasks`, da linha do tempo e de `/participants`, e o formato depende das respostas do BraCVAM e da escolha entre resolver as concessões pela versão do template ou migrá-las. O modo de acompanhamento em `/tasks` não entra: repetiria as atividades que o andamento já traz. O resumo por tipo de atividade (ponto 4 da revisão) fica para a mesma spec. Motivos em `specs/048-process-progress/research.md` (R12).
- **Validação**: itens 1 a 6 decididos pelo usuário em 2026-11-27, sobre a análise da revisão. Registrados em `specs/048-process-progress/spec.md` (Clarifications).

## Visibilidade da triagem e cegamento na linha do tempo (Spec 049)

### DIVERGÊNCIA REGISTRADA

- **Fonte**: a issue #81 pede que o proponente veja a triagem e a migração de dados de `view_roles` nos processos já criados. A issue #84 aponta que a linha do tempo entrega a qualquer participante os convites e o autor dos eventos do processo. A pendência da Spec 046 aponta pareceres em rascunho em `GET .../form`.
- **Conflito**: a Spec 046 esconde do proponente o autor só em `RETURN_REVIEW_OPENED`. A Spec 048 aplica cegamento e isolamento por laboratório no andamento, e a linha do tempo não. A migração pedida na #81 contraria a regra de 2026-10-24, de que o banco do deploy de dev é descartável e a produção começa vazia.
- **Decisão**:
  1. **Visão da triagem**: o proponente ganha `view` em `triage_evaluation` nos cinco templates. `edit` continua só com a BraCVAM.
  2. **Autor da triagem**: quem não tem `triage.review` recebe `user_id` nulo em `TRIAGE_APPROVED`, `TRIAGE_REJECTED`, `REVISION_REQUESTED`, `FIELD_REVIEWED` e `RETURN_REVIEW_OPENED`. O autor segue gravado.
  3. **`FIELD_REVIEWED`**: sai da linha do tempo de quem não tem `triage.review`. O evento só conta campos revisados antes da decisão.
  4. **Pareceres em rascunho**: `reviews` em `GET .../form` mostra só pareceres de triagem concluída para quem não tem `triage.review`. O triador segue lendo o próprio rascunho.
  5. **Convites**: os quatro eventos de convite seguem a regra dos eventos de designação. Quem gerencia participantes vê todos; os demais veem só o aceite do próprio convite.
  6. **Cegamento**: quem só tem cargos de revisão cega (`adhoc_evaluator`, `peer_reviewer`) não recebe o `user_id` do proponente nem de outro avaliador. Com outro cargo no processo, vale a união, como no andamento.
  7. **Migração**: uma migração de dados concede a visão do item 1 às triagens dos processos já criados, como pede a #81. Ela é só um acréscimo à concessão, então vale a exceção à regra de 2026-10-24.
- **Validação**: itens 1 a 7 aprovados pelo usuário em 2026-11-27. Registrado em `specs/049-triage-timeline-visibility/spec.md` (Clarifications).

### DIVERGÊNCIA REGISTRADA

- **Fonte**: revisão do Codex na PR da Spec 049, em 2026-11-27.
- **Conflito**: `AI_CRITERION_FEEDBACK_RECORDED` vai na execução da submissão e entregava ao proponente o `user_id` do triador. O `NOTIFICATION_CANCELLED` do convite por e-mail aceito trazia a quem não gerencia participantes o id de quem aceitou. Com a designação revogada durante a leitura, o cegamento falhava aberto.
- **Decisão**:
  1. **Retorno sobre a IA**: `AI_CRITERION_FEEDBACK_RECORDED` chega sem autor a quem não tem `triage.review`.
  2. **Envio do convite**: os `NOTIFICATION_*` com `subject_type` de convite seguem o item 5 acima, só para quem gerencia participantes.
  3. **Sem cargo**: quem não tem acesso amplo nem cargo efetivo recebe a linha do tempo com o cegamento.
  4. **União de cargos**: continua no código, e o teste sai, como na decisão 5 da Spec 048 (issue #85).
  5. **Downgrade**: a migração não despublica as versões novas dos templates, como nas mudanças de template anteriores. Os dados do preview são descartáveis.
- **Validação**: itens 1 a 5 aprovados pelo usuário em 2026-11-27.

### DECISÃO TÉCNICA

- **`can_act` na execução de laboratório (issue #86)**: em 2026-11-28, o usuário pediu a correção na mesma PR da Spec 049, fora do Spec Kit. `task_can_act_clause` aceitava qualquer membro do laboratório da execução sem conferir `edit_roles`, e `require_laboratory_run_access` confere. A cláusula passa a exigir os dois, e `can_act`, `actionable=true` e os destinatários de `task_opened` voltam a seguir a rota de ação. Hoje a divergência não aparece: `validate_execution_scopes` recusa atividade por laboratório que `participating_laboratory` não edita. Os testes mudam `edit_roles` da instância direto no banco para provar a regra sem essa validação.

### PENDÊNCIA

- **Parecer depois da decisão**: `save_field_reviews` e `execute_triage_decision` (`src/pivma/core/process_engine.py`) leem a execução aberta da triagem sem trava comum. Um parecer salvo ao mesmo tempo que a decisão pode gravar depois dela, e `reviews` e `previous_reviews` o publicam ao proponente, porque a execução já está `COMPLETED`. A corrida vem da Spec 030. A correção trava a execução da triagem com `FOR UPDATE` nas duas rotas. Saiu da revisão do Codex na PR da Spec 049.

## Governança da Fase 2 com o Grupo Gestor (Spec 050)

### DIVERGÊNCIA REGISTRADA

- **Fonte**: pedido do usuário em 2026-11-29, a partir do diagrama das atividades enviado à equipe para validação (`specs/050-group-manager-governance/fluxo-atividades.html`).
- **Conflito**: a decisão de 2026-11-18 ("Quem designa os cargos da Fase 2") deixou todas as designações com o BraCVAM, tirou do Grupo Gestor a visão dos participantes e manteve as seis designações esperando a do Grupo Gestor. A constituição 1.0.0 restringia nome químico, CAS e SDS ao Grupo de Seleção de Amostras.
- **Decisão**:
  1. **Designações em paralelo**: as oito atribuições de cargo da Fase 2 dependem só da triagem.
  2. **Grupo Gestor**: designa, convida, reenvia, revoga e conclui os cargos Grupo de Seleção de Amostras, Laboratório Líder, Laboratórios Participantes, Estatístico, Colaboradores e Comitê ADHOC, e decide a homologação da estrutura. Patrocinador, Grupo Gestor e triagem continuam só com o BraCVAM. Com conflito de interesse vigente, o Grupo Gestor não designa nem decide.
  3. **Participantes**: o Grupo Gestor vê todos os participantes, o histórico de designações e os eventos de designação e convite, como o BraCVAM.
  4. **Amostras**: BraCVAM e Grupo de Seleção de Amostras editam a Definição e Preparação das Amostras. O Administrador continua sem acesso ao conteúdo. A constituição passa para 1.1.0.
  5. **Processos existentes**: ficam como estão. As regras valem para processos criados com a versão nova dos templates.
  6. **Deliberação final (issue #34)**: será de BraCVAM e Grupo Gestor quando for implementada.
- **Validação**: itens 1 a 6 aprovados pelo usuário em 2026-11-29. Substituem os itens correspondentes da decisão de 2026-11-18. Registrado em `specs/050-group-manager-governance/spec.md` (Clarifications). A equipe ainda vai validar o diagrama.

## Matriz de acesso central (issue #87)

### DECISÃO TÉCNICA

- **Fonte**: a issue #87 pede que a equipe escolha, antes da spec, entre resolver as concessões de acesso na leitura ou copiá-las para cada processo e migrá-las a cada mudança de regra.
- **Conflito**: `instantiate_process` copia `view_roles` e `edit_roles` do template para cada atividade (`resolve_activity_access`, `src/pivma/core/process_engine.py`). Cada mudança de regra pede versão nova dos cinco templates e uma migração de dados, como a Spec 049 fez com `e2f4a6c8b0d1`. A opção "resolver pela versão do template", como a issue a descreve, não leva a regra nova aos processos em andamento: o processo fica na versão em que nasceu até o fim.
- **Decisão**:
  1. **Leitura na consulta**: `/progress`, `/tasks`, a linha do tempo e `/participants` consultam a matriz a cada leitura. As atividades do processo deixam de guardar a concessão.
  2. **Matriz central**: a matriz não depende da versão do template. Ela usa cargo, chave da atividade e nível, e uma mudança vale para todos os processos, inclusive os em andamento.
  3. **Histórico**: a matriz fica versionada no repositório, e o git responde o que valia em cada data. Se a equipe precisar responder isso por processo, o sistema registra a versão da matriz em vigor a cada mudança.
  4. **Sem pendência com o BraCVAM**: a equipe decide, implementa e apresenta. O retorno do BraCVAM entra depois como mudança da matriz.
  5. **Formato**: cargo × atividade × nível, sem regra por fase. Três níveis: acompanhar, ver e editar. O resumo por tipo de atividade fica para a issue do resumo.
  6. **Primeira versão**: reproduz o comportamento atual das quatro rotas. O andamento usa acompanhar; `/tasks`, linha do tempo e rotas de atividade usam ver; agir e alerts usam editar.
  7. **Participantes**: `/participants` continua mostrando só a própria designação a quem não gerencia participantes. Quem gerencia sai do nível editar das atribuições de cargo na matriz.
  8. **Negação por padrão**: template ou versão salva com atividade fora da matriz falha na carga ou na inicialização.
  9. **Evento de dispensa**: `LABORATORY_WAIVED` aparece só para a gestão do processo (Admin, BraCVAM ou `group_manager` efetivo, `is_process_manager`), que é quem dispensa. O research R11 e o contrato da spec previam quem gerencia participantes. A equipe manteve a regra de quem dispensa: num template sem atividades de atribuição de cargo, o Grupo Gestor dispensaria um laboratório e não veria o próprio evento. Nos templates padrão os dois grupos coincidem.
  10. **Frascos para Admin e BraCVAM**: a lista de frascos do recebimento segue o escopo "todos os laboratórios" da matriz, o mesmo de `/tasks`. Admin e BraCVAM veem os frascos de todos os laboratórios (código, lote, manuseio, registro e fotos), sem nome químico, CAS nem SDS e sem poder registrar. O usuário confirmou: o cargo Admin vai para membros do BraCVAM com função administrativa.
  11. **Sigilo químico fora do alcance da matriz**: a aplicação não sobe se a matriz der edição em `sample_definition` ou `sample_receipt_resolution` a um cargo além de `bracvam` e `sample_selection_group`, porque essas rotas mostram nome químico, CAS e SDS a quem edita (constituição III).
  12. **Autor na linha do tempo**: o autor designado segue a regra de identidade da matriz, a mesma do andamento, aplicada a cada designação. Antes, quem identificava o proponente via todos os autores, inclusive o avaliador cego.
- **Motivos**: as regras ainda vão mudar com as respostas do BraCVAM, e com a cópia cada resposta vira versão de template mais migração. A divergência entre `/progress` e `/tasks` vem de regras guardadas em vários lugares. O critério de aceite da #87 ("mudar quem acompanha uma atividade é editar a matriz") só se cumpre sem migração. O banco do preview é descartável e a produção começa vazia, então remover a cópia não põe dado real em risco. Sistemas de workflow costumam prender a instância à versão do fluxo e manter a permissão central, como os esquemas de permissão do Jira.
- **Riscos que a spec trata**:
  1. Uma mudança na matriz que libere conteúdo cego chega na hora aos processos em andamento. Os testes gerados da matriz cobrem o cegamento e o isolamento por laboratório.
  2. A matriz cobre as atividades de versões antigas dos templates enquanto houver processo nelas. Sem isso, a negação por padrão as esconde.
  3. Uma regra própria de um processo pediria uma camada de exceção. Nenhuma fonte pede isso hoje.
- **Validação**: itens 1 a 4 decididos pelo usuário em 2026-12-02; itens 5 a 9, 11 e 12 decididos pela equipe de backend no mesmo dia, sob o item 4; item 10 confirmado pelo usuário no mesmo dia. A explicação vai na descrição da PR da feature. Registrado em `specs/051-access-matrix/spec.md` (Clarifications).

## Referências nas respostas (Specs 053 e 054)

### DECISÃO TÉCNICA

- **Fonte**: revisão dos schemas de resposta pedida pelo usuário em 2026-12-04.
- **Conflito**: a Spec 033 (FR-015) manteve os campos de auditoria (`created_by`, `updated_by`, `deleted_by`, `assigned_by`, `accepted_by`, `revoked_by`, `actor_user_id` e o `user_id` da linha do tempo) como identificadores. O frontend não consegue mostrar nomes sem outras chamadas: a linha do tempo da triagem não mostra autor, e o detalhe da tarefa traz menos que o resumo da mesma tarefa. Os validadores do frontend descartam o item inteiro quando um campo muda de tipo.
- **Decisão**:
  1. **Duas fases**: a Spec 053 só acrescenta referências e marca os campos substituídos como `deprecated` no OpenAPI. A Spec 054 remove os obsoletos.
  2. **Auditoria**: na Spec 053, cada `*_by` ganha um `*_by_user: UserRef` ao lado. Na Spec 054, `*_by` passa a ser `UserRef` e `*_by_user` sai.
  3. **Deploy sincronizado**: a Spec 054 sobe junto com a versão do frontend que lê os campos novos, numa data combinada. A janela de quebra está aceita, sem etapa de alias.
  4. **Resumo e detalhe**: item de listagem não traz auditoria; a resposta de um objeto só a traz como referência. Nos catálogos, a listagem mantém os `*_by` como obsoletos até a Spec 054.
  5. **Regras no repositório**: a regra curta vai para a constituição (1.2.0, PR próprio); a convenção completa e as exceções ficam em `manual/referencia/listagens-e-referencias.md`; um teste de OpenAPI barra UUID solto novo fora das exceções.
  6. **Comunicado**: o frontend recebe um comunicado formal em Markdown, versionado em `specs/053-response-refs/comunicado-frontend.md`.
- **Validação**: itens 1 a 6 decididos pelo usuário em 2026-12-04. Substituem a Spec 033 FR-015. Registrado em `specs/053-response-refs/spec.md` (Clarifications).

## Um cargo por processo (issue #85)

### DECISÃO TÉCNICA

- **Fonte**: a issue #85 aponta que a mesma pessoa pode acumular cargos no mesmo processo. O índice `uq_assignments_active` cobre (processo, usuário, cargo), e `create_assignment` não confere outro cargo ativo. Com o acúmulo, o proponente que recebe `adhoc_evaluator` vê as atividades e as identidades do avaliador cego (RF050), e quem é `proponent` e `group_manager` recebe o alert de desistência que a Spec 046 tira do proponente.
- **Conflito**: as decisões 5 da Spec 048 e 4 da Spec 049 mantiveram a união das concessões entre cargos e deixaram o acúmulo para esta issue.
- **Decisão**:
  1. **Regra**: uma pessoa tem no máximo uma designação ativa por processo, com qualquer cargo, laboratório ou efetividade. Os cargos globais `admin` e `bracvam` vêm do perfil e ficam fora da regra.
  2. **Banco**: um índice único parcial em (processo, usuário), com o filtro de `uq_assignments_active`, substitui esse índice. A migração falha e lista os conflitos (ids de processo e usuário e os cargos) quando a base já tem acúmulo, sem sanear.
  3. **Erro**: a designação direta e o aceite de convite recusam com `409 role_already_held`, e a mensagem nomeia o cargo que a pessoa já ocupa. O código substitui o `409 duplicate` da designação. Na corrida entre duas designações, a perdedora recebe o mesmo erro com o cargo da vencedora; se a vencedora já foi revogada, a mensagem diz só que a pessoa já tem um cargo no processo.
  4. **Efetividade**: uma designação ativa e não efetiva ocupa o cargo. A efetividade muda sem ação de ninguém e não pode liberar um segundo cargo.
  5. **Aviso da designação**: a designação direta de outra pessoa, inclusive a que vem do convite para quem tem conta, avisa a pessoa nos dois canais: o alert `assignment_created` na plataforma e um e-mail com o cargo e o processo. O e-mail não sai no aceite de convite, na criação do processo nem para quem designa a si mesmo, e a revogação cancela o envio pendente. Os eventos desse envio na linha do tempo seguem os do convite: só quem gere participantes os vê.
  6. **Convite para quem tem conta**: como no GitHub, convidar o e-mail de uma conta ativa que comprovou a posse do e-mail (item 10) designa a conta na hora. A rota e o formato da resposta não mudam: o convite volta `accepted`, com `accepted_by` apontando a conta, e esse é o aviso a quem convidou. A pessoa recebe o e-mail da designação no lugar do e-mail do convite. Assim o Grupo Gestor, que não tem `users.read` e só conhece o e-mail, designa quem tem conta sem rota nova e sem mudança no front. Convite para e-mail sem conta e reenvio continuam como hoje. O aceite recusado por cargo ocupado deixa o convite pendente, e quem gere o cargo o revoga.
  7. **Troca de cargo**: quem gere os dois cargos revoga a designação atual e designa no cargo novo, nessa ordem. A ordem livre da decisão 5 da homologação continua valendo para trocar a pessoa de um cargo.
  8. **O que a conversão revela**: a quem convida, que o e-mail tem conta e o id dela e, quando a pessoa já ocupa um cargo no processo, qual cargo. Só recebe isso quem pode designar o cargo (Admin, BraCVAM e Grupo Gestor sem conflito de interesse vigente), que já vê todos os participantes. Permissão e processo encerrado vêm antes da busca da conta. Nome e e-mail continuam fora das respostas de participante.
  9. **Contratos**: `/auth/me` e `/users/{id}/process-roles` mantêm o formato, com no máximo um cargo ativo por processo. O código de união das concessões, de exclusão de destinatários e de deduplicação de alerts não muda.
  10. **Posse do e-mail**: o cadastro não confirma que a pessoa é dona do e-mail, então a conversão do item 6 só vale para conta que comprovou a posse. A comprovação fica num ponto único do código (`pivma.core.contact_verification`), que hoje responde que nenhuma conta comprovou: o convite para quem tem conta segue pendente, o aceite pelo link serve de prova e a criação não revela o cargo ocupado (item 8). SMTP, WhatsApp e Telegram estão em análise, sem garantia de adoção. Quem adotar um canal troca o corpo da função; quem desistir apaga o módulo e o ramo da conversão.
  11. **E-mail com nome**: os campos de e-mail do cadastro, da edição de conta, da recuperação de senha e do convite recusam com `422` a forma `Maria <maria@x.org>`, que antes era gravada inteira e nunca batia com a conta.
- **Validação**: itens 1 a 3, 5 e 6 aprovados pelo usuário em 2026-12-02, com o pedido de não quebrar o front; item 8 com o aviso pedido pelo usuário e o limite definido pela equipe de backend; itens 4, 7 e 9 e os detalhes dos itens 3, 5 e 6 (mensagem da corrida, quando o e-mail não sai, eventos, reenvio) decididos pela equipe de backend no mesmo dia, sob a orientação de decidir sem pendência. Itens 10 e 11 aprovados pelo usuário em 2026-12-03, a partir da revisão da PR. Registrado em `specs/052-single-role-per-process/spec.md` (Clarifications).

### PENDÊNCIA

- **Verificação do contato**: falta decidir o canal que comprova a posse do e-mail (SMTP, WhatsApp ou Telegram) ou se a designação imediata do item 10 será abandonada. Até lá, o convite para quem tem conta exige o aceite pelo link.

## Fechamento da bancada (issues #30 e #31, Spec 055)

### DECISÃO TÉCNICA

- **Fonte**: as issues #30 (upload de resultados) e #31 (devolução e descarte das amostras), agrupadas numa spec pelo roteiro das issues abertas (usuário, 2026-12-02). A Spec 053 é a das referências nas respostas e a 054 está reservada para a remoção dos campos obsoletos, então esta é a 055.
- **Conflito**: a #26 deixou para a #30 o vínculo do processo criado sem template de coleta. A #31 pede o balanço de massa contra o recebido, e o recebimento (#28) não grava quantidade. A #31 pede "assinatura eletrônica do termo" sem dizer como.
- **Decisão**:
  1. **Atividades**: `results_upload` e `sample_disposal`, por laboratório e editadas por `participating_laboratory`, entram na fase 3 dos cinco templates de processo. `results_upload` depende de `sample_receipt`; `sample_disposal` depende de `results_upload` e tem `custody: true`, então o laboratório dispensado pula os resultados e presta contas dos frascos. Concluir `sample_disposal` encerra a participação do laboratório na bancada.
  2. **Vínculo do template**: quem gere o catálogo (Admin e BraCVAM) vincula ou troca o template de coleta do processo por uma rota nova, enquanto a Etapa 3 do processo não começou. A homologação da estrutura lista a pendência `collection_template_missing` quando o processo tem `results_upload` e nenhum template, e não aprova com ela.
  3. **Prévia e confirmação**: cada upload substitui o rascunho do laboratório e devolve a prévia com os erros por linha e coluna. A confirmação aceita só rascunho sem erros, grava os resultados e conclui a execução. Depois dela, upload e confirmação respondem `409`.
  4. **Conteúdo do arquivo**: todos os códigos cegos ativos do laboratório, e só eles; cada código com o mínimo de experimentos e cada experimento com o mínimo de réplicas do template; (código, experimento, réplica) sem repetição.
  5. **Formatos**: CSV em UTF-8 (com ou sem BOM) ou ISO-8859-1, com `;` ou `,`, e `.xlsx` (primeira planilha); decimal com ponto ou vírgula; data em `AAAA-MM-DD`, `DD/MM/AAAA` ou célula de data do Excel; até 5 MB e 10.000 linhas de dados.
  6. **Quem vê os resultados**: o próprio laboratório; de todos os laboratórios, Estatístico, Grupo Gestor, Gerente do Estudo, Admin e BraCVAM, sempre por código cego. O avaliador ad hoc fica para a #32.
  7. **Balanço de massa**: o laboratório informa, por frasco recebido, recebido, consumido e destinado. Consumido mais destinado igual ao recebido, sem tolerância; quantidade negativa recusada. A quantidade nominal da definição de amostras aparece só como referência.
  8. **Inventário**: todos os frascos que o laboratório recebeu, inclusive o antigo de um reenvio. O método de destinação vai por frasco (`certified_disposal`, `autoclaving`, `incineration`, `return`), e a devolução exige o código de rastreio.
  9. **Assinatura**: aceite explícito do termo pela conta autenticada, como no sistema PACTO da Fiocruz. O registro guarda o texto aceito, quem aceitou e quando. Assinatura pelo gov.br fica fora.
  10. **MTR**: PDF opcional, um por registro, anexado antes do envio.
  11. **Avisos**: nenhum e-mail nem alert novo. A abertura da tarefa já avisa o laboratório, e a conclusão da execução já avisa o Grupo Gestor e o Gerente do Estudo.
- **Validação**: itens 2, 6, 7 e 9 decididos pelo usuário em 2026-12-07; os demais decididos pela equipe de backend no mesmo dia, sob a orientação de decidir sem pendência. Registrado em `specs/055-bench-closure/spec.md` (Clarifications).

## Avaliação do Comitê ad hoc (issue #32, Spec 056)

### DECISÃO TÉCNICA

- **Fonte**: a issue #32 pede a avaliação duplo-cega dos dados brutos, com o laboratório mascarado, as métricas "já calculadas", o parecer travado após o envio e os pareceres isolados entre os membros "até o encerramento da fase avaliativa". O Plano de Trabalho trata disso nas RF050 a RF052.
- **Conflito**: nenhum módulo calcula métricas, e o template de coleta tem colunas livres. A issue não diz quando a fase avaliativa encerra nem quem lê os pareceres depois. A #33 exige quórum para consolidar.
- **Decisão**:
  1. **Métricas**: o sistema calcula, na consulta e a partir dos resultados confirmados, n, média, desvio-padrão amostral e coeficiente de variação de cada coluna `integer` ou `decimal`, por substância, em cada laboratório e entre laboratórios. O cálculo não interpreta a coluna.
  2. **Encerramento**: sozinho, quando todo parecerista efetivo enviou e há ao menos um parecer; ou pela gestão do processo, com ao menos um parecer enviado. O quórum fica com a #33.
  3. **Leitura dos pareceres**: durante a avaliação, cada parecerista vê só o próprio. Depois do encerramento, Admin, BraCVAM, Grupo Gestor e Gerente do Estudo veem todos, com a identidade; os pareceristas veem os dos outros como "Parecerista #n".
  4. **Lugar no processo**: fase `phase_4_evaluation_conclusion` ("Avaliação e Conclusão", a Etapa 4), que a #33 e a #34 também usam, com a atividade `adhoc_evaluation`, de escopo de processo, editada por `adhoc_evaluator` e dependente de `results_upload`.
  5. **Mascaramento**: rótulos sorteados e gravados por processo para laboratório e substância. O parecerista não vê código cego, nome químico, CAS, lote nem gabarito.
  6. **Parecer**: rascunho editável e envio que trava; classificação `favorable`, `unfavorable` ou `needs_adjustments`, justificativa obrigatória no envio e PDF opcional.
  7. **Comitê ativo**: designação ativa e efetiva de `adhoc_evaluator`. O parecer enviado de quem sai do comitê conta; o rascunho, não.
  8. **Acompanhamento**: antes do encerramento, a gestão vê a situação de cada parecerista, sem o conteúdo.
  9. **Reabertura dos resultados**: segue o motor (Spec 036); a avaliação volta a bloquear e reabre vazia, com os mesmos rótulos.
  10. **Avisos**: o alert novo `adhoc_evaluation_closed` vai a Grupo Gestor e Gerente do Estudo, exceto a quem encerrou. Nenhum e-mail.
  11. **Rascunho na linha do tempo**: cada salvamento do rascunho grava `ADHOC_OPINION_DRAFT_SAVED`, como `FORM_DRAFT_SAVED` e `RESULTS_DRAFT_UPLOADED`. Os eventos de rascunho, anexo e envio ficam escondidos dos outros pareceristas.
  12. **Reabertura depois do encerramento**: a atividade volta a `BLOCKED`. A avaliação responde como bloqueada até a execução nova abrir, e os pareceres da execução encerrada ficam gravados, fora da leitura.
  13. **Tarefa do comitê**: a tarefa é uma só para o cargo e fica aberta até o encerramento, inclusive para quem já enviou. Concluir a tarefa por parecerista mostraria aos outros quantos já enviaram.
  14. **Salvar o rascunho**: cada salvamento substitui o rascunho inteiro. Campo omitido fica vazio.
  15. **Sorteio na linha do tempo**: o sorteio dos rótulos grava `ADHOC_LABELS_DRAWN`, só com as contagens de laboratórios e de substâncias. O mapa entre rótulo e laboratório não entra no evento.
  16. **Texto livre**: o parecerista não recebe as colunas `text` do template de coleta. Ninguém consegue garantir que um texto livre esteja anônimo: a revisão do Codex achou o nome do laboratório numa observação. As colunas `integer`, `decimal` e `date` continuam; a de seleção saiu no item 20.
  17. **Perfil global fora do comitê**: quem tem perfil Administrador ou BraCVAM não é designado `adhoc_evaluator`, e quem é parecerista em processo que ainda muda não recebe esses perfis. Os dois perfis veem o proponente e os laboratórios no processo. Para dar o perfil, a gestão revoga antes a designação. O item 21 estende a regra a toda permissão de perfil.
  18. **Número do parecerista**: o sistema sorteia o número de cada parecer enviado no encerramento. Atribuído no primeiro rascunho, ele contava ao segundo parecerista que outro já tinha começado. Até o encerramento, o número fica nulo e não entra nos eventos.
  19. **Métrica fora do alcance**: a coleta aceita decimais de qualquer tamanho. O arredondamento usa a precisão que o valor pede, e a estatística acima de ~1,8 × 10³⁰⁸, que o JSON numérico não representa, volta nula.
  20. **Seleção**: o parecerista não recebe as colunas `select`. O rótulo de cada opção é escrito à mão no catálogo, e a segunda revisão do Codex achou o nome químico numa opção, na mesma linha de `Substância #1`. As métricas usam só `integer` e `decimal` e não mudam.
  21. **Permissão de perfil fora do comitê**: o parecerista não tem permissão de perfil de acesso, de perfil oficial ou personalizado. Toda permissão de perfil vale na plataforma inteira, e várias abrem identidades: a segunda revisão viu um perfil com `process.participants.manage` ler o proponente em `/participants`. A API recusa a designação, a concessão de perfil com permissão, a edição que dá permissão ao perfil de um parecerista e o comando do primeiro administrador. O provisionamento da conta inicial e das contas de demonstração pula o perfil e registra o erro, sem derrubar a subida da API. As rotas do comitê recusam o parecerista que tiver permissão por outro caminho, como o perfil oficial reativado no bootstrap. Perfil sem permissão não conta. O código de erro é `adhoc_evaluator_permission_conflict`. As escritas de RBAC travam as contas, depois os perfis e por último o vínculo entre conta e perfil. As contas seguem a ordem dos ids: a alterada em `FOR UPDATE` e a do autor em `FOR KEY SHARE`. Os perfis também, com o Administrador entre eles: a revogação, a edição e a desativação de perfil o travam logo depois das contas. A edição das permissões trava o autor e o perfil, sem as contas de quem o tem. A terceira revisão achou deadlock entre a concessão do Administrador e a desativação da mesma conta; a quarta, entre a concessão e a desativação de quem concede, porque a chave de autoria travava o autor depois do perfil; a quinta, entre a revogação e a concessão do Administrador à mesma conta, porque a revogação travava o vínculo antes do perfil. A edição de outro perfil travava o Administrador depois desse perfil e podia prender a designação de quem tem os dois. Se a desativação do autor vence, a escrita dele responde `401`. A concessão a conta ou perfil inativo responde `409 inactive_entity`, como o catálogo de erros já dizia; o filtro de exclusão lógica a fazia responder `404`.
  22. **Chave e rótulo das colunas**: o parecerista recebe as colunas como `coluna_1`, `coluna_2` e assim por diante, com os rótulos "Coluna #1", "Coluna #2", pela ordem no template. Quem monta o catálogo escreve a chave e o rótulo, e a terceira revisão do Codex achou `Concentração de Formaldeído (mg/L)` ao lado de `Substância #1`. O parecerista perde o nome da medida; se o BraCVAM quiser mostrá-lo, o catálogo precisa de um rótulo neutro revisado, fora desta spec.
- **Validação**: itens 1 a 3 decididos pelo usuário em 2026-12-07; os itens 4 a 15, pela equipe de backend entre 2026-12-07 e 2026-12-08, e os itens 16 a 22, pela equipe de backend em 2026-12-09, nas cinco rodadas de revisão do Codex, todos sob a orientação de decidir sem pendência. Registrado em `specs/056-adhoc-evaluation/spec.md` (Clarifications).

## Consolidação e deliberação final (issues #33 e #34, Spec 057)

### DECISÃO TÉCNICA

- **Fonte**: a #33 pede o painel dos pareceres, a síntese do Grupo Gestor e os pedidos de esclarecimento. A #34 pede o resultado final com o relatório em PDF, o encerramento do processo e a consulta pública. No Plano de Trabalho, RF027, RF054 e RF060 a RF062.
- **Conflito**: o RF061 pede que a plataforma **gere** o relatório final, e a #34 pede o **envio** dele em PDF. A #33 fala em "nota, voto e justificativa", e o parecer da Spec 056 não tem nota. A #34 pede a publicação "conforme permissão configurada", e nenhuma fonte diz qual.
- **Decisão**, com o motivo:
  1. **Resultado**: fica em `verdict`, e o processo vai para `CLOSED`. O `status` guarda só o ciclo de vida (Spec 030); um estado `VALIDATED` se perderia no arquivamento, e o front não o conhece.
  2. **Quem publica**: só o BraCVAM, e o método começa não publicado. Publicar é ato oficial para fora da plataforma. O Grupo Gestor delibera, mas não publica.
  3. **Quórum**: a avaliação ad hoc encerrada, mesmo com um parecer. A Spec 056 já deixa a gestão encerrar com um; um mínimo maior travaria esse processo. O painel mostra quantos enviaram.
  4. **Quando delibera**: com a síntese enviada e as amostras de todos os laboratórios destinadas. O processo encerrado não aceita registro, e as amostras ficariam sem destino.
  5. **Laboratório real no painel**: aparece para Grupo Gestor, Gerente do Estudo, BraCVAM e Admin depois que a avaliação encerra. Eles já leem os resultados de todos os laboratórios, e o Grupo Gestor precisa saber a quem perguntar. A substância continua com o rótulo, e o parecerista não entra no painel.
  6. **Esclarecimento sem resposta**: não segura o envio da síntese, que o fecha. Uma pessoa calada travaria o estudo.
  7. **Sem nota**: o voto é a classificação do parecer. Nenhuma fonte define a escala da nota.
  8. **Quem consolida**: só o Grupo Gestor escreve e vê o rascunho (aceite da #33). Admin, BraCVAM e Gerente do Estudo leem o painel e a síntese enviada.
  9. **A quem perguntar**: a uma pessoa com designação efetiva, fora os cargos cegos. Conversar com o parecerista abriria um canal fora da avaliação independente.
  10. **Quem perguntou**: `requested_by` vem nulo a quem não vê a consolidação. A pessoa sabe que o Grupo Gestor pergunta, e o nome segue a regra de identidade da plataforma.
  11. **PDF obrigatório no mesmo envio**: aceite da #34. Em dois passos, o processo poderia ficar com resultado e sem relatório. A deliberação é definitiva.
  12. **Relatório enviado, não gerado**: vale a #34. As análises que o RF061 reúne (RF055 a RF059) ainda não existem na plataforma. O RF061 fica parcial.
  13. **Como os participantes recebem**: alert e e-mail sem anexo a todos, menos a quem deliberou. A plataforma confere o acesso a cada download do PDF. O nome de quem deliberou só aparece a quem vê a atividade, e o arquivo sai com nome padronizado. A plataforma não confere o conteúdo do PDF.
  14. **Consulta pública**: duas rotas sem login (`/public/methods` e o PDF), com código, título, tipo, resultado, recomendações e data. A justificativa fica fora, porque pode citar laboratório ou pessoa.
  15. **Reabertura dos resultados**: bloqueia a consolidação e a deliberação. A síntese tratava de dados que mudaram; ela fica gravada, e a nova começa vazia.
  16. **Processos já criados**: ficam na versão do template em que nasceram. O banco do preview é descartável.
  17. **Deadlock na desativação de conta**: duas desativações simultâneas travavam as contas em ordem diferente quando uma delas encerrava a avaliação ad hoc e avisava a gestão. Agora a desativação trava antes todas as contas que vai avisar, na ordem dos ids.
  18. **Deadlock no envio de e-mail**: o worker segurava o envio enquanto esperava o processo, e a exclusão fazia o inverso. Agora o worker confirma o resultado e só depois grava o evento, em outra transação. Se ele cair entre as duas, o evento se perde, e o resultado continua em `notifications`.
  19. **Designação contra encerramento**: designar e aceitar convite conferem o processo sob trava. Sem isso, uma pessoa entrava num processo que acabou de encerrar.
- **Validação**: itens 2 a 6 decididos pelo usuário em 2026-12-09; os demais, pela equipe de backend em 2026-12-09 e 2026-12-10, sob a orientação de decidir sem pendência. Registrado em `specs/057-consolidation-deliberation/spec.md` (Clarifications).

## Preferências de notificação (issue #66, Spec 058)

### DECISÃO TÉCNICA

- **Fonte**: a #66 pede contatos extras e escolha de avisos por categoria e canal. O RF033 pede notificações sobre solicitações, pendências, prazos, devolutivas e mudanças de status, e não fala em desligá-las.
- **Conflito**: a verificação de contato depende de e-mail, e SMTP, WhatsApp e Telegram aguardam avaliação de orçamento. Desligar o aviso de tarefa poderia contrariar o RF033.
- **Decisão**:
  1. **Recorte**: a Spec 058 entrega só as preferências por categoria. A #66 continua aberta para os contatos.
  2. **Categorias**: tarefas, andamento do processo, designações e bancada. Todas começam ligadas.
  3. **Obrigatórios**: designações, pedido de esclarecimento, deliberação final e recuperação de senha.
  4. **Uma chave por categoria**: vale para o alert e para o e-mail dele.
  5. **RF033**: a tarefa continua na lista de pendências com o aviso desligado.
  6. **Rastro**: o histórico das escolhas fica guardado, fora da linha do tempo, que outros participantes veem.
- **Validação**: itens 1 a 4 decididos pelo usuário em 2026-12-11; 5 e 6, pela equipe de backend. Registrado em `specs/058-notification-preferences/spec.md` (Clarifications).
