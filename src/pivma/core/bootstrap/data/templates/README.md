# Especificação de Sintaxe para Formulários (YAML) — `src/pivma/core/bootstrap/data/templates`

Este documento define a sintaxe completa, os tipos suportados, as regras de validação e as diretrizes de integração para a construção de formulários declarativos nos arquivos YAML de templates de processo do PIVMA (`src/pivma/core/bootstrap/data/templates/`).

---

## 1. Visão Geral da Estrutura do Arquivo YAML

Cada arquivo YAML em `src/pivma/core/bootstrap/data/templates/` descreve um template de processo ponta a ponta e é composto por três blocos principais:

```yaml
process_template:
  key: "identificador_do_processo"
  name: "Nome do Processo"
  description: "Descrição detalhada..."
  display_order: 1
  version: 1
  is_active: true

phases:
  - key: "fase_1"
    name: "Fase 1"
    order_index: 1
    activities:
      - key: "atividade_submissao"
        name: "Submissão da Proposta"
        order_index: 1
        assigned_role: "proponent"   # Cargo da tarefa; o acesso vem da matriz (seção 1.1)
        form_template_key: "chave_do_formulario_v1" # Opcional: vincula ao bloco 'forms' (atividades deliberativas/periciais como triagem não utilizam formulário)
        dependencies: []

forms:
  - key: "chave_do_formulario_v1" # Chave correspondente
    name: "Nome do Formulário"
    version: 1
    description: "Descrição do formulário..."
    fields:
      - field_key: "campo_exemplo"
        label: "Rótulo do Campo"
        field_type: "text"
        is_required: true
        order_index: 1
```

`display_order` é obrigatório: um inteiro maior ou igual a 1 que define a posição do tipo em `GET /processes/templates`. Tipos com a mesma ordem saem pela `key`. O bootstrap confere a ordem de todos os arquivos antes de gravar qualquer um e para com erro que cita a `key` do arquivo sem ordem válida.

O módulo `core/bootstrap/templates.py` lê esses arquivos, registra as entidades `FormTemplate` e mapeia cada elemento da lista `fields` para instâncias de `FormField`. Campos que estão no banco e não estão no YAML são desativados, e as avaliações de IA deixam de apontar para eles.

O bootstrap roda a cada início da API e preserva o que o BraCVAM editou. O editor (`PUT /processes/templates/{key}/forms/{form_key}`) soma 1 à `version` do formulário a cada gravação. Quando a versão no banco é maior que a do YAML, o bootstrap não mexe no formulário nem na entrada dele na definição da versão do template. Para impor o YAML a um formulário editado, suba a `version` do formulário no YAML acima da versão do banco; a edição feita no editor se perde. Atividades que não declaram `form_template_key` (como a triagem e etapas sem formulário) criam execuções e tarefas diretamente, sem gerar `FormInstance`.

### 1.1 Acesso por atividade

O template não declara quem vê ou edita uma atividade. A matriz de acesso, em `src/pivma/core/access/access_matrix.yaml`, diz por chave de atividade quem acompanha, vê e edita, e vale para todos os processos na consulta seguinte ao deploy. Veja a página [Matriz de acesso](matriz-de-acesso.md) do manual.

- Toda atividade de template precisa de uma linha na matriz com a mesma `key`. Ao criar uma atividade, inclua a linha na mesma PR.
- Uma atividade com bloco `access` faz a carga falhar.
- `assigned_role` continua dizendo o cargo da tarefa (`Task.assigned_role`), sem dar acesso.

Na fase 1, `proposal_submission` declara `activity_type: "submission"` e `triage_evaluation` declara `activity_type: "triage"` (Spec 059). Todo `activity_type` usado num template precisa de handler em `core/services/__init__.py` (`ACTIVITY_HANDLERS`); sem ele, a aplicação não sobe.

