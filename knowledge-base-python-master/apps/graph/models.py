"""知识图谱 Pydantic 数据模型（视图对象） - 对应 Java GraphNodeVO, GraphEdgeVO, GraphDataVO 等。

该模块定义了知识图谱可视化所需的全部响应数据结构，所有模型均为 Pydantic BaseModel，
用于 Neo4j 查询结果的数据封装和 JSON 序列化。

这些是 VO（值对象/视图对象），不是 SQLAlchemy 模型。它们仅用于 HTTP 响应数据传输，
不直接与数据库交互。

模型列表：
- GraphNodeVO: 图节点视图对象（文档、概念、实体等）
- GraphEdgeVO: 图边/关系视图对象
- GraphDataVO: 完整图数据（节点 + 边的集合）
- GraphPathVO: 两点之间的路径
- NodeRelationsVO: 节点的出入关系
- CommunityVO: 社区/子图数据
- NodeSearchResultVO: 节点搜索结果

对应 Java 包: com.enterprise.kb.graph.vo
"""

from typing import Any, Optional

from pydantic import BaseModel, Field
from loguru import logger


class GraphNodeVO(BaseModel):
    """图节点视图对象 - 对应 Java GraphNodeVO。

    代表知识图谱中的一个节点，可以是文档、概念、实体、分类或标签。

    数据来源：Neo4j 图数据库的节点（Node）对象。
    从 Cypher 查询结果的 node 属性中提取。

    Attributes:
        id: 节点唯一标识（Neo4j elementId 或自定义业务ID）
        label: 节点标签（如 Document, Concept, Entity, Category, Tag）
        name: 节点显示名称（取自 properties.name 或 properties.title）
        type: 节点类型（concept 概念 / entity 实体 / attribute 属性）
        size: 节点大小（前端可视化用，根据标签类型映射）
        color: 节点颜色（前端可视化用，根据标签类型映射）
        properties: 节点的所有属性键值对
        documentId: 关联的文档ID（仅 Document/Chunk 类型节点有值）
    """

    id: str = Field(..., description="节点 Neo4j elementId 或业务ID")
    label: str = Field(..., description="节点标签，如 Document, Concept, Person")
    name: str = Field(..., description="节点显示名称")
    type: str = Field(default="concept", description="节点类型: concept/entity/attribute")
    size: int = Field(default=20, description="节点大小（前端可视化用）")
    color: str = Field(default="#95de64", description="节点颜色（前端可视化用）")
    properties: dict[str, Any] = Field(default_factory=dict, description="节点附加属性键值对")
    documentId: Optional[str] = Field(default=None, description="关联的文档ID")

    def model_post_init(self, __context) -> None:
        """模型初始化后的回调，记录节点信息日志。"""
        logger.trace(
            f"GraphNodeVO 创建: id={self.id}, label={self.label}, name={self.name}"
        )


class GraphEdgeVO(BaseModel):
    """图边/关系视图对象 - 对应 Java GraphEdgeVO。

    代表知识图谱中两个节点之间的有向关系。

    数据来源：Neo4j 图数据库的关系（Relationship）对象。
    从 Cypher 查询结果的 relationship 属性中提取。

    Attributes:
        id: 关系唯一标识（Neo4j elementId）
        source: 起始节点ID
        target: 目标节点ID
        relation: 关系类型名称（用于前端展示，如 RELATED_TO, BELONGS_TO）
        label: 关系显示标签（与 relation 相同）
        weight: 关系权重（用于前端可视化边粗细，默认为 1.0）
    """

    id: str = Field(default="", description="关系 Neo4j elementId")
    source: str = Field(..., description="起始节点ID")
    target: str = Field(..., description="目标节点ID")
    relation: str = Field(default="", description="关系类型名称")
    label: str = Field(default="", description="关系类型，与 relation 相同")
    weight: float = Field(default=1.0, description="关系权重")

    def model_post_init(self, __context) -> None:
        """模型初始化后的回调，记录边信息日志。"""
        logger.trace(
            f"GraphEdgeVO 创建: id={self.id}, {self.source} --[{self.label}]--> {self.target}"
        )


