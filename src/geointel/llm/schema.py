"""极简 JSON Schema 校验（零依赖；够用即可，无需 jsonschema 包）。"""

from __future__ import annotations

from typing import Any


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
        "triggers": {"type": "array"},
        "forecasts": {"type": "array"},
        "body": {"type": "string"},
    },
}

WATCH_VERIFY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["relevant", "reason"],
    "properties": {"relevant": {"type": "boolean"}, "reason": {"type": "string"}},
}