A atividade `submission_return_review` (`activity_type: "return_review"`) existe na fase 1 de todos os templates. Ela não tem dependências nem formulário e nasce bloqueada; o motor a abre por evento, quando a IA ou a triagem devolvem a submissão ao proponente.

A fase 2 (`phase_2_role_assignment`) é igual nos cinco templates (os quatro oficiais e o temporário `05_test_short_form.yaml`): as oito atividades de atribuição de cargo (`activity_type: "role_assignment"`), a atividade `sample_definition` (`activity_type: "sample_definition"`, Spec 031), o plano estatístico `statistical_plan` e a homologação `structure_approval` (`activity_type: "structure_approval"`, Spec 042). As oito atribuições dependem só de `triage_evaluation`. Na matriz, só `bracvam` edita as de Patrocinador e Grupo Gestor; as outras seis, `bracvam` e `group_manager` (Spec 050). Quem edita a atribuição de um cargo designa, convida, revoga e conclui esse cargo. Na matriz, `bracvam` e `sample_selection_group` editam `sample_definition`, que depende de `assign_sample_selection_group` e `assign_participating_laboratory`. `statistical_plan` é uma atividade de formulário (`form_template_key: "statistical_plan_v1"`, com o plano em anexo obrigatório e um resumo opcional): só o `statistician` edita, e ela depende de `assign_statistician`. O formulário `statistical_plan_v1` aparece igual nos cinco arquivos. A homologação fecha a fase: `bracvam` e `group_manager` editam, e ela depende das dez atividades anteriores. Essas dependências são os pontos que o BraCVAM confere e pode reprovar; para auditar um ponto novo, declare a dependência. Ao mudar uma atividade da fase, mude nos cinco arquivos; `tests/integration/bootstrap/test_template_phase_2.py` compara as cópias.

A fase 3 (`phase_3_validation_execution`, Spec 040) também é igual nos cinco templates. `sample_receipt` (`activity_type: "sample_receipt"`) é executada por laboratório (`execution_scope: "per_laboratory"`), só o `participating_laboratory` edita e ela depende de `structure_approval`. `sample_receipt_resolution` (`activity_type: "sample_receipt_resolution"`) é do `sample_selection_group`, não tem dependências e nasce bloqueada: o motor a abre quando um laboratório registra um frasco fora de ordem. As duas últimas atividades fecham a bancada (Spec 055) e também são por laboratório, editadas só pelo `participating_laboratory`: `results_upload` (`activity_type: "results_upload"`) depende de `sample_receipt`, e `sample_disposal` (`activity_type: "sample_disposal"`) depende de `results_upload` e declara `custody: true`, por isso abre também para o laboratório dispensado na fase. `tests/integration/bootstrap/test_template_phase_3.py` compara as cópias.

A fase 4 (`phase_4_evaluation_conclusion`, Specs 056 e 057) também é igual nos cinco templates e tem três atividades de escopo de processo. `adhoc_evaluation` (`activity_type: "adhoc_evaluation"`) depende de `results_upload` e abre quando todos os laboratórios concluem o envio dos resultados. Na matriz, só o `adhoc_evaluator` edita, e `admin`, `bracvam`, `group_manager` e `study_manager` leem. `technical_consolidation` (`activity_type: "technical_consolidation"`) depende de `adhoc_evaluation`: só o `group_manager` edita, e `admin`, `bracvam` e `study_manager` leem. `final_deliberation` (`activity_type: "final_deliberation"`) depende de `technical_consolidation` e de `sample_disposal`: `bracvam` e `group_manager` editam, e `admin` e `study_manager` leem. `tests/integration/bootstrap/test_template_phase_4.py` compara as cópias.

A carga dos templates falha, indicando template e atividade, quando uma atividade não tem linha na matriz de acesso ou declara `access`. Uma atividade por laboratório precisa que a matriz dê a edição a `participating_laboratory`. Na inicialização, o bootstrap também confere as versões de template já salvas no banco, inclusive as de templates aposentados, e falha nomeando template, versão e atividade fora da matriz.

---

