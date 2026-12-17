"""RAG重建索引路由 - 文档向量索引管理接口。

提供文档向量索引的构建和管理 API（与 Java RagReindexController 对齐）：

- POST   /batch              - 批量重建指定文档的向量索引（异步，返回 taskId）
- POST   /all                - 全量重建所有已发布文档的向量索引（异步，返回 taskId）
- GET    /progress/{task_id} - 按任务ID查询重建进度
- POST   /{doc_id}           - 为指定文档重建向量索引（同步）
- GET    /{doc_id}/status    - 查询指定文档的索引状态
- DELETE /{doc_id}           - 从索引中删除指定文档

⚠️ FastAPI 按注册顺序匹配路由：``/batch``、``/all`` 等静态路径必须
   声明在 ``/{doc_id}`` 参数化路径之前，否则会被 ``/{doc_id}`` 抢先匹配。
"""

import asyncio
from typing import List, Optional, Set

from fastapi import APIRouter, Depends, Query
from loguru import logger

from common.result import Result
from common.deps import get_current_user, UserContext
from apps.ai.schemas.reindex import ReindexBatchDTO
from apps.ai.rag.chunking_service import chunk_document
from apps.ai.rag.embedding_service import embed_texts
from apps.ai.rag.vector_index_service import (
    index_chunks,
    delete_document_chunks,
    get_index_stats,
    get_document_index_status,
)
from apps.ai.services.reindex_task_service import (
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_RUNNING,
    finish_progress,
    get_progress,
    list_published_document_ids,
    load_document_record,
    new_task_id,
    save_progress,
    start_progress,
)

router = APIRouter(tags=["RAG重建索引"])

# 持有后台任务引用，防止被垃圾回收提前取消
_background_tasks: Set[asyncio.Task] = set()


def _spawn(coro) -> None:
    """将协程放入后台执行并持有引用。"""
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


async def _reindex_one(doc_id: int, record: dict) -> int:
    """重建单个文档的向量索引，返回写入的分块数。"""
    content = record.get("content") or ""

    # 1. 删除旧索引
    deleted = await delete_document_chunks(doc_id)
    logger.info(f"RAG - 已删除文档旧索引: doc_id={doc_id}, 删除分块数={deleted}")

    # 2. 分块（携带 top-level 元数据，与 Java DocumentChunk 对齐）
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

    # 3. 生成向量嵌入
    embeddings = await embed_texts([chunk.content for chunk in chunks])
    for chunk, embedding in zip(chunks, embeddings):
        chunk.embedding = embedding

    # 4. 写入 ES 向量索引
    return await index_chunks(chunks)


async def _run_reindex(doc_ids: List[int], task_id: str) -> None:
    """后台批量重建任务：逐文档执行 分块 → 嵌入 → 索引，并更新进度。"""
    total = len(doc_ids)
    completed = 0
    failed = 0
    await start_progress(task_id, total)

    try:
        for doc_id in doc_ids:
            try:
                record = await load_document_record(doc_id)
                # 正文缺失时用「标题 + 摘要」兜底，保证只有摘要的文档也能被检索到
                indexable_text = (record or {}).get("content", "") or ""
                if record and not indexable_text.strip():
                    fallback = "\n\n".join(
                        part for part in (record.get("title"), record.get("summary")) if part
                    ).strip()
                    if fallback:
                        logger.info(
                            f"RAG - 文档无正文，改用标题+摘要索引: doc_id={doc_id}, "
                            f"length={len(fallback)}"
                        )
                        indexable_text = fallback

                if not record or not indexable_text.strip():
                    logger.warning(f"RAG - 文档不存在或内容为空，跳过: doc_id={doc_id}")
                    completed += 1
                else:
                    record["content"] = indexable_text
                    indexed = await _reindex_one(doc_id, record)
                    logger.info(
                        f"RAG - 文档重建完成: doc_id={doc_id}, 已索引={indexed}"
                    )
                    completed += 1
            except Exception as exc:
                failed += 1
                logger.error(f"RAG - 文档重建失败: doc_id={doc_id}, error={exc}")

            await save_progress(
                task_id,
                status=STATUS_RUNNING,
                totalDocuments=total,
                completedDocuments=completed,
                failedDocuments=failed,
            )

        await finish_progress(task_id, STATUS_COMPLETED, total, completed, failed)
        logger.info(
            f"RAG - 批量重建完成: task_id={task_id}, "
            f"completed={completed}/{total}, failed={failed}"
        )
    except Exception as exc:
        logger.error(f"RAG - 批量重建任务失败: task_id={task_id}, error={exc}")
        await finish_progress(task_id, STATUS_FAILED, total, completed, failed)


