"""Drop the copied activity grants (Spec 051).

The access matrix (`src/pivma/access_matrix.yaml`) is now the only source of
who views and edits each activity, resolved on every read. The copies in
`activity_instances.view_roles` and `edit_roles` go away.

The downgrade recreates both columns and fills them by activity key with the
first version of the matrix, which equals what the templates granted before
it. Activities with any other key get empty grants: nobody views or edits
them, the same deny-by-default the matrix applies.

Revision ID: f3b5d7e9a1c4
Revises: e2f4a6c8b0d1
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'f3b5d7e9a1c4'
down_revision: str | Sequence[str] | None = 'e2f4a6c8b0d1'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = ('view_roles', 'edit_roles')
_GROUP = ['bracvam', 'group_manager']
# Activity key → (view_roles, edit_roles), matrix version 1.
GRANTS = {
    'proposal_submission': (['admin', 'bracvam', 'proponent'], ['proponent']),
    'triage_evaluation': (['admin', 'bracvam', 'proponent'], ['bracvam']),
    'submission_return_review': (
        ['admin', 'bracvam', 'proponent'],
        ['proponent'],
    ),
    'assign_sponsor': (['admin', 'bracvam'], ['bracvam']),
    'assign_group_manager': (['admin', 'bracvam'], ['bracvam']),
    'assign_sample_selection_group': (['admin', *_GROUP], _GROUP),
    'assign_lead_laboratory': (['admin', *_GROUP], _GROUP),
    'assign_participating_laboratory': (['admin', *_GROUP], _GROUP),
    'assign_statistician': (['admin', *_GROUP], _GROUP),
    'assign_collaborator': (['admin', *_GROUP], _GROUP),
    'assign_adhoc_evaluator': (['admin', *_GROUP], _GROUP),
    'sample_definition': (
        ['admin', 'bracvam', 'sample_selection_group'],
        ['bracvam', 'sample_selection_group'],
    ),
    'statistical_plan': (['admin', 'bracvam', 'statistician'], ['statistician']),
    'structure_approval': (['admin', *_GROUP], _GROUP),
    'sample_receipt': (
        ['admin', 'bracvam', 'participating_laboratory'],
        ['participating_laboratory'],
    ),
    'sample_receipt_resolution': (
        ['admin', 'bracvam', 'sample_selection_group'],
        ['sample_selection_group'],
    ),
}


def upgrade() -> None:
    for column in COLUMNS:
        op.drop_column('activity_instances', column)


def downgrade() -> None:
    for column in COLUMNS:
        op.add_column(
            'activity_instances',
            sa.Column(
                column,
                postgresql.ARRAY(sa.String(64)),
                nullable=False,
                server_default='{}',
            ),
        )
    update = sa.text(
        'UPDATE activity_instances '
        'SET view_roles = :view, edit_roles = :edit WHERE key = :key'
    )
    for key, (view, edit) in GRANTS.items():
        op.execute(update.bindparams(key=key, view=view, edit=edit))
    for column in COLUMNS:
        op.alter_column('activity_instances', column, server_default=None)
