"""文档版本服务 —— 文档的版本历史、恢复与对比。

匹配 Java DocumentVersionService，管理 kb_document_version 表。
提供版本快照创建、版本列表查询、历史版本恢复、
版本间内容对比（diff）及关联版本删除等功能。
"""
from datetime import datetime
from typing import Optional, List

from sqlalchemy import select, func, and_, desc, asc
from loguru import logger

from common.database import db_manager
from common.exceptions import BusinessException, NotFoundException
from common.result import ResultCode
from common.serializer import model_to_dict
from apps.document.models import DocumentVersion, Document
from apps.document.schemas.version import (
    DocumentVersionVO,
    DocumentVersionRestoreDTO,
    VersionCompareVO,
)
from apps.document.services.document_content_service import DocumentContentService


class DocumentVersionService:
    """文档版本服务 —— 管理文档版本历史记录的创建、查询、恢复与对比。

    管理 kb_document_version 表，提供版本快照创建、版本列表查询、
    历史版本恢复（支持恢复前自动保存当前版本）、版本间内容对比（diff）、
    关联版本级联软删除等功能。
    版本内容通过 DocumentContentService 在 MongoDB 中进行存储和复制。
    """

    DB_NAME = "document"

    @staticmethod
    async def create_version(
        doc_id: int,
        change_summary: str = None,
        change_type: str = "UPDATE",
        author_id: int = None,
        author_name: str = None,
    ) -> DocumentVersion:
        """创建文档的版本快照。

        处理流程：
        1. 查找并验证文档存在
        2. 计算下一个版本号（基于该文档的历史最大版本号 + 1）
        3. 如果文档有正文内容，复制 MongoDB 内容记录作为历史快照
        4. 创建版本记录（标题、content_id、内容长度、变更摘要等）

        Args:
            doc_id: 文档ID
            change_summary: 变更摘要（可选）
            change_type: 变更类型（CREATE/UPDATE/MINOR/MAJOR），默认为 UPDATE
            author_id: 版本创建者ID（可选）
            author_name: 版本创建者用户名（可选）

        Returns:
            创建成功的 DocumentVersion ORM 对象

        Raises:
            NotFoundException: 文档不存在
        """
        async with db_manager.get_session(DocumentVersionService.DB_NAME) as session:
            # Get current document
            doc_result = await session.execute(
                select(Document).where(
                    and_(Document.id == doc_id, Document.deleted == 0)
                )
            )
            document = doc_result.scalar_one_or_none()
            if not document:
                raise NotFoundException("文档不存在")

            # Determine next version number
            max_ver_result = await session.execute(
                select(func.max(DocumentVersion.version_number)).where(
                    DocumentVersion.document_id == doc_id
                )
            )
            max_ver = max_ver_result.scalar() or 0
            next_ver = max_ver + 1

            # Copy content for historical reference (if content_id exists)
            historical_content_id = None
            if document.content_id:
                historical_content_id = await DocumentContentService.copy_content(
                    document.content_id
                )

            version = DocumentVersion(
                document_id=doc_id,
                version_number=next_ver,
                title=document.title,
                content_id=historical_content_id,
                content_length=document.content_length,
                change_summary=change_summary,
                change_type=change_type,
                author_id=author_id,
                author_name=author_name,
            )
            session.add(version)
            await session.flush()
            await session.refresh(version)

            logger.info(
                f"Created version {next_ver} for doc={doc_id}, type={change_type}"
            )
            return version

    @staticmethod
    async def list_versions(doc_id: int) -> list[DocumentVersionVO]:
        """列出指定文档的所有版本记录。

        处理流程：
        1. 按文档ID查询所有未被软删除的版本记录
        2. 按版本号降序排列（最新版本在前）
        3. 为每条版本记录加载对应的 MongoDB 历史内容

        Args:
            doc_id: 文档ID

        Returns:
            按版本号降序排列的 DocumentVersionVO 列表
        """
        async with db_manager.get_session(DocumentVersionService.DB_NAME) as session:
            result = await session.execute(
                select(DocumentVersion)
                .where(
                    DocumentVersion.document_id == doc_id
                )
                .order_by(desc(DocumentVersion.version_number))
            )
            versions = result.scalars().all()

            vos = []
            for ver in versions:
                d = model_to_dict(ver)
                # Load content if content_id exists
                if ver.content_id:
                    d["content"] = await DocumentContentService.get_content(ver.content_id)
                vos.append(d)

            return vos

    @staticmethod
    async def restore_version(dto: DocumentVersionRestoreDTO) -> Document:
        """将文档恢复到指定的历史版本。

        处理流程：
        1. 查找并验证目标版本记录存在
        2. 查找并验证文档存在
        3. 如果 create_new_version=True，先将当前状态保存为新版本
        4. 将文档的标题、content_id、content_length 恢复为目标版本的值

        Args:
            dto: 版本恢复请求数据，包含版本ID、文档ID和是否备份当前版本的标志

        Returns:
            恢复后的 Document ORM 对象

        Raises:
            NotFoundException: 版本记录不存在或文档不存在
        """
        async with db_manager.get_session(DocumentVersionService.DB_NAME) as session:
            # Get the target version
            ver_result = await session.execute(
                select(DocumentVersion).where(
                    DocumentVersion.id == dto.version_id
                )
            )
            version = ver_result.scalar_one_or_none()
            if not version:
                raise NotFoundException("版本记录不存在")

            # Get current document
            doc_result = await session.execute(
                select(Document).where(
                    and_(Document.id == dto.document_id, Document.deleted == 0)
                )
            )
            document = doc_result.scalar_one_or_none()
            if not document:
                raise NotFoundException("文档不存在")

            # Optionally create a new version of current state
            if dto.create_new_version:
                # Save current content snapshot
                historical_content_id = None
                if document.content_id:
                    historical_content_id = await DocumentContentService.copy_content(
                        document.content_id
                    )

                # Determine next version number
                max_ver_result = await session.execute(
                    select(func.max(DocumentVersion.version_number)).where(
                        DocumentVersion.document_id == dto.document_id
                    )
                )
                max_ver = max_ver_result.scalar() or 0

                current_snapshot = DocumentVersion(
                    document_id=dto.document_id,
                    version_number=max_ver + 1,
                    title=document.title,
                    content_id=historical_content_id,
                    content_length=document.content_length,
                    change_summary=f"Restore to version {version.version_number}前自动保存",
                    change_type="AUTO_SAVE_BEFORE_RESTORE",
                    author_id=document.update_by,
                    author_name=document.author_name,
                )
                session.add(current_snapshot)

            # Restore document fields from version
            document.title = version.title
            document.content_id = version.content_id
            document.content_length = version.content_length

            await session.flush()
            await session.refresh(document)

            logger.info(
                f"Restored doc={dto.document_id} to version {version.version_number}"
            )
            return document

    @staticmethod
    async def compare_versions(v1: DocumentVersion, v2: DocumentVersion) -> VersionCompareVO:
        """对比两个文档版本。

        处理流程：
        1. 分别从 MongoDB 加载两个版本的历史内容
        2. 构建包含两个版本标题、内容、长度和时间等元数据的对比 VO

        Args:
            v1: 版本1（from）的 DocumentVersion ORM 对象
            v2: 版本2（to）的 DocumentVersion ORM 对象

        Returns:
            包含两个版本完整对比信息的 VersionCompareVO 对象
        """
        from_content = None
        to_content = None

        if v1.content_id:
            from_content = await DocumentContentService.get_content(v1.content_id)

        if v2.content_id:
            to_content = await DocumentContentService.get_content(v2.content_id)

        return VersionCompareVO(
            document_id=v1.document_id,
            from_version_number=v1.version_number,
            to_version_number=v2.version_number,
            from_title=v1.title,
            to_title=v2.title,
            from_content=from_content,
            to_content=to_content,
            from_content_length=v1.content_length,
            to_content_length=v2.content_length,
            from_created_at=v1.created_at,
            to_created_at=v2.created_at,
        )

    @staticmethod
    async def compare_versions_by_id(
        version_id_1: int, version_id_2: int
    ) -> VersionCompareVO:
        """根据两个版本记录ID进行版本对比。

        处理流程：
        1. 批量查询两个版本记录
        2. 验证两条记录都存在
        3. 委托 compare_versions 方法执行实际对比

        Args:
            version_id_1: 第一个版本记录ID
            version_id_2: 第二个版本记录ID

        Returns:
            两个版本的对比结果 VO

        Raises:
            NotFoundException: 一条或多条版本记录不存在
        """
        async with db_manager.get_session(DocumentVersionService.DB_NAME) as session:
            result = await session.execute(
                select(DocumentVersion).where(
                    DocumentVersion.id.in_([version_id_1, version_id_2])
                )
            )
            versions = result.scalars().all()

            if len(versions) != 2:
                raise NotFoundException("一个或多个版本记录不存在")

            v1 = next((v for v in versions if v.id == version_id_1), None)
            v2 = next((v for v in versions if v.id == version_id_2), None)

            if not v1 or not v2:
                raise NotFoundException("版本记录不存在")

            return await DocumentVersionService.compare_versions(v1, v2)

    @staticmethod
    async def delete_versions_by_document(doc_id: int) -> None:
        """删除指定文档的所有版本记录。

        在文档被删除时调用，删除文档的所有版本记录。
        DocumentVersion 不包含 deleted 列，故直接硬删除。

        Args:
            doc_id: 文档ID
        """
        async with db_manager.get_session(DocumentVersionService.DB_NAME) as session:
            # DocumentVersion inherits from BaseModel only (id + created_at)
            # and does NOT have a `deleted` column, so hard-delete instead.
            from sqlalchemy import delete as sa_delete
            await session.execute(
                sa_delete(DocumentVersion).where(DocumentVersion.document_id == doc_id)
            )
            await session.flush()
            logger.info(f"Deleted all versions for doc={doc_id}")
