"""文本分块服务 - 使用LangChain RecursiveCharacterTextSplitter实现智能文本分块。

文本分块是RAG系统的第一步，将长文档分割成适合向量检索的短文本片段。
采用递归字符分割策略，按照段落、句子、标点等自然边界进行分割，
并在相邻分块之间保持重叠，以避免语义信息在边界处丢失。
"""

from typing import List
import time

from langchain_text_splitters import RecursiveCharacterTextSplitter
from loguru import logger

from apps.ai.rag.models import DocumentChunk


def _get_splitter(chunk_size: int = 512, overlap: int = 64) -> RecursiveCharacterTextSplitter:
    """获取配置好的LangChain递归字符分割器实例。

    分割器按优先级依次尝试以下分隔符：
    \n\n（段落） -> \n（换行） -> 。（中文句号） -> .（英文句号） -> ；（中文分号） -> ;（英文分号） -> ，（中文逗号） -> ,（英文逗号） -> 空格 -> 单字符

    Args:
        chunk_size: 每个分块的最大字符数，默认512。
        overlap: 相邻分块之间的重叠字符数，默认64。

    Returns:
        RecursiveCharacterTextSplitter: 配置好的分割器。
    """
    return RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=overlap,
        separators=["\n\n", "\n", "。", ".", "；", ";", "，", ",", " ", ""],
        length_function=len,
        is_separator_regex=False,
    )


def chunk_text(text: str, chunk_size: int = 512, overlap: int = 64) -> List[str]:
    """将文本分割成指定大小的分块列表。

    使用LangChain的RecursiveCharacterTextSplitter进行智能分块，
    尽量在自然边界（段落、句子）处分割。

    Args:
        text: 输入的原始文本。
        chunk_size: 每个分块的最大字符数，默认512。
        overlap: 相邻分块之间的重叠字符数，默认64。

    Returns:
        List[str]: 分块文本列表，已过滤空块并去除首尾空白。
    """
    if not text or not text.strip():
        logger.debug("分块文本为空，返回空列表")
        return []

    splitter = _get_splitter(chunk_size, overlap)
    chunks = splitter.split_text(text)

    # 过滤空白分块
    result = [chunk.strip() for chunk in chunks if chunk.strip()]
    logger.debug(f"文本分块完成: 原文本长度={len(text)}, 分块数={len(result)}, 块大小={chunk_size}, 重叠={overlap}")
    return result


def chunk_document(doc_id: int, content: str, chunk_size: int = 512, overlap: int = 64, extra_metadata: dict = None) -> List[DocumentChunk]:
    """为文档创建带元数据的DocumentChunk对象列表。

    对应 Java 的分块流程，每个 chunk 包含 top-level 字段
    （document_title, heading, publish_time）和嵌套 metadata 字典。

    Args:
        doc_id: 文档ID。
        content: 文档完整文本内容。
        chunk_size: 每个分块的最大字符数，默认512。
        overlap: 相邻分块之间的重叠字符数，默认64。
        extra_metadata: 要附加到每个分块的额外元数据字典。
            支持 document_title, heading, publish_time 等字段。

    Returns:
        List[DocumentChunk]: DocumentChunk对象列表，每个包含文本、向量空间和元数据。
    """
    logger.info(f"开始文档分块: doc_id={doc_id}, content_len={len(content)}, chunk_size={chunk_size}, overlap={overlap}")
    t_start = time.time()

    chunks = chunk_text(content, chunk_size, overlap)
    metadata = extra_metadata or {}

    # 提取 top-level 字段（与 Java DocumentChunk 对齐）
    document_title = metadata.pop("document_title", None)
    heading = metadata.pop("heading", None)
    publish_time = metadata.pop("publish_time", None)

    document_chunks = []
    for i, chunk_content in enumerate(chunks):
        chunk = DocumentChunk(
            doc_id=doc_id,
            chunk_id=f"{doc_id}_chunk_{i}",
            content=chunk_content,
            document_title=document_title,
            heading=heading,
            publish_time=publish_time,
            metadata={
                "doc_id": doc_id,
                "chunk_index": i,
                "total_chunks": len(chunks),
                "char_count": len(chunk_content),
                **metadata,
            },
        )
        document_chunks.append(chunk)

    elapsed = time.time() - t_start
    logger.info(f"文档分块完成: doc_id={doc_id}, 总块数={len(document_chunks)}, elapsed={elapsed:.2f}s, avg_chunk_len={sum(c.char_count for c in document_chunks)//max(len(document_chunks),1)}")
    return document_chunks
