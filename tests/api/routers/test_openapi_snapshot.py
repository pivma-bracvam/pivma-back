"""Spec 059, US1 - o contrato com o frontend não muda na reestruturação.

O snapshot só é regravado quando a mudança do contrato foi decidida (ver
`specs/059-internal-restructure/contracts/api-contract.md`).
"""

import json
from difflib import unified_diff
from pathlib import Path

from pivma.app import app

SNAPSHOT = Path(__file__).parent / 'data' / 'openapi-snapshot.json'


def test_openapi_matches_the_snapshot(tmp_path):
    current = (
        json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True)
        + '\n'
    )
    generated = tmp_path / 'openapi.json'
    generated.write_text(current, encoding='utf-8')

    diff = '\n'.join(
        unified_diff(
            SNAPSHOT.read_text(encoding='utf-8').splitlines(),
            current.splitlines(),
            'snapshot',
            'atual',
            lineterm='',
        )
    )

    assert not diff, (
        f'O OpenAPI mudou:\n{diff}\n'
        f'Se a mudança foi decidida, copie {generated} para {SNAPSHOT}.'
    )
