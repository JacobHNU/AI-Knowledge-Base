"""自定义 JSON 响应类 —— 自动将 Long 类型整数转为字符串。

JavaScript 的 Number 类型最大安全整数为 2^53 - 1 (9007199254740991)。
Snowflake ID（约 18-19 位十进制数）超过此范围，直接返回数字会导致前端
JSON.parse 后精度丢失。

本模块提供 LongSafeJSONResponse，递归遍历响应数据中所有整数，
将超过 JS_MAX_SAFE_INTEGER 的值自动转为字符串，并对外层 JSON 响应体
无其他影响（小整数、浮点数、布尔值、日期字符串等保持原样）。

使用方式（在 main.py 中）:
    from common.json_response import LongSafeJSONResponse
    app = FastAPI(default_response_class=LongSafeJSONResponse, ...)

如果需要手动使用:
    from common.json_response import LongSafeJSONResponse
    return LongSafeJSONResponse(content=some_dict)
"""

from __future__ import annotations

import json
from typing import Any

from fastapi.responses import JSONResponse

# JavaScript Number.MAX_SAFE_INTEGER = 2^53 - 1
JS_MAX_SAFE_INTEGER = 9007199254740991


def _convert_large_ints(obj: Any) -> Any:
    """递归转换对象中所有超过 JS 安全范围的整数为字符串。

    Args:
        obj: 任意 Python 对象（dict / list / int / str / ...）

    Returns:
        转换后的对象
    """
    if isinstance(obj, dict):
        return {k: _convert_large_ints(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_convert_large_ints(item) for item in obj]
    if isinstance(obj, tuple):
        return tuple(_convert_large_ints(item) for item in obj)
    if isinstance(obj, int) and not isinstance(obj, bool):
        if obj > JS_MAX_SAFE_INTEGER or obj < -JS_MAX_SAFE_INTEGER:
            return str(obj)
    return obj


class LongSafeJSONResponse(JSONResponse):
    """FastAPI JSON 响应类 —— 自动将超大整数转为字符串。

    继承自 Starlette JSONResponse，在 render 阶段对所有响应内容
    调用 _convert_large_ints，将 Snowflake ID 等 Long 值转为字符串。
    """

    def render(self, content: Any) -> bytes:
        """将响应内容序列化为 JSON 字节串。

        先递归转换超大整数，再通过标准 json.dumps 序列化。

        Args:
            content: FastAPI 编码后的响应内容（dict / list / Pydantic model）

        Returns:
            UTF-8 编码的 JSON 字节串
        """
        content = _convert_large_ints(content)
        return json.dumps(
            content,
            ensure_ascii=False,
            allow_nan=False,
            indent=None,
            separators=(",", ":"),
        ).encode("utf-8")
