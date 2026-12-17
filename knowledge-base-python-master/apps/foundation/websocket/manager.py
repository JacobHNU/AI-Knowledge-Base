"""WebSocket 连接管理器 - 与 Java WebSocket 配置完全对应。

管理基于用户 ID 的 WebSocket 连接，支持：
  - 单点消息推送（向指定用户发送消息）
  - 全服广播（向所有在线用户发送消息）
  - 结构化通知推送
  - JWT Token 认证
  - 自动清理断开的连接

使用示例:
    from apps.foundation.websocket.manager import ws_manager

    # 向指定用户推送消息
    await ws_manager.send_to_user(user_id, {"type": "message", "data": "hello"})

    # 广播系统消息
    await ws_manager.broadcast({"type": "system", "message": "系统维护通知"})

    # 推送结构化通知
    await ws_manager.send_notification(user_id, "comment", "新评论", "有人评论了你的文档")
"""
import asyncio
from typing import Dict, Optional, Set, Any
from datetime import datetime, timezone

from fastapi import WebSocket, WebSocketDisconnect, Query
from loguru import logger

from common.security import JWTHandler


class ConnectionManager:
    """WebSocket 连接管理器。

    基于用户 ID 管理所有 WebSocket 连接：
      - 每个用户可有多个连接（多设备登录）
      - 使用 asyncio.Lock 保证线程安全
      - 支持断线自动清理
      - 支持 JWT Token 认证

    属性:
        _connections:  用户 ID -> WebSocket 连接集合的映射
        _ws_user_map:  WebSocket 对象 -> 用户 ID 的反向映射（用于快速查找）
        _lock:         异步锁，保证并发安全
    """

    def __init__(self):
        """初始化连接管理器。

        创建空的连接映射和异步锁。
        """
        # 用户 ID -> WebSocket 连接集合（一个用户可能有多个连接）
        self._connections: Dict[int, Set[WebSocket]] = {}
        # WebSocket 对象 -> 用户 ID 的反向映射
        self._ws_user_map: Dict[WebSocket, int] = {}
        # 异步锁，保护并发操作
        self._lock = asyncio.Lock()
        logger.info("[WebSocket] 连接管理器初始化完成")

    async def connect(self, websocket: WebSocket, token: Optional[str] = None) -> Optional[int]:
        """接受 WebSocket 连接并通过 JWT Token 进行身份认证。

        连接流程:
          1. 验证 JWT Token 有效性
          2. Token 无效 → 关闭连接（状态码 4001）
          3. Token 有效 → 接受连接并注册到管理器

        Args:
            websocket: 要建立的 WebSocket 连接对象
            token: 从查询参数中提取的 JWT Token 字符串

        Returns:
            user_id: 认证成功时返回用户 ID，失败时返回 None
        """
        user_id = self._authenticate(token)
        if user_id is None:
            logger.warning("[WebSocket] 认证失败，拒绝连接")
            await websocket.close(code=4001, reason="Authentication required")
            return None

        await websocket.accept()

        # 注册连接
        async with self._lock:
            if user_id not in self._connections:
                self._connections[user_id] = set()
            self._connections[user_id].add(websocket)
            self._ws_user_map[websocket] = user_id

        logger.info(f"[WebSocket] 连接建立成功: user_id={user_id}, 当前总连接数={len(self._ws_user_map)}")
        return user_id

    async def disconnect(self, websocket: WebSocket) -> Optional[int]:
        """处理 WebSocket 断开连接。

        从映射中清理断开的连接，如果用户的所有连接都已断开则移除用户条目。

        Args:
            websocket: 要断开连接的 WebSocket 对象

        Returns:
            user_id: 断开连接用户的 ID，如果连接未被注册则返回 None
        """
        async with self._lock:
            user_id = self._ws_user_map.pop(websocket, None)
            if user_id is not None and user_id in self._connections:
                self._connections[user_id].discard(websocket)
                if not self._connections[user_id]:
                    # 用户的所有连接都已断开，清理用户条目
                    del self._connections[user_id]

        if user_id is not None:
            logger.info(f"[WebSocket] 连接断开: user_id={user_id}, 剩余连接数={len(self._ws_user_map)}")
        return user_id

    async def send_to_user(self, user_id: int, message: Any) -> bool:
        """向指定用户的所有 WebSocket 连接推送消息。

        如果用户有多个设备同时在线，消息会发送到所有设备。
        发送失败时自动清理断开的连接。

        Args:
            user_id: 目标用户 ID
            message: 消息体，可以是 dict（发送 JSON）或 str（发送文本）

        Returns:
            bool: 是否至少有一个连接成功收到消息
        """
        async with self._lock:
            # 复制连接集合以避免在迭代过程中修改
            connections = self._connections.get(user_id, set()).copy()

        if not connections:
            logger.debug(f"[WebSocket-Native] 用户不在原生 WebSocket 连接中: user_id={user_id}")
            return False

        disconnected: list[WebSocket] = []
        sent_success = False
        for ws in connections:
            try:
                if isinstance(message, dict):
                    await ws.send_json(message)
                else:
                    await ws.send_text(str(message))
                sent_success = True
            except Exception as e:
                logger.warning(f"[WebSocket] 消息推送失败: user_id={user_id}, error={e}")
                disconnected.append(ws)

        # 清理已断开的连接
        if disconnected:
            async with self._lock:
                for ws in disconnected:
                    uid = self._ws_user_map.pop(ws, None)
                    if uid is not None and uid in self._connections:
                        self._connections[uid].discard(ws)
                        if not self._connections[uid]:
                            del self._connections[uid]
            logger.info(f"[WebSocket] 清理了 {len(disconnected)} 个断开的连接 (user_id={user_id})")

        return sent_success

    async def broadcast(self, message: Any, exclude_user_id: Optional[int] = None) -> int:
        """向所有在线用户广播消息。

        可选择排除指定用户（例如：避免向消息发送者本身广播）。

        Args:
            message: 消息体，可以是 dict（发送 JSON）或 str（发送文本）
            exclude_user_id: 要排除的用户 ID（可选），该用户不会收到广播

        Returns:
            int: 成功发送消息的连接数量
        """
        async with self._lock:
            # 收集所有在线连接
            all_connections: list[tuple[WebSocket, int]] = []
            for uid, ws_set in self._connections.items():
                if exclude_user_id is not None and uid == exclude_user_id:
                    continue  # 跳过被排除的用户
                for ws in ws_set:
                    all_connections.append((ws, uid))

        sent_count = 0
        disconnected: list[WebSocket] = []
        for ws, uid in all_connections:
            try:
                if isinstance(message, dict):
                    await ws.send_json(message)
                else:
                    await ws.send_text(str(message))
                sent_count += 1
            except Exception as e:
                logger.warning(f"[WebSocket] 广播推送失败: user_id={uid}, error={e}")
                disconnected.append(ws)

        # 清理已断开的连接
        if disconnected:
            async with self._lock:
                for ws in disconnected:
                    uid = self._ws_user_map.pop(ws, None)
                    if uid is not None and uid in self._connections:
                        self._connections[uid].discard(ws)
                        if not self._connections[uid]:
                            del self._connections[uid]

        logger.info(f"[WebSocket] 广播完成: 成功发送 {sent_count}/{len(all_connections)} 条消息")
        return sent_count

    async def send_notification(self, user_id: int, notification_type: str,
                                 title: str, content: str = "",
                                 link: str = "", related_type: str = "",
                                 related_id: int = 0, extras: Optional[Dict[str, Any]] = None) -> bool:
        """向指定用户推送结构化通知消息。

        与 send_to_user 不同，此方法会构造标准的通知消息格式，
        包含通知类型、标题、内容、时间戳等字段，确保前端可以统一解析。

        Args:
            user_id: 目标用户 ID
            notification_type: 通知类型: system/comment/mention/review/like
            title: 通知标题，简要概括通知内容
            content: 通知正文内容（可选）
            link: 可点击跳转的链接地址（可选）
            related_type: 关联实体类型，如 document/comment/review（可选）
            related_id: 关联实体 ID（可选）
            extras: 额外的扩展数据字段（可选）

        Returns:
            bool: 是否成功推送至少一个连接
        """
        message = {
            "type": "notification",
            "notification_type": notification_type,
            "title": title,
            "content": content,
            "link": link,
            "related_type": related_type,
            "related_id": related_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if extras:
            message["extras"] = extras

        logger.debug(f"[WebSocket] 推送结构化通知: user_id={user_id}, type={notification_type}, title={title}")
        return await self.send_to_user(user_id, message)

    async def get_online_count(self) -> int:
        """获取当前在线连接总数。

        Returns:
            int: 在线 WebSocket 连接总数
        """
        async with self._lock:
            count = len(self._ws_user_map)
        logger.debug(f"[WebSocket] 当前在线连接数: {count}")
        return count

    async def get_online_users(self) -> list[int]:
        """获取当前在线用户 ID 列表。

        Returns:
            list[int]: 在线用户的 ID 列表
        """
        async with self._lock:
            users = list(self._connections.keys())
        logger.debug(f"[WebSocket] 当前在线用户: {len(users)} 人")
        return users

    async def is_user_online(self, user_id: int) -> bool:
        """检查指定用户是否在线。

        用户在线判断标准：至少有一个 WebSocket 连接存在。

        Args:
            user_id: 要检查的用户 ID

        Returns:
            bool: 是否在线
        """
        async with self._lock:
            is_online = user_id in self._connections and len(self._connections[user_id]) > 0
        logger.debug(f"[WebSocket] 用户在线状态: user_id={user_id}, online={is_online}")
        return is_online

    def _authenticate(self, token: Optional[str]) -> Optional[int]:
        """通过 JWT Token 进行身份认证。

        认证规则:
          - 无 Token → 拒绝认证（返回 None）
          - Token 无效/过期 → 拒绝认证（返回 None）
          - Token 有效 → 返回用户 ID

        Args:
            token: JWT Token 字符串

        Returns:
            int: 认证成功时返回用户 ID，失败时返回 None
        """
        if not token:
            logger.warning("[WebSocket] 认证拒绝: 未提供 Token")
            return None

        user_id = JWTHandler.get_user_id_from_token(token)
        if user_id is None:
            logger.warning("[WebSocket] 认证拒绝: Token 无效或已过期")
            return None

        logger.debug(f"[WebSocket] Token 认证成功: user_id={user_id}")
        return user_id


# ============================================================
# 全局单例 WebSocket 连接管理器
# 所有 WebSocket 相关操作均通过此实例进行
# ============================================================
ws_manager = ConnectionManager()
