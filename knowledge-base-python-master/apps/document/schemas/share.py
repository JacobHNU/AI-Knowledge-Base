"""分享 DTO 和 VO —— 与 Java DocumentShareController 请求/响应对象完全对应。

包含分享创建、访问的 DTO，以及分享详情、分页等 VO。
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class ShareCreateDTO(BaseModel):
    """创建分享的请求 DTO —— 对应 Java ShareDTO。

    支持多种分享类型和过期策略。
    通过 populate_by_name 同时接受 camelCase 和 snake_case 字段名。

    过期类型：
        - 1=永久有效
        - 2=按天数计算
        - 3=指定到期日期
    """

    model_config = {"populate_by_name": True}

    document_id: int = Field(..., ge=1, alias="documentId", description="被分享的文档 ID")
    share_type: int = Field(default=1, ge=1, le=2, alias="shareType", description="分享类型: 1=链接分享, 2=密码保护分享")
    expire_type: int = Field(default=1, ge=1, le=3, alias="expireType", description="过期类型: 1=永久, 2=按天数, 3=指定日期")
    expire_time: Optional[datetime] = Field(default=None, alias="expireTime", description="过期时间（当 expire_type=3 时）")
    expire_days: Optional[int] = Field(default=None, ge=1, alias="expireDays", description="有效天数（当 expire_type=2 时）")
    access_limit: int = Field(default=0, ge=0, alias="accessLimit", description="访问次数上限: 0=无限制")
    require_password: int = Field(default=0, ge=0, le=1, alias="requirePassword", description="是否密码保护: 0=否, 1=是")
    password: Optional[str] = Field(default=None, min_length=4, max_length=20, description="明文密码（服务端会哈希后存储）")
    description: Optional[str] = Field(default=None, max_length=500, description="分享描述")


class ShareUpdateDTO(BaseModel):
    """更新分享设置的请求 DTO —— 对应 Java ShareDTO（更新场景）。

    所有字段均可选，仅更新传入的非空字段（对齐 Java
    ``DocumentShareServiceImpl.updateShare`` 的语义）。

    注意：``document_id`` 不参与更新（分享创建后不允许换绑文档）。
    """

    model_config = {"populate_by_name": True}

    share_type: Optional[int] = Field(
        default=None, ge=1, le=2, alias="shareType", description="分享类型: 1=链接分享, 2=密码保护分享"
    )
    expire_type: Optional[int] = Field(
        default=None, ge=1, le=3, alias="expireType", description="过期类型: 1=永久, 2=按天数, 3=指定日期"
    )
    expire_time: Optional[datetime] = Field(
        default=None, alias="expireTime", description="过期时间（expire_type=3 时）"
    )
    expire_days: Optional[int] = Field(
        default=None, ge=1, alias="expireDays", description="有效天数（expire_type=2 时）"
    )
    access_limit: Optional[int] = Field(
        default=None, ge=0, alias="accessLimit", description="访问次数上限: 0=无限制"
    )
    require_password: Optional[int] = Field(
        default=None, ge=0, le=1, alias="requirePassword", description="是否密码保护: 0=否, 1=是"
    )
    password: Optional[str] = Field(
        default=None, min_length=4, max_length=20, description="明文密码（服务端会哈希后存储）"
    )
    description: Optional[str] = Field(default=None, max_length=500, description="分享描述")
    status: Optional[int] = Field(
        default=None, ge=0, le=2, description="状态: 0=停用, 1=活跃, 2=已过期"
    )


class ShareAccessDTO(BaseModel):
    """访问分享的请求 DTO —— 对应 Java ShareAccessDTO。

    用于通过分享码/密码访问被分享的文档。
    """

    share_id: Optional[str] = Field(default=None, min_length=1, max_length=36, description="分享 UUID 标识")
    share_code: Optional[str] = Field(default=None, max_length=32, description="分享短码")
    password: Optional[str] = Field(default=None, max_length=20, description="密码（如果分享设置了密码保护）")


class ShareVO(BaseModel):
    """分享详情响应 VO —— 对应 Java ShareVO。

    表示一条完整的分享记录信息。
    """

    id: int
    share_id: str
    document_id: int
    title: str
    share_type: int = 1
    share_code: Optional[str] = None
    share_url: Optional[str] = Field(default=None, description="完整的分享链接 URL（服务端构建）")
    expire_type: int = 1
    expire_time: Optional[datetime] = None
    access_limit: int = 0
    access_count: int = 0
    require_password: int = 0
    sharer_id: int
    sharer_name: Optional[str] = None
    description: Optional[str] = None
    status: int = 1
    share_time: Optional[datetime] = None
    created_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class ShareQueryDTO(BaseModel):
    """分享列表查询 DTO —— 对应 Java ShareQueryDTO。

    用于按条件筛选分享记录。
    """

    current: int = Field(default=1, ge=1, description="页码")
    size: int = Field(default=10, ge=1, le=100, description="每页条数")
    document_id: Optional[int] = Field(default=None, ge=1, description="按文档 ID 筛选")
    sharer_id: Optional[int] = Field(default=None, ge=1, description="按分享者 ID 筛选")
    status: Optional[int] = Field(default=None, ge=0, le=2, description="状态筛选: 0=停用, 1=活跃, 2=已过期")
    sort_field: Optional[str] = Field(default="created_at", description="排序字段")
    sort_order: Optional[str] = Field(default="desc", description="排序方向: asc / desc")


class SharePageVO(BaseModel):
    """分享分页响应 VO —— 对应 Java SharePageVO。"""

    records: list[ShareVO] = Field(default_factory=list, description="当前页的分享记录列表")
    total: int = Field(default=0, description="符合条件的总记录数")
    size: int = Field(default=10, description="每页条数")
    current: int = Field(default=1, description="当前页码")
    pages: int = Field(default=0, description="总页数")
