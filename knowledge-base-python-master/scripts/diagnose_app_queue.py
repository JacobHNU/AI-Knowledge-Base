"""诊断 app 实际使用的 RabbitMQ 队列状态。

用法:
  python3 scripts/diagnose_app_queue.py
"""

import asyncio
import json
import sys

sys.path.insert(0, "/Users/mac/Documents/ai-test/cc/enterprise-knowledge-base/project/knowledge-base-python")

import aio_pika
from config import settings
from common.rabbitmq import (
    NOTIFICATION_EXCHANGE,
    review_notification_queue_name,
    review_notification_routing_key,
    get_instance_id,
)


async def main():
    instance_id = get_instance_id()
    queue_name = review_notification_queue_name()
    routing_pattern = review_notification_routing_key()

    logger.info(f"=== 诊断 APP 队列状态 ===")
    logger.info(f"Instance ID: {instance_id}")
    logger.info(f"Queue: {queue_name}")
    logger.info(f"Bind pattern: {routing_pattern}")

    url = settings.rabbitmq_url
    conn = await aio_pika.connect_robust(url)
    channel = await conn.channel()

    # ── 查看队列信息 ──
    try:
        queue = await channel.declare_queue(queue_name, durable=True, passive=True)
        result = queue.declaration_result
        if result:
            logger.info(f"队列存在: {queue_name}")
            logger.info(f"  → 消费者数: {result.consumer_count}")
            logger.info(f"  → 消息等待数: {result.message_count}")
            if result.message_count > 0:
                logger.warning(f"  ⚠️ 有 {result.message_count} 条消息卡在队列中未被消费!")
                # Purge them for a clean start
                # await queue.purge()
                # logger.info(f"  → 已清空队列")
        else:
            logger.error(f"  ❌ declaration_result 为空")
    except Exception as e:
        logger.error(f"  ❌ 队列不存在或无法访问: {e}")

    # ── 尝试消费卡住的消息 ──
    queue = await channel.declare_queue(queue_name, durable=True)
    await queue.bind(
        await channel.declare_exchange(NOTIFICATION_EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True),
        routing_key=routing_pattern,
    )

    received = []

    async def catch_up(message):
        async with message.process():
            body = json.loads(message.body.decode("utf-8"))
            received.append(body)
            logger.info(f"  [catch-up] 收到历史消息: {body.get('eventType')} doc={body.get('documentId')}")

    ct = await queue.consume(catch_up, consumer_tag="diagnose-catch-up")
    logger.info(f"  consumer_tag={ct}, 等待 3 秒收历史消息...")
    await asyncio.sleep(3)

    if received:
        logger.info(f"  共收到 {len(received)} 条历史消息")
    else:
        logger.info(f"  没有历史消息")

    # ── 发布新消息测试 ──
    exchange = await channel.declare_exchange(NOTIFICATION_EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True)
    test_rk = f"notification.review.{instance_id}.approved"
    test_msg = aio_pika.Message(
        body=json.dumps({"eventType": "APPROVED", "documentId": 99999, "documentTitle": "诊断测试"}).encode(),
        content_type="application/json",
    )

    logger.info(f"  发布新测试消息, routing_key={test_rk}")
    await exchange.publish(test_msg, routing_key=test_rk, mandatory=True)
    await asyncio.sleep(1)

    if len(received) > 0:
        logger.info(f"  ✅ 新消息也能收到! 总收到 {len(received)} 条")
    else:
        logger.error(f"  ❌ 连新消息都收不到 (但 mandatory 没报错, 说明消息已入队)")

    # ── 再次查看队列 ──
    queue2 = await channel.declare_queue(queue_name, durable=True, passive=True)
    result2 = queue2.declaration_result
    if result2:
        logger.info(f"  最终队列: consumers={result2.consumer_count}, messages={result2.message_count}")

    await channel.close()
    await conn.close()
    logger.info(f"诊断完成")


if __name__ == "__main__":
    from loguru import logger
    asyncio.run(main())
