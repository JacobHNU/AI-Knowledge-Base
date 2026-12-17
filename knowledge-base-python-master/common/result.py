"""统一响应包装器 —— 与 Java Result<T> 完全对应。

本项目所有 API 端点都通过 Result 类返回统一的 JSON 格式：
{
    "code": 200,           // 业务状态码，与 HTTP 状态码无关
    "message": "操作成功",  // 提示信息
    "data": { ... },       // 实际数据，可为 null
    "timestamp": 1719400000000  // 毫秒级时间戳
}

设计要点：
  - 即使出错，HTTP 状态码仍返回 200，由 code 字段区分成功/失败
  - 这与 Java 项目 Spring Boot 统一响应格式完全一致
  - 分页响应使用 PageResult 包装
"""
from __future__ import annotations

import time
from enum import IntEnum
from typing import Any, Generic, TypeVar, Optional
from pydantic import BaseModel, Field

from loguru import logger

T = TypeVar("T")


class ResultCode(IntEnum):
    """业务状态码枚举 —— 与 Java ResultCode 完全对应。

    状态码分段：
      - 2xx：成功
      - 4xx：客户端参数/认证/权限错误
      - 5xx：服务端内部错误
      - 10xxx：用户/认证模块专用错误码
      - 20xxx：文档模块专用错误码
    """

    # ── 通用状态码 ──────────────────────────────────
    SUCCESS = 200               # 操作成功
    ERROR = 500                 # 服务器内部错误（通用）
    PARAM_ERROR = 400           # 参数错误（通用）
    PARAM_MISSING = 400         # 缺少必要参数
    PARAM_INVALID = 400         # 参数格式不正确
    UNAUTHORIZED = 401          # 未登录或 token 无效
    FORBIDDEN = 403             # 无权限访问
    NOT_FOUND = 404             # 资源不存在
    METHOD_NOT_ALLOWED = 405    # 请求方法不允许
    REQUEST_TIMEOUT = 408       # 请求超时
    INTERNAL_SERVER_ERROR = 500 # 服务器内部错误
    SERVICE_UNAVAILABLE = 503   # 服务不可用（下游依赖故障）

    # ── 用户/认证模块 (10xxx) ──────────────────────
    USERNAME_OR_PASSWORD_ERROR = 10001  # 用户名或密码错误
    USER_NOT_EXIST = 10002              # 用户不存在
    USER_ALREADY_EXIST = 10003          # 用户已存在
    USER_DISABLED = 10004               # 用户已被禁用
    TOKEN_INVALID = 10005               # Token 无效
    TOKEN_EXPIRED = 10006               # Token 已过期
    ACCESS_DENIED = 10007               # 权限不足

    # ── 文档模块 (20xxx) ────────────────────────────
    DOCUMENT_NOT_EXIST = 20001          # 文档不存在
    DOCUMENT_ALREADY_EXIST = 20002      # 文档已存在
    CATEGORY_NOT_EXIST = 20003          # 分类不存在
    FILE_UPLOAD_FAILED = 20004          # 文件上传失败
    FILE_TYPE_NOT_SUPPORTED = 20005     # 不支持的文件类型
    FILE_SIZE_EXCEEDED = 20006          # 文件大小超限

    def __str__(self) -> str:
        return self.name


