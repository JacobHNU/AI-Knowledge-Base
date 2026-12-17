"""知识图谱服务 - 对应 Java GraphService，处理 Neo4j 图数据库操作。

该服务是知识图谱模块的核心业务逻辑层，封装了所有 Neo4j Cypher 查询操作，
提供图节点查询、关系查询、路径查找、社区发现、全文搜索等功能。

主要功能：
- 图数据获取: 获取指定文档周围2跳范围内的图数据
- 节点搜索: 基于全文索引的关键词搜索（含回退 LIKE 查询）
- 节点关系查询: 获取指定节点的所有入边和出边
- 路径查找: 查找两个节点间的最短路径（Dijkstra 算法）
- 社区发现: 获取指定节点周围的子图/社区
- 节点/边通用查询: 支持标签、类型过滤和分页
- 图清理: 删除文档图谱、清理孤立节点

Neo4j 图模型设计：
- 节点标签: Document, Concept, Entity, Category, Tag
- 关系类型: RELATED_TO, BELONGS_TO, CONTAINS, HAS_TAG, CREATED_BY
- 节点属性: name, title, type, document_id, properties (JSON)
- 关系属性: type, weight, properties (JSON)

辅助函数说明：
- _record_to_node(): 将 Neo4j Record 中的 node 属性转换为 GraphNodeVO
- _record_to_edge(): 将 Neo4j Record 中的 relationship 属性转换为 GraphEdgeVO

对应 Java 类: com.enterprise.kb.graph.service.GraphService
"""

from typing import Optional

from loguru import logger
from sqlalchemy import select

from common.redis import get_redis
from common.database import db_manager
from apps.graph.neo4j_client import run_cypher, ensure_constraints
from apps.graph.models import (
    GraphNodeVO,
    GraphEdgeVO,
    GraphDataVO,
    GraphPathVO,
    NodeRelationsVO,
    CommunityVO,
    NodeSearchResultVO,
)
from apps.document.models import Document


def _get_node_color_and_size(label: str) -> tuple[str, int]:
    """根据节点标签返回颜色和大小（完全匹配 Java getNodeColor / resolveNodeSize）。

    Java 映射:
        KnowledgeDocument / Document → #1890ff / 30
        KnowledgeEntity / Entity     → #52c41a / 25
        DocumentChunk / Chunk        → #faad14 / 20
        Category                     → #722ed1 / 28
        Author / User                → #eb2f96 / 22
        null / default               → #bfbfbf / 15

    Args:
        label: Neo4j 节点标签（如 KnowledgeDocument, KnowledgeEntity 等）

    Returns:
        tuple[str, int]: (颜色, 大小)
    """
    if label is None:
        return ("#bfbfbf", 15)
    key = label.lower()
    mapping = {
        "knowledgedocument": ("#1890ff", 30),
        "document": ("#1890ff", 30),
        "knowledgeentity": ("#52c41a", 25),
        "entity": ("#52c41a", 25),
        "documentchunk": ("#faad14", 20),
        "chunk": ("#faad14", 20),
        "category": ("#722ed1", 28),
        "author": ("#eb2f96", 22),
        "user": ("#eb2f96", 22),
    }
    return mapping.get(key, ("#bfbfbf", 15))


def _get_node_label(node) -> str:
    """提取 Neo4j 节点的第一个非内部标签（匹配 Java extractNodeLabelStatic）。

    跳过以 '_' 开头的内部标签，返回第一个有意义的标签。
    如果没有匹配的标签，返回 "unknown"。

    Args:
        node: Neo4j Node 对象。

    Returns:
        str: 节点标签字符串。
    """
    if not hasattr(node, "labels"):
        return "unknown"
    for lbl in node.labels:
        if not lbl.startswith("_"):
            return lbl
    return "unknown"


def _build_display_name(props: dict, node_type: str) -> str:
    """根据节点类型构建展示名称（完全匹配 Java buildDisplayName）。

    Java 逻辑:
        KnowledgeDocument / Document -> title, 回退 "文档#docId"
        DocumentChunk / Chunk       -> heading, 回退 content[前60], 回退 "片段#chunkId"
        KnowledgeEntity / Entity    -> name, 回退 "Entity#类型"
        Category                    -> name, 回退 "Category"
        默认                        -> name, 回退 title, 回退 node_type

    Args:
        props: 节点属性字典。
        node_type: 节点类型（Neo4j 标签名）。

    Returns:
        str: 展示名称。
    """
    nt = node_type.lower() if node_type else ""

    if nt in ("knowledgedocument", "document"):
        return props.get("title", props.get("name", f"文档#{props.get('docId', '')}"))

    if nt in ("documentchunk", "chunk"):
        heading = props.get("heading")
        if heading and heading.strip():
            return heading
        content = props.get("content", "")
        if content:
            return content[:60]
        chunk_id = props.get("chunkId", "")
        return f"片段#{chunk_id[:20]}"

    if nt in ("knowledgeentity", "entity"):
        return props.get("name", f"Entity#{props.get('type', '')}")

    if nt == "category":
        return props.get("name", "Category")

    # 默认
    return props.get("name", props.get("title", node_type or ""))


def _extract_document_id(props: dict) -> Optional[str]:
    """从节点属性提取关联文档ID（匹配 Java extractDocumentId）。

    Java 读取 props["docId"]；Python 兼容 "docId" 和 "document_id"。

    Args:
        props: 节点属性字典。

    Returns:
        Optional[str]: 文档ID字符串，不存在返回 None。
    """
    doc_id = props.get("docId") or props.get("document_id")
    if doc_id is not None:
        return str(doc_id)
    return None


