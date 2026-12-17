"""系统设置 Pydantic 数据模型 - 与 Java Settings DTO/VO 完全对应。

提供系统设置的批量更新请求体和分组视图对象，
以及系统运行状态的监控数据模型。

对应 Java 类:
  - com.knowledge.base.foundation.vo.SettingsVO
  - com.knowledge.base.foundation.vo.SystemStatusVO
  - com.knowledge.base.foundation.dto.SettingsDTO
"""
from typing import Optional, Dict, Any
from pydantic import BaseModel, Field


class SettingsDTO(BaseModel):
    """批量更新设置请求体 - 与 Java SettingsDTO 完全对应。

    属性:
        section:  设置分组名称: basic/security/storage/notification/ai
        settings: 该分组下的设置字段键值对
    """
    section: str = Field(..., description="设置分组: basic/security/storage/notification/ai")
    settings: Dict[str, Any] = Field(default_factory=dict, description="设置键值对映射")


# ── 兼容旧版 DTO（保留以兼容 __init__.py 导出）──

class SettingItemDTO(BaseModel):
    """单个设置项数据模型（保留兼容）。

    属性:
        config_key:   配置键名
        config_value: 配置值
        config_type:  配置值类型: string/number/boolean/json
        category:     配置分类: SYSTEM/SECURITY/STORAGE/NOTIFICATION/AI
        description:  配置项描述
    """
    config_key: str = Field(..., description="配置键名")
    config_value: str = Field(..., description="配置值")
    config_type: str = Field(default="string", description="配置值类型")
    category: Optional[str] = Field(None, description="配置分类")
    description: Optional[str] = Field(None, description="配置项描述")


class SettingItemVO(BaseModel):
    """单个设置项视图对象（保留兼容）。

    属性:
        config_key:   配置键名
        config_value: 配置值
        config_type:  配置值类型
        description:  配置项描述
    """
    config_key: str = Field(..., description="配置键名")
    config_value: str = Field(..., description="配置值")
    config_type: str = Field(default="string", description="配置值类型")
    description: Optional[str] = Field(None, description="配置项描述")


class SystemStatusVO(BaseModel):
    """系统运行状态视图对象 - 与 Java SystemStatusVO 完全对应。

    属性:
        version:        系统版本号
        runStatus:      运行状态: running/stopped/maintenance
        dbStatus:       数据库连接状态: connected/disconnected
        lastBackupTime: 上次备份时间
        totalStorage:   总存储空间（字节）
        usedStorage:    已用存储空间（字节）
        documentCount:  文档总数
        userCount:      用户总数
        startTime:      系统启动时间
    """
    version: str = Field(default="v2.4.1", description="系统版本号")
    runStatus: str = Field(default="running", description="运行状态")
    dbStatus: str = Field(default="connected", description="数据库连接状态")
    lastBackupTime: str = Field(default="", description="上次备份时间")
    totalStorage: int = Field(default=107374182400, description="总存储空间(字节)")
    usedStorage: int = Field(default=72796356608, description="已用存储空间(字节)")
    documentCount: int = Field(default=2847, description="文档总数")
    userCount: int = Field(default=128, description="用户总数")
    startTime: str = Field(default="", description="系统启动时间")


class SettingsVO(BaseModel):
    """系统设置分组视图对象 - 与 Java SettingsVO 完全对应。

    将系统设置按五大分类分组展示：
      - basic:        基本设置（系统名称、语言、时区等）
      - security:     安全策略设置（密码策略、会话超时等）
      - storage:      存储设置（文件大小限制、允许扩展名等）
      - notification: 通知设置（邮件开关、WebSocket开关等）
      - ai:           AI 模型设置（模型名称、Embedding配置等）
      - status:       系统运行状态

    属性:
        basic:        基本设置映射
        security:     安全策略设置映射
        storage:      存储设置映射
        notification: 通知设置映射
        ai:           AI 设置映射
        status:       系统运行状态
    """
    basic: Dict[str, Any] = Field(default_factory=dict, description="基本设置")
    security: Dict[str, Any] = Field(default_factory=dict, description="安全策略设置")
    storage: Dict[str, Any] = Field(default_factory=dict, description="存储设置")
    notification: Dict[str, Any] = Field(default_factory=dict, description="通知设置")
    ai: Dict[str, Any] = Field(default_factory=dict, description="AI模型设置")
    status: SystemStatusVO = Field(default_factory=SystemStatusVO, description="系统运行状态")
