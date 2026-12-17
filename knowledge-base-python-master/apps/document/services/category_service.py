"""分类服务 —— 文档分类的 CRUD 及树形结构操作。

匹配 Java CategoryService，管理 kb_category 表。
提供分类的增删改查、树形层级构建、子分类查询及文档计数统计。
"""
from typing import Optional, List

from sqlalchemy import select, update, func, and_
from loguru import logger

from common.database import db_manager
from common.exceptions import BusinessException, NotFoundException
from common.result import ResultCode
from common.serializer import model_to_dict
from apps.document.models import Category, Document
from apps.document.schemas.category import (
    CategoryCreateDTO,
    CategoryUpdateDTO,
    CategoryVO,
    CategoryTree,
)


class CategoryService:
    """分类服务 —— 管理文档分类的树形层级结构。

    管理 kb_category 表，提供分类的创建、更新、软删除、
    完整分类树构建（递归嵌套子节点）、直接子分类查询、
    祖先/后代关系判断、递归收集所有后代ID、
    分类文档计数增减等功能。
    """

    DB_NAME = "document"

    @staticmethod
    async def create_category(dto: CategoryCreateDTO) -> Category:
        """创建新的分类节点。

        处理流程：
        1. 如果 parent_id > 0，验证父级分类存在
        2. 验证分类编码（category_code）唯一性
        3. 创建分类记录

        Args:
            dto: 分类创建请求数据，包含名称、编码、父级ID等信息

        Returns:
            创建成功的 Category VO 字典

        Raises:
            NotFoundException: 父级分类不存在
            BusinessException: 分类编码已存在
        """
        async with db_manager.get_session(CategoryService.DB_NAME) as session:
            # Validate parent exists when not root
            if dto.parent_id > 0:
                parent_result = await session.execute(
                    select(Category).where(
                        and_(Category.id == dto.parent_id, Category.deleted == 0)
                    )
                )
                parent = parent_result.scalar_one_or_none()
                if not parent:
                    raise NotFoundException("父级分类不存在")

            # Check category_code uniqueness
            code_result = await session.execute(
                select(Category).where(
                    and_(Category.category_code == dto.category_code, Category.deleted == 0)
                )
            )
            if code_result.scalar_one_or_none():
                raise BusinessException(
                    ResultCode.DOCUMENT_ALREADY_EXIST, f"分类编码 '{dto.category_code}' 已存在"
                )

            category = Category(
                parent_id=dto.parent_id,
                category_name=dto.category_name,
                category_code=dto.category_code,
                description=dto.description,
                category_icon=dto.icon,
                sort=dto.sort,
                status=dto.status,
            )
            session.add(category)
            await session.flush()
            await session.refresh(category)

            logger.info(f"Created category: id={category.id}, name={category.category_name}")
            return CategoryService._category_to_vo(category)

    @staticmethod
    async def update_category(cat_id: int, dto: CategoryUpdateDTO) -> dict:
        """更新分类信息。

        处理流程：
        1. 查找并验证分类存在
        2. 如果变更 parent_id，验证目标父级存在且不形成循环引用
        3. 如果变更 category_code，验证编码唯一性
        4. 应用非 None 字段的更新

        Args:
            cat_id: 分类ID
            dto: 分类更新请求数据

        Returns:
            更新后的 Category ORM 对象

        Raises:
            NotFoundException: 分类不存在或父级分类不存在
            BusinessException: 不能将分类设为自己/子分类的子节点，或编码重复
        """
        async with db_manager.get_session(CategoryService.DB_NAME) as session:
            result = await session.execute(
                select(Category).where(
                    and_(Category.id == cat_id, Category.deleted == 0)
                )
            )
            category = result.scalar_one_or_none()
            if not category:
                raise NotFoundException("分类不存在")

            # Validate parent_id if being changed
            if dto.parent_id is not None and dto.parent_id != category.parent_id:
                if dto.parent_id == cat_id:
                    raise BusinessException(ResultCode.PARAM_ERROR, "不能将分类的父级设为自己")

                if dto.parent_id > 0:
                    parent_result = await session.execute(
                        select(Category).where(
                            and_(Category.id == dto.parent_id, Category.deleted == 0)
                        )
                    )
                    if not parent_result.scalar_one_or_none():
                        raise NotFoundException("父级分类不存在")

                    # Prevent circular reference: new parent must not be a descendant
                    if await CategoryService.is_descendant(cat_id, dto.parent_id):
                        raise BusinessException(
                            ResultCode.PARAM_ERROR, "不能将分类移动到其子分类下"
                        )

            # Validate code uniqueness if being changed
            if dto.category_code is not None and dto.category_code != category.category_code:
                code_result = await session.execute(
                    select(Category).where(
                        and_(
                            Category.category_code == dto.category_code,
                            Category.id != cat_id,
                            Category.deleted == 0,
                        )
                    )
                )
                if code_result.scalar_one_or_none():
                    raise BusinessException(
                        ResultCode.DOCUMENT_ALREADY_EXIST,
                        f"分类编码 '{dto.category_code}' 已存在",
                    )

            # Apply updates
            update_data = dto.model_dump(exclude_unset=True, exclude_none=False)
            for field, value in update_data.items():
                if value is not None:
                    setattr(category, field, value)

            await session.flush()
            await session.refresh(category)
            logger.info(f"Updated category: id={cat_id}")
            return CategoryService._category_to_vo(category)

    @staticmethod
    async def delete_category(cat_id: int) -> None:
        """软删除分类。

        处理流程：
        1. 查找并验证分类存在
        2. 检查是否存在子分类，如有则拒绝删除
        3. 检查分类下是否存在文档，如有则拒绝删除
        4. 软删除分类记录

        Args:
            cat_id: 分类ID

        Raises:
            NotFoundException: 分类不存在
            BusinessException: 分类下存在子分类或文档，无法删除
        """
        async with db_manager.get_session(CategoryService.DB_NAME) as session:
            result = await session.execute(
                select(Category).where(
                    and_(Category.id == cat_id, Category.deleted == 0)
                )
            )
            category = result.scalar_one_or_none()
            if not category:
                raise NotFoundException("分类不存在")

            # Check for child categories
            child_result = await session.execute(
                select(func.count(Category.id)).where(
                    and_(Category.parent_id == cat_id, Category.deleted == 0)
                )
            )
            child_count = child_result.scalar()
            if child_count and child_count > 0:
                raise BusinessException(
                    ResultCode.ERROR, f"分类下存在 {child_count} 个子分类，无法删除"
                )

            # Check for documents in this category
            doc_result = await session.execute(
                select(func.count(Document.id)).where(
                    and_(Document.category_id == cat_id, Document.deleted == 0)
                )
            )
            doc_count = doc_result.scalar()
            if doc_count and doc_count > 0:
                raise BusinessException(
                    ResultCode.ERROR, f"分类下存在 {doc_count} 个文档，无法删除"
                )

            category.deleted = 1
            await session.flush()
            logger.info(f"Deleted category: id={cat_id}")

    @staticmethod
    def _category_to_vo(cat: Category) -> dict:
        """将 Category ORM 对象转换为 Java CategoryVO 格式的字典。

        映射关系（对应 Java CategoryServiceImpl.convertToVO）：
        - category_name  → name
        - sort           → sortOrder
        - category_icon  → icon
        - document_count → documentCount
        - parent_id      → parentId
        """
        return {
            "id": str(cat.id) if cat.id is not None else None,
            "name": cat.category_name,
            "description": cat.description,
            "parentId": str(cat.parent_id) if cat.parent_id is not None else None,
            "sortOrder": cat.sort,
            "icon": cat.category_icon,
            "documentCount": cat.document_count or 0,
        }

    @staticmethod
    async def get_category_tree() -> list[CategoryTree]:
        """构建完整的分类树结构。

        处理流程：
        1. 查询所有未被删除的分类
        2. 按 parent_id、sort、id 排序
        3. 通过递归构建从根节点开始的完整树形结构

        Returns:
            CategoryTree 根节点列表（包含嵌套的子节点）
        """
        async with db_manager.get_session(CategoryService.DB_NAME) as session:
            result = await session.execute(
                select(Category)
                .where(Category.deleted == 0)
                .order_by(Category.parent_id, Category.sort, Category.id)
            )
            categories = result.scalars().all()

            if not categories:
                return []

            # Build tree
            return CategoryService._build_tree(categories, parent_id=0)

    @staticmethod
    async def get_category_children(parent_id: int, status: int = None) -> list[CategoryVO]:
        """获取指定分类的所有直接子分类。

        处理流程：
        1. 按 parent_id 查询直接子分类
        2. 可选按状态筛选
        3. 按 sort 和 id 排序

        Args:
            parent_id: 父级分类ID
            status: 可选的状态筛选 (0=禁用, 1=启用)

        Returns:
            CategoryVO 列表（仅包含直接子节点）
        """
        async with db_manager.get_session(CategoryService.DB_NAME) as session:
            conditions = [
                Category.parent_id == parent_id,
                Category.deleted == 0,
            ]
            if status is not None:
                conditions.append(Category.status == status)

            result = await session.execute(
                select(Category)
                .where(and_(*conditions))
                .order_by(Category.sort, Category.id)
            )
            categories = result.scalars().all()

            return [
                CategoryService._category_to_vo(cat) for cat in categories
            ]

    @staticmethod
    async def is_descendant(ancestor_id: int, child_id: int) -> bool:
        """判断 child_id 是否为 ancestor_id 的后代节点。

        处理流程：
        1. 从 child_id 出发，沿着 parent_id 链向上追溯
        2. 检查祖先链中是否包含 ancestor_id
        3. 使用 visited 集合防止循环引用

        Args:
            ancestor_id: 可能是祖先的分类ID
            child_id: 可能是后代的分类ID

        Returns:
            True 表示 child_id 是 ancestor_id 的后代
        """
        if ancestor_id == child_id:
            return True

        async with db_manager.get_session(CategoryService.DB_NAME) as session:
            current_id = child_id
            visited = set()

            while current_id != 0:
                if current_id in visited:
                    break  # safeguard against cycles
                visited.add(current_id)

                result = await session.execute(
                    select(Category.parent_id).where(
                        and_(Category.id == current_id, Category.deleted == 0)
                    )
                )
                row = result.first()
                if not row:
                    return False
                current_id = row[0]
                if current_id == ancestor_id:
                    return True

            return False

    @staticmethod
    async def get_all_descendant_ids(category_id: int) -> List[int]:
        """收集指定分类的所有后代节点ID（含自身）。

        处理流程：
        1. 查询所有有效分类记录
        2. 构建 parent_id -> children 的映射
        3. 通过 BFS（广度优先搜索）从目标分类出发收集所有后代

        用于文档查询时按分类（含子分类）递归筛选。

        Args:
            category_id: 起始分类ID

        Returns:
            包含自身及所有后代分类ID的列表
        """
        async with db_manager.get_session(CategoryService.DB_NAME) as session:
            result = await session.execute(
                select(Category)
                .where(Category.deleted == 0)
                .order_by(Category.parent_id)
            )
            categories = result.scalars().all()

        # Map parent_id -> children
        children_map: dict[int, list[int]] = {}
        for cat in categories:
            children_map.setdefault(cat.parent_id, []).append(cat.id)

        # Collect descendants via BFS/DFS
        descendant_ids = []
        queue = [category_id]
        while queue:
            current = queue.pop(0)
            descendant_ids.append(current)
            for child in children_map.get(current, []):
                queue.append(child)

        return descendant_ids

    @staticmethod
    async def increment_document_count(cat_id: int, delta: int = 1) -> None:
        """递增或递减分类的文档计数。

        当文档创建/删除/移动时调用，保持分类的 document_count 字段
        与实际的文档数量同步。

        Args:
            cat_id: 分类ID
            delta: 增量值，正数为增加，负数为减少
        """
        if not cat_id:
            return
        async with db_manager.get_session(CategoryService.DB_NAME) as session:
            await session.execute(
                update(Category)
                .where(and_(Category.id == cat_id, Category.deleted == 0))
                .values(document_count=Category.document_count + delta)
            )
            await session.flush()

    @staticmethod
    def _build_tree(
        categories: list[Category], parent_id: int = 0
    ) -> list[CategoryTree]:
        """递归构建分类树结构（内部辅助方法）。

        从平铺的分类列表中，按 parent_id 递归组织成树形嵌套结构。

        Args:
            categories: 平铺的分类 ORM 对象列表
            parent_id: 当前层级要查找的父节点ID

        Returns:
            CategoryTree 节点列表（含递归嵌套的子节点）
        """
        tree = []
        for cat in categories:
            if cat.parent_id != parent_id:
                continue
            children = CategoryService._build_tree(categories, cat.id)
            d = CategoryService._category_to_vo(cat)
            d["children"] = children
            tree.append(d)
        return tree

    @staticmethod
    async def get_all_categories() -> List[dict]:
        """获取所有**启用**分类的平铺列表（对应 Java ``getAllCategories``）。

        与 ``get_category_tree`` 的区别：本方法返回扁平数组，不嵌套 children。
        仅返回 status=1（启用）且未删除的分类，按 sort 升序。
        """
        logger.info("[分类服务] 查询分类平铺列表")
        async with db_manager.get_session(CategoryService.DB_NAME) as session:
            result = await session.execute(
                select(Category)
                .where(and_(Category.deleted == 0, Category.status == 1))
                .order_by(Category.sort.asc(), Category.id.asc())
            )
            categories = result.scalars().all()
        records = [CategoryService._category_to_vo(c) for c in categories]
        logger.info(f"[分类服务] 分类平铺列表查询完成: {len(records)} 条")
        return records

    @staticmethod
    async def move_category(category_id: int, new_parent_id: Optional[int]) -> bool:
        """把分类移动到新的父分类下（对应 Java ``moveCategory``）。

        校验规则（与 Java 一致）：
        1. 分类必须存在
        2. 不能移动到自己
        3. 新父分类（>0 时）必须存在
        4. 不能移动到自己的子分类下（防止成环）

        Args:
            category_id: 被移动的分类 ID
            new_parent_id: 新父分类 ID（0 或 None 表示移动到顶级）

        Returns:
            bool: 是否移动成功

        Raises:
            NotFoundException: 分类或父分类不存在
            BusinessException: 移动到自身 / 自己的子分类下
        """
        target_parent = new_parent_id or 0
        logger.info(
            f"[分类服务] 移动分类: category_id={category_id}, new_parent_id={target_parent}"
        )

        async with db_manager.get_session(CategoryService.DB_NAME) as session:
            result = await session.execute(
                select(Category).where(
                    and_(Category.id == category_id, Category.deleted == 0)
                )
            )
            category = result.scalar_one_or_none()
            if category is None:
                raise NotFoundException("分类不存在")

            if target_parent == category_id:
                raise BusinessException(ResultCode.ERROR, "不能移动到自己")

            if target_parent > 0:
                parent_result = await session.execute(
                    select(Category).where(
                        and_(Category.id == target_parent, Category.deleted == 0)
                    )
                )
                if parent_result.scalar_one_or_none() is None:
                    raise NotFoundException("父分类不存在")

                if await CategoryService.is_descendant(category_id, target_parent):
                    raise BusinessException(ResultCode.ERROR, "不能移动到自己的子分类下")

            category.parent_id = target_parent
            await session.flush()

        logger.info(
            f"[分类服务] 分类移动完成: category_id={category_id}, "
            f"new_parent_id={target_parent}"
        )
        return True

    @staticmethod
    async def get_category_by_id(cat_id: int) -> Optional[CategoryVO]:
        """根据主键ID获取单个分类信息。

        Args:
            cat_id: 分类ID

        Returns:
            CategoryVO 对象，若分类不存在则返回 None
        """
        async with db_manager.get_session(CategoryService.DB_NAME) as session:
            result = await session.execute(
                select(Category).where(
                    and_(Category.id == cat_id, Category.deleted == 0)
                )
            )
            category = result.scalar_one_or_none()
            if category is None:
                return None
            return CategoryService._category_to_vo(category)