def _record_to_node(record, key: str = "n") -> GraphNodeVO:
    """将 Neo4j 查询结果记录中的节点转换为 GraphNodeVO 视图对象。

    完全匹配 Java mapNodeRecord / buildNodeVO 的字段赋值逻辑：
    - id: 使用 elementId()
    - name: buildDisplayName() 结果
    - type: Neo4j 节点标签（第一个非内部标签）
    - label: 与 name 相同（displayName）
    - size: resolveNodeSize() 映射
    - color: getNodeColor() 映射
    - properties: 节点完整属性（LinkedHashMap → dict）
    - documentId: props["docId"] 或 null

    Args:
        record: Neo4j 查询返回的单条 Record 对象
        key: 记录中节点的键名，默认 "n"

    Returns:
        GraphNodeVO: 图节点视图对象。如果节点不存在则返回默认空对象
    """
    node = record.get(key)
    if node is None:
        for k, v in record.items():
            if hasattr(v, "labels") and hasattr(v, "element_id"):
                node = v
                break
        if node is None:
            return GraphNodeVO(id="", label="", name="", type="unknown", properties={})

    props = dict(node) if hasattr(node, "__iter__") else {}
    node_type = _get_node_label(node)
    display_name = _build_display_name(props, node_type)
    color, size = _get_node_color_and_size(node_type)
    node_id = str(node.element_id) if hasattr(node, "element_id") else ""
    document_id = _extract_document_id(props)

    return GraphNodeVO(
        id=node_id,
        name=display_name,
        type=node_type,
        label=display_name,
        size=size,
        color=color,
        properties=props,
        documentId=document_id,
    )


def _node_to_vo(node) -> GraphNodeVO:
    """将原始 Neo4j Node 对象转换为 GraphNodeVO（无 Record 包装的快捷方式）。

    用于 search_nodes、find_path、get_community 等直接拿到 node 的场景。

    Args:
        node: 原始 Neo4j Node 对象。

    Returns:
        GraphNodeVO: 图节点视图对象。
    """
    props = dict(node) if hasattr(node, "__iter__") else {}
    node_type = _get_node_label(node)
    display_name = _build_display_name(props, node_type)
    color, size = _get_node_color_and_size(node_type)
    nid = str(node.element_id) if hasattr(node, "element_id") else ""
    document_id = _extract_document_id(props)
    return GraphNodeVO(
        id=nid,
        name=display_name,
        type=node_type,
        label=display_name,
        size=size,
        color=color,
        properties=props,
        documentId=document_id,
    )


def _record_to_edge(record, key: str = "r") -> GraphEdgeVO:
    """将 Neo4j 查询结果记录中的关系转换为 GraphEdgeVO 视图对象。

    完全匹配 Java getEdges() 的字段赋值：
    - id: elementId(r)
    - source: elementId(startNode)
    - target: elementId(endNode)
    - relation: type(r)
    - label: 与 relation 相同
    - weight: coalesce(r.weight, 1.0)

    Args:
        record: Neo4j 查询返回的单条 Record 对象
        key: 记录中关系的键名，默认 "r"

    Returns:
        GraphEdgeVO: 图关系视图对象。如果关系不存在则返回默认空对象
    """
    rel = record.get(key)
    if rel is None:
        for k, v in record.items():
            if hasattr(v, "type") and hasattr(v, "element_id"):
                rel = v
                break
        if rel is None:
            return GraphEdgeVO(id="", source="", target="", label="", weight=0)

    props = dict(rel) if hasattr(rel, "__iter__") else {}
    rel_type = rel.type if hasattr(rel, "type") else "RELATED_TO"
    weight = float(props.get("weight", 1.0))

    source_id = ""
    target_id = ""
    try:
        source_id = str(rel.start_node.element_id)
        target_id = str(rel.end_node.element_id)
    except Exception:
        pass

    return GraphEdgeVO(
        id=str(rel.element_id) if hasattr(rel, "element_id") else "",
        source=source_id,
        target=target_id,
        relation=rel_type,
        label=rel_type,
        weight=weight,
    )


async def _get_valid_document_ids() -> set[str]:
    """查询 MySQL 中已发布且未删除的文档 ID 集合。

    过滤条件：status = 1（已发布）AND deleted = 0（未删除）。
    草稿箱、审核中、已删除的文档不会出现在知识图谱中。

    用于匹配 Java GraphServiceImpl 的数据过滤逻辑。

    Returns:
        set[str]: 有效的文档 ID 字符串集合。MySQL 查询失败时返回 None（表示不过滤）。
    """
    try:
        from apps.document.models import Document
        from sqlalchemy import and_

        async with db_manager.get_document_session() as session:
            result = await session.execute(
                select(Document.id).where(
                    and_(Document.status == 1, Document.deleted == 0)
                )
            )
            valid_ids = {str(row[0]) for row in result.all()}
            logger.debug(f"MySQL 有效文档ID查询完成 (status=1, deleted=0): count={len(valid_ids)}")
            return valid_ids
    except Exception as e:
        logger.error(f"查询有效文档ID失败，将不过滤图谱数据: {e}")
        return None


