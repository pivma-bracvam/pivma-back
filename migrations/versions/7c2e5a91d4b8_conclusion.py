"""Consolidação técnica e deliberação final (Spec 057).

Revision ID: 7c2e5a91d4b8
Revises: 64e10c070af7
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '7c2e5a91d4b8'
down_revision: str | Sequence[str] | None = '64e10c070af7'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTIVE_ONLY = sa.text('deleted_at IS NULL')


def _audit_columns(table: str) -> list[sa.Column]:
    return [
        sa.Column(
            'created_at',
            sa.DateTime(),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.Column('deleted_at', sa.DateTime(), nullable=True),
        *(
            sa.Column(
                column,
                sa.UUID(),
                sa.ForeignKey('users.id', name=f'fk_{table}_{column}'),
                nullable=True,
            )
            for column in ('created_by', 'updated_by', 'deleted_by')
        ),
    ]


def _fk(table: str, column: str, target: str, **kwargs) -> sa.Column:
    return sa.Column(
        column,
        sa.UUID(),
        sa.ForeignKey(target, name=f'fk_{table}_{column}'),
        **kwargs,
    )


def upgrade() -> None:
    table = 'technical_consolidations'
    op.create_table(
        table,
        sa.Column('id', sa.UUID(), primary_key=True),
        _fk(table, 'process_instance_id', 'process_instances.id',
            nullable=False),
        _fk(table, 'activity_run_id', 'activity_runs.id', nullable=False),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('divergences', sa.Text(), nullable=True),
        sa.Column('limitations', sa.Text(), nullable=True),
        sa.Column('complementary_requests', sa.Text(), nullable=True),
        sa.Column('submitted_at', sa.DateTime(), nullable=True),
        *_audit_columns(table),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'SUBMITTED')",
            name='ck_technical_consolidations_status',
        ),
        sa.CheckConstraint(
            "status <> 'SUBMITTED' OR (divergences IS NOT NULL AND "
            'limitations IS NOT NULL AND submitted_at IS NOT NULL)',
            name='ck_technical_consolidations_submitted_complete',
        ),
    )
    op.create_index(
        'uq_technical_consolidations_run_active',
        table,
        ['activity_run_id'],
        unique=True,
        postgresql_where=ACTIVE_ONLY,
    )

    table = 'clarification_requests'
    op.create_table(
        table,
        sa.Column('id', sa.UUID(), primary_key=True),
        _fk(table, 'process_instance_id', 'process_instances.id',
            nullable=False),
        _fk(table, 'activity_run_id', 'activity_runs.id', nullable=False),
        _fk(table, 'recipient_user_id', 'users.id', nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('answer', sa.Text(), nullable=True),
        sa.Column('answered_at', sa.DateTime(), nullable=True),
        *_audit_columns(table),
        sa.CheckConstraint(
            '(answer IS NULL) = (answered_at IS NULL)',
            name='ck_clarification_requests_answer_complete',
        ),
    )
    op.create_index(
        'ix_clarification_requests_process_created',
        table,
        ['process_instance_id', 'created_at'],
    )

    table = 'final_deliberations'
    op.create_table(
        table,
        sa.Column('id', sa.UUID(), primary_key=True),
        _fk(table, 'process_instance_id', 'process_instances.id',
            nullable=False),
        _fk(table, 'activity_run_id', 'activity_runs.id', nullable=False),
        sa.Column('verdict', sa.String(32), nullable=False),
        sa.Column('justification', sa.Text(), nullable=False),
        sa.Column('recommendations', sa.Text(), nullable=False),
        _fk(table, 'report_artifact_id', 'artifacts.id', nullable=False),
        _fk(table, 'decided_by', 'users.id', nullable=False),
        sa.Column('decided_at', sa.DateTime(), nullable=False),
        sa.Column(
            'is_public',
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        *_audit_columns(table),
        sa.CheckConstraint(
            "verdict IN ('validated', 'validated_with_restrictions', "
            "'not_validated')",
            name='ck_final_deliberations_verdict',
        ),
    )
    op.create_index(
        'uq_final_deliberations_process_active',
        table,
        ['process_instance_id'],
        unique=True,
        postgresql_where=ACTIVE_ONLY,
    )


def downgrade() -> None:
    op.drop_table('final_deliberations')
    op.drop_table('clarification_requests')
    op.drop_table('technical_consolidations')
