"""응답 스키마 코드 검증. JSON Schema 가운데 이 저장소의 스키마가 쓰는 부분만 다룬다.

다루는 키: type(object, array, string, integer, number, boolean), properties, required,
additionalProperties(false), items, enum, pattern, minItems, maxItems.
"""
import re

_TYPES = {
    "object": dict, "array": list, "string": str, "boolean": bool,
    "integer": int, "number": (int, float),
}


def validate(value, schema, path="$"):
    """스키마에 어긋난 곳을 문장 목록으로 돌려준다. 빈 목록이면 통과."""
    errors = []
    want = schema.get("type")
    if want:
        ok = isinstance(value, _TYPES[want])
        if want in ("integer", "number") and isinstance(value, bool):
            ok = False
        if not ok:
            return [f"{path}: {want} 이어야 하는데 {type(value).__name__}"]
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: 허용 값 {schema['enum']} 가 아님 ({value!r})")
    if isinstance(value, str) and "pattern" in schema and not re.fullmatch(schema["pattern"], value):
        errors.append(f"{path}: 형식 {schema['pattern']} 에 맞지 않음 ({value!r})")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}: 필수 키 {key} 없음")
        if schema.get("additionalProperties") is False:
            for key in value:
                if key not in props:
                    errors.append(f"{path}: 정의되지 않은 키 {key}")
        for key, sub in props.items():
            if key in value:
                errors.extend(validate(value[key], sub, f"{path}.{key}"))
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{path}: 항목이 {schema['minItems']}개보다 적음")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: 항목이 {schema['maxItems']}개보다 많음")
        if "items" in schema:
            for i, item in enumerate(value):
                errors.extend(validate(item, schema["items"], f"{path}[{i}]"))
    return errors
