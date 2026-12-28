"""报告级任务：报告元数据、关联字段任务和报告复核历史

报告结论由字段任务和报告级规则实时推导，不单独存结论，避免字段复核后报告结果过期
"""

import sqlalchemy as sa
from alembic import op

revision = "0005_reports"
down_revision = "0004_project_rules"


def upgrade() -> None:
    op.create_table(
        "reports",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("task_id", sa.Integer, nullable=False, index=True),
        sa.Column("demo", sa.Boolean, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("payload", sa.JSON, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("reports")
