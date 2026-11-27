import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


class ChatModel:
    def __init__(self, *, base=None, model=None):
        self.base = (base or os.environ.get("OPENAI_BASE_URL", "http://localhost:11434/v1/")).rstrip("/")
        self.key = os.environ.get("OPENAI_API_KEY", "")
        self.model = model or os.environ.get("OPENAI_MODEL", "")
        if not self.key or not self.model:
            raise ValueError("задайте OPENAI_API_KEY и OPENAI_MODEL; для запуска без ключа используйте demo")
        url = urlparse(self.base)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("OPENAI_BASE_URL должен быть HTTP(S) адресом без учётных данных и параметров")
        local_ollama = url.hostname in {"localhost", "127.0.0.1", "::1"} and url.port == 11434
        configured_limit = os.environ.get("AGENT_CONTEXT_LIMIT") or (os.environ.get("OLLAMA_CONTEXT_LENGTH", "16384") if local_ollama else "")
        self.context_limit = int(configured_limit) if configured_limit else None
        if self.context_limit is not None and self.context_limit <= 4096:
            raise ValueError("AGENT_CONTEXT_LIMIT должен оставлять окно для 4096 выходных токенов")

    def complete(self, messages, tools):
        body = json.dumps({"model": self.model, "messages": messages, "tools": tools,
                           "tool_choice": "auto", "temperature": 0.2, "max_tokens": 4096},
                          ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        # Guard local providers that otherwise may trim past messages. This bound is
        # deliberately conservative and is never reported as actual usage.
        if self.context_limit is not None and len(body) + 256 + 4096 > self.context_limit:
            raise ValueError("История сохранена полностью. Для следующего запроса увеличьте контекст модели или откройте новую сессию.")
        request = Request(self.base + "/chat/completions", data=body,
                          headers={"Content-Type": "application/json", "Authorization": "Bearer " + self.key})
        try:
            with urlopen(request, timeout=60) as response:
                raw = response.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                raise ValueError("ответ модели больше 2 МиБ")
            payload = json.loads(raw)
            message = payload["choices"][0]["message"]
            self.usage = payload.get("usage") or {}
            return {key: message[key] for key in ("role", "content", "tool_calls") if key in message}
        except HTTPError as exc:
            details = exc.read(65536).decode("utf-8", errors="replace").lower()
            if any(marker in details for marker in ("context_length_exceeded", "maximum context length",
                                                     "context window", "exceed_context_size_error")):
                raise ValueError("Контекст модели переполнен. История сохранена. Откройте новую сессию.") from None
            raise ValueError(f"API вернул HTTP {exc.code}; проверьте адрес, модель и доступ") from None
        except URLError:
            raise ValueError("API недоступен; проверьте OPENAI_BASE_URL и подключение") from None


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


def demo_plan(command="python -B -m unittest -v"):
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


class DemoModel:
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
            return response(tool_call("plan", "submit_plan", **demo_plan(command)))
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
