"""报告文档后台解析任务

保存排队、解析中、已完成、已中断和失败状态，原文件不落库
"""

import sqlalchemy as sa
from alembic import op

revision = "0009_report_parse_jobs"
down_revision = "0008_report_model"


def upgrade() -> None:
    op.create_table(
        "report_parse_jobs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("report_id", sa.Integer, sa.ForeignKey("reports.id"), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column("status", sa.String(16), nullable=False, index=True),
        sa.Column("payload", sa.JSON, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("report_parse_jobs")
