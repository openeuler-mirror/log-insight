"""本地文件系统浏览: 目录树 / 单层列表 / 文件内容 / 原始二进制 / 变更监听(SSE).

供「智能诊断」左栏「目录文件」使用:
- 加载策略: 默认一次性嵌套加载(`/fs/tree`); 仅当某目录子项超过 FS_EAGER_MAX_CHILDREN,
  或超出深度/节点预算时, 该目录不带 children(前端展开时再调 `/fs/list` 懒加载);
- 实时刷新: `/fs/watch` 用 watchdog 递归监听所选目录, 变化经 SSE 推送前端;
- 安全: 仅允许访问 FS_ROOTS 白名单内的绝对路径。
"""
import asyncio
import json
import mimetypes
import os
import re
import shutil
import threading
import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse
from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import get_current_user, get_current_user_or_query, is_platform_admin
from app.models.diagnosis import DiagnosisSession
from app.models.user import User

router = APIRouter(prefix="/fs", tags=["fs"])
settings = get_settings()

# 每用户并发 watch 上限: 防止多标签页/多会话各自开递归 Observer 耗尽系统资源
WATCH_MAX_PER_USER = 3
_watch_counts: dict[int, int] = {}
_watch_lock = threading.Lock()

_IMG_EXT = re.compile(r"\.(png|jpe?g|gif|svg|webp|bmp|ico)$", re.I)
_EXT_LANG: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\.json$", re.I), "json"),
    (re.compile(r"\.(ini|conf|cfg|properties)$", re.I), "ini"),
    (re.compile(r"\.ya?ml$", re.I), "yaml"),
    (re.compile(r"\.(sh|bash)$", re.I), "bash"),
    (re.compile(r"\.py$", re.I), "python"),
    (re.compile(r"\.(ts|tsx|js|jsx|vue)$", re.I), "ts"),
    (re.compile(r"\.md$", re.I), "markdown"),
    (re.compile(r"\.(xml|html?)$", re.I), "html"),
]


def _lang_of(name: str) -> str:
    for rex, lang in _EXT_LANG:
        if rex.search(name):
            return lang
    return "text"


def _default_roots() -> list[Path]:
    """默认白名单: 用户主目录 + Windows 盘符."""
    roots = [Path.home().resolve()]
    if os.name == "nt":
        for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            drive = Path(f"{letter}:/")
            if drive.exists() and drive not in roots:
                roots.append(drive)
    return roots


@lru_cache
def _roots() -> list[Path]:
    raw = (settings.FS_ROOTS or "").strip()
    if raw:
        return [Path(seg.strip()).expanduser().resolve() for seg in raw.split(",") if seg.strip()]
    return _default_roots()


def _workspace_root() -> Path:
    return (Path(settings.DATA_DIR) / "diagnosis").resolve()


def _in_workspace(p: Path) -> bool:
    """是否位于会话工作区 (DATA_DIR/diagnosis) 内."""
    try:
        p.relative_to(_workspace_root())
        return True
    except ValueError:
        return False


def _resolve(path: str) -> Path:
    """绝对路径 + 范围校验, 不通过抛 403.

    工作区路径在此放行, 但必须由调用方再做会话归属校验 (_require_owned_workspace)。
    """
    if not path:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "缺少 path 参数")
    p = Path(path).expanduser()
    if not p.is_absolute():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "必须使用绝对路径")
    try:
        rp = p.resolve()
    except OSError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"路径无效: {e}") from e
    if _in_workspace(rp):
        return rp
    for root in _roots():
        try:
            rp.relative_to(root)
            return rp
        except ValueError:
            continue
    raise HTTPException(status.HTTP_403_FORBIDDEN, "路径不在允许访问的范围内")


def _read_dir(d: Path) -> list[dict[str, Any]]:
    """读取单层目录项: 目录优先 + 名称升序; 无权限 / 不存在返回空."""
    try:
        with os.scandir(d) as it:
            entries = list(it)
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for e in entries:
        try:
            is_dir = e.is_dir(follow_symlinks=False)
            st = e.stat(follow_symlinks=False)
        except OSError:
            continue
        out.append({
            "name": e.name,
            "path": e.path,
            "kind": "dir" if is_dir else "file",
            "size": 0 if is_dir else st.st_size,
            "mtime": st.st_mtime,
        })
    out.sort(key=lambda x: (x["kind"] != "dir", x["name"].lower()))
    return out


