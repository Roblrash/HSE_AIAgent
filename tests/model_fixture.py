"""Scripted model responses for runtime tests."""
import json


FIXED_ORDER = '''def calculate_total(prices: list[float], discount_percent: float) -> float:
    if not 0 <= discount_percent <= 100:
        raise ValueError("Процент скидки должен быть от 0 до 100")
    return sum(prices) * (1 - discount_percent / 100)
'''


def tool_call(call_id, name, **args):
    return {"id": call_id, "type": "function", "function": {"name": name,
            "arguments": json.dumps(args, ensure_ascii=False)}}


def response(*calls, content=None):
    return {"role": "assistant", "content": content, **({"tool_calls": list(calls)} if calls else {})}


def fixture_plan(command="python -B -m unittest -v"):
    return {"goal": "Исправить стоимость заказа, сохранив тесты",
            "steps": [
                {"id": "inspect", "description": "Найти и прочитать расчёт и тесты", "dependencies": [],
                 "tools": ["list_files", "read_file"], "verification": {"kind": "read", "target": "order.py"}},
                {"id": "fix", "description": "Исправить скидку и проверку диапазона", "dependencies": ["inspect"],
                 "tools": ["write_file"], "verification": {"kind": "file", "target": "order.py"}},
                {"id": "verify", "description": "Проверить исходные тесты через Bash", "dependencies": ["fix"],
                 "tools": ["Bash"], "verification": {"kind": "command", "target": command}}],
            "risks": ["Тестовый код запускается с правами пользователя"],
            "assumptions": ["Используется учебная копия без секретов"],
            "done_when": "Оба теста проходят, test_order.py не изменён"}


class WorkflowModel:
    def complete(self, messages, tools):
        context = json.loads(messages[-1]["content"].removeprefix("Контекст runtime: "))
        done = {m["tool_call_id"] for m in messages if m["role"] == "tool"}
        commands = context["allowed_commands"]
        command = next(c for c in commands if "unittest" in c)
        if context["phase"] == "planning":
            if "plan-list" not in done:
                return response(tool_call("plan-list", "list_files", path="."))
            if "plan-read" not in done:
                return response(tool_call("plan-read", "read_file", path="order.py"),
                                tool_call("plan-tests", "read_file", path="test_order.py"))
            return response(tool_call("plan", "submit_plan", **fixture_plan(command)))
        task = context["current_task"]
        if task is None:
            return response(content="Расчёт скидки исправлен, диапазон проверяется. Исходные тесты прошли через Bash.")
        if task["id"] == "inspect":
            if "inspect-read" not in done:
                return response(tool_call("inspect-read", "read_file", path="order.py"))
            return response(tool_call("inspect-done", "complete_task", task_id="inspect", evidence_call_id="inspect-read"))
        if task["id"] in {"fix", "work"} and "fix-write" not in done:
            if task["id"] == "work" and "exec-list" not in done:
                return response(tool_call("exec-list", "list_files", path="."))
            if task["id"] == "work" and "exec-read" not in done:
                return response(tool_call("exec-read", "read_file", path="order.py"),
                                tool_call("exec-tests", "read_file", path="test_order.py"))
            return response(tool_call("fix-write", "write_file", path="order.py", content=FIXED_ORDER))
        if task["id"] == "fix":
            return response(tool_call("fix-done", "complete_task", task_id="fix", evidence_call_id="fix-write"))
        if "verify-bash" not in done:
            return response(tool_call("verify-bash", "Bash", command=command, cwd="."))
        return response(tool_call("verify-done", "complete_task", task_id=task["id"], evidence_call_id="verify-bash"))