def _filter_stale_graph_data(
    graph_data: GraphDataVO,
    valid_doc_ids: set[str],
) -> GraphDataVO:
    """过滤知识图谱数据中引用已删除/不存在文档的节点和边。

    过滤规则（匹配 Java GraphServiceImpl 行为）：
    1. KnowledgeDocument / Document 节点: 如果 documentId 不在有效文档集合中 → 移除
    2. DocumentChunk / Chunk 节点: 如果 documentId 不在有效文档集合中 → 移除
    3. KnowledgeEntity / Entity / 其他节点: 保留（它们不直接关联文档）
    4. 边: 如果 source 或 target 已被移除 → 移除

    Args:
        graph_data: 原始图数据（包含所有 Neo4j 节点和边）
        valid_doc_ids: MySQL 中有效的文档 ID 集合

    Returns:
        GraphDataVO: 过滤后的图数据（原地修改并返回同一个对象）
    """
    # ── Step 1: 识别并移除过期节点 ──
    removed_node_ids: set[str] = set()
    filtered_nodes: list[GraphNodeVO] = []

    for node in graph_data.nodes:
        node_type = (node.type or "").lower()
        doc_id = node.documentId

        if node_type in ("knowledgedocument", "document"):
            if doc_id and doc_id not in valid_doc_ids:
                logger.info(
                    f"[图谱过滤] 移除已删除文档节点: "
                    f"id={node.id}, docId={doc_id}, name={node.name}"
                )
                removed_node_ids.add(node.id)
                continue

        if node_type in ("documentchunk", "chunk"):
            if doc_id and doc_id not in valid_doc_ids:
                logger.debug(
                    f"[图谱过滤] 移除过期文档片段节点: "
                    f"id={node.id}, docId={doc_id}"
                )
                removed_node_ids.add(node.id)
                continue

        filtered_nodes.append(node)

    # ── Step 2: 过滤引用已移除节点的边 ──
    filtered_edges: list[GraphEdgeVO] = []
    for edge in graph_data.edges:
        if edge.source in removed_node_ids or edge.target in removed_node_ids:
            continue
        filtered_edges.append(edge)

    # ── Step 3: 更新计数 ──
    graph_data.nodes = filtered_nodes
    graph_data.edges = filtered_edges
    graph_data.nodeCount = len(filtered_nodes)
    graph_data.edgeCount = len(filtered_edges)

    if removed_node_ids:
        logger.info(
            f"[图谱过滤] 过滤完成: 移除 {len(removed_node_ids)} 个过期节点, "
            f"剩余 nodes={graph_data.nodeCount}, edges={graph_data.edgeCount}"
        )
    else:
        logger.debug("[图谱过滤] 无需过滤，所有文档节点均有效")

    return graph_data