def _build_tree(root: Path, depth: int, max_nodes: int, max_children: int) -> tuple[dict[str, Any], bool]:
    """递归构建嵌套树, 返回 (根节点, 是否被截断).

    带 children 的目录 = 已加载(可能为空数组); 不带 children = 未加载, 前端展开时懒加载。
    """
    counter = 0
    truncated = False

    def walk(p: Path, level: int) -> dict[str, Any]:
        nonlocal counter, truncated
        counter += 1
        try:
            mtime = p.stat().st_mtime
        except OSError:
            mtime = 0.0
        node: dict[str, Any] = {"name": p.name or str(p), "path": str(p), "kind": "dir", "size": 0, "mtime": mtime}
        if level >= depth or counter >= max_nodes:
            truncated = True
            return node
        entries = _read_dir(p)
        if len(entries) > max_children:
            return node  # 子项过多 → 交由前端懒加载
        children: list[dict[str, Any]] = []
        for e in entries:
            if e["kind"] == "file":
                counter += 1
                children.append(e)
                continue
            if counter >= max_nodes:
                children.append(e)
                truncated = True
                continue
            children.append(walk(Path(e["path"]), level + 1))
        node["children"] = children
        return node

    return walk(root, 0), truncated


async def _resolve_readable(
    path: str,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
) -> Path:
    """读接口统一入口: 白名单内放行; 会话工作区路径必须是当前用户自己的会话."""
    target = _resolve(path)
    if _in_workspace(target):
        await _require_owned_workspace(db, user, target)
    return target


async def _resolve_readable_query(
    path: str,
    db: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user_or_query)],
) -> Path:
    """同 _resolve_readable, 但支持 ?token= 认证 (EventSource / <img>)."""
    target = _resolve(path)
    if _in_workspace(target):
        await _require_owned_workspace(db, user, target)
    return target


@router.get("/roots")
def list_roots(user: Annotated[User, Depends(get_current_user)]):
    """可浏览的根目录列表(默认用户主目录 + Windows 盘符).

    会话工作区即使被显式配进 FS_ROOTS 也不展示:
    它仅供本机导入后按绝对路径访问, 列出来只会是一个点开即 403 的条目。
    """
    ws = _workspace_root()
    roots = [{"name": r.name or str(r), "path": str(r)}
             for r in _roots() if r.exists() and r != ws]
    return {"roots": roots, "home": str(Path.home())}


@router.get("/list")
def list_dir(target: Annotated[Path, Depends(_resolve_readable)]):
    """单层目录列表(懒加载用): 目录优先 + 名称升序."""
    if not target.is_dir():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "目录不存在或不可访问")
    entries = _read_dir(target)
    limit = settings.FS_LIST_MAX
    return {"path": str(target), "entries": entries[:limit], "truncated": len(entries) > limit}


@router.get("/descendants")
def list_descendants(
    target: Annotated[Path, Depends(_resolve_readable)],
    limit: int = Query(5000, ge=1, le=20000),
):
    """递归枚举目录下所有文件路径(勾选整个目录时一次性取全).

    替代前端逐层 BFS 调用 /fs/list: 既避免请求数量随目录层级线性增长,
    也消除前端「目录数上限」导致的深层文件被漏选。
    """
    if not target.is_dir():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "目录不存在或不可访问")
    files: list[str] = []
    truncated = False
    # followlinks=False: 不递归进入符号链接目录, 与 _read_dir 的 follow_symlinks=False 对齐
    for root, dirnames, filenames in os.walk(target, followlinks=False):
        dirnames[:] = sorted(
            (d for d in dirnames if not (Path(root) / d).is_symlink()),
            key=str.lower,
        )
        for name in sorted(filenames, key=str.lower):
            if len(files) >= limit:
                truncated = True
                break
            files.append(str(Path(root) / name))
        if truncated:
            break
    return {"path": str(target), "files": files, "truncated": truncated}


@router.get("/tree")
def read_tree(
    target: Annotated[Path, Depends(_resolve_readable)],
    depth: int | None = None,
):
    """一次性嵌套加载目录树; 超出阈值/预算的目录不带 children, 由前端懒加载."""
    if not target.is_dir():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "目录不存在或不可访问")
    d = settings.FS_TREE_MAX_DEPTH if depth is None else max(1, min(depth, 16))
    node, truncated = _build_tree(target, d, settings.FS_TREE_MAX_NODES, settings.FS_EAGER_MAX_CHILDREN)
    return {"root": node, "truncated": truncated}


