"""Ad hoc committee evaluation (Spec 056, issue #32).

Creates ``blind_labels`` (blind number of a laboratory or substance in a
process) and ``adhoc_opinions`` (one opinion per evaluator per
``adhoc_evaluation`` run). No existing table changes.

Revision ID: 64e10c070af7
Revises: 1843c029a03e
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '64e10c070af7'
down_revision: str | Sequence[str] | None = '1843c029a03e'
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
    table = 'blind_labels'
    op.create_table(
        table,
        sa.Column('id', sa.UUID(), primary_key=True),
        _fk(table, 'process_instance_id', 'process_instances.id',
            nullable=False),
        sa.Column('subject_type', sa.String(16), nullable=False),
        sa.Column('subject_id', sa.UUID(), nullable=False),
        sa.Column('number', sa.Integer(), nullable=False),
        *_audit_columns(table),
        sa.CheckConstraint(
            "subject_type IN ('laboratory', 'substance')",
            name='ck_blind_labels_subject_type',
        ),
        sa.CheckConstraint('number >= 1', name='ck_blind_labels_number'),
    )
    op.create_index(
        'uq_blind_labels_subject_active',
        table,
        ['process_instance_id', 'subject_type', 'subject_id'],
        unique=True,
        postgresql_where=ACTIVE_ONLY,
    )
    op.create_index(
        'uq_blind_labels_number_active',
        table,
        ['process_instance_id', 'subject_type', 'number'],
        unique=True,
        postgresql_where=ACTIVE_ONLY,
    )

    table = 'adhoc_opinions'
    op.create_table(
        table,
        sa.Column('id', sa.UUID(), primary_key=True),
        _fk(table, 'process_instance_id', 'process_instances.id',
            nullable=False),
        _fk(table, 'activity_run_id', 'activity_runs.id', nullable=False),
        _fk(table, 'evaluator_user_id', 'users.id', nullable=False),
        sa.Column('evaluator_number', sa.Integer(), nullable=True),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('classification', sa.String(32), nullable=True),
        sa.Column('justification', sa.Text(), nullable=True),
        _fk(table, 'pdf_artifact_id', 'artifacts.id', nullable=True),
        sa.Column('submitted_at', sa.DateTime(), nullable=True),
        *_audit_columns(table),
        sa.CheckConstraint(
            'evaluator_number >= 1',
            name='ck_adhoc_opinions_evaluator_number',
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'SUBMITTED')",
            name='ck_adhoc_opinions_status',
        ),
        sa.CheckConstraint(
            'classification IS NULL OR classification IN '
            "('favorable', 'unfavorable', 'needs_adjustments')",
            name='ck_adhoc_opinions_classification',
        ),
        sa.CheckConstraint(
            'justification IS NULL OR char_length(justification) <= 20000',
            name='ck_adhoc_opinions_justification_length',
        ),
        sa.CheckConstraint(
            "status <> 'SUBMITTED' OR (classification IS NOT NULL AND "
            'justification IS NOT NULL AND submitted_at IS NOT NULL)',
            name='ck_adhoc_opinions_submitted_complete',
        ),
    )
    op.create_index(
        'uq_adhoc_opinions_run_evaluator_active',
        table,
        ['activity_run_id', 'evaluator_user_id'],
        unique=True,
        postgresql_where=ACTIVE_ONLY,
    )
    op.create_index(
        'uq_adhoc_opinions_run_number_active',
        table,
        ['activity_run_id', 'evaluator_number'],
        unique=True,
        postgresql_where=ACTIVE_ONLY,
    )


def downgrade() -> None:
    op.drop_table('adhoc_opinions')
    op.drop_table('blind_labels')
