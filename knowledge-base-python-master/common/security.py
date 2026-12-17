"""
JWT 令牌管理 与 密码加解密工具。

─────────────────────────────────────────────────────────────
模块定位：
  本模块是认证安全层的核心组件，提供两大类功能：
  1. JWT 令牌的生成、解析、验证、刷新
  2. 密码的 BCrypt 哈希加密与验证

Java 对标关系：
  | Python 类          | Java 类                    | 说明               |
  |--------------------|----------------------------|--------------------|
  | JWTHandler         | JwtTokenUtil / JwtConfig   | JWT 令牌工具       |
  | PasswordHandler    | PasswordUtil / BCryptPasswordEncoder | 密码处理   |

JWTHandler 核心设计：
  ┌──────────────────────────────────────────────────┐
  │ 访问令牌 (Access Token)                          │
  │ - 有效期短（默认7200秒 = 2小时）                  │
  │ - 携带用户基本信息（userId, username, avatar）    │
  │ - 用于 API 请求的身份认证                         │
  ├──────────────────────────────────────────────────┤
  │ 刷新令牌 (Refresh Token)                         │
  │ - 有效期长（默认604800秒 = 7天）                  │
  │ - 仅携带 userId，不含用户信息                     │
  │ - 用于在 Access Token 过期后获取新的 Access Token │
  │ - type 字段区分 token 类型，防止 Access Token     │
  │   被当作 Refresh Token 使用                       │
  └──────────────────────────────────────────────────┘

JWT Payload 结构：
  {
    "userId": <用户ID>,
    "type": "access" | "refresh",    // 令牌类型标识
    "sub": "<用户ID字符串>",           // JWT 标准主题字段
    "iss": "<签发者>",                // JWT 标准签发者字段
    "iat": "<签发时间>",              // JWT 标准签发时间字段
    "exp": "<过期时间>",              // JWT 标准过期时间字段
    "username": "<用户名>",           // 仅 Access Token
    "avatar": "<头像URL>"            // 仅 Access Token
  }

PasswordHandler 说明：
  使用 bcrypt 库直接调用，与 Java 的 BCryptPasswordEncoder 完全兼容。
  bcrypt 是工业级密码哈希算法，具有以下特性：
  - 内建盐值（salt），每次哈希结果不同
  - 计算消耗可配置（cost factor），默认 rounds=12
  - 结果格式：$2b$<rounds>$<22char_salt+31char_hash>
  - 支持验证 Java 生成的 $2a$ 格式哈希（checkpw 自动处理）
─────────────────────────────────────────────────────────────
"""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from loguru import logger
from jose import jwt, JWTError
import bcrypt

from config import settings


