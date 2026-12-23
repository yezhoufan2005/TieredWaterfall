"""目录快照按内容摘要只存一份，任务记录创建时间

每次导入都复制约 1 MB 的完整目录。内容相同的快照合并后，旧任务仍指向原快照，
不会被新构建的目录替换
"""

import hashlib
import json

import sqlalchemy as sa
from alembic import op

revision = "0002_catalog_snapshots"
down_revision = "0001_tasks"


def digest(catalog: dict) -> str:
    # 与 store.snapshot_digest 一致，按规范化 JSON 计算
    text = json.dumps(catalog, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def upgrade() -> None:
    catalogs = op.create_table(
        "catalogs",
        sa.Column("digest", sa.Text, primary_key=True),
        sa.Column("payload", sa.JSON, nullable=False),
    )
    with op.batch_alter_table("tasks") as batch:
        batch.add_column(sa.Column("catalog_digest", sa.Text, nullable=True))
        # 迁移前的任务没有可信的创建时间，保留为空
        batch.add_column(sa.Column("created_at", sa.DateTime(timezone=True), nullable=True))
    connection = op.get_bind()
    tasks = sa.table(
        "tasks", sa.column("id"), sa.column("catalog", sa.JSON), sa.column("catalog_digest")
    )
    seen = set()
    for task_id, catalog in connection.execute(sa.select(tasks.c.id, tasks.c.catalog)).all():
        key = digest(catalog)
        if key not in seen:
            connection.execute(catalogs.insert().values(digest=key, payload=catalog))
            seen.add(key)
        connection.execute(tasks.update().where(tasks.c.id == task_id).values(catalog_digest=key))
    with op.batch_alter_table("tasks") as batch:
        batch.drop_column("catalog")
        batch.alter_column("catalog_digest", nullable=False)
        batch.create_foreign_key("fk_tasks_catalog", "catalogs", ["catalog_digest"], ["digest"])


def downgrade() -> None:
    with op.batch_alter_table("tasks") as batch:
        batch.add_column(sa.Column("catalog", sa.JSON, nullable=True))
    connection = op.get_bind()
    connection.execute(
        sa.text(
            "UPDATE tasks SET catalog = "
            "(SELECT payload FROM catalogs WHERE catalogs.digest = tasks.catalog_digest)"
        )
    )
    with op.batch_alter_table("tasks") as batch:
        batch.drop_constraint("fk_tasks_catalog", type_="foreignkey")
        batch.drop_column("catalog_digest")
        batch.drop_column("created_at")
        batch.alter_column("catalog", nullable=False)
    op.drop_table("catalogs")
