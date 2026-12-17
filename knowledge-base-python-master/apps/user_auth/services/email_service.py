"""
邮件服务层 (Email Service)

对应 Java 项目中的 EmailService / EmailServiceImpl，
负责邮箱验证令牌的生成与验证、密码重置验证码的发送与校验、
以及密码重置等邮件相关业务逻辑。

所有数据库操作使用异步会话（AsyncSession），通过 db_manager.get_session("user")
获取数据库连接。验证码使用 Redis 存储并设置 TTL 过期时间。
密码加密使用 bcrypt，邮箱验证令牌使用 JWT。

邮件发送使用 Python 标准库 smtplib + email.mime，发送 HTML 格式邮件。
"""

import asyncio
import secrets
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Dict

from sqlalchemy import select, and_
from loguru import logger

from common.database import db_manager
from common.redis import get_redis
from common.security import JWTHandler, PasswordHandler
from common.result import ResultCode
from common.exceptions import BusinessException
from config import settings
from apps.user_auth.models import User


class EmailService:
    """
    邮件服务

    提供邮箱验证、密码重置验证码的发送与校验、密码重置等核心方法。
    所有方法均为静态方法，无需实例化。

    Redis Key 设计：
      - 重置验证码: password:reset:code:{email} ── TTL 10 分钟（与 Java 一致）
      - 已验证标记: auth:code:verified:{email} ── TTL 10 分钟
    """

    # Redis Key 前缀与 TTL 配置（与 Java UserServiceImpl 完全一致）
    RESET_CODE_PREFIX = "password:reset:code:"
    """密码重置验证码 Redis Key 前缀（与 Java password:reset:code: 一致）"""
    RESET_CODE_TTL = 600
    """密码重置验证码有效期（秒）：10 分钟（与 Java RESET_CODE_EXPIRE_MINUTES 一致）"""
    RESET_CODE_COOLDOWN = 60
    """发送冷却期（秒）：60 秒内不允许重复发送（与 Java 一致）"""
    VERIFIED_PREFIX = "auth:code:verified:"
    """已验证标记 Redis Key 前缀"""
    VERIFIED_TTL = 600
    """已验证标记有效期（秒）：10 分钟"""

    @staticmethod
    async def send_verification_email(user_id: int, email: str) -> str:
        """
        生成并发送邮箱验证令牌

        使用 JWT 生成一个带有 email_verify 类型的临时令牌，
        令牌中携带用户ID和邮箱地址。生产环境中应通过邮件服务
        将包含此令牌的验证链接发送到用户邮箱。

        Args:
            user_id: 用户ID（整数）
            email: 目标邮箱地址

        Returns:
            str: 邮箱验证 JWT 令牌字符串，供邮件中的验证链接使用

        Raises:
            BusinessException: 令牌生成失败时抛出
        """
        # 构建自定义 JWT claims 并生成令牌
        # 直接调用 jwt.encode 以添加 email 等自定义字段
        from datetime import datetime, timedelta, timezone

        now = datetime.now(timezone.utc)
        claims = {
            "userId": user_id,
            "email": email,
            "type": "email_verify",
            "sub": str(user_id),
            "iss": JWTHandler.ISSUER,
            "iat": now,
            "exp": now + timedelta(seconds=JWTHandler.ACCESS_EXPIRATION),
        }

        from jose import jwt
        token = jwt.encode(claims, JWTHandler.SECRET, algorithm=JWTHandler.ALGORITHM)

        logger.info(
            f"[邮件服务] 邮箱验证令牌已生成: user_id={user_id}, email={email}"
        )

        # 生产环境中，此处应调用邮件服务发送验证链接
        logger.info(
            f"[邮件服务] [模拟发送] 验证邮件已发送至 {email}"
        )

        return token

    @staticmethod
    async def verify_email(token: str) -> Dict:
        """
        验证邮箱令牌并更新用户邮箱

        解码 JWT 令牌，校验其类型为 email_verify，提取用户ID和邮箱，
        在数据库中验证用户存在性，并在邮箱不一致时更新用户邮箱记录。

        Args:
            token: 邮箱验证 JWT 令牌字符串（来自邮件验证链接）

        Returns:
            Dict: 包含 user_id 和 email 的字典，格式为
                  {"user_id": int, "email": str}

        Raises:
            BusinessException: 令牌无效（TOKEN_INVALID）时抛出
            BusinessException: 令牌类型不正确（TOKEN_INVALID）时抛出
            BusinessException: 令牌中缺少必要字段（TOKEN_INVALID）时抛出
            BusinessException: 用户不存在（USER_NOT_EXIST）时抛出
        """
        # 解码并验证 Token
        claims = JWTHandler.decode_token(token)
        if claims is None:
            logger.warning("[邮件服务] 邮箱验证失败：Token 无效或已过期")
            raise BusinessException(
                code=ResultCode.TOKEN_INVALID,
                message="验证链接已过期，请重新发送验证邮件",
            )

        # 验证 Token 类型
        if claims.get("type") != "email_verify":
            logger.warning(
                f"[邮件服务] 邮箱验证失败：Token 类型不正确 ({claims.get('type')})"
            )
            raise BusinessException(
                code=ResultCode.TOKEN_INVALID,
                message="非法的验证链接",
            )

        user_id = claims.get("userId")
        email = claims.get("email")

        if not user_id or not email:
            logger.error("[邮件服务] 邮箱验证失败：Token 中缺少必要字段")
            raise BusinessException(
                code=ResultCode.TOKEN_INVALID,
                message="验证链接数据异常",
            )

        # 验证用户是否存在且匹配
        async with db_manager.get_session("user") as session:
            result = await session.execute(
                select(User).where(
                    and_(User.id == int(user_id), User.deleted == 0)
                )
            )
            user = result.scalar_one_or_none()

        if user is None:
            logger.warning(
                f"[邮件服务] 邮箱验证失败：用户 ID={user_id} 不存在"
            )
            raise BusinessException(
                code=ResultCode.USER_NOT_EXIST,
                message="用户不存在",
            )

        # 如果用户邮箱与验证邮箱不一致，更新邮箱
        if user.email != email:
            logger.info(
                f"[邮件服务] 邮箱验证：用户 {user.username} 邮箱由 "
                f"'{user.email}' 更新为 '{email}'"
            )
            async with db_manager.get_session("user") as session:
                user_ref = await session.execute(
                    select(User).where(User.id == int(user_id))
                )
                db_user = user_ref.scalar_one()
                db_user.email = email
                await session.flush()

        logger.info(
            f"[邮件服务] 邮箱验证成功：用户 '{user.username}' "
            f"(ID={user_id}) 邮箱 {email}"
        )

        return {"user_id": int(user_id), "email": email}

    @staticmethod
    async def send_password_reset_code(email: str) -> None:
        """
        发送密码重置验证码

        与 Java UserServiceImpl.sendResetCode() 完全一致：
        1. 校验邮箱是否已注册 → 未注册抛出异常 "该邮箱未注册"
        2. 检查 60 秒冷却期 → 冷却期内抛出异常
        3. 生成 6 位随机数字验证码
        4. 存入 Redis（10 分钟有效期）
        5. 通过 SMTP 发送 HTML 格式邮件
        6. 邮件发送失败时删除 Redis 验证码并抛出异常

        Args:
            email: 接收验证码的邮箱地址

        Raises:
            BusinessException: 邮箱未注册（USER_NOT_EXIST）时抛出
            BusinessException: 冷却期内重复请求时抛出
            BusinessException: 邮件发送失败时抛出
        """

        # 1. 校验邮箱是否已注册（与 Java 一致：未注册抛出异常）
        async with db_manager.get_session("user") as session:
            result = await session.execute(
                select(User).where(
                    and_(User.email == email, User.deleted == 0)
                )
            )
            user = result.scalar_one_or_none()

            if user is None:
                logger.warning(
                    f"[邮件服务] 密码重置请求：邮箱 '{email}' 未注册"
                )
                raise BusinessException(
                    code=ResultCode.USER_NOT_EXIST,
                    message="该邮箱未注册",
                )

        # 2. 冷却期检查：60 秒内不允许重复发送（与 Java 一致）
        redis = await get_redis()
        redis_key = f"{EmailService.RESET_CODE_PREFIX}{email}"
        existing_code = await redis.get(redis_key)
        if existing_code is not None:
            ttl = await redis.ttl(redis_key)
            # 如果剩余 TTL > 9 分钟（600-60），说明刚发不久，还在冷却期
            if ttl > (EmailService.RESET_CODE_TTL - EmailService.RESET_CODE_COOLDOWN):
                logger.warning(
                    f"[邮件服务] 密码重置请求：邮箱 '{email}' "
                    f"冷却期内重复请求（剩余 {ttl}s）"
                )
                raise BusinessException(
                    code=ResultCode.PARAM_ERROR,
                    message=f"验证码已发送，请{ttl}秒后再试",
                )

        # 3. 生成 6 位随机验证码（与 Java generateResetCode() 一致）
        code = str(secrets.randbelow(900000) + 100000)

        # 4. 存入 Redis，TTL 10 分钟
        await redis.setex(
            redis_key,
            EmailService.RESET_CODE_TTL,
            code,
        )
        logger.info(
            f"[邮件服务] 验证码已存入 Redis: key={redis_key!r}, "
            f"code={code!r} (type={type(code).__name__}), ttl={EmailService.RESET_CODE_TTL}s"
        )

        # 5. 发送 HTML 邮件；失败时删除 Redis 验证码并抛出异常
        try:
            await EmailService._send_reset_code_email(email, code)
        except Exception as e:
            logger.error(f"[邮件服务] 密码重置邮件发送失败：{email}, error={e}")
            await redis.delete(redis_key)
            raise BusinessException(
                code=ResultCode.ERROR,
                message="邮件发送失败，请稍后再试",
            )

        logger.info(
            f"[邮件服务] 密码重置验证码已发送至 {email}（用户：{user.username}）"
        )

    # ========================================================================
    # 账户激活邮件
    # ========================================================================

    @staticmethod
    async def send_activation_email(to: str, username: str, token: str) -> None:
        """
        发送账户激活邮件

        与 Java EmailServiceImpl.sendActivationEmail() 完全一致：
        - 激活链接：{frontendUrl}/activate?token={token}
        - 主题：【{系统名称}】账户激活邮件
        - HTML 包含用户名问候、渐变色激活按钮、备用纯文本链接
        - 提示 24 小时内有效

        Args:
            to: 收件人邮箱地址
            username: 用户名
            token: 激活令牌（UUID 字符串）
        """
        frontend_url = getattr(settings, 'frontend_url', 'http://localhost:3002')
        activation_url = f"{frontend_url}/activate?token={token}"
        system_name = getattr(settings, 'app_name', '知识库系统')
        subject = f"【{system_name}】账户激活邮件"
        html_content = EmailService._build_activation_email_html(
            username, activation_url, system_name
        )

        # 在 executor 中运行同步 SMTP 发送
        await asyncio.to_thread(
            EmailService._send_smtp_email,
            to=to,
            subject=subject,
            html_content=html_content,
        )

    @staticmethod
    def _build_activation_email_html(
        username: str, activation_url: str, system_name: str
    ) -> str:
        """
        构建账户激活邮件 HTML 内容

        与 Java EmailServiceImpl.buildActivationEmailHtml() 完全一致：
        - 渐变色标题栏（#1890ff → #722ed1）
        - 用户名问候
        - 渐变色"激活账户"按钮
        - 备用纯文本链接
        - 24 小时有效期提示

        Args:
            username: 用户名
            activation_url: 激活链接 URL
            system_name: 系统名称

        Returns:
            str: 完整 HTML 邮件内容
        """
        return f"""<div style="max-width:600px;margin:0 auto;padding:20px;font-family:Arial,sans-serif;">
    <div style="background:linear-gradient(135deg,#1890ff,#722ed1);padding:20px;border-radius:8px 8px 0 0;">
        <h2 style="color:#fff;margin:0;text-align:center;">{system_name}</h2>
    </div>
    <div style="border:1px solid #e8e8e8;border-top:none;padding:30px;border-radius:0 0 8px 8px;">
        <p style="font-size:16px;color:#333;">你好，<strong>{username}</strong>：</p>
        <p style="font-size:14px;color:#666;line-height:1.8;">
            感谢注册{system_name}！请点击下方按钮激活您的账户：
        </p>
        <div style="text-align:center;margin:30px 0;">
            <a href="{activation_url}" target="_blank"
               style="display:inline-block;padding:12px 40px;
                      background:linear-gradient(135deg,#1890ff,#722ed1);
                      color:#fff;text-decoration:none;border-radius:6px;
                      font-size:16px;font-weight:600;">
                激活账户
            </a>
        </div>
        <p style="font-size:12px;color:#999;">
            如果按钮无法点击，请复制以下链接到浏览器地址栏打开：<br/>
            <span style="color:#1890ff;">{activation_url}</span>
        </p>
        <p style="font-size:12px;color:#999;margin-top:20px;">
            此链接在24小时内有效，请尽快完成激活。<br/>
            如果您未注册此账户，请忽略此邮件。
        </p>
    </div>
</div>"""

    # ========================================================================
    # 验证码校验 & 密码重置
    # ========================================================================

    @staticmethod
    async def _send_reset_code_email(to: str, code: str) -> None:
        """
        通过 SMTP 发送密码重置验证码 HTML 邮件

        匹配 Java EmailServiceImpl.sendResetCodeEmail() 的邮件样式，
        包括渐变色标题、虚线边框验证码显示。

        Args:
            to: 收件人邮箱地址
            code: 6 位数字验证码

        Raises:
            Exception: SMTP 连接或发送失败时抛出
        """
        system_name = getattr(settings, 'app_name', '知识库系统')
        subject = f"【{system_name}】密码重置验证码"
        html_content = EmailService._build_reset_code_email_html(code, system_name)

        # 在 executor 中运行同步 SMTP 发送
        await asyncio.to_thread(
            EmailService._send_smtp_email,
            to=to,
            subject=subject,
            html_content=html_content,
        )

    @staticmethod
    def _send_smtp_email(to: str, subject: str, html_content: str) -> None:
        """
        同步 SMTP 发送（在线程池中执行）

        与 Java EmailServiceImpl.sendHtmlEmail() 完全一致：
        - From 地址使用 smtp_user（即认证邮箱），匹配 Java 的
          @Value("${spring.mail.username}") private String from
        - 163 邮箱要求发件人必须与认证用户一致
        - 端口 465 使用 SMTP_SSL 直连，其他端口使用 STARTTLS

        Args:
            to: 收件人邮箱
            subject: 邮件主题
            html_content: HTML 邮件正文
        """
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        # From 使用认证邮箱地址，与 Java spring.mail.username 行为一致
        msg["From"] = settings.smtp_user.get_secret_value()
        msg["To"] = to
        msg.attach(MIMEText(html_content, "html", "utf-8"))

        host = settings.smtp_host
        port = settings.smtp_port
        user = settings.smtp_user.get_secret_value()
        password = settings.smtp_password.get_secret_value()

        if port == 465:
            # SSL 直连（与 Java spring.mail.properties.mail.smtp.ssl.enable=true 一致）
            with smtplib.SMTP_SSL(host, port, timeout=30) as server:
                if user and password:
                    server.login(user, password)
                server.sendmail(user, [to], msg.as_string())
        else:
            # STARTTLS
            with smtplib.SMTP(host, port, timeout=30) as server:
                server.starttls()
                if user and password:
                    server.login(user, password)
                server.sendmail(user, [to], msg.as_string())

        logger.info(f"[邮件服务] SMTP 邮件发送成功：to={to}, subject={subject}")

    @staticmethod
    def _build_reset_code_email_html(code: str, system_name: str) -> str:
        """
        构建密码重置验证码邮件 HTML 内容

        与 Java EmailServiceImpl.buildResetCodeEmailHtml() 完全一致：
        - 渐变色标题栏（#2563eb → #1d4ed8）
        - 虚线边框验证码显示区
        - 验证码 32px 加粗、字符间距 8px
        - 提示验证码 10 分钟内有效

        Args:
            code: 6 位数字验证码
            system_name: 系统名称

        Returns:
            str: 完整 HTML 邮件内容
        """
        return f"""<div style="max-width:600px;margin:0 auto;padding:20px;font-family:Arial,sans-serif;">
    <div style="background:linear-gradient(135deg,#2563eb,#1d4ed8);padding:20px;border-radius:8px 8px 0 0;">
        <h2 style="color:#fff;margin:0;text-align:center;">{system_name} - 密码重置</h2>
    </div>
    <div style="border:1px solid #e8e8e8;border-top:none;padding:30px;border-radius:0 0 8px 8px;">
        <p style="font-size:16px;color:#333;">您正在申请重置密码，验证码如下：</p>
        <div style="text-align:center;margin:30px 0;">
            <span style="display:inline-block;padding:16px 48px;
                         background:#f0f5ff;border:2px dashed #2563eb;
                         color:#2563eb;font-size:32px;font-weight:700;
                         letter-spacing:8px;border-radius:8px;">
                {code}
            </span>
        </div>
        <p style="font-size:12px;color:#999;">
            验证码有效期为10分钟，请尽快完成验证。<br/>
            如果您未申请密码重置，请忽略此邮件。
        </p>
    </div>
</div>"""

    @staticmethod
    async def verify_reset_code(email: str, code: str) -> None:
        """
        验证密码重置验证码

        从 Redis 中读取该邮箱对应的验证码，与用户提交的验证码进行比对。
        验证通过后设置 verified 标记（10 分钟有效期），
        并清除已使用的验证码。

        Args:
            email: 邮箱地址
            code: 用户提交的 6 位数字验证码

        Raises:
            BusinessException: 验证码已过期（PARAM_ERROR）时抛出
            BusinessException: 验证码错误（PARAM_ERROR）时抛出
        """
        redis = await get_redis()
        redis_key = f"{EmailService.RESET_CODE_PREFIX}{email}"
        stored_code = await redis.get(redis_key)

        # 调试日志：输出 Redis 返回的原始值类型和内容
        logger.info(
            f"[邮件服务] 验证码校验详情: email={email}, "
            f"input_code={code!r} (type={type(code).__name__}), "
            f"stored_code={stored_code!r} (type={type(stored_code).__name__}), "
            f"redis_key={redis_key!r}"
        )

        # 验证码不存在（已过期或未发送）
        if stored_code is None:
            logger.warning(
                f"[邮件服务] 密码重置验证：邮箱 '{email}' 验证码已过期"
            )
            raise BusinessException(
                code=ResultCode.PARAM_ERROR,
                message="验证码已过期，请重新获取",
            )

        # 验证码不匹配 — 标准化比较（去除首尾空白字符）
        normalized_stored = str(stored_code).strip()
        normalized_input = code.strip()
        if normalized_stored != normalized_input:
            logger.warning(
                f"[邮件服务] 密码重置验证：邮箱 '{email}' 验证码错误 "
                f"(expected={normalized_stored!r}, got={normalized_input!r})"
            )
            raise BusinessException(
                code=ResultCode.PARAM_ERROR,
                message="验证码错误",
            )

        # 验证通过：设置 verified 标记（10 分钟有效期）
        await redis.setex(
            f"{EmailService.VERIFIED_PREFIX}{email}",
            EmailService.VERIFIED_TTL,
            "1",
        )
        # 清除已使用的验证码
        await redis.delete(f"{EmailService.RESET_CODE_PREFIX}{email}")

        logger.info(
            f"[邮件服务] 密码重置验证码验证通过：邮箱 '{email}'"
        )

    @staticmethod
    async def reset_password(email: str, code: str, new_password: str) -> None:
        """
        重置用户密码

        先检查该邮箱是否已完成验证码验证（Redis 中是否存在 verified 标记），
        再查找对应邮箱的用户，使用 bcrypt 加密新密码后更新数据库，
        最后清除已验证标记。

        注意：此方法不对 code 参数做验证（已由 verify_reset_code 完成），
        code 参数仅保留用于接口兼容和日志记录。

        Args:
            email: 邮箱地址
            code: 已验证通过的 6 位验证码（用于兼容和日志）
            new_password: 新密码（明文，最少 6 字符）

        Raises:
            BusinessException: 未通过验证码验证（PARAM_ERROR）时抛出
            BusinessException: 用户不存在（USER_NOT_EXIST）时抛出
        """
        # 检查是否已完成验证码验证
        redis = await get_redis()
        verified = await redis.get(f"{EmailService.VERIFIED_PREFIX}{email}")

        if verified is None:
            logger.warning(
                f"[邮件服务] 密码重置失败：邮箱 '{email}' 未通过验证码验证"
            )
            raise BusinessException(
                code=ResultCode.PARAM_ERROR,
                message="请先验证邮箱验证码",
            )

        async with db_manager.get_session("user") as session:
            # 查找用户
            result = await session.execute(
                select(User).where(
                    and_(User.email == email, User.deleted == 0)
                )
            )
            user = result.scalar_one_or_none()

            if user is None:
                logger.warning(
                    f"[邮件服务] 密码重置失败：邮箱 '{email}' 对应的用户不存在"
                )
                raise BusinessException(
                    code=ResultCode.USER_NOT_EXIST,
                    message="用户不存在",
                )

            # 设置新密码（bcrypt 加密）
            user.password = PasswordHandler.hash_password(new_password)
            await session.flush()

            # 清除已验证标记
            await redis.delete(f"{EmailService.VERIFIED_PREFIX}{email}")

            logger.info(
                f"[邮件服务] 用户 '{user.username}' (ID={user.id}) 密码重置成功"
            )
