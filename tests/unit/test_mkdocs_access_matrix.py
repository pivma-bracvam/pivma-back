"""A página do manual sai da matriz de acesso (Spec 051, US4).

Jornada (exceção ao princípio V registrada no plano: o ator é a equipe
gerando o manual, sem rota da API):

1. A equipe gera a página da matriz em vigor e lê as tabelas por fase, a
   identidade e a versão.
2. A equipe troca uma célula da matriz e gera a página de novo: a célula
   nova aparece, sem edição manual.
3. A matriz volta ao original, e a página volta junto.
"""

import importlib.util
from pathlib import Path

HOOKS = Path(__file__).parents[2] / 'scripts/mkdocs_hooks.py'
PAGE = '# Matriz\n\n<!-- MATRIZ -->\n'


def _hooks():
    spec = importlib.util.spec_from_file_location('mkdocs_hooks', HOOKS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _render():
    return _hooks().on_page_markdown(PAGE, page=None)


def _row(page, activity_key):
    [row] = [line for line in page.splitlines() if f'`{activity_key}`' in line]
    return row


def test_pagina_tem_uma_tabela_por_fase_a_identidade_e_a_versao():
    page = _render()

    assert '<!-- MATRIZ -->' not in page
    assert 'Versão da matriz: **3**.' in page  # versão da Spec 056
    for phase in ('Fase 1: Submissão e Triagem', 'Execução da Validação'):
        assert any(phase in line for line in page.splitlines()), phase
    assert _row(page, 'triage_evaluation') == (
        '| Triagem e Decisão BraCVAM (`triage_evaluation`) | todos '
        '| `admin`, `bracvam`, `proponent` | `bracvam` | — |'
    )
    assert _row(page, 'sample_receipt').endswith(
        '| acompanha: `admin`, `bracvam`, `group_manager`, `sponsor`, '
        '`study_manager`; vê: `admin`, `bracvam`; edita: — |'
    )
    blind = '`group_manager`, `sponsor`, `study_manager`'
    assert f'| `adhoc_evaluator` | {blind} |' in page
    assert '| `sponsor` | todos |' in page


def test_pagina_acompanha_a_troca_de_uma_celula(use_access_matrix):
    original = _row(_render(), 'statistical_plan')

    use_access_matrix(
        lambda raw: raw['activities']['statistical_plan']['view'].append(
            'sponsor'
        )
    )
    changed = _row(_render(), 'statistical_plan')
    use_access_matrix(lambda raw: None)
    restored = _row(_render(), 'statistical_plan')

    assert '`sponsor`' not in original.split('|')[3]
    assert '`sponsor`' in changed.split('|')[3]
    assert restored == original
