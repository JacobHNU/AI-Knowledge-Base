"""
用户管理服务层 (User Service)

对应 Java 项目中的 UserService / DocumentServiceImpl 认证集成部分，
负责用户认证（authenticate）、CRUD、角色/权限分配等核心业务逻辑。

所有数据库操作使用 异步会话（AsyncSession），通过 db_manager.get_session("user")
获取数据库连接。每个方法独立管理事务边界。
"""
import secrets
from typing import Optional, List, Tuple
from datetime import datetime, timezone

from sqlalchemy import select, func, and_, or_, update, delete
from sqlalchemy.ext.asyncio import AsyncSession
from loguru import logger

from common.base_model import Base
from common.database import db_manager
from common.security import PasswordHandler, JWTHandler
from common.result import PageResult, PageParam, ResultCode
from common.exceptions import BusinessException, UnauthorizedException
from common.constants import Constants
from common.serializer import model_to_dict
from apps.user_auth.models import User, Role, Permission, Team, TeamMember, UserRole, UserPermission

# 序列化 User 时需排除的敏感字段
_USER_SENSITIVE = {"password", "activation_token", "activation_token_expiry"}


def normalize_avatar_url(url: Optional[str]) -> Optional[str]:
    """把 S3 预签名 URL 归一化为稳定的公开地址（去掉签名查询串）。

    背景：文件上传接口返回的是**预签名 URL**（默认 1 小时有效期，形如
    ``...?X-Amz-Algorithm=...&X-Amz-Expires=3600&X-Amz-Signature=...``）。
    若直接存入 ``kb_user.avatar``，一小时后链接失效、图片返回 403，
    前端 UserAvatar 组件会因 onError 回退成默认头像——表现就是"头像丢了"。

    因此在落库前去掉签名参数，改为长期有效的公开地址。
    """
    if not url:
        return url
    if (
        "X-Amz-Signature=" in url
        or "X-Amz-Expires=" in url
        or "X-Amz-Credential=" in url
    ):
        return url.split("?", 1)[0]
    return url


