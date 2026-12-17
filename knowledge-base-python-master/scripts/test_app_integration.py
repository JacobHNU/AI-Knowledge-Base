"""诊断: 对比 standalone (工作) vs app (不工作) 的 consumer 行为。

用法:
  python3 scripts/test_app_integration.py
"""

import asyncio
import json
import sys
import uuid

sys.path.insert(0, "/Users/mac/Documents/ai-test/cc/enterprise-knowledge-base/project/knowledge-base-python")

import aio_pika
from loguru import logger
from config import settings

TEST_ID = f"diag-{uuid.uuid4().hex[:8]}"
TEST_QUEUE = f"kb.notification.review.queue.{TEST_ID}"
TEST_EXCHANGE = "kb.notification.exchange"
TEST_BIND = f"notification.review.{TEST_ID}.*"
TEST_RK = f"notification.review.{TEST_ID}.approved"


async def main() -> int:
    logger.info(f"=== 诊断: queue={TEST_QUEUE} ===")

    # ── Cleanup ──
    try:
        c = await aio_pika.connect_robust(settings.rabbitmq_url)
        ch = await c.channel()
        await ch.queue_delete(TEST_QUEUE)
        await ch.close()
        await c.close()
    except Exception:
        pass
    await asyncio.sleep(0.3)

    # ── Test A: 完全复制 standalone 测试 (should WORK) ──
    logger.info("\n--- Test A: 完全 standalone 模式 ---")
    conn_a = await aio_pika.connect_robust(settings.rabbitmq_url)
    channel_a = await conn_a.channel()
    exchange_a = await channel_a.declare_exchange(TEST_EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True)
    queue_a = await channel_a.declare_queue(TEST_QUEUE, durable=True)
    await queue_a.bind(exchange_a, routing_key=TEST_BIND)

    received_a = []

    async def cb_a(msg):
        async with msg.process():
            body = json.loads(msg.body.decode())
            received_a.append(body)
            logger.info(f"[Test A] 📩 收到: {body.get('eventType')}")

    tag_a = await queue_a.consume(cb_a, consumer_tag="test-a")
    # 验证
    vq_a = await channel_a.declare_queue(TEST_QUEUE, durable=True, passive=True)
    cc_a = vq_a.declaration_result.consumer_count if vq_a.declaration_result else 0
    logger.info(f"[Test A] tag={tag_a}, active_consumers={cc_a}")

    # 发布
    await exchange_a.publish(
        aio_pika.Message(body=json.dumps({"eventType": "TEST_A"}).encode(), content_type="application/json"),
        routing_key=TEST_RK, mandatory=True,
    )

    await asyncio.sleep(1)
    logger.info(f"[Test A] received={len(received_a)}")

    await channel_a.close()
    await conn_a.close()
    await asyncio.sleep(0.3)

    # ── Cleanup again ──
    try:
        c2 = await aio_pika.connect_robust(settings.rabbitmq_url)
        ch2 = await c2.channel()
        await ch2.queue_delete(TEST_QUEUE)
        await ch2.close()
        await c2.close()
    except Exception:
        pass
    await asyncio.sleep(0.3)

    # ── Test B: 模拟 app 的 connect() + consume() 两步骤 ──
    logger.info("\n--- Test B: 模拟 app 的两步骤模式 ---")
    conn_b = await aio_pika.connect_robust(settings.rabbitmq_url)

    # Step 1: "connect()" - declare exchange, queue, bind
    channel_b = await conn_b.channel()
    await channel_b.set_qos(prefetch_count=10)
    exchange_b = await channel_b.declare_exchange(TEST_EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True)
    queue_b = await channel_b.declare_queue(TEST_QUEUE, durable=True)
    await queue_b.bind(exchange_b, routing_key=TEST_BIND)
    # ADD CALLBACKS LIKE APP DOES
    conn_b.close_callbacks.add(lambda conn, exc: logger.info(f"[Test B] connection closed: {exc}"))
    conn_b.reconnect_callbacks.add(lambda conn: logger.info(f"[Test B] reconnected"))

    # Verify
    vq_b1 = await channel_b.declare_queue(TEST_QUEUE, durable=True, passive=True)
    cc_b1 = vq_b1.declaration_result.consumer_count if vq_b1.declaration_result else 0
    logger.info(f"[Test B] After connect(): consumers={cc_b1}")

    # Step 2: "consume()" - re-declare queue, bind again, register consumer
    queue_b2 = await channel_b.declare_queue(TEST_QUEUE, durable=True)
    await queue_b2.bind(exchange_b, routing_key=TEST_BIND)

    received_b = []

    async def cb_b(msg):
        async with msg.process():
            body = json.loads(msg.body.decode())
            received_b.append(body)
            logger.info(f"[Test B] 📩 收到: {body.get('eventType')}")

    tag_b = await queue_b2.consume(cb_b, consumer_tag="test-b")

    # Verify
    vq_b2 = await channel_b.declare_queue(TEST_QUEUE, durable=True, passive=True)
    cc_b2 = vq_b2.declaration_result.consumer_count if vq_b2.declaration_result else 0
    logger.info(f"[Test B] After consume(): tag={tag_b}, consumers={cc_b2}")

    # Publish
    await exchange_b.publish(
        aio_pika.Message(body=json.dumps({"eventType": "TEST_B"}).encode(), content_type="application/json"),
        routing_key=TEST_RK, mandatory=True,
    )

    await asyncio.sleep(1)
    logger.info(f"[Test B] received={len(received_b)}")

    await channel_b.close()
    await conn_b.close()

    # ── Summary ──
    logger.info(f"\n=== Summary ===")
    logger.info(f"Test A (standalone): consumers={cc_a}, received={len(received_a)}")
    logger.info(f"Test B (app style):  consumers={cc_b2}, received={len(received_b)}")

    if len(received_b) >= 1:
        logger.info(f"✅ Test B passed - consumer works!")
        return 0
    else:
        logger.error(f"❌ Test B failed - consumer NOT receiving messages")
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()) or 0)
