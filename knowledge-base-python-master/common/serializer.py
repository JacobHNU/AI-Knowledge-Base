"""通用序列化工具 - 将 SQLAlchemy ORM 对象转换为与 Java 完全一致的 camelCase 字典。

所有 API 响应都应通过此模块标准化为 Java 兼容格式：
  - 列名: snake_case → camelCase
  - BigInteger 列: → 字符串（避免 JavaScript 精度丢失）
  - DateTime 列: → ISO 格式字符串（带 T 分隔符，如 "2026-06-19T10:24:37"）
  - None 值: → null
  - int 值: 保持原样（不做 boolean 转换）
  - 其他值: 保持数据库原始格式（不做类型转换）

使用方式:
    from common.serializer import model_to_dict

    config_dict = model_to_dict(config_orm_instance)

    # 添加额外计算字段
    config_dict["customField"] = some_computed_value
"""

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, inspect
from sqlalchemy.orm.exc import DetachedInstanceError


def to_camel_case(snake_str: str) -> str:
    """将 snake_case 字符串转换为 camelCase。

    Args:
        snake_str: snake_case 格式的字符串

    Returns:
        camelCase 格式的字符串

    Examples:
        to_camel_case("config_key")   → "configKey"
        to_camel_case("created_at")   → "createdAt"
        to_camel_case("is_public")    → "isPublic"
        to_camel_case("id")           → "id"
    """
    components = snake_str.split("_")
    return components[0] + "".join(x.title() for x in components[1:])


def model_to_dict(obj: Any, exclude: set = None) -> dict:
    """将 SQLAlchemy ORM 模型实例转换为 camelCase 字典。

    自动遍历对象的所有 SQLAlchemy Column，根据列类型决定转换策略。

    Args:
        obj: SQLAlchemy ORM 模型实例
        exclude: 要排除的列名集合（snake_case），如 {"password", "activation_token"}

    Returns:
        camelCase key 的字典，值与 Java 响应格式一致

    Examples:
        >>> config = await session.get(SystemConfig, 1)
        >>> d = model_to_dict(config)
        >>> d["configKey"]       # snake_case "config_key" → "configKey"
        >>> d["createdAt"]       # datetime → "2026-06-19T10:24:37"
        >>> d["id"]              # BigInteger → "2000000000000000001"
    """
    if exclude is None:
        exclude = set()
    result = {}
    state = inspect(obj)
    for column in obj.__table__.columns:
        key = column.name
        if key in exclude:
            continue
        try:
            value = getattr(obj, key)
        except DetachedInstanceError:
            # 对象已脱离 session，从实例字典中读取已加载的值
            value = state.dict.get(key)
        camel_key = to_camel_case(key)

        if value is None:
            result[camel_key] = None
        elif isinstance(value, datetime):
            result[camel_key] = value.strftime("%Y-%m-%dT%H:%M:%S")
        elif isinstance(column.type, BigInteger):
            result[camel_key] = str(value)
        else:
            result[camel_key] = value

    return result
