"""SockJS 协议处理器 — 兼容前端 sockjs-client + @stomp/stompjs。

实现 SockJS 传输层的三个核心传输协议:
  - WebSocket 传输   (/ws/notification/{server}/{session}/websocket)
  - XHR Streaming     (/ws/notification/{server}/{session}/xhr_streaming)
  - EventSource       (/ws/notification/{server}/{session}/eventsource)

SockJS 协议帧格式:
  - 打开帧:  o\n                     (server → client)
  - 心跳:    h\n                     (双向)
  - 数据帧:  a["payload"]\n         (双向, JSON string array)
  - 关闭帧:  c[code, "reason"]\n    (server → client)

内层 STOMP 协议 (封装在 SockJS 数据帧 a["..."] 内部):
  - CONNECT     a["CONNECT\\nheader:val\\n\\nbody\\x00"]
  - CONNECTED   a["CONNECTED\\n...\\n\\nbody\\x00"]
  - SUBSCRIBE   a["SUBSCRIBE\\n...\\n\\n\\x00"]
  - MESSAGE     a["MESSAGE\\n...\\n\\nbody\\x00"]
"""

import asyncio
import json
import re
import time
from typing import Dict, Optional, Set
from uuid import uuid4

from fastapi import WebSocket, Request, Query
from fastapi.responses import StreamingResponse, Response
from loguru import logger

from common.security import JWTHandler
from apps.foundation.websocket.manager import ws_manager

# ────────────────────────────────────────────────────────────────
# SockJS 服务器 ID（在 info 请求中返回给客户端）
# ────────────────────────────────────────────────────────────────
SOCKJS_SERVER_ID = str(int(time.time() * 1000) % 1000000)


# ════════════════════════════════════════════════════════════════
# SockJS 会话 — 管理单个客户端的 SockJS + STOMP 状态
# ════════════════════════════════════════════════════════════════

