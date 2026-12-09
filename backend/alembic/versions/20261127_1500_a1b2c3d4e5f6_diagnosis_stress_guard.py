"""diagnosis stress guard: 会话工作区字节缓存 + 会话列表复合索引

Revision ID: a1b2c3d4e5f6
Revises: f1a2b3c4d5e6
Create Date: 2026-11-27 15:00:00.000000
"""
from typing import Sequence, Union

from alembic import op

revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "f1a2b3c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 会话工作区字节数缓存, 配额统计走该字段避免每次上传全量遍历目录
    op.execute(
        "ALTER TABLE diagnosis_sessions ADD COLUMN IF NOT EXISTS "
        "workspace_bytes BIGINT DEFAULT 0"
    )
    # 会话列表按 user_id + team_id + updated_at 过滤/排序的复合索引
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_diagnosis_sessions_user_team_updated "
        "ON diagnosis_sessions (user_id, team_id, updated_at)"
    )


def downgrade() -> None:
    op.execute(
        "DROP INDEX IF EXISTS ix_diagnosis_sessions_user_team_updated"
    )
    op.execute(
        "ALTER TABLE diagnosis_sessions DROP COLUMN IF EXISTS workspace_bytes"
    )
