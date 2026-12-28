"""报告级模型辅助：保存建议与每次调用记录，模型建议不直接修改报告级别

调用记录保留实际发送内容、原始返回和 token，便于断网回看和预算统计
"""

import sqlalchemy as sa
from alembic import op

revision = "0008_report_model"
down_revision = "0007_report_documents"


def upgrade() -> None:
    op.create_table(
        "report_suggestions",
        sa.Column("report_id", sa.Integer, sa.ForeignKey("reports.id"), primary_key=True),
        sa.Column("payload", sa.JSON, nullable=False),
    )
    op.create_table(
        "report_model_calls",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("report_id", sa.Integer, sa.ForeignKey("reports.id"), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column("tokens", sa.Integer, nullable=False),
        sa.Column("payload", sa.JSON, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("report_model_calls")
    op.drop_table("report_suggestions")