class SockJSSession:
    """单个 SockJS 会话的状态。

    维护该会话的:
      - JWT 认证信息（user_id）
      - STOMP 订阅列表
      - 当前活跃传输通道（WebSocket / AsyncGenerator）
      - 心跳任务
    """

    __slots__ = (
        "session_id", "user_id", "token", "connected",
        "ws", "response_queue", "subscriptions",
        "heartbeat_task", "last_heartbeat",
    )

    def __init__(self, session_id: str):
        self.session_id = session_id
        self.user_id: Optional[int] = None
        self.token: Optional[str] = None
        self.connected = False  # STOMP CONNECT 是否已完成

        # 传输层
        self.ws: Optional[WebSocket] = None          # WebSocket 传输
        self.response_queue: Optional[asyncio.Queue] = None  # HTTP 流传输队列

        # STOMP 订阅: sub_id → destination
        self.subscriptions: Dict[str, str] = {}

        # 心跳
        self.heartbeat_task: Optional[asyncio.Task] = None
        self.last_heartbeat = time.time()

    # ── SockJS 协议帧构造 ──────────────────────────────────

    @staticmethod
    def sockjs_open() -> str:
        return "o\n"

    @staticmethod
    def sockjs_heartbeat() -> str:
        return "h\n"

    @staticmethod
    def sockjs_message(payload: str) -> str:
        """将 payload 包装为 SockJS 数据帧 a[...]"""
        arr = json.dumps([payload], ensure_ascii=False)
        return f"a{arr}\n"

    @staticmethod
    def sockjs_close(code: int = 3000, reason: str = "Connection closed") -> str:
        arr = json.dumps([code, reason], ensure_ascii=False)
        return f"c{arr}\n"

    # ── STOMP 协议帧构造 ──────────────────────────────────

    @staticmethod
    def stomp_connected() -> str:
        return (
            "CONNECTED\n"
            "version:1.2\n"
            "heart-beat:0,0\n"
            "server:knowledge-base-python\n"
            "\n"
            "\x00"
        )

    @staticmethod
    def stomp_message(destination: str, subscription_id: str,
                      message_id: str, body: str) -> str:
        return (
            f"MESSAGE\n"
            f"destination:{destination}\n"
            f"content-type:application/json\n"
            f"subscription:{subscription_id}\n"
            f"message-id:{message_id}\n"
            f"content-length:{len(body.encode('utf-8'))}\n"
            f"\n"
            f"{body}"
            f"\x00"
        )

    @staticmethod
    def stomp_error(message: str) -> str:
        body = json.dumps({"message": message}, ensure_ascii=False)
        return (
            "ERROR\n"
            f"content-type:application/json\n"
            f"content-length:{len(body.encode('utf-8'))}\n"
            "\n"
            f"{body}"
            "\x00"
        )

    # ── STOMP 帧解析 ──────────────────────────────────────

    # STOMP 帧格式: COMMAND\nheader:val\n\nbody\x00
    STOMP_FRAME_RE = re.compile(
        r"^([A-Z]+)\n((?:[^\n:]+\:[^\n]*\n)*)\n(.*?)\x00$",
        re.DOTALL,
    )

    @classmethod
    def parse_stomp_frame(cls, raw: str) -> Optional[dict]:
        """将原始 STOMP 帧解析为 {command, headers: {k:v}, body}。"""
        m = cls.STOMP_FRAME_RE.match(raw)
        if not m:
            return None
        command = m.group(1)
        header_block = m.group(2)
        body = m.group(3)

        headers = {}
        for line in header_block.split("\n"):
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip()] = v.strip()

        return {"command": command, "headers": headers, "body": body}

    # ── 消息发送 ──────────────────────────────────────────

    async def send_sockjs(self, frame: str):
        """向当前活跃的传输通道发送 SockJS 帧。"""
        if self.ws is not None:
            try:
                await self.ws.send_text(frame)
            except Exception as e:
                logger.warning(f"[SockJS] send_sockjs 发送失败: session={self.session_id}, error={e}")
        elif self.response_queue is not None:
            await self.response_queue.put(frame)

    async def send_stomp(self, stomp_frame: str):
        """发送 STOMP 帧（自动包装为 SockJS 数据帧）。"""
        await self.send_sockjs(self.sockjs_message(stomp_frame))

    async def push_notification(self, notification_data: dict, subscription_id: str):
        """向会话推送一条 STOMP MESSAGE（通知）。"""
        body = json.dumps(notification_data, ensure_ascii=False)
        destination = self.subscriptions.get(subscription_id, "/queue/notifications")
        msg_id = f"msg-{uuid4().hex[:12]}"
        stomp_msg = self.stomp_message(destination, subscription_id, msg_id, body)
        await self.send_stomp(stomp_msg)

    # ── 生命周期 ──────────────────────────────────────────

    async def start_heartbeat(self):
        """启动 SockJS 心跳发送循环。"""
        while self.connected or self.ws is not None or self.response_queue is not None:
            await asyncio.sleep(25)  # 每 25 秒发送一次心跳
            if not self.connected and self.ws is None and self.response_queue is None:
                break
            await self.send_sockjs(self.sockjs_heartbeat())

    async def close(self):
        """关闭会话，清理所有资源。"""
        self.connected = False
        if self.heartbeat_task:
            self.heartbeat_task.cancel()
            self.heartbeat_task = None
        if self.response_queue:
            await self.response_queue.put(None)  # 终止信号
            self.response_queue = None
        self.ws = None
        self.subscriptions.clear()
        logger.info(f"[SockJS] 会话已关闭: session={self.session_id}")


# ════════════════════════════════════════════════════════════════
# SockJS 会话管理器
# ════════════════════════════════════════════════════════════════

