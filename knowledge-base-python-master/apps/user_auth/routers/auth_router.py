"""
认证路由模块 (Auth Router)

对应 Java 项目中的 AuthController，提供以下 REST 端点：
- POST /auth/login           — 用户登录，返回 JWT Token
- POST /auth/register        — 用户注册
- POST /auth/refresh         — 刷新 Token
- POST /auth/logout          — 注销登录（黑名单 Token）
- POST /auth/validate         — 校验 Token 有效性
- GET  /auth/me              — 获取当前登录用户信息
- GET  /auth/user            — 根据 X-User-Id Header 获取用户（内部服务调用）
- GET  /auth/verify-email    — 验证邮箱 Token
- POST /auth/password/reset/send-code  — 发送密码重置验证码
- POST /auth/password/reset/verify-code — 验证重置验证码
- POST /auth/password/reset   — 重置密码
- POST /auth/password/change  — 修改密码（需登录）
- GET  /auth/users/by-role    — 根据角色编码获取用户列表
- GET  /auth/reviewer-ids     — 获取所有审阅者用户ID

Token 管理说明：
  登录时生成 access_token 和 refresh_token，access_token 过期后使用
  refresh_token 换取新的 token 对；logout 时将 token 加入 Redis 黑名单。
"""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Body, Depends, Header, Query, Request
from loguru import logger

from common.result import Result, ResultCode
from common.security import JWTHandler
from common.deps import get_current_user, UserContext
from common.exceptions import BusinessException, UnauthorizedException
from common.redis import get_redis
from common.constants import Constants
from common.serializer import model_to_dict
from apps.user_auth.models import User, Role, UserRole
from apps.user_auth.services.user_service import UserService
from apps.user_auth.services.email_service import EmailService
from apps.user_auth.schemas.auth import (
    LoginDTO,
    RegisterDTO,
    LoginVO,
    TokenRefreshDTO,
    TokenValidateVO,
    PasswordResetSendCodeDTO,
    PasswordResetVerifyCodeDTO,
    PasswordResetDTO,
    ChangePasswordDTO,
)

router = APIRouter(tags=["Auth"])

# 序列化 User 时需排除的敏感字段（DB 列名，snake_case）
_USER_SENSITIVE_FIELDS = {"password", "activation_token", "activation_token_expiry"}

# /me 端点需额外排除的字段 — 这些列存在于 DB 表但不在 Java UserVO 中
_USER_ME_EXCLUDE_FIELDS = _USER_SENSITIVE_FIELDS | {
    "email_verified", "tenant_id", "deleted", "create_by", "update_by",
}


# ===========================================================================
# 辅助函数 (Helpers)
# ===========================================================================

async def _blacklist_token(token: str) -> None:
    """
    将 Token 加入 Redis 黑名单

    从 Token 中解析出过期时间，计算剩余有效时间，
    在 Redis 中设置相同 TTL 的黑名单标记。

    Args:
        token: 需要黑名单化的 JWT Token 字符串
    """
    # 解码 Token 获取过期时间
    claims = JWTHandler.decode_token(token)
    if claims is None:
        return
    exp = claims.get("exp")
    if exp is not None:
        from datetime import datetime as dt
        # 计算剩余有效秒数
        remaining = int(exp - dt.now(timezone.utc).timestamp())
        if remaining > 0:
            redis = await get_redis()
            await redis.setex(
                f"{Constants.TOKEN_CACHE_PREFIX}blacklist:{token}",
                remaining,
                "1",
            )
            logger.debug(f"Token 已加入黑名单，剩余 {remaining}s")


async def _is_token_blacklisted(token: str) -> bool:
    """
    检查 Token 是否在黑名单中

    Args:
        token: 待检查的 JWT Token 字符串

    Returns:
        bool: True 表示已被拉黑，不应通过认证
    """
    redis = await get_redis()
    return await redis.exists(f"{Constants.TOKEN_CACHE_PREFIX}blacklist:{token}") > 0


# ===========================================================================
# 辅助函数 - 构建 Java UserInfo 格式的用户信息
# ===========================================================================

