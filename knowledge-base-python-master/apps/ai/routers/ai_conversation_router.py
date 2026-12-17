"""AI对话管理路由 - 对话的增删改查接口。

提供AI对话会话的完整CRUD REST API：
- GET  /                          - 获取用户的所有对话列表
- POST /                          - 创建新对话
- GET  /{conv_id}                 - 获取对话详情（含消息列表）
- PUT  /{conv_id}                 - 更新对话标题
- PUT  /{conv_id}/title           - 更新对话标题（专用接口）
- GET  /{conv_id}/messages        - 分页获取对话消息列表
- DELETE /{conv_id}               - 软删除对话及其所有消息
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from loguru import logger

from common.result import Result, PageResult
from common.deps import get_current_user, get_optional_user, UserContext
from apps.ai.schemas.conversation import ConversationCreate, ConversationUpdate, ConversationTitleUpdate
from apps.ai.services.ai_conversation_service import ConversationService

router = APIRouter(tags=["AI对话"])


# ---------------------------------------------------------------------------
# GET / - 获取用户对话列表
# 前端调用 GET /api/ai/conversation/list，经 GatewayPathRewriter 剥离 /list
# 后缀并转为复数 /api/ai/conversations，命中此路由。
# ---------------------------------------------------------------------------

@router.get("")
async def list_conversations(
    current: int = Query(1, ge=1, description="页码"),
    size: int = Query(10, ge=1, le=100, description="每页条数"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """分页获取当前登录用户的所有对话列表。

    匹配Java后端 AiConversationController 的 GET /conversation/list 接口。
    返回 Java 分页格式（PageResult），前端通过 data.records 获取对话数组。

    Args:
        current: 当前页码。
        size: 每页条数。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含分页对话列表的统一响应。
    """
    logger.info(f"查询对话列表: user_id={user.user_id}, page={current}/{size}")

    conversations, total = await ConversationService.list_conversations(
        user_id=user.user_id,
        current=current,
        size=size,
    )
    logger.info(f"对话列表查询完成: user_id={user.user_id}, count={len(conversations)}, total={total}")

    page_result = PageResult.of(
        current=current,
        size=size,
        total=total,
        records=conversations,
    )
    return Result.success(
        data=page_result.model_dump(),
        message="查询成功",
    ).model_dump()


# ---------------------------------------------------------------------------
# GET /list - 获取用户对话列表（兼容路径）
# 注意：GatewayPathRewriter 会将 /list 后缀剥离，此路由作为备份。
# ---------------------------------------------------------------------------

@router.get("/list", include_in_schema=False)
async def list_conversations_java(
    current: int = Query(1, ge=1, description="页码"),
    size: int = Query(10, ge=1, le=100, description="每页条数"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """分页获取当前登录用户的所有对话列表（Java兼容路径，PageResult格式）。

    匹配Java后端 AiConversationController 的 GET /conversation/list 接口。

    Args:
        current: 当前页码。
        size: 每页条数。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含分页对话列表的统一响应。
    """
    logger.info(f"查询对话列表(/list): user_id={user.user_id}, page={current}/{size}")

    conversations, total = await ConversationService.list_conversations(
        user_id=user.user_id,
        current=current,
        size=size,
    )
    logger.info(f"对话列表查询完成: user_id={user.user_id}, count={len(conversations)}, total={total}")

    page_result = PageResult.of(
        current=current,
        size=size,
        total=total,
        records=conversations,
    )
    return Result.success(
        data=page_result.model_dump(),
        message="查询成功",
    ).model_dump()


# ---------------------------------------------------------------------------
# GET /{conv_id} - 获取对话详情（含消息）
# ---------------------------------------------------------------------------

@router.get("/{conv_id}")
async def get_conversation(
    conv_id: int,
    include_messages: bool = Query(True, description="是否包含消息列表"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """获取单个对话的详细信息。

    可选择是否同时返回对话中的所有消息。

    Args:
        conv_id: 对话ID。
        include_messages: 是否在响应中包含消息列表，默认True。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含ConversationVO数据的统一响应。
    """
    logger.info(f"查询对话详情: conv_id={conv_id}, include_messages={include_messages}")

    conversation = await ConversationService.get_conversation(conv_id, include_messages)
    logger.info(f"对话详情查询完成: conv_id={conv_id}")

    return Result.success(
        data=conversation,
        message="查询成功",
    ).model_dump()


# ---------------------------------------------------------------------------
# POST / - 创建新对话
# ---------------------------------------------------------------------------

@router.post("")
async def create_conversation(
    req: ConversationCreate,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """创建新的AI对话会话。

    Args:
        req: ConversationCreate，包含对话标题和模型类型。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含新创建对话信息的统一响应。
    """
    logger.info(f"创建对话: user_id={user.user_id}, title='{req.title}', model_type={req.model_type}")

    conversation = await ConversationService.create_conversation(
        user_id=user.user_id,
        title=req.title,
        model_type=req.model_type,
    )
    logger.info(f"对话创建成功: conv_id={conversation.get('id')}")

    return Result.success(
        data=conversation,
        message="创建成功",
    ).model_dump()


# ---------------------------------------------------------------------------
# PUT /{conv_id} - 更新对话标题
# ---------------------------------------------------------------------------

@router.put("/{conv_id}")
async def update_conversation(
    conv_id: int,
    req: ConversationUpdate,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """更新对话标题。

    Args:
        conv_id: 对话ID。
        req: ConversationUpdate，包含新的对话标题。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含更新后对话信息的统一响应。
    """
    logger.info(f"更新对话标题: conv_id={conv_id}, title='{req.title}'")

    conversation = await ConversationService.update_conversation(conv_id, req.title)
    logger.info(f"对话标题更新成功: conv_id={conv_id}")

    return Result.success(
        data=conversation,
        message="更新成功",
    ).model_dump()


# ---------------------------------------------------------------------------
# PUT /{conv_id}/title - 更新对话标题（专用接口）
# ---------------------------------------------------------------------------

@router.put("/{conv_id}/title")
async def update_conversation_title(
    conv_id: int,
    req: ConversationTitleUpdate,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """更新对话标题（专用接口）。

    与 PUT /{conv_id} 功能相同，但使用更语义化的路径。
    匹配Java后端 AiConversationController 的 PUT /conversations/{id}/title 接口。

    Args:
        conv_id: 对话ID。
        req: ConversationTitleUpdate，包含新的对话标题。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含更新后对话信息的统一响应。
    """
    logger.info(f"更新对话标题（专用接口）: conv_id={conv_id}, title='{req.title}'")

    conversation = await ConversationService.update_conversation(conv_id, req.title)
    logger.info(f"对话标题更新成功: conv_id={conv_id}")

    return Result.success(
        data=conversation,
        message="标题更新成功",
    ).model_dump()


# ---------------------------------------------------------------------------
# GET /{conv_id}/messages - 分页获取对话消息
# ---------------------------------------------------------------------------

@router.get("/{conv_id}/messages")
async def get_conversation_messages(
    conv_id: int,
    current: int = Query(1, ge=1, description="当前页码"),
    size: int = Query(10, ge=1, le=100, description="每页条数"),
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """分页获取对话中的消息列表。

    匹配Java后端 AiConversationController 的 GET /conversations/{id}/messages 接口。

    Args:
        conv_id: 对话ID。
        current: 当前页码，从1开始。
        size: 每页条数，最大100。
        user: 当前登录用户上下文。

    Returns:
        Result: 包含分页消息数据的统一响应。
    """
    logger.info(f"分页查询对话消息: conv_id={conv_id}, page={current}, size={size}")

    messages, total = await ConversationService.get_conversation_messages_paginated(
        conv_id=conv_id,
        current=current,
        size=size,
    )

    page_result = PageResult.of(
        current=current,
        size=size,
        total=total,
        records=messages,
    )

    logger.info(f"分页查询消息完成: conv_id={conv_id}, total={total}")
    return Result.success(
        data=page_result.model_dump(),
        message="查询成功",
    ).model_dump()


# ---------------------------------------------------------------------------
# DELETE /{conv_id} - 删除对话
# ---------------------------------------------------------------------------

@router.delete("/{conv_id}")
async def delete_conversation(
    conv_id: int,
    user: UserContext = Depends(get_optional_user),
) -> Result:
    """软删除对话及其所有关联消息。

    同时将对话和对话下所有消息的 deleted 字段设为 1，
    不进行物理删除，保留数据用于审计和分析。

    Args:
        conv_id: 对话ID。
        user: 当前登录用户上下文。

    Returns:
        Result: 删除成功的统一响应。
    """
    logger.info(f"删除对话: conv_id={conv_id}, user_id={user.user_id}")

    await ConversationService.delete_conversation(conv_id)
    logger.info(f"对话删除成功: conv_id={conv_id}")

    return Result.success(message="删除成功").model_dump()
