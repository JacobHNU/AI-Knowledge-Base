"""操作日志消息收发 —— 对应 Java ``OperationLogAspect`` 发布端 + ``OperationLogMQListener`` 消费端。

Java 拓扑：
- 交换机 ``kb.operationlog.exchange``，路由键 ``operationlog.{instanceId}.record``
- 队列由 kb-foundation 声明，消费者把事件写入 ``kb_operation_log`` 表

本模块复用 ``RabbitMQManager`` 已建立的连接（独立 channel + 独立交换机/队列，
不影响通知链路），实现同一套「异步落库」语义；实例隔离策略与 Java 一致。
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict, Optional

import aio_pika
from aio_pika.abc import AbstractRobustChannel, AbstractRobustExchange
from loguru import logger

from common.rabbitmq import get_instance_id, rabbitmq_manager

# 与 Java OperationLogAspect.OPERATION_LOG_EXCHANGE 对应
OPERATION_LOG_EXCHANGE = "kb.operationlog.exchange"


def operation_log_queue_name() -> str:
    """操作日志队列名（实例隔离）。"""
    return f"kb.operationlog.queue.{get_instance_id()}"


def operation_log_routing_key() -> str:
    """操作日志路由键（实例隔离）——对应 Java "operationlog." + instanceId + ".record"。"""
    return f"operationlog.{get_instance_id()}.record"


class OperationLogMQ:
    """操作日志消息队列（发布 + 消费落库）。"""

    def __init__(self) -> None:
        self._channel: Optional[AbstractRobustChannel] = None
        self._exchange: Optional[AbstractRobustExchange] = None
        self._consumer_tag: Optional[str] = None

    @property
    def available(self) -> bool:
        return self._exchange is not None

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    async def start(self) -> bool:
        """声明交换机/队列并注册消费者（把事件写入 kb_operation_log）。"""
        connection = rabbitmq_manager.connection
        if connection is None or connection.is_closed:
            logger.warning("[操作日志MQ] RabbitMQ 未连接，操作日志将回退为直写数据库")
            return False

        try:
            self._channel = await connection.channel()
            await self._channel.set_qos(prefetch_count=20)

            self._exchange = await self._channel.declare_exchange(
                OPERATION_LOG_EXCHANGE,
                aio_pika.ExchangeType.TOPIC,
                durable=True,
            )
            queue = await self._channel.declare_queue(
                operation_log_queue_name(),
                durable=True,
            )
            await queue.bind(self._exchange, routing_key=operation_log_routing_key())

            self._consumer_tag = await queue.consume(self._on_message)
            logger.info(
                f"[操作日志MQ] 已启动: exchange={OPERATION_LOG_EXCHANGE}, "
                f"queue={operation_log_queue_name()}, tag={self._consumer_tag}"
            )
            return True
        except Exception as exc:
            logger.warning(f"[操作日志MQ] 启动失败（将回退直写数据库）: {exc}")
            self._exchange = None
            return False

    async def stop(self) -> None:
        """关闭 channel（消费者随之取消）。"""
        try:
            if self._channel and not self._channel.is_closed:
                await self._channel.close()
        except Exception as exc:
            logger.warning(f"[操作日志MQ] 关闭失败: {exc}")
        finally:
            self._channel = None
            self._exchange = None
            self._consumer_tag = None

    # ------------------------------------------------------------------
    # 发布
    # ------------------------------------------------------------------

    async def publish(self, event: Dict[str, Any]) -> bool:
        """发布操作日志事件。返回 False 表示 MQ 不可用（调用方应回退直写）。"""
        if not self._exchange:
            return False
        message = aio_pika.Message(
            body=json.dumps(event, ensure_ascii=False, default=str).encode("utf-8"),
            content_type="application/json",
            correlation_id=str(uuid.uuid4()),
            content_encoding="utf-8",
        )
        try:
            await self._exchange.publish(
                message,
                routing_key=operation_log_routing_key(),
                mandatory=True,
            )
            return True
        except Exception as exc:
            logger.error(f"[操作日志MQ] 发布失败: {exc}")
            return False

    # ------------------------------------------------------------------
    # 消费（对应 Java OperationLogMQListener.handleOperationLogEvent）
    # ------------------------------------------------------------------

    async def _on_message(self, message: aio_pika.abc.AbstractIncomingMessage) -> None:
        async with message.process():
            try:
                event = json.loads(message.body.decode("utf-8"))
            except json.JSONDecodeError as exc:
                logger.error(f"[操作日志MQ] 消息解析失败: {exc}")
                return

            # 兼容 camelCase（Java 事件）与 snake_case
            def _pick(*keys: str, default: Any = None) -> Any:
                for key in keys:
                    if key in event and event[key] is not None:
                        return event[key]
                return default

            try:
                from apps.foundation.services.operation_log_service import OperationLogService

                await OperationLogService.create_log(
                    module=_pick("module"),
                    operation_type=_pick("operation_type", "operationType"),
                    operation_desc=_pick("operation_desc", "operationDesc"),
                    request_method=_pick("request_method", "requestMethod"),
                    request_url=_pick("request_url", "requestUrl"),
                    request_params=_pick("request_params", "requestParams"),
                    user_id=_pick("user_id", "userId"),
                    username=_pick("username"),
                    ip_address=_pick("ip_address", "ipAddress"),
                    location=_pick("location"),
                    user_agent=_pick("user_agent", "userAgent"),
                    execute_time=_pick("execute_time", "executeTime"),
                    status=_pick("status", default=1),
                    error_msg=_pick("error_msg", "errorMsg"),
                )
                logger.debug(
                    f"[操作日志MQ] 操作日志已落库: module={_pick('module')}, "
                    f"operation={_pick('operation_type', 'operationType')}"
                )
            except Exception as exc:
                # 不抛出异常，避免消息无限重试（与 Java 一致）
                logger.error(f"[操作日志MQ] 落库失败: {exc}")


# 全局单例
operation_log_mq = OperationLogMQ()
