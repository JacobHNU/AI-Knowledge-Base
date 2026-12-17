"""转码消息收发 — 对应 Java ``TranscodeMessage`` + ``TranscodeConsumer``。

Java 侧：
- 发布端 ``FileServiceImpl.convertFileFormat`` → ``RabbitTemplate.convertAndSend``
  到 ``transcode.exchange``，路由键 ``transcode.{instanceId}``，消息体 ``TranscodeMessage``
- 消费端 ``TranscodeConsumer`` 监听 ``transcode.queue``，串行执行
  「PROCESSING → HLS 转码 → 缩略图 → DONE/FAILED」

本模块复用 ``RabbitMQManager`` 已建立的连接（独立 channel + 独立交换机/队列，
不影响通知链路），实现同一套异步语义。

注意：本模块使用与 Java 相同的实例隔离策略（InstanceIdentifier），
避免多开发者本地环境互相消费对方的转码消息。
"""

from __future__ import annotations

import json
import uuid
from typing import Any, Dict, Optional

import aio_pika
from aio_pika.abc import AbstractRobustChannel, AbstractRobustExchange
from loguru import logger

from common.rabbitmq import get_instance_id, rabbitmq_manager
from apps.file.services.media_service import MediaService

# 与 Java RabbitMQConfig.TRANSCODE_EXCHANGE 对应
TRANSCODE_EXCHANGE = "transcode.exchange"


def transcode_queue_name() -> str:
    """转码队列名（实例隔离）——对应 Java transcodeQueueName()。"""
    return f"kb.transcode.queue.{get_instance_id()}"


def transcode_routing_key() -> str:
    """转码路由键（实例隔离）——对应 Java "transcode." + instanceId。"""
    return f"transcode.{get_instance_id()}"


class TranscodeMQ:
    """转码消息队列（发布 + 消费）。"""

    def __init__(self) -> None:
        self._channel: Optional[AbstractRobustChannel] = None
        self._exchange: Optional[AbstractRobustExchange] = None
        self._consumer_tag: Optional[str] = None

    @property
    def available(self) -> bool:
        """交换机是否已就绪（可用于判断 MQ 是否可用）。"""
        return self._exchange is not None

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    async def start(self) -> bool:
        """声明转码交换机/队列并注册消费者。返回是否启动成功。"""
        connection = rabbitmq_manager.connection
        if connection is None or connection.is_closed:
            logger.warning("[转码MQ] RabbitMQ 未连接，转码将回退为进程内后台任务")
            return False

        try:
            self._channel = await connection.channel()
            # 转码为重型任务，prefetch=1 保证串行处理
            await self._channel.set_qos(prefetch_count=1)

            self._exchange = await self._channel.declare_exchange(
                TRANSCODE_EXCHANGE,
                aio_pika.ExchangeType.DIRECT,
                durable=True,
            )
            queue = await self._channel.declare_queue(
                transcode_queue_name(),
                durable=True,
            )
            await queue.bind(self._exchange, routing_key=transcode_routing_key())

            self._consumer_tag = await queue.consume(self._on_message)
            logger.info(
                f"[转码MQ] 已启动: exchange={TRANSCODE_EXCHANGE}, "
                f"queue={transcode_queue_name()}, tag={self._consumer_tag}"
            )
            return True
        except Exception as exc:
            logger.warning(f"[转码MQ] 启动失败（转码将回退为进程内后台任务）: {exc}")
            self._exchange = None
            return False

    async def stop(self) -> None:
        """关闭转码 channel（消费者随之取消）。"""
        try:
            if self._channel and not self._channel.is_closed:
                await self._channel.close()
        except Exception as exc:
            logger.warning(f"[转码MQ] 关闭失败: {exc}")
        finally:
            self._channel = None
            self._exchange = None
            self._consumer_tag = None

    # ------------------------------------------------------------------
    # 发布
    # ------------------------------------------------------------------

    async def publish(self, file_id: int, target_format: str = "hls") -> bool:
        """发布转码任务消息。返回 False 表示 MQ 不可用（调用方应回退）。"""
        if not self._exchange:
            logger.warning("[转码MQ] 交换机未就绪，无法发布转码消息")
            return False

        body: Dict[str, Any] = {"fileId": file_id, "targetFormat": target_format}
        message = aio_pika.Message(
            body=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            content_type="application/json",
            correlation_id=str(uuid.uuid4()),
            content_encoding="utf-8",
        )
        try:
            await self._exchange.publish(
                message,
                routing_key=transcode_routing_key(),
                mandatory=True,
            )
            logger.info(f"[转码MQ] 转码消息已发布: fileId={file_id}, format={target_format}")
            return True
        except Exception as exc:
            logger.error(f"[转码MQ] 发布失败: fileId={file_id}, error={exc}")
            return False

    # ------------------------------------------------------------------
    # 消费
    # ------------------------------------------------------------------

    async def _on_message(self, message: aio_pika.abc.AbstractIncomingMessage) -> None:
        """消费转码消息（对应 Java TranscodeConsumer.handleTranscodeMessage）。"""
        async with message.process():
            try:
                payload = json.loads(message.body.decode("utf-8"))
            except json.JSONDecodeError as exc:
                logger.error(f"[转码MQ] 消息解析失败: {exc}")
                return

            file_id = payload.get("fileId") or payload.get("file_id")
            target_format = payload.get("targetFormat") or payload.get("target_format") or "hls"
            logger.info(f"[转码MQ] 收到转码消息: fileId={file_id}, targetFormat={target_format}")
            if file_id is None:
                logger.error("[转码MQ] 消息缺少 fileId，忽略")
                return

            # 异常在 handle_transcode 内部被捕获并写入 FAILED 状态
            await MediaService.handle_transcode(int(file_id), target_format)


# 全局单例
transcode_mq = TranscodeMQ()
