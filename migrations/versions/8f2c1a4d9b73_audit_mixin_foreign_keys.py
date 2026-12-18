"""Foreign keys de auditoria para AuditMixin -> users.id.

As 39 tabelas que herdam `AuditMixin` declaram as três foreign keys no
modelo (`fk_<table>_<coluna>`), mas elas não tinham sido materializadas nas
migrações anteriores.

Revision ID: 8f2c1a4d9b73
Revises: 4a2877dc4c45
"""

from collections.abc import Sequence

from alembic import op

revision: str = '8f2c1a4d9b73'
down_revision: str | Sequence[str] | None = '4a2877dc4c45'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AUDIT_COLUMNS = ('created_by', 'updated_by', 'deleted_by')

AUDIT_TABLES = (
    'access_profile_permissions',
    'access_profiles',
    'activity_dependencies',
    'activity_instances',
    'activity_runs',
    'artifacts',
    'assignments',
    'audit_events',
    'conflict_interest_declarations',
    'decisions',
    'direct_review_requests',
    'evaluation_assignments',
    'evaluation_criteria',
    'evaluation_definitions',
    'evaluation_references',
    'evaluation_run_items',
    'evaluation_runs',
    'evaluation_test_runs',
    'evaluation_versions',
    'field_reviews',
    'form_fields',
    'form_instances',
    'form_templates',
    'form_values',
    'institutional_changes',
    'institutions',
    'laboratories',
    'permissions',
    'phases',
    'process_instances',
    'process_template_versions',
    'process_templates',
    'rbac_changes',
    'reviewer_feedback',
    'role_assignment_invites',
    'tasks',
    'user_access_profiles',
    'user_institutional_affiliations',
    'users',
)


def upgrade() -> None:
    for table in AUDIT_TABLES:
        for column in AUDIT_COLUMNS:
            op.create_foreign_key(
                f'fk_{table}_{column}',
                table,
                'users',
                [column],
                ['id'],
            )


def downgrade() -> None:
    for table in reversed(AUDIT_TABLES):
        for column in reversed(AUDIT_COLUMNS):
            op.drop_constraint(
                f'fk_{table}_{column}',
                table,
                type_='foreignkey',
            )
