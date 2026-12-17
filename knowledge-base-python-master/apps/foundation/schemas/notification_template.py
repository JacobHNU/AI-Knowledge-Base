"""通知模板 Pydantic 数据模型 - 与 Java NotificationTemplateController 完全对应。

提供通知模板的创建、更新、查询等请求/响应数据模型。
"""
from typing import Optional
from pydantic import BaseModel, Field


class NotificationTemplateCreate(BaseModel):
    """创建通知模板请求体 - 与 Java NotificationTemplateCreateDTO 对应。

    属性:
        template_code: 模板编码，全局唯一标识
        template_name: 模板名称，用于管理后台展示
        notification_type: 通知渠道类型（EMAIL/SMS/WECHAT/SYSTEM/BROWSER）
        title: 模板标题，支持变量占位符
        content: 模板正文内容，支持变量占位符（如 {username}、{document_title}）
        variables: 模板变量列表，JSON 格式字符串
        description: 模板描述/备注
        is_active: 是否启用（0=停用，1=启用）
    """
    template_code: str = Field(..., max_length=100, description="模板编码，全局唯一")
    template_name: str = Field(..., max_length=200, description="模板名称")
    notification_type: str = Field(..., max_length=20, description="通知类型: EMAIL/SMS/WECHAT/SYSTEM/BROWSER")
    title: str = Field(..., max_length=200, description="模板标题，支持变量占位符")
    content: str = Field(..., description="模板正文内容，支持变量占位符")
    variables: Optional[str] = Field(None, description="模板变量列表(JSON格式)")
    description: Optional[str] = Field(None, max_length=500, description="模板描述")
    is_active: int = Field(default=1, ge=0, le=1, description="是否启用: 0=停用, 1=启用")


class NotificationTemplateUpdate(BaseModel):
    """更新通知模板请求体 - 与 Java NotificationTemplateUpdateDTO 对应。

    所有字段均为可选，仅更新传入的非空字段。
    """
    template_code: Optional[str] = Field(None, max_length=100, description="模板编码")
    template_name: Optional[str] = Field(None, max_length=200, description="模板名称")
    notification_type: Optional[str] = Field(None, max_length=20, description="通知类型")
    title: Optional[str] = Field(None, max_length=200, description="模板标题")
    content: Optional[str] = Field(None, description="模板正文内容")
    variables: Optional[str] = Field(None, description="模板变量列表(JSON格式)")
    description: Optional[str] = Field(None, max_length=500, description="模板描述")
    is_active: Optional[int] = Field(None, ge=0, le=1, description="是否启用")


class NotificationTemplateVO(BaseModel):
    """通知模板视图对象 - 与 Java NotificationTemplateVO 对应。

    用于返回给前端展示的通知模板完整信息。
    """
    id: int
    template_code: Optional[str] = None
    template_name: Optional[str] = None
    notification_type: Optional[str] = None
    title: Optional[str] = None
    content: Optional[str] = None
    variables: Optional[str] = None
    description: Optional[str] = None
    is_active: int = 1
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    class Config:
        from_attributes = True


class NotificationTemplateQueryDTO(BaseModel):
    """通知模板分页查询参数 - 与 Java 分页查询条件对应。

    属性:
        current: 当前页码，从 1 开始
        size: 每页条数，范围 1-100
        notification_type: 按通知类型筛选（可选）
        is_active: 按启用状态筛选（可选）：0=停用, 1=启用, None=全部
    """
    current: int = Field(default=1, ge=1, description="当前页码")
    size: int = Field(default=10, ge=1, le=100, description="每页条数")
    notification_type: Optional[str] = Field(None, description="按通知类型筛选")
    is_active: Optional[int] = Field(None, description="按启用状态筛选")


class TemplateTestSendDTO(BaseModel):
    """模板测试发送请求体 - 用于向指定用户发送模板测试通知。

    属性:
        user_id: 接收测试通知的目标用户 ID
    """
    user_id: int = Field(..., description="目标用户ID")
