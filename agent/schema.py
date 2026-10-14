

class ValidationError(ValueError):
    pass


def validate(value, schema, at="arguments"):
    supported = {"type", "properties", "required", "additionalProperties", "items",
                 "enum", "minLength", "maxLength", "minItems", "maxItems", "description"}
    if set(schema) - supported:
        raise ValidationError(f"{at}: неподдерживаемое ключевое слово схемы")
    kinds = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int}
    kind = schema.get("type")
    if kind not in kinds or type(value) is not kinds[kind]:
        raise ValidationError(f"{at}: ожидается тип {kind}")
    if "enum" in schema and value not in schema["enum"]:
        raise ValidationError(f"{at}: значение не разрешено")
    if kind == "object":
        props = schema.get("properties", {})
        if set(schema.get("required", [])) - value.keys():
            raise ValidationError(f"{at}: отсутствуют обязательные поля")
        if schema.get("additionalProperties", True) is False and value.keys() - props.keys():
            raise ValidationError(f"{at}: неизвестные поля")
        for key, item in value.items():
            if key in props:
                validate(item, props[key], f"{at}.{key}")
    if kind == "array":
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", 10000):
            raise ValidationError(f"{at}: недопустимая длина массива")
        for item in value:
            validate(item, schema["items"], at + "[]")
    if kind == "string" and not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 1000000):
        raise ValidationError(f"{at}: недопустимая длина строки")


def obj(properties):
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


def string(**kw):
    return {"type": "string", **kw}


def array(items, **kw):
    return {"type": "array", "items": items, **kw}


VERIFY = obj({"kind": string(enum=["read", "file", "command"]), "target": string(minLength=1)})
STEP = obj({"id": string(minLength=1, maxLength=80), "description": string(minLength=1),
            "dependencies": array(string()), "tools": array(string(), minItems=1),
            "verification": VERIFY})
PLAN = obj({"goal": string(minLength=1), "steps": array(STEP, minItems=1, maxItems=30),
            "risks": array(string()), "assumptions": array(string()),
            "done_when": string(minLength=1)})
SCHEMAS = {
    "list_files": obj({"path": string(minLength=1)}),
    "read_file": obj({"path": string(minLength=1)}),
    "write_file": obj({"path": string(minLength=1), "content": string(maxLength=1000000)}),
    "delete_file": obj({"path": string(minLength=1)}),
    "Bash": obj({"command": string(minLength=1, maxLength=1024), "cwd": string(minLength=1)}),
    "submit_plan": PLAN,
    "complete_task": obj({"task_id": string(minLength=1), "evidence_call_id": string(minLength=1)}),
}
DESCRIPTIONS = {
    "list_files": "Рекурсивно найти доступные файлы в относительном каталоге workspace.",
    "read_file": "Прочитать файл UTF-8 внутри workspace. Результат может быть усечён.",
    "write_file": "Создать или заменить файл UTF-8. Тесты и защищённые пути менять запрещено.",
    "delete_file": "Удалить один обычный файл. Всегда требуется явное подтверждение пользователя.",
    "Bash": "Выполнить точную простую команду из policy через Bash с лимитом времени и вывода.",
    "submit_plan": "Сохранить структурированный план с зависимостями и проверяемыми результатами. Ожидать утверждения.",
    "complete_task": "Попросить runtime проверить результат текущей задачи по успешному вызову инструмента.",
}


def tool_definitions():
    return [{"type": "function", "function": {"name": name, "description": DESCRIPTIONS[name],
            "parameters": schema}} for name, schema in SCHEMAS.items()]
