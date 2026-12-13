"""Spec 059, US2 - camadas e pacotes de `src/pivma/`."""

import ast
from pathlib import Path

ROOT = Path(__file__).parents[2] / 'src' / 'pivma'
LAYERS = ('api', 'core', 'infra')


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

    assert found == {'__init__.py', 'app.py', *LAYERS}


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


GROUPS = {
    'accounts',
    'catalog',
    'notifications',
    'processes',
    'submission',
    'governance',
    'samples',
    'execution',
    'conclusion',
}
# Nenhum router consulta o banco: as consultas ficam nos serviços (Spec
# 059, T059a).
ROUTERS_WITH_QUERIES: set[str] = set()


def _packages(path: Path) -> set[str]:
    return {
        child.name
        for child in path.iterdir()
        if child.is_dir() and (child / '__init__.py').exists()
    }


def test_every_group_exists_in_routers_services_and_schemas():
    schemas = {path.stem for path in (ROOT / 'core' / 'schemas').glob('*.py')}

    assert _packages(ROOT / 'api' / 'routers') == GROUPS
    assert _packages(ROOT / 'core' / 'services') == GROUPS
    assert schemas == GROUPS | {'__init__', 'common'}


def test_routers_do_not_query_the_database():
    routers = ROOT / 'api' / 'routers'
    querying = {
        str(path.relative_to(routers))
        for path in routers.rglob('*.py')
        if any(
            call in path.read_text(encoding='utf-8')
            for call in ('select(', 'session.execute')
        )
    }

    assert querying == ROUTERS_WITH_QUERIES


MAX_LINES = 1500


def test_no_file_passes_the_line_limit():
    """SC-005: arquivo grande demais esconde a mistura de assuntos."""
    too_long = {
        str(path.relative_to(ROOT)): length
        for path in ROOT.rglob('*.py')
        if (length := len(path.read_text(encoding='utf-8').splitlines()))
        > MAX_LINES
    }

    assert too_long == {}


def test_no_module_imports_a_private_name_from_another():
    """FR-013. O `PLC2701` do ruff ignora imports dentro do mesmo pacote
    de topo, então não pega `from pivma.x import _nome`."""
    violations = {
        f'{path.relative_to(ROOT)} -> {node.module}.{alias.name}'
        for path in ROOT.rglob('*.py')
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8')))
        if isinstance(node, ast.ImportFrom)
        and (node.level or (node.module or '').startswith('pivma'))
        for alias in node.names
        if alias.name.startswith('_') and not alias.name.startswith('__')
    }

    assert violations == set()
