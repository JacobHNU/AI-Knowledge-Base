"""KAG重建索引路由 - 知识图谱构建与管理接口。

提供知识图谱重建和管理的 API（与 Java KAGReindexController 对齐）：

- POST   /batch      - 批量构建指定文档的知识图谱
- POST   /all        - 全量重建所有已发布文档的知识图谱
- POST   /{doc_id}   - 为指定文档构建知识图谱（完整流水线）
- DELETE /{doc_id}   - 删除指定文档的知识图谱节点与关系

⚠️ FastAPI 按注册顺序匹配路由：``/batch``、``/all`` 必须声明在
   ``/{doc_id}`` 之前，否则会被参数化路由抢先匹配导致 422。

说明：Java 侧通过 RabbitMQ 异步执行图谱构建/删除并返回 taskId；
本实现为单进程部署，采用同步执行并直接返回构建统计，
与既有 ``POST /all`` 的行为保持一致。
"""

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, Query
from loguru import logger

from common.result import Result
from common.deps import get_current_user, UserContext
from apps.ai.schemas.reindex import ReindexBatchDTO
from apps.ai.kag.extraction_service import (
    build_knowledge_graph_for_document,
    delete_document_graph,
    get_graph_stats,
)
from apps.ai.services.reindex_task_service import load_document_record

router = APIRouter(tags=["KAG重建"])


async def _build_one(doc_id: int, title: str, content: str) -> Dict[str, Any]:
    """构建单个文档的知识图谱，返回构建统计。"""
    return await build_knowledge_graph_for_document(
        doc_id=doc_id,
        title=title or f"文档{doc_id}",
        content=content,
        clear_before_build=True,
    )


# ---------------------------------------------------------------------------
# POST /batch - 批量构建指定文档的知识图谱
# ---------------------------------------------------------------------------


