"""重建索引相关请求模型。

对应 Java ``ReindexRequestDTO``（RAG 批量重建）以及 KAG 批量构建的请求体。
"""

from typing import List

from pydantic import BaseModel, Field


class ReindexBatchDTO(BaseModel):
    """批量重建请求 DTO。

    同时兼容 camelCase（``documentIds``）与 snake_case（``document_ids``）。
    """

    model_config = {"populate_by_name": True}

    document_ids: List[int] = Field(
        ...,
        alias="documentIds",
        min_length=1,
        description="文档ID列表（不可为空）",
    )
