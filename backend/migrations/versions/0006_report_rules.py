"""报告级项目规则：人工批准、按演示/真实隔离、停用不删除

创建报告时冻结生效规则快照，后续批准或停用不影响已建报告
"""

import sqlalchemy as sa
from alembic import op

revision = "0006_report_rules"
down_revision = "0005_reports"


def upgrade() -> None:
    op.create_table(
        "report_rules",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("demo", sa.Boolean, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payload", sa.JSON, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("report_rules")
