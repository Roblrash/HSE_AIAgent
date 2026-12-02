import json
import os
from pathlib import Path
from queue import Queue, Empty, Full
import re
import subprocess
import sys
from threading import Thread
from time import monotonic

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError
from referencing import Registry


ROOT = Path(__file__).resolve().parent.parent
MAX_MESSAGE = 512 * 1024
IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,48}\Z")


class MCPError(ValueError):
    pass


class Client:
    def __init__(self, config):
        self.config = config
        self.timeout = config.get("timeout", 5)
        self.id = 0
        self.proc = None
        self.inbox = Queue(maxsize=32)

    def __enter__(self):
        command = self.config["command"]
        if command[0] == "{python}":
            command = [sys.executable, *command[1:]]
        env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "TMP", "TEMP")
               if key in os.environ}
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        try:
            self.proc = subprocess.Popen(command, env=env, cwd=ROOT, shell=False, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            Thread(target=self.read, daemon=True).start()
            reply = self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                                "clientInfo": {"name": "hse-agent", "version": "2.0"}})
            if reply.get("protocolVersion") not in {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}:
                raise MCPError("Неподдерживаемая версия протокола MCP")
            self.send({"method": "notifications/initialized"})
            return self
        except (OSError, ValueError) as exc:
            self.__exit__()
            if isinstance(exc, MCPError):
                raise
            raise MCPError(f"Не удалось запустить MCP: {exc}") from exc

    def __exit__(self, *_):
        if self.proc:
            if self.proc.poll() is None:
                self.proc.kill()
            self.proc.wait()
            self.proc.stdin.close()
            self.proc.stdout.close()

    def read(self):
        try:
            while True:
                line = self.proc.stdout.readline(MAX_MESSAGE + 1)
                if not line or len(line) > MAX_MESSAGE:
                    self.inbox.put_nowait(None)
                    return
                self.inbox.put_nowait(json.loads(line))
        except (OSError, ValueError, Full):
            try:
                self.inbox.put_nowait(None)
            except Full:
                return

    def send(self, message):
        try:
            self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False).encode() + b"\n")
            self.proc.stdin.flush()
        except OSError as exc:
            raise MCPError("Соединение MCP закрыто") from exc

    def request(self, method, params=None):
        self.id += 1
        self.send({"id": self.id, "method": method, "params": params or {}})
        deadline = monotonic() + self.timeout
        while monotonic() < deadline:
            try:
                reply = self.inbox.get(timeout=max(0, deadline - monotonic()))
            except Empty:
                break
            if not isinstance(reply, dict) or reply.get("jsonrpc") != "2.0":
                raise MCPError("MCP закрыл соединение или прислал повреждённый ответ")
            if reply.get("id") != self.id:
                continue
            if "error" in reply:
                error = reply["error"]
                raise MCPError(str(error.get("message", "Ошибка MCP")) if isinstance(error, dict) else "Ошибка MCP")
            if not isinstance(reply.get("result"), dict):
                raise MCPError("В ответе MCP отсутствует объект result")
            return reply["result"]
        raise MCPError(f"Таймаут MCP: {method}")

    def tools(self):
        cursor = None
        for _ in range(10):
            result = self.request("tools/list", {"cursor": cursor} if cursor else {})
            yield from result.get("tools", [])
            cursor = result.get("nextCursor")
            if not cursor:
                return
        raise MCPError("Превышен лимит страниц tools/list")


def validate_config(servers):
    if not isinstance(servers, dict):
        raise ValueError("mcp_servers должен быть объектом")
    for name, config in servers.items():
        if not IDENTIFIER.fullmatch(name) or not isinstance(config, dict):
            raise ValueError("Некорректное имя или описание MCP-сервера")
        command = config.get("command")
        allowed = config.get("allow")
        timeout = config.get("timeout", 5)
        if not isinstance(command, list) or not command or not all(isinstance(x, str) and x for x in command):
            raise ValueError(f"{name}: command должен быть непустым массивом аргументов")
        if not isinstance(allowed, list) or not all(isinstance(x, str) and x for x in allowed):
            raise ValueError(f"{name}: нужен список разрешённых инструментов allow")
        if type(timeout) not in {int, float} or not 0.05 <= timeout <= 60:
            raise ValueError(f"{name}: timeout должен быть между 0.05 и 60 секундами")


def discover(servers):
    validate_config(servers)
    found, errors = {}, []
    for server, config in servers.items():
        if not config.get("enabled", True):
            continue
        available = {}
        try:
            with Client(config) as client:
                for item in client.tools():
                    remote = item["name"]
                    if remote not in config["allow"]:
                        continue
                    name = f"mcp_{server}_{remote}"
                    if len(name) > 64 or not IDENTIFIER.fullmatch(remote):
                        raise MCPError(f"Некорректное имя инструмента: {remote}")
                    schema = item["inputSchema"]
                    Draft202012Validator.check_schema(schema)
                    available[name] = {"server": server, "tool": remote, "schema": schema,
                                       "description": item.get("description", remote)}
            if available.keys() & found.keys():
                raise MCPError("Совпали имена инструментов разных серверов")
            found.update(available)
        except (OSError, ValueError, LookupError, TypeError, SchemaError) as exc:
            errors.append({"server": server, "error": str(exc)})
    return found, errors


def call(servers, entry, arguments):
    config = servers[entry["server"]]
    try:
        with Client(config) as client:
            result = client.request("tools/call", {"name": entry["tool"], "arguments": arguments})
        return {"ok": not result.get("isError", False), "content": result.get("content", []),
                **({"error": "Инструмент MCP сообщил об ошибке"} if result.get("isError") else {})}
    except MCPError as exc:
        return {"ok": False, "error": str(exc)}


def validate_call(servers, entry, args):
    config = servers.get(entry["server"], {})
    if not config.get("enabled", True) or entry["tool"] not in config.get("allow", []):
        raise MCPError("Инструмент запрещён списком доступа сервера")
    try:
        Draft202012Validator(entry["schema"], registry=Registry()).validate(args)
    except ValidationError as exc:
        schema = entry["schema"]
        if exc.validator == "additionalProperties" and not schema.get("properties"):
            raise MCPError("Этот инструмент не принимает аргументы. Повтори вызов с пустым объектом {}.") from exc
        raise MCPError(f"Аргументы MCP: {exc.message}") from exc
