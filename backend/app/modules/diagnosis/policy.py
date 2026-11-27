"""诊断会话治理: 团队级保留期与配额 (默认关闭).

策略存于 teams.diagnosis_policy (JSONB), 仅团队管理员可修改:
- retention_enabled / retention_days: 后台任务按 updated_at 清理超期会话;
- quota_enabled / max_sessions_per_user / max_disk_mb_per_user:
  新建会话与导入本机文件时校验, 避免单用户无限增长.
"""
from __future__ import annotations

import asyncio
import logging
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy import delete as sa_delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import AsyncSessionLocal
from app.models.diagnosis import DiagnosisMessage, DiagnosisSession
from app.models.team import Team

logger = logging.getLogger(__name__)
settings = get_settings()

DEFAULT_POLICY: dict = {
    "retention_enabled": False,
    "retention_days": 30,
    "quota_enabled": False,
    "max_sessions_per_user": 50,
    "max_disk_mb_per_user": 2048,
}

# 数值字段的合法区间 (防止前端/接口写入异常值)
POLICY_LIMITS: dict[str, tuple[int, int]] = {
    "retention_days": (1, 3650),
    "max_sessions_per_user": (1, 1000),
    "max_disk_mb_per_user": (1, 1024 * 1024),
}


def normalize_policy(raw: dict | None) -> dict:
    """把库里/接口传入的策略归一化为完整字典; 缺失或类型异常按默认值处理."""
    data = dict(DEFAULT_POLICY)
    if not isinstance(raw, dict):
        return data
    for key in ("retention_enabled", "quota_enabled"):
        if isinstance(raw.get(key), bool):
            data[key] = raw[key]
    for key, (lo, hi) in POLICY_LIMITS.items():
        val = raw.get(key)
        if isinstance(val, int) and not isinstance(val, bool):
            data[key] = max(lo, min(hi, val))
    return data


def team_policy(team: Team | None) -> dict:
    return normalize_policy(team.diagnosis_policy if team else None)


def session_workspace(session_id) -> Path:
    """会话工作区目录 (与诊断上传/产物落盘路径保持一致)."""
    return Path(settings.DATA_DIR) / "diagnosis" / str(session_id)


def _dir_bytes(root: Path) -> int:
    total = 0
    if not root.is_dir():
        return 0
    for path in root.rglob("*"):
        try:
            if path.is_file():
                total += path.stat().st_size
        except OSError:
            continue
    return total


async def disk_usage_bytes(db: AsyncSession, user_id: int, team_id: int) -> int:
    """统计用户在指定团队下所有会话工作区占用的磁盘字节数.

    基于 DiagnosisSession.workspace_bytes 缓存字段 (导入时增量累加), 避免
    每次配额校验都全量 rglob 遍历所有会话目录导致上传卡死。
    """
    total = (await db.execute(select(func.coalesce(func.sum(
        DiagnosisSession.workspace_bytes), 0)).where(
        DiagnosisSession.user_id == user_id,
        DiagnosisSession.team_id == team_id))).scalar_one()
    return int(total)


async def enforce_session_quota(db: AsyncSession, user_id: int,
                                team_id: int | None) -> None:
    """新建会话前的会话数配额校验; 未启用/无团队时直接放行."""
    if not team_id:
        return
    policy = team_policy(await db.get(Team, team_id))
    if not policy["quota_enabled"]:
        return
    used = (await db.execute(select(func.count()).select_from(DiagnosisSession).where(
        DiagnosisSession.user_id == user_id,
        DiagnosisSession.team_id == team_id))).scalar_one()
    limit = policy["max_sessions_per_user"]
    if used >= limit:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"会话数量已达团队配额（{used}/{limit}），请先删除旧会话")


async def cleanup_expired_sessions() -> int:
    """清理超过团队保留期的诊断会话及其工作区, 返回删除条数."""
    removed = 0
    async with AsyncSessionLocal() as db:
        teams = (await db.execute(select(Team))).scalars().all()
        for team in teams:
            policy = team_policy(team)
            if not policy["retention_enabled"]:
                continue
            cutoff = datetime.now(timezone.utc) - timedelta(days=policy["retention_days"])
            ids = (await db.execute(select(DiagnosisSession.id).where(
                DiagnosisSession.team_id == team.id,
                DiagnosisSession.updated_at < cutoff))).scalars().all()
            if not ids:
                continue
            await db.execute(sa_delete(DiagnosisMessage).where(
                DiagnosisMessage.session_id.in_(ids)))
            await db.execute(sa_delete(DiagnosisSession).where(
                DiagnosisSession.id.in_(ids)))
            await db.commit()
            for sid in ids:
                await asyncio.to_thread(shutil.rmtree, session_workspace(sid), True)
            removed += len(ids)
            logger.info("团队 %s 清理过期诊断会话 %d 条（保留 %d 天）",
                        team.id, len(ids), policy["retention_days"])
    return removed
