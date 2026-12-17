"""
FastAPI 依赖注入模块 - 提供用户身份认证与权限校验的依赖项。

─────────────────────────────────────────────────────────────
模块定位：
  本模块是请求认证和授权的统一入口，通过 FastAPI 的 Depends 机制
  将认证逻辑注入到路由处理函数中，实现声明式安全控制。

Java 对标关系：
  | Python 组件                | Java 组件                              | 说明                  |
  |----------------------------|----------------------------------------|-----------------------|
  | get_current_user           | JwtAuthenticationFilter / SecurityContextHolder | 从请求中提取当前用户  |
  | get_optional_user          | @AuthenticationPrincipal(required=false)         | 可选的当前用户        |
  | PermissionChecker          | @PreAuthorize("hasAuthority(...)")              | 权限校验              |
  | PermissionCheckerOptional  | @PreAuthorize + 可选认证                         | 可选认证 + 权限校验   |
  | UserContext                | UserContextUtil (ThreadLocal)          | 用户上下文            |

认证优先级策略（get_current_user）：
  1. X-User-Id 请求头 ── 由 API 网关在鉴权后设置，优先级最高
                          用于微服务间调用时传递用户身份，避免重复解析 JWT
  2. Authorization: Bearer <token> ── 标准的 HTTP Bearer 认证头
  3. token 查询参数 ── 用于 WebSocket 连接或特定场景
  4. Cookie 中的 access_token ── 用于浏览器环境

安全设计要点：
  - 所有认证失败统一抛出 BusinessException 子类，由全局异常处理器统一处理
  - UserContext 是纯数据对象（dataclass），不含任何 ORM 依赖
  - PermissionChecker 是 callable 类，可与 Depends 无缝集成

使用示例：
  ```python
  # 需要认证的路由
  @router.get("/profile")
  async def get_profile(user: UserContext = Depends(get_current_user)):
      return {"user_id": user.user_id}

  # 可选认证的路由
  @router.get("/articles")
  async def list_articles(user: UserContext = Depends(get_optional_user)):
      ...

  # 需要特定权限的路由
  @router.post("/admin/action")
  async def admin_action(
      user: UserContext = Depends(get_current_user),
      _: None = Depends(PermissionChecker("admin:action")),
  ):
      ...
  ```
─────────────────────────────────────────────────────────────
"""
from typing import List, Optional
from dataclasses import dataclass, field

from loguru import logger
from fastapi import Header, Query, Depends, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from .exceptions import UnauthorizedException, ForbiddenException, TokenExpiredException
from .security import JWTHandler

# HTTP Bearer 安全方案：自动从 Authorization 头提取 Bearer 令牌
# auto_error=False：认证失败时不自动抛出 HTTP 403，而是返回 None，
# 由 get_current_user 自行处理异常逻辑，给出中文错误提示
bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class UserContext:
    """
    当前用户上下文 - 在请求生命周期内携带当前用户的身份信息。

    使用 dataclass 而非 Pydantic model，因为：
      - 性能更好（无验证开销）
      - 不参与 FastAPI 的请求/响应序列化
      - 仅作为请求处理流程中的内部数据载体

    Java 对标：
      - UserContextUtil: 通过 ThreadLocal 为每个请求线程绑定 LoginUser
      - 本模块通过 FastAPI 的依赖注入实现类似效果

    Attributes:
        user_id: 用户ID（雪花算法全局唯一ID）。0 表示未认证用户
        username: 用户名，可选
        avatar: 用户头像URL，可选
        permissions: 用户权限码列表，如 ["document:create", "user:manage"]
    """
    user_id: int
    username: Optional[str] = None
    avatar: Optional[str] = None
    permissions: List[str] = field(default_factory=list)

    @property
    def is_authenticated(self) -> bool:
        """
        判断当前用户是否已认证。

        认证标准：user_id > 0（有效用户的 ID 均为正数）。
        user_id == 0 表示未认证用户（如 get_optional_user 的回退值）。

        Returns:
            bool: True 表示已认证
        """
        return self.user_id > 0


def bind_user_to_request(request: Optional[Request], user: "UserContext") -> "UserContext":
    """把已认证用户写入 request.state，供操作日志切面读取。

    对应 Java ``UserContextUtil``（ThreadLocal 保存当前用户）——
    Python 中把用户挂到当前请求的 state 上，操作日志装饰器可从
    ``scope["state"]["user"]`` 取到用户ID/用户名。
    """
    if request is not None:
        try:
            request.state.user = user
        except Exception:
            pass
    return user


