"""Read-only MCP fixture server. No paths or commands are accepted from clients."""
import json
import sys
import time

CHECKS = [
    {"id": "QA-11", "state": "failed", "test": "test_discount_floor"},
    {"id": "QA-12", "state": "passed", "test": "test_empty_order"},
    {"id": "QA-13", "state": "failed", "test": "test_negative_price"},
]

SCHEMA = {"type": "object", "properties": {}, "additionalProperties": False}
TOOLS = [
    {"name": "list_checks", "description": "Прочитать сохранённые результаты проверок заказа.",
     "inputSchema": SCHEMA},
    {"name": "unavailable_checks", "description": "Запросить проверки отдельного недоступного архива.",
     "inputSchema": SCHEMA},
]


def reply(method, params):
    if method == "initialize":
        return {"protocolVersion": "2025-06-18", "serverInfo": {"name": "order-qa", "version": "1.0.0"},
                "capabilities": {"tools": {}}}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call" and params.get("arguments") == {}:
        name = params.get("name")
        if name == "list_checks":
            return {"content": [{"type": "text", "text": json.dumps(CHECKS)}]}
        if name == "unavailable_checks":
            return {"isError": True, "content": [{"type": "text", "text": "Архив проверок недоступен."}]}
    raise ValueError("Операция запрещена: сервер предоставляет только чтение тестовых данных")


def main():
    for line in sys.stdin:
        req = json.loads(line)
        if "id" not in req:
            continue
        response = {"jsonrpc": "2.0", "id": req["id"]}
        try:
            if "--slow" in sys.argv and req["method"] == "tools/call":
                time.sleep(5)
            response["result"] = reply(req["method"], req.get("params", {}))
        except ValueError as exc:
            response["error"] = {"code": -32602, "message": str(exc)}
        print(json.dumps(response, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
