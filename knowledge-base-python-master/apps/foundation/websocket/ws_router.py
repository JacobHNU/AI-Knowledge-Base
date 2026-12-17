"""WebSocket 路由端点 - 对应 Java WebSocket 配置中的 STOMP/SockJS 端点。

提供:
- GET  /ws/notification/info  - SockJS 握手信息（HTTP）
- WS   /ws/notification/info  - WebSocket 通知连接
- WS   /ws/notification       - SockJS WebSocket 基础路径

使用与 Java WebSocketAuthInterceptor 相同的 JWT Token 认证机制。
"""

import random

from fastapi import WebSocket, WebSocketDisconnect, Query, Request
from fastapi.responses import JSONResponse
from loguru import logger

from apps.foundation.websocket.manager import ws_manager


def _sockjs_info(request: Request) -> JSONResponse:
    """SockJS 握手信息端点 - HTTP GET。

    前端 SockJS 客户端在建立 WebSocket 连接前，会先发送 HTTP GET 到
    /ws/notification/info 获取服务器信息。必须返回符合 SockJS 协议的 JSON。

    Returns:
        JSONResponse: SockJS info JSON，包含 websocket 支持、允许的源、熵值。
    """
    entropy = random.randint(0, 2_147_483_647)  # Java Integer.MAX_VALUE
    return JSONResponse({
        "websocket": True,
        "origins": ["*:*"],
        "cookie_needed": False,
        "entropy": entropy,
    })


async def notification_websocket_endpoint(
    websocket: WebSocket,
    token: str = Query(None, description="JWT 认证 Token"),
):
    """WebSocket 通知端点 - 对应 Java /ws/notification/info。

    认证流程（与 Java WebSocketAuthInterceptor 一致）：
    1. 从查询参数中提取 JWT Token
    2. 验证 Token 有效性
    3. 注册连接到 ConnectionManager
    4. 保持连接并处理心跳/消息
    5. 断开时自动清理

    Args:
        websocket: WebSocket 连接对象
        token: 查询参数中的 JWT Token（与 Java 一致，通过 URL query param 传递）
    """
    # 认证并接受连接
    user_id = await ws_manager.connect(websocket, token=token)
    if user_id is None:
        # 认证失败，连接已被关闭（状态码 4001）
        return

    try:
        # 保持连接活跃，接收客户端消息（心跳/ack 等）
        while True:
            try:
                data = await websocket.receive_text()
                logger.debug(f"[WebSocket] 收到消息: user_id={user_id}, data={data}")
                # 可以在此处理客户端上行消息（如心跳响应、消息确认等）
            except WebSocketDisconnect:
                logger.info(f"[WebSocket] 客户端主动断开: user_id={user_id}")
                break
    except Exception as e:
        logger.warning(f"[WebSocket] 连接异常: user_id={user_id}, error={e}")
    finally:
        # 清理连接
        await ws_manager.disconnect(websocket)