# ---------------------------------------------------------------------------
# POST /batch - 批量重建指定文档的向量索引
# ---------------------------------------------------------------------------


@router.post("/batch")
async def reindex_batch(
    payload: ReindexBatchDTO,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """批量重建指定文档的向量索引（异步）。

    立即返回任务 ID，后台逐篇执行「删除旧索引 → 分块 → 嵌入 → 写入 ES」；
    可通过 ``GET /progress/{taskId}`` 查询进度。

    Args:
        payload: 包含 documentIds 的请求体。
        user: 当前登录用户上下文。
    """
    doc_ids = list(dict.fromkeys(payload.document_ids))  # 去重且保持顺序
    logger.info(
        f"RAG批量重建索引请求: user={user.user_id}, count={len(doc_ids)}"
    )

    task_id = new_task_id()
    await start_progress(task_id, len(doc_ids))
    _spawn(_run_reindex(doc_ids, task_id))

    return Result.success(
        data={
            "task_id": task_id,
            "total_documents": len(doc_ids),
        },
        message="批量重建索引任务已提交",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /all - 全量重建索引
# ---------------------------------------------------------------------------


@router.post("/all")
async def reindex_all(
    user: UserContext = Depends(get_current_user),
) -> Result:
    """全量重建所有已发布文档的向量索引（异步）。

    立即返回任务 ID，后台遍历所有 status=1 的文档执行重建，
    可通过 ``GET /progress/{taskId}`` 查询进度。

    Args:
        user: 当前登录用户上下文。
    """
    logger.info(f"RAG全量重建索引请求: user={user.user_id}")

    doc_ids = await list_published_document_ids()
    stats = await get_index_stats()
    logger.info(f"RAG - 全量重建目标文档数={len(doc_ids)}, 当前索引统计={stats}")

    task_id = new_task_id()
    await start_progress(task_id, len(doc_ids))
    _spawn(_run_reindex(doc_ids, task_id))

    return Result.success(
        data={
            "task_id": task_id,
            "total_documents": len(doc_ids),
            "current_stats": stats,
        },
        message="全量重建索引已提交",
    ).model_dump()


# ---------------------------------------------------------------------------
# GET /progress/{task_id} - 查询任务进度
# ---------------------------------------------------------------------------


@router.get("/progress/{task_id}")
async def reindex_progress(
    task_id: str,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """按任务 ID 查询索引重建进度（与 Java ReindexProgressVO 对齐）。

    Args:
        task_id: 批量/全量重建返回的任务 ID。
        user: 当前登录用户上下文。
    """
    logger.info(f"RAG索引进度查询: task_id={task_id}")
    progress = await get_progress(task_id)
    return Result.success(data=progress, message="查询成功").model_dump()


# ---------------------------------------------------------------------------
# POST /{doc_id} - 重建指定文档的向量索引（同步）
# ---------------------------------------------------------------------------


@router.post("/{doc_id}")
async def reindex_document(
    doc_id: int,
    content: str = Query(..., description="要索引的文档内容"),
    chunk_size: int = Query(512, ge=128, le=4096, description="分块大小（字符数）"),
    overlap: int = Query(64, ge=0, le=512, description="分块重叠大小"),
    document_title: Optional[str] = Query(None, description="文档标题（与Java DocumentChunk对齐）"),
    publish_time: Optional[str] = Query(None, description="发布时间（如 2026-01-15T10:30:00）"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """重新构建指定文档的向量索引（同步执行）。

    处理流程：
    1. 删除该文档已有的所有索引分块
    2. 使用滑动窗口分块文档文本
    3. 生成文本向量嵌入（embeddings）
    4. 批量写入 Elasticsearch 向量索引
    """
    logger.info(
        f"RAG文档重建索引: user={user.user_id}, doc_id={doc_id}, "
        f"chunk_size={chunk_size}, overlap={overlap}, "
        f"document_title={document_title}, publish_time={publish_time}"
    )

    # 1. 删除该文档的已有索引数据
    deleted = await delete_document_chunks(doc_id)
    logger.info(f"RAG - 已删除文档旧索引: doc_id={doc_id}, 删除分块数={deleted}")

    # 2. 分块文档文本 — 传递 top-level 元数据与 Java 对齐
    extra_metadata = {}
    if document_title:
        extra_metadata["document_title"] = document_title
    if publish_time:
        extra_metadata["publish_time"] = publish_time

    chunks = chunk_document(
        doc_id, content, chunk_size, overlap, extra_metadata=extra_metadata or None
    )
    if not chunks:
        logger.warning(f"RAG - 文档内容为空: doc_id={doc_id}")
        return Result.success(
            data={"doc_id": doc_id, "chunks_indexed": 0},
            message="文档内容为空，未创建索引",
        ).model_dump()

    logger.info(f"RAG - 文档分块完成: doc_id={doc_id}, 分块数={len(chunks)}")

    # 3. 生成文本向量嵌入（批量处理）
    texts = [chunk.content for chunk in chunks]
    embeddings = await embed_texts(texts)
    logger.info(f"RAG - 嵌入生成完成: doc_id={doc_id}, 向量数={len(embeddings)}")

    for chunk, embedding in zip(chunks, embeddings):
        chunk.embedding = embedding

    # 4. 写入 Elasticsearch 向量索引
    indexed = await index_chunks(chunks)
    logger.info(f"RAG - 索引写入完成: doc_id={doc_id}, 已索引={indexed}/{len(chunks)}")

    return Result.success(
        data={
            "doc_id": doc_id,
            "chunks_created": len(chunks),
            "chunks_indexed": indexed,
        },
        message="文档重新索引成功",
    ).model_dump()


# ---------------------------------------------------------------------------
# GET /{doc_id}/status - 查询文档索引状态
# ---------------------------------------------------------------------------


@router.get("/{doc_id}/status")
async def reindex_status(
    doc_id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """查询指定文档的向量索引状态。"""
    logger.info(f"RAG索引状态查询: doc_id={doc_id}")

    status_data = await get_document_index_status(doc_id)
    logger.info(
        f"RAG索引状态: doc_id={doc_id}, "
        f"已索引分块={status_data['indexed_chunks']}, "
        f"is_indexed={status_data['is_indexed']}"
    )
    return Result.success(data=status_data, message="查询成功").model_dump()


# ---------------------------------------------------------------------------
# DELETE /{doc_id} - 从索引中删除文档
# ---------------------------------------------------------------------------


@router.delete("/{doc_id}")
async def remove_from_index(
    doc_id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """从 Elasticsearch 索引中删除指定文档的所有分块。"""
    logger.info(f"RAG从索引中删除文档: doc_id={doc_id}, user={user.user_id}")

    deleted = await delete_document_chunks(doc_id)
    logger.info(f"RAG - 文档已从索引中删除: doc_id={doc_id}, 删除分块数={deleted}")

    return Result.success(
        data={"doc_id": doc_id, "deleted_chunks": deleted},
        message="文档已从索引中删除",
    ).model_dump()