## 2. Estrutura do Objeto Formulário (`forms`)

Cada item da lista `forms` possui as seguintes propriedades:

| Propriedade | Tipo | Obrigatório | Descrição |
| :--- | :--- | :---: | :--- |
| `key` | `string` | **Sim** | Identificador único do formulário (máx. 64 caracteres). Usado em `form_template_key` nas atividades. |
| `name` | `string` | **Sim** | Nome amigável de exibição do formulário (máx. 255 caracteres). |
| `version` | `integer` | Não | Versão do formulário (padrão: `1`). |
| `description` | `string` | Não | Descrição de contexto e propósito do formulário. |
| `fields` | `list` | **Sim** | Lista de definições dos campos que compõem o formulário. |

---

## 3. Estrutura de Campos (`fields`)

Cada campo dentro da lista `fields` suporta as seguintes propriedades:

| Propriedade | Tipo | Padrão | Descrição |
| :--- | :--- | :---: | :--- |
| `field_key` | `string` | — | Identificador técnico único do campo dentro do formulário (máx. 64 caracteres, ex: `method_title`). |
| `label` | `string` | — | Rótulo/título visível exibido na interface para o usuário (máx. 255 caracteres). |
| `field_type` | `string` | `"text"` | Tipo de dado e de componente visual do campo (detalhes na Seção 4). |
| `is_required` | `boolean` | `false` | Se `true`, o campo torna-se obrigatório na submissão formal. |
| `order_index` | `integer` | `0` | Posição ordinal de ordenação do campo na tela. |
| `help_text` | `string` | `null` | Texto de auxílio/orientação explicativo ao lado ou abaixo do campo. |
| `section` | `string` | `null` | Nome da seção/agrupador visual (ex: `"Dados Básicos"`, `"Evidências"`). |
| `options` | `list` | `null` | Lista de opções (obrigatório para `field_type: "select"`). |
| `validation_rules` | `dict` | `null` | Regras técnicas de validação aplicadas pelo backend (detalhes na Seção 5). |
| `ai_evaluation_enabled` | `boolean` | `false` | Habilita a avaliação automatizada deste campo pela IA do BraCVAM. |
| `ai_context_instructions` | `string` | `null` | Diretrizes de contexto passadas para o prompt do avaliador de IA. |
| `ai_validation_rules` | `dict` | `null` | Regras estruturadas de triagem da IA (ex: `min_length`). |

---

## 4. Tipos de Campo Suportados (`field_type`)

O serviço de formulários do PIVMA (`pivma.core.services.processes.forms`) e o modelo `FormField` suportam os seguintes tipos:

| `field_type` | Componente UI Sugerido | Armazenamento no Banco (`FormValue`) | Descrição e Comportamento |
| :--- | :--- | :--- | :--- |
| `"text"` | `input[type="text"]` | `text_value` (`str`) | Linha única de texto curto (ex: títulos, identificadores, nomes). |
| `"textarea"` | `textarea` | `text_value` (`str`) | Bloco de texto longo / parágrafos (ex: justificativas científicas, resumos). |
| `"integer"` | `input[type="number"]` | `numeric_value` (`int`) | Número inteiro. Rejeita booleanos e pontos flutuantes. |
| `"float"` | `input[type="number"]` | `numeric_value` (`float`) | Número decimal de ponto flutuante. |
| `"boolean"` | `input[type="checkbox"]` / Switch | `boolean_value` (`bool`) | Booleano simples (`true` ou `false`). |
| `"date"` | `input[type="date"]` | `date_value` (`date`) | Data no formato ISO `YYYY-MM-DD`. Valida string ISO na API. |
| `"select"` | `select` / Dropdown | `json_value` ou `text_value` | Escolha de opção única a partir da lista fornecida em `options`. |
| `"file_upload"` | Upload / Anexo | `file_attachment_id` → `artifacts.id` | Anexo de arquivo (Spec 016). O binário **não** trafega no corpo JSON de rascunho/submissão: use as rotas dedicadas (ver Seção 5.2). Campos `file_upload` ficam **fora** da avaliação por IA. |