class SockJSSessionManager:
    """管理所有活跃的 SockJS 会话。

    提供:
      - 会话创建/查询/移除
      - 按 user_id 查找会话（用于消息推送）
      - 会话超时清理
    """

    def __init__(self):
        self._sessions: Dict[str, SockJSSession] = {}
        self._lock = asyncio.Lock()
        self._user_sessions: Dict[int, Set[str]] = {}  # user_id → {session_id, ...}

    async def create(self, session_id: str) -> SockJSSession:
        async with self._lock:
            session = SockJSSession(session_id)
            self._sessions[session_id] = session
            return session

    async def get(self, session_id: str) -> Optional[SockJSSession]:
        async with self._lock:
            return self._sessions.get(session_id)

    async def bind_user(self, session_id: str, user_id: int):
        async with self._lock:
            if user_id not in self._user_sessions:
                self._user_sessions[user_id] = set()
            self._user_sessions[user_id].add(session_id)

    async def remove(self, session_id: str):
        async with self._lock:
            session = self._sessions.pop(session_id, None)
            if session and session.user_id:
                user_sessions = self._user_sessions.get(session.user_id, set())
                user_sessions.discard(session_id)
                if not user_sessions:
                    self._user_sessions.pop(session.user_id, None)
            return session

    def get_session_ids_for_user(self, user_id: int) -> list:
        """获取用户的所有会话 ID（非异步，用于快速查询）。"""
        s = self._user_sessions.get(user_id, set())
        return list(s)

    async def push_to_user(self, user_id: int, message: dict) -> int:
        """向指定用户的所有 SockJS 会话推送通知。

        即使 STOMP 层尚未完成 CONNECT/SUBSCRIBE，只要会话已通过 JWT 认证
        且持有活跃 WebSocket，仍然尝试推送（使用默认目标 /queue/notifications）。

        Returns:
            int: 成功推送的会话数量。
        """
        count = 0
        session_ids = self.get_session_ids_for_user(user_id)

        if not session_ids:
            logger.warning(
                f"[SockJS] 用户未注册任何会话（不在线）: user_id={user_id}"
            )
            return 0

        for sid in session_ids:
            session = await self.get(sid)
            if not session:
                continue
            # 会话必须经过认证 && 持有活跃传输通道
            if session.user_id is None or session.ws is None:
                continue

            # 确定要使用的 subscription IDs
            sub_ids = list(session.subscriptions.keys()) if session.subscriptions else ["sub-0"]

            for sub_id in sub_ids:
                try:
                    await session.push_notification(message, sub_id)
                    count += 1
                except Exception as e:
                    logger.warning(f"[SockJS] 推送失败: sid={sid}, error={e}")

        if count == 0:
            logger.warning(
                f"[SockJS] 推送未送达: user_id={user_id}, "
                f"total_sessions={len(session_ids)}"
            )
        else:
            logger.info(
                f"[SockJS] 推送成功: user_id={user_id}, "
                f"delivered={count} subscriptions"
            )

        return count


# 全局单例
sockjs_manager = SockJSSessionManager()


# ════════════════════════════════════════════════════════════════
# JWT 认证辅助
# ════════════════════════════════════════════════════════════════

def _extract_token(request: Request) -> Optional[str]:
    """从 HTTP 请求中提取 JWT Token（查询参数）。"""
    token = request.query_params.get("token")
    if not token:
        # 尝试从 Authorization header 获取 Bearer token
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:]
    return token


async def _authenticate_token(token: Optional[str]) -> Optional[int]:
    """验证 JWT Token 并返回 user_id。"""
    if not token:
        return None
    return JWTHandler.get_user_id_from_token(token)


# ════════════════════════════════════════════════════════════════
# SockJS HTTP 传输处理器 (xhr_streaming / eventsource)
# ════════════════════════════════════════════════════════════════

