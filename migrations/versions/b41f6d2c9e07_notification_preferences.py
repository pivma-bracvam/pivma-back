"""Preferências de notificação por categoria (Spec 058).

Revision ID: b41f6d2c9e07
Revises: 7c2e5a91d4b8
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'b41f6d2c9e07'
down_revision: str | Sequence[str] | None = '7c2e5a91d4b8'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = 'notification_preferences'


def _user_fk(column: str, *, nullable: bool = True) -> sa.Column:
    return sa.Column(
        column,
        sa.UUID(),
        sa.ForeignKey('users.id', name=f'fk_{TABLE}_{column}'),
        nullable=nullable,
    )


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column('id', sa.UUID(), primary_key=True),
        _user_fk('user_id', nullable=False),
        sa.Column('category', sa.String(16), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column(
            'created_at',
            sa.DateTime(),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.Column('deleted_at', sa.DateTime(), nullable=True),
        _user_fk('created_by'),
        _user_fk('updated_by'),
        _user_fk('deleted_by'),
        sa.CheckConstraint(
            "category IN ('tasks', 'progress', 'bench')",
            name=f'ck_{TABLE}_category',
        ),
    )
    op.create_index(
        f'uq_{TABLE}_active',
        TABLE,
        ['user_id', 'category'],
        unique=True,
        postgresql_where=sa.text('deleted_at IS NULL'),
    )


def downgrade() -> None:
    op.drop_table(TABLE)
