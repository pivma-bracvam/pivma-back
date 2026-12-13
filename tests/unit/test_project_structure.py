"""Spec 059, US2 - camadas e pacotes de `src/pivma/`."""

import ast
from pathlib import Path

ROOT = Path(__file__).parents[2] / 'src' / 'pivma'
LAYERS = ('api', 'core', 'infra')
# Saem daqui conforme a Spec 059 os migra; a lista termina vazia.
NOT_MIGRATED_YET = {
    'access_matrix.yaml',
    'bootstrap_demo_accounts.py',
    'bootstrap_process_templates.py',
    'bootstrap_rbac.py',
    'bootstrap_system.py',
    'demo_accounts.yaml',
    'schemas.py',
    'templates_data',
}


def _imported_modules(path: Path) -> set[str]:
    modules = set()
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
            modules.update(
                f'{node.module}.{alias.name}' for alias in node.names
            )
    return modules


def test_first_level_has_only_the_layers_and_app():
    found = {
        path.name for path in ROOT.iterdir() if path.name != '__pycache__'
    }

    assert found == {'__init__.py', 'app.py', *LAYERS, *NOT_MIGRATED_YET}


def test_infra_does_not_import_upper_layers():
    files = list((ROOT / 'infra').rglob('*.py'))
    assert files, 'src/pivma/infra/ não existe'

    violations = {
        f'{path.relative_to(ROOT)} -> {module}'
        for path in files
        for module in _imported_modules(path)
        if module.startswith(('pivma.core', 'pivma.api'))
    }

    assert violations == set()


def test_every_package_of_a_layer_has_init():
    """Sem `__init__.py`, o `import-linter` ignora o diretório sem avisar."""
    missing = {
        str(path.parent.relative_to(ROOT))
        for layer in LAYERS
        for path in (ROOT / layer).rglob('*.py')
        if not (path.parent / '__init__.py').exists()
    }

    assert missing == set()