async def _build_user_info(user) -> dict:
    """构建 Java LoginVO.UserInfo 格式的用户信息字典。

    对应 Java 中 LoginVO.UserInfo 类的字段:
    userId, username, nickname, email, phone, avatar, gender, roles, permissions

    Args:
        user: User ORM 对象

    Returns:
        dict: Java 兼容格式的用户信息
    """
    # 获取用户角色列表
    roles = await UserService.get_user_roles(user.id)
    role_list = [r.role_code for r in roles] if roles else []

    # 获取用户权限列表（get_user_permissions 直接返回 List[str]）
    permission_list = await UserService.get_user_permissions(user.id) or []

    return {
        "userId": str(user.id) if user.id else None,
        "username": user.username,
        "nickname": user.nickname if hasattr(user, 'nickname') and user.nickname else user.username,
        "email": user.email,
        "phone": user.phone,
        "avatar": user.avatar,
        "gender": user.gender if hasattr(user, 'gender') else 0,
        "roles": role_list,
        "permissions": permission_list,
    }


# ===========================================================================
# POST /auth/login — 用户登录
# 对应 Java: AuthController.login(LoginDTO)
# ===========================================================================

@router.post("/login")
async def login(dto: LoginDTO) -> Result:
    """
    用户登录

    验证用户名和密码，成功后返回 JWT access_token 和 refresh_token。
    Token 同时写入 Redis 缓存，支持快速校验和黑名单机制。

    Args:
        dto: 登录请求体，包含 username 和 password

    Returns:
        Result: 成功返回 LoginVO（含 Token），失败返回错误信息
    """
    # 调用认证服务验证用户名密码
    user, error_msg = await UserService.authenticate(dto.username, dto.password)
    if user is None:
        logger.warning(f"登录失败：用户 '{dto.username}' — {error_msg}")
        return Result.error(
            code=ResultCode.USERNAME_OR_PASSWORD_ERROR,
            message=error_msg or "用户名或密码错误",
        ).model_dump()

    # 生成 JWT Token 对
    access_token = JWTHandler.create_access_token(
        user_id=user.id,
        username=user.username,
        avatar=user.avatar,
    )
    refresh_token = JWTHandler.create_refresh_token(user_id=user.id)

    # 将 Token 缓存到 Redis（用于快速校验和黑名单管理）
    redis = await get_redis()
    await redis.setex(
        f"{Constants.TOKEN_CACHE_PREFIX}access:{access_token}",
        JWTHandler.ACCESS_EXPIRATION,
        str(user.id),
    )
    await redis.setex(
        f"{Constants.TOKEN_CACHE_PREFIX}refresh:{refresh_token}",
        JWTHandler.REFRESH_EXPIRATION,
        str(user.id),
    )

    # 构建用户信息（不包含密码）
    user_info = await _build_user_info(user)

    logger.info(f"用户 '{user.username}' (ID={user.id}) 登录成功")
    return Result.success(message="登录成功", data={
        "accessToken": access_token,
        "refreshToken": refresh_token,
        "tokenType": "Bearer",
        "expiresIn": JWTHandler.ACCESS_EXPIRATION,
        "userInfo": user_info,
    }).model_dump()


# ===========================================================================
# POST /auth/register — 用户注册
# 对应 Java: AuthController.register(RegisterDTO)
# ===========================================================================

@router.post("/register")
async def register(dto: RegisterDTO) -> Result:
    """
    用户注册

    与 Java AuthController.register(RegisterDTO) 完全一致：
    1. 校验两次密码一致、用户名/邮箱/手机号唯一性
    2. 创建用户（status=0 待激活，email_verified=0）
    3. 生成激活令牌（UUID），24 小时有效期
    4. 分配默认角色 ROLE_USER
    5. 发送激活 HTML 邮件（含渐变色激活按钮）
    6. 邮件发送失败则回滚注册数据

    Args:
        dto: 注册请求体，包含 username、password、confirmPassword、email、realName 等

    Returns:
        Result: 成功返回 RegisterVO {userId, emailVerificationRequired, message}
    """
    try:
        register_vo = await UserService.register(dto)
        logger.info(f"新用户注册成功：'{dto.username}' (ID={register_vo['userId']})")
        return Result.success(data=register_vo).model_dump()
    except BusinessException as e:
        return Result.error(code=e.code, message=e.message).model_dump()


