"""文档管理路由 - 匹配 Java DocumentController 全部端点。

提供文档的完整生命周期管理：增删改查、发布/归档、自动保存、
点赞/收藏、导出、视图计数、摘要更新、批量导出、
知识图谱清理/重建及 PDF 下载。
"""

import asyncio

from fastapi import APIRouter, Body, Depends, Query, Request, UploadFile, File, Form
from fastapi.responses import Response
from loguru import logger
from typing import Optional, List
from urllib.parse import quote

from common.result import Result, ResultCode, PageResult
from common.deps import get_current_user, UserContext
from common.exceptions import BusinessException
from common.serializer import model_to_dict
from apps.document.services.document_service import DocumentService
from apps.document.services.like_service import LikeService
from common.enums import LikeTargetType
from apps.document.services.user_favorite_service import UserFavoriteService
from apps.document.services.pdf_export_service import PdfExportService
from apps.document.services.document_share_service import DocumentShareService
from apps.document.schemas.document import (
    DocumentCreateDTO,
    DocumentUpdateDTO,
    DocumentQueryDTO,
    DocumentVO,
    DocumentListVO,
    DocumentPageVO,
    AutoSaveDTO,
    AutoSaveHistoryVO,
)
from apps.document.schemas.file import FileUploadResponse

router = APIRouter()


async def _reindex_after_publish(doc_id: int) -> None:
    """文档发布后异步重建搜索索引 + 向量索引（失败仅记录日志）。"""
    try:
        from apps.ai.services.reindex_task_service import (
            reindex_published_document,
        )

        await reindex_published_document(doc_id)
    except Exception as exc:
        logger.warning(f"发布后索引构建失败: doc_id={doc_id}, error={exc}")


# ---------------------------------------------------------------------------
# POST /documents/upload  -- 上传文件并转为文档（静态路径，放在 /{id} 之前）
# ---------------------------------------------------------------------------

