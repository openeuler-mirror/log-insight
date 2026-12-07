"""认证: 注册 / 登录 / 刷新 / 登出 / 当前用户."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import (LoginRequest, RefreshRequest, RegisterRequest, TokenResponse,
                             UserInfo)
from app.core.audit import log_audit
from app.core.database import get_db
from app.core.deps import ensure_free_membership, get_current_user, get_redis
from app.core.security import (create_access_token, create_refresh_token, decode_token,
                               hash_password, verify_password)
from app.models.team import Team, TeamMember
from app.models.user import Role, User

router = APIRouter(prefix="/auth", tags=["auth"])
bearer = HTTPBearer(auto_error=False)


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, db: Annotated[AsyncSession, Depends(get_db)]):
    """自助注册: 创建普通账号并自动加入 Free 团队, 返回登录令牌."""
    username = body.username.strip()
    # 用户名/邮箱不区分大小写去重, 避免 Admin/ADMIN 这类近似账号(尤其是 admin)
    if (await db.execute(select(User.id).where(
            func.lower(User.username) == username.lower()))).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "用户名已被占用")
    email = body.email.strip() or f"{username}@loginsight.local"
    if (await db.execute(select(User.id).where(
            func.lower(User.email) == email.lower()))).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "邮箱已被占用")

    user_role = (await db.execute(select(Role).where(Role.name == "user"))).scalar_one_or_none()
    user = User(
        username=username,
        email=email,
        hashed_password=hash_password(body.password),
        display_name=body.display_name.strip() or username,
        avatar_hue=(sum(ord(c) for c in username) * 37) % 360,
        roles=[user_role] if user_role is not None else [],
    )
    try:
        db.add(user)
        await db.flush()
        await ensure_free_membership(db, user.id)
        log_audit(db, user, "注册账号", f"用户 {username}（自动加入 Free 团队）")
        await db.commit()
    except IntegrityError:
        # 并发注册同一用户名/邮箱时, SELECT 查重可能同时通过, 最终由唯一索引兜底
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "用户名或邮箱已被占用")
    return TokenResponse(
        access_token=create_access_token(str(user.id)),
        refresh_token=create_refresh_token(str(user.id)),
    )


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, db: Annotated[AsyncSession, Depends(get_db)]):
    user = (await db.execute(select(User).where(User.username == body.username))).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.hashed_password):
        log_audit(db, None, "登录平台", f"用户 {body.username}", success=False,
                  detail={"user_name": body.username})
        await db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "用户名或密码错误")
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "用户已禁用")
    await ensure_free_membership(db, user.id)  # 存量无团队账号登录时补入 Free
    log_audit(db, user, "登录平台", "Web 控制台")
    await db.commit()
    return TokenResponse(
        access_token=create_access_token(str(user.id)),
        refresh_token=create_refresh_token(str(user.id)),
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh(body: RefreshRequest, db: Annotated[AsyncSession, Depends(get_db)]):
    user_id = decode_token(body.refresh_token, "refresh")
    if user_id is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "刷新令牌无效或已过期")
    user = (await db.execute(select(User).where(User.id == int(user_id)))).scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "用户不存在或已禁用")
    return TokenResponse(
        access_token=create_access_token(str(user.id)),
        refresh_token=create_refresh_token(str(user.id)),
    )


@router.post("/logout")
async def logout(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    redis: Annotated[object, Depends(get_redis)],
):
    """将 access token 加入 Redis 黑名单, 直至其自然过期."""
    if credentials:
        ttl = 60 * 60  # 黑名单保留 1h (>= access token 生命周期即可)
        await redis.set(f"bl:{credentials.credentials}", "1", ex=ttl)
    return {"detail": "已注销"}


@router.get("/me", response_model=UserInfo)
async def me(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """当前用户: 平台角色/权限 + 展示字段 + 我在各团队的角色."""
    rows = (await db.execute(
        select(TeamMember, Team).join(Team, TeamMember.team_id == Team.id)
        .where(TeamMember.user_id == user.id))).all()
    team_roles = [{"team_id": t.id, "team_name": t.name, "role": m.role}
                  for m, t in rows]
    return UserInfo(
        id=user.id, username=user.username, email=user.email,
        display_name=user.display_name, is_active=user.is_active,
        roles=[r.name for r in user.roles],
        permissions=[p.code for r in user.roles for p in r.permissions],
        title=user.title, dept=user.dept, avatar_hue=user.avatar_hue,
        team_roles=team_roles,
    )