---

## 5. Regras de Validação Técnica (`validation_rules`)

O objeto `validation_rules` permite definir restrições validadas tanto na gravação de rascunho (`PUT /processes/{id}/activities/{activity}/form`) quanto na submissão final:

### 5.1 Campos Numéricos (`integer` e `float`)
- `min`: Valor numérico mínimo permitido.
- `max`: Valor numérico máximo permitido.

```yaml
- field_key: "expected_laboratories_count"
  label: "Estimativa de Laboratórios Participantes"
  field_type: "integer"
  is_required: false
  order_index: 4
  validation_rules:
    min: 1
    max: 50
```

### 5.2 Upload de Arquivos (`file_upload`)
- `allowed_extensions`: Lista de extensões permitidas (sem o ponto).
- `max_size_mb`: Tamanho limite do arquivo em Megabytes.

```yaml
- field_key: "study_protocol_file"
  label: "Protocolo Detalhado do Estudo (PDF)"
  field_type: "file_upload"
  is_required: true
  order_index: 5
  validation_rules:
    allowed_extensions: ["pdf"]
    max_size_mb: 25
```

Na ausência de `allowed_extensions`/`max_size_mb` no campo, valem os padrões do
sistema (`Settings.ATTACHMENT_DEFAULT_EXTENSIONS` = `pdf, docx, doc, png, jpg,
jpeg`; `Settings.ATTACHMENT_MAX_SIZE_MB` = 25). A validação é por extensão
declarada e tamanho — não há inspeção do conteúdo real nem antivírus nesta
entrega.

**Rotas de anexo** (Spec 016) — o proponente gere o arquivo enquanto o
formulário está em rascunho; após a submissão tudo fica imutável:

| Método | Rota | Efeito |
| :-- | :-- | :-- |
| `POST` | `/processes/{id}/activities/{activity_key}/form/fields/{field_key}/attachment` | Envia (multipart `file`) ou substitui o anexo do campo. Exige `Origin` confiável. |
| `GET` | mesma rota | Baixa o arquivo original (escopo de leitura do processo). |
| `DELETE` | mesma rota | Remove o anexo (só em rascunho). Exige `Origin` confiável. |

O `GET .../form` passa a expor, em cada campo `file_upload`, o objeto
`attachment` (nome, tamanho, tipo, `checksum_sha256`, `uploaded_at`) ou `null`.

### 5.3 Agrupamento Visual (`section`)
No YAML, declare a seção dentro de `validation_rules`. O bootstrap não grava `section` como chave de primeiro nível; essa forma vale só no corpo do editor (`PUT /processes/templates/{key}/forms/{form_key}`):
```yaml
validation_rules:
  section: "Documentação de Suporte"
```

---

## 6. Configuração de Opções (`options` para `select`)

Para campos do tipo `select`, as opções são definidas sob a chave `options`.

### Formato Recomendado: Lista de Objetos `value` / `label`
```yaml
- field_key: "endpoint_target"
  label: "Desfecho / Toxicidade Avaliada"
  field_type: "select"
  is_required: true
  order_index: 2
  options:
    - value: "ocular_irritation"
      label: "Irritação / Corrosão Ocular"
    - value: "skin_sensitization"
      label: "Sensibilização Cutânea"
    - value: "phototoxicity"
      label: "Fototoxicidade"
    - value: "acute_toxicity"
      label: "Toxicidade Aguda"
```

> **Nota:** A validação do backend verifica se o valor submetido confere exatamente com um dos `value` configurados.

---

## 7. Integração com Pré-Avaliação por IA (`ai_*`)

O PIVMA integra um pipeline de pré-avaliação automatizada por Inteligência Artificial para apoiar a triagem do BraCVAM. Campos de texto e justificativa podem acionar esse pipeline configurando as três chaves:

