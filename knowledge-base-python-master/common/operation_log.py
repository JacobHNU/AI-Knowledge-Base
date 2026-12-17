"""操作日志采集 —— 对应 Java ``@OperationLog`` 注解 + ``OperationLogAspect`` 切面。

用法（与 Java 注解一一对应）::

    @operation_log(module="文件管理", operation="上传文件", description="上传文件")
    async def upload_file(...):
        ...

采集链路（与 Java 完全一致）：

    装饰器拦截方法 → 组装事件 → 发布到 RabbitMQ（kb.operationlog.exchange）
    → kb-foundation 消费者写入 kb_operation_log 表

MQ 不可用时回退为**直接写库**（fire-and-forget），保证日志不丢。

采集字段：模块、操作类型、描述、请求方法、URL、请求参数、
用户ID/用户名、IP、User-Agent、执行耗时、状态（1=成功/0=失败）、错误信息。
"""

from __future__ import annotations

import functools
import json
import time
from typing import Any, Callable, Dict, Optional

from loguru import logger

from common.request_context import get_current_scope

# 与 Java OperationLogAspect.OPERATION_LOG_EXCHANGE 对应
OPERATION_LOG_EXCHANGE = "kb.operationlog.exchange"

# 与 Java 一致的截断长度
MAX_PARAMS_LENGTH = 1000
MAX_UA_LENGTH = 500
MAX_ERROR_LENGTH = 500


def _truncate(value: Optional[str], max_length: int) -> Optional[str]:
    if value is None:
        return None
    return value if len(value) <= max_length else value[:max_length] + "..."


def _headers(scope: Dict[str, Any]) -> Dict[str, str]:
    return {
        k.decode("latin-1").lower(): v.decode("latin-1")
        for k, v in scope.get("headers", [])
    }


def _client_ip(scope: Dict[str, Any]) -> Optional[str]:
    """获取客户端真实 IP（对应 Java getClientIp：多级代理取第一个）。"""
    headers = _headers(scope)
    for key in ("x-forwarded-for", "x-real-ip"):
        value = headers.get(key)
        if value and value.lower() != "unknown":
            return value.split(",")[0].strip()
    client = scope.get("client")
    return client[0] if client else None


def _filter_arg(value: Any) -> Any:
    """过滤不可序列化的参数（对应 Java filterArg）。"""
    from fastapi import Request, UploadFile
    from common.deps import UserContext

    if value is None:
        return None
    if isinstance(value, Request):
        return "[HttpServletRequest]"
    if isinstance(value, UserContext):
        return {"userId": value.user_id, "username": value.username}
    if isinstance(value, UploadFile):
        return {"type": "UploadFile", "filename": getattr(value, "filename", None)}
    for attr in ("model_dump", "dict"):
        method = getattr(value, attr, None)
        if callable(method):
            try:
                return method()
            except Exception:
                break
    return value


def _build_event(module: str, operation: str, description: str, kwargs: Dict[str, Any]) -> Dict[str, Any]:
    """组装操作日志事件（对应 Java buildBaseEvent）。"""
    scope = get_current_scope() or {}
    headers = _headers(scope) if scope else {}

    # 请求参数：过滤 Request / 用户上下文 / 上传文件
    request_params = None
    try:
        filtered = {k: _filter_arg(v) for k, v in kwargs.items()}
        request_params = json.dumps(filtered, ensure_ascii=False, default=str)
    except Exception:
        request_params = "[序列化失败]"

    # 用户信息：由 get_current_user 写入 scope["state"]["user"]
    user = (scope.get("state") or {}).get("user")
    user_id = getattr(user, "user_id", None) if user else None
    username = getattr(user, "username", None) if user else None

    return {
        "module": module,
        "operation_type": operation,
        "operation_desc": description,
        "request_method": scope.get("method"),
        "request_url": scope.get("path"),
        "request_params": _truncate(request_params, MAX_PARAMS_LENGTH),
        "user_id": user_id,
        "username": username,
        "ip_address": _client_ip(scope) if scope else None,
        "user_agent": _truncate(headers.get("user-agent"), MAX_UA_LENGTH),
        "execute_time": 0,
        "status": 1,
        "error_msg": None,
    }


async def publish_operation_log(event: Dict[str, Any]) -> None:
    """发布操作日志事件：优先走 RabbitMQ，失败则直接写库（对应 Java publishEvent）。"""
    try:
        from apps.foundation.mq.operation_log_mq import operation_log_mq

        if await operation_log_mq.publish(event):
            return
    except Exception as exc:
        logger.warning(f"[操作日志] MQ 发布异常，回退直写数据库: {exc}")

    # 回退：直接写库（fire-and-forget，失败不抛）
    try:
        from apps.foundation.services.operation_log_service import OperationLogService

        await OperationLogService.create_log(
            module=event.get("module"),
            operation_type=event.get("operation_type"),
            operation_desc=event.get("operation_desc"),
            request_method=event.get("request_method"),
            request_url=event.get("request_url"),
            request_params=event.get("request_params"),
            user_id=event.get("user_id"),
            username=event.get("username"),
            ip_address=event.get("ip_address"),
            user_agent=event.get("user_agent"),
            execute_time=event.get("execute_time"),
            status=event.get("status", 1),
            error_msg=event.get("error_msg"),
        )
    except Exception as exc:
        logger.error(f"[操作日志] 直写数据库失败: {exc}")


def _is_async(func: Callable) -> bool:
    import asyncio
    import inspect

    return asyncio.iscoroutinefunction(inspect.unwrap(func)) or asyncio.iscoroutinefunction(func)


def operation_log(module: str = "", operation: str = "", description: str = "") -> Callable:
    """操作日志装饰器 —— 等价于 Java ``@OperationLog`` 注解。

    Args:
        module: 操作模块（如「文件管理」）
        operation: 操作类型（如「上传文件」）
        description: 操作描述
    """

    def decorator(func: Callable) -> Callable:
        if not _is_async(func):
            logger.warning(f"[操作日志] 跳过非异步函数: {getattr(func, '__name__', func)}")
            return func

        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            start = time.perf_counter()
            event = _build_event(module, operation, description, kwargs)
            try:
                result = await func(*args, **kwargs)
                event["execute_time"] = int((time.perf_counter() - start) * 1000)
                event["status"] = 1
                await publish_operation_log(event)
                logger.debug(
                    f"[操作日志] module={module}, operation={operation}, "
                    f"executeTime={event['execute_time']}ms"
                )
                return result
            except Exception as exc:
                event["execute_time"] = int((time.perf_counter() - start) * 1000)
                event["status"] = 0
                event["error_msg"] = _truncate(str(exc), MAX_ERROR_LENGTH)
                await publish_operation_log(event)
                logger.warning(
                    f"[操作日志] 操作失败: module={module}, operation={operation}, error={exc}"
                )
                raise

        return wrapper

    return decorator
