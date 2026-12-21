"""按任务冻结规则快照，每行以独立版本保存复核历史。"""

import sqlalchemy as sa
from alembic import op

revision = "0001_tasks"
down_revision = None


def upgrade() -> None:
    op.create_table(
        "tasks",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("catalog", sa.JSON, nullable=False),
    )
    op.create_table(
        "records",
        sa.Column("task_id", sa.Integer, sa.ForeignKey("tasks.id"), primary_key=True),
        sa.Column("source_row", sa.Integer, primary_key=True),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("payload", sa.JSON, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("records")
    op.drop_table("tasks")
