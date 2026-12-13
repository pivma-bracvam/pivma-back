"""Hooks do MkDocs: páginas geradas do código.

- `referencia/rotas.md`: o marcador `<!-- ROTAS -->` vira uma tabela por
  grupo, a partir do OpenAPI da aplicação.
- `referencia/matriz-de-acesso.md`: o marcador `<!-- MATRIZ -->` vira as
  tabelas da matriz de acesso em vigor (Spec 051).

Assim as páginas nunca divergem do código.
"""

import os
from collections import defaultdict
from pathlib import Path

MARKER = '<!-- ROTAS -->'
MATRIX_MARKER = '<!-- MATRIZ -->'
# As fases e os nomes das atividades vêm do template 1: os cinco templates
# têm as mesmas atividades.
PHASES_TEMPLATE = (
    Path(__file__).parents[1]
    / 'src/pivma/core/bootstrap/data/templates/01_pre_validated_method.yaml'
)

# Importar a aplicação valida `Settings`; o build não acessa o banco.
os.environ.setdefault(
    'DATABASE_URL', 'postgresql+psycopg://docs:docs@localhost:5432/docs'
)
os.environ.setdefault('JWT_SECRET_KEY', 'docs-build-' + 'x' * 32)
os.environ.setdefault('AUTH_ALLOWED_ORIGINS', '["http://localhost:3000"]')

GROUPS = {
    'auth': 'Sessão e conta',
    'users': 'Usuários',
    'rbac': 'Perfis e permissões',
    'institutional': 'Catálogo institucional',
    'Processes': 'Processos',
    'Forms': 'Formulários',
    'Triage': 'Triagem',
    'Return Review': 'Revisão do retorno',
    'AI Pre-Evaluation': 'Pré-avaliação por IA',
    'AI Evaluations': 'Configuração da IA',
    'Process Participants': 'Participantes e convites',
    'Role Assignment Invites': 'Aceite de convite',
    'Tasks': 'Tarefas',
    'Alerts': 'Alerts',
    'Samples': 'Amostras cegas',
    'Structure Approval': 'Homologação da estrutura',
    'collection-templates': 'Templates de coleta',
    'Laboratory Runs': 'Execução por laboratório',
}


def _routes_markdown() -> str:
    from pivma.app import app  # noqa: PLC0415

    grouped = defaultdict(list)
    for path, operations in app.openapi()['paths'].items():
        for method, operation in operations.items():
            tags = operation.get('tags') or []
            if not tags:
                continue
            success = sorted(
                code
                for code in operation.get('responses', {})
                if code.startswith('2')
            )
            grouped[tags[0]].append((
                path,
                method.upper(),
                operation.get('summary', ''),
                ', '.join(success),
            ))

    lines = []
    for tag, title in GROUPS.items():
        if tag not in grouped:
            continue
        lines += [
            f'## {title}',
            '',
            '| Método | Rota | Operação | Sucesso |',
            '|---|---|---|---|',
        ]
        for path, method, summary, success in grouped.pop(tag):
            lines.append(f'| `{method}` | `{path}` | {summary} | {success} |')
        lines.append('')
    for tag, routes in grouped.items():
        lines += [f'## {tag}', '', '| Método | Rota | Operação | Sucesso |']
        lines.append('|---|---|---|---|')
        for path, method, summary, success in routes:
            lines.append(f'| `{method}` | `{path}` | {summary} | {success} |')
        lines.append('')
    return '\n'.join(lines)


def _cargo_list(cargos, everyone) -> str:
    if cargos == everyone:
        return 'todos'
    return ', '.join(f'`{cargo}`' for cargo in sorted(cargos)) or '—'


def _matrix_markdown() -> str:
    from pivma.core.access.access_matrix import (  # noqa: PLC0415
        ACTIVITY_CARGOS,
        LEVELS,
        current_access_matrix,
    )
    from pivma.core.bootstrap.templates import (  # noqa: PLC0415
        load_yaml_template,
    )

    matrix = current_access_matrix()
    level_names = {'track': 'acompanha', 'view': 'vê', 'edit': 'edita'}

    def row(key: str, name: str) -> str:
        everywhere = matrix.all_laboratories[key]
        scope = (
            '; '.join(
                f'{level_names[level]}: '
                f'{_cargo_list(everywhere[level], ACTIVITY_CARGOS)}'
                for level in LEVELS
            )
            if any(everywhere.values())
            else '—'
        )
        cells = [f'{name} (`{key}`)'] + [
            _cargo_list(matrix.roles(key, level), ACTIVITY_CARGOS)
            for level in LEVELS
        ]
        return f'| {" | ".join(cells)} | {scope} |'

    header = [
        '| Atividade | Acompanha | Vê | Edita | Todos os laboratórios |',
        '|---|---|---|---|---|',
    ]
    lines = [f'Versão da matriz: **{matrix.version}**.', '']
    listed = set()
    for phase in load_yaml_template(PHASES_TEMPLATE)['phases']:
        activities = [
            a for a in phase['activities'] if a['key'] in matrix.grants
        ]
        lines += [f'### {phase["name"]}', '', *header]
        for activity in activities:
            lines.append(row(activity['key'], activity['name']))
            listed.add(activity['key'])
        lines.append('')
    others = sorted(matrix.grants.keys() - listed)
    if others:
        lines += ['### Outras atividades', '', *header]
        lines += [row(key, key) for key in others]
        lines.append('')
    lines += [
        '## Quem identifica quem',
        '',
        '| Cargo | Identifica |',
        '|---|---|',
    ]
    for cargo in sorted(matrix.identifies):
        identified = (
            'todos'
            if cargo in matrix.identifies_all
            else _cargo_list(matrix.identifies[cargo], ACTIVITY_CARGOS)
        )
        lines.append(f'| `{cargo}` | {identified} |')
    lines += [
        '',
        'Isolados por laboratório: '
        f'{_cargo_list(matrix.laboratory_isolated_roles, ACTIVITY_CARGOS)}.',
        f'Revisão cega: {_cargo_list(matrix.blind_roles, ACTIVITY_CARGOS)}.',
        '',
    ]
    return '\n'.join(lines)


def on_page_markdown(markdown, page, **kwargs):
    if MARKER in markdown:
        return markdown.replace(MARKER, _routes_markdown())
    if MATRIX_MARKER in markdown:
        return markdown.replace(MATRIX_MARKER, _matrix_markdown())
    return markdown
