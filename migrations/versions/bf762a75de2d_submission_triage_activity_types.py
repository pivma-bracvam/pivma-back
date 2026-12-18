"""Tipos próprios para a submissão e a triagem (Spec 059, M1).

Os processos existentes passam de `form` para `submission` e `triage`
nas duas atividades da fase 1. O motor escolhe o handler pelo tipo da
instância, sem olhar a chave.

Revision ID: bf762a75de2d
Revises: b41f6d2c9e07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'bf762a75de2d'
down_revision: str | Sequence[str] | None = 'b41f6d2c9e07'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TYPES = (
    ('proposal_submission', 'submission'),
    ('triage_evaluation', 'triage'),
)
UPDATE = sa.text(
    'UPDATE activity_instances SET activity_type = :new '
    'WHERE key = :key AND activity_type = :old'
)


def upgrade() -> None:
    for key, activity_type in TYPES:
        op.execute(UPDATE.bindparams(key=key, old='form', new=activity_type))


def downgrade() -> None:
    for key, activity_type in TYPES:
        op.execute(UPDATE.bindparams(key=key, old=activity_type, new='form'))