class Result(BaseModel, Generic[T]):
    """统一 API 响应包装器 —— 与 Java `Result<T>` 完全对应。

    所有 API 端点均返回此结构，前端统一解析 code 判断成功/失败。

    使用示例：
        # 成功返回
        return Result.success(data=user, message="查询成功")
        return Result.ok()  # 简单成功

        # 失败返回
        return Result.error(code=ResultCode.UNAUTHORIZED, message="未登录")
        return Result.fail("操作失败")
    """

    code: int = Field(default=ResultCode.SUCCESS, description="业务状态码")
    message: str = Field(default="操作成功", description="响应消息")
    data: Optional[T] = Field(default=None, description="响应数据体")
    timestamp: str = Field(
        default_factory=lambda: str(int(time.time() * 1000)),
        description="响应时间戳（毫秒）"
    )

    model_config = {"exclude_none": False}

    @classmethod
    def success(cls, data: Any = None, message: str = "操作成功") -> "Result":
        """构建成功响应。

        Args:
            data: 返回的数据对象，可为任意类型
            message: 成功提示信息

        Returns:
            Result 实例，code=200
        """
        return cls(code=ResultCode.SUCCESS, message=message, data=data)

    @classmethod
    def error(
        cls,
        message: str = "操作失败",
        code: int = ResultCode.ERROR,
        data: Any = None,
    ) -> "Result":
        """构建错误响应。

        Args:
            message: 错误描述信息，前端可直接展示
            code: 业务错误码，从 ResultCode 枚举中选取
            data: 额外的错误详情（可选）

        Returns:
            Result 实例，code 为指定错误码
        """
        logger.warning(f"业务异常 [code={code}]: {message}")
        return cls(code=code, message=message, data=data)

    @classmethod
    def ok(cls) -> "Result":
        """构建无数据的成功响应（便捷方法）。"""
        return cls(code=ResultCode.SUCCESS, message="操作成功")

    @classmethod
    def fail(cls, message: str = "操作失败") -> "Result":
        """构建通用失败响应（便捷方法）。"""
        return cls(code=ResultCode.ERROR, message=message)


class PageParam(BaseModel):
    """分页查询请求参数 —— 与 Java PageParam 对应。

    使用示例：
        class ListUsersQuery(PageParam):
            keyword: Optional[str] = None
    """
    current: int = Field(default=1, ge=1, description="当前页码，从 1 开始")
    size: int = Field(default=10, ge=1, le=100, description="每页条数，最大 100")
    sort_field: Optional[str] = Field(default=None, description="排序字段名")
    sort_order: Optional[str] = Field(default=None, description="排序方向: asc / desc")

    def get_offset(self) -> int:
        """计算 SQL 的 OFFSET 值。"""
        return (self.current - 1) * self.size


class PageResult(BaseModel, Generic[T]):
    """分页查询响应 —— 与 Java PageResult 对应。

    返回格式：
        {
            "current": 1,   // 当前页码
            "size": 10,     // 每页条数
            "total": 100,   // 总记录数
            "pages": 10,    // 总页数
            "records": [...] // 当前页数据列表
        }
    """
    current: int = Field(description="当前页码")
    size: int = Field(description="每页条数")
    total: int = Field(description="总记录数")
    pages: int = Field(description="总页数")
    records: list[T] = Field(description="当前页数据列表")

    @classmethod
    def of(
        cls, current: int, size: int, total: int, records: list[T]
    ) -> "PageResult[T]":
        """根据原始分页参数构建分页结果。

        Args:
            current: 当前页码
            size: 每页条数
            total: 总记录数
            records: 当前页数据

        Returns:
            PageResult 实例
        """
        pages = (total + size - 1) // size if size > 0 else 0
        logger.debug(f"分页查询: current={current}, size={size}, total={total}, pages={pages}")
        return cls(current=current, size=size, total=total, pages=pages, records=records)

    @classmethod
    def empty(cls) -> "PageResult[T]":
        """构建空的分页结果（无数据时使用）。"""
        return cls(current=1, size=10, total=0, pages=0, records=[])

    @classmethod
    def from_page_param(cls, page: PageParam, total: int, records: list[T]) -> "PageResult[T]":
        """从 PageParam 对象构建分页结果。

        Args:
            page: 分页查询参数
            total: 总记录数
            records: 当前页数据
        """
        pages = (total + page.size - 1) // page.size if page.size > 0 else 0
        return cls(current=page.current, size=page.size, total=total, pages=pages, records=records)
