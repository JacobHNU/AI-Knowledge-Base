"""RabbitMQ 消费端诊断测试 — 独立验证 publish → consume 全链路。

用法:
  python3 scripts/test_rabbitmq_consumer.py
"""

import asyncio
import json
import sys
import uuid

# Add project root to path
sys.path.insert(0, "/Users/mac/Documents/ai-test/cc/enterprise-knowledge-base/project/knowledge-base-python")

import aio_pika
from loguru import logger

# Reuse project constants
from config import settings

NOTIFICATION_EXCHANGE = "kb.notification.exchange"
INSTANCE_ID = "test-consumer-debug"
QUEUE_NAME = f"kb.notification.review.queue.{INSTANCE_ID}"
ROUTING_KEY_PATTERN = f"notification.review.{INSTANCE_ID}.*"
ROUTING_KEY_PUBLISH = f"notification.review.{INSTANCE_ID}.approved"

_received_messages: list = []


async def test_consumer_callback(message: dict) -> None:
    """模拟 ReviewNotificationListener.on_message"""
    _received_messages.append(message)
    logger.info(f"[TEST CONSUMER] ✅ 回调被调用! eventType={message.get('eventType')}")


async def main():
    logger.info(f"=== RabbitMQ 消费端诊断启动 ===")
    logger.info(f"Server: {settings.rabbitmq_host}:{settings.rabbitmq_port}")
    logger.info(f"Exchange: {NOTIFICATION_EXCHANGE}")
    logger.info(f"Queue: {QUEUE_NAME}")
    logger.info(f"Bind: {ROUTING_KEY_PATTERN}")
    logger.info(f"Publish RK: {ROUTING_KEY_PUBLISH}")

    # ── Step 1: Connect ────────────────────────────────────
    url = settings.rabbitmq_url
    logger.info(f"Step 1: 连接 RabbitMQ...")
    connection = await aio_pika.connect_robust(
        url,
        client_properties={"connection_name": "test-consumer-debug"},
    )
    logger.info(f"Step 1: ✅ 已连接")

    # ── Step 2: Create channel ─────────────────────────────
    channel = await connection.channel()
    await channel.set_qos(prefetch_count=10)
    logger.info(f"Step 2: ✅ Channel 已创建")

    # ── Step 3: Declare exchange ───────────────────────────
    exchange = await channel.declare_exchange(
        NOTIFICATION_EXCHANGE,
        aio_pika.ExchangeType.TOPIC,
        durable=True,
    )
    logger.info(f"Step 3: ✅ Exchange 已声明: {NOTIFICATION_EXCHANGE}")

    # ── Step 4: Declare queue ──────────────────────────────
    queue = await channel.declare_queue(QUEUE_NAME, durable=True)
    logger.info(f"Step 4: ✅ Queue 已声明: {QUEUE_NAME}")

    # ── Step 5: Bind queue ─────────────────────────────────
    await queue.bind(exchange, routing_key=ROUTING_KEY_PATTERN)
    logger.info(f"Step 5: ✅ 绑定完成: {QUEUE_NAME} ← {ROUTING_KEY_PATTERN}")

    # ── Step 6: Register consumer ──────────────────────────
    async def on_message(message: aio_pika.abc.AbstractIncomingMessage) -> None:
        async with message.process():
            try:
                body = json.loads(message.body.decode("utf-8"))
                logger.info(
                    f"[TEST CONSUMER] 📩 收到消息! body={json.dumps(body, ensure_ascii=False)}, "
                    f"correlation_id={message.correlation_id}, routing_key={message.routing_key}"
                )
                await test_consumer_callback(body)
            except Exception as e:
                logger.error(f"[TEST CONSUMER] ❌ 处理失败: {e}", exc_info=True)

    consumer_tag = await queue.consume(on_message, consumer_tag="test-debug-consumer")
    logger.info(f"Step 6: ✅ 消费者已注册: tag={consumer_tag}")

    # Give it a moment to settle
    await asyncio.sleep(0.5)

    # ── Step 7: Publish test message ───────────────────────
    test_event = {
        "eventType": "APPROVED",
        "documentId": 9999,
        "documentTitle": "测试文档-诊断用",
        "authorId": 1,
        "authorName": "测试作者",
        "reviewerId": 2,
        "reviewerName": "测试审核者",
        "reviewRound": 1,
        "reviewLevel": 1,
        "reviewComment": "测试审核意见",
        "timestamp": "2026-06-28T13:00:00",
    }
    test_body = json.dumps(test_event, ensure_ascii=False).encode("utf-8")
    test_message = aio_pika.Message(
        body=test_body,
        content_type="application/json",
        correlation_id=str(uuid.uuid4()),
        message_id=str(uuid.uuid4()),
    )

    logger.info(f"Step 7: 发布测试消息, routing_key={ROUTING_KEY_PUBLISH}")
    confirmation = await exchange.publish(
        test_message,
        routing_key=ROUTING_KEY_PUBLISH,
        mandatory=True,
    )
    logger.info(f"Step 7: ✅ 发布完成 (mandatory 模式, 无 UnroutableError = 已路由到队列)")

    # ── Step 8: Wait for delivery ─────────────────────────
    logger.info(f"Step 8: 等待消息投递 (最多 5 秒)...")
    for i in range(50):
        await asyncio.sleep(0.1)
        if _received_messages:
            break

    # ── Step 9: Report ────────────────────────────────────
    if _received_messages:
        logger.info(f"✅✅✅ 消费端正常! 收到 {len(_received_messages)} 条消息")
        logger.info(f"    消息体: {json.dumps(_received_messages[0], ensure_ascii=False)}")
    else:
        logger.error(f"❌❌❌ 消费端异常! 5 秒内未收到任何消息")

        # Check queue message count
        queue_info = await channel.declare_queue(QUEUE_NAME, durable=True, passive=True)
        logger.error(f"    队列中等待的消息数: {queue_info.declaration_result.message_count if queue_info.declaration_result else 'unknown'}")

    # ── Cleanup ───────────────────────────────────────────
    logger.info(f"清理: 关闭连接...")
    await channel.close()
    await connection.close()
    logger.info(f"诊断完成")


if __name__ == "__main__":
    asyncio.run(main())