def _client_workspace(target: Path) -> tuple[str, Path] | None:
    """target 位于 <DATA_DIR>/diagnosis/<会话>/client 内时返回 (会话 id, client 根).

    仅用于兼容早期按会话存放的导入副本; 新导入统一落到用户共享目录 local/<用户 id>。
    """
    diag = (Path(settings.DATA_DIR) / "diagnosis").resolve()
    try:
        rel = target.relative_to(diag)
    except ValueError:
        return None
    parts = rel.parts
    if len(parts) < 2 or parts[1] != "client":
        return None
    try:
        uuid.UUID(parts[0])
    except ValueError:
        return None
    return parts[0], (diag / parts[0] / "client").resolve()


def _shared_local_workspace(target: Path) -> tuple[int, Path] | None:
    """target 位于 <DATA_DIR>/diagnosis/local/<用户 id> 内时返回 (用户 id, 共享根)."""
    diag = (Path(settings.DATA_DIR) / "diagnosis").resolve()
    try:
        rel = target.relative_to(diag)
    except ValueError:
        return None
    parts = rel.parts
    if len(parts) < 2 or parts[0] != "local":
        return None
    try:
        user_id = int(parts[1])
    except ValueError:
        return None
    return user_id, (diag / "local" / parts[1]).resolve()


async def _require_owned_workspace(db: AsyncSession, user: User, target: Path) -> Path:
    """校验目标确属可写工作区: 用户共享本机导入目录, 或早期按会话存放的 client 副本."""
    shared = _shared_local_workspace(target)
    if shared is not None:
        uid, root = shared
        if not (is_platform_admin(user) or user.id == uid):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "无权操作该用户的本机导入文件")
        return root
    ws = _client_workspace(target)
    if ws is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "服务器文件为只读，仅支持操作本机导入的文件")
    sid, client_root = ws
    sess = (await db.execute(select(DiagnosisSession).where(
        DiagnosisSession.id == sid))).scalar_one_or_none()
    if sess is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "诊断会话不存在")
    if not (is_platform_admin(user) or sess.user_id == user.id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "无权操作该会话的工作区文件")
    return client_root


@router.delete("/entry")
async def delete_entry(path: str,
                       db: Annotated[AsyncSession, Depends(get_db)],
                       user: Annotated[User, Depends(get_current_user)]):
    """删除文件/目录(递归): 服务器侧文件对诊断功能只读, 仅允许删除用户共享本机
    导入目录 (local/<用户 id>) 或早期会话工作区 client/... 内的副本, 且不允许删除根."""
    target = _resolve(path)
    client_root = await _require_owned_workspace(db, user, target)
    if target == client_root:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "不允许删除工作区根目录")
    if not target.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "文件或目录不存在")
    try:
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
    except OSError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"删除失败: {e}") from e
    return {"ok": True}


@router.get("/read")
def read_file(f: Annotated[Path, Depends(_resolve_readable)]):
    """读取文件内容: 文本直接返回, 图片仅返回元信息(前端走 /fs/raw 取二进制)."""
    if not f.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "文件不存在或不可访问")
    try:
        st = f.stat()
    except OSError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"文件不可访问: {e}") from e
    meta = {"path": str(f), "size": st.st_size, "mtime": st.st_mtime}
    if _IMG_EXT.search(f.name):
        return {"kind": "image", **meta}

    max_bytes = int(settings.FS_MAX_TEXT_MB * 1024 * 1024)
    if st.st_size > max_bytes:
        return {"kind": "text", "lang": _lang_of(f.name), **meta,
                "content": f"# {f.name} ({st.st_size / 1024 / 1024:.1f} MB)\n"
                           f"# 文件超过 {settings.FS_MAX_TEXT_MB} MB, 未加载内容。\n"}
    try:
        raw = f.read_bytes()
    except OSError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"读取失败: {e}") from e
    if b"\x00" in raw[:4096]:
        return {"kind": "text", "lang": "text", **meta,
                "content": f"# {f.name} ({st.st_size / 1024:.1f} KB)\n# 二进制文件, 未加载内容。\n"}
    return {"kind": "text", "lang": _lang_of(f.name), "content": raw.decode("utf-8", errors="replace"), **meta}


class FsWriteBody(BaseModel):
    path: str
    content: str


@router.put("/file")
async def write_file(body: FsWriteBody,
                     db: Annotated[AsyncSession, Depends(get_db)],
                     user: Annotated[User, Depends(get_current_user)]):
    """编辑保存: 只允许写会话工作区内的本机导入副本(服务器侧文件对诊断功能只读).
    客户端编辑后前端会把内容同步到这里, 助手据此读到的始终是最新内容."""
    target = _resolve(body.path)
    await _require_owned_workspace(db, user, target)
    if not target.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "文件不存在")
    data = body.content.encode("utf-8")
    max_bytes = int(settings.FS_MAX_TEXT_MB * 1024 * 1024)
    if len(data) > max_bytes:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            f"内容超过 {settings.FS_MAX_TEXT_MB} MB，未写入")
    try:
        target.write_bytes(data)
    except OSError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"写入失败: {e}") from e
    return {"path": str(target), "size": len(data)}


