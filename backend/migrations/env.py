"""Alembic 运行入口：使用调用方传入的连接，迁移在该连接的事务中执行"""

from alembic import context

context.configure(connection=context.config.attributes["connection"])
with context.begin_transaction():
    context.run_migrations()