@router.post("/documents/upload")
async def upload_document(
    file: UploadFile = File(..., description="待上传并转为文档的文件"),
    title: str = Form(default=None, description="可选的标题覆盖"),
    category_id: int = Form(default=None, ge=1),
    team_id: int = Form(default=None, ge=1),
    tags: str = Form(default=None, max_length=500),
    is_public: int = Form(default=0, ge=0, le=1),
    remark: str = Form(default=None),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """上传文件并基于文件内容创建文档。

    对文本类文件提取内容存入 MongoDB，非文本文件作为附件引用。
    """
    logger.info(f"文档上传请求: filename={file.filename}, user_id={user.user_id}")
    try:
        # 读取文件字节内容
        file_bytes = await file.read()
        logger.debug(f"文件已读取: size={len(file_bytes)} bytes, type={file.content_type}")

        result = await DocumentService.upload_and_create_document(
            file_name=file.filename or "未命名",
            file_bytes=file_bytes,
            mime_type=file.content_type,
            title=title,
            category_id=category_id,
            team_id=team_id,
            tags=tags,
            is_public=is_public,
            remark=remark,
            user_id=user.user_id,
            username=user.username or str(user.user_id),
        )
        logger.info(f"文档上传成功: filename={file.filename}, user_id={user.user_id}")
        return Result.success(message="文件上传成功", data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档上传失败: filename={file.filename}, error={e}")
        return Result.error(
            code=ResultCode.FILE_UPLOAD_FAILED,
            message="文件上传失败",
        ).model_dump()


# ---------------------------------------------------------------------------
# POST /documents/upload/parse  -- 上传文件并解析创建文档（对应 Java）
# ---------------------------------------------------------------------------

@router.post("/documents/upload/parse")
async def upload_and_parse_document(
    file: UploadFile = File(..., description="待上传并解析的文件"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """上传文件并自动解析创建文档 —— 对应 Java DocumentController.uploadAndParseDocument()。

    上传文件 → 解析文本内容 → 自动创建文档记录 → 发布走管线。
    返回: { documentId, title, fileUrl, fileSize, contentLength, contentPreview }
    """
    logger.info(f"文档上传解析请求: filename={file.filename}, user_id={user.user_id}")
    try:
        file_bytes = await file.read()
        logger.debug(f"文件已读取: size={len(file_bytes)} bytes, type={file.content_type}")

        result = await DocumentService.upload_and_create_document(
            file_name=file.filename or "未命名",
            file_bytes=file_bytes,
            mime_type=file.content_type,
            title=None,
            category_id=None,
            team_id=None,
            tags=None,
            is_public=1,
            remark=None,
            user_id=user.user_id,
            username=user.username or str(user.user_id),
        )
        logger.info(f"文档上传解析成功: filename={file.filename}, doc_id={result.get('id')}")
        return Result.success(message="文件解析并创建文档成功", data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档上传解析失败: filename={file.filename}, error={e}")
        return Result.error(
            code=ResultCode.FILE_UPLOAD_FAILED,
            message="文件上传解析失败",
        ).model_dump()


# ---------------------------------------------------------------------------
# GET /documents/my  -- 我的文档列表（静态路径，放在 /{id} 之前）
# ---------------------------------------------------------------------------

@router.get("/documents/my")
async def get_my_documents(
    current: int = Query(default=1, ge=1, description="页码"),
    size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    status: int = Query(default=None, description="文档状态筛选（0=草稿, 1=已发布, 2=已归档, 3=回收站等）"),
    sort_field: str = Query(default="updated_at", description="排序字段"),
    sort_order: str = Query(default="desc", description="排序方向"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """获取当前用户拥有的文档列表（分页）。

    仅返回当前登录用户创建的文档。
    """
    logger.info(f"我的文档列表查询: user_id={user.user_id}, page={current}/{size}")
    try:
        page_result = await DocumentService.get_my_documents(
            user_id=user.user_id,
            current=current,
            size=size,
            status=status,
            sort_field=sort_field,
            sort_order=sort_order,
        )
        logger.info(f"我的文档列表查询成功: user_id={user.user_id}, total={page_result.total}")
        return Result.success(data=page_result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"获取我的文档失败: user_id={user.user_id}, error={e}")
        return Result.error(message="获取我的文档失败").model_dump()


# ---------------------------------------------------------------------------
# GET /documents/drafts  -- 我的草稿列表（静态路径，放在 /{id} 之前）
# ---------------------------------------------------------------------------

@router.get("/documents/drafts")
async def get_my_drafts(
    current: int = Query(default=1, ge=1, description="页码"),
    size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """获取当前用户的草稿文档列表（status=0）。

    仅返回草稿状态的文档。
    """
    logger.info(f"草稿列表查询: user_id={user.user_id}, page={current}/{size}")
    try:
        page_result = await DocumentService.get_my_drafts(
            user_id=user.user_id,
            current=current,
            size=size,
        )
        logger.info(f"草稿列表查询成功: user_id={user.user_id}, total={page_result.total}")
        return Result.success(data=page_result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"获取草稿列表失败: user_id={user.user_id}, error={e}")
        return Result.error(message="获取草稿列表失败").model_dump()


# ---------------------------------------------------------------------------
# PUT /documents/autosave/dismiss  -- 放弃自动保存草稿（静态路径）
# ---------------------------------------------------------------------------

@router.put("/documents/autosave/dismiss")
async def dismiss_auto_save(
    user: UserContext = Depends(get_current_user),
) -> Result:
    """放弃当前用户的所有自动保存草稿。

    对应 Java DocumentController.dismissAutoSaveDrafts()。
    将当前用户所有草稿（status=0）的 auto_save_dismissed 字段设为 1，
    前端将不再弹出自动保存恢复提示。
    """
    logger.info(f"放弃自动保存草稿: user_id={user.user_id}")
    try:
        await DocumentService.dismiss_auto_save(user.user_id)
        logger.info(f"自动保存草稿已标记为已确认: user_id={user.user_id}")
        return Result.success(message="已确认放弃草稿").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"放弃自动保存草稿失败: user_id={user.user_id}, error={e}")
        return Result.error(message="放弃自动保存草稿失败").model_dump()


# ---------------------------------------------------------------------------
# POST /documents/autosave  -- 自动保存（静态路径，对应 Java autoSaveDocument）
# ---------------------------------------------------------------------------

@router.post("/documents/autosave")
async def auto_save_document(
    dto: AutoSaveDTO,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """自动保存文档草稿。

    对应 Java DocumentController.autoSaveDocument()。
    若传入了 id 则更新已有文档，否则创建新草稿。
    强制状态为草稿（0），不触发搜索引擎索引。

    Args:
        dto: 自动保存数据（id, title, content, summary, categoryId, teamId, tags）
    """
    logger.info(f"自动保存请求: doc_id={dto.id}, user_id={user.user_id}")
    try:
        document_id = await DocumentService.auto_save_document(
            dto=dto,
            user_id=user.user_id,
        )
        logger.info(f"自动保存成功: doc_id={document_id}")
        return Result.success(message="自动保存成功", data=document_id).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"自动保存失败: error={e}")
        return Result.error(message="自动保存失败").model_dump()


# ---------------------------------------------------------------------------
# POST /documents/batch-export  -- 批量导出文档（静态路径，返回 ZIP 二进制）
# ---------------------------------------------------------------------------

@router.post("/documents/batch-export")
async def batch_export_documents(
    ids: List[int] = Query(..., description="要导出的文档 ID 列表"),
    format: str = Query(default="markdown", description="导出格式: pdf 或 markdown"),
    user: UserContext = Depends(get_current_user),
):
    """批量导出多篇文档为 ZIP 文件，直接返回二进制流。

    对应 Java DocumentController.batchExportDocuments()。
    Content-Type: application/zip
    Content-Disposition: attachment; filename*=UTF-8''documents_export_yyyyMMddHHmmss.zip

    Args:
        ids: 文档 ID 列表
        format: 导出格式（pdf / markdown）
    """
    logger.info(f"批量导出请求: ids={ids}, format={format}, user_id={user.user_id}")
    try:
        if format not in ("pdf", "markdown"):
            return Result.error(
                code=ResultCode.PARAM_ERROR,
                message="导出类型仅支持 pdf 或 markdown",
            ).model_dump()

        # 转换 ID 为字符串列表（匹配 Java 的 List<String> documentIds）
        str_ids = [str(doc_id) for doc_id in ids]

        zip_bytes = await PdfExportService.batch_export_documents(
            document_ids=str_ids,
            fmt=format,
        )

        # 生成文件名，匹配 Java: documents_export_yyyyMMddHHmmss.zip
        from datetime import datetime
        file_name = f"documents_export_{datetime.now().strftime('%Y%m%d%H%M%S')}.zip"
        encoded_name = quote(file_name).replace("+", "%20")

        logger.info(f"批量导出完成: filename={file_name}, size={len(zip_bytes)}")
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}",
                "Content-Length": str(len(zip_bytes)),
            },
        )
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"批量导出失败: ids={ids}, error={e}")
        return Result.error(message="批量导出失败").model_dump()


# ---------------------------------------------------------------------------
# POST /documents/graph/cleanup  -- 图谱孤立节点清理（静态路径）
# ---------------------------------------------------------------------------

@router.post("/documents/graph/cleanup")
async def graph_orphan_cleanup(
    document_ids: Optional[List[int]] = Query(default=None, description="待检查的文档 ID 列表，不传则全量扫描"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """触发知识图谱的孤立节点清理 —— 移除 Neo4j 中无关联的脏节点。

    Args:
        document_ids: 可选的文档 ID 列表，不传则全量扫描
    """
    logger.info(
        f"[图谱清理] 触发: doc_ids={document_ids}, user_id={user.user_id}"
    )
    try:
        from apps.graph.services.graph_service import GraphService
        stats = await GraphService.cleanup_orphaned()
        logger.info(
            f"[图谱清理] 完成: 删除 {stats['deleted_nodes']} 个孤立节点"
        )
        return Result.success(
            data=stats,
            message=f"图谱清理完成: 删除 {stats['deleted_nodes']} 个孤立节点",
        ).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"[图谱清理] 失败: error={e}")
        return Result.error(message="图谱清理触发失败").model_dump()


# ---------------------------------------------------------------------------
# POST /documents/graph/rebuild  -- 图谱重建（静态路径）
# ---------------------------------------------------------------------------

@router.post("/documents/graph/rebuild")
async def graph_rebuild(
    document_ids: Optional[List[int]] = Query(default=None, description="待重建的文档 ID 列表，不传则重建全部"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """重建知识图谱 —— 匹配 Java DocumentController.rebuildAllGraphs()。

    与 Java 后端完全一致的异步行为:
    1. 查询所有已发布文档（或指定文档ID列表）
    2. 为每篇文档启动后台异步任务（asyncio.create_task，对应 Java CompletableFuture.runAsync）
    3. 立即返回触发数量，不等待构建完成
    4. 每篇文档的构建在后台独立进行，失败只记日志不影响其他文档

    对应 Java:
        DocumentController.rebuildAllGraphs()
        → DocumentServiceImpl.rebuildAllGraphs()
        → triggerKAGBuild(docId) → CompletableFuture.runAsync(...)
    """
    import asyncio

    from apps.ai.kag.extraction_service import build_knowledge_graph_for_document
    from apps.graph.services.graph_service import GraphService

    async def _build_one_doc(doc_id: int, doc_title: str, doc_content: str):
        """后台构建单篇文档的知识图谱 —— 对应 Java triggerKAGBuild()。"""
        try:
            logger.info(f"[图谱重建] 后台开始构建: doc_id={doc_id}, title={doc_title}")
            stats = await build_knowledge_graph_for_document(
                doc_id=doc_id,
                title=doc_title,
                content=doc_content,
                clear_before_build=True,
            )
            if stats.get("success"):
                logger.info(
                    f"[图谱重建] 后台构建完成: doc_id={doc_id}, "
                    f"entities={stats.get('entities', 0)}, "
                    f"relations={stats.get('relations', 0)}"
                )
            else:
                logger.warning(
                    f"[图谱重建] 后台构建失败: doc_id={doc_id}, "
                    f"error={stats.get('error', 'unknown')}"
                )
        except Exception as e:
            logger.warning(
                f"[图谱重建] 后台构建异常（不影响其他文档）: "
                f"doc_id={doc_id}, title={doc_title}, error={e}"
            )

    logger.info(
        f"[图谱重建] 触发: doc_ids={document_ids}, user_id={user.user_id}"
    )

    try:
        if document_ids:
            # ── 指定文档ID：获取内容后逐篇启动后台任务 ──
            logger.info(f"[图谱重建] 指定文档模式: 共 {len(document_ids)} 篇")
            triggered = 0

            for doc_id in document_ids:
                try:
                    doc_data = await DocumentService.get_document(doc_id)
                    doc_title = doc_data.get("title", f"文档{doc_id}")
                    doc_content = doc_data.get("content", "")
                    if not doc_content:
                        logger.warning(f"[图谱重建] 文档无内容，跳过: doc_id={doc_id}")
                        continue
                    asyncio.create_task(_build_one_doc(doc_id, doc_title, doc_content))
                    triggered += 1
                except Exception as e:
                    logger.warning(f"[图谱重建] 获取文档失败，跳过: doc_id={doc_id}, error={e}")
                    continue

            # 异步清除图缓存（不等待）
            asyncio.create_task(GraphService.evict_cache("graph:*"))

            return Result.success(
                data={"triggered_count": triggered},
                message=f"已触发 {triggered} 篇文档的知识图谱重建，请稍后在知识图谱页面查看",
            ).model_dump()

        else:
            # ── 全量模式：查询所有已发布文档并逐篇启动后台任务 ──
            from sqlalchemy import select, and_
            from common.database import db_manager
            from apps.document.models import Document as DocModel

            async with db_manager.get_session("document") as session:
                result = await session.execute(
                    select(DocModel.id, DocModel.title).where(
                        and_(DocModel.status == 1, DocModel.deleted == 0)
                    )
                )
                published_docs = result.all()

            if not published_docs:
                logger.info("[图谱重建] 没有已发布的文档")
                return Result.success(
                    data={"triggered_count": 0},
                    message="没有已发布的文档需要重建",
                ).model_dump()

            triggered = 0
            for row in published_docs:
                doc_id = row[0]
                doc_title = row[1] or f"文档{doc_id}"
                try:
                    doc_data = await DocumentService.get_document(doc_id)
                    doc_content = doc_data.get("content", "")
                    if not doc_content:
                        logger.warning(f"[图谱重建] 文档无内容，跳过: doc_id={doc_id}")
                        continue
                    asyncio.create_task(_build_one_doc(doc_id, doc_title, doc_content))
                    triggered += 1
                except Exception as e:
                    logger.warning(f"[图谱重建] 获取文档内容失败，跳过: doc_id={doc_id}, error={e}")
                    continue

            # 异步清除图缓存（不等待）
            asyncio.create_task(GraphService.evict_cache("graph:*"))

            return Result.success(
                data={"triggered_count": triggered},
                message=f"已触发 {triggered} 篇文档的知识图谱重建，请稍后在知识图谱页面查看",
            ).model_dump()

    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"[图谱重建] 触发失败: error={e}")
        return Result.error(message=f"图谱重建触发失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# POST /documents  -- 创建文档
# ---------------------------------------------------------------------------

@router.post("/documents")
async def create_document(
    dto: DocumentCreateDTO,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """创建新文档。

    - 在 MySQL kb_document 表中创建 Document 记录。
    - 在 MongoDB document_content 集合中创建内容记录。
    - 若 status=Published，触发异步搜索引擎索引。
    """
    logger.info(f"文档创建请求: title={dto.title}, user_id={user.user_id}")
    try:
        # 设置作者信息为当前登录用户
        dto.author_id = user.user_id
        dto.author_name = user.username or str(user.user_id)

        result = await DocumentService.create_document(dto, user_id=user.user_id)
        logger.info(f"文档创建成功: id={result.id}, title={result.title}")
        return Result.success(message="文档创建成功", data=model_to_dict(result)).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档创建失败: title={dto.title}, error={e}")
        return Result.error(message="文档创建失败").model_dump()


# ---------------------------------------------------------------------------
# PUT /documents  -- 更新文档（ID 从请求体传入，对应 Java DocumentController.updateDocument()）
# ---------------------------------------------------------------------------

@router.put("/documents")
async def update_document_by_body(
    dto: DocumentUpdateDTO,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """更新文档 - 对应 Java DocumentController.updateDocument()。

    文档 ID 从请求体中读取（dto.id），非 URL 路径参数。
    这是前端编辑器保存文档时使用的接口。

    Args:
        dto: DocumentUpdateDTO（必须包含 id 字段）
    """
    if dto.id is None:
        logger.warning("文档更新请求缺少 id 字段")
        return Result.error(code=ResultCode.PARAM_ERROR, message="缺少文档 ID").model_dump()

    logger.info(f"文档更新请求: doc_id={dto.id}, user_id={user.user_id}")
    try:
        result = await DocumentService.update_document(
            doc_id=dto.id,
            dto=dto,
            user_id=user.user_id,
        )
        if result is None:
            logger.warning(f"文档更新失败-文档不存在: doc_id={dto.id}")
            return Result.error(
                code=ResultCode.DOCUMENT_NOT_EXIST,
                message="文档不存在",
            ).model_dump()
        logger.info(f"文档更新成功: doc_id={dto.id}")
        return Result.success(message="文档更新成功", data=model_to_dict(result)).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档更新失败: doc_id={dto.id}, error={e}")
        return Result.error(message="文档更新失败").model_dump()


# ---------------------------------------------------------------------------
# GET /documents  -- 分页查询文档列表
# ---------------------------------------------------------------------------

@router.get("/documents")
async def page_documents(
    current: int = Query(default=1, ge=1, description="页码"),
    size: int = Query(default=10, ge=1, le=100, description="每页条数"),
    title: str = Query(default=None, max_length=500, description="按标题模糊匹配"),
    status: int = Query(default=None, description="文档状态筛选（0=草稿, 1=已发布, 2=已归档, 3=回收站等）"),
    document_type: int = Query(default=None, ge=1, le=2, description="文档类型"),
    category_id: int = Query(default=None, alias="categoryId", ge=1, description="分类 ID"),
    team_id: int = Query(default=None, alias="teamId", ge=1, description="团队 ID"),
    author_id: int = Query(default=None, alias="authorId", ge=1, description="作者 ID"),
    is_public: int = Query(default=None, alias="isPublic", ge=0, le=1, description="是否公开"),
    is_top: int = Query(default=None, alias="isTop", ge=0, le=1, description="是否置顶"),
    is_recommend: int = Query(default=None, alias="isRecommend", ge=0, le=1, description="是否推荐"),
    tags: str = Query(default=None, max_length=500, description="逗号分隔的标签"),
    keyword: str = Query(default=None, max_length=200, description="标题+摘要全文搜索"),
    sort_field: str = Query(default="updated_at", alias="sortBy", description="排序字段"),
    sort_order: str = Query(default="desc", alias="sortOrder", description="排序方向 asc/desc"),
    start_time: str = Query(default=None, description="起始时间筛选（ISO 格式）"),
    end_time: str = Query(default=None, description="结束时间筛选（ISO 格式）"),
) -> Result:
    """分页查询文档列表，支持多维度过滤。

    支持按标题、状态、类型、分类、团队、作者等条件组合查询，
    同时支持关键词搜索和标签筛选。
    """
    logger.info(f"文档列表查询(DEBUG): page={current}/{size}, category_id={category_id}, sort_field={sort_field}, sort_order={sort_order}, keyword={keyword}")
    try:
        query = DocumentQueryDTO(
            current=current,
            size=size,
            title=title,
            status=status,
            document_type=document_type,
            category_id=category_id,
            team_id=team_id,
            author_id=author_id,
            is_public=is_public,
            is_top=is_top,
            is_recommend=is_recommend,
            tags=tags,
            keyword=keyword,
            sort_field=sort_field,
            sort_order=sort_order,
            start_time=start_time,
            end_time=end_time,
        )
        result = await DocumentService.page_documents(query)
        logger.info(f"文档列表查询完成: total={result.total}")
        return Result.success(data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档列表查询失败: error={e}")
        return Result.error(message="查询文档列表失败").model_dump()


# ---------------------------------------------------------------------------
# GET /documents/page  -- 分页查询文档列表（前端 camelCase 参数别名，对应 Java）
# ---------------------------------------------------------------------------

@router.get("/documents/page")
async def page_documents_v2(
    current: int = Query(default=1, description="页码"),
    size: int = Query(default=10, description="每页条数"),
    keyword: str = Query(default=None, max_length=200, description="标题+摘要全文搜索"),
    status: Optional[int] = Query(default=None, description="文档状态筛选（0=草稿, 1=已发布, 2=已归档）"),
    categoryId: Optional[int] = Query(default=None, alias="categoryId", description="分类 ID"),
    teamId: Optional[int] = Query(default=None, alias="teamId", description="团队 ID"),
    authorId: Optional[int] = Query(default=None, alias="authorId", description="作者 ID"),
    sortBy: Optional[str] = Query(default=None, alias="sortBy", description="排序字段"),
    sortOrder: Optional[str] = Query(default=None, alias="sortOrder", description="排序方向 asc/desc"),
) -> Result:
    """分页查询文档列表 - 对应 Java DocumentController.pageDocuments()。

    前端通过此接口获取文档分页数据，使用 camelCase 参数名。
    status 不设上限约束，支持草稿(status=0/3)等状态。
    """
    logger.debug(f"文档分页查询(v2): page={current}/{size}, keyword={keyword}, status={status}")
    try:
        query = DocumentQueryDTO(
            current=current,
            size=size,
            keyword=keyword,
            status=status,
            category_id=categoryId,
            team_id=teamId,
            author_id=authorId,
            sort_field=sortBy or "updated_at",
            sort_order=sortOrder or "desc",
        )
        result = await DocumentService.page_documents(query)
        logger.info(f"文档分页查询完成: total={result.total}")
        return Result.success(data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档分页查询失败: error={e}")
        return Result.error(message="查询文档列表失败").model_dump()


# ---------------------------------------------------------------------------
# GET /documents/{id}/shares  -- 获取文档的分享链接列表（匹配 Java DocumentController.getDocumentShares()）
# ---------------------------------------------------------------------------

@router.get("/documents/{id}/shares")
async def get_document_shares(
    id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """获取指定文档的所有分享链接列表。

    返回该文档的所有未被软删除的分享记录，按创建时间降序排列。

    Args:
        id: 文档 ID
    """
    logger.info(f"文档分享列表查询: doc_id={id}")
    try:
        shares = await DocumentShareService.list_document_shares(doc_id=id)
        logger.info(f"文档分享列表查询成功: doc_id={id}, count={len(shares)}")
        return Result.success(data=shares).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档分享列表查询失败: doc_id={id}, error={e}")
        return Result.error(message="获取分享列表失败").model_dump()


# ---------------------------------------------------------------------------
# GET /documents/{id}  -- 获取文档详情
# ---------------------------------------------------------------------------

@router.get("/documents/{id}")
async def get_document(
    id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """获取文档详情（含 MongoDB 内容）。

    同时递增视图计数、记录访问历史、并检查当前用户的点赞/收藏状态。
    """
    logger.info(f"文档详情请求: doc_id={id}, user_id={user.user_id}")
    try:
        result = await DocumentService.get_document_with_content(
            document_id=id,
            user_id=user.user_id,
        )
        if result is None:
            logger.warning(f"文档不存在: doc_id={id}")
            return Result.error(
                code=ResultCode.DOCUMENT_NOT_EXIST,
                message="文档不存在",
            ).model_dump()
        logger.info(f"文档详情查询成功: doc_id={id}, title={result.get('title')}")
        return Result.success(data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档详情查询失败: doc_id={id}, error={e}")
        return Result.error(message="获取文档失败").model_dump()


# ---------------------------------------------------------------------------
# GET /documents/{id}/view  -- 查看文档（递增视图计数）
# ---------------------------------------------------------------------------

@router.get("/documents/{id}/view")
async def view_document(
    id: int,
    request: Request,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """查看文档并递增视图计数。

    与 GET /{id} 的区别在于：该端点明确用于前端阅读页面计数，
    每当用户进入阅读页面时调用一次以增加 view_count。

    同时写入 kb_view_history 浏览历史并递增 Redis 实时计数器，
    供统计模块的「每日统计聚合」定时任务使用（对应 Java StatisticsMQListener）。

    Args:
        id: 文档 ID
        request: HTTP 请求（用于采集 IP / User-Agent）
    """
    logger.info(f"文档查看记录: doc_id={id}, user_id={user.user_id}")
    try:
        result = await DocumentService.get_document_with_content(
            document_id=id,
            user_id=user.user_id,
        )
        if result is None:
            logger.warning(f"文档不存在-查看失败: doc_id={id}")
            return Result.error(
                code=ResultCode.DOCUMENT_NOT_EXIST,
                message="文档不存在",
            ).model_dump()

        # 记录浏览历史 + 递增实时计数器（失败不影响阅读主流程）
        try:
            from apps.statistics.services.view_history_service import ViewHistoryService
            await ViewHistoryService.record_view(
                document_id=id,
                user_id=user.user_id,
                user_name=user.username,
                document_title=result.get("title"),
                ip_address=request.client.host if request.client else None,
                user_agent=request.headers.get("user-agent"),
            )
        except Exception as e:
            logger.warning(f"记录浏览历史失败: doc_id={id}, error={e}")

        logger.info(f"文档查看成功: doc_id={id}, views={result.get('view_count')}")
        return Result.success(data=result, message="文档查看成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档查看失败: doc_id={id}, error={e}")
        return Result.error(message="文档查看失败").model_dump()


# ---------------------------------------------------------------------------
# GET /documents/{id}/export-pdf  -- 导出 PDF 并返回下载链接
# ---------------------------------------------------------------------------

@router.get("/documents/{id}/export-pdf")
async def export_document_to_pdf(
    id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """导出文档为 PDF 并返回下载 URL。

    对应 Java DocumentController.exportDocumentToPdf()。
    生成 PDF → 上传到文件服务器 → 返回 URL。

    Args:
        id: 文档 ID
    """
    logger.info(f"导出PDF请求：documentId={id}")
    pdf_url = await PdfExportService.export_document_to_pdf(id)
    return Result.success(message="PDF导出成功", data=pdf_url).model_dump()


# ---------------------------------------------------------------------------
# GET /documents/{id}/download-pdf  -- 直接下载 PDF 二进制文件
# ---------------------------------------------------------------------------

@router.get("/documents/{id}/download-pdf")
async def download_pdf(
    id: int,
    user: UserContext = Depends(get_current_user),
):
    """直接下载文档的 PDF 文件，返回 PDF 二进制流。

    对应 Java DocumentController.downloadDocumentPdf()。
    响应头:
      Content-Type: application/pdf
      Content-Disposition: attachment; filename*=UTF-8''<encodedFileName>
      Content-Length: <pdfBytes.length>

    Args:
        id: 文档 ID
    """
    logger.info(f"下载PDF请求：documentId={id}")
    try:
        pdf_bytes = await PdfExportService.export_document_to_pdf_bytes(id)

        # 获取文档标题用于生成文件名
        from sqlalchemy import select, and_
        from apps.document.models import Document
        from common.database import db_manager

        async with db_manager.get_session("document") as session:
            r = await session.execute(
                select(Document).where(and_(Document.id == id, Document.deleted == 0))
            )
            doc = r.scalar_one_or_none()
            title = doc.title if doc else ""

        file_name = PdfExportService.generate_pdf_file_name(id, title)
        encoded_name = quote(file_name).replace("+", "%20")

        logger.info(f"PDF下载成功：documentId={id}, fileName={file_name}")
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}",
                "Content-Length": str(len(pdf_bytes)),
            },
        )
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"PDF下载失败：documentId={id}, error={e}")
        raise BusinessException(
            code=ResultCode.SERVICE_UNAVAILABLE,
            message=f"PDF下载失败：{e}",
        )


# ---------------------------------------------------------------------------
# PUT /documents/{id}  -- 更新文档
# ---------------------------------------------------------------------------

@router.put("/documents/{id}")
async def update_document(
    id: int,
    dto: DocumentUpdateDTO,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """更新文档的字段内容。

    如果请求中包含 content 字段，则同时更新 MongoDB 中的文档正文。
    """
    logger.info(f"文档更新请求: doc_id={id}, user_id={user.user_id}")
    try:
        result = await DocumentService.update_document(
            doc_id=id,
            dto=dto,
            user_id=user.user_id,
        )
        if result is None:
            logger.warning(f"文档更新失败-文档不存在: doc_id={id}")
            return Result.error(
                code=ResultCode.DOCUMENT_NOT_EXIST,
                message="文档不存在",
            ).model_dump()
        logger.info(f"文档更新成功: doc_id={id}")
        return Result.success(message="文档更新成功", data=model_to_dict(result)).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档更新失败: doc_id={id}, error={e}")
        return Result.error(message="文档更新失败").model_dump()


# ---------------------------------------------------------------------------
# PATCH /documents/{id}/summary  -- 更新文档摘要
# ---------------------------------------------------------------------------

@router.patch("/documents/{id}/summary")
async def update_document_summary(
    id: int,
    body: dict = Body(default_factory=dict, description="请求体，包含 summary 字段"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """单独更新文档的摘要字段（部分更新，不受全量校验约束）。

    对应 Java DocumentController.updateSummary()。
    仅更新 summary，不修改正文或其他字段。

    Args:
        id: 文档 ID
        body: 请求体，包含 summary 字段
    """
    summary = (body.get("summary") or "").strip()
    if not summary:
        return Result.error(message="摘要内容不能为空").model_dump()
    if len(summary) > 500:
        summary = summary[:500]

    logger.info(f"更新文档摘要请求：documentId={id}")
    from apps.document.schemas.document import DocumentUpdateDTO
    dto = DocumentUpdateDTO(summary=summary)
    result = await DocumentService.update_document(
        doc_id=id,
        dto=dto,
        user_id=user.user_id,
    )
    if result is None:
        logger.warning(f"摘要更新失败-文档不存在: doc_id={id}")
        return Result.error(
            code=ResultCode.DOCUMENT_NOT_EXIST,
            message="文档不存在",
        ).model_dump()
    logger.info(f"文档摘要更新成功: doc_id={id}")
    return Result.success(message="摘要更新成功", data=True).model_dump()


# ---------------------------------------------------------------------------
# DELETE /documents/{id}  -- 删除文档（软删除）
# ---------------------------------------------------------------------------

@router.delete("/documents/{id}")
async def delete_document(
    id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """软删除文档（设置 deleted=1）。

    同时级联软删除关联的 MongoDB 内容、版本记录及分类计数。
    """
    logger.info(f"文档删除请求: doc_id={id}, user_id={user.user_id}")
    try:
        await DocumentService.delete_document(
            doc_id=id,
            user_id=user.user_id,
        )
        logger.info(f"文档删除成功: doc_id={id}")
        return Result.success(message="文档删除成功").model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档删除失败: doc_id={id}, error={e}")
        return Result.error(message="文档删除失败").model_dump()


# ---------------------------------------------------------------------------
# PUT /documents/{id}/publish  -- 发布文档
# ---------------------------------------------------------------------------

@router.put("/documents/{id}/publish")
async def publish_document(
    id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """发布文档（status=Published）。

    设置发布状态并记录发布时间，同时触发异步搜索引擎索引。
    """
    logger.info(f"文档发布请求: doc_id={id}, user_id={user.user_id}")
    try:
        result = await DocumentService.publish_document(doc_id=id)
        if result is None:
            logger.warning(f"文档发布失败-不存在: doc_id={id}")
            return Result.error(
                code=ResultCode.DOCUMENT_NOT_EXIST,
                message="文档不存在",
            ).model_dump()
        # 后台自动构建搜索索引 + 向量索引（失败不影响发布结果）
        asyncio.create_task(_reindex_after_publish(id))
        logger.info(f"文档发布成功: doc_id={id}")
        return Result.success(message="文档发布成功", data=model_to_dict(result)).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档发布失败: doc_id={id}, error={e}")
        return Result.error(message="文档发布失败").model_dump()


# ---------------------------------------------------------------------------
# PUT /documents/{id}/archive  -- 归档文档
# ---------------------------------------------------------------------------

@router.put("/documents/{id}/archive")
async def archive_document(
    id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """归档文档（status=Archived）。

    将文档状态设置为已归档（status=2）。
    """
    logger.info(f"文档归档请求: doc_id={id}, user_id={user.user_id}")
    try:
        result = await DocumentService.archive_document(doc_id=id)
        if result is None:
            logger.warning(f"文档归档失败-不存在: doc_id={id}")
            return Result.error(
                code=ResultCode.DOCUMENT_NOT_EXIST,
                message="文档不存在",
            ).model_dump()
        logger.info(f"文档归档成功: doc_id={id}")
        return Result.success(message="文档归档成功", data=model_to_dict(result)).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档归档失败: doc_id={id}, error={e}")
        return Result.error(message="文档归档失败").model_dump()


# ---------------------------------------------------------------------------
# POST /documents/{id}/autosave  -- 自动保存
# ---------------------------------------------------------------------------

@router.post("/documents/{id}/autosave")
async def auto_save_document_by_id(
    id: int,
    dto: AutoSaveDTO,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """为指定文档创建自动保存快照（路径参数版本）。

    将当前内容快照保存至 MongoDB auto_save_history 集合。

    Args:
        id: 文档 ID
        dto: 自动保存数据（标题、内容等）
    """
    logger.info(f"自动保存请求: doc_id={id}, user_id={user.user_id}")
    try:
        dto.id = id
        document_id = await DocumentService.auto_save_document(
            dto=dto,
            user_id=user.user_id,
        )
        logger.info(f"自动保存成功: doc_id={id}")
        return Result.success(message="自动保存成功", data=document_id).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"自动保存失败: doc_id={id}, error={e}")
        return Result.error(message="自动保存失败").model_dump()


# ---------------------------------------------------------------------------
# GET /documents/{id}/autosave/history  -- 自动保存历史
# ---------------------------------------------------------------------------

@router.get("/documents/{id}/autosave/history")
async def get_autosave_history(
    id: int,
    limit: int = Query(default=20, ge=1, le=100, description="返回的最多记录条数"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """获取文档的自动保存历史记录（从 MongoDB 读取）。

    按保存时间倒序排列，用于前端恢复之前保存的文稿。
    """
    logger.info(f"自动保存历史查询: doc_id={id}, limit={limit}, user_id={user.user_id}")
    try:
        result = await DocumentService.get_auto_save_history(
            document_id=id,
            limit=limit,
            user_id=user.user_id,
        )
        logger.info(f"自动保存历史查询成功: doc_id={id}, count={len(result) if result else 0}")
        return Result.success(data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"获取自动保存历史失败: doc_id={id}, error={e}")
        return Result.error(message="获取自动保存历史失败").model_dump()


# ---------------------------------------------------------------------------
# GET /documents/{id}/neighbors  -- 相邻文档导航
# ---------------------------------------------------------------------------

@router.get("/documents/{id}/neighbors")
async def get_document_neighbors(
    id: int,
    category_id: int = Query(default=None, ge=1, description="分类上下文范围"),
) -> Result:
    """获取当前文档在同一分类下的上一篇和下一篇。

    用于文章之间的便捷导航。

    Args:
        id: 当前文档 ID
        category_id: 可选的分类 ID 上下文范围
    """
    logger.debug(f"相邻文档查询: doc_id={id}, category={category_id}")
    try:
        result = await DocumentService.get_document_neighbors(doc_id=id)
        return Result.success(data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"获取相邻文档失败: doc_id={id}, error={e}")
        return Result.error(message="获取相邻文档失败").model_dump()


# ---------------------------------------------------------------------------
# DELETE /documents/{id}/like  -- 显式取消点赞（对应 Java unlike）
# 必须声明在 POST 之外，且与 POST 同路径不同方法，无冲突
# ---------------------------------------------------------------------------

@router.delete("/documents/{id}/like")
async def unlike_document(
    id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """显式取消对文档的点赞（对应 Java ``DELETE /documents/{documentId}/like``）。

    与 ``POST /documents/{id}/like`` 的区别：本端点只取消点赞，不做切换；
    若当前用户尚未点赞，返回业务错误。
    """
    logger.info(f"文档取消点赞: doc_id={id}, user_id={user.user_id}")
    try:
        await LikeService.remove_like(
            target_id=id,
            target_type=LikeTargetType.DOCUMENT,
            user_id=user.user_id,
        )
        logger.info(f"文档取消点赞成功: doc_id={id}")
        return Result.success(message="已取消点赞", data={"liked": False}).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档取消点赞失败: doc_id={id}, error={e}")
        return Result.error(message="取消点赞失败").model_dump()


# ---------------------------------------------------------------------------
# POST /documents/{id}/like  -- 点赞/取消点赞
# ---------------------------------------------------------------------------

@router.post("/documents/{id}/like")
async def toggle_document_like(
    id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """切换文档的点赞状态（点赞 / 取消点赞）。

    如果已点赞则取消，未点赞则添加。
    """
    logger.info(f"文档点赞切换: doc_id={id}, user_id={user.user_id}")
    try:
        liked = await LikeService.toggle_document_like(
            document_id=id,
            user_id=user.user_id,
            username=user.username or str(user.user_id),
        )
        message = "点赞成功" if liked else "已取消点赞"
        logger.info(f"文档点赞状态: doc_id={id}, liked={liked}")
        return Result.success(message=message, data={"liked": liked}).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档点赞操作失败: doc_id={id}, error={e}")
        return Result.error(message="操作失败").model_dump()


# ---------------------------------------------------------------------------
# POST /documents/{id}/favorite  -- 收藏/取消收藏
# ---------------------------------------------------------------------------

@router.post("/documents/{id}/favorite")
async def toggle_document_favorite(
    id: int,
    user: UserContext = Depends(get_current_user),
) -> Result:
    """切换文档的收藏状态（收藏 / 取消收藏）。

    如果已收藏则取消，未收藏则添加。
    """
    logger.info(f"文档收藏切换: doc_id={id}, user_id={user.user_id}")
    try:
        favorited = await UserFavoriteService.toggle_favorite(
            document_id=id,
            user_id=user.user_id,
        )
        message = "收藏成功" if favorited else "已取消收藏"
        logger.info(f"文档收藏状态: doc_id={id}, favorited={favorited}")
        return Result.success(message=message, data={"favorited": favorited}).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档收藏操作失败: doc_id={id}, error={e}")
        return Result.error(message="操作失败").model_dump()


# ---------------------------------------------------------------------------
# GET /documents/{id}/export  -- 导出文档
# ---------------------------------------------------------------------------

@router.get("/documents/{id}/export")
async def export_document(
    id: int,
    export_type: str = Query(default="markdown", description="导出格式: pdf 或 markdown"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """将单篇文档导出为 PDF 或 Markdown 格式。

    返回导出的内容或可下载文件的 URL。

    Args:
        id: 文档 ID
        export_type: 导出格式（pdf / markdown）
    """
    logger.info(f"文档导出请求: doc_id={id}, type={export_type}, user_id={user.user_id}")
    try:
        if export_type not in ("pdf", "markdown"):
            logger.warning(f"不支持的导出格式: {export_type}")
            return Result.error(
                code=ResultCode.PARAM_ERROR,
                message="导出类型仅支持 pdf 或 markdown",
            ).model_dump()

        result = await DocumentService.export_document(
            doc_id=id,
            fmt=export_type,
        )
        logger.info(f"文档导出成功: doc_id={id}, type={export_type}")
        return Result.success(message="文档导出成功", data=result).model_dump()
    except BusinessException:
        raise
    except Exception as e:
        logger.error(f"文档导出失败: doc_id={id}, error={e}")
        return Result.error(
            code=ResultCode.INTERNAL_ERROR,
            message="文档导出失败",
        ).model_dump()


# ---------------------------------------------------------------------------
# POST /files/batch-convert  -- 批量转换外部图片URL（对应 Java FileUploadController）
# ---------------------------------------------------------------------------

@router.post("/files/batch-convert")
async def batch_convert_urls(
    image_urls: list[str] = Body(..., description="外部图片URL列表"),
    user: UserContext = Depends(get_current_user),
) -> Result:
    """批量转换外部图片 URL 为内部存储 URL —— 对应 Java FileUploadController.batchConvertUrls()。

    下载每个外部图片 → 上传到内部存储 → 返回新的内部 URL。
    前端在编辑器粘贴图片时调用此接口。

    Args:
        image_urls: 外部图片 URL 列表
        user: 当前登录用户上下文

    Returns:
        Result: { urlMappings, errorMappings, successCount, failureCount }
    """
    logger.info(f"批量图片转换请求: count={len(image_urls)}, user_id={user.user_id}")
    try:
        result = await DocumentService.batch_convert_urls(image_urls)
        logger.info(f"批量图片转换完成: 成功={result['successCount']}, 失败={result['failureCount']}")
        return Result.success(message="批量转换完成", data=result).model_dump()
    except Exception as e:
        logger.error(f"批量图片转换失败: error={e}")
        return Result.error(message=f"批量图片转换失败: {str(e)}").model_dump()
