"""基础模块 Pydantic 数据模型（DTO / VO）—— 与 Java DTO/VO 一一对应。

包含通知模板、通知消息、数据字典、操作日志、系统设置和
系统配置等全部数据校验和序列化模型。
"""
from .notification_template import (
    NotificationTemplateCreate,
    NotificationTemplateUpdate,
    NotificationTemplateVO,
    NotificationTemplateQueryDTO,
    TemplateTestSendDTO,
)
from .notification import (
    NotificationCreateDTO,
    NotificationVO,
    NotificationQueryDTO,
)
from .dict import (
    DictCreateDTO,
    DictUpdateDTO,
    DictDataDTO,
    DictDataUpdateDTO,
    DictDataVO,
    DictVO,
)
from .operation_log import (
    OperationLogVO,
    OperationLogQueryDTO,
)
from .settings import (
    SettingItemDTO,
    SettingsDTO,
    SettingItemVO,
    SettingsVO,
    SystemStatusVO,
)
from .system_config import (
    SystemConfigCreateDTO,
    SystemConfigUpdateDTO,
    SystemConfigVO,
)

__all__ = [
    "NotificationTemplateCreate",
    "NotificationTemplateUpdate",
    "NotificationTemplateVO",
    "NotificationTemplateQueryDTO",
    "TemplateTestSendDTO",
    "NotificationCreateDTO",
    "NotificationVO",
    "NotificationQueryDTO",
    "DictCreateDTO",
    "DictUpdateDTO",
    "DictDataDTO",
    "DictDataUpdateDTO",
    "DictDataVO",
    "DictVO",
    "OperationLogVO",
    "OperationLogQueryDTO",
    "SettingItemDTO",
    "SettingsDTO",
    "SettingItemVO",
    "SettingsVO",
    "SystemStatusVO",
    "SystemConfigCreateDTO",
    "SystemConfigUpdateDTO",
    "SystemConfigVO",
]