class JWTHandler:
    """
    JWT 令牌处理器 - 负责令牌的生成、解析、验证与刷新。

    采用纯类方法设计，无需实例化即可使用。
    所有方法均为 classmethod，通过 cls.SECRET 等类属性共享配置。

    Java 对标：
      - JwtTokenUtil: createToken(), parseToken(), validateToken()
      - JwtConfig: SECRET, EXPIRATION, ISSUER 配置

    使用的 JWT 库：python-jose (与 Java 的 io.jsonwebtoken / nimbus-jose-jwt 对应)
    签名算法：HS256 (HMAC-SHA256)，与 Java 端保持一致
    """

    # ── 令牌配置（从应用配置中读取） ──
    SECRET = settings.jwt_secret                         # JWT 签名密钥（HMAC-SHA256）
    ALGORITHM = "HS256"                                  # 签名算法
    ISSUER = settings.jwt_issuer                         # 签发者标识
    ACCESS_EXPIRATION = settings.jwt_expiration           # 访问令牌有效期（秒）
    REFRESH_EXPIRATION = settings.jwt_refresh_expiration  # 刷新令牌有效期（秒）

    @classmethod
    def create_access_token(
        cls,
        user_id: int,
        username: Optional[str] = None,
        avatar: Optional[str] = None,
        expires_delta: Optional[int] = None,
    ) -> str:
        """
        生成访问令牌 (Access Token)。

        访问令牌有效期短，携带用户基本信息，用于每次 API 请求的身份验证。

        Args:
            user_id: 用户ID（雪花算法生成的唯一ID）
            username: 用户名，可选。用于前端展示、日志追踪
            avatar: 用户头像URL，可选。前端可直接从 token 解析展示
            expires_delta: 自定义有效期（秒），默认使用 ACCESS_EXPIRATION

        Returns:
            str: 编码后的 JWT 字符串（Bearer Token）
        """
        return cls._generate_token(
            user_id=user_id,
            username=username,
            avatar=avatar,
            token_type="access",
            expires_delta=expires_delta or cls.ACCESS_EXPIRATION,
        )

    @classmethod
    def create_refresh_token(cls, user_id: int) -> str:
        """
        生成刷新令牌 (Refresh Token)。

        刷新令牌有效期长，仅携带 userId，用于安全地更新过期的 Access Token。
        注意：Refresh Token 不包含 username 和 avatar 信息。

        Args:
            user_id: 用户ID

        Returns:
            str: 编码后的 JWT 刷新令牌字符串
        """
        return cls._generate_token(
            user_id=user_id,
            token_type="refresh",
            expires_delta=cls.REFRESH_EXPIRATION,
        )

    @classmethod
    def _generate_token(
        cls,
        user_id: int,
        username: Optional[str] = None,
        avatar: Optional[str] = None,
        token_type: str = "access",
        expires_delta: int = 7200,
    ) -> str:
        """
        内部方法：构建 JWT 载荷并编码为令牌字符串。

        此为所有令牌生成的统一入口，通过 token_type 区分 Access/Refresh。

        Args:
            user_id: 用户ID
            username: 用户名，仅 Access Token 携带
            avatar: 头像URL，仅 Access Token 携带
            token_type: 令牌类型，"access" 或 "refresh"
            expires_delta: 有效期（秒）

        Returns:
            str: 编码后的 JWT 字符串
        """
        now = datetime.now(timezone.utc)
        # 构建 JWT claims（载荷），遵循 JWT RFC 7519 标准
        claims = {
            "userId": user_id,                                    # 自定义声明：用户ID
            "type": token_type,                                   # 自定义声明：令牌类型
            "sub": str(user_id),                                  # JWT 标准：主题
            "iss": cls.ISSUER,                                    # JWT 标准：签发者
            "iat": now,                                           # JWT 标准：签发时间
            "exp": now + timedelta(seconds=expires_delta),        # JWT 标准：过期时间
        }
        # 可选的用户信息字段，仅当值不为 None 时添加
        if username:
            claims["username"] = username
        if avatar:
            claims["avatar"] = avatar

        logger.debug(f"正在生成 {token_type} token，userId={user_id}，有效期={expires_delta}秒")
        return jwt.encode(claims, cls.SECRET, algorithm=cls.ALGORITHM)

    @classmethod
    def decode_token(cls, token: str) -> Optional[Dict[str, Any]]:
        """
        解码并验证 JWT 令牌，返回其载荷（claims）。

        此方法会自动验证：
          - 签名是否有效（SECRET + HS256）
          - 令牌是否过期（exp）
          - 其他 JWT 标准声明

        Args:
            token: JWT 字符串

        Returns:
            Optional[Dict[str, Any]]: 解码后的 claims 字典，无效时返回 None
        """
        try:
            claims = jwt.decode(token, cls.SECRET, algorithms=[cls.ALGORITHM])
            logger.debug(f"JWT 解码成功，userId={claims.get('userId')}，type={claims.get('type')}")
            return claims
        except JWTError as e:
            logger.warning(f"JWT 解码失败: {e}")
            return None

    @classmethod
    def get_user_id_from_token(cls, token: str) -> Optional[int]:
        """
        从令牌中提取用户ID。

        Args:
            token: JWT 字符串

        Returns:
            Optional[int]: 用户ID（整数），无效时返回 None
        """
        claims = cls.decode_token(token)
        if claims is None:
            return None
        uid = claims.get("userId")
        return int(uid) if uid is not None else None

    @classmethod
    def get_username_from_token(cls, token: str) -> Optional[str]:
        """
        从令牌中提取用户名。

        Args:
            token: JWT 字符串

        Returns:
            Optional[str]: 用户名，无效时返回 None
        """
        claims = cls.decode_token(token)
        if claims is None:
            return None
        return claims.get("username")

    @classmethod
    def get_avatar_from_token(cls, token: str) -> Optional[str]:
        """
        从令牌中提取用户头像URL。

        Args:
            token: JWT 字符串

        Returns:
            Optional[str]: 头像URL，无效时返回 None
        """
        claims = cls.decode_token(token)
        if claims is None:
            return None
        return claims.get("avatar")

    @classmethod
    def validate_token(cls, token: str) -> bool:
        """
        验证令牌是否有效（签名正确且未过期）。

        Args:
            token: JWT 字符串

        Returns:
            bool: True 表示令牌有效
        """
        valid = cls.decode_token(token) is not None
        if not valid:
            logger.debug("令牌验证失败：令牌无效或已过期")
        return valid

    @classmethod
    def is_token_expiring_soon(cls, token: str, threshold_seconds: int = 1800) -> bool:
        """
        检查令牌是否即将过期（剩余时间少于指定阈值）。

        此方法通常用于前端主动刷新令牌的场景：
          当用户操作时，如果 Access Token 即将在30分钟内过期，
          前端应立即用 Refresh Token 获取新的 Access Token。

        Args:
            token: JWT 字符串
            threshold_seconds: 阈值（秒），默认1800秒（30分钟）

        Returns:
            bool: True 表示令牌即将过期（或无 exp 字段），False 表示还有充足时间
        """
        claims = cls.decode_token(token)
        if claims is None:
            return True
        exp = claims.get("exp")
        if exp is None:
            return True
        # 计算剩余有效秒数
        remaining = datetime.fromtimestamp(exp, tz=timezone.utc) - datetime.now(timezone.utc)
        is_soon = remaining.total_seconds() < threshold_seconds
        if is_soon:
            logger.debug(f"令牌即将过期，剩余 {remaining.total_seconds():.0f} 秒 < {threshold_seconds} 秒")
        return is_soon

    @classmethod
    def refresh_token(cls, refresh_token: str) -> Optional[str]:
        """
        使用刷新令牌生成新的访问令牌。

        安全校验逻辑：
          1. 验证 Refresh Token 是否有效（签名、过期）
          2. 检查 type 字段是否为 "refresh"——防止 Access Token 被误用作刷新
          3. 提取 userId、username、avatar 并生成新的 Access Token

        Args:
            refresh_token: 刷新令牌 JWT 字符串

        Returns:
            Optional[str]: 新生成的 Access Token，失败时返回 None

        使用场景：
          前端在 Access Token 过期时，携带 Refresh Token 调用刷新接口，
          获取新的 Access Token 继续访问。
        """
        claims = cls.decode_token(refresh_token)
        if claims is None:
            logger.warning("刷新令牌无效或已过期，无法刷新")
            return None
        # 安全检查：必须是 refresh 类型的令牌才能用于刷新
        if claims.get("type") != "refresh":
            logger.warning(f"刷新被拒绝：令牌类型为 {claims.get('type')}，不是 refresh")
            return None
        user_id = claims.get("userId")
        if user_id is None:
            logger.warning("刷新令牌中缺少 userId")
            return None
        username = claims.get("username")
        avatar = claims.get("avatar")
        logger.info(f"为用户 {user_id} 刷新 Access Token")
        return cls.create_access_token(int(user_id), username, avatar)


