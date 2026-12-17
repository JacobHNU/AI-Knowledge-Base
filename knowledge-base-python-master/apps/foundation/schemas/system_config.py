"""系统配置 Pydantic 数据模型 - 与 Java SystemConfig DTO/VO 完全对应。

提供系统配置键值对的创建、更新请求体和视图对象。
系统配置支持多种数据类型（string/number/boolean/json）和分类管理。
"""
from typing import Optional
from pydantic import BaseModel, Field


class SystemConfigCreateDTO(BaseModel):
    """创建系统配置请求体 - 与 Java SystemConfigCreateDTO 对应。

    属性:
        config_key:   配置键名（全局唯一标识）
        config_value: 配置值（字符串形式存储）
        config_type:  配置值的数据类型: string/number/boolean/json
        category:     配置所属分类: SYSTEM/SECURITY/STORAGE/NOTIFICATION/AI
        description:  配置项用途描述
        is_public:    是否公开可见: 0=私有(仅管理员), 1=公开
    """
    config_key: str = Field(..., max_length=100, description="配置键名(全局唯一)")
    config_value: str = Field(..., description="配置值")
    config_type: str = Field(default="string", max_length=20, description="配置值类型: string/number/boolean/json")
    category: Optional[str] = Field(None, max_length=50, description="配置分类: SYSTEM/SECURITY/STORAGE/NOTIFICATION/AI")
    description: Optional[str] = Field(None, max_length=500, description="配置项描述")
    is_public: int = Field(default=0, ge=0, le=1, description="是否公开: 0=私有, 1=公开")


class SystemConfigUpdateDTO(BaseModel):
    """更新系统配置请求体 - 与 Java SystemConfigUpdateDTO 对应。

    所有字段均为可选，仅更新传入的非空字段。

    属性:
        config_key:   配置键名
        config_value: 配置值
        config_type:  配置值类型
        category:     配置分类
        description:  配置项描述
        is_public:    是否公开
    """
    config_key: Optional[str] = Field(None, max_length=100, description="配置键名")
    config_value: Optional[str] = Field(None, description="配置值")
    config_type: Optional[str] = Field(None, max_length=20, description="配置值类型")
    category: Optional[str] = Field(None, max_length=50, description="配置分类")
    description: Optional[str] = Field(None, max_length=500, description="配置项描述")
    is_public: Optional[int] = Field(None, ge=0, le=1, description="是否公开")


class SystemConfigVO(BaseModel):
    """系统配置视图对象 - 与 Java SystemConfigVO 对应。

    用于 API 响应中返回系统配置的完整信息。

    属性:
        id:           配置记录 ID
        config_key:   配置键名
        config_value: 配置值
        config_type:  配置值类型
        category:     配置分类
        description:  配置项描述
        is_public:    是否公开
        created_at:   创建时间
        updated_at:   更新时间
    """
    id: int
    config_key: Optional[str] = None
    config_value: Optional[str] = None
    config_type: Optional[str] = None
    category: Optional[str] = None
    description: Optional[str] = None
    is_public: int = 0
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    class Config:
        from_attributes = True
