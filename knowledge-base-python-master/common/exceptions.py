"""
业务异常类 与 全局异常处理器。

─────────────────────────────────────────────────────────────
模块定位：
  本模块定义了企业知识库系统的异常体系，包括：
  1. 分层异常类：BusinessException 及其子类，映射 HTTP 状态码到业务错误码
  2. 全局异常处理器：捕获所有未处理异常和 Pydantic 验证异常，统一返回
     Result JSON 响应（而非原生 HTTP 错误响应）

Java 对标关系：
  | Python 类                    | Java 类                                      | 说明                     |
  |------------------------------|----------------------------------------------|--------------------------|
  | BusinessException            | BusinessException (自定义 RuntimeException)    | 业务异常基类              |
  | UnauthorizedException        | UnauthorizedException                         | 401 未认证               |
  | ForbiddenException           | ForbiddenException                            | 403 无权限               |
  | NotFoundException            | NotFoundException (或 ResourceNotFoundException) | 404 资源不存在        |
  | TokenInvalidException        | TokenInvalidException                         | Token 无效               |
  | TokenExpiredException        | TokenExpiredException                         | Token 过期               |
  | global_exception_handler     | GlobalExceptionHandler                        | 全局异常处理器            |
  | business_exception_handler   | (同上的 BusinessException 处理分支)            | 业务异常处理器            |
  | validation_exception_handler | MethodArgumentNotValidException handler        | 参数校验异常处理器        |

异常处理流程：
  ┌─────────────────┐
  │  FastAPI Route   │
  └────────┬─────────┘
           │ 抛出异常
           ▼
  ┌─────────────────┐    是否为 BusinessException 子类?
  │  Exception       │──── No ───► global_exception_handler
  │  Handler 匹配    │               → HTTP 200 + Result.error(500)
  └────────┬─────────┘
           │ Yes
           ▼
  ┌─────────────────────────┐
  │ business_exception_handler │ → HTTP 200 + Result.error(code, message)
  └─────────────────────────┘

设计原则：
  - 所有异常都返回 HTTP 200，错误信息通过 Result.code 和 Result.message 承载
    原因：统一前端处理逻辑，避免前端需要区分 HTTP 状态码
  - 业务异常带业务错误码（code），与 Java 端 ResultCode 枚举保持一致
  - 系统层面仅返回 200 状态码，具体错误通过 JSON body 中的 code 字段区分
─────────────────────────────────────────────────────────────
"""
from typing import Optional

from loguru import logger
from fastapi import Request, status
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError

from .result import Result, ResultCode


class BusinessException(Exception):
    """
    业务异常基类 - 所有业务层异常的祖先类。

    继承自 Python 标准 Exception，增加了业务错误码（code）字段。

    Java 对标：
      - com.xxx.common.exception.BusinessException extends RuntimeException

    使用方式：
      - 直接使用：raise BusinessException(code=5001, message="用户名已存在")
      - 继承使用：自定义子类封装特定错误场景

    Attributes:
        code: 业务错误码（整数），对应 ResultCode 枚举
        message: 面向用户的中文错误提示信息
    """

    def __init__(
        self,
        code: int = ResultCode.ERROR,
        message: str = "操作失败",
    ):
        """
        创建业务异常实例。

        Args:
            code: 业务错误码，默认使用 ResultCode.ERROR (通用失败)
            message: 面向用户的中文错误描述，默认 "操作失败"
        """
        self.code = code
        self.message = message
        super().__init__(message)


class UnauthorizedException(BusinessException):
    """
    未认证异常 - HTTP 401 等价。

    触发场景：
      - 未提供有效的认证凭据（Token、X-User-Id 等）
      - JWT 解析失败（签名无效、格式错误）
      - JWT 已过期

    Java 对标：
      - com.xxx.common.exception.UnauthorizedException
      - HTTP 401 Unauthorized
    """

    def __init__(self, message: str = "未授权，请先登录"):
        super().__init__(code=ResultCode.UNAUTHORIZED, message=message)


class ForbiddenException(BusinessException):
    """
    无权限异常 - HTTP 403 等价。

    触发场景：
      - 用户已认证，但缺少执行操作的权限码
      - 角色不满足资源访问要求

    与 UnauthorizedException 的区别：
      - Unauthorized（401）：不知道你是谁（未提供凭据）
      - Forbidden（403）：知道你是谁，但你没权限（凭据有效但无授权）

    Java 对标：
      - com.xxx.common.exception.ForbiddenException
      - HTTP 403 Forbidden
      - Spring Security AccessDeniedException
    """

    def __init__(self, message: str = "无权限访问"):
        super().__init__(code=ResultCode.FORBIDDEN, message=message)


class NotFoundException(BusinessException):
    """
    资源不存在异常 - HTTP 404 等价。

    触发场景：
      - 数据库查询返回空结果（文档、用户、分类等不存在）
      - 请求的资源 ID 在系统中无对应记录
      - 软删除后的资源被访问

    Java 对标：
      - com.xxx.common.exception.NotFoundException
      - HTTP 404 Not Found
    """

    def __init__(self, message: str = "资源不存在"):
        super().__init__(code=ResultCode.NOT_FOUND, message=message)