async def sockjs_http_transport(request: Request) -> Response:
    """处理所有 SockJS HTTP 传输请求。

    匹配 GET/POST /ws/notification/{server_id}/{session_id}/{transport}
    """
    path = request.url.path
    parts = path.split("/")

    # 解析 URL 段: /ws/notification/{server_id}/{session_id}/{transport}
    if len(parts) < 5:
        return Response(status_code=400, content="Bad SockJS URL")

    transport = parts[-1]      # xhr_streaming / eventsource / xhr / xhr_send
    session_id = parts[-2]     # 随机 session id
    server_id = parts[-3]      # 服务器 id（来自 info 的 entropy）

    token = _extract_token(request)
    user_id = await _authenticate_token(token)

    logger.info(
        f"[SockJS] HTTP 传输请求: transport={transport}, "
        f"session_id={session_id}, user_id={user_id}"
    )

    # ── XHR Send (POST) — 客户端通过 XHR 发送消息 ──────────
    if transport in ("xhr_send", "xhr") and request.method == "POST":
        return await _handle_xhr_send(session_id, request)

    # ── XHR Streaming (GET) — 服务器通过分块传输发送消息 ──
    if transport in ("xhr_streaming", "xhr") and request.method == "GET":
        return await _handle_xhr_streaming(session_id, user_id, token)

    # ── EventSource (GET) — SSE 流式推送 ──────────────────
    if transport == "eventsource" and request.method == "GET":
        return await _handle_eventsource(session_id, user_id, token)

    # ── XHR Polling (POST → GET) ──────────────────────────
    if transport == "xhr" and request.method == "POST":
        return await _handle_xhr_poll(session_id)

    logger.warning(f"[SockJS] 不支持的传输: {transport} {request.method}")
    return Response(status_code=404, content="Transport not supported")


async def _handle_xhr_send(session_id: str, request: Request) -> Response:
    """处理 XHR Send — 客户端通过 POST 发送 SockJS 消息。

    消息体格式: ["payload1", "payload2", ...]
    内层 payload 包含 STOMP 帧。
    """
    session = await sockjs_manager.get(session_id)
    if not session:
        return Response(status_code=404, content="Session not found")

    try:
        body = await request.body()
        text = body.decode("utf-8", errors="replace").strip()
    except Exception:
        return Response(status_code=400, content="Bad request body")

    # 解析 SockJS 数据帧: ["payload"] or "payload"
    messages = _parse_sockjs_data(text)
    for msg in messages:
        await _process_stomp_frame(session, msg)

    return Response(status_code=204, headers={"Content-Type": "text/plain; charset=UTF-8"})


async def _handle_xhr_streaming(
    session_id: str, user_id: Optional[int], token: Optional[str],
) -> StreamingResponse:
    """XHR Streaming — 分块传输响应，类似 SSE 但 content-type 不同。

    响应格式: 每个 SockJS 帧作为 chunk 发送，浏览器分块读取。
    """
    session = await sockjs_manager.get(session_id)
    if not session:
        # 创建新会话
        session = await sockjs_manager.create(session_id)
        if user_id:
            session.user_id = user_id
            await sockjs_manager.bind_user(session_id, user_id)
        session.token = token

        # 发送 SockJS 打开帧
        first_chunk = session.sockjs_open()
    else:
        first_chunk = ""

    # 创建消息队列用于推送
    if session.response_queue is None:
        session.response_queue = asyncio.Queue(maxsize=256)

    if not session.heartbeat_task:
        session.heartbeat_task = asyncio.create_task(session.start_heartbeat())

    async def event_generator():
        """生成 SockJS 分块流。"""
        try:
            if first_chunk:
                yield first_chunk
                # 预刷新 — 发送一段 padding 确保连接建立
                yield "h" * 2048 + "\n"

            while True:
                try:
                    frame = await asyncio.wait_for(
                        session.response_queue.get(), timeout=30.0
                    )
                except asyncio.TimeoutError:
                    # 超时发送心跳
                    yield session.sockjs_heartbeat()
                    continue

                if frame is None:  # 终止信号
                    break
                yield frame
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.warning(f"[SockJS] xhr_streaming 生成器异常: {e}")
        finally:
            await sockjs_manager.remove(session_id)
            await session.close()

    return StreamingResponse(
        event_generator(),
        media_type="application/javascript; charset=UTF-8",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "X-Content-Type-Options": "nosniff",
        },
    )


