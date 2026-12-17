"""请求上下文（ContextVar）—— 对应 Java 的 ``RequestContextHolder`` / ``HttpServletRequest`` 注入。

Java 的 ``@OperationLog`` 切面通过 ``@Resource HttpServletRequest request`` 直接拿到
当前请求；Python 没有这种自动注入，因此这里用 ``ContextVar`` 保存当前请求的 ASGI scope，
由最外层中间件在请求开始时写入、结束时清除。

切面（装饰器）随后即可读取：请求方法、URL、请求头（IP / User-Agent），
以及 ``scope["state"]["user"]``（由 ``get_current_user`` 写入的已认证用户）。
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from typing import Any, Dict, Optional

# 当前请求的 ASGI scope（request 的底层字典，含 state）
_current_scope: ContextVar[Optional[Dict[str, Any]]] = ContextVar(
    "operation_log_current_scope", default=None
)


def set_current_scope(scope: Dict[str, Any]) -> Token:
    """在请求进入时写入当前 scope，返回用于恢复的 token。"""
    return _current_scope.set(scope)


def reset_current_scope(token: Token) -> None:
    """请求结束时恢复上下文，避免协程间串号。"""
    try:
        _current_scope.reset(token)
    except (ValueError, LookupError):
        # token 已被其他上下文使用，忽略
        pass


def get_current_scope() -> Optional[Dict[str, Any]]:
    """获取当前请求的 scope（非请求上下文返回 None）。"""
    return _current_scope.get()


def get_current_user_from_scope() -> Optional[Any]:
    """从 scope["state"] 中取出已认证用户（由 get_current_user 写入）。"""
    scope = _current_scope.get()
    if not scope:
        return None
    state = scope.get("state") or {}
    return state.get("user")
