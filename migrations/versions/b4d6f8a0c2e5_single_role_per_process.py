"""One active role per person in each process (Spec 052).

`uq_assignments_active` now covers (process, user) instead of (process,
user, role), with the same active filter. A base where someone already holds
more than one active role in the same process makes the upgrade fail with
the list of conflicts (ids and role keys only); nothing is revoked or
deleted, and the schema stays as it was.

Revision ID: b4d6f8a0c2e5
Revises: f3b5d7e9a1c4
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'b4d6f8a0c2e5'
down_revision: str | Sequence[str] | None = 'f3b5d7e9a1c4'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEX = 'uq_assignments_active'
ACTIVE = sa.text('revoked_at IS NULL AND deleted_at IS NULL')


def _recreate_index(*columns: str) -> None:
    op.drop_index(INDEX, table_name='assignments')
    op.create_index(
        INDEX,
        'assignments',
        list(columns),
        unique=True,
        postgresql_where=ACTIVE,
    )


def upgrade() -> None:
    conflicts = op.get_bind().execute(
        sa.text(
            'SELECT process_instance_id, user_id, '
            'array_agg(role_key ORDER BY role_key) AS roles '
            'FROM assignments '
            'WHERE revoked_at IS NULL AND deleted_at IS NULL '
            'GROUP BY process_instance_id, user_id HAVING count(*) > 1 '
            'ORDER BY process_instance_id, user_id'
        )
    ).all()
    if conflicts:
        lines = '\n'.join(
            f'process={row.process_instance_id} user={row.user_id} '
            f'roles={",".join(row.roles)}'
            for row in conflicts
        )
        raise RuntimeError(
            'Designações ativas acumuladas no mesmo processo; '
            f'resolva antes de migrar:\n{lines}'
        )
    _recreate_index('process_instance_id', 'user_id')


def downgrade() -> None:
    _recreate_index('process_instance_id', 'user_id', 'role_key')
