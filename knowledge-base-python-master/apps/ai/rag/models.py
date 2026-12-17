"""RAG数据模型 - 文档分块(DocumentChunk)、搜索结果(SearchResult)、RAG响应(RAGResponse)。

定义了RAG系统中文档分块、搜索排名和问答响应的核心数据结构。
使用Python dataclass而非SQLAlchemy模型，因为分块数据存储在Elasticsearch中。
"""

from typing import Optional, List, Dict, Any
from dataclasses import dataclass, field


@dataclass
class DocumentChunk:
    """文档分块 - 文档经分块器处理后的一个文本片段。

    每个分块包含原始文本、向量嵌入和元数据，
    用于在Elasticsearch中进行向量索引和相似度搜索。

    对应 Java DocumentChunk 实体，支持 top-level 字段映射
    （document_id, document_title, heading, publish_time 等），
    同时保留 metadata 字典用于扩展信息。

    Attributes:
        doc_id: 所属文档ID。
        chunk_id: 唯一分块标识符，格式为 "{doc_id}_chunk_{index}"。
        content: 分块的文本内容。
        embedding: 向量嵌入（浮点数列表），存储在ES的dense_vector字段。
        metadata: 元数据字典，包含分块索引、总块数、字符数等信息。
        document_title: 文档标题（对应 Java DocumentChunk.documentTitle）。
        heading: 所属章节标题（对应 Java DocumentChunk.heading）。
        publish_time: 文档发布时间（对应 Java DocumentChunk.publishTime）。
    """
    doc_id: int
    chunk_id: str  # 唯一分块标识符，如 "{doc_id}_chunk_0"
    content: str
    embedding: Optional[List[float]] = None  # 向量嵌入，1024维
    metadata: Dict[str, Any] = field(default_factory=dict)  # 元数据（扩展信息）
    document_title: Optional[str] = None  # 文档标题
    heading: Optional[str] = None  # 所属章节标题
    publish_time: Optional[str] = None  # 发布时间

    @property
    def char_count(self) -> int:
        """分块字符数（与 metadata["char_count"] 一致）。

        供统计/日志使用（此前 chunking_service 直接访问该属性导致 AttributeError，
        使整条 RAG 索引流水线失败）。
        """
        return len(self.content or "")

    def to_es_doc(self) -> Dict[str, Any]:
        """将分块转换为Elasticsearch文档格式。

        对应 Java VectorIndexServiceImpl.buildDocMap()，
        包含 top-level 字段和 metadata 嵌套对象。

        Returns:
            Dict: ES索引文档格式。
        """
        doc = {
            "doc_id": self.doc_id,
            "document_id": self.doc_id,
            "chunk_id": self.chunk_id,
            "content": self.content,
            "embedding": self.embedding,
            "metadata": self.metadata,
        }
        # 与 Java buildDocMap 对齐的 top-level 字段
        if self.document_title:
            doc["document_title"] = self.document_title
        if self.heading:
            doc["heading"] = self.heading
        if self.publish_time:
            doc["publish_time"] = self.publish_time
        return doc


@dataclass
class SearchResult:
    """RAG搜索结果项 - 一次检索返回的单个匹配分块。

    Attributes:
        doc_id: 源文档ID。
        chunk_id: 分块唯一标识符。
        content: 分块文本内容（部分或完整）。
        score: 相关性得分（RRF融合后的综合得分）。
        metadata: 分块元数据。
    """
    doc_id: int
    chunk_id: str
    content: str
    score: float  # RRF融合得分
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class RAGResponse:
    """RAG对话响应 - 包含AI回答和引文来源。

    Attributes:
        answer: AI基于文档内容生成的回答。
        sources: 引文来源列表，每个来源包含 doc_id、chunk_id、content_snippet、score。
        conversation_id: 对话ID（可选）。
        message_id: 消息ID（可选）。
    """
    answer: str  # AI生成的回答
    sources: List[Dict[str, Any]]  # 引文来源 [{doc_id, chunk_id, content_snippet, score}]
    conversation_id: Optional[int] = None
    message_id: Optional[int] = None
