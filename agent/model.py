import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


DEFAULT_BASE_URL = "http://127.0.0.1:11434/v1"
DEFAULT_LOCAL_MODEL = "qwen3:4b-instruct"


class ChatModel:
    def __init__(self, *, base=None, model=None):
        self.base = (base or os.environ.get("OPENAI_BASE_URL", DEFAULT_BASE_URL)).rstrip("/")
        url = urlparse(self.base)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("OPENAI_BASE_URL должен быть HTTP(S) адресом без учётных данных и параметров")
        self.local_ollama = url.hostname in {"localhost", "127.0.0.1", "::1"} and url.port == 11434
        self.key = os.environ.get("OPENAI_API_KEY", "")
        self.model = model or os.environ.get("OPENAI_MODEL") or (DEFAULT_LOCAL_MODEL if self.local_ollama else "")
        if not self.model or (not self.key and not self.local_ollama):
            raise ValueError("Для внешнего API укажите модель и задайте OPENAI_API_KEY в терминале перед запуском.")
        configured_limit = os.environ.get("AGENT_CONTEXT_LIMIT") or (os.environ.get("OLLAMA_CONTEXT_LENGTH", "16384") if self.local_ollama else "")
        self.context_limit = int(configured_limit) if configured_limit else None
        if self.context_limit is not None and self.context_limit <= 4096:
            raise ValueError("AGENT_CONTEXT_LIMIT должен оставлять окно для 4096 выходных токенов")

    def connection_help(self):
        if self.local_ollama:
            return "Запустите Ollama командой ollama serve и повторите подключение."
        return "Проверьте адрес API, доступ к модели и OPENAI_API_KEY."

    def probe(self):
        native = self.local_ollama and urlparse(self.base).path == "/v1"
        endpoint = self.base.removesuffix("/v1") + "/api/tags" if native else self.base + "/models"
        request = Request(endpoint, headers=self.authorization())
        try:
            with urlopen(request, timeout=3) as response:
                payload = json.loads(response.read(512 * 1024))
        except (OSError, ValueError):
            return {"online": False, "model": self.model, "help": self.connection_help()}
        entries = payload.get("models" if native else "data") if isinstance(payload, dict) else None
        if not isinstance(entries, list):
            return {"online": False, "model": self.model, "help": "API не вернул список моделей."}
        name_field = "name" if native else "id"
        online = any(isinstance(item, dict) and item.get(name_field) == self.model for item in entries)
        help_text = (f"Скачайте модель командой ollama pull {self.model}." if self.local_ollama
                     else "Выбранной модели нет в списке, который вернул API.")
        return {"online": online, "model": self.model, "help": "" if online else help_text}

    def authorization(self):
        return {"Authorization": "Bearer " + self.key} if self.key else {}

    def complete(self, messages, tools):
        body = json.dumps({"model": self.model, "messages": messages, "tools": tools,
                           "tool_choice": "auto", "temperature": 0.2, "max_tokens": 4096},
                          ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        # Guard local providers that otherwise may trim past messages. This bound is
        # deliberately conservative and is never reported as actual usage.
        if self.context_limit is not None and len(body) + 256 + 4096 > self.context_limit:
            raise ValueError("История сохранена полностью. Для следующего запроса увеличьте контекст модели или откройте новую сессию.")
        request = Request(self.base + "/chat/completions", data=body,
                          headers={"Content-Type": "application/json", **self.authorization()})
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
            raise ValueError("Модель недоступна. " + self.connection_help()) from None
