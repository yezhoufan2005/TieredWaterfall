"""报告原文与结构解析结果：保留页码、章节、表格和来源位置

原文件不落库，只保存解析后的结构化内容和解析状态
"""

import sqlalchemy as sa
from alembic import op

revision = "0007_report_documents"
down_revision = "0006_report_rules"


def upgrade() -> None:
    op.create_table(
        "report_documents",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("report_id", sa.Integer, nullable=False, index=True),
        sa.Column("filename", sa.Text, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", sa.JSON, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("report_documents")
