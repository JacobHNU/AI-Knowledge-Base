"""审核通知消息监听器 — 与 Java ReviewNotificationListener 完全对应。

监听 RabbitMQ 审核通知队列（kb.notification.review.queue.{instanceId}），
接收 ReviewEventDTO 事件后执行持久化通知（写入数据库）和 WebSocket 实时推送。

事件类型处理:
  - SUBMITTED — 文档提交审核 → 通知审核者，若无审核者则通知作者
  - APPROVED  — 审核通过       → 通知文档作者
  - REJECTED  — 审核驳回       → 通知文档作者

对应 Java:
  com.knowledge.base.foundation.mq.ReviewNotificationListener
  @RabbitListener(queues = "#{@reviewNotificationQueue.name}")
"""

from typing import Optional

from loguru import logger

from apps.foundation.services.notification_service import NotificationService
from apps.foundation.schemas.notification import NotificationCreateDTO
from apps.foundation.websocket.sockjs_handler import sockjs_bridge_send_to_user


class ReviewNotificationListener:
    """审核通知消息监听器 — 消费 ReviewEventDTO 并推送通知。

    对应 Java @Component ReviewNotificationListener。
    在应用启动时注册为 RabbitMQ 消费者，在后台持续监听。
    """

    def __init__(self) -> None:
        self._running = False

    # ── 入口：消息分发 ────────────────────────────────────────

    async def on_message(self, message: dict) -> None:
        """从 RabbitMQ 队列接收消息并分发处理。

        对应 Java @RabbitListener 标注的方法。
        消息已被 common/rabbitmq.py 的 consume() 反序列化为 dict。

        Args:
            message: 反序列化后的 ReviewEventDTO 字典
        """
        event_type = message.get("eventType", "").upper()
        document_id = message.get("documentId") or message.get("document_id", "")
        document_title = message.get("documentTitle") or message.get("document_title", "")
        author_id = message.get("authorId") or message.get("author_id")
        author_name = message.get("authorName") or message.get("author_name", "")
        reviewer_id = message.get("reviewerId") or message.get("reviewer_id")
        reviewer_name = message.get("reviewerName") or message.get("reviewer_name", "")
        review_comment = message.get("reviewComment") or message.get("review_comment")
        review_level = message.get("reviewLevel") or message.get("review_level", 1)

        doc_label = document_title if document_title else f"文档#{document_id}"

        if not event_type:
            logger.warning(f"[审核通知监听] 收到空 eventType 的消息: {message}")
            return

        if event_type == "SUBMITTED":
            await self._handle_submitted(
                document_id=document_id,
                document_title=doc_label,
                author_id=author_id,
                author_name=author_name or f"用户#{author_id}",
                reviewer_id=reviewer_id,
                reviewer_name=reviewer_name,
                review_level=review_level,
            )
        elif event_type == "APPROVED":
            await self._handle_approved(
                document_id=document_id,
                document_title=doc_label,
                author_id=author_id,
                reviewer_id=reviewer_id,
                reviewer_name=reviewer_name,
                review_comment=review_comment,
            )
        elif event_type == "REJECTED":
            await self._handle_rejected(
                document_id=document_id,
                document_title=doc_label,
                author_id=author_id,
                reviewer_id=reviewer_id,
                reviewer_name=reviewer_name,
                review_comment=review_comment,
            )
        else:
            logger.warning(f"[审核通知监听] 未知事件类型: {event_type}")

    # ── 处理：提交审核 ────────────────────────────────────────

    async def _handle_submitted(
        self,
        document_id: int,
        document_title: str,
        author_id: Optional[int],
        author_name: str,
        reviewer_id: Optional[int],
        reviewer_name: Optional[str],
        review_level: Optional[int],
    ) -> None:
        """处理文档提交审核事件。

        匹配 Java ReviewNotificationListener.handleSubmitted() → persistAndPush():
        1. 通知所有指定审核者
        2. 若无审核者（reviewerId=0/None），回退通知作者

        Args:
            document_id: 文档 ID
            document_title: 文档标题
            author_id: 文档作者 ID
            author_name: 文档作者名称
            reviewer_id: 审核者 ID
            reviewer_name: 审核者名称
            review_level: 审核级别
        """
        logger.info(
            f"[审核通知监听] 收到提交审核事件: doc={document_id}, "
            f"reviewer={reviewer_id}, author={author_id}"
        )

        if reviewer_id and reviewer_id != 0:
            # 通知审核者
            await self._persist_and_push(
                user_id=reviewer_id,
                user_name=reviewer_name,
                notification_type="review",
                title="新文档待审核",
                content=f"用户「{author_name}」提交了文档《{document_title}》，请及时审核。",
                link=f"/review/documents/{document_id}",
                related_type="document",
                related_id=document_id,
                extra_payload={"documentId": document_id},
            )
        elif author_id:
            # 无审核者 — 回退通知作者（匹配 Java fallback 逻辑）
            await self._persist_and_push(
                user_id=author_id,
                user_name=author_name,
                notification_type="review",
                title="文档已提交审核",
                content=f"您的文档《{document_title}》已提交审核，请等待审核员处理。",
                link=f"/review/documents/{document_id}",
                related_type="document",
                related_id=document_id,
                extra_payload={"documentId": document_id},
            )

    # ── 处理：审核通过 ────────────────────────────────────────

    async def _handle_approved(
        self,
        document_id: int,
        document_title: str,
        author_id: Optional[int],
        reviewer_id: Optional[int],
        reviewer_name: Optional[str],
        review_comment: Optional[str],
    ) -> None:
        """处理审核通过事件。

        匹配 Java ReviewNotificationListener.handleApproved() → persistAndPush():
        通知文档作者其文档已通过审核。

        Args:
            document_id: 文档 ID
            document_title: 文档标题
            author_id: 文档作者 ID
            reviewer_id: 审核者 ID
            reviewer_name: 审核者名称
            review_comment: 审核意见
        """
        logger.info(
            f"[审核通知监听] 收到审核通过事件: doc={document_id}, author={author_id}"
        )

        if not author_id:
            logger.warning(f"[审核通知监听] 审核通过事件缺少 authorId: doc={document_id}")
            return

        await self._persist_and_push(
            user_id=author_id,
            user_name=None,
            notification_type="review",
            title="文档审核通过",
            content=f"您的文档《{document_title}》已通过审核，正式发布。",
            link=f"/review/documents/{document_id}",
            related_type="document",
            related_id=document_id,
            extra_payload={"documentId": document_id},
        )

    # ── 处理：审核驳回 ────────────────────────────────────────

    async def _handle_rejected(
        self,
        document_id: int,
        document_title: str,
        author_id: Optional[int],
        reviewer_id: Optional[int],
        reviewer_name: Optional[str],
        review_comment: Optional[str],
    ) -> None:
        """处理审核驳回事件。

        匹配 Java ReviewNotificationListener.handleRejected() → persistAndPush():
        通知文档作者其文档被驳回。

        Args:
            document_id: 文档 ID
            document_title: 文档标题
            author_id: 文档作者 ID
            reviewer_id: 审核者 ID
            reviewer_name: 审核者名称
            review_comment: 驳回原因
        """
        logger.info(
            f"[审核通知监听] 收到审核驳回事件: doc={document_id}, author={author_id}"
        )

        if not author_id:
            logger.warning(f"[审核通知监听] 审核驳回事件缺少 authorId: doc={document_id}")
            return

        reason = review_comment if review_comment else "未填写原因"

        await self._persist_and_push(
            user_id=author_id,
            user_name=None,
            notification_type="review",
            title="文档审核驳回",
            content=f"您的文档《{document_title}》未通过审核，驳回原因：{reason}",
            link=f"/review/documents/{document_id}",
            related_type="document",
            related_id=document_id,
            extra_payload={"documentId": document_id},
        )

    # ── 持久化 + WebSocket 推送 ───────────────────────────────

    async def _persist_and_push(
        self,
        user_id: int,
        user_name: Optional[str],
        notification_type: str,
        title: str,
        content: str,
        link: str,
        related_type: str,
        related_id: int,
        extra_payload: dict,
    ) -> None:
        """持久化通知到数据库并通过 WebSocket 实时推送给目标用户。

        匹配 Java ReviewNotificationListener.persistAndPush()：
        1. INSERT INTO kb_notification ...
        2. messagingTemplate.convertAndSendToUser(userId, "/queue/notifications", payload)

        Args:
            user_id: 目标用户 ID
            user_name: 目标用户名
            notification_type: 通知类型
            title: 通知标题
            content: 通知内容
            link: 跳转链接
            related_type: 关联实体类型
            related_id: 关联实体 ID
            extra_payload: WebSocket 推送的额外字段
        """
        try:
            # ── 1. 数据库持久化 ──
            dto = NotificationCreateDTO(
                user_id=user_id,
                user_name=user_name,
                notification_type=notification_type,
                title=title,
                content=content,
                link=link,
                related_type=related_type,
                related_id=related_id,
            )
            data = await NotificationService.send_notification(dto)
            notification_id = data.get("id") if data else None

            logger.info(
                f"[审核通知监听] 已持久化通知: id={notification_id}, "
                f"user={user_id}, type={notification_type}, doc={related_id}"
            )

            # ── 2. WebSocket 实时推送 ──
            ws_payload = {
                "notificationType": notification_type,
                "title": title,
                "content": content,
                "link": link,
                **extra_payload,
            }
            delivered = await sockjs_bridge_send_to_user(user_id, ws_payload)

            if delivered > 0:
                logger.info(
                    f"[审核通知监听] 已推送 WebSocket: user={user_id}, "
                    f"type={notification_type}, delivered={delivered}"
                )
            else:
                logger.warning(
                    f"[审核通知监听] WebSocket 推送未送达: user={user_id}, "
                    f"type={notification_type}（用户可能无活跃连接）"
                )

        except Exception as e:
            logger.error(
                f"[审核通知监听] persistAndPush 失败: "
                f"user={user_id}, type={notification_type}, error={e}"
            )


# ════════════════════════════════════════════════════════════════
# 模块级单例
# ════════════════════════════════════════════════════════════════

review_notification_listener = ReviewNotificationListener()