@router.get("/raw")
def read_raw(f: Annotated[Path, Depends(_resolve_readable_query)]):
    """原始二进制(图片预览): EventSource / <img> 无法带 Header, 支持 ?token= 认证."""
    if not f.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "文件不存在或不可访问")
    media, _ = mimetypes.guess_type(f.name)
    return FileResponse(f, media_type=media or "application/octet-stream",
                        headers={"Content-Disposition": "inline"})


class _WatchHandler(FileSystemEventHandler):
    """watchdog 回调(运行在监听线程): 去重后经事件循环投递到 asyncio 队列."""

    def __init__(self, loop: asyncio.AbstractEventLoop, queue: asyncio.Queue, debounce: float = 0.4):
        self._loop = loop
        self._queue = queue
        self._debounce = debounce
        self._recent: dict[tuple, float] = {}
        self._lock = threading.Lock()
        # 队列满时置位: 消费端据此发一次全量刷新, 而非静默丢事件
        self.coalesced = False

    def _enqueue(self, payload: dict) -> None:
        try:
            self._queue.put_nowait(payload)
        except asyncio.QueueFull:
            self.coalesced = True

    def _emit(self, op: str, path: str, is_dir: bool, src: str | None = None) -> None:
        key = (op, path, is_dir)
        now = time.monotonic()
        with self._lock:
            last = self._recent.get(key)
            if last is not None and now - last < self._debounce:
                return
            self._recent[key] = now
            if len(self._recent) > 512:  # 防止字典无限增长
                cutoff = now - 5.0
                self._recent = {k: v for k, v in self._recent.items() if v >= cutoff}
        payload = {"op": op, "path": path, "kind": "dir" if is_dir else "file",
                   "dir": str(Path(path).parent)}
        if src is not None:
            payload["src"] = src
            payload["src_dir"] = str(Path(src).parent)
        self._loop.call_soon_threadsafe(self._enqueue, payload)

    def on_created(self, event: FileSystemEvent) -> None:
        self._emit("created", str(event.src_path), event.is_directory)

    def on_modified(self, event: FileSystemEvent) -> None:
        self._emit("modified", str(event.src_path), event.is_directory)

    def on_deleted(self, event: FileSystemEvent) -> None:
        self._emit("deleted", str(event.src_path), event.is_directory)

    def on_moved(self, event: FileSystemEvent) -> None:
        self._emit("moved", str(event.dest_path), event.is_directory, str(event.src_path))


@router.get("/watch")
async def watch_dir(
    request: Request,
    user: Annotated[User, Depends(get_current_user_or_query)],
    root: Annotated[Path, Depends(_resolve_readable_query)],
):
    """SSE: 递归监听目录变化, 事件形如 {op, path, kind, dir} (+ src/src_dir for moved).

    盘符根/根目录降级为非递归, 避免对整个磁盘递归建 Observer; 每用户并发监听数受限。
    """
    if not root.is_dir():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "目录不存在或不可访问")

    uid = user.id
    with _watch_lock:
        if _watch_counts.get(uid, 0) >= WATCH_MAX_PER_USER:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "同时监听的目录过多")
        _watch_counts[uid] = _watch_counts.get(uid, 0) + 1

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue(maxsize=2000)
    handler = _WatchHandler(loop, queue)
    recursive = not (root.parent == root)  # 根目录无法继续向上, 降级为非递归
    observer = Observer()
    observer.schedule(handler, str(root), recursive=recursive)
    observer.start()

    async def event_generator():
        try:
            yield {"event": "ready", "data": json.dumps(
                {"root": str(root), "recursive": recursive}, ensure_ascii=False)}
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield {"event": "ping", "data": ""}  # 保活
                    continue
                yield {"event": "change", "data": json.dumps(payload, ensure_ascii=False)}
                if handler.coalesced:
                    # 事件积压被队列丢弃过: 发一次合并刷新, 让前端重拉整棵树
                    handler.coalesced = False
                    yield {"event": "refresh", "data": json.dumps(
                        {"root": str(root)}, ensure_ascii=False)}
        finally:
            observer.stop()
            await asyncio.to_thread(observer.join, 2.0)
            with _watch_lock:
                _watch_counts[uid] = _watch_counts.get(uid, 0) - 1
                if _watch_counts[uid] <= 0:
                    _watch_counts.pop(uid, None)

    return EventSourceResponse(event_generator())
