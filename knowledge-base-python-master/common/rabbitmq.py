"""RabbitMQ 异步连接管理器 — 与 Java RabbitMQConfig 对应。

使用 aio-pika 提供异步 RabbitMQ 连接管理。
负责声明通知交换机、队列及绑定关系，并提供消息发布和消费基础设施。

队列名与路由键使用 InstanceIdentifier 进行实例隔离，
确保多开发者本地环境的消息互不干扰（匹配 Java 逻辑）。

对应 Java:
  - kb-document/RabbitMQConfig    (发布端 — 通知交换机)
  - kb-foundation/RabbitMQConfig  (消费端 — 完整队列配置)
"""

import asyncio
import json
import uuid
from typing import Optional, Callable, Awaitable

import aio_pika
from aio_pika.abc import AbstractRobustConnection, AbstractRobustChannel, AbstractRobustExchange
from loguru import logger

from config import settings


# ================================================================
# 常量 — 与 Java 各 RabbitMQConfig 类完全对应
# ================================================================

# Exchange 名称（全局共享）
NOTIFICATION_EXCHANGE = "kb.notification.exchange"

# Queue／Routing Key 名称生成函数（实例隔离）
_instance_id: Optional[str] = None


def get_instance_id() -> str:
    """获取当前实例 ID，用于队列名和路由键的实例隔离。

    Priority (matching Java InstanceIdentifier):
    1. 配置 rabbitmq_instance_id（非空且非默认）
    2. 主机名
    3. 随机 UUID 前 8 位
    """
    global _instance_id
    if _instance_id is None:
        if settings.rabbitmq_instance_id and settings.rabbitmq_instance_id != "python":
            _instance_id = settings.rabbitmq_instance_id
        else:
            import socket
            hostname = socket.gethostname()
            if hostname:
                _instance_id = hostname.replace(".", "-")
            else:
                _instance_id = uuid.uuid4().hex[:8]
        logger.info(f"[RabbitMQ] Instance ID: {_instance_id}")
    return _instance_id


def review_notification_queue_name() -> str:
    """审核通知队列名 — 匹配 Java reviewNotificationQueueName()"""
    return f"kb.notification.review.queue.{get_instance_id()}"


def review_notification_routing_key() -> str:
    """审核通知路由键（通配符） — 匹配 Java reviewNotificationRoutingKey()"""
    return f"notification.review.{get_instance_id()}.*"


def review_notification_routing_key_for(event_type: str) -> str:
    """指定事件类型的审核通知路由键 — 匹配 Java convertAndSend 实际使用的 routing key"""
    return f"notification.review.{get_instance_id()}.{event_type}"


# ================================================================
# Connection Manager
# ================================================================