# ===========================================================================
# POST /auth/refresh — 刷新 Token
# 对应 Java: AuthController.refreshToken(TokenRefreshDTO)
# ===========================================================================

@router.post("/refresh")
async def refresh_token(
    refreshToken: str = Query(None, alias="refreshToken", description="刷新令牌（查询参数，与前端一致）"),
    dto: Optional[TokenRefreshDTO] = Body(None),
) -> Result:
    """
    刷新 JWT Token

    使用有效的 refresh_token 换取新的 access_token 和 refresh_token。
    旧的 refresh_token 会被加入黑名单。

    优先从查询参数 refreshToken 获取（与前端对齐），
    其次从请求体 refresh_token 获取（兼容 API 调用）。

    Args:
        dto: Token 刷新请求体（可选，兼容请求体模式）
        refreshToken: 刷新令牌（查询参数，前端使用此方式）

    Returns:
        Result: 成功返回新的 LoginVO（含 Token 对），失败返回错误信息
    """
    # 优先取查询参数，其次取请求体
    token_str = refreshToken
    if not token_str and dto and dto.refresh_token:
        token_str = dto.refresh_token
    if not token_str:
        logger.warning("Token 刷新失败：未提供 refresh_token")
        return Result.error(
            code=ResultCode.TOKEN_INVALID,
            message="请提供Refresh Token",
        ).model_dump()

    # 解码并验证 refresh_token
    claims = JWTHandler.decode_token(token_str)
    if claims is None:
        logger.warning("Token 刷新失败：refresh_token 无效或已过期")
        return Result.error(
            code=ResultCode.TOKEN_INVALID,
            message="Refresh Token无效或已过期",
        ).model_dump()

    # 确认 Token 类型为 "refresh"
    if claims.get("type") != "refresh":
        logger.warning("Token 刷新失败：Token 类型不是 refresh")
        return Result.error(
            code=ResultCode.TOKEN_INVALID,
            message="非法的Token类型",
        ).model_dump()

    # 提取用户ID并验证用户是否仍存在
    user_id = claims.get("userId")
    if user_id is None:
        logger.error("Token 刷新失败：Token 中缺少 userId")
        return Result.error(
            code=ResultCode.TOKEN_INVALID,
            message="Token数据异常",
        ).model_dump()

    user = await UserService.get_user_by_id(int(user_id))
    if user is None:
        logger.warning(f"Token 刷新失败：用户 ID={user_id} 不存在")
        return Result.error(
            code=ResultCode.USER_NOT_EXIST,
            message="用户不存在",
        ).model_dump()

    # 生成新的 Token 对
    new_access_token = JWTHandler.create_access_token(
        user_id=user.id,
        username=user.username,
        avatar=user.avatar,
    )
    new_refresh_token = JWTHandler.create_refresh_token(user_id=user.id)

    # 缓存新 Token 到 Redis
    redis = await get_redis()
    await redis.setex(
        f"{Constants.TOKEN_CACHE_PREFIX}access:{new_access_token}",
        JWTHandler.ACCESS_EXPIRATION,
        str(user.id),
    )
    await redis.setex(
        f"{Constants.TOKEN_CACHE_PREFIX}refresh:{new_refresh_token}",
        JWTHandler.REFRESH_EXPIRATION,
        str(user.id),
    )

    # 将旧的 refresh_token 加入黑名单
    await _blacklist_token(token_str)

    # 构建用户信息（Java LoginVO.UserInfo 格式）
    user_info = await _build_user_info(user)

    logger.info(f"用户 ID={user.id} Token 刷新成功")
    return Result.success(message="Token刷新成功", data={
        "accessToken": new_access_token,
        "refreshToken": new_refresh_token,
        "tokenType": "Bearer",
        "expiresIn": JWTHandler.ACCESS_EXPIRATION,
        "userInfo": user_info,
    }).model_dump()


