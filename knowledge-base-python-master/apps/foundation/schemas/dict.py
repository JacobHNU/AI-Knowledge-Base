"""数据字典 Pydantic 数据模型 - 与 Java Dict DTO/VO 完全对应。

提供字典类型和字典数据项的创建、更新请求体以及视图对象。
"""
from typing import Optional, List
from pydantic import BaseModel, Field


class DictCreateDTO(BaseModel):
    """创建字典类型请求体 - 与 Java DictCreateDTO 对应。

    属性:
        dict_code:   字典编码（全局唯一标识）
        dict_name:   字典名称（管理后台展示用）
        dict_type:   字典类型分类（前端按类查询用）
        description: 字典描述/备注
        sort:        排序序号，影响前端展示顺序
        status:      状态: 0=停用, 1=正常
    """
    dict_code: str = Field(..., max_length=100, description="字典编码(全局唯一)")
    dict_name: str = Field(..., max_length=200, description="字典名称")
    dict_type: str = Field(..., max_length=100, description="字典类型分类")
    description: Optional[str] = Field(None, max_length=500, description="字典描述")
    sort: int = Field(default=0, description="排序序号")
    status: int = Field(default=1, ge=0, le=1, description="状态: 0=停用, 1=正常")


class DictUpdateDTO(BaseModel):
    """更新字典类型请求体 - 与 Java DictUpdateDTO 对应。

    所有字段均为可选，仅更新传入的非空字段。

    属性:
        dict_code:   字典编码
        dict_name:   字典名称
        dict_type:   字典类型分类
        description: 字典描述
        sort:        排序序号
        status:      状态
    """
    dict_code: Optional[str] = Field(None, max_length=100, description="字典编码")
    dict_name: Optional[str] = Field(None, max_length=200, description="字典名称")
    dict_type: Optional[str] = Field(None, max_length=100, description="字典类型分类")
    description: Optional[str] = Field(None, max_length=500, description="字典描述")
    sort: Optional[int] = Field(None, description="排序序号")
    status: Optional[int] = Field(None, ge=0, le=1, description="状态")


class DictDataDTO(BaseModel):
    """创建字典数据项请求体 - 与 Java DictDataDTO 对应。

    属性:
        dict_id:    关联的字典类型 ID
        dict_code:  关联的字典编码（不传则继承自父级字典类型）
        dict_label: 字典显示标签（前端展示用）
        dict_value: 字典实际值（后端处理用）
        dict_sort:  排序序号
        css_class:  前端 CSS 样式类名
        list_class: 列表样式类名
        is_default: 是否为默认值: 0=否, 1=是
        status:     状态: 0=停用, 1=正常
    """
    dict_id: int = Field(..., description="关联的字典类型ID")
    dict_code: Optional[str] = Field(None, max_length=100, description="关联的字典编码")
    dict_label: str = Field(..., max_length=200, description="字典显示标签")
    dict_value: str = Field(..., max_length=200, description="字典实际值")
    dict_sort: int = Field(default=0, description="排序序号")
    css_class: Optional[str] = Field(None, max_length=100, description="CSS样式类名")
    list_class: Optional[str] = Field(None, max_length=100, description="列表样式类名")
    is_default: int = Field(default=0, ge=0, le=1, description="是否默认值")
    status: int = Field(default=1, ge=0, le=1, description="状态: 0=停用, 1=正常")


class DictDataUpdateDTO(BaseModel):
    """更新字典数据项请求体 - 与 Java DictDataUpdateDTO 对应。

    所有字段均为可选，仅更新传入的非空字段。

    属性:
        dict_id:    关联的字典类型 ID
        dict_code:  关联的字典编码
        dict_label: 字典显示标签
        dict_value: 字典实际值
        dict_sort:  排序序号
        css_class:  CSS 样式类名
        list_class: 列表样式类名
        is_default: 是否为默认值
        status:     状态
    """
    dict_id: Optional[int] = Field(None, description="关联的字典类型ID")
    dict_code: Optional[str] = Field(None, max_length=100, description="关联的字典编码")
    dict_label: Optional[str] = Field(None, max_length=200, description="字典显示标签")
    dict_value: Optional[str] = Field(None, max_length=200, description="字典实际值")
    dict_sort: Optional[int] = Field(None, description="排序序号")
    css_class: Optional[str] = Field(None, max_length=100, description="CSS样式类名")
    list_class: Optional[str] = Field(None, max_length=100, description="列表样式类名")
    is_default: Optional[int] = Field(None, ge=0, le=1, description="是否默认值")
    status: Optional[int] = Field(None, ge=0, le=1, description="状态")


class DictDataVO(BaseModel):
    """字典数据项视图对象 - 与 Java DictDataVO 对应。

    用于 API 响应中返回字典数据项的完整信息。

    属性:
        id:         数据项 ID
        dict_id:    关联的字典类型 ID
        dict_code:  关联的字典编码
        dict_label: 显示标签
        dict_value: 实际值
        dict_sort:  排序序号
        css_class:  CSS 样式类名
        list_class: 列表样式类名
        is_default: 是否默认值
        status:     状态
        created_at: 创建时间
    """
    id: int
    dict_id: Optional[int] = None
    dict_code: Optional[str] = None
    dict_label: Optional[str] = None
    dict_value: Optional[str] = None
    dict_sort: Optional[int] = 0
    css_class: Optional[str] = None
    list_class: Optional[str] = None
    is_default: int = 0
    status: int = 1
    created_at: Optional[str] = None

    class Config:
        from_attributes = True


class DictVO(BaseModel):
    """字典类型视图对象 - 与 Java DictVO 对应。

    包含字典类型的基本信息和关联的字典数据项列表。

    属性:
        id:             字典类型 ID
        dict_code:      字典编码
        dict_name:      字典名称
        dict_type:      字典类型分类
        description:    字典描述
        sort:           排序序号
        status:         状态
        created_at:     创建时间
        updated_at:     更新时间
        dict_data_list: 关联的字典数据项列表
    """
    id: int
    dict_code: Optional[str] = None
    dict_name: Optional[str] = None
    dict_type: Optional[str] = None
    description: Optional[str] = None
    sort: int = 0
    status: int = 1
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    dict_data_list: Optional[List[DictDataVO]] = None

    class Config:
        from_attributes = True
