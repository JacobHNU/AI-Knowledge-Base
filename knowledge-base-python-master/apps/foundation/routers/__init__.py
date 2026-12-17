"""基础服务模块路由集合。

导出所有 Foundation 子模块的路由器对象，供 main.py 注册使用。
包含以下子模块:
  - notification_router: 通知管理
  - notification_template_router: 通知模板管理（NEW）
  - system_config_router: 系统配置管理
  - dict_router: 数据字典管理
  - settings_router: 系统设置管理
  - operation_log_router: 操作日志管理
"""
from .notification_router import router as notification_router
from .notification_template_router import router as notification_template_router
from .system_config_router import router as system_config_router
from .dict_router import router as dict_router
from .settings_router import router as settings_router
from .operation_log_router import router as operation_log_router

__all__ = [
    "notification_router",
    "notification_template_router",
    "system_config_router",
    "dict_router",
    "settings_router",
    "operation_log_router",
]
