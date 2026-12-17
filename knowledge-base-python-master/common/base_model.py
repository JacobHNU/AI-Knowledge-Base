"""
SQLAlchemy ORM 基础模型 - 为所有数据库实体提供统一的基类。

由于实际 Java 数据库各表的审计字段并不统一（部分表缺少 updated_at、deleted、
create_by、update_by），本模块提供三级继承层次：

    Base (DeclarativeBase)
      ├── BaseModel          — 最小基类：仅 id + created_at（所有表共有）
      │     ├── SoftDeleteMixin    — 混入 deleted 字段
      │     ├── AuditMixin         — 混入 create_by + update_by
      │     └── TimestampMixin     — 混入 updated_at
      └── FullAuditModel    — 完整审计：BaseModel + 所有 Mixin（向后兼容）

⚠️ 审计字段使用 Python-side default（not server_default）：
  server_default=func.now() 会在 INSERT 后触发 SELECT 回取 MySQL 生成的值，
  在 aio-pika 回调等非 HTTP 请求上下文中会导致 MissingGreenlet 错误。
  改用 Python-side default 避免此问题，时间由应用端生成。
"""
from datetime import datetime
from typing import Optional

from loguru import logger
from sqlalchemy import BigInteger, Integer, DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .id_generator import id_generator


def _utcnow() -> datetime:
    """返回当前本地时间（与 MySQL NOW() 行为一致，无时区信息）。"""
    return datetime.now()


class Base(DeclarativeBase):
    """SQLAlchemy 声明式基类 - ORM 映射注册中心。"""
    pass


class BaseModel(Base):
    """最小实体基类 - 仅包含所有表共有的 id 和 created_at。

    各数据库表的审计字段并不统一：
    - kb_file / kb_ai_conversation 等: 无 updated_at
    - kb_search_history / kb_comment 等: 无 deleted
    - 关联表: 无 create_by / update_by

    因此将 optional 字段拆分为 Mixin，按需混入。
    """
    __abstract__ = True

    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=False, default=id_generator.next_id
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=_utcnow, nullable=False
    )


class TimestampMixin:
    """updated_at 混入 - 用于含 updated_at 列的表。"""
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=_utcnow, onupdate=_utcnow, nullable=False
    )


class SoftDeleteMixin:
    """逻辑删除混入 - 用于含 deleted 列的表。"""
    deleted: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class AuditMixin:
    """审计字段混入 - 用于含 create_by / update_by 列的表。"""
    create_by: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True, default=None)
    update_by: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True, default=None)


class FullAuditModel(BaseModel, TimestampMixin, SoftDeleteMixin, AuditMixin):
    """完整审计基类 - 包含所有审计字段，向后兼容旧代码。

    适用于表结构完整包含 id, created_at, updated_at, create_by, update_by, deleted 的实体。
    """
    __abstract__ = True


class BaseModelWithVersion(FullAuditModel):
    """带乐观锁版本号的实体基类。

    在 FullAuditModel 基础上增加 version 字段。
    """
    __abstract__ = True

    version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