class TokenInvalidException(BusinessException):
    """
    Token 无效异常。

    触发场景：
      - JWT 签名被篡改
      - JWT 格式不正确
      - 使用了错误的密钥签名
      - Token 中的 userId 缺失或无效

    与 TokenExpiredException 的区别：
      - TokenInvalid：Token 本身有问题（格式错、签名错）
      - TokenExpired：Token 结构正确但已过期

    Java 对标：
      - com.xxx.common.exception.TokenInvalidException
    """

    def __init__(self, message: str = "Token无效"):
        super().__init__(code=ResultCode.TOKEN_INVALID, message=message)


class TokenExpiredException(BusinessException):
    """
    Token 过期异常。

    触发场景：
      - Access Token 在过期时间（exp）之后被使用
      - Refresh Token 过期

    前端应捕获此异常并用 Refresh Token 获取新的 Access Token。
    如果 Refresh Token 也过期，则需要用户重新登录。

    Java 对标：
      - com.xxx.common.exception.TokenExpiredException
    """

    def __init__(self, message: str = "Token已过期"):
        super().__init__(code=ResultCode.TOKEN_EXPIRED, message=message)


# ─────────────────────────────────────────────
# 全局异常处理器
# 通过 FastAPI app.add_exception_handler() 注册
# ─────────────────────────────────────────────

async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """
    全局未处理异常捕获器 - 所有未被专门处理器捕获的异常的兜底处理。

    这是一个安全网：当异常不是 BusinessException 子类、也不是
    RequestValidationError 时（如代码 bug、第三方库崩溃），
    由此处理器统一返回 "系统内部错误" 给前端，避免暴露内部实现细节。

    关键设计决策：
      - 返回 HTTP 200 而非 500：与业务异常保持一致的响应格式
      - 错误码使用 INTERNAL_SERVER_ERROR：前端可据此展示"系统错误"提示
      - 记录完整堆栈日志：便于运维排查问题
      - 生产环境应注意不要将异常信息直接返回给前端（exc_info=True 仅记录日志）

    Args:
        request: FastAPI Request 对象
        exc: 未被捕获的异常对象

    Returns:
        JSONResponse: HTTP 200 + Result.error(code=500, message="系统内部错误")
    """
    # 记录完整异常信息（包含堆栈跟踪）便于排查
    logger.error("未处理的异常 [{}]: {}", type(exc).__name__, exc, exc_info=True)
    return JSONResponse(
        status_code=200,
        content=Result.error(
            message=str(exc) if str(exc) else "系统内部错误",
            code=ResultCode.INTERNAL_SERVER_ERROR,
        ).model_dump(),
    )


async def business_exception_handler(request: Request, exc: BusinessException) -> JSONResponse:
    """
    业务异常处理器 - 处理所有 BusinessException 及其子类。

    将业务异常封装为统一格式的 Result JSON 响应。

    HTTP 状态码策略（对标 Java Spring Security）：
      - UnauthorizedException → HTTP 401（未认证，前端可区分登录页面场景）
      - ForbiddenException     → HTTP 403（无权限）
      - 其他 BusinessException → HTTP 200（业务校验失败）

    Args:
        request: FastAPI Request 对象
        exc: BusinessException 实例或其子类

    Returns:
        JSONResponse: 对应 HTTP 状态码 + Result.error(code=..., message=...)

    响应示例：
      HTTP 401 {"code": 401, "message": "未授权，请先登录", "data": null, "success": false}
    """
    logger.warning(
        f"业务异常: type={type(exc).__name__}, code={exc.code}, message={exc.message}"
    )

    # 根据异常类型决定 HTTP 状态码
    if isinstance(exc, UnauthorizedException):
        http_status = 401
    elif isinstance(exc, ForbiddenException):
        http_status = 403
    else:
        http_status = 200

    return JSONResponse(
        status_code=http_status,
        content=Result.error(code=exc.code, message=exc.message).model_dump(),
    )


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """
    Pydantic 请求参数校验异常处理器。

    当 FastAPI 的路由参数（Path/Query/Body）不符合 Pydantic model 定义时触发。
    将 Pydantic 的验证错误转换为用户友好的中文提示。

    错误信息格式化策略：
      - 原始错误：loc=("body", "name"), msg="field required"
      - 格式化后："body.name: field required"
      - 多个错误用分号连接

    Java 对标：
      - Spring 的 MethodArgumentNotValidException 全局处理器
      - @Valid / @Validated 注解校验失败的处理

    Args:
        request: FastAPI Request 对象
        exc: RequestValidationError 实例，包含所有字段验证错误

    Returns:
        JSONResponse: HTTP 200 + Result.error(code=PARAM_ERROR, message=拼接后的错误信息)

    响应示例：
      {"code": 400, "message": "body.username: field required; body.password: ensure this value has at least 6 characters", "data": null, "success": false}
    """
    errors = exc.errors()
    messages = []
    # 遍历所有验证错误，拼接为可读的中文提示
    for error in errors:
        # loc 是错误字段的路径元组，如 ("body", "username", 0, "name")
        # 用 "." 连接使之更易读
        field = ".".join(str(loc) for loc in error["loc"])
        messages.append(f"{field}: {error['msg']}")
    message = "; ".join(messages) if messages else "参数错误"

    logger.warning(f"参数校验失败: {message}")
    return JSONResponse(
        status_code=200,
        content=Result.error(code=ResultCode.PARAM_ERROR, message=message).model_dump(),
    )