async def _handle_eventsource(
    session_id: str, user_id: Optional[int], token: Optional[str],
) -> StreamingResponse:
    """EventSource (SSE) 传输。

    使用标准 SSE 格式发送 SockJS 消息。
    """
    session = await sockjs_manager.get(session_id)
    if not session:
        session = await sockjs_manager.create(session_id)
        if user_id:
            session.user_id = user_id
            await sockjs_manager.bind_user(session_id, user_id)
        session.token = token
        first_frame = session.sockjs_open()
    else:
        first_frame = ""

    if session.response_queue is None:
        session.response_queue = asyncio.Queue(maxsize=256)

    if not session.heartbeat_task:
        session.heartbeat_task = asyncio.create_task(session.start_heartbeat())

    async def sse_generator():
        try:
            if first_frame:
                yield f"data: {first_frame}\n\n"

            while True:
                try:
                    frame = await asyncio.wait_for(
                        session.response_queue.get(), timeout=25.0
                    )
                except asyncio.TimeoutError:
                    yield f"data: {session.sockjs_heartbeat()}\n\n"
                    continue

                if frame is None:
                    break
                # SSE 格式要求换行转义
                safe_frame = frame.replace("\n", "\\n")
                yield f"data: {safe_frame}\n\n"
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.warning(f"[SockJS] eventsource 生成器异常: {e}")
        finally:
            await sockjs_manager.remove(session_id)
            await session.close()

    return StreamingResponse(
        sse_generator(),
        media_type="text/event-stream; charset=UTF-8",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


async def _handle_xhr_poll(session_id: str) -> Response:
    """XHR Polling — 长轮询。

    客户端定期发送 POST，服务器立即返回当前队列中的消息。
    """
    session = await sockjs_manager.get(session_id)
    if not session:
        return Response(status_code=404, content="Session not found")

    frames: list[str] = []

    if session.response_queue is None:
        session.response_queue = asyncio.Queue(maxsize=256)

    # 收集队列中的消息（非阻塞）
    while not session.response_queue.empty():
        try:
            frame = session.response_queue.get_nowait()
            if frame is None:
                frames.append(session.sockjs_close())
                break
            frames.append(frame)
        except asyncio.QueueEmpty:
            break

    if not frames:
        frames.append(session.sockjs_heartbeat())

    body = "".join(frames).encode("utf-8")
    return Response(
        content=body,
        media_type="application/javascript; charset=UTF-8",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "Content-Length": str(len(body)),
        },
    )


# ════════════════════════════════════════════════════════════════
# SockJS WebSocket 传输处理器
# ════════════════════════════════════════════════════════════════