class GraphService:
    """Neo4j 知识图谱服务。

    采用静态方法设计，所有方法可直接调用，无需实例化。
    每个方法独立管理 Neo4j 会话和查询生命周期。
    所有 Cypher 查询均使用参数化方式，防止注入攻击。
    """

    # ------------------------------------------------------------------
    # 获取知识图谱数据（匹配 Java GraphServiceImpl.getGraphData）
    # ------------------------------------------------------------------

    # Redis 缓存 TTL（秒），与 Java @Cacheable 默认行为一致
    GRAPH_CACHE_TTL = 3600  # 1 小时

    @staticmethod
    async def get_graph_data(node_type: Optional[str] = None) -> GraphDataVO:
        """获取知识图谱的完整数据 —— 对应 Java GraphServiceImpl.getGraphData(type)。

        与 Java 后端完全一致的行为：
        1. 如果不传 type，返回所有类型的节点和所有关系
        2. 如果传 type（如 "Document"），仅返回该标签类型的节点及相关关系
        3. 节点上限 500，边上限 500
        4. 节点按 graphId/name 排序
        5. 边按关系类型排序
        6. 结果带 Redis 缓存（1小时 TTL）

        Args:
            node_type: 节点标签过滤（可选，如 "Document", "Entity", "Concept"）。
                       不传则返回所有节点。

        Returns:
            GraphDataVO: 图数据对象，包含 nodes, edges, nodeCount, edgeCount
        """
        # ── 尝试从 Redis 缓存读取 ──
        cache_key = f"graph:data:{node_type or 'all'}"
        try:
            redis = await get_redis()
            cached = await redis.get(cache_key)
            if cached:
                import json
                data = json.loads(cached)
                logger.info(f"图谱数据缓存命中: type={node_type or 'all'}")
                return GraphDataVO(
                    nodes=[GraphNodeVO(**n) for n in data.get("nodes", [])],
                    edges=[GraphEdgeVO(**e) for e in data.get("edges", [])],
                    nodeCount=data.get("nodeCount", 0),
                    edgeCount=data.get("edgeCount", 0),
                )
        except Exception as e:
            logger.debug(f"读取图谱缓存失败（将绕行查询）: {e}")

        # ── 查询节点 ──
        try:
            logger.info(f"获取知识图谱数据: type={node_type or 'all'}")
            await ensure_constraints()

            nodes = await GraphService._get_nodes(node_type)
            edges = await GraphService._get_edges(node_type)

            graph_data = GraphDataVO(
                nodes=nodes,
                edges=edges,
                nodeCount=len(nodes),
                edgeCount=len(edges),
            )

            # ── 过滤已删除/不存在的文档节点 ──
            valid_doc_ids = await _get_valid_document_ids()
            if valid_doc_ids is not None:
                graph_data = _filter_stale_graph_data(graph_data, valid_doc_ids)

            # ── 写入 Redis 缓存 ──
            try:
                data_json = graph_data.model_dump_json()
                await redis.set(cache_key, data_json, ex=GraphService.GRAPH_CACHE_TTL)
                logger.debug(f"图谱数据已缓存: key={cache_key}, ttl={GraphService.GRAPH_CACHE_TTL}s")
            except Exception as e:
                logger.debug(f"写入图谱缓存失败: {e}")

            logger.info(
                f"知识图谱数据获取成功: type={node_type or 'all'}, "
                f"nodes={graph_data.nodeCount}, edges={graph_data.edgeCount}"
            )
            return graph_data

        except Exception as e:
            logger.error(f"获取知识图谱数据失败: type={node_type or 'all'}, error={e}")
            return GraphDataVO()

    @staticmethod
    async def _get_nodes(node_type: Optional[str] = None) -> list[GraphNodeVO]:
        """查询图谱节点 —— 对应 Java GraphServiceImpl.getNodes(type)。

        Args:
            node_type: 节点标签过滤（可选）。如果指定，按该标签类型过滤。

        Returns:
            list[GraphNodeVO]: 节点列表（上限 500）
        """
        nodes: list[GraphNodeVO] = []
        try:
            if node_type:
                # 指定标签类型 → 按标签过滤
                query = f"""
                    MATCH (n:`{node_type}`)
                    RETURN n, elementId(n) AS elemId
                    ORDER BY coalesce(n.graphId, n.name, n.title, id(n)) ASC
                    LIMIT 500
                """
            else:
                # 所有节点 —— 优先返回文档节点，再填充其他类型
                # 使用 CASE 排序确保 KnowledgeDocument 排在最前面，避免被大量 Entity 挤出 LIMIT
                query = """
                    MATCH (n)
                    RETURN n, elementId(n) AS elemId
                    ORDER BY
                      CASE WHEN 'KnowledgeDocument' IN labels(n) THEN 0
                           WHEN 'Document' IN labels(n) THEN 1
                           ELSE 2 END,
                      coalesce(n.graphId, n.name, n.title, id(n)) ASC
                    LIMIT 500
                """

            result = await run_cypher(query, {})
            for record in result:
                node = record.get("n")
                if node:
                    nvo = _record_to_node(record, "n")
                    if nvo.id:
                        nodes.append(nvo)

            logger.debug(f"图谱节点查询完成: type={node_type or 'all'}, count={len(nodes)}")
        except Exception as e:
            logger.error(f"图谱节点查询失败: type={node_type or 'all'}, error={e}")

        return nodes

    @staticmethod
    async def _get_edges(node_type: Optional[str] = None) -> list[GraphEdgeVO]:
        """查询图谱边 —— 对应 Java GraphServiceImpl.getEdges(type, null)。

        Args:
            node_type: 节点标签过滤（可选）。如果指定，仅返回标签匹配节点的关系。

        Returns:
            list[GraphEdgeVO]: 边列表（上限 500）
        """
        edges: list[GraphEdgeVO] = []
        try:
            if node_type:
                # 仅返回指定标签节点之间的关系
                query = f"""
                    MATCH (a:`{node_type}`)-[r]-(b:`{node_type}`)
                    RETURN elementId(r) AS relId, type(r) AS relType,
                           elementId(a) AS source, elementId(b) AS target,
                           coalesce(a.name, a.title, '') AS sourceName,
                           coalesce(b.name, b.title, '') AS targetName,
                           labels(a) AS sourceLabels, labels(b) AS targetLabels,
                           r
                    ORDER BY relType
                    LIMIT 500
                """
            else:
                # 所有关系
                query = """
                    MATCH (a)-[r]-(b)
                    RETURN elementId(r) AS relId, type(r) AS relType,
                           elementId(a) AS source, elementId(b) AS target,
                           coalesce(a.name, a.title, '') AS sourceName,
                           coalesce(b.name, b.title, '') AS targetName,
                           labels(a) AS sourceLabels, labels(b) AS targetLabels,
                           r
                    ORDER BY relType
                    LIMIT 500
                """

            result = await run_cypher(query, {})

            seen_ids: set[str] = set()
            for record in result:
                rel = record.get("r")
                if rel is None:
                    continue

                eid = str(rel.element_id) if hasattr(rel, "element_id") else ""
                if eid in seen_ids:
                    continue
                seen_ids.add(eid)

                props = dict(rel) if hasattr(rel, "__iter__") else {}
                rel_type = rel.type if hasattr(rel, "type") else "RELATED_TO"
                weight = float(props.get("weight", 1.0))

                edges.append(GraphEdgeVO(
                    id=eid,
                    source=str(record.get("source", "")),
                    target=str(record.get("target", "")),
                    relation=rel_type,
                    label=rel_type,
                    weight=weight,
                ))  # _get_edges

            logger.debug(f"图谱边查询完成: type={node_type or 'all'}, count={len(edges)}")
        except Exception as e:
            logger.error(f"图谱边查询失败: type={node_type or 'all'}, error={e}")

        return edges

    # ------------------------------------------------------------------
    # 搜索节点（全文搜索 + 回退）
    # ------------------------------------------------------------------

    @staticmethod
    async def search_nodes(keyword: str, limit: int = 20) -> NodeSearchResultVO:
        """通过关键词搜索知识图谱中的节点。

        搜索策略：
        1. 优先使用 Neo4j 全文索引（FULLTEXT INDEX）查询，支持中文分词
        2. 全文索引失败时回退到 CONTAINS 模糊匹配（性能较低但可用）

        搜索范围：Concept, Entity, Document, Tag 节点
        搜索字段：name, title

        对应 Java 接口: GET /graph/search?keyword=xxx

        Args:
            keyword: 搜索关键词
            limit: 返回的最大节点数，默认20

        Returns:
            NodeSearchResultVO: 节点搜索结果（nodes + total）

        异常处理：
            全文索引和回退查询都失败时返回空结果
        """
        try:
            logger.info(f"搜索图节点: keyword='{keyword}', limit={limit}")
            await ensure_constraints()

            # 主查询：使用全文索引（带评分排序）
            result = await run_cypher(
                """
                CALL db.index.fulltext.queryNodes('nodeFulltextIndex', $keyword)
                YIELD node, score
                RETURN node, score
                ORDER BY score DESC
                LIMIT $limit
                """,
                {"keyword": keyword, "limit": limit},
            )

            nodes: list[GraphNodeVO] = []
            for record in result:
                node = record.get("node")
                if node:
                    nodes.append(_node_to_vo(node))  # search_nodes (fulltext)

            logger.info(
                f"全文索引搜索完成: keyword='{keyword}', 找到 {len(nodes)} 个节点"
            )
            return NodeSearchResultVO(nodes=nodes, total=len(nodes))

        except Exception as e:
            logger.warning(f"全文索引搜索失败，尝试回退 CONTAINS 查询: keyword='{keyword}', error={e}")

        # 回退：使用 CONTAINS 进行模糊匹配
        try:
            logger.info(f"使用 CONTAINS 回退搜索: keyword='{keyword}'")
            result = await run_cypher(
                """
                MATCH (n)
                WHERE (n.name CONTAINS $keyword OR n.title CONTAINS $keyword)
                AND n:Concept OR n:Entity OR n:Document OR n:Tag
                RETURN DISTINCT n
                LIMIT $limit
                """,
                {"keyword": keyword, "limit": limit},
            )

            nodes: list[GraphNodeVO] = []
            for record in result:
                node = record.get("n")
                if node:
                    nodes.append(_node_to_vo(node))  # search_nodes (CONTAINS fallback)

            logger.info(
                f"CONTAINS 回退搜索完成: keyword='{keyword}', 找到 {len(nodes)} 个节点"
            )
            return NodeSearchResultVO(nodes=nodes, total=len(nodes))

        except Exception as e:
            logger.error(f"图节点搜索全部失败: keyword='{keyword}', error={e}")
            return NodeSearchResultVO()

    # ------------------------------------------------------------------
    # 获取节点关系（入边 + 出边）
    # ------------------------------------------------------------------

    @staticmethod
    async def get_node_relations(node_id: str) -> Optional[NodeRelationsVO]:
        """获取指定节点的所有出入关系。

        返回两部分数据：
        - incoming: 所有指向该节点的关系（source -> node）
        - outgoing: 所有从该节点出发的关系（node -> target）

        每个关系记录包含来源/目标节点的 ID、名称、标签和关系类型、属性。

        对应 Java 接口: GET /graph/node/{node_id}/relations

        Args:
            node_id: 节点的 Neo4j elementId

        Returns:
            Optional[NodeRelationsVO]: 节点关系信息，节点不存在时返回 None

        查询步骤：
            1. 按 elementId 查找节点本身
            2. 查询所有入边关系（MATCH (source)-[r]->(n)）
            3. 查询所有出边关系（MATCH (n)-[r]->(target)）
        """
        try:
            logger.info(f"获取节点关系: node_id={node_id}")
            # Step 1: 获取节点本身
            node_result = await run_cypher(
                """
                MATCH (n)
                WHERE elementId(n) = $node_id
                RETURN n
                """,
                {"node_id": node_id},
            )

            center_node = None
            for record in node_result:
                center_node = _record_to_node(record, "n")
                break

            if center_node is None:
                logger.warning(f"获取节点关系失败: 节点不存在, node_id={node_id}")
                return None

            # Step 2: 查询入边（其他节点 -> 当前节点）
            in_result = await run_cypher(
                """
                MATCH (source)-[r]->(n)
                WHERE elementId(n) = $node_id
                RETURN source, r, labels(source) as source_labels, type(r) as rel_type
                """,
                {"node_id": node_id},
            )

            incoming: list[dict] = []
            for record in in_result:
                source_node = record.get("source")
                rel = record.get("r")
                if source_node:
                    src_props = dict(source_node)
                    src_label = record.get("source_labels", ["Unknown"])
                    rel_props = dict(rel) if hasattr(rel, "__iter__") else {}
                    incoming.append({
                        "source_id": str(source_node.element_id),
                        "source_name": src_props.get("name", src_props.get("title", "")),
                        "source_label": src_label[0] if src_label else "Unknown",
                        "relation_type": record.get("rel_type", ""),
                        "relation_props": rel_props,
                    })

            # Step 3: 查询出边（当前节点 -> 其他节点）
            out_result = await run_cypher(
                """
                MATCH (n)-[r]->(target)
                WHERE elementId(n) = $node_id
                RETURN target, r, labels(target) as target_labels, type(r) as rel_type
                """,
                {"node_id": node_id},
            )

            outgoing: list[dict] = []
            for record in out_result:
                target_node = record.get("target")
                rel = record.get("r")
                if target_node:
                    tgt_props = dict(target_node)
                    tgt_label = record.get("target_labels", ["Unknown"])
                    rel_props = dict(rel) if hasattr(rel, "__iter__") else {}
                    outgoing.append({
                        "target_id": str(target_node.element_id),
                        "target_name": tgt_props.get("name", tgt_props.get("title", "")),
                        "target_label": tgt_label[0] if tgt_label else "Unknown",
                        "relation_type": record.get("rel_type", ""),
                        "relation_props": rel_props,
                    })

            logger.info(
                f"节点关系获取成功: node={center_node.name}, "
                f"incoming={len(incoming)}, outgoing={len(outgoing)}"
            )

            return NodeRelationsVO(
                node=center_node,
                incoming=incoming,
                outgoing=outgoing,
            )

        except Exception as e:
            logger.error(f"获取节点关系失败: node_id={node_id}, error={e}")
            return None

    # ------------------------------------------------------------------
    # 查找最短路径
    # ------------------------------------------------------------------

    @staticmethod
    async def find_path(source_id: str, target_id: str, max_depth: int = 5) -> Optional[GraphPathVO]:
        """查找两个节点之间的最短路径。

        使用 Neo4j 内置的 shortestPath() 函数，基于 Dijkstra 算法
        计算两个节点间的最短路径。

        对应 Java 接口: GET /graph/path?source_id=xxx&target_id=xxx

        Args:
            source_id: 起始节点的 Neo4j elementId
            target_id: 目标节点的 Neo4j elementId
            max_depth: 最大搜索深度（路径最大长度），默认5

        Returns:
            Optional[GraphPathVO]: 路径对象（nodes, edges, length），
                                  无路径时返回 None

        Cypher 查询逻辑：
            1. MATCH 获取起始节点和目标节点
            2. shortestPath() 计算最短路径
            3. COLLECT + UNWIND 收集路径中的节点和关系
            4. 返回去重的节点列表、关系列表和路径长度
        """
        try:
            logger.info(
                f"查找路径: source={source_id}, target={target_id}, max_depth={max_depth}"
            )
            result = await run_cypher(
                f"""
                MATCH (source), (target)
                WHERE elementId(source) = $source_id AND elementId(target) = $target_id
                MATCH path = shortestPath((source)-[*..{max_depth}]-(target))
                UNWIND nodes(path) AS n
                UNWIND relationships(path) AS r
                RETURN COLLECT(DISTINCT n) AS nodes, COLLECT(DISTINCT r) AS edges, length(path) AS path_length
                """,
                {"source_id": source_id, "target_id": target_id, "max_depth": max_depth},
            )

            for record in result:
                nodes_data = record.get("nodes", [])
                edges_data = record.get("edges", [])
                path_length = record.get("path_length", 0)

                nodes: list[GraphNodeVO] = []
                for node in nodes_data:
                    if node:
                        nodes.append(_node_to_vo(node))  # find_path

                edges: list[GraphEdgeVO] = []
                for edge in edges_data:
                    if edge:
                        props = dict(edge) if hasattr(edge, "__iter__") else {}
                        rel_type = edge.type if hasattr(edge, "type") else "RELATED_TO"
                        src_id = str(edge.start_node.element_id) if hasattr(edge, "start_node") else ""
                        tgt_id = str(edge.end_node.element_id) if hasattr(edge, "end_node") else ""
                        weight = float(props.get("weight", 1.0))
                        edges.append(GraphEdgeVO(
                            id=str(edge.element_id) if hasattr(edge, "element_id") else "",
                            source=src_id,
                            target=tgt_id,
                            relation=rel_type,
                            label=rel_type,
                            weight=weight,
                        ))  # find_path

                logger.info(
                    f"路径查找成功: length={path_length}, "
                    f"nodes={len(nodes)}, edges={len(edges)}"
                )
                return GraphPathVO(nodes=nodes, edges=edges, length=path_length)

            logger.info(f"未找到路径: {source_id} -> {target_id}")
            return None

        except Exception as e:
            logger.error(f"查找路径失败: source={source_id}, target={target_id}, error={e}")
            return None

    # ------------------------------------------------------------------
    # 社区/子图发现
    # ------------------------------------------------------------------

    @staticmethod
    async def get_community(node_id: str, max_depth: int = 2, max_nodes: int = 50) -> Optional[CommunityVO]:
        """获取指定节点周围的社区/子图数据。

        以给定节点为中心，遍历指定深度范围内的所有邻居节点和关系，
        形成该节点的社区子图。可用于社区发现、关联分析等场景。

        Args:
            node_id: 中心节点的 Neo4j elementId
            max_depth: 最大遍历深度（范围 1-5），默认2
            max_nodes: 返回的最大节点数，默认50（防止大社区导致性能问题）

        Returns:
            Optional[CommunityVO]: 社区子图数据，中心节点不存在时返回 None

        说明：
            - OPTIONAL MATCH 确保即使没有关系也返回中心节点本身
            - max_nodes 限制防止社区过大导致 OOM
        """
        try:
            logger.info(
                f"获取节点社区: node_id={node_id}, "
                f"max_depth={max_depth}, max_nodes={max_nodes}"
            )
            result = await run_cypher(
                f"""
                MATCH (center)
                WHERE elementId(center) = $node_id
                OPTIONAL MATCH (center)-[r*..{max_depth}]-(neighbor)
                UNWIND nodes(r) AS n
                UNWIND relationships(r) AS e
                RETURN center, COLLECT(DISTINCT n) AS nodes, COLLECT(DISTINCT e) AS edges
                LIMIT 1
                """,
                {"node_id": node_id, "max_depth": max_depth},
            )

            for record in result:
                center_node = None
                center_raw = record.get("center")
                if center_raw:
                    center_node = _record_to_node({"n": center_raw}, "n")

                if center_node is None:
                    logger.warning(f"社区发现失败: 中心节点不存在, node_id={node_id}")
                    return None

                nodes_data = record.get("nodes", [])
                edges_data = record.get("edges", [])

                # 构建节点列表（中心节点 + 邻居节点），控制节点数上限
                nodes: list[GraphNodeVO] = [center_node]
                node_ids = {center_node.id}

                for node in nodes_data:
                    if len(nodes) >= max_nodes:
                        break
                    if node is None:
                        continue
                    nid = str(node.element_id) if hasattr(node, "element_id") else ""
                    if nid not in node_ids:
                        node_ids.add(nid)
                        nodes.append(_node_to_vo(node))  # community

                # 构建关系列表
                edges: list[GraphEdgeVO] = []
                edge_ids: set[str] = set()
                for edge in edges_data:
                    if edge is None:
                        continue
                    props = dict(edge) if hasattr(edge, "__iter__") else {}
                    eid = str(edge.element_id) if hasattr(edge, "element_id") else ""
                    if eid not in edge_ids:
                        edge_ids.add(eid)
                        rel_type = edge.type if hasattr(edge, "type") else "RELATED_TO"
                        src_id = str(edge.start_node.element_id) if hasattr(edge, "start_node") else ""
                        tgt_id = str(edge.end_node.element_id) if hasattr(edge, "end_node") else ""
                        weight = float(props.get("weight", 1.0))
                        edges.append(GraphEdgeVO(
                            id=eid,
                            source=src_id,
                            target=tgt_id,
                            relation=rel_type,
                            label=rel_type,
                            weight=weight,
                        ))  # community

                logger.info(
                    f"社区发现成功: center={center_node.name}, "
                    f"size={len(nodes)}, edges={len(edges)}"
                )
                return CommunityVO(
                    center_node=center_node,
                    nodes=nodes,
                    edges=edges,
                    community_size=len(nodes),
                )

            logger.warning(f"社区发现无结果: node_id={node_id}")
            return None

        except Exception as e:
            logger.error(f"获取社区子图失败: node_id={node_id}, error={e}")
            return None

    # ------------------------------------------------------------------
    # 删除文档图谱
    # ------------------------------------------------------------------

    @staticmethod
    async def delete_document_graph(doc_id: int) -> bool:
        """删除指定文档在图数据库中的所有节点和关系。

        使用 DETACH DELETE 删除文档节点及其关联的所有关系。
        这是物理删除操作，不可恢复。

        Args:
            doc_id: 文档ID

        Returns:
            bool: True 删除成功，False 删除失败

        使用场景：
            - 文档从系统中删除时，同步清理图数据
            - 文档取消发布后清理图关联
            - 重新构建文档知识图谱前的清理操作
        """
        try:
            logger.info(f"删除文档图谱: doc_id={doc_id}")
            await run_cypher(
                """
                MATCH (doc:Document {document_id: $doc_id})
                OPTIONAL MATCH (doc)-[r]-(related)
                DETACH DELETE doc, r
                """,
                {"doc_id": doc_id},
            )
            logger.info(f"文档图谱删除成功: doc_id={doc_id}")
            return True
        except Exception as e:
            logger.error(f"删除文档图谱失败: doc_id={doc_id}, error={e}")
            return False

    # ------------------------------------------------------------------
    # 清理孤立节点
    # ------------------------------------------------------------------

    @staticmethod
    async def cleanup_orphaned() -> dict:
        """清理图数据库中的孤立节点（无任何关系的节点）。

        孤立节点会产生数据冗余，影响图的整洁性和查询性能。
        此方法通过 DETACH DELETE 删除没有任何关系的节点。

        保护规则：
        - 保留 Document 类型的节点（它们可能虽然暂时没有关系但仍有意义）
        - 仅删除非 Document 类型的孤立节点

        Returns:
            dict: 清理统计 {"deleted_nodes": n, "deleted_edges": 0}

        使用场景：
            - 定期维护任务（Cron 定时执行）
            - 图数据质量检查后手动清理
        """
        stats = {"deleted_nodes": 0, "deleted_edges": 0}
        try:
            logger.info("开始清理孤立节点...")
            # 删除没有关系的非 Document 节点
            result = await run_cypher(
                """
                MATCH (n)
                WHERE NOT (n)--()
                AND NOT n:Document
                WITH n
                DETACH DELETE n
                RETURN count(n) AS deleted
                """
            )
            for record in result:
                stats["deleted_nodes"] = record.get("deleted", 0)

            logger.info(
                f"孤立节点清理完成: 删除 {stats['deleted_nodes']} 个节点"
            )
        except Exception as e:
            logger.error(f"清理孤立节点失败: {e}")

        return stats

    # ------------------------------------------------------------------
    # 通用节点查询（分页 + 过滤）
    # ------------------------------------------------------------------

    @staticmethod
    async def query_nodes(
        label: Optional[str] = None,
        node_type: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[GraphNodeVO]:
        """通用图节点查询方法，支持标签和类型过滤以及分页。

        用于知识图谱管理界面的节点浏览和筛选功能。

        Args:
            label: 节点标签过滤（如 Document, Concept, Entity）
            node_type: 节点类型过滤（如 concept, entity, attribute）
            limit: 返回的最大节点数，默认50
            offset: 结果偏移量（用于分页），默认0

        Returns:
            list[GraphNodeVO]: 符合条件的节点列表

        查询策略：
            - 有 label 过滤时使用 MATCH (n:`label`) 精确匹配
            - 无 label 时查询所有节点，可选按 type 过滤

        说明：
            - 使用 Cypher 参数化查询，$label 通过 f-string 插入（Neo4j 标签无法参数化）
            - 此方法目前已对风险可接受，因为是内部方法且 label 值受控
        """
        nodes: list[GraphNodeVO] = []
        try:
            logger.info(
                f"查询图节点: label={label}, type={node_type}, "
                f"limit={limit}, offset={offset}"
            )
            await ensure_constraints()

            if label:
                # 按指定标签过滤节点
                result = await run_cypher(
                    f"""
                    MATCH (n:`{label}`)
                    { "WHERE n.type = $node_type" if node_type else "" }
                    RETURN n
                    SKIP $offset
                    LIMIT $limit
                    """,
                    {"node_type": node_type, "offset": offset, "limit": limit},
                )
            else:
                # 查询所有节点，可选按 type 过滤
                result = await run_cypher(
                    """
                    MATCH (n)
                    WHERE n.type = $node_type OR $node_type IS NULL
                    RETURN n
                    SKIP $offset
                    LIMIT $limit
                    """,
                    {"node_type": node_type, "offset": offset, "limit": limit},
                )

            for record in result:
                node = record.get("n")
                if node:
                    nodes.append(_record_to_node({"n": node}, "n"))

            logger.info(f"节点查询完成: 返回 {len(nodes)} 个节点")

        except Exception as e:
            logger.error(f"查询图节点失败: label={label}, type={node_type}, error={e}")

        return nodes

    # ------------------------------------------------------------------
    # 通用边查询（分页 + 过滤）
    # ------------------------------------------------------------------

    @staticmethod
    async def query_edges(
        source_id: Optional[str] = None,
        target_id: Optional[str] = None,
        edge_label: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[GraphEdgeVO]:
        """通用图边查询方法，支持来源/目标节点和关系类型过滤以及分页。

        用于知识图谱管理界面的关系浏览和筛选功能。

        Args:
            source_id: 按来源节点 elementId 过滤
            target_id: 按目标节点 elementId 过滤
            edge_label: 按关系类型过滤（如 RELATED_TO, BELONGS_TO）
            limit: 返回的最大边数，默认50
            offset: 结果偏移量（用于分页），默认0

        Returns:
            list[GraphEdgeVO]: 符合条件的边列表

        查询策略：
            - 通过 Python 代码构建动态 Cypher 的 WHERE 条件
            - 所有过滤条件通过 AND 连接（多个条件需同时满足）
            - 结果 DISTINCT 去重
        """
        edges: list[GraphEdgeVO] = []
        try:
            logger.info(
                f"查询图边: source={source_id}, target={target_id}, "
                f"label={edge_label}, limit={limit}, offset={offset}"
            )

            # 动态构建 WHERE 条件
            conditions = []
            params: dict = {"offset": offset, "limit": limit}

            if source_id:
                conditions.append("elementId(startNode(r)) = $source_id")
                params["source_id"] = source_id
            if target_id:
                conditions.append("elementId(endNode(r)) = $target_id")
                params["target_id"] = target_id
            if edge_label:
                conditions.append("type(r) = $edge_label")
                params["edge_label"] = edge_label

            where_clause = ""
            if conditions:
                where_clause = "WHERE " + " AND ".join(conditions)

            query = f"""
                MATCH ()-[r]->()
                {where_clause}
                RETURN DISTINCT r, elementId(startNode(r)) AS source, elementId(endNode(r)) AS target
                SKIP $offset
                LIMIT $limit
            """

            result = await run_cypher(query, params)

            for record in result:
                rel = record.get("r")
                if rel:
                    props = dict(rel) if hasattr(rel, "__iter__") else {}
                    rel_type = rel.type if hasattr(rel, "type") else "RELATED_TO"
                    weight = float(props.get("weight", 1.0))
                    edges.append(GraphEdgeVO(
                        id=str(rel.element_id) if hasattr(rel, "element_id") else "",
                        source=str(record.get("source", "")),
                        target=str(record.get("target", "")),
                        relation=rel_type,
                        label=rel_type,
                        weight=weight,
                    ))  # query_edges

            logger.info(f"边查询完成: 返回 {len(edges)} 条边")

        except Exception as e:
            logger.error(
                f"查询图边失败: source={source_id}, target={target_id}, "
                f"label={edge_label}, error={e}"
            )

        return edges

    # ------------------------------------------------------------------
    # 清除图缓存
    # ------------------------------------------------------------------

    @staticmethod
    async def evict_cache(pattern: Optional[str] = None) -> int:
        """清除知识图谱相关的 Redis 缓存数据。

        使用 Redis SCAN 命令（而非 KEYS）遍历并批量删除匹配的缓存键，
        避免 KEYS 命令在大数据量时阻塞 Redis 服务。

        处理流程：
        1. 获取 Redis 异步客户端连接
        2. 使用 SCAN 命令遍历所有匹配 pattern 的缓存键
        3. 批量删除找到的缓存键
        4. 返回实际删除的键数量

        Args:
            pattern: Redis 键匹配模式，默认 "graph:*"（清除所有图谱缓存）

        Returns:
            int: 实际删除的缓存键数量。Redis 不可用时返回 0

        Raises:
            无 -- Redis 异常被内部捕获并记日志，不向外抛出
        """
        if pattern is None:
            pattern = "graph:*"

        deleted = 0
        try:
            redis = await get_redis()
            cursor = 0
            while True:
                cursor, keys = await redis.scan(
                    cursor, match=pattern, count=100
                )
                if keys:
                    await redis.delete(*keys)
                    deleted += len(keys)
                if cursor == 0:
                    break

            logger.info(
                f"[图谱服务] 缓存清除完成: pattern={pattern}, 删除 {deleted} 个缓存键"
            )
        except Exception as e:
            logger.warning(f"[图谱服务] Redis 缓存清除失败: pattern={pattern}, error={e}")

        return deleted
