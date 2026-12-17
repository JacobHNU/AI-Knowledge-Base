"""
权限管理服务层 (Permission Service)

对应 Java 项目中的 PermissionServiceImpl，
负责权限的 CRUD、树形结构构建、子节点查询等核心业务逻辑。

所有数据库操作使用异步会话（AsyncSession），通过 db_manager.get_session("user")
获取数据库连接。每个方法独立管理事务边界。
"""
from typing import Optional, List

from sqlalchemy import select, func, and_, or_, delete
from loguru import logger

from common.database import db_manager
from common.result import Result, ResultCode
from common.serializer import model_to_dict
from apps.user_auth.models import Permission, RolePermission, UserPermission


class PermissionService:
    """
    权限管理服务

    提供权限的增删改查、树形结构构建、子节点管理等核心方法。
    所有方法均为静态方法，无需实例化。
    """

    # 权限类型 int → Java PermissionVO 字符串映射
    _TYPE_MAP = {1: "menu", 2: "button", 3: "api"}

    # ---------------------------------------------------------------------------
    # 内部辅助方法
    # ---------------------------------------------------------------------------

    @staticmethod
    def _to_java_vo(perm: dict) -> dict:
        """将 model_to_dict 输出映射为 Java PermissionVO 字段名。

        转换规则:
          permissionName → name
          permissionCode → code
          permissionType (int) → type (字符串: menu/button/api)
          sort → sortOrder
        同时保留 description，移除 deleted/createBy/updateBy 等内部字段。
        """
        perm_type = perm.get("permissionType", 1)
        node = {
            "id": perm["id"],
            "name": perm.get("permissionName", ""),
            "code": perm.get("permissionCode", ""),
            "type": PermissionService._TYPE_MAP.get(perm_type, "menu"),
            "parentId": perm.get("parentId", "0"),
            "menuUrl": perm.get("menuUrl"),
            "apiUrl": perm.get("apiUrl"),
            "method": perm.get("method"),
            "description": perm.get("description"),
            "sortOrder": perm.get("sort", 0),
            "status": perm.get("status", 1),
            "createdAt": perm.get("createdAt"),
            "updatedAt": perm.get("updatedAt"),
        }
        if "children" in perm:
            node["children"] = [PermissionService._to_java_vo(c) for c in perm["children"]]
        return node

    @staticmethod
    def _build_tree(perms: List[dict], parent_id: int = 0) -> List[dict]:
        """
        从扁平权限列表构建树形结构（递归）

        递归地找到指定 parent_id 的所有子节点，
        对每个子节点再递归查找其子节点，最终构建完整的树形结构。

        Args:
            perms: 扁平权限字典列表，每个字典包含 id、parentId 等字段
            parent_id: 当前查找的父节点 ID，0 表示根节点

        Returns:
            List[dict]: 树形权限节点列表，每个节点包含 children 字段（如果有子节点）
        """
        tree = []
        for perm in perms:
            # model_to_dict 将 BigInteger 转为字符串，需要统一类型比较
            if int(perm["parentId"]) == parent_id:
                # 递归查找当前节点的子节点
                children = PermissionService._build_tree(perms, int(perm["id"]))
                node = dict(perm)
                if children:
                    node["children"] = children
                tree.append(node)
        return tree

    # ---------------------------------------------------------------------------
    # 查询方法
    # ---------------------------------------------------------------------------

    @staticmethod
    async def get_all_permissions(
        permission_name: Optional[str] = None,
        permission_code: Optional[str] = None,
        permission_type: Optional[int] = None,
        status: Optional[int] = None,
    ) -> Result:
        """
        获取所有权限（支持多条件筛选，返回扁平列表）

        支持按权限名称、编码模糊搜索，按类型、状态精确筛选。
        结果按排序号和 ID 升序排列。

        Args:
            permission_name: 权限名称模糊搜索关键字，可选
            permission_code: 权限编码模糊搜索关键字，可选
            permission_type: 权限类型精确筛选（1=菜单, 2=按钮, 3=API），可选
            status: 状态精确筛选（0=禁用, 1=正常），可选

        Returns:
            Result: 包含扁平权限字典列表的成功响应
        """
        logger.info(f"[权限服务] 查询所有权限: name={permission_name}, code={permission_code}, type={permission_type}, status={status}")

        async with db_manager.get_session("user") as session:
            # 构建查询条件
            conditions = [Permission.deleted == 0]

            # 模糊搜索条件
            if permission_name:
                conditions.append(Permission.permission_name.contains(permission_name))
            if permission_code:
                conditions.append(Permission.permission_code.contains(permission_code))

            # 精确筛选条件
            if permission_type is not None:
                conditions.append(Permission.permission_type == permission_type)
            if status is not None:
                conditions.append(Permission.status == status)

            result = await session.execute(
                select(Permission)
                .where(and_(*conditions))
                .order_by(Permission.sort.asc(), Permission.id.asc())
            )
            permissions = result.scalars().all()
            records = [model_to_dict(p) for p in permissions]

        logger.info(f"[权限服务] 查询到 {len(records)} 条权限记录")
        return Result.success(data=records).model_dump()

    @staticmethod
    async def page_permissions(
        current: int = 1,
        size: int = 10,
        keyword: Optional[str] = None,
    ) -> Result:
        """分页查询权限（匹配 Java PermissionServiceImpl.pagePermissions）。

        支持按权限名称或编码模糊搜索（keyword 同时匹配两者，OR 关系），
        返回结构对齐 MyBatis-Plus 的 IPage：
        ``{records, total, size, current, pages}``。

        Args:
            current: 当前页码（从 1 开始）。
            size: 每页条数。
            keyword: 搜索关键词（可选，匹配权限名称或编码）。

        Returns:
            Result: 分页结果。
        """
        current = max(1, current)
        size = max(1, min(size, 100))
        logger.info(
            f"[权限服务] 分页查询权限: current={current}, size={size}, keyword={keyword}"
        )

        async with db_manager.get_session("user") as session:
            conditions = [Permission.deleted == 0]
            if keyword:
                conditions.append(
                    or_(
                        Permission.permission_name.contains(keyword),
                        Permission.permission_code.contains(keyword),
                    )
                )

            count_result = await session.execute(
                select(func.count()).select_from(Permission).where(and_(*conditions))
            )
            total = int(count_result.scalar_one() or 0)

            result = await session.execute(
                select(Permission)
                .where(and_(*conditions))
                .order_by(Permission.sort.asc(), Permission.id.asc())
                .offset((current - 1) * size)
                .limit(size)
            )
            records = [
                PermissionService._to_java_vo(model_to_dict(p))
                for p in result.scalars().all()
            ]

        pages = (total + size - 1) // size if size else 0
        logger.info(
            f"[权限服务] 权限分页查询完成: total={total}, current={current}, "
            f"返回={len(records)} 条"
        )
        return Result.success(
            data={
                "records": records,
                "total": total,
                "size": size,
                "current": current,
                "pages": pages,
            }
        ).model_dump()

    @staticmethod
    async def get_permission_tree(status: Optional[int] = None) -> Result:
        """
        获取权限树形结构

        将扁平权限列表转换为父子嵌套的树形结构，
        前端用于渲染菜单树、权限分配树等。

        Args:
            status: 状态筛选（可选，0=禁用, 1=正常）。
                    不传则返回所有未删除权限的树形结构。

        Returns:
            Result: 树形权限结构（根节点列表，每个节点包含 children 子节点列表）
        """
        logger.info(f"[权限服务] 查询权限树: status={status}")

        async with db_manager.get_session("user") as session:
            # 构建查询条件
            conditions = [Permission.deleted == 0]
            if status is not None:
                conditions.append(Permission.status == status)

            result = await session.execute(
                select(Permission)
                .where(and_(*conditions))
                .order_by(Permission.sort.asc(), Permission.id.asc())
            )
            permissions = result.scalars().all()
            records = [model_to_dict(p) for p in permissions]

        # 构建树形结构并映射为 Java PermissionVO 字段名
        tree = PermissionService._build_tree(records)
        tree = [PermissionService._to_java_vo(node) for node in tree]
        logger.info(f"[权限服务] 权限树构建完成，根节点数: {len(tree)}")
        return Result.success(data=tree).model_dump()

    @staticmethod
    async def list_permissions() -> Result:
        """
        获取权限简单列表（不分页，无树结构，用于下拉选择框）

        返回所有未删除权限的 id、permission_name、permission_code、parent_id，
        按排序号升序排列。前端用于权限选择下拉框或级联选择器。

        Returns:
            Result: 包含权限简要字典列表的成功响应，
                    每个字典仅含 id、permission_name、permission_code、parent_id
        """
        logger.info("[权限服务] 查询权限简单列表（下拉选择用）")

        async with db_manager.get_session("user") as session:
            result = await session.execute(
                select(Permission)
                .where(Permission.deleted == 0)
                .order_by(Permission.sort.asc(), Permission.id.asc())
            )
            permissions = result.scalars().all()

            # 仅返回下拉选择所需的字段
            records = [
                {
                    "id": p.id,
                    "permissionName": p.permission_name,
                    "permissionCode": p.permission_code,
                    "parentId": p.parent_id,
                }
                for p in permissions
            ]

        logger.info(f"[权限服务] 查询到 {len(records)} 条权限（简单列表）")
        return Result.success(data=records).model_dump()

    @staticmethod
    async def get_permission_detail(perm_id: int) -> Result:
        """
        获取单个权限节点详情

        根据权限 ID 查询权限的完整信息。

        Args:
            perm_id: 权限ID

        Returns:
            Result: 成功时包含权限详情字典；权限不存在时返回 NOT_FOUND 错误

        Raises:
            无（通过 Result 返回错误状态码）
        """
        logger.info(f"[权限服务] 查询权限详情: ID={perm_id}")

        async with db_manager.get_session("user") as session:
            result = await session.execute(
                select(Permission).where(
                    and_(Permission.id == perm_id, Permission.deleted == 0)
                )
            )
            permission = result.scalar_one_or_none()
            if permission is None:
                logger.warning(f"[权限服务] 查询权限详情失败：ID={perm_id} 不存在")
                return Result.error(
                    code=ResultCode.NOT_FOUND,
                    message="权限不存在",
                ).model_dump()

        logger.info(f"[权限服务] 权限详情查询成功: ID={perm_id}, code={permission.permission_code}")
        return Result.success(data=model_to_dict(permission)).model_dump()

    @staticmethod
    async def get_children(perm_id: int) -> Result:
        """
        获取指定权限节点的直接子权限

        仅返回一级子节点（不递归），用于渐进式加载菜单树。
        调用前会先验证父权限是否存在。

        Args:
            perm_id: 父权限ID

        Returns:
            Result: 成功时包含直接子权限字典列表，按排序号升序排列；
                    父权限不存在时返回 NOT_FOUND 错误
        """
        logger.info(f"[权限服务] 查询子权限: parent_id={perm_id}")

        async with db_manager.get_session("user") as session:
            # 先验证父权限是否存在
            parent_result = await session.execute(
                select(Permission).where(
                    and_(Permission.id == perm_id, Permission.deleted == 0)
                )
            )
            parent = parent_result.scalar_one_or_none()
            if parent is None:
                logger.warning(f"[权限服务] 查询子权限失败：父权限 ID={perm_id} 不存在")
                return Result.error(
                    code=ResultCode.NOT_FOUND,
                    message="父权限不存在",
                ).model_dump()

            # 查询直接子权限
            result = await session.execute(
                select(Permission)
                .where(
                    and_(
                        Permission.parent_id == perm_id,
                        Permission.deleted == 0,
                    )
                )
                .order_by(Permission.sort.asc(), Permission.id.asc())
            )
            children = result.scalars().all()
            records = [model_to_dict(p) for p in children]

        logger.info(f"[权限服务] 查询到 {len(records)} 个直接子权限 (parent_id={perm_id})")
        return Result.success(data=records).model_dump()

    # ---------------------------------------------------------------------------
    # 写入方法
    # ---------------------------------------------------------------------------

    @staticmethod
    async def create_permission(dto) -> Result:
        """
        创建新权限节点

        检查权限编码唯一性和父节点有效性后创建。
        如果指定的 parent_id 非 0，需要验证父权限是否存在。

        Args:
            dto: PermissionCreateDTO 权限创建请求体，包含：
                 - permission_name: 权限显示名称
                 - permission_code: 权限唯一编码
                 - parent_id: 父权限ID（0=顶级节点）
                 - permission_type: 权限类型（1=菜单, 2=按钮, 3=API）
                 - path: 前端路由路径（可选）
                 - icon: 图标名称（可选）
                 - sort: 排序号
                 - description: 权限描述（可选）

        Returns:
            Result: 成功时包含新创建的权限字典；
                    权限编码已存在时返回 USER_ALREADY_EXIST 错误；
                    父权限不存在时返回 PARAM_ERROR 错误

        Raises:
            无（通过 Result 返回错误状态码）
        """
        logger.info(f"[权限服务] 创建权限: code={dto.permission_code}, name={dto.permission_name}")

        async with db_manager.get_session("user") as session:
            # 检查权限编码是否已存在
            existing = await session.execute(
                select(Permission).where(
                    and_(
                        Permission.permission_code == dto.permission_code,
                        Permission.deleted == 0,
                    )
                )
            )
            if existing.scalar_one_or_none():
                logger.warning(
                    f"[权限服务] 创建权限失败：权限编码 '{dto.permission_code}' 已存在"
                )
                return Result.error(
                    code=ResultCode.USER_ALREADY_EXIST,
                    message="权限代码已存在",
                ).model_dump()

            # 如果指定了父节点，验证父节点是否存在
            if dto.parent_id and dto.parent_id != 0:
                parent_result = await session.execute(
                    select(Permission).where(
                        and_(Permission.id == dto.parent_id, Permission.deleted == 0)
                    )
                )
                if parent_result.scalar_one_or_none() is None:
                    logger.warning(
                        f"[权限服务] 创建权限失败：父权限 ID={dto.parent_id} 不存在"
                    )
                    return Result.error(
                        code=ResultCode.PARAM_ERROR,
                        message="父权限不存在",
                    ).model_dump()

            # 创建权限
            permission = Permission(
                permission_name=dto.permission_name,
                permission_code=dto.permission_code,
                parent_id=dto.parent_id or 0,
                permission_type=dto.permission_type,
                path=dto.path,
                icon=dto.icon,
                sort=dto.sort,
                description=dto.description,
                status=1,  # 默认正常状态
            )
            session.add(permission)
            await session.flush()

            logger.info(
                f"[权限服务] 权限创建成功: code='{dto.permission_code}', ID={permission.id}"
            )
            return Result.success(
                message="权限创建成功",
                data=model_to_dict(permission),
            ).model_dump()

    @staticmethod
    async def update_permission(perm_id: int, dto) -> Result:
        """
        更新权限信息（部分更新）

        仅更新传入的非空字段（exclude_unset=True）。
        不会更新 permission_code 字段（权限编码创建后不可修改）。

        Args:
            perm_id: 要更新的权限ID
            dto: PermissionUpdateDTO 权限更新请求体，所有字段均为可选：
                 - permission_name: 权限名称
                 - parent_id: 父权限ID
                 - permission_type: 权限类型（1=菜单, 2=按钮, 3=API）
                 - path: 路由路径
                 - icon: 图标
                 - sort: 排序号
                 - status: 状态（0=禁用, 1=正常）
                 - description: 描述

        Returns:
            Result: 成功时包含更新后的权限字典；
                    权限不存在时返回 NOT_FOUND 错误

        Raises:
            无（通过 Result 返回错误状态码）
        """
        logger.info(f"[权限服务] 更新权限: ID={perm_id}")

        async with db_manager.get_session("user") as session:
            # 查找权限
            result = await session.execute(
                select(Permission).where(
                    and_(Permission.id == perm_id, Permission.deleted == 0)
                )
            )
            permission = result.scalar_one_or_none()
            if permission is None:
                logger.warning(f"[权限服务] 更新权限失败：ID={perm_id} 不存在")
                return Result.error(
                    code=ResultCode.NOT_FOUND,
                    message="权限不存在",
                ).model_dump()

            # 动态更新非空字段
            update_data = dto.model_dump(exclude_unset=True)
            for key, value in update_data.items():
                if value is not None:
                    setattr(permission, key, value)

            await session.flush()

            logger.info(f"[权限服务] 权限更新成功: ID={perm_id}")
            return Result.success(
                message="权限更新成功",
                data=model_to_dict(permission),
            ).model_dump()

    @staticmethod
    async def delete_permission(perm_id: int) -> Result:
        """
        软删除权限节点

        删除前检查是否存在子权限（有子权限时禁止删除，需要先删除子权限）。
        同时清理该权限在 RolePermission 和 UserPermission 表中的关联记录，
        防止留下孤儿数据。

        Args:
            perm_id: 要删除的权限ID

        Returns:
            Result: 成功时返回删除成功消息；
                    权限不存在时返回 NOT_FOUND 错误；
                    存在子权限时返回 PARAM_ERROR 错误（提示需先删除子权限）

        Raises:
            无（通过 Result 返回错误状态码）
        """
        logger.info(f"[权限服务] 删除权限: ID={perm_id}")

        async with db_manager.get_session("user") as session:
            # 查找权限
            result = await session.execute(
                select(Permission).where(
                    and_(Permission.id == perm_id, Permission.deleted == 0)
                )
            )
            permission = result.scalar_one_or_none()
            if permission is None:
                logger.warning(f"[权限服务] 删除权限失败：ID={perm_id} 不存在")
                return Result.error(
                    code=ResultCode.NOT_FOUND,
                    message="权限不存在",
                ).model_dump()

            # 检查是否存在子权限
            child_result = await session.execute(
                select(func.count()).select_from(Permission).where(
                    and_(
                        Permission.parent_id == perm_id,
                        Permission.deleted == 0,
                    )
                )
            )
            child_count = child_result.scalar() or 0
            if child_count > 0:
                logger.warning(
                    f"[权限服务] 删除权限失败：权限 {perm_id} 存在 {child_count} 个子权限"
                )
                return Result.error(
                    code=ResultCode.PARAM_ERROR,
                    message=f"存在 {child_count} 个子权限，请先删除子权限",
                ).model_dump()

            # 清理权限的角色关联
            rp_deleted = await session.execute(
                delete(RolePermission).where(RolePermission.permission_id == perm_id)
            )
            # 清理权限的用户直接关联
            up_deleted = await session.execute(
                delete(UserPermission).where(UserPermission.permission_id == perm_id)
            )

            # 软删除权限
            permission.deleted = 1
            await session.flush()

            logger.info(
                f"[权限服务] 权限删除成功: ID={perm_id}, "
                f"清理角色关联 {rp_deleted.rowcount} 条, 清理用户直接权限关联 {up_deleted.rowcount} 条"
            )
            return Result.success(message="权限删除成功").model_dump()
