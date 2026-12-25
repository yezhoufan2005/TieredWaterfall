"""项目扩展规则库：人工批准的术语规则，可停用，不改规则库原件

规则内容存在 payload。停用只写停用时间和原因，不删除，便于追溯旧任务所用规则
"""

import sqlalchemy as sa
from alembic import op

revision = "0004_project_rules"
down_revision = "0003_model_runs"


def upgrade() -> None:
    op.create_table(
        "project_rules",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("term_key", sa.Text, nullable=False, index=True),
        sa.Column("demo", sa.Boolean, nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("disabled_at", sa.DateTime(timezone=True)),
        sa.Column("payload", sa.JSON, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("project_rules")
