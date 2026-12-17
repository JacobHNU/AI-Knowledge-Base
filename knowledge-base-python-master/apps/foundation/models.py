"""
基础服务数据模型 - 匹配 kb_foundation 数据库实际表结构。
"""
from datetime import datetime
from typing import Optional
from sqlalchemy import String, Integer, BigInteger, Text, DateTime
from sqlalchemy.orm import Mapped, mapped_column

from common.base_model import FullAuditModel


class Notification(FullAuditModel):
    """通知实体 - kb_notification 表。"""
    __tablename__ = "kb_notification"

    user_id: Mapped[int] = mapped_column(
        BigInteger, index=True, comment="接收通知的用户ID"
    )
    user_name: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="接收通知的用户名"
    )
    notification_type: Mapped[str] = mapped_column(
        String(20), index=True, comment="通知类型"
    )
    title: Mapped[str] = mapped_column(String(200), comment="通知标题")
    content: Mapped[str] = mapped_column(Text, comment="通知内容")
    link: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="跳转链接"
    )
    related_type: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="关联类型"
    )
    related_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, comment="关联ID"
    )
    is_read: Mapped[int] = mapped_column(
        Integer, default=0, index=True, comment="是否已读：0=未读，1=已读"
    )
    read_time: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True, comment="阅读时间"
    )


class NotificationTemplate(FullAuditModel):
    """通知模板实体 - kb_notification_template 表。"""
    __tablename__ = "kb_notification_template"

    template_code: Mapped[str] = mapped_column(
        String(100), unique=True, comment="模板编码"
    )
    template_name: Mapped[str] = mapped_column(String(200), comment="模板名称")
    notification_type: Mapped[str] = mapped_column(
        String(50), index=True, comment="通知类型"
    )
    title: Mapped[str] = mapped_column(String(500), comment="模板标题")
    content: Mapped[str] = mapped_column(Text, comment="模板内容")
    variables: Mapped[Optional[str]] = mapped_column(
        String(1000), nullable=True, default="[]", comment="模板变量列表（JSON数组）"
    )
    description: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="描述"
    )
    is_active: Mapped[Optional[int]] = mapped_column(
        Integer, default=1, index=True, comment="是否启用"
    )


class SystemConfig(FullAuditModel):
    """系统配置实体 - kb_system_config 表。"""
    __tablename__ = "kb_system_config"

    config_key: Mapped[str] = mapped_column(
        String(100), unique=True, comment="配置键名"
    )
    config_value: Mapped[str] = mapped_column(Text, comment="配置值")
    config_type: Mapped[str] = mapped_column(
        String(20), default="string", comment="配置值类型：string/number/boolean/json"
    )
    category: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, index=True, comment="配置分类"
    )
    description: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="配置说明"
    )
    is_public: Mapped[int] = mapped_column(
        Integer, default=0, comment="是否公开：0=私有，1=公开"
    )


class Dict(FullAuditModel):
    """字典实体 - kb_dict 表。"""
    __tablename__ = "kb_dict"

    dict_code: Mapped[str] = mapped_column(String(50), unique=True, comment="字典编码")
    dict_name: Mapped[str] = mapped_column(String(100), comment="字典名称")
    dict_type: Mapped[str] = mapped_column(String(50), index=True, comment="字典类型")
    description: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="描述"
    )
    sort: Mapped[int] = mapped_column(Integer, default=0, comment="排序号")
    status: Mapped[int] = mapped_column(Integer, default=1, comment="状态：0=禁用，1=正常")


class DictData(FullAuditModel):
    """字典数据实体 - kb_dict_data 表。"""
    __tablename__ = "kb_dict_data"

    dict_id: Mapped[int] = mapped_column(BigInteger, index=True, comment="关联字典ID")
    dict_code: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="字典编码（冗余）"
    )
    dict_label: Mapped[str] = mapped_column(String(100), comment="字典标签")
    dict_value: Mapped[str] = mapped_column(String(200), comment="字典值")
    dict_sort: Mapped[int] = mapped_column(Integer, default=0, comment="排序号")
    css_class: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, comment="样式类名"
    )
    is_default: Mapped[int] = mapped_column(
        Integer, default=0, comment="是否默认：0=否，1=是"
    )
    status: Mapped[int] = mapped_column(Integer, default=1, comment="状态：0=禁用，1=正常")


class OperationLog(FullAuditModel):
    """操作日志实体 - kb_operation_log 表。"""
    __tablename__ = "kb_operation_log"

    module: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True, index=True, comment="操作模块"
    )
    operation_type: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="操作类型"
    )
    operation_desc: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="操作描述"
    )
    request_method: Mapped[Optional[str]] = mapped_column(
        String(10), nullable=True, comment="请求方法"
    )
    request_url: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="请求URL"
    )
    request_params: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, comment="请求参数"
    )
    response_result: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, comment="响应结果"
    )
    user_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True, index=True, comment="操作用户ID"
    )
    username: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="操作用户名"
    )
    ip_address: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True, comment="IP地址"
    )
    location: Mapped[Optional[str]] = mapped_column(
        String(200), nullable=True, comment="IP归属地"
    )
    user_agent: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True, comment="用户代理"
    )
    execute_time: Mapped[Optional[int]] = mapped_column(
        Integer, nullable=True, comment="执行耗时（毫秒）"
    )
    status: Mapped[int] = mapped_column(
        Integer, default=1, index=True, comment="操作状态：0=失败，1=成功"
    )
    error_msg: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, comment="错误信息"
    )
