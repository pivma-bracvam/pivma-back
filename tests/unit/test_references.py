"""Spec 053 - referências de auditoria montadas de um mapa já carregado."""

from uuid import uuid4

from pivma.core.references import audit_user_refs
from pivma.core.schemas.common import UserRef


def test_audit_user_refs_maps_each_named_id():
    author = UserRef(id=uuid4(), username='ana', full_name='Ana')
    refs = {author.id: author}

    result = audit_user_refs(
        refs, created_by=author.id, updated_by=None, deleted_by=uuid4()
    )

    assert result == {
        'created_by_user': author,
        'updated_by_user': None,
        'deleted_by_user': None,
    }
