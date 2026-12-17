"""标签服务 —— 文档标签的 CRUD 及查询操作。

匹配 Java TagService，管理 kb_tag 表。
提供标签的增删改查、热门标签查询、标签文档数统计及批量创建功能。
"""
from typing import Optional, List

from sqlalchemy import select, update, func, and_
from loguru import logger

from common.database import db_manager
from common.exceptions import BusinessException, NotFoundException
from common.result import ResultCode
from common.serializer import model_to_dict
from apps.document.models import Tag, Document
from apps.document.schemas.tag import TagCreateDTO, TagUpdateDTO, TagVO


class TagService:
    """标签服务 —— 管理文档标签的 CRUD 及使用统计。

    管理 kb_tag 表，提供标签的创建（校验编码和名称唯一性）、
    更新、软删除、按条件筛选查询、热门标签查询（按 doc_count 降序）、
    批量创建标签（从名称列表，跳过已存在的标签）、
    标签文档计数增减等功能。
    """

    DB_NAME = "document"

    @staticmethod
    async def create_tag(dto: TagCreateDTO) -> Tag:
        """创建新标签。

        处理流程：
        1. 验证标签编码（tag_code）唯一性
        2. 验证标签名称（tag_name）唯一性
        3. 创建标签记录

        Args:
            dto: 标签创建请求数据

        Returns:
            创建成功的 Tag ORM 对象

        Raises:
            BusinessException: 标签编码或名称已存在
        """
        async with db_manager.get_session(TagService.DB_NAME) as session:
            # Check uniqueness of tag_code
            existing = await session.execute(
                select(Tag).where(
                    and_(Tag.tag_code == dto.tag_code, Tag.deleted == 0)
                )
            )
            if existing.scalar_one_or_none():
                raise BusinessException(
                    ResultCode.DOCUMENT_ALREADY_EXIST,
                    f"标签编码 '{dto.tag_code}' 已存在",
                )

            # Check uniqueness of tag_name (optional but common)
            name_result = await session.execute(
                select(Tag).where(
                    and_(Tag.tag_name == dto.tag_name, Tag.deleted == 0)
                )
            )
            if name_result.scalar_one_or_none():
                raise BusinessException(
                    ResultCode.DOCUMENT_ALREADY_EXIST,
                    f"标签名称 '{dto.tag_name}' 已存在",
                )

            tag = Tag(
                tag_name=dto.tag_name,
                tag_code=dto.tag_code,
                category_id=dto.category_id,
                color=dto.color,
                icon=dto.icon,
                status=dto.status,
            )
            session.add(tag)
            await session.flush()
            await session.refresh(tag)

            logger.info(f"Created tag: id={tag.id}, name={tag.tag_name}")
            return tag

    @staticmethod
    async def update_tag(tag_id: int, dto: TagUpdateDTO) -> Tag:
        """更新标签信息。

        处理流程：
        1. 查找并验证标签存在
        2. 如果变更 tag_code，验证编码唯一性（排除自身）
        3. 如果变更 tag_name，验证名称唯一性（排除自身）
        4. 应用非 None 字段的更新

        Args:
            tag_id: 标签ID
            dto: 标签更新请求数据

        Returns:
            更新后的 Tag ORM 对象

        Raises:
            NotFoundException: 标签不存在
            BusinessException: 标签编码或名称已存在
        """
        async with db_manager.get_session(TagService.DB_NAME) as session:
            result = await session.execute(
                select(Tag).where(and_(Tag.id == tag_id, Tag.deleted == 0))
            )
            tag = result.scalar_one_or_none()
            if not tag:
                raise NotFoundException("标签不存在")

            # Validate code uniqueness if changed
            if dto.tag_code is not None and dto.tag_code != tag.tag_code:
                code_result = await session.execute(
                    select(Tag).where(
                        and_(Tag.tag_code == dto.tag_code, Tag.id != tag_id, Tag.deleted == 0)
                    )
                )
                if code_result.scalar_one_or_none():
                    raise BusinessException(
                        ResultCode.DOCUMENT_ALREADY_EXIST,
                        f"标签编码 '{dto.tag_code}' 已存在",
                    )

            # Validate name uniqueness if changed
            if dto.tag_name is not None and dto.tag_name != tag.tag_name:
                name_result = await session.execute(
                    select(Tag).where(
                        and_(Tag.tag_name == dto.tag_name, Tag.id != tag_id, Tag.deleted == 0)
                    )
                )
                if name_result.scalar_one_or_none():
                    raise BusinessException(
                        ResultCode.DOCUMENT_ALREADY_EXIST,
                        f"标签名称 '{dto.tag_name}' 已存在",
                    )

            update_data = dto.model_dump(exclude_unset=True)
            for field, value in update_data.items():
                if value is not None:
                    setattr(tag, field, value)

            await session.flush()
            await session.refresh(tag)
            logger.info(f"Updated tag: id={tag_id}")
            return tag

    @staticmethod
    async def delete_tag(tag_id: int) -> None:
        """软删除标签。

        处理流程：
        1. 查找并验证标签存在
        2. 软删除标签记录

        Args:
            tag_id: 标签ID

        Raises:
            NotFoundException: 标签不存在
        """
        async with db_manager.get_session(TagService.DB_NAME) as session:
            result = await session.execute(
                select(Tag).where(and_(Tag.id == tag_id, Tag.deleted == 0))
            )
            tag = result.scalar_one_or_none()
            if not tag:
                raise NotFoundException("标签不存在")

            tag.deleted = 1
            await session.flush()
            logger.info(f"Deleted tag: id={tag_id}")

    @staticmethod
    async def get_tags(query) -> list[TagVO]:
        """按条件筛选标签列表。

        处理流程：
        1. 构建可选的过滤条件（按名称模糊搜索、按分类筛选、按状态筛选）
        2. 按 doc_count 降序、id 升序排列

        Args:
            query: 标签查询参数（包含 tag_name、category_id、status 等属性）

        Returns:
            符合条件的 TagVO 列表
        """
        async with db_manager.get_session(TagService.DB_NAME) as session:
            conditions = [Tag.deleted == 0]

            if hasattr(query, "tag_name") and query.tag_name:
                conditions.append(Tag.tag_name.like(f"%{query.tag_name}%"))
            if hasattr(query, "category_id") and query.category_id:
                conditions.append(Tag.category_id == query.category_id)
            if hasattr(query, "status") and query.status is not None:
                conditions.append(Tag.status == query.status)

            stmt = (
                select(Tag)
                .where(and_(*conditions))
                .order_by(Tag.doc_count.desc(), Tag.id)
            )
            result = await session.execute(stmt)
            tags = result.scalars().all()

            return [model_to_dict(tag) for tag in tags]

    @staticmethod
    async def get_hot_tags(limit: int = 20) -> list[TagVO]:
        """获取最热门的标签（按文档使用数量降序排列）。

        处理流程：
        1. 查询状态为启用（status=1）且未删除的标签
        2. 按 doc_count 降序排列
        3. 限制返回数量

        Args:
            limit: 返回的最大标签数，默认为 20

        Returns:
            热门 TagVO 列表
        """
        async with db_manager.get_session(TagService.DB_NAME) as session:
            result = await session.execute(
                select(Tag)
                .where(and_(Tag.deleted == 0, Tag.status == 1))
                .order_by(Tag.doc_count.desc())
                .limit(limit)
            )
            tags = result.scalars().all()
            return [model_to_dict(tag) for tag in tags]

    @staticmethod
    async def batch_create_tags(names: list[str]) -> list[TagVO]:
        """批量创建标签。

        处理流程：
        1. 对传入的名称列表进行清洗（去重、去空白）
        2. 逐个检查标签是否已存在
        3. 已存在的标签直接返回现有记录
        4. 不存在的标签创建新记录（自动生成 tag_code）

        Args:
            names: 标签名称列表

        Returns:
            包含所有标签（已有+新建）的 TagVO 列表
        """
        if not names:
            return []

        names = [n.strip() for n in names if n.strip()]
        if not names:
            return []

        tags_result = []

        async with db_manager.get_session(TagService.DB_NAME) as session:
            for name in names:
                # Check if exists
                result = await session.execute(
                    select(Tag).where(
                        and_(Tag.tag_name == name, Tag.deleted == 0)
                    )
                )
                existing = result.scalar_one_or_none()
                if existing:
                    tags_result.append(model_to_dict(existing))
                else:
                    tag_code = TagService._generate_code(name)
                    tag = Tag(
                        tag_name=name,
                        tag_code=tag_code,
                        status=1,
                    )
                    session.add(tag)
                    await session.flush()
                    await session.refresh(tag)
                    tags_result.append(model_to_dict(tag))

            await session.flush()
            logger.info(f"Batch created {len(tags_result)} tags from {len(names)} names")

        return tags_result

    @staticmethod
    async def get_tag_by_id(tag_id: int) -> Optional[TagVO]:
        """根据主键ID获取单个标签信息。

        Args:
            tag_id: 标签ID

        Returns:
            TagVO 对象，若标签不存在则返回 None
        """
        async with db_manager.get_session(TagService.DB_NAME) as session:
            result = await session.execute(
                select(Tag).where(and_(Tag.id == tag_id, Tag.deleted == 0))
            )
            tag = result.scalar_one_or_none()
            if tag is None:
                return None
            return model_to_dict(tag)

    @staticmethod
    async def increment_doc_count(tag_id: int, delta: int = 1) -> None:
        """递增或递减标签的文档使用计数。

        当文档添加/移除标签时调用，保持标签的 doc_count 字段
        与实际的文档使用数量同步。

        Args:
            tag_id: 标签ID
            delta: 增量值，正数为增加，负数为减少
        """
        if not tag_id:
            return
        async with db_manager.get_session(TagService.DB_NAME) as session:
            await session.execute(
                update(Tag)
                .where(and_(Tag.id == tag_id, Tag.deleted == 0))
                .values(doc_count=Tag.doc_count + delta)
            )
            await session.flush()

    @staticmethod
    def _generate_code(name: str) -> str:
        """根据标签名称自动生成标签编码。

        将标签名称转换为由字母、数字和连字符组成的编码字符串：
        1. 转换为小写
        2. 将特殊字符替换为连字符
        3. 合并连续的连字符
        4. 去除首尾的连字符

        在生产环境中可集成 pypinyin 等拼音转换库。

        Args:
            name: 标签名称

        Returns:
            自动生成的标签编码字符串
        """
        import re
        # Simple slug: lowercase, replace spaces/special chars with hyphens
        code = name.lower().strip()
        code = re.sub(r"[^\w\u4e00-\u9fff]", "-", code)
        code = re.sub(r"-+", "-", code)
        code = code.strip("-")
        if not code:
            import uuid
            code = f"tag-{uuid.uuid4().hex[:8]}"
        return code
