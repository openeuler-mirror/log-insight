"""users 用户名/邮箱不区分大小写唯一索引

Revision ID: a7c9e2f5b1d4
Revises: a1b2c3d4e5f6
Create Date: 2026-12-07 16:00:00.000000
"""
from typing import Sequence, Union

from alembic import op

revision: str = "a7c9e2f5b1d4"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 应用层注册查重用 func.lower(), 但裸 SELECT 查重在并发下会同时通过;
    # 函数唯一索引在 DB 层兜底, 两个并发注册同一用户名/邮箱只允许一个成功.
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_users_username_lower "
        "ON users (lower(username))"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_users_email_lower "
        "ON users (lower(email))"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_users_email_lower")
    op.execute("DROP INDEX IF EXISTS uq_users_username_lower")
