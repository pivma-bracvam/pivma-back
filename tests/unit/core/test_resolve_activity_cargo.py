"""Spec 029 - guarda da validação de cargo de atividade (US2, cenário 3).

A Spec 029 edita o docstring de `_resolve_activity_cargo`; estes testes
garantem que a validação de `assigned_role` do template não muda.
"""

import pytest

from pivma.core.errors import (
    ValidationError,
)
from pivma.core.workflow.definition import resolve_activity_cargo


def test_unknown_assigned_role_raises_validation_error():
    with pytest.raises(ValidationError, match='Cargo de atividade inválido'):
        resolve_activity_cargo({'assigned_role': 'cargo_inexistente'})


def test_missing_assigned_role_defaults_to_proponent():
    assert resolve_activity_cargo({}) == 'proponent'


def test_global_cargo_is_accepted():
    assert resolve_activity_cargo({'assigned_role': 'bracvam'}) == 'bracvam'
