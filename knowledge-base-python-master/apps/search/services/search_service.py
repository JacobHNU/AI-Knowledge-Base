"""搜索服务 - 对应 Java SearchService，处理 Elasticsearch 全文搜索查询。

该服务是搜索模块的核心业务逻辑层，负责协调 Elasticsearch、MySQL 和 Redis
三种数据源之间的查询与回退逻辑。

主要功能：
- 多维度全文搜索（全部/文档/文件/用户）
- 高级搜索（多条件组合过滤）
- 搜索建议/自动补全（基于 Completion Suggester、Redis、MySQL 三级回退）
- 热门搜索关键词（Redis ZSET + MySQL 聚合查询 二级回退）
- 热门搜索关键词（基于搜索历史统计）
- 搜索历史管理（保存、查询、删除、清空）
- ES 索引管理（重建、单文档索引、删除）

架构设计：
- 搜索主链路: ES 查询 -> 失败回退 MySQL LIKE 查询
- 搜索建议链路: ES Completion -> Redis 热门关键词 -> MySQL LIKE
- 热门关键词链路: Redis ZSET (zincrby) -> MySQL 聚合查询回退
- 搜索历史双写: MySQL 持久化 + Redis 热度计数

使用示例：
    result = await SearchService.search(SearchRequest(keyword="Python"), user_id=1)
    hot = await SearchService.hot_searches_from_history(limit=10)
"""

from typing import Optional

from sqlalchemy import select, func, text, and_, desc
from loguru import logger

from common.database import db_manager
from common.redis import get_redis
from common.constants import Constants
from common.result import PageResult
from common.serializer import model_to_dict
from apps.search.models import SearchHistory
from apps.search.schemas.search import SearchRequest, SearchResultItem, ChunkResult, SearchSuggestVO, HotSearchVO
from apps.search.es_client import get_es_client, ensure_index_exists


# ES 索引名称常量
ES_INDEX = "kb_documents"


def _es_date(value) -> str | None:
    """将 datetime 序列化为 ES date 字段可解析的 ISO 格式。

    MySQL datetime 的 str() 形如 '2026-01-01 10:00:00'（空格分隔），
    ES strict_date_optional_time 要求 'T' 分隔，否则写入 400。
    """
    if value is None:
        return None
    return str(value).replace(" ", "T")