# ===========================================================================
# POST /auth/logout — 注销登录
# 对应 Java: AuthController.logout()
# ===========================================================================

@router.post("/logout")
async def logout(
    user: UserContext = Depends(get_current_user),
    request: Request = None,
) -> Result:
    """
    注销登录

    从 Authorization Header 中提取当前 access_token 并加入黑名单。
    需要登录状态（通过 get_current_user 依赖）。

    Args:
        user: 当前登录用户上下文（由依赖注入）
        request: FastAPI Request 对象，用于获取请求头

    Returns:
        Result: 成功消息
    """
    # 从 Authorization Header 提取 Token
    token_str = None
    if request:
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token_str = auth[7:]

    # 将 Token 加入黑名单使其立即失效
    if token_str:
        await _blacklist_token(token_str)
        logger.info(f"用户 {user.user_id} 已注销，Token 已加入黑名单")

    return Result.success(message="已登出").model_dump()


# ===========================================================================
# POST /auth/validate — 校验 Token
# 对应 Java: AuthController.validateToken()
# ===========================================================================

@router.post("/validate")
async def validate_token(
    dto: dict = None,
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> Result:
    """
    校验 Token 有效性

    接受请求体中的 token 字段或 Authorization Header 中的 Bearer Token。
    同时检查 Token 是否在黑名单中。

    Args:
        dto: 请求体 dict，可包含 "token" 字段
        authorization: Authorization Header 值

    Returns:
        Result: 返回 TokenValidateVO 格式数据 {valid, user_id, username}
    """
    token_str = None

    # 先从请求体中获取 token
    if dto and isinstance(dto, dict) and dto.get("token"):
        token_str = dto["token"]
    # 再从 Authorization Header 中获取
    elif authorization and authorization.startswith("Bearer "):
        token_str = authorization[7:]

    # 没有提供 token 则直接返回无效
    if not token_str:
        return Result.success(
            data={"valid": False, "userId": None, "username": None}
        ).model_dump()

    # 检查 Token 是否在黑名单中
    if await _is_token_blacklisted(token_str):
        logger.debug("Token 校验：已在黑名单中")
        return Result.success(
            data={"valid": False, "userId": None, "username": None}
        ).model_dump()

    # 解码验证 Token 签名和有效期
    claims = JWTHandler.decode_token(token_str)
    if claims is None:
        logger.debug("Token 校验：解码失败")
        return Result.success(
            data={"valid": False, "userId": None, "username": None}
        ).model_dump()

    user_id = claims.get("userId")
    username = claims.get("username")

    logger.debug(f"Token 校验通过：user_id={user_id}, username={username}")
    return Result.success(
        data={
            "valid": True,
            "userId": int(user_id) if user_id else None,
            "username": username,
        }
    ).model_dump()


# ===========================================================================
# GET /auth/me — 获取当前用户信息
# 对应 Java: AuthController.me()
# ===========================================================================

@router.get("/me")
async def get_current_user_info(
    user: UserContext = Depends(get_current_user),
) -> Result:
    """
    获取当前登录用户的完整信息（含角色和权限列表）

    需要登录状态。

    Args:
        user: 当前登录用户上下文（由依赖注入）

    Returns:
        Result: 包含用户信息、角色列表（string[]）、权限列表（string[]），格式与 Java UserVO 完全一致
    """
    # 从数据库获取用户
    db_user = await UserService.get_user_by_id(user.user_id)
    if db_user is None:
        logger.warning(f"获取当前用户失败：ID={user.user_id} 不存在")
        return Result.error(
            code=ResultCode.USER_NOT_EXIST,
            message="用户不存在",
        ).model_dump()

    # 获取用户角色列表（ORM 对象）
    roles = await UserService.get_user_roles(user.user_id)

    # 获取用户权限列表（string[]，与 Java UserVO.permissions 一致）
    permissions = await UserService.get_user_permissions(user.user_id)

    # 序列化为字典，排除 Java UserVO 中不存在的字段
    user_info = model_to_dict(db_user, exclude=_USER_ME_EXCLUDE_FIELDS)

    # roles: Java 返回 List<String>（角色编码列表），不是对象列表
    user_info["roles"] = [r.role_code for r in roles]

    # permissions: Java 返回 List<String>
    user_info["permissions"] = permissions

    # role: 主角色编码（单个字符串）
    user_info["role"] = roles[0].role_code if roles else None

    # Java UserVO 有但 Python User 模型缺少的字段
    user_info["nickname"] = db_user.username
    user_info["gender"] = 0

    logger.info(f"已获取当前用户信息: username={db_user.username}, roles={user_info['roles']}")
    return Result.success(data=user_info).model_dump()


# ===========================================================================
# GET /auth/user — 根据 X-User-Id Header 获取用户
# 对应 Java: Feign 内部服务调用
# ===========================================================================

@router.get("/user")
async def get_user_by_header(
    x_user_id: str = Header(..., alias="X-User-Id"),
) -> Result:
    """
    通过 X-User-Id Header 获取用户信息

    供网关或其他微服务通过 Feign/HTTP 内部调用，
    根据请求头中的用户 ID 查询用户信息。

    Args:
        x_user_id: X-User-Id 请求头，包含用户ID

    Returns:
        Result: 用户信息字典
    """
    # 解析用户ID
    try:
        uid = int(x_user_id)
    except (ValueError, TypeError):
        logger.warning(f"get_user_by_header: 无效的 X-User-Id '{x_user_id}'")
        return Result.error(
            code=ResultCode.PARAM_ERROR,
            message="无效的X-User-Id",
        ).model_dump()

    user = await UserService.get_user_by_id(uid)
    if user is None:
        logger.warning(f"get_user_by_header: 用户 ID={uid} 不存在")
        return Result.error(
            code=ResultCode.USER_NOT_EXIST,
            message="用户不存在",
        ).model_dump()

    user_info = model_to_dict(user, exclude=_USER_SENSITIVE_FIELDS)
    return Result.success(data=user_info).model_dump()


# ===========================================================================
# GET /auth/verify-email — 邮箱验证
# 对应 Java: AuthController.verifyEmail(token)
# ===========================================================================

@router.get("/verify-email")
async def verify_email(token: str = Query(..., description="邮箱激活令牌")) -> Result:
    """
    验证邮箱并激活账户

    与 Java AuthController.verifyEmail(token) 完全一致：
    1. 根据激活令牌查找用户
    2. 检查令牌是否过期（24 小时有效期）
    3. 检查是否已激活
    4. 激活账户（email_verified=1, status=1, 清除激活令牌）

    Args:
        token: 激活令牌（来自邮件中的激活链接查询参数）

    Returns:
        Result: 激活成功消息
    """
    try:
        message = await UserService.verify_email(token)
    except BusinessException as e:
        return Result.error(code=e.code, message=e.message).model_dump()

    return Result.success(data=message).model_dump()


# ===========================================================================
# POST /auth/password/reset/send-code — 发送密码重置验证码
# 对应 Java: AuthController.sendResetCode()
# ===========================================================================

@router.post("/password/reset/send-code")
async def send_reset_code(dto: PasswordResetSendCodeDTO) -> Result:
    """
    发送密码重置验证码到邮箱

    与 Java AuthController.sendResetCode() 完全一致：
    1. 校验邮箱是否已注册 → 未注册返回错误
    2. 检查 60 秒冷却期 → 冷却期内返回错误
    3. 生成 6 位验证码，存入 Redis（10 分钟）
    4. 通过 SMTP 发送 HTML 格式邮件

    Args:
        dto: 包含接收验证码的邮箱地址

    Returns:
        Result: 与 Java 一致，成功时返回 Result.success() （无 message）
    """
    try:
        await EmailService.send_password_reset_code(str(dto.email))
    except BusinessException as e:
        return Result.error(code=e.code, message=e.message).model_dump()

    return Result.success().model_dump()


# ===========================================================================
# POST /auth/password/reset/verify-code — 验证重置验证码
# 对应 Java: AuthController.verifyResetCode()
# ===========================================================================

@router.post("/password/reset/verify-code")
async def verify_reset_code(dto: PasswordResetVerifyCodeDTO) -> Result:
    """
    验证密码重置验证码

    比较用户提交的验证码与 Redis 中存储的验证码。
    验证通过后设置 verified 标记（10 分钟有效期，供实际重置使用）。

    Args:
        dto: 包含邮箱和 6 位验证码

    Returns:
        Result: 验证结果
    """
    try:
        await EmailService.verify_reset_code(str(dto.email), dto.code)
    except BusinessException as e:
        return Result.error(code=e.code, message=e.message).model_dump()

    return Result.success(message="验证码验证成功").model_dump()


# ===========================================================================
# POST /auth/password/reset — 重置密码
# 对应 Java: AuthController.resetPassword()
# ===========================================================================

@router.post("/password/reset")
async def reset_password(dto: PasswordResetDTO) -> Result:
    """
    重置密码

    需要先通过 verify-code 接口验证邮箱验证码。
    验证通过后调用此接口完成密码重置。

    Args:
        dto: 包含邮箱、已验证通过的验证码、新密码

    Returns:
        Result: 重置结果
    """
    try:
        await EmailService.reset_password(
            str(dto.email), dto.code, dto.new_password
        )
    except BusinessException as e:
        return Result.error(code=e.code, message=e.message).model_dump()

    return Result.success(message="密码重置成功").model_dump()


# ===========================================================================
# POST /auth/password/change — 修改密码（需登录）
# 对应 Java: AuthController.changePassword()
# ===========================================================================

@router.post("/password/change")
async def change_password(
    dto: ChangePasswordDTO,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """
    修改密码（已登录用户）

    需要提供原密码进行验证，再设置新密码。

    Args:
        dto: 包含原密码和新密码
        user: 当前登录用户上下文（由依赖注入）

    Returns:
        Result: 修改结果
    """
    try:
        await UserService.change_password(user.user_id, dto.old_password, dto.new_password)
    except BusinessException as e:
        logger.warning(f"密码修改失败：用户 ID={user.user_id} — {e.message}")
        return Result.error(code=e.code, message=e.message).model_dump()

    logger.info(f"用户 ID={user.user_id} 密码修改成功")
    return Result.success(message="密码修改成功").model_dump()


# ===========================================================================
# GET /auth/users/by-role — 根据角色获取用户
# 对应 Java: AuthController.getUsersByRole()
# ===========================================================================

@router.get("/users/by-role")
async def get_users_by_role(role_code: str = Query(..., description="角色编码")) -> Result:
    """
    根据角色编码获取用户 ID 列表

    用于跨模块服务调用，如获取审阅者列表、管理员列表等。

    Args:
        role_code: 角色唯一编码（如 "admin"、"reviewer"）

    Returns:
        Result: 用户 ID 列表
    """
    user_ids = await UserService.get_user_ids_by_role(role_code)
    logger.debug(f"查询角色 '{role_code}' 的用户：{len(user_ids)} 人")
    return Result.success(data=user_ids).model_dump()


# ===========================================================================
# GET /auth/reviewer-ids — 获取审阅者用户ID
# 对应 Java: AuthController.getReviewerIds()
# ===========================================================================

@router.get("/reviewer-ids")
async def get_reviewer_ids() -> Result:
    """
    获取所有审阅者用户 ID

    审阅者角色包括：reviewer、review、approver、approve，
    以及所有 admin 用户。

    Returns:
        Result: 去重后的审阅者用户ID列表
    """

    # 常见的审阅者角色编码
    reviewer_codes = ["reviewer", "review", "approver", "approve"]

    all_ids: set[int] = set()
    # 收集审阅者角色的用户
    for code in reviewer_codes:
        ids = await UserService.get_user_ids_by_role(code)
        all_ids.update(ids)

    # 也包含 admin 角色的用户
    admin_ids = await UserService.get_user_ids_by_role("admin")
    all_ids.update(admin_ids)

    logger.debug(f"审阅者查询：共 {len(all_ids)} 人")
    return Result.success(data=list(all_ids)).model_dump()
