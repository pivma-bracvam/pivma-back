"""Bench closure: results and sample disposal (Spec 055, issues #30 and #31).

Creates ``laboratory_result_submissions`` (one per ``results_upload`` run),
``sample_disposals`` (one per ``sample_disposal`` run) and
``sample_disposal_items`` (one per vial). No existing table changes.

Revision ID: 1843c029a03e
Revises: b4d6f8a0c2e5
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = '1843c029a03e'
down_revision: str | Sequence[str] | None = 'b4d6f8a0c2e5'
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
    table = 'laboratory_result_submissions'
    op.create_table(
        table,
        sa.Column('id', sa.UUID(), primary_key=True),
        _fk(table, 'process_instance_id', 'process_instances.id',
            nullable=False),
        _fk(table, 'activity_run_id', 'activity_runs.id', nullable=False),
        _fk(table, 'laboratory_id', 'laboratories.id', nullable=False),
        _fk(table, 'artifact_id', 'artifacts.id', nullable=False),
        sa.Column('file_format', sa.String(8), nullable=False),
        sa.Column('row_count', sa.Integer(), nullable=False),
        sa.Column('error_count', sa.Integer(), nullable=False),
        sa.Column('rows', JSONB(), nullable=False),
        sa.Column('errors', JSONB(), nullable=False),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('submitted_at', sa.DateTime(), nullable=True),
        _fk(table, 'submitted_by', 'users.id', nullable=True),
        *_audit_columns(table),
        sa.CheckConstraint(
            "file_format IN ('csv', 'xlsx')",
            name='ck_result_submissions_file_format',
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'SUBMITTED')",
            name='ck_result_submissions_status',
        ),
    )
    op.create_index(
        'uq_result_submissions_run_active',
        table,
        ['activity_run_id'],
        unique=True,
        postgresql_where=ACTIVE_ONLY,
    )
    op.create_index(
        'ix_result_submissions_process_lab_status',
        table,
        ['process_instance_id', 'laboratory_id', 'status'],
    )

    table = 'sample_disposals'
    op.create_table(
        table,
        sa.Column('id', sa.UUID(), primary_key=True),
        _fk(table, 'process_instance_id', 'process_instances.id',
            nullable=False),
        _fk(table, 'activity_run_id', 'activity_runs.id', nullable=False),
        _fk(table, 'laboratory_id', 'laboratories.id', nullable=False),
        _fk(table, 'mtr_artifact_id', 'artifacts.id', nullable=True),
        sa.Column('term_version', sa.Integer(), nullable=False),
        sa.Column('term_text', sa.Text(), nullable=False),
        sa.Column('term_accepted_at', sa.DateTime(), nullable=False),
        *_audit_columns(table),
    )
    op.create_index(
        'uq_sample_disposals_run_active',
        table,
        ['activity_run_id'],
        unique=True,
        postgresql_where=ACTIVE_ONLY,
    )

    table = 'sample_disposal_items'
    op.create_table(
        table,
        sa.Column('id', sa.UUID(), primary_key=True),
        _fk(table, 'disposal_id', 'sample_disposals.id', nullable=False),
        _fk(table, 'blind_sample_code_id', 'blind_sample_codes.id',
            nullable=False),
        sa.Column('received_quantity', sa.Numeric(18, 6), nullable=False),
        sa.Column('consumed_quantity', sa.Numeric(18, 6), nullable=False),
        sa.Column('disposed_quantity', sa.Numeric(18, 6), nullable=False),
        sa.Column('unit', sa.String(16), nullable=False),
        sa.Column('method', sa.String(32), nullable=False),
        sa.Column('tracking_code', sa.String(64), nullable=True),
        *_audit_columns(table),
        sa.CheckConstraint(
            'received_quantity >= 0',
            name='ck_sample_disposal_items_received',
        ),
        sa.CheckConstraint(
            'consumed_quantity >= 0',
            name='ck_sample_disposal_items_consumed',
        ),
        sa.CheckConstraint(
            'disposed_quantity >= 0',
            name='ck_sample_disposal_items_disposed',
        ),
        sa.CheckConstraint(
            'consumed_quantity + disposed_quantity = received_quantity',
            name='ck_sample_disposal_items_balance',
        ),
        sa.CheckConstraint(
            'length(trim(unit)) > 0', name='ck_sample_disposal_items_unit'
        ),
        sa.CheckConstraint(
            "method IN ('certified_disposal', 'autoclaving', "
            "'incineration', 'return')",
            name='ck_sample_disposal_items_method',
        ),
        sa.CheckConstraint(
            "method <> 'return' OR tracking_code IS NOT NULL",
            name='ck_sample_disposal_items_tracking_code',
        ),
        sa.UniqueConstraint(
            'disposal_id',
            'blind_sample_code_id',
            name='uq_sample_disposal_items_code',
        ),
    )


def downgrade() -> None:
    op.drop_table('sample_disposal_items')
    op.drop_index('uq_sample_disposals_run_active', 'sample_disposals')
    op.drop_table('sample_disposals')
    op.drop_index(
        'ix_result_submissions_process_lab_status',
        'laboratory_result_submissions',
    )
    op.drop_index(
        'uq_result_submissions_run_active', 'laboratory_result_submissions'
    )
    op.drop_table('laboratory_result_submissions')
