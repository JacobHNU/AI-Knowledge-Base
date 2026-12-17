"""文件分类服务层 - 与 Java CategoryServiceImpl 完全对应。

管理 ``kb_file.tb_category`` 表（与 Java ``@TableName("tb_category")`` 一致），
提供文件分类的增删改查、树形结构构建、启用/停用切换。

业务规则（对齐 Java ``CategoryServiceImpl``）：
- 分类名称全局唯一（未删除范围内）
- 子分类层级 = 父分类层级 + 1，最多 5 级
- 存在子分类时不允许删除
- 更新时不修改父分类（不允许换父）
- 删除为逻辑删除（deleted=1）
"""

from typing import Any, Dict, List, Optional

from loguru import logger
from sqlalchemy import select, func, and_

from common.database import db_manager
from common.exceptions import BusinessException, NotFoundException
from common.result import ResultCode
from common.serializer import model_to_dict
from apps.file.models import FileCategory
from apps.file.schemas.file_category import FileCategoryCreate, FileCategoryUpdate

# 与 Java CategoryServiceImpl 保持一致的最大层级
MAX_LEVEL = 5


class FileCategoryService:
    """文件分类管理服务（对应 Java CategoryServiceImpl）。"""

    DB_NAME = "file"

    # ------------------------------------------------------------------
    # 内部辅助
    # ------------------------------------------------------------------

    @staticmethod
    async def _get_or_none(session, category_id: int) -> Optional[FileCategory]:
        """按 ID 查询未删除的分类。"""
        result = await session.execute(
            select(FileCategory).where(
                and_(FileCategory.id == category_id, FileCategory.deleted == 0)
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def _check_name_exists(session, name: str, exclude_id: Optional[int] = None) -> None:
        """校验分类名称唯一（对齐 Java checkNameExists）。"""
        conditions = [FileCategory.name == name, FileCategory.deleted == 0]
        if exclude_id is not None:
            conditions.append(FileCategory.id != exclude_id)
        result = await session.execute(
            select(func.count()).select_from(FileCategory).where(and_(*conditions))
        )
        if int(result.scalar_one() or 0) > 0:
            raise BusinessException(ResultCode.ERROR, "分类名称已存在")

    @staticmethod
    def _build_tree(records: List[Dict[str, Any]], parent_id: int = 0) -> List[Dict[str, Any]]:
        """由扁平列表递归构建分类树（parent_id=0 为根）。"""
        tree: List[Dict[str, Any]] = []
        for item in records:
            if int(item.get("parentId") or 0) == parent_id:
                children = FileCategoryService._build_tree(records, int(item["id"]))
                node = dict(item)
                node["children"] = children
                tree.append(node)
        return tree

    # ------------------------------------------------------------------
    # 写操作
    # ------------------------------------------------------------------

    @staticmethod
    async def create(dto: FileCategoryCreate) -> Dict[str, Any]:
        """创建文件分类（对齐 Java ``create``）。"""
        async with db_manager.get_session(FileCategoryService.DB_NAME) as session:
            await FileCategoryService._check_name_exists(session, dto.name)

            parent_id = dto.parent_id or 0
            level = 1
            if parent_id > 0:
                parent = await FileCategoryService._get_or_none(session, parent_id)
                if parent is None:
                    raise NotFoundException("父分类不存在")
                level = (parent.level or 1) + 1
                if level > MAX_LEVEL:
                    raise BusinessException(ResultCode.ERROR, "分类层级不能超过5层")

            category = FileCategory(
                name=dto.name,
                parent_id=parent_id,
                level=level,
                sort_order=dto.sort_order if dto.sort_order is not None else 0,
                icon=dto.icon,
                description=dto.description,
                status=dto.status if dto.status is not None else 1,
            )
            session.add(category)
            await session.flush()
            await session.refresh(category)

            logger.info(f"[文件分类] 创建成功: id={category.id}, name={category.name}")
            return model_to_dict(category)

    @staticmethod
    async def update(dto: FileCategoryUpdate) -> Dict[str, Any]:
        """更新文件分类（对齐 Java ``update``，ID 来自请求体）。"""
        async with db_manager.get_session(FileCategoryService.DB_NAME) as session:
            category = await FileCategoryService._get_or_none(session, dto.id)
            if category is None:
                raise NotFoundException("分类不存在")

            if dto.name is not None and dto.name != category.name:
                await FileCategoryService._check_name_exists(session, dto.name, dto.id)
                category.name = dto.name

            if dto.sort_order is not None:
                category.sort_order = dto.sort_order
            if dto.icon is not None:
                category.icon = dto.icon
            if dto.description is not None:
                category.description = dto.description
            if dto.status is not None:
                category.status = dto.status

            await session.flush()
            await session.refresh(category)

            logger.info(f"[文件分类] 更新成功: id={category.id}, name={category.name}")
            return model_to_dict(category)

    @staticmethod
    async def delete(category_id: int) -> None:
        """逻辑删除分类（对齐 Java ``delete``：存在子分类时禁止删除）。"""
        async with db_manager.get_session(FileCategoryService.DB_NAME) as session:
            category = await FileCategoryService._get_or_none(session, category_id)
            if category is None:
                raise NotFoundException("分类不存在")

            child_count = await session.execute(
                select(func.count())
                .select_from(FileCategory)
                .where(
                    and_(
                        FileCategory.parent_id == category_id,
                        FileCategory.deleted == 0,
                    )
                )
            )
            if int(child_count.scalar_one() or 0) > 0:
                raise BusinessException(ResultCode.ERROR, "该分类下存在子分类，无法删除")

            category.deleted = 1
            await session.flush()
            logger.info(f"[文件分类] 删除成功: id={category_id}")

    @staticmethod
    async def update_status(category_id: int, status: int) -> Dict[str, Any]:
        """更新分类启用状态（对齐 Java ``updateStatus``）。"""
        async with db_manager.get_session(FileCategoryService.DB_NAME) as session:
            category = await FileCategoryService._get_or_none(session, category_id)
            if category is None:
                raise NotFoundException("分类不存在")

            category.status = status
            await session.flush()
            await session.refresh(category)

            logger.info(f"[文件分类] 状态更新成功: id={category_id}, status={status}")
            return model_to_dict(category)

    @staticmethod
    async def enable(category_id: int) -> Dict[str, Any]:
        """启用分类（status=1）。"""
        return await FileCategoryService.update_status(category_id, 1)

    @staticmethod
    async def disable(category_id: int) -> Dict[str, Any]:
        """禁用分类（status=0）。"""
        return await FileCategoryService.update_status(category_id, 0)

    # ------------------------------------------------------------------
    # 读操作
    # ------------------------------------------------------------------

    @staticmethod
    async def get_by_id(category_id: int) -> Optional[Dict[str, Any]]:
        """按 ID 获取分类详情，不存在返回 None。"""
        async with db_manager.get_session(FileCategoryService.DB_NAME) as session:
            category = await FileCategoryService._get_or_none(session, category_id)
            return model_to_dict(category) if category else None

    @staticmethod
    async def list_all() -> List[Dict[str, Any]]:
        """获取所有未删除分类的平铺列表（对齐 Java ``listAll``）。"""
        async with db_manager.get_session(FileCategoryService.DB_NAME) as session:
            result = await session.execute(
                select(FileCategory)
                .where(FileCategory.deleted == 0)
                .order_by(FileCategory.parent_id.asc(), FileCategory.sort_order.asc())
            )
            return [model_to_dict(c) for c in result.scalars().all()]

    @staticmethod
    async def get_tree() -> List[Dict[str, Any]]:
        """获取启用状态的分类树（对齐 Java ``getTree``）。"""
        async with db_manager.get_session(FileCategoryService.DB_NAME) as session:
            result = await session.execute(
                select(FileCategory)
                .where(
                    and_(FileCategory.deleted == 0, FileCategory.status == 1)
                )
                .order_by(FileCategory.sort_order.asc())
            )
            records = [model_to_dict(c) for c in result.scalars().all()]
            return FileCategoryService._build_tree(records, 0)

    @staticmethod
    async def get_children(parent_id: int) -> List[Dict[str, Any]]:
        """获取指定父分类下启用状态的直接子分类（对齐 Java ``listByParentId``）。"""
        async with db_manager.get_session(FileCategoryService.DB_NAME) as session:
            result = await session.execute(
                select(FileCategory)
                .where(
                    and_(
                        FileCategory.parent_id == (parent_id or 0),
                        FileCategory.deleted == 0,
                        FileCategory.status == 1,
                    )
                )
                .order_by(FileCategory.sort_order.asc())
            )
            return [model_to_dict(c) for c in result.scalars().all()]

    # 别名：与 Java ``listByParentId`` 命名保持一致
    list_by_parent_id = get_children
