"""文档内容服务 —— 文档正文的 MongoDB 存储与读写。

匹配 Java DocumentContentService（MongoDB Repository 模式）。
管理 document_content 和 auto_save_history 两个 MongoDB 集合，
提供内容的创建、读取、更新、自动保存、历史版本复制等功能。
所有数据库操作通过 Motor 异步驱动完成。
"""
from datetime import datetime
from typing import Optional

from bson import ObjectId
from loguru import logger

from common.mongo import MongoManager
from common.exceptions import BusinessException, NotFoundException
from common.result import ResultCode


class DocumentContentService:
    """文档内容服务 —— 管理 MongoDB 中文档正文内容的存储与读写。

    管理 MongoDB 的 document_content 集合，提供内容的创建/更新
    （首次创建新记录，后续更新同一记录）、按 content_id 读取文本内容、
    读取包含元数据的完整内容文档、软删除、内容复制（用于版本快照）、
    批量软删除（用于文档批量删除的级联操作）等功能。
    所有操作通过 Motor 异步 MongoDB 驱动完成。
    """

    COLLECTION = "document_content"

    @staticmethod
    async def save_content(doc_id: int, content: str) -> str:
        """保存或更新文档的 Markdown/HTML 正文内容到 MongoDB。

        处理流程：
        1. 如果 content 为 None，设为空字符串
        2. 检查该 document_id 的活跃内容记录是否已存在
        3. 如果已存在，更新内容、长度和版本号（version + 1）
        4. 如果不存在，创建新的内容文档（version=1）

        Args:
            doc_id: 文档ID
            content: Markdown 格式的文档正文

        Returns:
            MongoDB 文档 _id 的字符串形式（content_id）
        """
        if content is None:
            content = ""
        content_length = len(content)

        collection = MongoManager.get_document_content()

        # Check if content already exists for this document
        existing = await collection.find_one(
            {"document_id": doc_id, "deleted": False}
        )

        if existing:
            # Update existing content record
            new_version = existing.get("version", 1) + 1
            await collection.update_one(
                {"_id": existing["_id"]},
                {
                    "$set": {
                        "content": content,
                        "content_length": content_length,
                        "version": new_version,
                    }
                },
            )
            return str(existing["_id"])
        else:
            # Create new content record
            doc = {
                "document_id": doc_id,
                "content": content,
                "content_length": content_length,
                "version": 1,
                "deleted": False,
            }
            result = await collection.insert_one(doc)
            return str(result.inserted_id)

    @staticmethod
    async def get_content(content_id: str) -> Optional[str]:
        """根据 content_id 从 MongoDB 读取文档正文内容。

        处理流程：
        1. 如果 content_id 为空，直接返回 None
        2. 通过 ObjectId 精确查找记录
        3. 返回 content 字段的文本值

        Args:
            content_id: MongoDB 文档的 _id 字符串

        Returns:
            文档正文的 Markdown 文本，如果 content_id 无效或记录不存在则返回 None
        """
        if not content_id:
            return None

        collection = MongoManager.get_document_content()

        try:
            document = await collection.find_one(
                {"_id": ObjectId(content_id), "deleted": False}
            )
        except Exception:
            logger.warning(f"Invalid content_id format: {content_id}")
            return None

        if document is None:
            return None

        return document.get("content")

    @staticmethod
    async def get_content_with_detail(content_id: str) -> Optional[dict]:
        """根据 content_id 获取包含元数据的完整内容文档。

        与 get_content 不同，此方法返回整个 MongoDB 文档（含版本号、
        content_length、content_summary 等元数据）。

        Args:
            content_id: MongoDB 文档的 _id 字符串

        Returns:
            完整的 MongoDB 文档字典，如果 content_id 无效或记录不存在则返回 None
        """
        if not content_id:
            return None

        collection = MongoManager.get_document_content()

        try:
            document = await collection.find_one(
                {"_id": ObjectId(content_id), "deleted": False}
            )
        except Exception:
            logger.warning(f"Invalid content_id format: {content_id}")
            return None

        return document

    @staticmethod
    async def delete_content(content_id: str) -> None:
        """软删除 MongoDB 中的文档正文内容记录。

        将记录的 deleted 字段设置为 1，不实际删除数据。

        Args:
            content_id: MongoDB 文档的 _id 字符串
        """
        if not content_id:
            return

        collection = MongoManager.get_document_content()

        try:
            await collection.update_one(
                {"_id": ObjectId(content_id)},
                {"$set": {"deleted": True}},
            )
            logger.info(f"Soft-deleted MongoDB document_content _id={content_id}")
        except Exception as e:
            logger.warning(f"Failed to soft-delete content_id={content_id}: {e}")

    @staticmethod
    async def copy_content(content_id: str) -> Optional[str]:
        """复制现有内容记录，返回新的 content_id。

        处理流程：
        1. 查找原始内容文档
        2. 创建一个新的内容文档（深拷贝 content、content_length 等字段）
        3. 返回新文档的 _id 字符串

        用于版本历史记录场景——为版本快照保存当时的文档内容副本。

        Args:
            content_id: 要复制的 MongoDB 文档 _id 字符串

        Returns:
            新创建的 MongoDB 文档 _id 字符串，若原始记录不存在则返回 None
        """
        if not content_id:
            return None

        collection = MongoManager.get_document_content()

        try:
            existing = await collection.find_one({"_id": ObjectId(content_id)})
        except Exception:
            logger.warning(f"Invalid content_id format during copy: {content_id}")
            return None

        if not existing:
            return None

        new_doc = {
            "document_id": existing.get("document_id"),
            "content": existing.get("content", ""),
            "content_length": existing.get("content_length", 0),
            "content_summary": existing.get("content_summary"),
            "version": existing.get("version", 1),
            "deleted": False,
        }
        result = await collection.insert_one(new_doc)
        return str(result.inserted_id)

    @staticmethod
    async def batch_delete_contents(document_ids: list[int]) -> None:
        """批量软删除指定文档ID对应的所有 MongoDB 内容记录。

        在文档批量删除时调用，级联清理关联的内容数据。

        Args:
            document_ids: 文档ID列表
        """
        if not document_ids:
            return

        collection = MongoManager.get_document_content()
        await collection.update_many(
            {"document_id": {"$in": document_ids}},
            {"$set": {"deleted": 1}},
        )
        logger.info(f"Soft-deleted MongoDB contents for {len(document_ids)} documents")