class UserService:
    """
    用户管理服务

    提供用户认证、用户CRUD、角色/权限分配等核心方法。
    所有方法均为静态方法，无需实例化。
    """

    @staticmethod
    async def authenticate(username: str, password: str) -> Tuple[Optional[User], str]:
        """
        用户认证

        验证用户名和密码是否匹配，检查账号状态。
        认证成功后更新最后登录时间。

        Args:
            username: 登录用户名
            password: 明文密码（传输层应由 HTTPS 保护）

        Returns:
            tuple: (User对象或None, 错误消息字符串)
                   认证成功返回 (user, "")，失败返回 (None, 失败原因)
        """
        # 使用 user 数据库连接
        async with db_manager.get_session("user") as session:
            # 查询用户：匹配用户名且未被软删除
            result = await session.execute(
                select(User).where(
                    and_(
                        User.username == username,
                        User.deleted == 0,
                    )
                )
            )
            user = result.scalar_one_or_none()

            # 检查用户是否存在
            if not user:
                logger.warning(f"登录失败：用户 '{username}' 不存在")
                return None, "用户名或密码错误"

            # 检查账号状态（非正常状态禁止登录）
            if user.status != 1:
                logger.warning(
                    f"登录失败：用户 '{username}' 状态异常 (status={user.status})"
                )
                return None, "账号已被禁用或锁定"

            # 校验密码
            if not PasswordHandler.verify_password(password, user.password):
                logger.warning(f"登录失败：用户 '{username}' 密码错误")
                return None, "用户名或密码错误"

            # 更新最后登录时间
            user.last_login_time = datetime.now(timezone.utc)
            await session.commit()

            logger.info(f"用户 '{username}' (ID={user.id}) 登录成功")
            return user, ""

    @staticmethod
    async def get_user_by_id(user_id: int) -> Optional[User]:
        """
        根据 ID 获取用户

        同时会通过 ORM lazy="selectin" 自动加载用户的角色和权限关联。

        Args:
            user_id: 用户ID

        Returns:
            Optional[User]: 用户对象，不存在或已删除返回 None
        """
        async with db_manager.get_session("user") as session:
            result = await session.execute(
                select(User).where(
                    and_(User.id == user_id, User.deleted == 0)
                )
            )
            return result.scalar_one_or_none()

    @staticmethod
    async def get_user_permissions(user_id: int) -> List[str]:
        """
        获取用户所有权限编码（角色权限 + 直接权限的并集）

        权限来源分两部分：
        1. 直接授予的权限（UserPermission 表）
        2. 通过角色间接继承的权限（UserRole -> Role -> RolePermission -> Permission）

        Args:
            user_id: 用户ID

        Returns:
            List[str]: 权限编码列表（去重后）
        """
        async with db_manager.get_session("user") as session:
            # 第一部分：查询直接授予的权限编码
            direct_result = await session.execute(
                select(Permission.permission_code)
                .join(UserPermission, UserPermission.permission_id == Permission.id)
                .where(UserPermission.user_id == user_id)
            )
            perm_codes = set(row[0] for row in direct_result)

            # 第二部分：查询通过角色继承的权限编码
            # 路径: User -> UserRole -> Role -> RolePermission -> Permission
            from apps.user_auth.models import RolePermission

            # 先获取用户的所有角色
            user_roles_result = await session.execute(
                select(Role)
                .join(UserRole, UserRole.role_id == Role.id)
                .where(
                    and_(
                        UserRole.user_id == user_id,
                        Role.deleted == 0,
                        # UserRole 无 deleted 列,
                    )
                )
            )
            roles = user_roles_result.scalars().all()

            # 再查询每个角色的权限
            for role in roles:
                role_perm_result = await session.execute(
                    select(Permission.permission_code)
                    .join(
                        RolePermission,
                        RolePermission.permission_id == Permission.id,
                    )
                    .where(
                        and_(
                            RolePermission.role_id == role.id,
                            # RolePermission 无 deleted 列,
                            Permission.deleted == 0,
                        )
                    )
                )
                for row in role_perm_result:
                    perm_codes.add(row[0])

            # 返回去重后的权限编码列表
            return list(perm_codes)

    @staticmethod
    async def get_user_permissions_with_details(user_id: int) -> List[dict]:
        """
        获取用户的所有权限详情（角色权限 + 直接权限），并标注来源。

        与 get_user_permissions 不同，此方法返回完整的 Permission 对象信息，
        并额外标注每个权限的来源（"direct" 直接授予 或 "role" 角色继承）。

        Args:
            user_id: 用户ID

        Returns:
            List[dict]: 权限详情列表，每项含 id、permission_name、permission_code、
                        parent_id、permission_type、path、icon、sort、status、source
        """
        from apps.user_auth.models import RolePermission

        async with db_manager.get_session("user") as session:
            # 第一部分：查询直接授予的权限
            direct_result = await session.execute(
                select(Permission)
                .join(UserPermission, UserPermission.permission_id == Permission.id)
                .where(
                    and_(
                        UserPermission.user_id == user_id,
                        # UserPermission 无 deleted 列,
                        Permission.deleted == 0,
                    )
                )
            )
            direct_perms = list(direct_result.scalars().all())
            direct_codes = set(p.permission_code for p in direct_perms)

            # 第二部分：查询通过角色继承的权限
            # 路径: User -> UserRole -> Role -> RolePermission -> Permission
            role_result = await session.execute(
                select(Permission)
                .distinct()
                .join(
                    RolePermission,
                    RolePermission.permission_id == Permission.id,
                )
                .join(Role, Role.id == RolePermission.role_id)
                .join(UserRole, UserRole.role_id == Role.id)
                .where(
                    and_(
                        UserRole.user_id == user_id,
                        # UserRole 无 deleted 列,
                        # RolePermission 无 deleted 列,
                        Permission.deleted == 0,
                        Role.deleted == 0,
                    )
                )
            )
            role_perms = list(role_result.scalars().all())
            role_codes = set(p.permission_code for p in role_perms)

            # 合并去重
            all_codes = sorted(direct_codes | role_codes)

            # 获取所有权限的详细信息
            if all_codes:
                detail_result = await session.execute(
                    select(Permission).where(Permission.permission_code.in_(all_codes))
                )
                all_permissions = detail_result.scalars().all()
            else:
                all_permissions = []

            # 构建返回列表，标注来源
            perm_list = []
            for p in all_permissions:
                d = model_to_dict(p)
                # 标注权限来源：direct=直接授予，role=角色继承
                d["source"] = "direct" if p.permission_code in direct_codes else "role"
                perm_list.append(d)

            return perm_list

    @staticmethod
    async def get_user_detail(user_id: int) -> dict:
        """
        获取用户的完整详情（含角色和权限编码）

        组合 get_user_by_id、get_user_roles 和 get_user_permissions，
        构建一个包含所有用户信息和关联数据的字典。

        Args:
            user_id: 用户ID

        Returns:
            dict: 包含用户所有字段、roles 列表、permissions 列表的完整信息

        Raises:
            BusinessException: 用户不存在时抛出
        """
        user = await UserService.get_user_by_id(user_id)
        if user is None:
            logger.warning(f"获取用户详情失败：ID={user_id} 不存在")
            raise BusinessException(ResultCode.USER_NOT_EXIST, "用户不存在")

        roles = await UserService.get_user_roles(user.id)
        role_list = [
            {"id": r.id, "roleName": r.role_name, "roleCode": r.role_code}
            for r in roles
        ]

        perm_codes = await UserService.get_user_permissions(user.id)

        d = model_to_dict(user, exclude=_USER_SENSITIVE)
        d["roles"] = role_list
        d["permissions"] = perm_codes
        return d

    @staticmethod
    async def get_user_stats(user_id: int) -> dict:
        """
        获取用户的统计信息（团队数、角色数、权限数等）

        Args:
            user_id: 用户ID

        Returns:
            dict: 包含 user_id、username、team_count、role_count、
                  permission_count、last_login_time、created_at 的统计字典
        """
        async with db_manager.get_session("user") as session:
            # 统计团队数量
            team_count = await session.execute(
                select(func.count()).select_from(TeamMember).where(
                    and_(
                        TeamMember.user_id == user_id,
                        # TeamMember 无 deleted 列,
                    )
                )
            )
            team_count_val = team_count.scalar() or 0

            # 统计角色数量
            role_count = await session.execute(
                select(func.count())
                .select_from(UserRole)
                .where(
                    and_(
                        UserRole.user_id == user_id,
                        # UserRole 无 deleted 列,
                    )
                )
            )
            role_count_val = role_count.scalar() or 0

            # 统计直接权限数量
            perm_count = await session.execute(
                select(func.count())
                .select_from(UserPermission)
                .where(
                    and_(
                        UserPermission.user_id == user_id,
                        # UserPermission 无 deleted 列,
                    )
                )
            )
            perm_count_val = perm_count.scalar() or 0

            # 获取用户的登录和创建时间
            user_result = await session.execute(
                select(User).where(User.id == user_id)
            )
            db_user = user_result.scalar_one_or_none()

            stats = model_to_dict(db_user, exclude=_USER_SENSITIVE) if db_user else {}
            stats["teamCount"] = team_count_val
            stats["roleCount"] = role_count_val
            stats["permissionCount"] = perm_count_val

            return stats

    @staticmethod
    async def admin_reset_password(user_id: int) -> str:
        """
        重置用户密码为系统默认密码（管理员功能）

        不需要验证原密码，直接将密码重置为 Constants.DEFAULT_PASSWORD。

        Args:
            user_id: 要重置密码的用户ID

        Returns:
            str: 系统默认密码明文

        Raises:
            BusinessException: 用户不存在时抛出
        """
        async with db_manager.get_session("user") as session:
            result = await session.execute(
                select(User).where(and_(User.id == user_id, User.deleted == 0))
            )
            db_user = result.scalar_one_or_none()
            if db_user is None:
                logger.warning(f"重置密码失败：用户 ID={user_id} 不存在")
                raise BusinessException(ResultCode.USER_NOT_EXIST, "用户不存在")

            # 设置为系统默认密码
            db_user.password = PasswordHandler.hash_password(Constants.DEFAULT_PASSWORD)
            await session.flush()

            logger.info(f"管理员重置了用户 {user_id} 的密码为默认密码")
            return Constants.DEFAULT_PASSWORD

    @staticmethod
    async def get_user_roles(user_id: int) -> List[Role]:
        """
        获取用户的所有角色

        Args:
            user_id: 用户ID

        Returns:
            List[Role]: 角色对象列表
        """
        async with db_manager.get_session("user") as session:
            result = await session.execute(
                select(Role)
                .join(UserRole, UserRole.role_id == Role.id)
                .where(
                    and_(
                        UserRole.user_id == user_id,
                        Role.deleted == 0,
                        # UserRole 无 deleted 列,
                    )
                )
            )
            return list(result.scalars().all())

    @staticmethod
    async def page_users(query: "UserQueryDTO") -> PageResult[dict]:
        """
        分页查询用户列表

        支持按用户名、邮箱模糊搜索，以及状态精确筛选。

        Args:
            query: 用户分页查询条件（UserQueryDTO）

        Returns:
            PageResult[dict]: 分页结果，包含 total、records 和分页信息
        """
        async with db_manager.get_session("user") as session:
            # 构建查询条件
            conditions = [User.deleted == 0]

            # 模糊搜索条件
            if query.username:
                conditions.append(User.username.contains(query.username))
            if query.email:
                conditions.append(User.email.contains(query.email))

            # 精确筛选条件
            if query.status is not None:
                conditions.append(User.status == query.status)

            # 统计总数
            count_stmt = select(func.count()).select_from(User).where(and_(*conditions))
            total = (await session.execute(count_stmt)).scalar() or 0

            # 分页查询
            stmt = select(User).where(and_(*conditions))
            stmt = stmt.offset((query.current - 1) * query.size).limit(query.size)
            stmt = stmt.order_by(User.created_at.desc())

            result = await session.execute(stmt)
            users = result.scalars().all()

            # 转换为字典列表
            records = [model_to_dict(user, exclude=_USER_SENSITIVE) for user in users]

            return PageResult.of(query.current, query.size, total, records)

    @staticmethod
    async def register(dto) -> dict:
        """
        用户注册

        与 Java UserServiceImpl.register(RegisterDTO) 完全一致：
        1. 校验两次密码一致
        2. 检查用户名/邮箱/手机号是否已存在
        3. 创建用户（status=0 待激活，email_verified=0）
        4. 生成激活令牌（UUID），24 小时有效期
        5. 分配默认角色 ROLE_USER
        6. 发送激活邮件（失败则回滚）

        Args:
            dto: RegisterDTO，包含 username、password、confirmPassword、email、realName 等

        Returns:
            dict: RegisterVO 格式 {userId, emailVerificationRequired, message}

        Raises:
            BusinessException: 两次密码不一致、用户名/邮箱/手机号已存在时抛出
            BusinessException: 激活邮件发送失败时抛出
        """
        # 1. 验证两次密码一致（与 Java 一致）
        if dto.password != dto.confirmPassword:
            raise BusinessException(
                code=ResultCode.PARAM_ERROR,
                message="两次输入的密码不一致",
            )

        async with db_manager.get_session("user") as session:
            # 2. 检查用户名是否已存在
            existing = await session.execute(
                select(User).where(User.username == dto.username)
            )
            if existing.scalar_one_or_none():
                logger.warning(f"注册失败：用户名 '{dto.username}' 已存在")
                raise BusinessException(ResultCode.USER_ALREADY_EXIST, "用户名已存在")

            # 3. 检查邮箱是否已存在
            existing_email = await session.execute(
                select(User).where(
                    and_(User.email == str(dto.email), User.deleted == 0)
                )
            )
            if existing_email.scalar_one_or_none():
                logger.warning(f"注册失败：邮箱 '{dto.email}' 已被使用")
                raise BusinessException(
                    code=ResultCode.USER_ALREADY_EXIST,
                    message="该邮箱已被使用",
                )

            # 4. 检查手机号是否已存在（如果有）
            if dto.phone:
                existing_phone = await session.execute(
                    select(User).where(
                        and_(User.phone == dto.phone, User.deleted == 0)
                    )
                )
                if existing_phone.scalar_one_or_none():
                    logger.warning(f"注册失败：手机号 '{dto.phone}' 已被使用")
                    raise BusinessException(
                        code=ResultCode.USER_ALREADY_EXIST,
                        message="该手机号已被使用",
                    )

            # 5. 生成激活令牌（与 Java VerificationTokenUtil.generateToken() 一致：UUID）
            import uuid
            from datetime import datetime, timedelta, timezone

            activation_token = str(uuid.uuid4())
            activation_expiry = datetime.now(timezone.utc) + timedelta(hours=24)

            # 6. 创建用户（status=0 待激活，email_verified=0，与 Java 一致）
            user = User(
                username=dto.username,
                password=PasswordHandler.hash_password(dto.password),
                email=str(dto.email),
                real_name=dto.realName,
                phone=getattr(dto, "phone", None),
                status=0,  # 待激活
                email_verified=0,
                activation_token=activation_token,
                activation_token_expiry=activation_expiry,
            )
            session.add(user)
            await session.flush()

            new_user_id = user.id
            logger.info(
                f"用户注册：username='{user.username}', id={new_user_id}, "
                f"status=pending_activation"
            )

            # 7. 分配默认角色 ROLE_USER
            await UserService._assign_default_role(session, new_user_id)

            await session.commit()

        # 8. 发送激活邮件（在事务提交后执行，失败不影响已注册数据）
        #    Java 中邮件失败会回滚事务，此处保持一致
        try:
            from apps.user_auth.services.email_service import EmailService
            await EmailService.send_activation_email(
                to=str(dto.email),
                username=dto.username,
                token=activation_token,
            )
            logger.info(
                f"激活邮件已发送：email={dto.email}, userId={new_user_id}"
            )
        except Exception as e:
            logger.error(
                f"发送激活邮件失败：email={dto.email}, error={e}"
            )
            # 邮件发送失败，删除已创建的用户（与 Java 回滚行为一致）
            async with db_manager.get_session("user") as session:
                rollback_user = await session.execute(
                    select(User).where(User.id == new_user_id)
                )
                if (u := rollback_user.scalar_one_or_none()):
                    u.deleted = 1
                    await session.commit()
            raise BusinessException(
                code=ResultCode.ERROR,
                message="激活邮件发送失败，注册未完成，请稍后再试",
            )

        # 9. 返回 RegisterVO（与 Java 一致）
        return {
            "userId": str(new_user_id),
            "emailVerificationRequired": True,
            "message": f"注册成功！激活邮件已发送至 {dto.email}，请在24小时内点击邮件中的链接激活账户",
        }

    @staticmethod
    async def _assign_default_role(session, user_id: int) -> None:
        """
        为新用户分配默认角色 ROLE_USER

        与 Java UserServiceImpl.assignDefaultRole() 一致。

        Args:
            session: 数据库会话
            user_id: 用户 ID
        """
        from apps.user_auth.models import UserRole

        # 查询 ROLE_USER 角色
        result = await session.execute(
            select(Role).where(
                and_(Role.role_code == "ROLE_USER", Role.deleted == 0)
            )
        )
        role = result.scalars().first()

        if role is not None:
            user_role = UserRole(user_id=user_id, role_id=role.id)
            session.add(user_role)
            logger.info(
                f"已为用户分配默认角色：userId={user_id}, roleId={role.id}"
            )
        else:
            logger.warning("未找到ROLE_USER角色，跳过默认角色分配")

    @staticmethod
    async def verify_email(token: str) -> str:
        """
        验证邮箱激活账户

        与 Java UserServiceImpl.verifyEmail(token) 完全一致：
        1. 根据激活令牌查找用户
        2. 检查令牌是否过期
        3. 检查是否已激活
        4. 激活账户（email_verified=1, status=1, 清除激活令牌）

        Args:
            token: 激活令牌（UUID 字符串）

        Returns:
            str: 激活结果消息

        Raises:
            BusinessException: 令牌为空、无效、已过期时抛出
        """
        if not token:
            raise BusinessException(
                code=ResultCode.PARAM_ERROR,
                message="激活令牌不能为空",
            )

        async with db_manager.get_session("user") as session:
            # 根据令牌查找用户
            result = await session.execute(
                select(User).where(
                    and_(
                        User.activation_token == token,
                        User.deleted == 0,
                    )
                )
            )
            user = result.scalar_one_or_none()

            if user is None:
                logger.warning(f"邮箱验证失败：令牌 '{token}' 无效")
                raise BusinessException(
                    code=ResultCode.PARAM_ERROR,
                    message="激活链接无效",
                )

            # 检查令牌是否过期（MySQL DATETIME 是 naive，需去掉时区再比较）
            from datetime import datetime, timezone
            if user.activation_token_expiry is None or \
                    datetime.now(timezone.utc).replace(tzinfo=None) > user.activation_token_expiry:
                logger.warning(
                    f"邮箱验证失败：令牌已过期 userId={user.id}"
                )
                raise BusinessException(
                    code=ResultCode.PARAM_ERROR,
                    message="激活链接已过期，请重新注册",
                )

            # 检查是否已激活
            if user.email_verified == 1:
                logger.info(f"邮箱已验证：userId={user.id} 已激活")
                return "账户已激活，请直接登录"

            # 激活账户
            user.email_verified = 1
            user.status = 1
            user.activation_token = None
            user.activation_token_expiry = None
            await session.commit()

            logger.info(
                f"邮箱验证成功：userId={user.id}, email={user.email}"
            )
            return "账户激活成功，请登录系统"

    @staticmethod
    async def create_user(dto) -> User:
        """
        创建新用户

        检查用户名是否已存在后，创建用户记录。
        密码使用 bcrypt 加密存储。

        Args:
            dto: UserCreateDTO 或 RegisterDTO，包含用户创建所需信息

        Returns:
            User: 新创建的用户对象（含自增 ID）

        Raises:
            BusinessException: 用户名已存在时抛出
        """
        async with db_manager.get_session("user") as session:
            # 检查用户名是否已存在
            existing = await session.execute(
                select(User).where(User.username == dto.username)
            )
            if existing.scalar_one_or_none():
                logger.warning(f"创建用户失败：用户名 '{dto.username}' 已存在")
                raise BusinessException(ResultCode.USER_ALREADY_EXIST, "用户名已存在")

            # 创建用户对象（密码使用 bcrypt 加密）
            user = User(
                username=dto.username,
                password=PasswordHandler.hash_password(dto.password),
                email=dto.email,
                phone=getattr(dto, "phone", None),
                real_name=getattr(dto, "real_name", None),
                department=getattr(dto, "department", None),
                position=getattr(dto, "position", None),
                status=getattr(dto, "status", None) or 1,
            )
            session.add(user)
            await session.flush()

            logger.info(f"用户 '{user.username}' (ID={user.id}) 创建成功")
            return user

    @staticmethod
    async def update_user(user_id: int, dto) -> User:
        """
        更新用户信息

        仅更新传入的非空字段（exclude_unset=True）。

        Args:
            user_id: 要更新的用户ID
            dto: UserUpdateDTO，包含要更新的字段

        Returns:
            User: 更新后的用户对象

        Raises:
            BusinessException: 用户不存在时抛出
        """
        async with db_manager.get_session("user") as session:
            # 查找用户
            result = await session.execute(
                select(User).where(and_(User.id == user_id, User.deleted == 0))
            )
            user = result.scalar_one_or_none()
            if not user:
                logger.warning(f"更新用户失败：ID={user_id} 不存在")
                raise BusinessException(ResultCode.USER_NOT_EXIST, "用户不存在")

            # 动态更新非空字段（仅更新 DB 模型上实际存在的字段）
            update_data = dto.model_dump(exclude_unset=True)
            for key, value in update_data.items():
                if value is not None and hasattr(user, key):
                    # 头像：避免把会过期的 S3 预签名 URL 存进数据库
                    if key == "avatar":
                        value = normalize_avatar_url(value)
                    setattr(user, key, value)

            await session.flush()
            logger.info(f"用户 ID={user_id} 信息已更新")
            return user

    @staticmethod
    async def delete_user(user_id: int):
        """
        软删除用户

        将 deleted 标记设为 1，不物理删除记录。
        关联数据（UserRole、UserPermission）可根据业务需要决定是否清理。

        Args:
            user_id: 要删除的用户ID

        Raises:
            BusinessException: 用户不存在时抛出
        """
        async with db_manager.get_session("user") as session:
            result = await session.execute(
                select(User).where(and_(User.id == user_id, User.deleted == 0))
            )
            user = result.scalar_one_or_none()
            if not user:
                logger.warning(f"删除用户失败：ID={user_id} 不存在")
                raise BusinessException(ResultCode.USER_NOT_EXIST, "用户不存在")

            # 软删除：仅将 deleted 标记设为 1
            user.deleted = 1
            await session.flush()

            logger.info(f"用户 ID={user_id} ('{user.username}') 已被软删除")

    @staticmethod
    async def change_password(user_id: int, old_password: str, new_password: str):
        """
        修改用户密码

        先验证原密码是否正确，再设置新密码。

        Args:
            user_id: 用户ID
            old_password: 原密码（明文）
            new_password: 新密码（明文）

        Raises:
            BusinessException: 用户不存在或原密码错误时抛出
        """
        async with db_manager.get_session("user") as session:
            result = await session.execute(
                select(User).where(and_(User.id == user_id, User.deleted == 0))
            )
            user = result.scalar_one_or_none()
            if not user:
                logger.warning(f"修改密码失败：用户 ID={user_id} 不存在")
                raise BusinessException(ResultCode.USER_NOT_EXIST, "用户不存在")

            # 验证原密码
            if not PasswordHandler.verify_password(old_password, user.password):
                logger.warning(f"修改密码失败：用户 ID={user_id} 原密码错误")
                raise BusinessException(ResultCode.PARAM_ERROR, "原密码错误")

            # 设置新密码
            user.password = PasswordHandler.hash_password(new_password)
            await session.flush()

            logger.info(f"用户 ID={user_id} 密码修改成功")

    @staticmethod
    async def assign_roles(user_id: int, role_ids: List[int]):
        """
        为用户分配角色

        采用全量替换策略：先移除用户所有现有角色，再添加新角色。
        会先验证目标用户是否存在，以及传入的 role_ids 是否全部有效。

        Args:
            user_id: 用户ID
            role_ids: 要分配的角色ID列表

        Raises:
            BusinessException: 用户不存在或部分角色ID无效时抛出
        """
        # 验证目标用户存在
        user = await UserService.get_user_by_id(user_id)
        if user is None:
            logger.warning(f"分配角色失败：用户 ID={user_id} 不存在")
            raise BusinessException(ResultCode.USER_NOT_EXIST, "用户不存在")

        # 验证角色 ID 是否全部有效
        if role_ids:
            async with db_manager.get_session("user") as session:
                valid_roles = await session.execute(
                    select(Role.id).where(Role.id.in_(role_ids))
                )
                valid_ids = set(row[0] for row in valid_roles)

            if set(role_ids) != valid_ids:
                logger.warning(
                    f"分配角色失败：部分角色ID无效。请求={role_ids}, 有效={valid_ids}"
                )
                raise BusinessException(ResultCode.PARAM_ERROR, "部分角色ID无效")

        # 执行角色分配
        async with db_manager.get_session("user") as session:
            # 移除现有角色关联
            await session.execute(
                delete(UserRole).where(UserRole.user_id == user_id)
            )
            # 添加新角色关联
            for role_id in role_ids:
                ur = UserRole(user_id=user_id, role_id=role_id)
                session.add(ur)
            await session.flush()

            logger.info(f"用户 ID={user_id} 角色已更新为 {role_ids}")

    @staticmethod
    async def assign_permissions(user_id: int, permission_ids: List[int]):
        """
        为用户分配直接权限（不含角色继承的权限）

        采用全量替换策略：先移除用户所有现有直接权限，再添加新权限。
        会先验证目标用户是否存在，以及传入的 permission_ids 是否全部有效。

        Args:
            user_id: 用户ID
            permission_ids: 要直接分配的权限ID列表

        Raises:
            BusinessException: 用户不存在或部分权限ID无效时抛出
        """
        # 验证目标用户存在
        user = await UserService.get_user_by_id(user_id)
        if user is None:
            logger.warning(f"分配权限失败：用户 ID={user_id} 不存在")
            raise BusinessException(ResultCode.USER_NOT_EXIST, "用户不存在")

        # 验证权限 ID 是否全部有效
        if permission_ids:
            async with db_manager.get_session("user") as session:
                valid_perms = await session.execute(
                    select(Permission.id).where(Permission.id.in_(permission_ids))
                )
                valid_ids = set(row[0] for row in valid_perms)

            if set(permission_ids) != valid_ids:
                logger.warning(
                    f"分配权限失败：部分权限ID无效。请求={permission_ids}, 有效={valid_ids}"
                )
                raise BusinessException(ResultCode.PARAM_ERROR, "部分权限ID无效")

        # 执行权限分配
        async with db_manager.get_session("user") as session:
            # 移除现有直接权限关联
            await session.execute(
                delete(UserPermission).where(UserPermission.user_id == user_id)
            )
            # 添加新直接权限
            for perm_id in permission_ids:
                up = UserPermission(user_id=user_id, permission_id=perm_id)
                session.add(up)
            await session.flush()

            logger.info(f"用户 ID={user_id} 直接权限已更新为 {permission_ids}")

    @staticmethod
    async def get_user_ids_by_role(role_code: str) -> List[int]:
        """
        根据角色编码获取拥有该角色的所有用户 ID

        用于跨模块服务间调用（如审批服务需要获取审阅者列表）。

        Args:
            role_code: 角色唯一编码（如 "admin"、"reviewer"）

        Returns:
            List[int]: 拥有该角色的用户ID列表
        """
        async with db_manager.get_session("user") as session:
            # 路径: User -> UserRole -> Role，按 role_code 筛选
            result = await session.execute(
                select(User.id)
                .join(UserRole, UserRole.user_id == User.id)
                .join(Role, Role.id == UserRole.role_id)
                .where(and_(Role.role_code == role_code, User.deleted == 0))
            )
            user_ids = [row[0] for row in result]
            logger.debug(
                f"查询角色 '{role_code}' 的用户: 共 {len(user_ids)} 人"
            )
            return user_ids
