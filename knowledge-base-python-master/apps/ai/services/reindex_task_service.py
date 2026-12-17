"""索引重建任务与进度跟踪工具。

为 RAG / KAG 重建索引提供统一的基础能力：

1. 任务进度跟踪（对齐 Java ReindexServiceImpl / ReindexConsumer）：
   - 任务 ID 为 UUID；进度写入 Redis，Key 前缀 ``rag:reindex:progress:``，TTL 1 小时
   - Redis 不可用时回退到进程内字典（单进程部署同样可用）
   - 字段与 Java ReindexProgressVO 一致（camelCase）：
     taskId / status / totalDocuments / completedDocuments /
     failedDocuments / startTime / endTime

2. 文档内容加载：直接读 kb_document + MongoDB 正文，不经过
   DocumentService.get_document，避免批量后台任务产生
   「浏览量 +1 / 写入访问记录」等副作用。
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from loguru import logger
from sqlalchemy import select, and_

from common.database import db_manager
from common.redis import RedisManager

# 与 Java ReindexServiceImpl.PROGRESS_KEY_PREFIX 保持一致
PROGRESS_KEY_PREFIX = "rag:reindex:progress:"
# 进度记录保留时长（秒），与 Java 的 1 小时对齐
PROGRESS_TTL_SECONDS = 3600

# 任务状态常量（与 Java ReindexProgressVO.status 对齐）
STATUS_RUNNING = "RUNNING"
STATUS_COMPLETED = "COMPLETED"
STATUS_FAILED = "FAILED"
STATUS_NOT_FOUND = "NOT_FOUND"

# Redis 不可用时的进程内兜底存储
_memory_progress: Dict[str, Dict[str, Any]] = {}


def _now_iso() -> str:
    """当前时间（ISO 8601，带时区）。"""
    return datetime.now(timezone.utc).isoformat()


def new_task_id() -> str:
    """生成新的任务 ID（32 位十六进制 UUID）。"""
    return uuid.uuid4().hex


async def save_progress(task_id: str, **fields: Any) -> Dict[str, Any]:
    """写入/合并任务进度，返回合并后的完整进度记录。"""
    progress = _memory_progress.get(task_id) or {"taskId": task_id}
    progress.update(fields)
    progress["taskId"] = task_id
    _memory_progress[task_id] = progress

    try:
        client = await RedisManager.get_client()
        await client.set(
            PROGRESS_KEY_PREFIX + task_id,
            json.dumps(progress, ensure_ascii=False),
            ex=PROGRESS_TTL_SECONDS,
        )
    except Exception as exc:  # pragma: no cover - Redis 故障时降级
        logger.warning(
            f"[索引任务] 进度写入 Redis 失败（已使用内存兜底）: "
            f"task_id={task_id}, error={exc}"
        )
    return progress


async def get_progress(task_id: str) -> Dict[str, Any]:
    """读取任务进度；任务不存在时返回 status=NOT_FOUND。"""
    try:
        client = await RedisManager.get_client()
        raw = await client.get(PROGRESS_KEY_PREFIX + task_id)
        if raw:
            return json.loads(raw)
    except Exception as exc:  # pragma: no cover - Redis 故障时降级
        logger.warning(
            f"[索引任务] 进度读取 Redis 失败（回退内存）: "
            f"task_id={task_id}, error={exc}"
        )

    if task_id in _memory_progress:
        return _memory_progress[task_id]
    return {"taskId": task_id, "status": STATUS_NOT_FOUND}


async def start_progress(task_id: str, total: int) -> Dict[str, Any]:
    """初始化一个 RUNNING 状态的进度记录。"""
    return await save_progress(
        task_id,
        status=STATUS_RUNNING,
        totalDocuments=total,
        completedDocuments=0,
        failedDocuments=0,
        startTime=_now_iso(),
    )


async def finish_progress(
    task_id: str,
    status: str,
    total: int,
    completed: int,
    failed: int,
) -> Dict[str, Any]:
    """写入终态进度记录（COMPLETED / FAILED）。"""
    return await save_progress(
        task_id,
        status=status,
        totalDocuments=total,
        completedDocuments=completed,
        failedDocuments=failed,
        endTime=_now_iso(),
    )


async def load_document_record(doc_id: int) -> Optional[Dict[str, Any]]:
    """加载文档记录（含正文），无副作用。

    正文优先取 MongoDB（content_id），为空时回退 MySQL content 列。
    文档不存在或已删除时返回 None。
    """
    from apps.document.models import Document
    from apps.document.services.document_content_service import DocumentContentService

    async with db_manager.get_session("document") as session:
        result = await session.execute(
            select(Document).where(
                and_(Document.id == doc_id, Document.deleted == 0)
            )
        )
        document = result.scalar_one_or_none()
        if document is None:
            return None

        content: Optional[str] = None
        if document.content_id:
            try:
                content = await DocumentContentService.get_content(document.content_id)
            except Exception as exc:
                logger.warning(
                    f"[索引任务] 读取MongoDB正文失败: doc_id={doc_id}, error={exc}"
                )
        if not content:
            # 回退：部分文档正文直接存在 MySQL content 列
            content = document.content

        return {
            "id": document.id,
            "title": document.title or f"文档{document.id}",
            "content": content or "",
            # 正文缺失时（部分文档只填了摘要）用作索引内容的兜底
            "summary": document.summary or "",
            "publish_time": (
                document.publish_time.isoformat() if document.publish_time else None
            ),
            "status": document.status,
        }


async def list_published_document_ids() -> List[int]:
    """列出所有已发布（status=1）且未删除的文档 ID。"""
    from apps.document.models import Document

    async with db_manager.get_session("document") as session:
        result = await session.execute(
            select(Document.id)
            .where(and_(Document.deleted == 0, Document.status == 1))
            .order_by(Document.id.asc())
        )
        return [row[0] for row in result.all()]


async def reindex_published_document(doc_id: int) -> int:
    """为单个已发布文档重建搜索索引 + 向量索引，返回写入的分块数。

    供文档发布/审批通过后自动触发；正文缺失时用「标题 + 摘要」兜底，
    与批量重建逻辑保持一致。异常向上抛出，由调用方决定是否吞掉。
    """
    from apps.ai.rag.chunking_service import chunk_document
    from apps.ai.rag.embedding_service import embed_texts
    from apps.ai.rag.vector_index_service import (
        delete_document_chunks,
        index_chunks,
    )

    # 1. 搜索引擎索引（BM25 全文检索）
    try:
        from apps.search.services.search_service import SearchService

        await SearchService.index_document(doc_id)
    except Exception as exc:
        logger.warning(f"搜索索引构建失败: doc_id={doc_id}, error={exc}")

    # 2. RAG 向量索引：删除旧分块 → 分块 → 嵌入 → 写入
    record = await load_document_record(doc_id)
    if not record:
        logger.warning(f"文档记录不存在，跳过向量索引: doc_id={doc_id}")
        return 0
    content = record.get("content", "") or ""
    if not content:
        title = (record or {}).get("title", "")
        summary = (record or {}).get("summary", "")
        content = f"{title}\n{summary}".strip()
    if not content:
        logger.warning(f"文档无内容可索引，跳过: doc_id={doc_id}")
        return 0

    await delete_document_chunks(doc_id)

    extra_metadata = {}
    if record.get("title"):
        extra_metadata["document_title"] = record["title"]
    if record.get("publish_time"):
        extra_metadata["publish_time"] = record["publish_time"]

    chunks = chunk_document(
        doc_id, content, 512, 64, extra_metadata=extra_metadata or None
    )
    if not chunks:
        return 0

    embeddings = await embed_texts([chunk.content for chunk in chunks])
    for chunk, embedding in zip(chunks, embeddings):
        chunk.embedding = embedding

    indexed = await index_chunks(chunks)
    logger.info(f"发布后自动索引完成: doc_id={doc_id}, 分块数={indexed}")
    return indexed