async def get_current_user(
    authorization: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    token: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    x_username: Optional[str] = Header(None, alias="X-Username"),
    request: Request = None,
) -> UserContext:
    """
    从请求中提取当前认证用户，若未认证则抛出异常。

    此函数是 FastAPI 的依赖项，用于所有需要登录态的路由。

    认证来源（按优先级降序）：
      1. X-User-Id 请求头（最高优先级）── 由网关层设置，用于微服务间调用
      2. Authorization: Bearer <token>   ── 标准 HTTP 认证方式
      3. Query 参数 ?token=<token>       ── WebSocket / 特定场景
      4. Cookie access_token             ── 浏览器场景

    为什么 X-User-Id 优先级最高：
      网关（Gateway）在请求到达前已完成 JWT 验证，将 userId 写入
      X-User-Id 头。后端服务信任网关，可跳过重复的 JWT 解析，
      同时避免因服务间时钟偏差导致的 JWT 验证问题。

    Args:
        authorization: HTTP Bearer 认证凭证，由 bearer_scheme 自动提取
        token: URL 查询参数中的令牌（如 /api?token=xxx）
        x_user_id: 由 API 网关设置的用户ID头
        request: FastAPI Request 对象，用于读取 Cookie

    Returns:
        UserContext: 包含当前用户ID、用户名、头像的上下文对象

    Raises:
        UnauthorizedException: 所有认证来源均未提供有效凭据
        TokenExpiredException: JWT 令牌已过期
    """
    # ── 优先级1：X-User-Id 请求头（网关传递） ──
    # 场景：API 网关在请求到达服务前已完成认证，将 userId 写入请求头
    # 优势：避免每个微服务重复解析 JWT，减少开销
    if x_user_id:
        try:
            uid = int(x_user_id)
            logger.debug(f"通过 X-User-Id 头获取用户身份: userId={uid}, username={x_username}")
            return bind_user_to_request(request, UserContext(user_id=uid, username=x_username))
        except (ValueError, TypeError):
            logger.warning(f"X-User-Id 头值无效: {x_user_id}")
            pass

    # ── 优先级2 & 3：Bearer Token / Query Token ──
    # 先尝试从 Authorization 头提取，再尝试查询参数
    token_str = None
    if authorization:
        token_str = authorization.credentials
    elif token:
        token_str = token

    if not token_str:
        # 令牌为空时不能立即抛出异常，还需检查 Cookie 来源
        logger.debug("未在 Authorization 头或查询参数中找到令牌，尝试 Cookie 方式")

    # ── 优先级4：Cookie 中的 access_token ──
    # 浏览器环境可能将 token 存储在 Cookie 中
    if not token_str and request:
        token_str = request.cookies.get("access_token")
        if token_str:
            logger.debug("从 Cookie 中获取到 access_token")

    # 所有来源均未找到有效令牌 → 认证失败
    if not token_str:
        logger.warning("认证失败：未提供任何有效凭据")
        raise UnauthorizedException("请先登录")

    # ── 解析并验证 JWT ──
    claims = JWTHandler.decode_token(token_str)
    if claims is None:
        logger.warning("认证失败：JWT 解码失败或令牌已过期")
        raise UnauthorizedException("Token无效或已过期")

    # ── 从 JWT claims 提取用户信息 ──
    user_id = claims.get("userId")
    username = claims.get("username")
    avatar = claims.get("avatar")

    if user_id is None:
        logger.error("JWT 中缺少 userId 字段")
        raise UnauthorizedException("Token无效")

    logger.debug(f"用户认证成功: userId={user_id}, username={username}")
    return bind_user_to_request(
        request,
        UserContext(
            user_id=int(user_id),
            username=username,
            avatar=avatar,
        ),
    )