@router.post("/batch")
async def kag_reindex_batch(
    payload: ReindexBatchDTO,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """批量构建指定文档的知识图谱。

    逐篇加载文档正文（MySQL + MongoDB）并执行完整图谱构建流水线，
    返回每篇文档的构建结果与汇总统计。

    Args:
        payload: 包含 documentIds 的请求体。
        user: 当前登录用户上下文。
    """
    doc_ids = list(dict.fromkeys(payload.document_ids))
    logger.info(
        f"[KAG重建] 批量图谱构建请求: user={user.user_id}, count={len(doc_ids)}"
    )

    results: List[Dict[str, Any]] = []
    success_count = 0
    failed_count = 0
    skipped_count = 0

    for doc_id in doc_ids:
        try:
            record = await load_document_record(doc_id)
            content = (record or {}).get("content") or ""
            if not record or not content.strip():
                skipped_count += 1
                results.append(
                    {"doc_id": doc_id, "success": False, "error": "文档不存在或内容为空"}
                )
                logger.warning(f"[KAG重建] 跳过文档（无内容）: doc_id={doc_id}")
                continue

            stats = await _build_one(
                doc_id, record.get("title") or f"文档{doc_id}", content
            )
            if stats.get("success"):
                success_count += 1
            else:
                failed_count += 1
            results.append(
                {
                    "doc_id": doc_id,
                    "success": bool(stats.get("success")),
                    "chunks": stats.get("chunks", 0),
                    "entity_nodes": stats.get("entity_nodes", 0),
                    "relationships": stats.get("relationships", 0),
                    "mentions": stats.get("mentions", 0),
                    "error": stats.get("error"),
                }
            )
        except Exception as exc:
            failed_count += 1
            logger.error(f"[KAG重建] 批量构建失败: doc_id={doc_id}, error={exc}")
            results.append({"doc_id": doc_id, "success": False, "error": str(exc)})

    summary = {
        "total": len(doc_ids),
        "success_count": success_count,
        "failed_count": failed_count,
        "skipped_count": skipped_count,
        "results": results,
    }
    logger.info(
        f"[KAG重建] 批量图谱构建完成: 成功={success_count}, "
        f"失败={failed_count}, 跳过={skipped_count}/{len(doc_ids)}"
    )
    return Result.success(
        data=summary,
        message=f"批量图谱构建完成: 成功 {success_count}/{len(doc_ids)}",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /all - 全量重建知识图谱
# ---------------------------------------------------------------------------


@router.post("/all")
async def kag_reindex_all(
    user: UserContext = Depends(get_current_user),
) -> Result:
    """全量重建知识图谱 —— 遍历所有已发布文档并逐篇构建图谱。"""
    logger.info(f"[KAG重建] 全量重建请求: user={user.user_id}")

    before_stats = await get_graph_stats()
    logger.info(
        f"[KAG重建] 构建前统计: 节点={before_stats['node_count']}, "
        f"关系={before_stats['relationship_count']}"
    )

    from apps.ai.kag.extraction_service import rebuild_all_graphs
    from apps.document.services.document_service import DocumentService

    summary = await rebuild_all_graphs(document_service=DocumentService)

    after_stats = await get_graph_stats()
    logger.info(
        f"[KAG重建] 构建后统计: 节点={after_stats['node_count']}, "
        f"关系={after_stats['relationship_count']}"
    )

    return Result.success(
        data={
            "message": "全量知识图谱重建完成",
            "summary": summary,
            "before_stats": before_stats,
            "after_stats": after_stats,
        },
        message=f"全量知识图谱重建完成: 成功 {summary['success_count']}/{summary['total_docs']}",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST /{doc_id} - 为指定文档构建知识图谱
# ---------------------------------------------------------------------------


@router.post("/{doc_id}")
async def kag_reindex_document(
    doc_id: int,
    content: str = Query(default="", description="文档内容（可选，不传则自动从数据库获取）"),
    title: str = Query(default="", description="文档标题（可选）"),
    model: str = Query("qwen", description="模型 key（实际模型名由后端配置决定）"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """从文档中提取实体和关系，构建 Neo4j 知识图谱。

    完整处理流程（与 Java 一致）：
    Step 0: 清除旧图谱数据 → Step 1: 创建 KnowledgeDocument 节点 →
    Step 2: 内容分块 → Step 3: DocumentChunk + HAS_CHUNK →
    Step 4: 逐块实体提取 → Step 5: 实体规范化/去重 →
    Step 6: KnowledgeEntity + RELATED_TO + MENTIONS → Step 7: 清除图缓存

    Args:
        doc_id: 文档ID。
        content: 文档内容（可选，不传则自动从 MySQL/MongoDB 加载）。
        title: 文档标题（可选）。
        model: LLM 模型名称（预留参数）。
        user: 当前登录用户上下文。
    """
    logger.info(f"[KAG重建] 单文档图谱构建: user={user.user_id}, doc_id={doc_id}")

    # 自动从数据库获取文档内容（未显式传入时）
    if not content or not title:
        record = await load_document_record(doc_id)
        if record:
            if not title:
                title = record.get("title") or f"文档{doc_id}"
            if not content:
                content = record.get("content") or ""
            logger.info(
                f"[KAG重建] 自动获取文档数据: doc_id={doc_id}, "
                f"title='{title[:50]}', content_len={len(content) if content else 0}"
            )

    if not content:
        return Result.error(message=f"文档 {doc_id} 没有内容，无法构建知识图谱").model_dump()

    stats = await _build_one(doc_id, title or f"文档{doc_id}", content)
    return Result.success(
        data=stats,
        message=(
            "知识图谱构建成功"
            if stats.get("success")
            else f"知识图谱构建失败: {stats.get('error', '未知错误')}"
        ),
    ).model_dump()


# ---------------------------------------------------------------------------
# DELETE /{doc_id} - 删除指定文档的知识图谱
# ---------------------------------------------------------------------------


@router.delete("/{doc_id}")
async def kag_delete_document_graph(
    doc_id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """删除指定文档在 Neo4j 中的图谱节点与关系。

    Args:
        doc_id: 文档ID。
        user: 当前登录用户上下文。
    """
    logger.info(f"[KAG重建] 删除文档图谱: doc_id={doc_id}, user={user.user_id}")

    try:
        result = await delete_document_graph(doc_id)
    except Exception as exc:
        logger.error(f"[KAG重建] 删除文档图谱失败: doc_id={doc_id}, error={exc}")
        return Result.error(message=f"删除文档图谱失败: {exc}").model_dump()

    logger.info(
        f"[KAG重建] 文档图谱已删除: doc_id={doc_id}, "
        f"节点={result.get('deleted_nodes', 0)}, "
        f"关系={result.get('deleted_relationships', 0)}"
    )
    return Result.success(
        data={"doc_id": doc_id, **result},
        message="文档图谱已删除",
    ).model_dump()
