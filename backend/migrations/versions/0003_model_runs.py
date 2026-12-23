"""模型设置、批量运行、逐次调用记录和逐行建议

调用记录保存实际发送的内容和返回文本，便于回查和复现，只存本机库
"""

import sqlalchemy as sa
from alembic import op

revision = "0003_model_runs"
down_revision = "0002_catalog_snapshots"


def upgrade() -> None:
    op.create_table(
        "settings",
        sa.Column("key", sa.Text, primary_key=True),
        sa.Column("value", sa.JSON, nullable=False),
    )
    op.create_table(
        "model_runs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("task_id", sa.Integer, sa.ForeignKey("tasks.id"), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("payload", sa.JSON, nullable=False),
    )
    op.create_table(
        "model_calls",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("run_id", sa.Integer, sa.ForeignKey("model_runs.id"), nullable=False, index=True),
        sa.Column("task_id", sa.Integer, nullable=False, index=True),
        sa.Column("source_row", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column("tokens", sa.Integer, nullable=False),
        sa.Column("payload", sa.JSON, nullable=False),
    )
    op.create_table(
        "suggestions",
        sa.Column("task_id", sa.Integer, sa.ForeignKey("tasks.id"), primary_key=True),
        sa.Column("source_row", sa.Integer, primary_key=True),
        sa.Column("payload", sa.JSON, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("suggestions")
    op.drop_table("model_calls")
    op.drop_table("model_runs")
    op.drop_table("settings")