class SearchService:
    """全文搜索服务，基于 Elasticsearch 实现全文检索。

    采用静态方法设计，不维护实例状态，所有方法可直接调用。
    每个方法内部独立管理数据库会话和 ES 连接生命周期。
    """

    # ------------------------------------------------------------------
    # 全文搜索（主入口）
    # ------------------------------------------------------------------

    @staticmethod
    async def search(req: SearchRequest, user_id: int = 0) -> PageResult[SearchResultItem]:
        """执行 ES 全文搜索并返回分页结果。

        根据 search_type 参数构建不同的 ES 查询策略：
        - all: 综合搜索，匹配 title/content/summary/tags
        - document: 文档搜索，过滤 document_type=1
        - file: 文件搜索，过滤 document_type=2
        - user: 用户搜索，主匹配 author_name

        搜索流程：
        1. 构建 multi_match 查询，设置字段权重（title^3 最高优先级）
        2. 应用分类、标签过滤条件
        3. 应用自定义排序或按相关性评分排序
        4. 应用高亮配置（<em> 标签包裹匹配片段）
        5. 认证用户自动保存搜索历史

        Args:
            req: 搜索请求参数（关键词、类型、分页、过滤、排序）
            user_id: 当前用户ID，0 表示未认证用户，不保存历史

        Returns:
            PageResult[SearchResultItem]: 分页搜索结果，包含总数、当前页、记录列表

        异常处理：
            ES 查询失败时自动回退到 MySQL LIKE 查询（_db_search）
            搜索历史保存失败不影响搜索结果返回
        """
        try:
            es = await get_es_client()
            await ensure_index_exists(ES_INDEX)

            logger.info(
                f"开始 ES 全文搜索: keyword='{req.keyword}', type={req.search_type}, "
                f"page={req.current}, size={req.size}, user_id={user_id}"
            )

            # 构建 ES bool 查询的 must 条件列表
            must_clauses = []
            query_body = {
                "bool": {
                    "must": must_clauses,
                }
            }

            # 根据搜索类型构建不同的 multi_match 查询
            # title 字段权重为 3，content 和 summary 权重为 2，tag 权重为 1
            if req.search_type == "all" or not req.search_type:
                must_clauses.append({
                    "multi_match": {
                        "query": req.keyword,
                        "fields": ["title^3", "content^2", "summary^2", "tags"],
                        "type": "best_fields",
                    }
                })
            elif req.search_type == "document":
                must_clauses.append({
                    "multi_match": {
                        "query": req.keyword,
                        "fields": ["title^3", "content^2", "summary", "tags"],
                    }
                })
                # 过滤：仅文档类型 (document_type=1)
                must_clauses.append({"term": {"document_type": 1}})
            elif req.search_type == "file":
                must_clauses.append({
                    "multi_match": {
                        "query": req.keyword,
                        "fields": ["title^3", "content^2"],
                    }
                })
                # 过滤：仅文件类型 (document_type=2)
                must_clauses.append({"term": {"document_type": 2}})
            elif req.search_type == "user":
                must_clauses.append({
                    "multi_match": {
                        "query": req.keyword,
                        "fields": ["author_name^2", "title", "summary", "content"],
                    }
                })
            else:
                # 未知类型时按默认全部搜索处理
                must_clauses.append({
                    "multi_match": {
                        "query": req.keyword,
                        "fields": ["title^3", "content^2", "summary^2"],
                    }
                })

            # 分类过滤：精确匹配 category_id
            if req.category_id is not None:
                must_clauses.append({"term": {"category_id": req.category_id}})

            # 标签过滤：匹配文档标签（使用 tagIds 列表过滤）
            if req.tagIds:
                for tid in req.tagIds:
                    must_clauses.append({"term": {"tags": str(tid)}})

            # 仅搜索已发布文档 (status=1)
            must_clauses.append({"term": {"status": 1}})

            # 排序策略：
            # - 默认按相关性评分 _score 降序
            # - 用户指定 sort_field 时，按该字段排序（如有冲突则评分其次）
            sort_definition = [{"_score": {"order": "desc"}}]
            if req.sort_field:
                order = "desc" if req.sort_order == "desc" else "asc"
                sort_definition = [{req.sort_field: {"order": order}}, {"_score": {"order": "desc"}}]

            # 计算分页偏移量
            from_offset = (req.current - 1) * req.size

            # 构建 ES 搜索请求体
            body = {
                "from": from_offset,
                "size": req.size,
                # 即使按字段排序也要计算 _score，否则 score 为 null、前端相关度显示 0%
                "track_scores": True,
                "query": query_body,
                "sort": sort_definition,
                "highlight": {
                    "fields": {
                        "title": {"number_of_fragments": 0},
                        "content": {"fragment_size": 150, "number_of_fragments": 3},
                        "summary": {"fragment_size": 150, "number_of_fragments": 1},
                    },
                    "pre_tags": ["<em>"],
                    "post_tags": ["</em>"],
                },
            }

            # 执行 ES 搜索
            response = await es.search(index=ES_INDEX, body=body)
            total = response["hits"]["total"]["value"]
            hits = response["hits"]["hits"]

            logger.info(f"ES 搜索完成: keyword='{req.keyword}', total={total}, returned={len(hits)}")

            # 索引为空/未重建时 ES 不会报错，只会返回 0 命中；
            # 此时回退到数据库搜索，避免「明明有数据却搜不到」
            if total == 0:
                logger.warning(
                    f"ES 索引无命中（索引可能为空或未重建），回退 MySQL 搜索: "
                    f"keyword='{req.keyword}'"
                )
                return await SearchService._db_search(req)

            # 解析搜索结果，提取高亮片段
            records: list[SearchResultItem] = []
            for hit in hits:
                src = hit["_source"]
                highlights = hit.get("highlight", {})

                # 构建高亮内容列表
                highlight_list = []
                if "content" in highlights:
                    highlight_list = highlights["content"]
                elif "summary" in highlights:
                    highlight_list = highlights["summary"]

                # 解析 tags 字段（ES 中为逗号分隔字符串）
                tags_raw = src.get("tags", "")
                tag_list = [t.strip() for t in tags_raw.split(",") if t.strip()] if tags_raw else None

                records.append(SearchResultItem(
                    id=src.get("id"),
                    title=highlights.get("title", [src.get("title", "")])[0] if "title" in highlights else src.get("title", ""),
                    summary=highlights.get("summary", [src.get("summary", "")])[0] if "summary" in highlights else src.get("summary"),
                    highlights=highlight_list if highlight_list else None,
                    categoryName=src.get("category_name"),
                    creatorName=src.get("author_name"),
                    tagNames=tag_list if tag_list else None,
                    viewCount=src.get("view_count"),
                    likeCount=src.get("like_count"),
                    commentCount=src.get("comment_count"),
                    publishAt=src.get("created_at") or src.get("publish_at"),
                    score=hit["_score"] if "_score" in hit else None,
                ))

            # 关联度归一化到 0~1：前端按「分数×100%」展示，
            # 而 ES 原始 BM25 分值通常远大于 1（否则会显示成几百%）
            max_score = max((r.score or 0.0) for r in records) if records else 0.0
            if max_score > 0:
                for r in records:
                    r.score = round((r.score or 0.0) / max_score, 4)

            # 保存搜索历史（仅认证用户）
            if user_id > 0:
                await SearchService._save_history(user_id, req.keyword, req.search_type, total)

            return PageResult.of(req.current, req.size, total, records)

        except Exception as e:
            logger.error(f"ES 搜索失败，回退到 MySQL LIKE 查询: keyword='{req.keyword}', error={e}")
            # ES 不可用时回退到数据库搜索
            return await SearchService._db_search(req)

    # ------------------------------------------------------------------
    # 混合智能搜索（BM25 + kNN 向量 + RRF 融合 + LLM 重排序）
    # ------------------------------------------------------------------

    @staticmethod
    async def searchHybrid(req: SearchRequest, user_id: int = 0) -> PageResult[SearchResultItem]:
        """混合智能搜索 — 对应 Java SearchServiceImpl.searchHybrid()。

        通过调用 RAG 服务的 retrieve() 获取 chunk 级别检索结果，
        按 documentId 聚合为文档级别结果，应用客户端关键字高亮，
        并从 kb_documents ES 索引补充文档元数据。

        失败时自动回退到关键词搜索。

        Args:
            req: 搜索请求参数（searchMode="hybrid"）
            user_id: 当前用户 ID

        Returns:
            PageResult[SearchResultItem]: 分页搜索结果（含 chunk 明细）
        """
        logger.info(
            f"混合智能搜索: keyword='{req.keyword}', topK={req.topK}, "
            f"enableRerank={req.enableRerank}"
        )

        try:
            # 1. 调用 RAG 检索管道
            from apps.ai.rag.rag_retrieval_service import retrieve

            rag_results = await retrieve(
                query=req.keyword,
                top_k=req.topK,
                enable_rerank=req.enableRerank,
            )

            if not rag_results:
                # RAG 索引（kb_ai_chunks）为空或未重建时，不要直接返回空，
                # 回退到关键词搜索（ES → MySQL），保证有数据时仍能搜到
                logger.warning(
                    f"RAG 检索无结果（kb_ai_chunks 可能为空或未重建），"
                    f"回退关键词搜索: keyword='{req.keyword}'"
                )
                return await SearchService.search(req, user_id=user_id)

            # 2. 按 documentId 聚合 chunk 为文档级结果
            from collections import OrderedDict

            doc_map: OrderedDict = OrderedDict()
            standalone_results: list[SearchResultItem] = []

            for item in rag_results:
                doc_id = item.get("document_id")
                chunk = ChunkResult(
                    chunkId=item.get("chunk_id"),
                    content=item.get("content"),
                    heading=item.get("heading"),
                    score=item.get("score"),
                    bm25Score=item.get("bm25_score"),
                    vectorScore=item.get("vector_score"),
                )

                if doc_id is None:
                    # 无 documentId 的 chunk：独立展示
                    title = item.get("document_title") or item.get("heading") or "未命名文档"
                    content = item.get("content", "")
                    vo = SearchResultItem(
                        title=title,
                        summary=content[:200] + "..." if len(content) > 200 else content,
                        score=float(chunk.score) if chunk.score else None,
                        bm25Score=chunk.bm25Score,
                        vectorScore=chunk.vectorScore,
                        chunks=[chunk],
                    )
                    standalone_results.append(vo)
                    continue

                # 有 documentId：按 docId 聚合
                doc_id_str = str(doc_id)
                if doc_id_str in doc_map:
                    existing = doc_map[doc_id_str]
                    if existing.chunks is not None:
                        existing.chunks.append(chunk)
                else:
                    content = item.get("content", "")
                    doc_map[doc_id_str] = SearchResultItem(
                        id=int(doc_id),
                        title=item.get("document_title"),
                        summary=content[:200] + "..." if len(content) > 200 else content,
                        publishAt=SearchService._format_publish_time(item.get("publish_time")),
                        score=float(chunk.score) if chunk.score else None,
                        bm25Score=chunk.bm25Score,
                        vectorScore=chunk.vectorScore,
                        chunks=[chunk],
                    )

            records = list(doc_map.values()) + standalone_results

            # 3. 对混合搜索结果做客户端关键字高亮
            if req.keyword:
                for vo in records:
                    vo.title = SearchService._highlight_simple(vo.title, req.keyword)
                    vo.summary = SearchService._highlight_simple(vo.summary, req.keyword)
                    if vo.chunks:
                        for ch in vo.chunks:
                            if ch.content:
                                ch.content = SearchService._highlight_simple(ch.content, req.keyword)

            # 4. 从 kb_documents ES 索引补充文档元数据
            await SearchService._enrich_document_metadata(records)

            # 关联度归一化到 0~1（前端按百分比展示；RRF 原始分通常在 0.02~0.05 之间，
            # 直接展示会得到 2%~5% 这种没有意义的数字）
            max_score = max((r.score or 0.0) for r in records) if records else 0.0
            if max_score > 0:
                for r in records:
                    r.score = round((r.score or 0.0) / max_score, 4)

            total = len(records)
            logger.info(
                f"混合智能搜索完成: {len(records)} 个文档 "
                f"({len(doc_map)} 聚合, {len(standalone_results)} 独立), "
                f"{len(rag_results)} chunks"
            )

            return PageResult.of(req.current, req.size, total, records)

        except Exception as e:
            logger.error(f"混合智能搜索失败，回退到关键词搜索: {e}")
            return await SearchService.search(req, user_id=user_id)

    @staticmethod
    def _db_relevance(
        title: str, summary: str, tags: str, content: str, keyword: str
    ) -> float:
        """MySQL 回退搜索的简化相关度（0~1），用于前端相关度徽标显示。

        按命中位置给分：标题 > 摘要 > 标签 > 正文。
        （ES 路径使用归一化后的 BM25 分值，两者都是 0~1，前端统一按百分比展示。）
        """
        if not keyword:
            return 0.5
        kw = keyword.lower()
        if title and kw in title.lower():
            return 0.95
        if summary and kw in summary.lower():
            return 0.75
        if tags and kw in tags.lower():
            return 0.7
        if content and kw in content.lower():
            return 0.55
        return 0.5

    @staticmethod
    def _highlight_simple(text: str, keyword: str) -> str:
        """简单关键字高亮 — 用 <em> 标签包裹匹配文本（大小写不敏感）。

        对应 Java SearchServiceImpl.highlightSimple()。

        Args:
            text: 原始文本
            keyword: 搜索关键字

        Returns:
            str: 高亮后的 HTML 文本
        """
        if not text or not keyword:
            return text or ""
        import re as _re
        escaped = _re.escape(keyword)
        return _re.sub(f"(?i){escaped}", r"<em>\g<0></em>", text)

    @staticmethod
    async def _enrich_document_metadata(records: list[SearchResultItem]) -> None:
        """从 kb_documents ES 索引批量补充文档元数据。

        混合搜索返回的 chunk 级结果缺少分类、作者、浏览数等元数据，
        通过文档 ID 批量查询 ES 索引补齐。

        对应 Java SearchServiceImpl.enrichDocumentMetadata()。

        Args:
            records: 待补充的搜索结果列表（原地修改）
        """
        if not records:
            return

        ids = [str(r.id) for r in records if r.id is not None]
        if not ids:
            return

        try:
            es = await get_es_client()
            response = await es.search(
                index=ES_INDEX,
                body={
                    "query": {"terms": {"_id": ids}},
                    "size": len(ids),
                },
            )

            doc_index_map = {}
            for hit in response.get("hits", {}).get("hits", []):
                doc_index_map[hit["_id"]] = hit["_source"]

            for vo in records:
                if vo.id is None:
                    continue
                doc = doc_index_map.get(str(vo.id))
                if doc is None:
                    continue

                # 只在字段为空时补充
                if not vo.summary:
                    vo.summary = doc.get("summary")
                if not vo.publishAt:
                    vo.publishAt = (
                        doc.get("created_at") or doc.get("publish_at")
                    )
                if not vo.categoryName:
                    vo.categoryName = doc.get("category_name")
                if not vo.creatorName:
                    vo.creatorName = doc.get("author_name")
                if vo.viewCount is None:
                    vo.viewCount = doc.get("view_count")
                if vo.likeCount is None:
                    vo.likeCount = doc.get("like_count")
                if vo.commentCount is None:
                    vo.commentCount = doc.get("comment_count")
                if not vo.tagNames:
                    tags_raw = doc.get("tags", "")
                    if tags_raw:
                        vo.tagNames = [t.strip() for t in str(tags_raw).split(",") if t.strip()]
        except Exception as e:
            logger.warning(f"补充文档元数据失败: {e}")

    @staticmethod
    def _format_publish_time(time_str: str) -> str:
        """格式化发布时间: "2026-05-28T15:49:51" → "2026-05-28 15:49:51"

        对应 Java SearchServiceImpl.formatPublishTime()。
        """
        if not time_str:
            return None
        if "." in time_str:
            time_str = time_str.split(".")[0]
        return time_str.replace("T", " ")    # ------------------------------------------------------------------
    # 数据库回退搜索
    # ------------------------------------------------------------------

    @staticmethod
    async def _db_search(req: SearchRequest) -> PageResult[SearchResultItem]:
        """ES 不可用时的回退搜索，使用 MySQL LIKE 查询。

        当 Elasticsearch 服务不可达或查询出错时，切换到此方法确保搜索功能可用。
        LIKE 查询在中文搜索场景下精确度和性能不如 IK 分词器，但能提供基本的搜索能力。

        使用的数据库: document（跨库查询 kb_document 和 kb_category 表）

        Args:
            req: 搜索请求参数

        Returns:
            PageResult[SearchResultItem]: 分页搜索结果

        局限性：
            - 不支持中文分词，仅支持 LIKE 模糊匹配
            - 无相关性评分
            - 无高亮片段
            - 搜索质量明显低于 ES 全文搜索
        """
        from apps.document.models import Document, Category

        logger.warning("使用 MySQL LIKE 回退搜索")

        async with db_manager.get_session("document") as session:
            # 构建查询条件
            conditions = [Document.deleted == 0, Document.status == 1]

            if req.keyword:
                keyword_pattern = f"%{req.keyword}%"
                conditions.append(
                    (Document.title.like(keyword_pattern)) |
                    (Document.summary.like(keyword_pattern)) |
                    (Document.tags.like(keyword_pattern)) |
                    (Document.content.like(keyword_pattern))
                )

            if req.category_id is not None:
                conditions.append(Document.category_id == req.category_id)

            if req.search_type == "file":
                conditions.append(Document.document_type == 2)
            elif req.search_type == "document":
                conditions.append(Document.document_type == 1)

            # 统计总数
            count_stmt = select(func.count(Document.id)).where(and_(*conditions))
            total = (await session.execute(count_stmt)).scalar() or 0

            # 关联查询分类名称
            stmt = select(
                Document.id,
                Document.title,
                Document.summary,
                Document.tags,
                Document.author_name,
                Document.created_at,
                Category.category_name,
                Document.content,
            ).outerjoin(Category, Category.id == Document.category_id).where(and_(*conditions))

            # 应用排序
            if req.sort_field:
                order_func = desc if req.sort_order == "desc" else None
                col = getattr(Document, req.sort_field, None)
                if col is not None:
                    stmt = stmt.order_by(col.desc() if req.sort_order == "desc" else col.asc())
            else:
                stmt = stmt.order_by(Document.created_at.desc())

            stmt = stmt.offset((req.current - 1) * req.size).limit(req.size)
            result = await session.execute(stmt)
            rows = result.all()

            records: list[SearchResultItem] = []
            for row in rows:
                tags_raw = row[3] or ""
                tag_list = [t.strip() for t in tags_raw.split(",") if t.strip()] if tags_raw else None
                title = row[1] or ""
                summary = row[2] or ""
                content = row[7] or ""
                records.append(SearchResultItem(
                    id=row[0],
                    # 与 ES/混合搜索一致：用 <em> 包裹命中关键词（前端标题是 HTML 渲染，
                    # 无客户端兜底，必须由后端返回高亮标记）
                    title=SearchService._highlight_simple(title, req.keyword),
                    summary=SearchService._highlight_simple(summary, req.keyword),
                    tagNames=tag_list if tag_list else None,
                    creatorName=row[4],
                    publishAt=str(row[5]) if row[5] else None,
                    categoryName=row[6],
                    # 用简化相关度（0~1）填充 score，避免前端相关度徽标显示 0%
                    score=SearchService._db_relevance(
                        title, summary, tags_raw, content, req.keyword
                    ),
                ))

            logger.info(f"MySQL 回退搜索完成: total={total}, returned={len(records)}")
            return PageResult.of(req.current, req.size, total, records)

    # ------------------------------------------------------------------
    # 搜索建议（自动补全）
    # ------------------------------------------------------------------

    @staticmethod
    async def suggest(prefix: str, size: int = 10) -> SearchSuggestVO:
        """获取基于前缀的搜索建议（自动补全）。

        三级数据源回退策略：
        1. ES Completion Suggester: 基于 indexing 时的 suggest 字段，响应最快
        2. Redis 热门关键词: 从 ZSET 中获取按分数排序的热门关键词
        3. MySQL 搜索历史: 按聚合计数排序的前缀匹配历史关键词

        Args:
            prefix: 搜索前缀/部分关键词
            size: 返回的建议数量，默认10条

        Returns:
            SearchSuggestVO: 包含建议关键词列表的响应对象

        设计说明：
            - 三级回退确保在任何情况下都能返回一定的建议数据
            - 每级回退补全不足的建议数，不覆盖已有数据
            - 使用 set 逻辑去重保证建议列表唯一性
        """
        suggestions: list[str] = []

        # 第一级：尝试 ES Completion Suggester
        try:
            es = await get_es_client()
            logger.debug(f"使用 ES Completion Suggester 获取建议: prefix='{prefix}'")
            response = await es.search(
                index=ES_INDEX,
                body={
                    "suggest": {
                        "keyword_suggest": {
                            "prefix": prefix,
                            "completion": {
                                "field": "suggest",
                                "size": size,
                                "skip_duplicates": True,
                            },
                        }
                    }
                },
            )
            suggest_data = response.get("suggest", {}).get("keyword_suggest", [])
            if suggest_data:
                for option in suggest_data[0].get("options", []):
                    suggestions.append(option["text"])
            logger.debug(f"ES Completion Suggester 返回 {len(suggestions)} 条建议")
        except Exception as e:
            logger.warning(f"ES Completion Suggester 失败，回退到 Redis: prefix='{prefix}', error={e}")

        # 第二级：回退到 Redis 热门关键词（前缀匹配）
        if len(suggestions) < size:
            try:
                redis = await get_redis()
                hot_keys = await redis.zrevrange("search:hot_keywords", 0, size - 1)
                for key in hot_keys:
                    if key.startswith(prefix) and key not in suggestions:
                        suggestions.append(key)
                logger.debug(f"Redis 热门关键词补充 {len(suggestions)} 条建议")
            except Exception as e:
                logger.warning(f"Redis 搜索建议回退失败: prefix='{prefix}', error={e}")

        # 第三级：回退到 MySQL 搜索历史（前缀匹配 + 聚合去重）
        if len(suggestions) < size:
            try:
                async with db_manager.get_session("search") as session:
                    stmt = (
                        select(SearchHistory.keyword)
                        .where(SearchHistory.keyword.like(f"{prefix}%"))
                        .group_by(SearchHistory.keyword)
                        .order_by(func.count(SearchHistory.id).desc())
                        .limit(size - len(suggestions))
                    )
                    result = await session.execute(stmt)
                    for row in result:
                        kw = row[0]
                        if kw not in suggestions:
                            suggestions.append(kw)
                logger.debug(f"MySQL 搜索历史补充 {len(suggestions)} 条建议")
            except Exception as e:
                logger.warning(f"MySQL 搜索建议回退失败: prefix='{prefix}', error={e}")

        logger.info(f"搜索建议完成: prefix='{prefix}', 返回 {len(suggestions)} 条建议")
        return SearchSuggestVO(suggestions=suggestions[:size])

    # ------------------------------------------------------------------
    # 热门搜索
    # ------------------------------------------------------------------

    @staticmethod
    async def hot_searches(limit: int = 20) -> list[HotSearchVO]:
        """获取热门搜索关键词（基于 Redis ZSET 热度统计）。

        数据来源优先级：
        1. Redis ZSET > 2. MySQL 搜索历史聚合

        每次搜索时服务端会调用 zincrby 增加关键词分数，形成实时热度排行。

        Args:
            limit: 返回的热门关键词数量，默认20

        Returns:
            list[HotSearchVO]: 热门关键词列表，按搜索次数降序排列

        设计说明：
            - Redis 作为一级缓存，提供实时热度数据
            - MySQL 作为回退，保证 Redis 不可用时仍能返回数据
            - 搜索分数（关键词计数）由 _save_history 方法中的 zincrby 自动维护
        """
        hot_list: list[HotSearchVO] = []
        try:
            redis = await get_redis()
            results = await redis.zrevrange("search:hot_keywords", 0, limit - 1, withscores=True)
            for keyword, score in results:
                hot_list.append(HotSearchVO(keyword=keyword, count=int(score)))
            logger.info(f"从 Redis 获取热门搜索: {len(hot_list)} 条")
        except Exception as e:
            logger.warning(f"Redis 热门搜索获取失败，回退到 MySQL: error={e}")

        # 回退：从 MySQL 搜索历史聚合统计
        if not hot_list:
            try:
                async with db_manager.get_session("search") as session:
                    stmt = (
                        select(SearchHistory.keyword, func.count(SearchHistory.id).label("cnt"))
                        .group_by(SearchHistory.keyword)
                        .order_by(text("cnt DESC"))
                        .limit(limit)
                    )
                    result = await session.execute(stmt)
                    for row in result:
                        hot_list.append(HotSearchVO(keyword=row[0], count=row[1]))
                logger.info(f"从 MySQL 获取热门搜索（回退）: {len(hot_list)} 条")
            except Exception as e:
                logger.warning(f"MySQL 热门搜索回退失败: error={e}")

        return hot_list

    # ------------------------------------------------------------------
    # 热门搜索（基于搜索历史统计）
    # ------------------------------------------------------------------

    @staticmethod
    async def hot_searches_from_history(limit: int = 20) -> list[HotSearchVO]:
        """从搜索历史记录中统计热门搜索关键词。

        与 hot_searches() 的区别：
        - hot_searches() 优先使用 Redis ZSET（实时热度）
        - hot_searches_from_history() 直接查询 MySQL 搜索历史表进行聚合统计
        - 此方法返回的是历史数据中的聚合热度，而非实时 ZSET 数据

        聚合逻辑：
        - GROUP BY keyword: 按关键词分组
        - COUNT(id): 统计每个关键词的搜索次数
        - ORDER BY cnt DESC: 按次数降序排列

        Args:
            limit: 返回的热门关键词数量，默认20

        Returns:
            list[HotSearchVO]: 热门关键词列表，按搜索次数降序排列

        使用场景：
            - 前端页面加载时获取历史热门搜索词
            - 搜索建议的参考数据源
            - 搜索趋势分析
        """
        hot_list: list[HotSearchVO] = []
        try:
            async with db_manager.get_session("search") as session:
                stmt = (
                    select(
                        SearchHistory.keyword,
                        func.count(SearchHistory.id).label("cnt")
                    )
                    # SearchHistory 无 deleted 列
                    .group_by(SearchHistory.keyword)
                    .order_by(text("cnt DESC"))
                    .limit(limit)
                )
                result = await session.execute(stmt)
                for row in result:
                    hot_list.append(HotSearchVO(keyword=row[0], count=row[1]))
            logger.info(f"从搜索历史统计热门搜索: {len(hot_list)} 条，limit={limit}")
        except Exception as e:
            logger.error(f"从搜索历史统计热门搜索失败: error={e}")

        return hot_list

    # ------------------------------------------------------------------
    # 搜索历史管理
    # ------------------------------------------------------------------

    @staticmethod
    async def _save_history(user_id: int, keyword: str, search_type: str, result_count: int) -> None:
        """保存搜索历史记录（内部方法）。

        执行双写操作：
        1. MySQL 持久化: 插入 kb_search_history 表，用于历史查询和分析
        2. Redis 热度计数: zincrby 增加关键词分数，用于实时热门搜索

        Args:
            user_id: 用户ID
            keyword: 搜索关键词
            search_type: 搜索类型 (all/document/file/user)
            result_count: 搜索结果命中数

        异常处理：
            保存失败不影响搜索结果的正常返回
            Redis 热度更新失败不影响 MySQL 存储
        """
        try:
            # 写入 MySQL 搜索历史记录
            async with db_manager.get_session("search") as session:
                history = SearchHistory(
                    user_id=user_id,
                    keyword=keyword,
                    search_type=search_type,
                    result_count=result_count,
                )
                session.add(history)
                await session.flush()
                logger.debug(f"搜索历史已保存: user_id={user_id}, keyword='{keyword}'")

            # 更新 Redis 热门搜索关键词分数
            try:
                redis = await get_redis()
                await redis.zincrby("search:hot_keywords", 1, keyword)
                logger.debug(f"Redis 热门关键词分数已更新: keyword='{keyword}'")
            except Exception:
                pass
        except Exception as e:
            logger.warning(f"保存搜索历史失败: user_id={user_id}, keyword='{keyword}', error={e}")

    @staticmethod
    async def get_history(user_id: int, limit: int = 20) -> list[dict]:
        """获取指定用户的搜索历史记录。

        按创建时间降序排列，返回最近的历史记录。

        Args:
            user_id: 用户ID
            limit: 返回的记录数上限，默认20

        Returns:
            list[dict]: 搜索历史字典列表，每个字典包含 id, keyword, search_type,
                        result_count, created_at 字段

        注意事项：
            - SearchHistory 无 deleted 列，返回所有记录
            - 返回 JSON 友好格式（datetime 转为字符串）
        """
        try:
            async with db_manager.get_session("search") as session:
                stmt = (
                    select(SearchHistory)
                    # SearchHistory 无 deleted 列
                    .where(SearchHistory.user_id == user_id)
                    .order_by(SearchHistory.created_at.desc())
                    .limit(limit)
                )
                result = await session.execute(stmt)
                histories = result.scalars().all()

                logger.info(f"获取搜索历史: user_id={user_id}, 返回 {len(histories)} 条")
                return [model_to_dict(h) for h in histories]
        except Exception as e:
            logger.error(f"获取搜索历史失败: user_id={user_id}, error={e}")
            return []

    @staticmethod
    async def clear_history(user_id: int) -> bool:
        """清空指定用户的所有搜索历史记录（物理删除）。

        SearchHistory 无 deleted 列，因此直接物理删除。

        Args:
            user_id: 用户ID

        Returns:
            bool: True 表示清空成功，False 表示清空失败

        设计说明：
            - SearchHistory 模型无 deleted 列，采用物理删除
            - 此操作不会清除 Redis 中的热度数据
        """
        try:
            async with db_manager.get_session("search") as session:
                from sqlalchemy import delete
                # SearchHistory 无 deleted 列
                stmt = (
                    delete(SearchHistory)
                    .where(SearchHistory.user_id == user_id)
                )
                await session.execute(stmt)
                await session.flush()
            logger.info(f"搜索历史已清空: user_id={user_id}")
            return True
        except Exception as e:
            logger.error(f"清空搜索历史失败: user_id={user_id}, error={e}")
            return False

    @staticmethod
    async def delete_history_item(history_id: int, user_id: int) -> bool:
        """删除单条搜索历史记录（物理删除）。

        与 clear_history 不同，此方法仅删除指定的一条记录。
        同时验证该记录属于当前用户，防止越权操作。

        Args:
            history_id: 搜索历史记录ID
            user_id: 当前用户ID（用于权限验证）

        Returns:
            bool: True 表示删除成功，False 表示记录不存在或不属于当前用户

        设计说明：
            - 通过 user_id 验证确保用户只能删除自己的历史记录
            - SearchHistory 无 deleted 列，采用物理删除
            - 记录不存在或不属于当前用户时返回 False

        使用场景：
            - 用户删除单条不想要的搜索历史
            - 前端历史列表中的删除按钮
        """
        try:
            async with db_manager.get_session("search") as session:
                # 查找指定记录，同时验证所属用户
                # SearchHistory 无 deleted 列
                stmt = select(SearchHistory).where(
                    and_(
                        SearchHistory.id == history_id,
                        SearchHistory.user_id == user_id,
                    )
                )
                result = await session.execute(stmt)
                history = result.scalar_one_or_none()

                if history is None:
                    logger.warning(
                        f"删除搜索历史失败: 记录不存在或不属于当前用户, "
                        f"history_id={history_id}, user_id={user_id}"
                    )
                    return False

                # 物理删除
                await session.delete(history)
                await session.flush()
                logger.info(
                    f"搜索历史已删除: history_id={history_id}, "
                    f"user_id={user_id}"
                )
                return True
        except Exception as e:
            logger.error(f"删除搜索历史失败: history_id={history_id}, user_id={user_id}, error={e}")
            return False

    # ------------------------------------------------------------------
    # ES 索引管理
    # ------------------------------------------------------------------

    @staticmethod
    async def _resolve_document_content(content_id, mysql_content) -> str:
        """解析文档正文用于索引：优先 MongoDB（content_id），其次 MySQL content 列。

        编辑器创建的文档正文存在 MongoDB（MySQL content 为空），
        导入创建的文档正文明文存在于 MySQL content 列。
        """
        if content_id:
            try:
                from apps.document.services.document_content_service import (
                    DocumentContentService,
                )

                text = await DocumentContentService.get_content(content_id)
                if text:
                    return text
            except Exception as e:
                logger.warning(
                    f"[搜索服务] 读取 MongoDB 正文失败: content_id={content_id}, error={e}"
                )
        return mysql_content or ""

    @staticmethod
    async def rebuild_index() -> dict:
        """从数据库重建整个 Elasticsearch 索引。

        操作流程：
        1. 删除现有索引（如果存在）
        2. 创建新索引并配置中文分词映射
        3. 从 document 数据库中读取所有已发布文档
        4. 逐条索引到 ES
        5. 刷新索引使数据可搜索

        Returns:
            dict: 包含 indexed, errors, total 字段的统计信息

        注意事项：
            - 这是一个重量级操作，重建期间搜索功能受影响
            - 应通过管理员权限调用此方法
            - 大量文档时可能耗时较长
            - 建议在低峰期执行或使用异步任务
        """
        from apps.document.models import Document, Category

        stats = {"indexed": 0, "errors": 0, "total": 0}

        try:
            es = await get_es_client()
            logger.info("开始重建 ES 索引...")

            # 删除现有索引（忽略不存在的情况）
            try:
                await es.indices.delete(index=ES_INDEX, ignore=[404])
                logger.info(f"已删除旧索引 '{ES_INDEX}'")
            except Exception:
                pass

            # 创建新索引
            await ensure_index_exists(ES_INDEX)

            # 从数据库获取所有已发布文档
            async with db_manager.get_session("document") as session:
                stmt = (
                    select(
                        Document.id,
                        Document.title,
                        Document.summary,
                        Document.tags,
                        Document.author_name,
                        Document.author_id,
                        Document.category_id,
                        Document.status,
                        Document.document_type,
                        Document.created_at,
                        Document.updated_at,
                        Document.view_count,
                        Document.like_count,
                        Category.category_name,
                        Document.content_id,
                        Document.content,
                    )
                    .outerjoin(Category, Category.id == Document.category_id)
                    .where(and_(Document.deleted == 0, Document.status == 1))
                )
                result = await session.execute(stmt)
                docs = result.all()

            stats["total"] = len(docs)
            logger.info(f"共 {stats['total']} 篇文档需要索引")

            # 逐条索引文档
            for doc in docs:
                try:
                    doc_id = doc[0]
                    # 构建 suggest 输入：标题 + 标签的各个词
                    suggest_input = [doc[1]]
                    if doc[3]:
                        suggest_input.extend([t.strip() for t in doc[3].split(",") if t.strip()])

                    body = {
                        "id": doc_id,
                        "title": doc[1] or "",
                        "summary": doc[2] or "",
                        "tags": doc[3] or "",
                        "author_name": doc[4] or "",
                        "author_id": doc[5],
                        "category_id": doc[6],
                        "category_name": doc[13] or "",
                        "status": doc[7],
                        "document_type": doc[8],
                        "created_at": _es_date(doc[9]),
                        "updated_at": _es_date(doc[10]),
                        "view_count": doc[11] or 0,
                        "like_count": doc[12] or 0,
                        # 正文（关键：之前缺失该字段，导致按正文关键词搜不到）
                        "content": await SearchService._resolve_document_content(doc[14], doc[15]),
                        "suggest": suggest_input,
                    }

                    await es.index(index=ES_INDEX, id=str(doc_id), body=body)
                    stats["indexed"] += 1

                    # 每100条打印一次进度
                    if stats["indexed"] % 100 == 0:
                        logger.info(f"索引进度: {stats['indexed']}/{stats['total']}")
                except Exception as idx_err:
                    logger.error(f"索引文档 {doc_id} 失败: {idx_err}")
                    stats["errors"] += 1

            # 刷新索引，使数据立即可搜索
            await es.indices.refresh(index=ES_INDEX)

            logger.info(
                f"ES 索引重建完成: 总计 {stats['total']}, "
                f"成功 {stats['indexed']}, 失败 {stats['errors']}"
            )
        except Exception as e:
            logger.error(f"ES 索引重建失败: {e}")
            raise

        return stats

    @staticmethod
    async def index_document(doc_id: int) -> bool:
        """索引单篇文档到 Elasticsearch。

        用于文档创建或更新后实时同步到 ES 索引。

        操作流程：
        1. 确保索引存在
        2. 从数据库查询文档信息（含关联分类）
        3. 构建 ES 索引文档体（含 suggest 字段）
        4. 写入 ES 索引
        5. 刷新索引

        Args:
            doc_id: 文档ID

        Returns:
            bool: True 表示索引成功，False 表示索引失败

        特殊情况处理：
            - 文档已被删除（deleted=1 或不存在）：从 ES 索引中删除
            - 文档存在但索引失败：返回 False，记录错误日志

        使用场景：
            - 文档发布后自动索引
            - 文档编辑后自动同步
            - 管理员手动同步指定文档
        """
        from apps.document.models import Document, Category

        try:
            es = await get_es_client()
            await ensure_index_exists(ES_INDEX)

            async with db_manager.get_session("document") as session:
                stmt = (
                    select(
                        Document.id,
                        Document.title,
                        Document.summary,
                        Document.tags,
                        Document.author_name,
                        Document.author_id,
                        Document.category_id,
                        Document.status,
                        Document.document_type,
                        Document.created_at,
                        Document.updated_at,
                        Document.view_count,
                        Document.like_count,
                        Category.category_name,
                        Document.content_id,
                        Document.content,
                    )
                    .outerjoin(Category, Category.id == Document.category_id)
                    .where(and_(Document.id == doc_id, Document.deleted == 0))
                )
                result = await session.execute(stmt)
                doc = result.first()

            if doc is None:
                # 文档不存在或已删除，从 ES 索引中移除
                logger.info(f"文档 {doc_id} 不存在或已删除，从 ES 索引中移除")
                try:
                    await es.delete(index=ES_INDEX, id=str(doc_id))
                except Exception:
                    pass
                return True

            # 构建 suggest 输入数据
            suggest_input = [doc[1]]
            if doc[3]:
                suggest_input.extend([t.strip() for t in doc[3].split(",") if t.strip()])

            body = {
                "id": doc[0],
                "title": doc[1] or "",
                "summary": doc[2] or "",
                "tags": doc[3] or "",
                "author_name": doc[4] or "",
                "author_id": doc[5],
                "category_id": doc[6],
                "category_name": doc[13] or "",
                "status": doc[7],
                "document_type": doc[8],
                "created_at": _es_date(doc[9]),
                "updated_at": _es_date(doc[10]),
                "view_count": doc[11] or 0,
                "like_count": doc[12] or 0,
                # 正文（关键：之前缺失该字段，且 doc[14] 越界导致单文档索引总是失败）
                "content": await SearchService._resolve_document_content(doc[14], doc[15]),
                "suggest": suggest_input,
            }

            await es.index(index=ES_INDEX, id=str(doc_id), body=body)
            await es.indices.refresh(index=ES_INDEX)
            logger.info(f"文档 {doc_id} 已成功索引到 ES")
            return True

        except Exception as e:
            logger.error(f"索引文档 {doc_id} 到 ES 失败: {e}")
            return False

    @staticmethod
    async def delete_document(doc_id: int) -> bool:
        """从 Elasticsearch 索引中删除一篇文档。

        当文档被删除或下架时调用，确保搜索结果中不会出现该文档。

        Args:
            doc_id: 要删除的文档ID

        Returns:
            bool: True 表示删除成功或文档不在索引中，False 表示删除失败

        注意事项：
            - 文档不在索引中时也算成功（幂等操作）
            - 删除后自动刷新索引
            - 此操作不可逆，文档需要重新索引才能再次被搜索到
        """
        try:
            es = await get_es_client()
            await es.delete(index=ES_INDEX, id=str(doc_id))
            await es.indices.refresh(index=ES_INDEX)
            logger.info(f"文档 {doc_id} 已从 ES 索引中删除")
            return True
        except Exception as e:
            logger.warning(f"从 ES 删除文档 {doc_id} 失败: {e}")
            return False

    # ------------------------------------------------------------------
    # 高级搜索（多条件组合）
    # ------------------------------------------------------------------

    @staticmethod
    async def advanced_search(
        keyword: str = "",
        search_type: str = "all",
        current: int = 1,
        size: int = 10,
        category_id: Optional[int] = None,
        tags: Optional[list[str]] = None,
        author_name: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        sort_field: Optional[str] = None,
        sort_order: Optional[str] = None,
    ) -> PageResult[SearchResultItem]:
        """高级搜索：支持多维度条件组合过滤的全文搜索。

        相比基础搜索 search()，高级搜索提供更多过滤维度：
        - 多标签 AND 逻辑过滤
        - 作者名称匹配
        - 日期范围过滤
        - 更灵活的 bool query 结构（must + filter）

        查询策略：
        - must 子句: 参与评分计算（关键词、作者名）
        - filter 子句: 不参与评分，仅过滤（类型、分类、标签、日期、状态）

        Args:
            keyword: 搜索关键词，为空时返回全部匹配文档
            search_type: 搜索类型 (all/document/file)
            current: 当前页码
            size: 每页大小
            category_id: 分类ID过滤
            tags: 标签列表过滤（AND 逻辑，所有标签都需匹配）
            author_name: 作者名称过滤
            date_from: 创建时间范围起始 (ISO 格式字符串)
            date_to: 创建时间范围结束 (ISO 格式字符串)
            sort_field: 排序字段
            sort_order: 排序方向 (asc/desc)

        Returns:
            PageResult[SearchResultItem]: 分页搜索结果

        异常处理：
            ES 查询失败时回退到 MySQL LIKE 查询
        """
        try:
            es = await get_es_client()
            await ensure_index_exists(ES_INDEX)

            logger.info(
                f"开始高级搜索: keyword='{keyword}', type={search_type}, "
                f"category_id={category_id}, tags={tags}, author={author_name}, "
                f"date=[{date_from}, {date_to}]"
            )

            must_clauses = []
            filter_clauses = [{"term": {"status": 1}}]

            # 关键词搜索（在 must 中，参与评分）
            if keyword:
                must_clauses.append({
                    "multi_match": {
                        "query": keyword,
                        "fields": ["title^3", "content^2", "summary^2", "tags"],
                        "type": "best_fields",
                    }
                })

            # 搜索类型过滤（在 filter 中，不参与评分）
            if search_type == "document":
                filter_clauses.append({"term": {"document_type": 1}})
            elif search_type == "file":
                filter_clauses.append({"term": {"document_type": 2}})

            # 分类过滤
            if category_id is not None:
                filter_clauses.append({"term": {"category_id": category_id}})

            # 多标签过滤（AND 逻辑：所有标签都必须匹配）
            if tags:
                for tag in tags:
                    filter_clauses.append({"term": {"tags": tag}})

            # 作者过滤（在 must 中，使用 and 操作符精确匹配）
            if author_name:
                must_clauses.append({"match": {"author_name": {"query": author_name, "operator": "and"}}})

            # 日期范围过滤
            if date_from or date_to:
                range_filter = {"created_at": {}}
                if date_from:
                    range_filter["created_at"]["gte"] = date_from
                if date_to:
                    range_filter["created_at"]["lte"] = date_to
                filter_clauses.append({"range": range_filter})

            # 构建 bool 查询：must + filter 组合
            query_body = {
                "bool": {
                    "must": must_clauses if must_clauses else [{"match_all": {}}],
                    "filter": filter_clauses,
                }
            }

            # 排序策略
            sort_definition = [{"_score": {"order": "desc"}}]
            if sort_field:
                order = "desc" if sort_order == "desc" else "asc"
                sort_definition = [{sort_field: {"order": order}}, {"_score": {"order": "desc"}}]

            body = {
                "from": (current - 1) * size,
                "size": size,
                "query": query_body,
                "sort": sort_definition,
                "highlight": {
                    "fields": {
                        "title": {},
                        "content": {"fragment_size": 150, "number_of_fragments": 3},
                        "summary": {"fragment_size": 150, "number_of_fragments": 1},
                    },
                    "pre_tags": ["<em>"],
                    "post_tags": ["</em>"],
                },
            }

            response = await es.search(index=ES_INDEX, body=body)
            total = response["hits"]["total"]["value"]
            hits = response["hits"]["hits"]

            logger.info(f"高级搜索完成: total={total}, returned={len(hits)}")

            records: list[SearchResultItem] = []
            for hit in hits:
                src = hit["_source"]
                highlights = hit.get("highlight", {})
                highlight_list = []
                if "content" in highlights:
                    highlight_list = highlights["content"]
                elif "summary" in highlights:
                    highlight_list = highlights["summary"]

                tags_raw = src.get("tags", "")
                tag_list = [t.strip() for t in tags_raw.split(",") if t.strip()] if tags_raw else None

                records.append(SearchResultItem(
                    id=src.get("id"),
                    title=highlights.get("title", [src.get("title", "")])[0] if "title" in highlights else src.get("title", ""),
                    summary=highlights.get("summary", [src.get("summary", "")])[0] if "summary" in highlights else src.get("summary"),
                    highlights=highlight_list if highlight_list else None,
                    categoryName=src.get("category_name"),
                    creatorName=src.get("author_name"),
                    tagNames=tag_list if tag_list else None,
                    viewCount=src.get("view_count"),
                    likeCount=src.get("like_count"),
                    commentCount=src.get("comment_count"),
                    publishAt=src.get("created_at") or src.get("publish_at"),
                    score=hit["_score"] if "_score" in hit else None,
                ))

            return PageResult.of(current, size, total, records)

        except Exception as e:
            logger.error(f"ES 高级搜索失败，回退到 MySQL: error={e}")
            req = SearchRequest(
                keyword=keyword,
                search_type=search_type,
                current=current,
                size=size,
                category_id=category_id,
                sort_field=sort_field,
                sort_order=sort_order,
            )
            return await SearchService._db_search(req)