async def sockjs_websocket_handler(
    websocket: WebSocket,
    server_id: str = "",
    session_id: str = "",
):
    """SockJS WebSocket 传输 — 处理 /ws/notification/{sid}/{sess}/websocket。

    与原生 WebSocket 不同，此端点实现完整的 SockJS 帧协议:
      - 接收 SockJS 帧并提取内层 STOMP 消息
      - 发送 SockJS 帧包装的 STOMP 响应
    """
    # 从 URL query param 提取 token
    token = websocket.query_params.get("token")
    user_id = await _authenticate_token(token)

    logger.info(
        f"[SockJS-WS] 连接请求: server={server_id}, session={session_id}, "
        f"user_id={user_id}"
    )

    # 接受 WebSocket 连接
    await websocket.accept()
    logger.info(f"[SockJS-WS] 连接已接受: session={session_id}")

    # 创建或获取 SockJS 会话
    session = await sockjs_manager.get(session_id)
    if not session:
        session = await sockjs_manager.create(session_id)
    session.ws = websocket
    if user_id:
        session.user_id = user_id
        await sockjs_manager.bind_user(session_id, user_id)
    session.token = token

    # 发送 SockJS 打开帧
    await websocket.send_text(SockJSSession.sockjs_open())

    # ── 自动完成 STOMP 握手 ──────────────────────────────
    # 如果用户已通过查询参数中的 JWT Token 认证，
    # 立即发送 CONNECTED 帧，使前端 STOMP 客户端进入就绪状态。
    # 这样即使前端的 STOMP CONNECT 帧因格式/网络问题未能送达，
    # 后续的 STOMP MESSAGE 推送也能被前端正确接收。
    if user_id:
        session.connected = True
        connected_frame = SockJSSession.stomp_connected()
        await websocket.send_text(SockJSSession.sockjs_message(connected_frame))
        logger.info(
            f"[SockJS-WS] 自动完成 STOMP 握手: session={session_id}, user_id={user_id}"
        )

    # 启动心跳
    if not session.heartbeat_task:
        session.heartbeat_task = asyncio.create_task(session.start_heartbeat())

    try:
        while True:
            data = await websocket.receive_text()
            session.last_heartbeat = time.time()

            # ── 解析 SockJS 帧 ──────────────────────────
            if data == "h":
                # 心跳响应 — 什么也不做
                continue

            if data.startswith("c"):
                # 客户端关闭
                logger.info(f"[SockJS-WS] 客户端关闭: session={session_id}")
                break

            if data.startswith("a["):
                # 数据帧 — 提取内层 STOMP 消息
                logger.info(
                    f"[SockJS-WS] 收到 SockJS 数据帧: session={session_id}, "
                    f"raw_len={len(data)}, preview={data[:120]}"
                )
                messages = _parse_sockjs_data(data)
                for msg in messages:
                    await _process_stomp_frame(session, msg)
            else:
                logger.info(f"[SockJS-WS] 收到非数据帧: session={session_id}, data={data[:100]}...")

    except Exception as e:
        logger.warning(f"[SockJS-WS] 连接异常: session={session_id}, error={e}")
    finally:
        logger.info(f"[SockJS-WS] 连接断开: session={session_id}")
        await sockjs_manager.remove(session_id)
        await session.close()


# ════════════════════════════════════════════════════════════════
# 辅助函数
# ════════════════════════════════════════════════════════════════

def _parse_sockjs_data(raw: str) -> list[str]:
    """解析 SockJS 数据帧，返回内层消息列表。

    支持格式:
      a["msg"]       → ["msg"]
      ["msg1","msg2"] → ["msg1", "msg2"]  (XHR Send body)

    处理 STOMP 内嵌帧的特殊情况:
      STOMP 帧包含 \\x00 (null byte) 终止符，JavaScript JSON.stringify()
      会将其转义为 \\u0000。但部分 sockjs-client 版本或传输层可能直接
      携带原始 \\x00 字符，导致 Python json.loads() 失败。
      本方法对两种编码均做兼容。
    """
    text = raw.strip()
    if not text:
        return []

    if text.startswith("a["):
        inner = text[1:]  # 去掉前导 'a'
    elif text.startswith("["):
        inner = text
    else:
        # 纯文本消息（非 SockJS 封装）
        return [text]

    # ── 尝试标准 JSON 解析 ──
    try:
        arr = json.loads(inner)
    except json.JSONDecodeError:
        # ── 兼容 null byte 编码 ──
        # 将原始 \\x00 替换为 JSON 合法的 \\u0000 后重试
        sanitized = inner.replace("\x00", "\\u0000")
        try:
            arr = json.loads(sanitized)
        except json.JSONDecodeError:
            logger.debug(f"[SockJS] JSON 解析失败: {text[:200]}")
            return []

    if isinstance(arr, list):
        # 将导出的字符串中的 \\u0000 还原为 \\x00 (STOMP 帧终止符)
        return [str(x).replace("\\u0000", "\x00") for x in arr]
    return [str(arr).replace("\\u0000", "\x00")]


