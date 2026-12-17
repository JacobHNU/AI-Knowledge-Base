"""
角色管理服务层 (Role Service)

对应 Java 项目中的 RoleService，负责角色的增删改查、权限分配等核心业务逻辑。

所有数据库操作使用异步会话（AsyncSession），通过 db_manager.get_session("user")
获取数据库连接。每个方法独立管理事务边界。
"""
from typing import Optional, List

from sqlalchemy import select, func, and_, delete
from loguru import logger

from common.database import db_manager
from common.result import PageResult, ResultCode
from common.exceptions import BusinessException
from common.serializer import model_to_dict
from apps.user_auth.models import Role, Permission, RolePermission, UserRole


class RoleService:
    """
    角色管理服务

    提供角色的分页查询、CRUD、权限分配等核心方法。
    所有方法均为静态方法，无需实例化。

    日志前缀统一使用 [角色服务]，便于日志检索与问题定位。
    """

    # ========================================================================
    # 查询方法
    # ========================================================================

    @staticmethod
    async def page_roles(
        current: int = 1,
        size: int = 10,
        role_name: Optional[str] = None,
        role_code: Optional[str] = None,
        status: Optional[int] = None,
    ) -> PageResult[dict]:
        """
        分页查询角色列表，附带每个角色的用户数量统计

        支持按角色名称、角色编码模糊搜索，以及状态精确筛选。
        结果按排序号升序、创建时间降序排列。

        Args:
            current: 当前页码，从 1 开始
            size: 每页数量，最大 100
            role_name: 角色名称模糊搜索（基于 LIKE %keyword%）
            role_code: 角色编码模糊搜索（基于 LIKE %keyword%）
            status: 状态筛选（0=禁用，1=正常，None=全部）

        Returns:
            PageResult[dict]: 分页结果，records 中每条记录包含:
                - 角色的所有基本字段
                - user_count: 拥有该角色的用户数量

        Raises:
            BusinessException: 数据库操作异常时向上抛出
        """
        logger.info(
            f"[角色服务] 分页查询角色: current={current}, size={size}, "
            f"role_name={role_name}, role_code={role_code}, status={status}"
        )

        async with db_manager.get_session("user") as session:
            # 构建查询条件
            conditions = [Role.deleted == 0]

            if role_name:
                conditions.append(Role.role_name.contains(role_name))
            if role_code:
                conditions.append(Role.role_code.contains(role_code))
            if status is not None:
                conditions.append(Role.status == status)

            # 统计总数
            total_stmt = select(func.count()).select_from(Role).where(and_(*conditions))
            total = (await session.execute(total_stmt)).scalar() or 0

            # 分页查询，按排序号和创建时间排序
            stmt = (
                select(Role)
                .where(and_(*conditions))
                .offset((current - 1) * size)
                .limit(size)
                .order_by(Role.sort.asc(), Role.created_at.desc())
            )
            result = await session.execute(stmt)
            roles = result.scalars().all()

            # 构建记录列表，为每个角色统计用户数
            records = []
            for role in roles:
                record = model_to_dict(role)
                # 统计拥有此角色的活跃用户数量
                user_count_stmt = (
                    select(func.count())
                    .select_from(UserRole)
                    .where(UserRole.role_id == role.id)  # UserRole 无 deleted 列
                )
                count_val = (await session.execute(user_count_stmt)).scalar() or 0
                record["userCount"] = count_val
                records.append(record)

            logger.info(
                f"[角色服务] 分页查询角色成功: total={total}, 当前页记录数={len(records)}"
            )
            return PageResult.of(current, size, total, records)

    @staticmethod
    async def get_all_roles() -> List[dict]:
        """
        获取所有活跃角色（不分页）

        仅返回状态为正常（status=1）且未删除的角色，按排序号升序排列。
        适合需要完整角色列表的场景（如权限配置页）。

        Args:
            无

        Returns:
            List[dict]: 角色字典列表，每个字典包含角色的所有基本字段

        Raises:
            BusinessException: 数据库操作异常时向上抛出
        """
        logger.info("[角色服务] 查询所有活跃角色")

        async with db_manager.get_session("user") as session:
            result = await session.execute(
                select(Role)
                .where(and_(Role.deleted == 0, Role.status == 1))
                .order_by(Role.sort.asc())
            )
            roles = result.scalars().all()
            records = [model_to_dict(r) for r in roles]

            logger.info(f"[角色服务] 查询所有活跃角色成功: 共 {len(records)} 条")
            return records

    @staticmethod
    async def list_roles() -> List[dict]:
        """
        获取角色简单列表（不分页，用于下拉选择框）

        返回所有未删除角色的 id、role_name、role_code，按排序号升序排列。
        仅返回前端下拉选择所需的必要字段，减少数据传输量。

        Args:
            无

        Returns:
            List[dict]: 角色简要列表，格式为 [{id, role_name, role_code}, ...]

        Raises:
            BusinessException: 数据库操作异常时向上抛出
        """
        logger.info("[角色服务] 查询角色下拉列表")

        async with db_manager.get_session("user") as session:
            result = await session.execute(
                select(Role)
                .where(Role.deleted == 0)
                .order_by(Role.sort.asc())
            )
            roles = result.scalars().all()

            records = [
                {
                    "id": r.id,
                    "roleName": r.role_name,
                    "roleCode": r.role_code,
                }
                for r in roles
            ]

            logger.info(f"[角色服务] 查询角色下拉列表成功: 共 {len(records)} 条")
            return records

    # ========================================================================
    # 增删改方法
    # ========================================================================

    @staticmethod
    async def create_role(dto) -> dict:
        """
        创建新角色

        检查角色编码是否已被未删除的角色使用，若重复则拒绝创建。
        创建成功后默认状态为正常（status=1）。

        Args:
            dto: RoleCreateDTO 实例，包含以下字段:
                - role_name (str): 角色显示名称
                - role_code (str): 角色唯一编码
                - description (Optional[str]): 角色描述
                - sort (int): 排序号

        Returns:
            dict: 新创建的角色信息字典，包含 id、role_name、role_code 等字段

        Raises:
            BusinessException: 角色编码已存在时抛出，code=USER_ALREADY_EXIST
        """
        logger.info(
            f"[角色服务] 创建角色: role_code={dto.role_code}, role_name={dto.role_name}"
        )

        async with db_manager.get_session("user") as session:
            # 检查角色编码唯一性
            existing = await session.execute(
                select(Role).where(
                    and_(Role.role_code == dto.role_code, Role.deleted == 0)
                )
            )
            if existing.scalar_one_or_none():
                logger.warning(
                    f"[角色服务] 创建角色失败: 角色编码 '{dto.role_code}' 已存在"
                )
                raise BusinessException(ResultCode.USER_ALREADY_EXIST, "角色代码已存在")

            # 创建角色实例
            role = Role(
                role_name=dto.role_name,
                role_code=dto.role_code,
                description=dto.description,
                sort=dto.sort,
                status=1,  # 新建角色默认为正常状态
            )
            session.add(role)
            await session.flush()

            logger.info(
                f"[角色服务] 角色创建成功: ID={role.id}, code={role.role_code}"
            )
            return model_to_dict(role)

    @staticmethod
    async def get_role_detail(role_id: int) -> dict:
        """
        获取角色详情（含关联权限列表）

        查询指定角色的完整信息，同时查询并通过 RolePermission 关联表
        获取该角色拥有的所有未删除权限。

        Args:
            role_id: 角色ID

        Returns:
            dict: 角色详情字典，包含所有基本字段和 permissions 字段:
                permissions: 权限简要列表 [{id, permission_name, permission_code}, ...]

        Raises:
            BusinessException: 角色不存在时抛出，code=NOT_FOUND
        """
        logger.info(f"[角色服务] 查询角色详情: role_id={role_id}")

        async with db_manager.get_session("user") as session:
            # 查询角色
            result = await session.execute(
                select(Role).where(and_(Role.id == role_id, Role.deleted == 0))
            )
            role = result.scalar_one_or_none()
            if role is None:
                logger.warning(f"[角色服务] 查询角色详情失败: ID={role_id} 不存在")
                raise BusinessException(ResultCode.NOT_FOUND, "角色不存在")

            # 构建角色基本信息
            record = model_to_dict(role)

            # 查询角色关联的有效权限
            perm_result = await session.execute(
                select(Permission)
                .join(RolePermission, RolePermission.permission_id == Permission.id)
                .where(
                    and_(
                        RolePermission.role_id == role_id,
                        # RolePermission 无 deleted 列,
                        Permission.deleted == 0,
                    )
                )
                .order_by(Permission.sort.asc())
            )
            permissions = perm_result.scalars().all()
            record["permissions"] = [model_to_dict(p) for p in permissions]

            logger.info(
                f"[角色服务] 查询角色详情成功: ID={role_id}, 关联权限数={len(permissions)}"
            )
            return record

    @staticmethod
    async def update_role(role_id: int, dto) -> dict:
        """
        更新角色信息（部分更新）

        仅更新传入的非空字段（exclude_unset=True），未传入的字段保持原值不变。
        若角色不存在则抛出异常。

        Args:
            role_id: 要更新的角色ID
            dto: RoleUpdateDTO 实例，包含可选的更新字段:
                - role_name (Optional[str]): 角色显示名称
                - description (Optional[str]): 角色描述
                - sort (Optional[int]): 排序号
                - status (Optional[int]): 状态（0=禁用，1=正常）

        Returns:
            dict: 更新后的角色信息字典

        Raises:
            BusinessException: 角色不存在时抛出，code=NOT_FOUND
        """
        logger.info(f"[角色服务] 更新角色: role_id={role_id}")

        async with db_manager.get_session("user") as session:
            # 查找角色
            result = await session.execute(
                select(Role).where(and_(Role.id == role_id, Role.deleted == 0))
            )
            role = result.scalar_one_or_none()
            if role is None:
                logger.warning(f"[角色服务] 更新角色失败: ID={role_id} 不存在")
                raise BusinessException(ResultCode.NOT_FOUND, "角色不存在")

            # 仅更新传入的非空字段
            update_data = dto.model_dump(exclude_unset=True)
            for key, value in update_data.items():
                if value is not None:
                    setattr(role, key, value)

            await session.flush()

            logger.info(f"[角色服务] 角色更新成功: ID={role_id}")
            return model_to_dict(role)

    @staticmethod
    async def delete_role(role_id: int) -> None:
        """
        软删除角色，同时清理关联的用户角色记录和权限分配记录

        删除流程（事务内顺序执行）：
            1. 验证角色是否存在且未被软删除
            2. 删除该角色的所有用户分配记录（UserRole 表物理删除）
            3. 删除该角色的所有权限分配记录（RolePermission 表物理删除）
            4. 将角色标记为已删除（deleted=1）

        Args:
            role_id: 要删除的角色ID

        Raises:
            BusinessException: 角色不存在时抛出，code=NOT_FOUND
        """
        logger.info(f"[角色服务] 删除角色: role_id={role_id}")

        async with db_manager.get_session("user") as session:
            # 查找角色
            result = await session.execute(
                select(Role).where(and_(Role.id == role_id, Role.deleted == 0))
            )
            role = result.scalar_one_or_none()
            if role is None:
                logger.warning(f"[角色服务] 删除角色失败: ID={role_id} 不存在")
                raise BusinessException(ResultCode.NOT_FOUND, "角色不存在")

            # 清理角色与用户的关联记录
            await session.execute(
                delete(UserRole).where(UserRole.role_id == role_id)
            )
            # 清理角色与权限的关联记录
            await session.execute(
                delete(RolePermission).where(RolePermission.role_id == role_id)
            )

            # 软删除角色
            role.deleted = 1
            await session.flush()

            logger.info(f"[角色服务] 角色删除成功: ID={role_id}")

    # ========================================================================
    # 权限管理方法
    # ========================================================================

    @staticmethod
    async def assign_permissions(role_id: int, permission_ids: List[int]) -> None:
        """
        为角色分配权限（全量替换策略）

        采用全量替换策略：
            1. 验证目标角色是否存在且未被删除
            2. 校验 permission_ids 中所有权限 ID 是否有效（权限存在且未删除）
            3. 移除角色现有的所有权限关联（RolePermission 表物理删除）
            4. 按新权限列表逐条创建关联记录

        Args:
            role_id: 目标角色ID
            permission_ids: 要分配的权限ID列表（完整列表，非增量）

        Raises:
            BusinessException: 角色不存在时抛出，code=NOT_FOUND
            BusinessException: 部分权限ID无效时抛出，code=PARAM_ERROR
        """
        logger.info(
            f"[角色服务] 为角色分配权限: role_id={role_id}, permission_ids={permission_ids}"
        )

        async with db_manager.get_session("user") as session:
            # 验证角色存在
            role_result = await session.execute(
                select(Role).where(and_(Role.id == role_id, Role.deleted == 0))
            )
            role = role_result.scalar_one_or_none()
            if role is None:
                logger.warning(
                    f"[角色服务] 权限分配失败: 角色 ID={role_id} 不存在"
                )
                raise BusinessException(ResultCode.NOT_FOUND, "角色不存在")

            # 验证传入的权限 ID 是否全部有效
            if permission_ids:
                valid_result = await session.execute(
                    select(Permission.id).where(
                        and_(
                            Permission.id.in_(permission_ids),
                            Permission.deleted == 0,
                        )
                    )
                )
                valid_ids = set(row[0] for row in valid_result)
                if set(permission_ids) != valid_ids:
                    logger.warning(
                        f"[角色服务] 权限分配失败: 部分权限ID无效。"
                        f"请求={permission_ids}, 有效={valid_ids}"
                    )
                    raise BusinessException(
                        ResultCode.PARAM_ERROR, "部分权限ID无效"
                    )

            # 全量替换：先移除所有旧权限，再添加新权限
            await session.execute(
                delete(RolePermission).where(RolePermission.role_id == role_id)
            )

            for perm_id in permission_ids:
                rp = RolePermission(role_id=role_id, permission_id=perm_id)
                session.add(rp)

            await session.flush()

            logger.info(
                f"[角色服务] 角色权限分配成功: role_id={role_id}, 权限数={len(permission_ids)}"
            )

    @staticmethod
    async def get_role_permissions(role_id: int) -> List[dict]:
        """
        获取角色拥有的权限列表

        查询指定角色关联的所有有效权限，返回完整的权限信息，
        包含权限名称、编码、类型、路径等字段。

        Args:
            role_id: 角色ID

        Returns:
            List[dict]: 权限详情列表，每个字典包含:
                - id: 权限ID
                - permission_name: 权限名称
                - permission_code: 权限编码
                - parent_id: 父权限ID
                - permission_type: 权限类型（1=菜单，2=按钮，3=API）
                - path: 前端路由路径
                - icon: 图标名称
                - sort: 排序号
                - status: 状态

        Raises:
            BusinessException: 角色不存在时抛出，code=NOT_FOUND
        """
        logger.info(f"[角色服务] 查询角色权限: role_id={role_id}")

        async with db_manager.get_session("user") as session:
            # 验证角色存在
            role_result = await session.execute(
                select(Role).where(and_(Role.id == role_id, Role.deleted == 0))
            )
            role = role_result.scalar_one_or_none()
            if role is None:
                logger.warning(
                    f"[角色服务] 查询角色权限失败: 角色 ID={role_id} 不存在"
                )
                raise BusinessException(ResultCode.NOT_FOUND, "角色不存在")

            # 查询角色关联的有效权限（通过 RolePermission 关联表 JOIN）
            perm_result = await session.execute(
                select(Permission)
                .join(RolePermission, RolePermission.permission_id == Permission.id)
                .where(
                    and_(
                        RolePermission.role_id == role_id,
                        # RolePermission 无 deleted 列,
                        Permission.deleted == 0,
                    )
                )
                .order_by(Permission.sort.asc())
            )
            permissions = perm_result.scalars().all()

            # 构建权限详情列表
            perm_list = [model_to_dict(p) for p in permissions]

            logger.info(
                f"[角色服务] 查询角色权限成功: role_id={role_id}, 权限数={len(perm_list)}"
            )
            return perm_list
