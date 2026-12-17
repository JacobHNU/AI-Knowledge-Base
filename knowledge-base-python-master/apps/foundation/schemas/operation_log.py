"""操作日志 Pydantic 数据模型 - 与 Java OperationLog DTO/VO 完全对应。

提供操作日志的查询条件过滤和视图对象，支持时间范围筛选和多维度统计分析。
"""
from typing import Optional
from pydantic import BaseModel, Field


class OperationLogVO(BaseModel):
    """操作日志视图对象 - 与 Java OperationLogVO 对应。

    用于 API 响应中返回操作日志的完整信息，包含请求详情和执行结果。

    属性:
        id:              日志 ID
        module:          操作模块名称
        operation_type:  操作类型 (INSERT/UPDATE/DELETE/QUERY/LOGIN 等)
        operation_desc:  操作描述文字
        request_method:  HTTP 请求方法 (GET/POST/PUT/DELETE)
        request_url:     请求 URL 地址
        request_params:  请求参数（JSON 字符串）
        response_result: 响应结果（JSON 字符串）
        user_id:         操作用户 ID
        username:        操作用户名
        ip_address:      客户端 IP 地址
        location:        IP 归属地（基于 IP 地址推断）
        user_agent:      客户端 User-Agent 字符串
        execute_time:    请求执行耗时（毫秒）
        status:          操作结果状态: 0=失败, 1=成功
        error_msg:       错误信息（操作失败时记录）
        created_at:      日志创建时间
    """
    id: int
    module: Optional[str] = None
    operation_type: Optional[str] = None
    operation_desc: Optional[str] = None
    request_method: Optional[str] = None
    request_url: Optional[str] = None
    request_params: Optional[str] = None
    response_result: Optional[str] = None
    user_id: Optional[int] = None
    username: Optional[str] = None
    ip_address: Optional[str] = None
    location: Optional[str] = None
    user_agent: Optional[str] = None
    execute_time: Optional[int] = None
    status: Optional[int] = 1
    error_msg: Optional[str] = None
    created_at: Optional[str] = None

    class Config:
        from_attributes = True


class OperationLogQueryDTO(BaseModel):
    """操作日志分页查询条件 - 与 Java OperationLogQueryDTO 对应。

    支持按模块、操作类型、操作用户、状态和时间范围进行组合筛选。

    属性:
        current:         当前页码，从 1 开始
        size:            每页条数，范围 1-100
        module:          按操作模块筛选（可选）
        operation_type:  按操作类型筛选（可选）
        username:        按操作用户名模糊筛选（可选）
        status:          按操作状态筛选（可选）: 0=失败, 1=成功
        start_time:      操作时间起（ISO 格式，可选）
        end_time:        操作时间止（ISO 格式，可选）
        sort_field:      排序字段（可选）
        sort_order:      排序方向（可选）: asc/desc
    """
    current: int = Field(default=1, ge=1, description="当前页码")
    size: int = Field(default=10, ge=1, le=100, description="每页条数")
    module: Optional[str] = Field(None, description="按操作模块筛选")
    operation_type: Optional[str] = Field(None, description="按操作类型筛选")
    username: Optional[str] = Field(None, description="按操作用户名模糊搜索")
    status: Optional[int] = Field(None, description="按操作状态筛选: 0=失败, 1=成功")
    start_time: Optional[str] = Field(None, description="操作时间起(ISO格式)")
    end_time: Optional[str] = Field(None, description="操作时间止(ISO格式)")
    sort_field: Optional[str] = Field(None, description="排序字段")
    sort_order: Optional[str] = Field(None, description="排序方向: asc/desc")
