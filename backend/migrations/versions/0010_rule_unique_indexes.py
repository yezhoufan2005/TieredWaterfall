"""生效项目规则和报告规则的部分唯一索引，防止并发写入重复规则"""

from alembic import op

revision = "0010_rule_unique_indexes"
down_revision = "0009_report_parse_jobs"


def upgrade() -> None:
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_project_rules_active "
        "ON project_rules (term_key, demo) WHERE disabled_at IS NULL"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_report_rules_active ON report_rules ("
        "demo, json_extract(payload, '$.factor'), json_extract(payload, '$.match'), "
        "json_extract(payload, '$.effect')) WHERE disabled_at IS NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ux_report_rules_active")
    op.execute("DROP INDEX IF EXISTS ux_project_rules_active")
