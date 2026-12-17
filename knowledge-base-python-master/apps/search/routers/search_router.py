"""搜索路由 - 对应 Java SearchController 端点。

提供全文搜索相关的 HTTP API 端点，包括：
- POST /search: 全文搜索（支持多维度过滤）
- POST /search/advanced: 高级搜索（多条件组合过滤）
- GET /search/suggest: 搜索建议（自动补全）
- GET /search/hot: 热门搜索关键词（Redis ZSET 来源）
- GET /search/hot/from-history: 热门搜索关键词（基于搜索历史统计）
- GET /search/history: 用户搜索历史查询
- DELETE /search/history: 清空搜索历史
- DELETE /search/history/{historyId}: 删除单条搜索历史记录
- POST /search/index/rebuild: 重建 ES 索引（管理操作）
- POST /search/index/document: 索引单篇文档
- DELETE /search/index/document/{document_id}: 从 ES 索引中移除文档

认证策略：
- 所有端点均使用 get_optional_user（可选认证），未登录用户也可访问
- 搜索历史接口和索引管理接口在 service 层进行权限控制

对应 Java 类: com.enterprise.kb.search.controller.SearchController
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query, Body, Path
from loguru import logger

from common.result import Result, ResultCode
from common.deps import get_current_user, get_optional_user, UserContext
from common.exceptions import BusinessException
from apps.search.schemas.search import SearchRequest
from apps.search.services.search_service import SearchService

# 创建路由实例，标签用于 Swagger/OpenAPI 文档分组
router = APIRouter(tags=["Search"])


# ---------------------------------------------------------------------------
# POST /search  - 全文搜索
# ---------------------------------------------------------------------------

@router.post("")
async def fulltext_search(
    req: SearchRequest,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """全文搜索：跨文档、文件和用户的全方位搜索。

    这是搜索模块的主入口，支持以下搜索维度：
    - 全部搜索（默认）：搜索文档标题、内容、摘要、标签
    - 文档搜索：仅搜索文档类型（document_type=1）
    - 文件搜索：仅搜索文件类型（document_type=2）
    - 用户搜索：主匹配作者名称

    Args:
        req: 搜索请求体（关键词、搜索类型、分页、过滤、排序参数）
        user: 可选认证用户上下文，未登录用户仅可使用基础搜索功能

    Returns:
        Result: 统一响应格式
            - 成功: data 包含 PageResult 对象（records, total, current, size）
            - 失败: message 包含错误信息
    """
    try:
        logger.info(
            f"全文搜索请求: keyword='{req.keyword}', type={req.search_type}, "
            f"user_id={user.user_id}, page={req.current}/{req.size}"
        )
        # 混合智能搜索 vs 关键词搜索
        if req.searchMode == "hybrid":
            page = await SearchService.searchHybrid(req, user_id=user.user_id)
        else:
            page = await SearchService.search(req, user_id=user.user_id)
        logger.info(
            f"全文搜索成功: keyword='{req.keyword}', total={page.total}, "
            f"records={len(page.records)}"
        )
        return Result.success(data=page.model_dump()).model_dump()
    except Exception as e:
        logger.error(f"全文搜索异常: keyword='{req.keyword}', error={e}")
        return Result.error(message=f"搜索失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# POST /search/advanced  - 高级搜索（多条件组合过滤）
# ---------------------------------------------------------------------------

@router.post("/advanced")
async def advanced_search(
    keyword: str = Body(default=""),
    search_type: str = Body(default="all"),
    current: int = Body(default=1, ge=1),
    size: int = Body(default=10, ge=1, le=100),
    category_id: Optional[int] = Body(default=None),
    tags: Optional[list[str]] = Body(default=None),
    author_name: Optional[str] = Body(default=None),
    date_from: Optional[str] = Body(default=None),
    date_to: Optional[str] = Body(default=None),
    sort_field: Optional[str] = Body(default=None),
    sort_order: Optional[str] = Body(default=None),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """高级搜索：支持多维度条件组合过滤。

    相比基础搜索，高级搜索提供更多过滤选项：
    - 多标签 AND 联合过滤
    - 作者名称匹配
    - 日期范围过滤（创建时间）
    - ES bool query 的 must + filter 组合

    Args:
        keyword: 搜索关键词（默认空字符串，可查全部）
        search_type: 搜索类型 all/document/file
        current: 当前页码（从1开始）
        size: 每页大小（1-100）
        category_id: 分类ID过滤
        tags: 标签列表（AND 逻辑，需同时满足）
        author_name: 作者名称过滤
        date_from: 创建时间范围起始
        date_to: 创建时间范围结束
        sort_field: 排序字段名
        sort_order: 排序方向 asc/desc
        user: 可选认证用户上下文

    Returns:
        Result: 统一响应格式，data 包含分页搜索结果
    """
    try:
        logger.info(
            f"高级搜索请求: keyword='{keyword}', type={search_type}, "
            f"category={category_id}, tags={tags}, author={author_name}, "
            f"date=[{date_from}, {date_to}], page={current}/{size}"
        )
        page = await SearchService.advanced_search(
            keyword=keyword,
            search_type=search_type,
            current=current,
            size=size,
            category_id=category_id,
            tags=tags,
            author_name=author_name,
            date_from=date_from,
            date_to=date_to,
            sort_field=sort_field,
            sort_order=sort_order,
        )
        logger.info(
            f"高级搜索成功: keyword='{keyword}', total={page.total}, "
            f"records={len(page.records)}"
        )
        return Result.success(data=page.model_dump()).model_dump()
    except Exception as e:
        logger.error(f"高级搜索异常: keyword='{keyword}', error={e}")
        return Result.error(message=f"高级搜索失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# GET /search/suggest  - 搜索建议（自动补全）
# ---------------------------------------------------------------------------

@router.get("/suggest")
async def search_suggest(
    keyword: str = Query(..., min_length=1, description="搜索前缀，即用户已输入的部分关键词"),
    size: int = Query(default=8, ge=1, le=50),
) -> Result:
    """获取搜索建议（自动补全/Autocomplete）。

    根据用户输入的关键词返回候选词列表。
    数据来源优先级：
    1. ES Completion Suggester（最优先）
    2. Redis 热门关键词（ZSET 前缀匹配）
    3. MySQL 搜索历史（前缀匹配 + 聚合排序）

    与 Java SearchController 一致，返回 String[] 数组。

    Args:
        keyword: 用户已输入的关键词（至少1个字符）
        size: 返回的建议数量（1-50，默认8）

    Returns:
        Result: 统一响应格式
            - data: 建议关键词字符串列表，按相关性排序
    """
    try:
        logger.info(f"搜索建议请求: keyword='{keyword}', size={size}")
        vo = await SearchService.suggest(prefix=keyword, size=size)
        logger.info(f"搜索建议完成: keyword='{keyword}', 返回 {len(vo.suggestions)} 条建议")
        return Result.success(data=vo.suggestions).model_dump()
    except Exception as e:
        logger.error(f"搜索建议异常: keyword='{keyword}', error={e}")
        return Result.error(message=f"获取搜索建议失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# GET /search/hot  - 热门搜索（Redis 来源）
# ---------------------------------------------------------------------------

@router.get("/hot")
async def hot_searches(
    limit: int = Query(default=20, ge=1, le=50),
) -> Result:
    """获取热门搜索关键词。

    数据来源：Redis ZSET（基于搜索计数实时排序）。
    当 Redis 不可用时回退到 MySQL 搜索历史聚合统计。

    Args:
        limit: 返回的热门关键词数量（1-50，默认20）

    Returns:
        Result: 统一响应格式
            - data: HotSearchVO 列表（keyword + count），按搜索次数降序排列
    """
    try:
        logger.info(f"热门搜索请求: limit={limit}")
        hot_list = await SearchService.hot_searches(limit=limit)
        logger.info(f"热门搜索完成: 返回 {len(hot_list)} 条")
        return Result.success(data=[h.keyword for h in hot_list]).model_dump()
    except Exception as e:
        logger.error(f"热门搜索异常: error={e}")
        # 热门搜索失败不影响页面展示，返回空列表
        return Result.success(data=[]).model_dump()


# ---------------------------------------------------------------------------
# GET /search/hot/from-history  - 热门搜索（基于搜索历史统计）
# ---------------------------------------------------------------------------

@router.get("/hot/from-history")
async def hot_searches_from_history(
    limit: int = Query(default=20, ge=1, le=50, description="返回的热门关键词数量"),
) -> Result:
    """获取基于搜索历史统计的热门搜索关键词。

    与 /search/hot 接口的区别：
    - /search/hot: 从 Redis ZSET 获取实时热度（每次搜索 zIncrBy +1）
    - /search/hot/from-history: 从 MySQL 搜索历史表聚合统计
      （SELECT keyword, COUNT(*) GROUP BY keyword ORDER BY count DESC）

    此接口直接查询搜索历史表进行 COUNT 聚合，反映的是历史累积搜索次数，
    而非 Redis 中带有时间衰减的实时热度。

    对应 Java 接口: GET /search/hot/from-history

    Args:
        limit: 返回的热门关键词数量（1-50，默认20）

    Returns:
        Result: 统一响应格式
            - data: HotSearchVO 列表（keyword + count），按搜索次数降序排列
    """
    try:
        logger.info(f"从搜索历史统计热门搜索请求: limit={limit}")
        hot_list = await SearchService.hot_searches_from_history(limit=limit)
        logger.info(
            f"从搜索历史统计热门搜索完成: 返回 {len(hot_list)} 条，limit={limit}"
        )
        return Result.success(data=[h.keyword for h in hot_list]).model_dump()
    except Exception as e:
        logger.error(f"从搜索历史统计热门搜索异常: error={e}")
        return Result.success(data=[]).model_dump()


# ---------------------------------------------------------------------------
# GET /search/history  - 用户搜索历史查询
# ---------------------------------------------------------------------------

@router.get("/history")
async def search_history(
    limit: int = Query(default=20, ge=1, le=50),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取当前用户的搜索历史记录。

    按创建时间降序排列，返回最近的历史记录。
    仅返回未被软删除的记录（deleted=0）。

    Args:
        limit: 返回的记录数量上限（1-50，默认20）
        user: 当前认证用户上下文（必须登录）

    Returns:
        Result: 统一响应格式
            - data: 搜索历史记录列表，每条包含 id, keyword, search_type,
                    result_count, created_at 字段
    """
    try:
        logger.info(f"查询搜索历史: user_id={user.user_id}, limit={limit}")
        history = await SearchService.get_history(user.user_id, limit=limit)
        logger.info(f"搜索历史查询完成: user_id={user.user_id}, 返回 {len(history)} 条")
        return Result.success(data=history).model_dump()
    except Exception as e:
        logger.error(f"查询搜索历史异常: user_id={user.user_id}, error={e}")
        return Result.error(message=f"获取搜索历史失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# DELETE /search/history  - 清空搜索历史（软删除所有记录）
# ---------------------------------------------------------------------------

@router.delete("/history")
async def clear_search_history(
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """清空当前用户的所有搜索历史记录（软删除）。

    将所有搜索历史记录的 deleted 字段设置为 1，保留数据用于后台分析。
    此操作不可撤销，前端应弹出确认对话框。

    对应 Java 接口: DELETE /search/history

    Args:
        user: 当前认证用户上下文（必须登录）

    Returns:
        Result: 统一响应格式
            - 成功: message="搜索历史已清空"
            - 失败: message 包含错误信息
    """
    try:
        logger.info(f"清空搜索历史: user_id={user.user_id}")
        ok = await SearchService.clear_history(user.user_id)
        if ok:
            logger.info(f"搜索历史清空成功: user_id={user.user_id}")
            return Result.success(message="搜索历史已清空").model_dump()
        else:
            logger.warning(f"搜索历史清空失败: user_id={user.user_id}")
            return Result.error(message="清空搜索历史失败").model_dump()
    except Exception as e:
        logger.error(f"清空搜索历史异常: user_id={user.user_id}, error={e}")
        return Result.error(message=f"清空搜索历史失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# DELETE /search/history/{historyId}  - 删除单条搜索历史记录
# ---------------------------------------------------------------------------

@router.delete("/history/{historyId}")
async def delete_single_history(
    historyId: int = Path(..., description="搜索历史记录ID"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """删除单条搜索历史记录。

    与清空接口的区别：
    - DELETE /search/history: 清空当前用户所有历史记录
    - DELETE /search/history/{historyId}: 仅删除指定的一条记录

    权限验证：
    - 仅允许删除当前用户自己的历史记录
    - 记录不存在或不属于当前用户时返回失败

    对应 Java 接口: DELETE /search/history/{historyId}

    Args:
        historyId: 要删除的搜索历史记录ID
        user: 当前认证用户上下文（必须登录）

    Returns:
        Result: 统一响应格式
            - 成功: message="搜索历史已删除"
            - 失败: message 包含错误信息（如"记录不存在"）
    """
    try:
        logger.info(
            f"删除单条搜索历史: history_id={historyId}, user_id={user.user_id}"
        )
        ok = await SearchService.delete_history_item(historyId, user.user_id)
        if ok:
            logger.info(f"搜索历史删除成功: history_id={historyId}, user_id={user.user_id}")
            return Result.success(message="搜索历史已删除").model_dump()
        else:
            logger.warning(
                f"搜索历史删除失败: 记录不存在或不属于当前用户, "
                f"history_id={historyId}, user_id={user.user_id}"
            )
            return Result.error(message="搜索历史记录不存在或无权操作").model_dump()
    except Exception as e:
        logger.error(f"删除搜索历史异常: history_id={historyId}, user_id={user.user_id}, error={e}")
        return Result.error(message=f"删除搜索历史失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# POST /search/index/rebuild  - 重建 ES 索引（管理操作）
# ---------------------------------------------------------------------------

@router.post("/index/rebuild")
async def rebuild_index(
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """重建整个 Elasticsearch 索引。

    从数据库中读取所有已发布文档并重新索引到 ES。
    这是一个管理操作，建议在低峰期执行。

    操作步骤：
    1. 删除现有索引
    2. 创建新索引（含中文分词配置）
    3. 读取所有已发布文档
    4. 逐条索引到 ES
    5. 刷新索引使数据可搜索

    对应 Java 接口: POST /search/index/rebuild

    Args:
        user: 当前认证用户上下文（必须登录）

    Returns:
        Result: 统一响应格式
            - data: indexed（成功数）, errors（失败数）, total（总数）
    """
    try:
        logger.info(f"重建 ES 索引请求: user_id={user.user_id}")
        stats = await SearchService.rebuild_index()
        logger.info(
            f"ES 索引重建完成: user_id={user.user_id}, "
            f"total={stats['total']}, indexed={stats['indexed']}, errors={stats['errors']}"
        )
        return Result.success(message="索引重建完成", data=stats).model_dump()
    except Exception as e:
        logger.error(f"重建 ES 索引异常: user_id={user.user_id}, error={e}")
        return Result.error(message=f"索引重建失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# POST /search/index/document  - 索引单篇文档
# ---------------------------------------------------------------------------

@router.post("/index/document")
async def index_single_document(
    document_id: int = Body(..., embed=True),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """索引单篇文档到 Elasticsearch。

    用于文档创建、更新或手动同步场景。
    与重建索引不同，此接口仅处理指定的一篇文档。

    对应 Java 接口: POST /search/index/document

    Args:
        document_id: 要索引的文档ID
        user: 当前认证用户上下文（必须登录）

    Returns:
        Result: 统一响应格式
            - 成功: message 包含成功信息
            - 失败: message 包含失败原因
    """
    try:
        logger.info(f"索引单篇文档: document_id={document_id}, user_id={user.user_id}")
        ok = await SearchService.index_document(document_id)
        if ok:
            logger.info(f"文档索引成功: document_id={document_id}")
            return Result.success(message=f"文档 {document_id} 索引成功").model_dump()
        else:
            logger.warning(f"文档索引失败: document_id={document_id}")
            return Result.error(message=f"文档 {document_id} 索引失败").model_dump()
    except Exception as e:
        logger.error(f"索引单篇文档异常: document_id={document_id}, error={e}")
        return Result.error(message=f"文档索引失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# DELETE /search/index/document/{document_id}  - 从 ES 中移除文档索引
# ---------------------------------------------------------------------------

@router.delete("/index/document/{document_id}")
async def remove_from_index(
    document_id: int = Path(..., description="要移除的文档ID"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """从 Elasticsearch 索引中移除一篇文档。

    当文档被删除、下架或需要从搜索结果中隐藏时调用。
    移除后该文档不再出现在搜索结果中。

    对应 Java 接口: DELETE /search/index/document/{document_id}

    Args:
        document_id: 要移除的文档ID
        user: 当前认证用户上下文（必须登录）

    Returns:
        Result: 统一响应格式
            - 成功: message 包含成功信息
            - 失败: message 包含失败原因
    """
    try:
        logger.info(f"从 ES 移除文档索引: document_id={document_id}, user_id={user.user_id}")
        await SearchService.delete_document(document_id)
        logger.info(f"文档已从 ES 索引移除: document_id={document_id}")
        return Result.success(message=f"已从索引中移除文档 {document_id}").model_dump()
    except Exception as e:
        logger.error(f"从 ES 移除文档索引异常: document_id={document_id}, error={e}")
        return Result.error(message=f"移除索引失败: {str(e)}").model_dump()