class GraphDataVO(BaseModel):
    """完整图数据 - 对应 Java GraphDataVO。

    包含一组节点和边，用于前端 ECharts/D3.js 等可视化库渲染知识图谱。

    Attributes:
        nodes: 图节点列表（去重）
        edges: 图关系列表（去重）
        nodeCount: 节点总数
        edgeCount: 关系总数
    """

    nodes: list[GraphNodeVO] = Field(default_factory=list)
    edges: list[GraphEdgeVO] = Field(default_factory=list)
    nodeCount: int = Field(default=0, description="节点总数")
    edgeCount: int = Field(default=0, description="关系总数")

    def model_post_init(self, __context) -> None:
        """模型初始化后的回调，记录数据规模日志。"""
        logger.debug(
            f"GraphDataVO 创建: nodes={len(self.nodes)}, edges={len(self.edges)}"
        )


class GraphPathVO(BaseModel):
    """节点间路径 - 对应 Java GraphPathVO。

    表示两个节点之间的最短路径或指定深度的路径。

    Attributes:
        nodes: 路径经过的节点序列（按路径顺序）
        edges: 路径经过的关系序列（按路径顺序）
        length: 路径长度（经过的关系数量）
    """

    nodes: list[GraphNodeVO] = Field(default_factory=list)
    edges: list[GraphEdgeVO] = Field(default_factory=list)
    length: int = 0

    def model_post_init(self, __context) -> None:
        """模型初始化后的回调，记录路径信息日志。"""
        logger.debug(
            f"GraphPathVO 创建: length={self.length}, "
            f"nodes={len(self.nodes)}, edges={len(self.edges)}"
        )


class NodeRelationsVO(BaseModel):
    """节点关系信息 - 对应 Java NodeRelationsVO。

    展示一个节点的所有出入关系，用于节点详情面板。

    Attributes:
        node: 中心节点对象
        incoming: 传入关系列表（其他节点指向该节点）
            - source_id: 来源节点ID
            - source_name: 来源节点名称
            - source_label: 来源节点标签
            - relation_type: 关系类型
            - relation_props: 关系属性
        outgoing: 传出关系列表（该节点指向其他节点）
            - target_id: 目标节点ID
            - target_name: 目标节点名称
            - target_label: 目标节点标签
            - relation_type: 关系类型
            - relation_props: 关系属性
    """

    node: GraphNodeVO
    incoming: list[dict[str, Any]] = Field(default_factory=list)
    outgoing: list[dict[str, Any]] = Field(default_factory=list)

    def model_post_init(self, __context) -> None:
        """模型初始化后的回调，记录关系规模日志。"""
        logger.debug(
            f"NodeRelationsVO 创建: node={self.node.name}, "
            f"incoming={len(self.incoming)}, outgoing={len(self.outgoing)}"
        )


class CommunityVO(BaseModel):
    """社区/子图数据 - 对应 Java CommunityVO。

    展示以某节点为中心的社区子图，包含指定深度范围内的节点和关系。

    Attributes:
        center_node: 社区中心节点
        nodes: 子图中的所有节点（包含中心节点）
        edges: 子图中的所有关系
        community_size: 社区大小（节点数量）
    """

    center_node: GraphNodeVO
    nodes: list[GraphNodeVO] = Field(default_factory=list)
    edges: list[GraphEdgeVO] = Field(default_factory=list)
    community_size: int = 0

    def model_post_init(self, __context) -> None:
        """模型初始化后的回调，记录社区规模日志。"""
        logger.debug(
            f"CommunityVO 创建: center={self.center_node.name}, "
            f"size={self.community_size}"
        )


class NodeSearchResultVO(BaseModel):
    """节点搜索结果 - 对应 Java NodeSearchResultVO。

    知识图谱节点搜索的返回结果。

    Attributes:
        nodes: 匹配的节点列表
        total: 匹配的节点总数
    """

    nodes: list[GraphNodeVO] = Field(default_factory=list)
    total: int = 0

    def model_post_init(self, __context) -> None:
        """模型初始化后的回调，记录搜索结果日志。"""
        logger.debug(
            f"NodeSearchResultVO 创建: total={self.total}, returned={len(self.nodes)}"
        )
