"""CHECK nas colunas de status, todas em maiúsculas (Spec 059, M2).

Convites, notificações, versões de avaliação e execuções de pré-avaliação
gravavam o status em minúsculas: os valores passam para maiúsculas e os
índices parciais que filtram por status são recriados com o valor novo.
Depois, cada tabela ganha o `CHECK` com o conjunto fechado de valores.

Revision ID: 4a2877dc4c45
Revises: bf762a75de2d
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '4a2877dc4c45'
down_revision: str | Sequence[str] | None = 'bf762a75de2d'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUSES = {
    'phases': ('NOT_STARTED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED'),
    'activity_instances': ('BLOCKED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED'),
    'activity_runs': (
        'BLOCKED',
        'IN_PROGRESS',
        'COMPLETED',
        'CANCELLED',
        'WAIVED',
        'SUPERSEDED',
    ),
    'tasks': ('READY', 'COMPLETED', 'CANCELLED'),
    'artifacts': ('DRAFT', 'SUBMITTED', 'COMPLETED', 'SUPERSEDED'),
    'field_reviews': (
        'CONFORME',
        'NAO_CONFORME',
        'OBSERVACAO',
        'NAO_APLICAVEL',
    ),
    'role_assignment_invites': ('PENDING', 'ACCEPTED', 'REVOKED'),
    'sample_receipt_nonconformities': ('OPEN', 'RESOLVED'),
    'evaluation_versions': ('DRAFT', 'PUBLISHED'),
    'evaluation_runs': ('IN_PROGRESS', 'COMPLETED', 'FAILED', 'CANCELLED'),
    'notifications': ('PENDING', 'SENT', 'FAILED', 'CANCELLED'),
}

# Tabelas que gravavam em minúsculas. Em `evaluation_runs`, `CANCELLED` já
# era maiúsculo e continua assim no downgrade.
LOWERCASE_TABLES = (
    'role_assignment_invites',
    'notifications',
    'evaluation_versions',
    'evaluation_runs',
)

# Índices parciais por status: (nome, tabela, colunas, único, predicado).
PARTIAL_INDEXES = (
    (
        'uq_role_assignment_invites_pending',
        'role_assignment_invites',
        ['process_instance_id', 'role_key', 'email'],
        True,
        "status = '{pending}' AND deleted_at IS NULL",
    ),
    (
        'ix_notifications_pending_due',
        'notifications',
        ['next_attempt_at'],
        False,
        "status = '{pending}' AND deleted_at IS NULL",
    ),
    (
        'uq_evaluation_versions_single_draft',
        'evaluation_versions',
        ['definition_id'],
        True,
        "deleted_at IS NULL AND status = '{draft}'",
    ),
)


def _recreate_indexes(*, pending: str, draft: str) -> None:
    for name, table, columns, unique, predicate in PARTIAL_INDEXES:
        op.drop_index(name, table_name=table)
        op.create_index(
            name,
            table,
            columns,
            unique=unique,
            postgresql_where=sa.text(
                predicate.format(pending=pending, draft=draft)
            ),
        )


def upgrade() -> None:
    for table in LOWERCASE_TABLES:
        op.execute(
            f'UPDATE {table} SET status = upper(status) '  # noqa: S608
            'WHERE status <> upper(status)'
        )
    _recreate_indexes(pending='PENDING', draft='DRAFT')
    for table, values in STATUSES.items():
        allowed = ', '.join(f"'{value}'" for value in values)
        op.create_check_constraint(
            f'ck_{table}_status', table, f'status IN ({allowed})'
        )


def downgrade() -> None:
    for table in STATUSES:
        op.drop_constraint(f'ck_{table}_status', table, type_='check')
    _recreate_indexes(pending='pending', draft='draft')
    for table in LOWERCASE_TABLES:
        keep = (
            "status <> 'CANCELLED'" if table == 'evaluation_runs' else 'true'
        )
        op.execute(
            f'UPDATE {table} SET status = lower(status) WHERE {keep}'  # noqa: S608
        )
