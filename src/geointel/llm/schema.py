"""极简 JSON Schema 校验（零依赖；够用即可，无需 jsonschema 包）。"""

from __future__ import annotations

from typing import Any

# 触发器元素的最小契约。放在这里而不是 analysis 层，是因为依赖方向是
# analysis → llm；反过来会形成循环导入（实测过，ImportError）。


class SchemaError(ValueError):
    pass


_TYPES: dict[str, tuple[type, ...]] = {
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "number": (int, float),
    "integer": (int,),
    "boolean": (bool,),
    "null": (type(None),),
}


def validate(data: Any, schema: dict[str, Any], path: str = "$") -> Any:
    """校验并返回 data；失败抛 SchemaError（带路径，便于模型自我修复）。"""
    t = schema.get("type")
    if t:
        types = _TYPES.get(t)
        if types and not isinstance(data, types):
            raise SchemaError(f"{path}: expected {t}, got {type(data).__name__}")
        if t == "integer" and isinstance(data, bool):
            raise SchemaError(f"{path}: expected integer, got bool")

    if t == "object" or "properties" in schema:
        props = schema.get("properties", {})
        for req in schema.get("required", []):
            if req not in data:
                raise SchemaError(f"{path}: missing required field '{req}'")
        for key, sub in props.items():
            if key in data:
                validate(data[key], sub, f"{path}.{key}")

    if t == "array" and "items" in schema:
        for i, el in enumerate(data):
            validate(el, schema["items"], f"{path}[{i}]")

    if "enum" in schema and data not in schema["enum"]:
        raise SchemaError(f"{path}: {data!r} not in {schema['enum']}")

    if isinstance(data, (int, float)) and not isinstance(data, bool):
        if "minimum" in schema and data < schema["minimum"]:
            raise SchemaError(f"{path}: {data} < minimum {schema['minimum']}")
        if "maximum" in schema and data > schema["maximum"]:
            raise SchemaError(f"{path}: {data} > maximum {schema['maximum']}")
    return data


# 触发器元素的最小契约。校验器只认 type/enum/minimum/items，
# 所以「非空且字段齐全」只能表达这么细；语义检查在 analysis/trigger_lint.py。
TRIGGER_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    # 只要求 id 和 description——有这两项就能被人读懂、也能被扫描器跳过。
    # type / threshold 都不设必填：都能安全推断（type 按描述，threshold 默认 1）。
    #
    # 这里踩过一个坑：设成必填后，一条备忘因为少个 "type" 字段重试三次、
    # 整篇报废。**校验失败的正确处置是降级，不是丢掉整篇判断。**
    # 语义层面的严格要求交给 trigger_lint（生成后体检，不阻断入库）。
    "required": ["id", "description"],
    "properties": {
        "id": {"type": "string"},
        "description": {"type": "string"},
        "type": {"type": "string", "enum": ["count", "value"]},
        "threshold": {"type": "number"},
        "keywords": {"type": "array"},
        "action": {"type": "string"},
    },
}


# 复用的 schema
MEMO_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["question", "confidence", "scenarios", "triggers", "body"],
    "properties": {
        "question": {"type": "string"},
        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
        "invalidation": {"type": "string"},
        "scenarios": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name", "prob"],
                "properties": {
                    "name": {"type": "string"},
                    "prob": {"type": "number", "minimum": 0, "maximum": 100},
                },
            },
        },
        # 触发器必须能机械执行，否则扫描器数出来的东西和判断本身无关。
        # 早先这里是裸的 {"type": "array"}，元素零约束，于是 202 个存量触发器里
        # 有 28 个把数值判据（"UST 10Y ≥ 5.25%"）标成了 count 型，
        # 6 个用了单字符关键词（"B" 命中 31 条 "plan B"）。
        #
        # 元素定义只有一份，在 analysis/trigger_lint.py——那里既有 schema
        # 又有语义检查（数值判据必须是 value、count 必须有多个关键词）。
        # 检查器和建议器用两套逻辑，迟早会互相打架。
        "triggers": {"type": "array", "items": TRIGGER_ITEM_SCHEMA},
        "forecasts": {"type": "array"},
        "body": {"type": "string"},
    },
}

WATCH_VERIFY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["relevant", "reason"],
    "properties": {"relevant": {"type": "boolean"}, "reason": {"type": "string"}},
}
