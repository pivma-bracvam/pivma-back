"""Negação por padrão na carga dos templates (Spec 051, US3, FR-010).

A carga recusa atividade sem linha na matriz e bloco `access`; a
inicialização recusa versão salva com atividade fora da matriz, salvo se a
versão foi excluída.
"""

from datetime import UTC, datetime

import pytest

from pivma.bootstrap_process_templates import (
    bootstrap_all_templates,
    sync_template_from_dict,
)
from pivma.core.process_engine import ValidationError
from tests.factories.access_matrix_factory import (
    new_activity_row,
    template_with_new_activity,
)


@pytest.mark.asyncio
async def test_load_refuses_activity_outside_the_matrix(session):
    with pytest.raises(ValidationError) as error:
        await sync_template_from_dict(session, template_with_new_activity())

    assert str(error.value) == (
        "Template 'piloto_matriz': atividade 'atividade_nova' fora da matriz "
        'de acesso.'
    )


@pytest.mark.asyncio
async def test_load_refuses_access_block(session, use_access_matrix):
    use_access_matrix(new_activity_row)
    data = template_with_new_activity(access={'edit': ['proponent']})

    with pytest.raises(ValidationError) as error:
        await sync_template_from_dict(session, data)

    assert str(error.value) == (
        "Template 'piloto_matriz': atividade 'atividade_nova' declara "
        "'access'; as concessões ficam na matriz de acesso."
    )


async def _saved_then_dropped_from_matrix(session, use_access_matrix):
    """A versão é salva com a linha na matriz; depois a linha sai."""
    use_access_matrix(new_activity_row)
    _, version, _ = await sync_template_from_dict(
        session, template_with_new_activity()
    )
    use_access_matrix(lambda raw: None)
    return version


@pytest.mark.asyncio
async def test_startup_refuses_saved_version_outside_the_matrix(
    session, use_access_matrix
):
    await _saved_then_dropped_from_matrix(session, use_access_matrix)

    with pytest.raises(ValidationError) as error:
        await bootstrap_all_templates(session)

    assert str(error.value) == (
        "Template 'piloto_matriz' v1: atividade 'atividade_nova' fora da "
        'matriz de acesso.'
    )


@pytest.mark.asyncio
async def test_startup_ignores_deleted_version_outside_the_matrix(
    session, use_access_matrix
):
    version = await _saved_then_dropped_from_matrix(session, use_access_matrix)
    version.deleted_at = datetime.now(UTC)
    await session.commit()

    await bootstrap_all_templates(session)