async def _process_stomp_frame(session: SockJSSession, raw: str):
    """处理内层 STOMP 帧。

    识别 CONNECT / SUBSCRIBE / UNSUBSCRIBE / DISCONNECT / SEND 命令。
    """
    frame = SockJSSession.parse_stomp_frame(raw)
    if not frame:
        logger.info(f"[SockJS] ⚠️ 非 STOMP 帧 (忽略): raw={raw[:200]!r}")
        return

    command = frame["command"]
    headers = frame["headers"]
    body = frame.get("body", "")

    logger.info(
        f"[SockJS] STOMP {command}: session={session.session_id}, "
        f"headers={headers}"
    )

    if command == "CONNECT":
        # ── STOMP CONNECT — 验证 JWT，返回 CONNECTED ──
        auth_header = headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
        elif session.token:
            token = session.token
        else:
            token = None

        user_id = await _authenticate_token(token)
        if user_id is None and session.user_id is None:
            # 认证失败 — 发送 ERROR 帧
            err = SockJSSession.stomp_error("Authentication failed")
            await session.send_stomp(err)
            return

        if user_id:
            session.user_id = user_id
            await sockjs_manager.bind_user(session.session_id, user_id)

        session.connected = True
        logger.info(f"[SockJS] STOMP CONNECT 成功: user_id={session.user_id}")
        await session.send_stomp(SockJSSession.stomp_connected())

    elif command == "SUBSCRIBE":
        # ── STOMP SUBSCRIBE — 注册订阅 ──
        destination = headers.get("destination", "")
        sub_id = headers.get("id", f"sub-{len(session.subscriptions)}")
        session.subscriptions[sub_id] = destination
        logger.info(f"[SockJS] STOMP SUBSCRIBE: {destination} (id={sub_id})")

    elif command == "UNSUBSCRIBE":
        # ── STOMP UNSUBSCRIBE — 移除订阅 ──
        sub_id = headers.get("id", "")
        removed = session.subscriptions.pop(sub_id, None)
        if removed:
            logger.info(f"[SockJS] STOMP UNSUBSCRIBE: {removed} (id={sub_id})")

    elif command == "DISCONNECT":
        # ── STOMP DISCONNECT — 客户端主动断开 ──
        logger.info(f"[SockJS] STOMP DISCONNECT: session={session.session_id}")
        # 发送 RECEIPT 确认
        receipt = headers.get("receipt", "")
        if receipt:
            await session.send_stomp(f"RECEIPT\nreceipt-id:{receipt}\n\n\x00")
        await session.close()
        await sockjs_manager.remove(session.session_id)

    elif command == "SEND":
        # ── STOMP SEND — 客户端发送消息到服务器（如心跳响应）──
        destination = headers.get("destination", "")
        logger.debug(f"[SockJS] STOMP SEND → {destination}")
        # 目前不需要处理客户端上行消息
    else:
        logger.debug(f"[SockJS] 未知 STOMP 命令: {command}")


# ════════════════════════════════════════════════════════════════
# 兼容性导出 — 旧版 ConnectionManager 消息推送桥接
# ════════════════════════════════════════════════════════════════

async def sockjs_bridge_send_to_user(user_id: int, message: dict) -> int:
    """向后兼容 — 同时推送 SockJS 会话和原生 WebSocket 连接。"""
    sockjs_count = await sockjs_manager.push_to_user(user_id, message)
    ws_count = await ws_manager.send_to_user(user_id, message)
    total = sockjs_count + ws_count
    if total == 0:
        logger.warning(
            f"[SockJS-Bridge] 通知未送达任何连接: user_id={user_id}, "
            f"sockjs={sockjs_count}, native_ws={ws_count}"
        )
    return total