class PasswordHandler:
    """
    密码处理器 - 负责密码哈希加密与验证。

    使用 bcrypt 库，与 Java 端 BCryptPasswordEncoder 兼容。
    bcrypt 是 Niels Provos 和 David Mazieres 基于 Blowfish 设计的
    密码哈希算法，具有以下特点：
      - 自动生成随机盐值（salt），每次加密结果不同
      - 支持可配置的计算强度（rounds/cost factor）
      - 天然抵抗彩虹表攻击和暴力破解
      - bcrypt.checkpw() 兼容 $2a$ / $2b$ / $2y$ 所有格式

    Java 对标：
      - PasswordUtil: encode(), matches()
      - BCryptPasswordEncoder: encode(), matches()
    """

    # bcrypt rounds 参数，默认 12（与 Java BCryptPasswordEncoder 相同）
    _ROUNDS = 12

    @staticmethod
    def hash_password(password: str) -> str:
        """
        使用 BCrypt 算法对明文密码进行哈希加密。

        bcrypt 在内部自动生成随机盐值，因此相同的明文每次加密结果都不同。
        生成的哈希值可以直接存储到数据库中。

        Args:
            password: 明文密码（最大 72 字节，bcrypt 限制）

        Returns:
            str: BCrypt 加密后的密码哈希值，格式为 $2b$12$<salt+hash>

        Raises:
            ValueError: 密码为空或过长（超过 72 字节）
        """
        return bcrypt.hashpw(
            password.encode("utf-8"),
            bcrypt.gensalt(rounds=PasswordHandler._ROUNDS),
        ).decode("utf-8")

    @staticmethod
    def verify_password(plain_password: str, hashed_password: str) -> bool:
        """
        验证明文密码是否与 BCrypt 哈希值匹配。

        bcrypt.checkpw() 自动处理 $2a$ / $2b$ / $2y$ 格式差异，
        确保与 Java BCryptPasswordEncoder 生成的密码互相兼容。

        Args:
            plain_password: 用户输入的明文密码
            hashed_password: 数据库中存储的 BCrypt 哈希值

        Returns:
            bool: True 表示密码匹配，False 表示不匹配
        """
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            hashed_password.encode("utf-8"),
        )

    @staticmethod
    def generate_random_password(length: int = 12) -> str:
        """
        生成随机安全密码。

        使用 Python 标准库 secrets 模块（密码学强度随机数），
        而非 random 模块（伪随机数），适合生成初识密码、临时密码等安全场景。

        Args:
            length: 密码长度，默认12位

        Returns:
            str: 随机生成的密码字符串，包含大小写字母、数字和特殊符号

        字符集说明：
          - 大小写字母（a-z, A-Z）: 52个字符
          - 数字（0-9）: 10个字符
          - 特殊符号（!@#$%^&*）: 8个字符
          - 合计约70个字符的密钥空间
        """
        import secrets
        import string
        alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
        return "".join(secrets.choice(alphabet) for _ in range(length))