class RabbitMQManager:
    """RabbitMQ 异步连接管理器单例。

    管理 aio-pika 连接的完整生命周期：
    - 启动时建立连接、创建信道
    - 声明交换机、队列、绑定
    - 提供发布和消费方法
    - 关闭时优雅释放资源

    对应 Java Spring Boot RabbitAutoConfiguration + RabbitMQConfig Beans。
    """

    def __init__(self) -> None:
        self._connection: Optional[AbstractRobustConnection] = None
        self._channel: Optional[AbstractRobustChannel] = None
        self._exchange: Optional[AbstractRobustExchange] = None
        self._review_queue = None
        self._lock = asyncio.Lock()

    # ── 属性 ──────────────────────────────────────────────────

    @property
    def connection(self) -> Optional[AbstractRobustConnection]:
        return self._connection

    @property
    def channel(self) -> Optional[AbstractRobustChannel]:
        return self._channel

    @property
    def exchange(self) -> Optional[AbstractRobustExchange]:
        """通知 TopicExchange — 匹配 Java notificationExchange()"""
        return self._exchange

    # ── 连接生命周期 ──────────────────────────────────────────

    async def connect(self, timeout: int = 5) -> None:
        """建立 RabbitMQ 连接并声明交换机/队列/绑定。

        对应 Java Spring Boot 启动时自动创建的 Connection + Declarables。

        Args:
            timeout: 首次连接超时秒数，默认 5 秒。超时后抛出 asyncio.TimeoutError。
        """
        async with self._lock:
            if self._connection is not None and not self._connection.is_closed:
                logger.info("[RabbitMQ] Already connected")
                return

            url = settings.rabbitmq_url
            logger.info(f"[RabbitMQ] Connecting to {settings.rabbitmq_host}:{settings.rabbitmq_port}...")

            # connect_robust() 会无限重试，用 asyncio.wait_for 限制首次连接超时
            self._connection = await asyncio.wait_for(
                aio_pika.connect_robust(
                    url,
                    client_properties={
                        "connection_name": f"knowledge-base-python-{get_instance_id()}",
                    },
                ),
                timeout=timeout,
            )

            # 等待连接稳定（robust connection 内部需要初始化）
            await asyncio.sleep(0.3)

            self._channel = await self._connection.channel()
            # 设置 prefetch=10（匹配 Java kb-foundation application.yml）
            await self._channel.set_qos(prefetch_count=10)

            # ── 声明通知交换机（TopicExchange, durable） ──
            self._exchange = await self._channel.declare_exchange(
                NOTIFICATION_EXCHANGE,
                aio_pika.ExchangeType.TOPIC,
                durable=True,
            )

            # ── 声明审核通知队列（实例隔离） ──
            self._review_queue = await self._channel.declare_queue(
                review_notification_queue_name(),
                durable=True,
            )
            await self._review_queue.bind(
                self._exchange,
                routing_key=review_notification_routing_key(),
            )

            # 关闭/重连回调 (aio-pika 9.x: close_callbacks / reconnect_callbacks 是 CallbackSet 属性)
            # reconnect_callbacks 不支持 async，需要用 lambda 调度
            self._connection.close_callbacks.add(self._on_connection_closed)
            self._connection.reconnect_callbacks.add(
                lambda conn: asyncio.ensure_future(self._on_reconnect(conn))
            )

            logger.info(
                f"[RabbitMQ] Connected. Exchange={NOTIFICATION_EXCHANGE}, "
                f"Queue={review_notification_queue_name()}"
            )

    async def close(self) -> None:
        """关闭 RabbitMQ 连接。

        消费者随 channel 关闭自动取消（aio-pika 管理）。
        对应 Java Spring Boot 关闭时的资源释放。
        """
        async with self._lock:
            # Close channel (also cancels all consumers on that channel)
            if self._channel and not self._channel.is_closed:
                try:
                    await self._channel.close()
                except Exception:
                    pass

            # Close connection
            if self._connection and not self._connection.is_closed:
                try:
                    await self._connection.close()
                except Exception:
                    pass

            self._channel = None
            self._connection = None
            self._exchange = None
            logger.info("[RabbitMQ] Disconnected")

    # ── 发布消息 ──────────────────────────────────────────────

    async def publish(
        self,
        routing_key: str,
        body: dict,
        correlation_id: Optional[str] = None,
        content_type: str = "application/json",
    ) -> bool:
        """发布 JSON 消息到通知交换机。

        映射 Java RabbitTemplate.convertAndSend(exchange, routingKey, message)。

        Args:
            routing_key: 路由键（如 notification.review.python.approved）
            body: 消息体字典（自动 JSON 序列化）
            correlation_id: 关联 ID（发布确认追踪用）
            content_type: 内容类型

        Returns:
            True 如果消息已送达交换机
        """
        if not self._connection or self._connection.is_closed:
            logger.error("[RabbitMQ] Cannot publish: not connected")
            return False

        if not self._exchange:
            logger.error("[RabbitMQ] Cannot publish: exchange not declared")
            return False

        if correlation_id is None:
            correlation_id = str(uuid.uuid4())

        message = aio_pika.Message(
            body=json.dumps(body, ensure_ascii=False, default=str).encode("utf-8"),
            content_type=content_type,
            correlation_id=correlation_id,
            content_encoding="utf-8",
            message_id=str(uuid.uuid4()),
            timestamp=datetime_to_epoch(),
        )

        try:
            # aio-pika 使用 mandatory=True 模式（匹配 Java setMandatory(true)）
            await self._exchange.publish(
                message,
                routing_key=routing_key,
                mandatory=True,
            )
            logger.debug(f"[RabbitMQ] Published to {routing_key}, correlation_id={correlation_id}")
            return True
        except aio_pika.exceptions.UnroutableError:
            logger.error(
                f"[RabbitMQ] Message unroutable: exchange={NOTIFICATION_EXCHANGE}, "
                f"routing_key={routing_key}"
            )
            return False
        except Exception as e:
            logger.error(f"[RabbitMQ] Publish failed: {e}")
            return False

    # ── 消费消息 ──────────────────────────────────────────────

    async def consume(
        self,
        queue_name: str,
        callback: Callable[[dict], Awaitable[None]],
        consumer_tag: Optional[str] = None,
    ) -> str:
        """启动消息消费者 — 使用 queue.consume() 注册持久回调。

        映射 Java @RabbitListener(queues = "...") 注解。

        Args:
            queue_name: 要消费的队列名
            callback: 异步回调函数，接收反序列化后的消息体 dict
            consumer_tag: 消费者标签（可选）

        Returns:
            实际的 consumer tag 字符串
        """
        if not self._channel or self._channel.is_closed:
            raise RuntimeError("[RabbitMQ] Cannot consume: channel not open")

        if not self._exchange:
            raise RuntimeError("[RabbitMQ] Cannot consume: exchange not declared")

        # 获取队列对象（已在 connect() 中声明并绑定，此处 idempotent）
        queue = await self._channel.declare_queue(queue_name, durable=True)
        await queue.bind(self._exchange, routing_key=review_notification_routing_key())

        async def _on_message(message: aio_pika.abc.AbstractIncomingMessage) -> None:
            """aio-pika 消息回调 — 被 I/O 循环调用。"""
            async with message.process():
                try:
                    body = json.loads(message.body.decode("utf-8"))
                    logger.info(
                        f"[RabbitMQ] 📩 收到消息: queue={queue_name}, "
                        f"correlation_id={message.correlation_id}"
                    )
                    await callback(body)
                except json.JSONDecodeError as e:
                    logger.error(f"[RabbitMQ] JSON 解析失败: {e}")
                except Exception as e:
                    logger.error(f"[RabbitMQ] 消费者回调异常: {e}", exc_info=True)

        # queue.consume() 直接注册回调（aio-pika 9.x 已验证可用）
        tag = await queue.consume(_on_message, consumer_tag=consumer_tag)

        logger.info(
            f"[RabbitMQ] ✅ 消费者已注册: tag={tag}, queue={queue_name}"
        )

        return tag

    # ── 连接事件回调 ──────────────────────────────────────────

    def _on_connection_closed(self, connection, exc) -> None:
        """同步回调 — aio-pika 9.x CallbackSet 不支持 async。"""
        logger.warning(f"[RabbitMQ] Connection closed: {exc}")
        self._exchange = None

    async def _on_reconnect(self, connection):
        logger.info("[RabbitMQ] Reconnected — re-declaring topology...")
        # Re-declare channel and topology
        self._channel = await connection.channel()
        await self._channel.set_qos(prefetch_count=10)

        self._exchange = await self._channel.declare_exchange(
            NOTIFICATION_EXCHANGE,
            aio_pika.ExchangeType.TOPIC,
            durable=True,
        )

        queue = await self._channel.declare_queue(
            review_notification_queue_name(),
            durable=True,
        )
        await queue.bind(self._exchange, routing_key=review_notification_routing_key())
        logger.info("[RabbitMQ] Topology re-declared after reconnect")


# ── 辅助函数 ──────────────────────────────────────────────────

def datetime_to_epoch() -> int:
    """返回当前时间的 UTC epoch 秒（用于消息时间戳）。"""
    import time
    return int(time.time())


# ════════════════════════════════════════════════════════════════
# 模块级单例 — 与应用生命周期绑定
# ════════════════════════════════════════════════════════════════

rabbitmq_manager = RabbitMQManager()
