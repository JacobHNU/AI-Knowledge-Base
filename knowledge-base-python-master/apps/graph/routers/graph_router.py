"""知识图谱路由 - 对应 Java GraphController 端点。

提供知识图谱可视化和查询相关的 HTTP API 端点，包括：
- GET /graph/nodes: 通用节点查询（标签/类型过滤 + 分页）
- GET /graph/edges: 通用边查询（来源/目标/类型过滤 + 分页）
- GET /graph/node/{node_id}/relations: 获取节点出入关系
- GET /graph/search: 全文搜索图节点
- GET /graph/path: 查找两节点间的最短路径
- GET /graph/community: 获取节点社区/子图
- GET /graph/data: 获取文档的完整知识图谱数据
- DELETE /graph/document/{doc_id}: 删除文档图谱
- POST /graph/document/cleanup: 清理孤立节点
- POST /graph/cache/evict: 清除图缓存

所有端点均使用 get_optional_user（可选认证），未登录用户也可访问。

数据流向：
    HTTP 请求 -> GraphService（业务逻辑）-> Neo4j（图数据库）-> GraphNodeVO/GraphEdgeVO -> JSON 响应

对应 Java 类: com.enterprise.kb.graph.controller.GraphController

API 路由前缀: /api/graph（由 main.py 中 APIRouter prefix 配置）
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query, Path
from loguru import logger

from common.result import Result, ResultCode
from common.deps import get_current_user, get_optional_user, UserContext
from apps.graph.services.graph_service import GraphService

# 创建路由实例，标签用于 Swagger/OpenAPI 文档分组
router = APIRouter(tags=["Graph"])


# ---------------------------------------------------------------------------
# GET /graph/nodes  - 通用节点查询
# ---------------------------------------------------------------------------

@router.get("/nodes")
async def query_nodes(
    label: Optional[str] = Query(default=None, description="按节点标签过滤，如 Document, Concept, Entity"),
    node_type: Optional[str] = Query(default=None, description="按节点类型过滤，如 concept, entity, attribute"),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """通用图节点查询，支持标签、类型过滤和分页。

    用于知识图谱管理界面的节点浏览功能。

    对应 Java 接口: GET /graph/nodes

    Args:
        label: 节点标签过滤（可选，如 Document, Concept, Entity）
        node_type: 节点类型过滤（可选，如 concept, entity）
        limit: 每页最多返回节点数（1-500，默认50）
        offset: 结果集偏移量（分页起始位置，默认0）
        user: 当前认证用户上下文

    Returns:
        Result: 统一响应格式
            - data: GraphNodeVO 列表
    """
    try:
        logger.info(
            f"查询图节点: label={label}, type={node_type}, "
            f"limit={limit}, offset={offset}, user_id={user.user_id}"
        )
        nodes = await GraphService.query_nodes(
            label=label,
            node_type=node_type,
            limit=limit,
            offset=offset,
        )
        logger.info(
            f"节点查询完成: user_id={user.user_id}, 返回 {len(nodes)} 个节点"
        )
        return Result.success(data=[n.model_dump() for n in nodes]).model_dump()
    except Exception as e:
        logger.error(f"查询图节点异常: user_id={user.user_id}, error={e}")
        return Result.error(message=f"查询图节点失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# GET /graph/edges  - 通用边查询
# ---------------------------------------------------------------------------

@router.get("/edges")
async def query_edges(
    source_id: Optional[str] = Query(default=None, description="按来源节点 elementId 过滤"),
    target_id: Optional[str] = Query(default=None, description="按目标节点 elementId 过滤"),
    edge_label: Optional[str] = Query(default=None, description="按关系类型过滤，如 RELATED_TO, BELONGS_TO"),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """通用图边查询，支持来源/目标节点和关系类型过滤以及分页。

    用于知识图谱管理界面的关系浏览功能。

    对应 Java 接口: GET /graph/edges

    Args:
        source_id: 来源节点 elementId 过滤（可选）
        target_id: 目标节点 elementId 过滤（可选）
        edge_label: 关系类型过滤（可选）
        limit: 每页最多返回边数（1-500，默认50）
        offset: 结果集偏移量（分页起始位置，默认0）
        user: 当前认证用户上下文

    Returns:
        Result: 统一响应格式
            - data: GraphEdgeVO 列表
    """
    try:
        logger.info(
            f"查询图边: source={source_id}, target={target_id}, "
            f"label={edge_label}, limit={limit}, offset={offset}, "
            f"user_id={user.user_id}"
        )
        edges = await GraphService.query_edges(
            source_id=source_id,
            target_id=target_id,
            edge_label=edge_label,
            limit=limit,
            offset=offset,
        )
        logger.info(
            f"边查询完成: user_id={user.user_id}, 返回 {len(edges)} 条边"
        )
        return Result.success(data=[e.model_dump() for e in edges]).model_dump()
    except Exception as e:
        logger.error(f"查询图边异常: user_id={user.user_id}, error={e}")
        return Result.error(message=f"查询图边失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# GET /graph/node/{node_id}/relations  - 节点出入关系
# ---------------------------------------------------------------------------

@router.get("/node/{node_id}/relations")
async def get_node_relations(
    node_id: str = Path(..., description="节点的 Neo4j elementId"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取指定节点的所有出入关系。

    返回两部分数据：
    - incoming: 其他节点指向该节点的关系
    - outgoing: 该节点指向其他节点的关系

    对应 Java 接口: GET /graph/node/{node_id}/relations

    Args:
        node_id: 节点的 Neo4j elementId（路径参数）
        user: 当前认证用户上下文

    Returns:
        Result: 统一响应格式
            - 成功: data = NodeRelationsVO（node + incoming + outgoing）
            - 失败: message 包含错误信息（如"节点不存在"）
    """
    try:
        logger.info(f"查询节点关系: node_id={node_id}, user_id={user.user_id}")
        relations = await GraphService.get_node_relations(node_id)
        if relations is None:
            logger.warning(f"节点关系查询失败: 节点不存在, node_id={node_id}")
            return Result.error(message=f"节点 {node_id} 不存在").model_dump()
        logger.info(
            f"节点关系查询完成: node_id={node_id}, "
            f"incoming={len(relations.incoming)}, outgoing={len(relations.outgoing)}"
        )
        return Result.success(data=relations.model_dump()).model_dump()
    except Exception as e:
        logger.error(f"节点关系查询异常: node_id={node_id}, user_id={user.user_id}, error={e}")
        return Result.error(message=f"获取节点关系失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# GET /graph/search  - 全文搜索节点
# ---------------------------------------------------------------------------

@router.get("/search")
async def search_nodes(
    keyword: str = Query(..., min_length=1, description="搜索关键词，至少1个字符"),
    limit: int = Query(default=20, ge=1, le=100),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """全文搜索知识图谱中的节点。

    使用 Neo4j 全文索引进行搜索，搜索范围包括 Concept、Entity、Document、
    Tag 节点的 name 和 title 属性。

    对应 Java 接口: GET /graph/search

    Args:
        keyword: 搜索关键词（至少1个字符）
        limit: 返回的最大节点数（1-100，默认20）
        user: 当前认证用户上下文

    Returns:
        Result: 统一响应格式
            - data: NodeSearchResultVO（nodes 列表 + total 总数）
    """
    try:
        logger.info(
            f"搜索图节点: keyword='{keyword}', limit={limit}, user_id={user.user_id}"
        )
        result = await GraphService.search_nodes(keyword=keyword, limit=limit)
        logger.info(
            f"图节点搜索完成: keyword='{keyword}', 找到 {result.total} 个节点"
        )
        return Result.success(data=result.model_dump()).model_dump()
    except Exception as e:
        logger.error(f"图节点搜索异常: keyword='{keyword}', user_id={user.user_id}, error={e}")
        return Result.error(message=f"搜索图节点失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# GET /graph/path  - 最短路径查找
# ---------------------------------------------------------------------------

@router.get("/path")
async def find_path(
    source_id: str = Query(..., description="起始节点的 Neo4j elementId"),
    target_id: str = Query(..., description="目标节点的 Neo4j elementId"),
    max_depth: int = Query(default=5, ge=1, le=10, description="最大搜索深度（路径最大长度，1-10）"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """查找两个节点之间的最短路径。

    使用 Neo4j 内置的 shortestPath() 算法（基于 Dijkstra/BFS）。

    对应 Java 接口: GET /graph/path

    Args:
        source_id: 起始节点的 Neo4j elementId
        target_id: 目标节点的 Neo4j elementId
        max_depth: 最大搜索深度（1-10，默认5）-- 限制搜索计算开销
        user: 当前认证用户上下文

    Returns:
        Result: 统一响应格式
            - 找到路径: data = GraphPathVO（nodes, edges, length）
            - 未找到路径: data = {"nodes":[], "edges":[], "length":0}, message="未找到路径"
    """
    try:
        logger.info(
            f"查找路径: source={source_id}, target={target_id}, "
            f"max_depth={max_depth}, user_id={user.user_id}"
        )
        path = await GraphService.find_path(
            source_id=source_id,
            target_id=target_id,
            max_depth=max_depth,
        )
        if path is None:
            logger.info(f"路径查找无结果: {source_id} -> {target_id}")
            return Result.success(
                data={"nodes": [], "edges": [], "length": 0},
                message="未找到路径",
            ).model_dump()
        logger.info(
            f"路径查找成功: length={path.length}, "
            f"nodes={len(path.nodes)}, edges={len(path.edges)}"
        )
        return Result.success(data=path.model_dump()).model_dump()
    except Exception as e:
        logger.error(f"路径查找异常: source={source_id}, target={target_id}, user_id={user.user_id}, error={e}")
        return Result.error(message=f"查找路径失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# GET /graph/community  - 社区子图发现
# ---------------------------------------------------------------------------

@router.get("/community")
async def get_community(
    node_id: str = Query(..., description="中心节点的 Neo4j elementId"),
    max_depth: int = Query(default=2, ge=1, le=5, description="遍历深度（1-5，默认2）"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取指定节点周围的社区/子图数据。

    以给定节点为中心，收集指定深度范围内的所有邻居节点和关系，
    形成该节点的社区子图。

    对应 Java 接口: GET /graph/community

    Args:
        node_id: 中心节点的 Neo4j elementId
        max_depth: 遍历深度（1-5，默认2跳）
        user: 当前认证用户上下文

    Returns:
        Result: 统一响应格式
            - 成功: data = CommunityVO（center_node + nodes + edges + community_size）
            - 失败: message="节点不存在"
    """
    try:
        logger.info(
            f"获取节点社区: node_id={node_id}, max_depth={max_depth}, "
            f"user_id={user.user_id}"
        )
        community = await GraphService.get_community(
            node_id=node_id,
            max_depth=max_depth,
        )
        if community is None:
            logger.warning(f"社区发现失败: 节点不存在, node_id={node_id}")
            return Result.error(message=f"节点 {node_id} 不存在").model_dump()
        logger.info(
            f"社区发现成功: node_id={node_id}, size={community.community_size}"
        )
        return Result.success(data=community.model_dump()).model_dump()
    except Exception as e:
        logger.error(f"社区发现异常: node_id={node_id}, user_id={user.user_id}, error={e}")
        return Result.error(message=f"获取社区子图失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# GET /graph/data  - 获取知识图谱完整数据（匹配 Java GraphController.getGraphData）
# ---------------------------------------------------------------------------

@router.get("/data")
async def get_graph_data(
    type: Optional[str] = Query(default=None, description="节点标签过滤（可选，如 Document, Entity, Concept）。不传则返回所有节点。"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取知识图谱的完整数据 —— 对应 Java GraphController.getGraphData(type)。

    与 Java 后端完全一致的行为：
    - 不传 type：返回图中所有节点和关系的完整数据
    - 传 type（如 "Document"）：仅返回该标签类型的节点及相关关系
    - 数据包含 nodeCount/edgeCount 计数
    - 带 Redis 缓存（1小时 TTL），提高响应速度

    对应 Java 接口: GET /graph/data

    Args:
        type: 节点标签过滤（可选）
        user: 当前认证用户上下文（可选，未登录也可访问）

    Returns:
        Result: 统一响应格式
            - data: GraphDataVO（nodes 列表 + edges 列表 + nodeCount + edgeCount）
    """
    try:
        logger.info(f"获取知识图谱数据: type={type or 'all'}, user_id={user.user_id}")
        graph_data = await GraphService.get_graph_data(node_type=type)
        logger.info(
            f"知识图谱数据获取完成: type={type or 'all'}, "
            f"nodes={graph_data.nodeCount}, edges={graph_data.edgeCount}"
        )
        return Result.success(data=graph_data.model_dump()).model_dump()
    except Exception as e:
        logger.error(f"获取知识图谱数据异常: type={type or 'all'}, user_id={user.user_id}, error={e}")
        return Result.error(message=f"获取知识图谱数据失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# DELETE /graph/document/{doc_id}  - 删除文档图谱
# ---------------------------------------------------------------------------

@router.delete("/document/{doc_id}")
async def delete_document_graph(
    doc_id: int = Path(..., description="文档ID"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """删除指定文档在图数据库中的所有节点和关联关系。

    使用 DETACH DELETE 执行物理删除，操作不可逆。

    对应 Java 接口: DELETE /graph/document/{doc_id}

    Args:
        doc_id: 文档ID
        user: 当前认证用户上下文

    Returns:
        Result: 统一响应格式
            - 成功: message="文档 X 的知识图谱已删除"
            - 失败: message 包含错误信息
    """
    try:
        logger.info(f"删除文档图谱: doc_id={doc_id}, user_id={user.user_id}")
        ok = await GraphService.delete_document_graph(doc_id)
        if ok:
            logger.info(f"文档图谱删除成功: doc_id={doc_id}")
            return Result.success(message=f"文档 {doc_id} 的知识图谱已删除").model_dump()
        else:
            logger.warning(f"文档图谱删除失败: doc_id={doc_id}")
            return Result.error(message=f"删除文档 {doc_id} 知识图谱失败").model_dump()
    except Exception as e:
        logger.error(f"删除文档图谱异常: doc_id={doc_id}, user_id={user.user_id}, error={e}")
        return Result.error(message=f"删除知识图谱失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# POST /graph/document/cleanup  - 清理孤立节点
# ---------------------------------------------------------------------------

@router.post("/document/cleanup")
async def cleanup_orphaned_nodes(
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """清理图数据库中的孤立节点（无任何关系的节点）。

    孤立节点可能是由于关联文档被删除但图节点未及时清理导致的。
    此操作用于图数据的定期维护。

    保护规则：
    - Document 类型的孤立节点会被保留（它们是合法的独立节点）
    - 仅删除非 Document 类型的孤立节点

    对应 Java 接口: POST /graph/document/cleanup

    Args:
        user: 当前认证用户上下文

    Returns:
        Result: 统一响应格式
            - data: {"deleted_nodes": n, "deleted_edges": 0}
            - message: 包含删除节点数的成功信息
    """
    try:
        logger.info(f"清理孤立节点请求: user_id={user.user_id}")
        stats = await GraphService.cleanup_orphaned()
        logger.info(
            f"孤立节点清理完成: deleted_nodes={stats['deleted_nodes']}, "
            f"user_id={user.user_id}"
        )
        return Result.success(
            message=f"清理完成，删除 {stats['deleted_nodes']} 个孤立节点",
            data=stats,
        ).model_dump()
    except Exception as e:
        logger.error(f"清理孤立节点异常: user_id={user.user_id}, error={e}")
        return Result.error(message=f"清理孤立节点失败: {str(e)}").model_dump()


# ---------------------------------------------------------------------------
# POST /graph/cache/evict  - 清除图缓存
# ---------------------------------------------------------------------------

@router.post("/cache/evict")
async def evict_graph_cache(
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """清除知识图谱相关的 Redis 缓存数据。

    在图数据结构发生重大变更后（如批量索引、大量关系更新），
    调用此接口清除所有以 "graph:" 为前缀的 Redis 缓存键。

    缓存清除策略：
    - 使用 Redis SCAN 命令遍历所有 graph:* 前缀的 key
    - 批量删除匹配的 key
    - 避免使用 KEYS 命令（可能阻塞 Redis）

    对应 Java 接口: POST /graph/cache/evict

    Args:
        user: 当前认证用户上下文

    Returns:
        Result: 统一响应格式
            - data: {"evicted_keys": n} 清除的缓存键数量
            - message: 包含清除数量的成功信息
    """
    try:
        logger.info(f"清除图缓存请求: user_id={user.user_id}")
        deleted = await GraphService.evict_cache()
        logger.info(
            f"图缓存清除完成: 删除 {deleted} 个缓存键, "
            f"user_id={user.user_id}"
        )
        return Result.success(
            message=f"图缓存已清除，共删除 {deleted} 条缓存",
            data={"evicted_keys": deleted},
        ).model_dump()

    except Exception as e:
        logger.error(f"图缓存清除异常: user_id={user.user_id}, error={e}")
        return Result.error(message=f"清除图缓存失败: {str(e)}").model_dump()