async def get_optional_user(
    authorization: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    token: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
    x_username: Optional[str] = Header(None, alias="X-Username"),
    request: Request = None,
) -> UserContext:
    """
    获取当前用户（可选认证）。

    与 get_current_user 的区别：
      - 认证成功 → 返回正常的 UserContext
      - 认证失败 → 返回 user_id=0 的匿名 UserContext，不抛出异常

    适用场景：
      - 公开内容接口，但需要根据登录状态展示不同内容
      - 评论列表（未登录可看，登录后显示"我的"标记）
      - 文档内容（未登录可看，登录后记录浏览历史）

    Args:
        authorization: HTTP Bearer 认证凭证
        token: URL 查询参数中的令牌
        x_user_id: 网关传递的用户ID
        request: FastAPI Request 对象

    Returns:
        UserContext: 已认证用户的上下文，或 user_id=0 的匿名上下文
    """
    try:
        return await get_current_user(authorization, token, x_user_id, request)
    except (UnauthorizedException, TokenExpiredException):
        logger.debug("可选认证：用户未登录，返回匿名用户上下文")
        return bind_user_to_request(request, UserContext(user_id=0))


class PermissionChecker:
    """
    权限校验器 - 检查当前用户是否拥有指定权限码。

    这是一个可调用类（实现了 __call__ 方法），可以直接作为 FastAPI 的 Depends 参数，
    实现与 Java @PreAuthorize("hasAuthority('xxx')") 注解等价的功能。

    Java 对标：
      - @PreAuthorize("hasAuthority('document:create')")
      - @PreAuthorize("hasRole('ADMIN')")

    使用方式：
      ```python
      @router.post("/documents")
      async def create_document(
          user: UserContext = Depends(get_current_user),
          _: None = Depends(PermissionChecker("document:create")),
      ):
          ...
      ```

    注意：权限数据来自 UserContext.permissions 列表，
          该列表应由调用方在认证流程中从数据库或缓存加载后设置。
          本校验器不负责加载权限数据。

    Attributes:
        permission: 需要校验的权限码，如 "document:create", "user:manage"
    """

    def __init__(self, permission: str):
        """
        初始化权限校验器。

        Args:
            permission: 权限码字符串，格式通常为 "模块:操作"
                       例如 "document:create", "user:delete", "statistics:view"
        """
        self.permission = permission

    async def __call__(self, user: UserContext = Depends(get_current_user)):
        """
        执行权限校验。

        先检查用户是否拥有任何权限（permissions 列表非空），
        再检查指定的权限码是否在权限列表中。

        Args:
            user: 由 get_current_user 注入的当前用户上下文

        Raises:
            ForbiddenException: 用户未登录、无权限或缺少指定权限
        """
        # 检查用户是否拥有权限数据（空列表 = 未加载权限或无任何权限）
        if not user.permissions:
            logger.warning(f"用户 {user.user_id} 无权访问：权限列表为空")
            raise ForbiddenException("无权限访问")
        # 检查是否包含指定的权限码
        if self.permission not in user.permissions:
            logger.warning(
                f"用户 {user.user_id} 缺少权限: {self.permission}，"
                f"当前权限: {user.permissions}"
            )
            raise ForbiddenException(f"缺少权限: {self.permission}")
        logger.debug(f"用户 {user.user_id} 权限校验通过: {self.permission}")


class PermissionCheckerOptional(PermissionChecker):
    """
    可选认证的权限校验器。

    与 PermissionChecker 的区别：
      - 使用 get_optional_user 作为用户注入源
      - 如果用户未登录（user_id == 0），直接拒绝

    适用场景：
      公开接口中某些操作需要特定权限（如：查看文档免费，
      但下载文档需要登录 + document:download 权限）

    使用方式：
      ```python
      @router.get("/documents/{id}/download")
      async def download_document(
          id: int,
          user: UserContext = Depends(get_optional_user),
          _: None = Depends(PermissionCheckerOptional("document:download")),
      ):
          ...
      ```
    """

    async def __call__(self, user: UserContext = Depends(get_optional_user)):
        """
        执行可选认证的权限校验。

        流程：
          1. 检查用户是否已认证（user_id > 0）
          2. 委托父类 PermissionChecker 检查具体权限

        Args:
            user: 由 get_optional_user 注入的用户上下文（可能为匿名）

        Raises:
            ForbiddenException: 未登录或缺少权限
        """
        # 首先检查用户是否已认证（get_optional_user 未认证时返回 user_id=0）
        if user.user_id == 0:
            logger.warning(f"权限校验拒绝：未认证用户尝试访问需要 {self.permission} 权限的资源")
            raise ForbiddenException("无权限访问")
        # 委托父类进行具体权限码的匹配
        await super().__call__(user)