- `ai_evaluation_enabled`: Ativa (`true`) ou desativa (`false`) a avaliação por IA para o campo.
- `ai_context_instructions`: String contendo o direcionamento específico e critérios de qualidade que a IA deve buscar na resposta.
- `ai_validation_rules`: Dicionário com regras prévias (ex: `min_length` para exigir um mínimo de caracteres antes de submeter ao LLM).

```yaml
- field_key: "scientific_justification"
  label: "Justificativa Científica e Mecanística"
  field_type: "textarea"
  is_required: true
  order_index: 3
  ai_evaluation_enabled: true
  ai_context_instructions: "Avaliar se a justificativa descreve claramente o mecanismo biológico, relevância científica e alinhamento com métodos alternativos 3R."
  ai_validation_rules:
    min_length: 50
```

---

## 8. Exemplo Completo de Formulário

Abaixo um exemplo prático contendo campos de diversos tipos e configurações:

```yaml
forms:
  - key: "submission_exemplo_v1"
    name: "Formulário de Submissão Completo"
    version: 1
    description: "Exemplo abrangente de todos os recursos de sintaxe disponíveis para formulários."
    fields:
      # Campo de texto curto obrigatório
      - field_key: "method_title"
        label: "Título da Proposta"
        field_type: "text"
        is_required: true
        order_index: 1
        help_text: "Informe o título formal do método alternativo proposto."

      # Campo de seleção única
      - field_key: "regulatory_category"
        label: "Categoria Regulatória"
        field_type: "select"
        is_required: true
        order_index: 2
        options:
          - value: "cosmetics"
            label: "Cosméticos e Higiene Pessoal"
          - value: "pesticides"
            label: "Agrotóxicos e Afins"
          - value: "pharmaceuticals"
            label: "Medicamentos e Fármacos"

      # Campo de texto longo com avaliação por IA
      - field_key: "scientific_rationale"
        label: "Fundamentação Científica"
        field_type: "textarea"
        is_required: true
        order_index: 3
        validation_rules:
          section: "Justificativa Técnica"
        ai_evaluation_enabled: true
        ai_context_instructions: "Verificar consistência com os princípios 3R e viabilidade biológica."
        ai_validation_rules:
          min_length: 100

      # Campo numérico inteiro com faixa de valores
      - field_key: "collaborating_labs"
        label: "Número de Laboratórios Parceiros"
        field_type: "integer"
        is_required: false
        order_index: 4
        validation_rules:
          min: 1
          max: 20

      # Campo de data no formato ISO
      - field_key: "expected_completion_date"
        label: "Data Prevista de Conclusão dos Ensaios"
        field_type: "date"
        is_required: false
        order_index: 5

      # Campo booleano (checkbox)
      - field_key: "has_preliminary_glp_data"
        label: "Os ensaios preliminares seguiram Boas Práticas de Laboratório (BPL)?"
        field_type: "boolean"
        is_required: false
        order_index: 6

      # Campo de upload de documento em PDF
      - field_key: "dossier_pdf"
        label: "Dossiê Preliminar (PDF)"
        field_type: "file_upload"
        is_required: true
        order_index: 7
        validation_rules:
          section: "Anexos e Documentação"
          allowed_extensions: ["pdf"]
          max_size_mb: 50
```

---

## 9. Como Aplicar as Alterações

1. Edite ou adicione o arquivo `.yaml` desejado na pasta `src/pivma/core/bootstrap/data/templates/`.
2. Execute o script de bootstrap para sincronizar o banco de dados:
   ```bash
   poetry run python -m pivma.core.bootstrap.templates
   ```
   *(Ou execute através do container ou suite de migrações correspondente).*
3. Um formulário que o BraCVAM editou só recebe a mudança se a `version` dele no YAML passar a do banco (seção 1).
4. Os formulários atualizados estarão imediatamente disponíveis nas APIs de processo e no endpoint `GET /processes/{id}/activities/{activity_key}/form`.
