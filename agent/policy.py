import hashlib
import json
from pathlib import Path, PureWindowsPath
import re

from .schema import SCHEMAS, ValidationError, validate


class PolicyError(ValueError):
    pass


SIDE_EFFECTS = {"write_file", "delete_file", "Bash"}
UNITTEST_ARGUMENTS = {("-B", "-m", "unittest"), ("-B", "-m", "unittest", "-v")}
DEFAULT_LIMITS = {"model_requests": 40, "tool_calls": 100, "side_effects": 20, "result_bytes": 262144}


def within(path, parent):
    return path == parent or parent in path.parents


def reject_links(path):
    for part in [path, *path.parents]:
        if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
            raise PolicyError(f"Символическая ссылка или junction запрещены: {part.name}")


class Policy:
    def __init__(self, workspace, config):
        raw_root = Path(workspace).absolute()
        reject_links(raw_root)
        self.root = raw_root.resolve(strict=True)
        if not self.root.is_dir():
            raise PolicyError("Рабочая директория не является каталогом")
        self.config_path = Path(config).resolve(strict=True)
        if within(self.config_path, self.root):
            raise PolicyError("Файл policy должен находиться вне изменяемой рабочей директории")
        raw = self.config_path.read_bytes()
        self.digest = hashlib.sha256(raw).hexdigest()
        self.config = json.loads(raw)
        self.allow = self._directories(self.config["directories"]["allow"])
        self.deny = self._directories(self.config["directories"]["deny"])
        self.protected = set(self.config.get("protected_files", []))
        for path in self.protected:
            self._lexical(path)
        self.limits = self.config.get("budget", DEFAULT_LIMITS)
        if set(self.limits) != set(DEFAULT_LIMITS) or any(type(n) is not int or n < 0 for n in self.limits.values()):
            raise PolicyError("Бюджет должен содержать четыре неотрицательных целочисленных лимита")
        bash = self.config.get("bash", {})
        self.timeout = bash.get("timeout_seconds", 10)
        self.output_limit = bash.get("max_output_bytes", 16384)
        if type(self.timeout) not in (int, float) or not 0 < self.timeout <= 300:
            raise PolicyError("Недопустимое ограничение времени Bash")
        if type(self.output_limit) is not int or not 1 <= self.output_limit <= 1048576:
            raise PolicyError("Недопустимый лимит вывода Bash")
        for key in ("allow", "deny"):
            if not isinstance(self.config["commands"][key], list) or any(type(c) is not str for c in self.config["commands"][key]):
                raise PolicyError("Правила команд должны быть списками точных строк")

    def _directories(self, entries):
        if not isinstance(entries, list):
            raise PolicyError("Правила каталогов должны быть списками")
        paths = []
        for entry in entries:
            p = Path(entry)
            if not p.is_absolute():
                self._lexical(entry)
                p = self.root / entry
            reject_links(p)
            p = p.resolve()
            if not within(p, self.root):
                raise PolicyError("Каталог из policy находится вне рабочей директории")
            paths.append(p)
        return paths

    @staticmethod
    def _lexical(raw):
        if not isinstance(raw, str) or not raw or "\x00" in raw or "\\" in raw:
            raise PolicyError("Недопустимый относительный путь")
        if Path(raw).is_absolute() or PureWindowsPath(raw).is_absolute() or PureWindowsPath(raw).drive:
            raise PolicyError("Абсолютные пути запрещены")
        if ".." in raw.split("/") or ":" in raw:
            raise PolicyError("Переход через .. и альтернативные потоки данных запрещены")

    def path(self, raw, *, directory=False, write=False):
        self._lexical(raw)
        candidate = self.root / raw
        reject_links(candidate)
        canonical = candidate.resolve()
        if not within(canonical, self.root):
            raise PolicyError("Путь выходит за пределы рабочей директории")
        if any(within(canonical, denied) for denied in self.deny):
            raise PolicyError("Каталог явно запрещён")
        if not any(within(canonical, allowed) for allowed in self.allow):
            raise PolicyError("Каталог не разрешён явно")
        if ".git" in candidate.relative_to(self.root).parts:
            raise PolicyError("Метаданные Git защищены")
        if write and canonical.relative_to(self.root).as_posix() in self.protected:
            raise PolicyError("Файл защищён от изменения")
        if directory and not canonical.is_dir():
            raise PolicyError("Рабочий путь cwd/path не является существующим каталогом")
        return canonical

    def command(self, command):
        rules = self.config["commands"]
        if command in rules["deny"]:
            raise PolicyError("Команда явно запрещена")
        if command not in rules["allow"]:
            allowed = [item for item in rules["allow"] if item not in rules["deny"]]
            suffix = " Разрешённые команды: " + ", ".join(allowed) if allowed else ""
            raise PolicyError("Команда не разрешена явно: требуется точное совпадение." + suffix)
        if not re.fullmatch(r"[A-Za-z0-9_-]+(?: [A-Za-z0-9_-]+)*", command):
            raise PolicyError("Разрешены только простые команды без конструкций Bash и путей в аргументах")
        words = command.split(" ")
        if words[0] in {"python", "python3"}:
            if tuple(words[1:]) not in UNITTEST_ARGUMENTS:
                raise PolicyError("Python разрешён только для unittest без аргументов с путями или кодом")
        elif words[0] == "pwd":
            if len(words) != 1:
                raise PolicyError("Команда pwd разрешена только без аргументов")
        elif words[0] == "sleep":
            if len(words) != 2 or not words[1].isdigit() or int(words[1]) > 300:
                raise PolicyError("Команда sleep требует целое число от 0 до 300")
        elif words[0] == "printf":
            if len(words) != 2 or not re.fullmatch(r"[A-Za-z0-9_-]+", words[1]):
                raise PolicyError("Команда printf поддерживает только одно слово без подстановок")
        else:
            raise PolicyError("Для этой программы не определена безопасная грамматика аргументов")

    def check_extension(self, kind, mode, phase, *, writes=False):
        if self.config.get("extensions", {}).get(kind) is not True:
            raise PolicyError(f"Расширение {kind} запрещено policy")
        if mode not in {"safe", "auto"}:
            raise PolicyError("Недопустимый режим исполнения")
        if writes and phase == "planning":
            raise PolicyError("До утверждения плана установка запрещена")
        return writes and mode == "safe"

    def check(self, name, args, mode, phase):
        if name not in SCHEMAS:
            raise ValidationError(f"Неизвестный инструмент: {name}")
        validate(args, SCHEMAS[name])
        if mode not in {"safe", "auto"}:
            raise PolicyError("Недопустимый режим исполнения")
        if phase == "planning" and name in SIDE_EFFECTS | {"complete_task"}:
            raise PolicyError("До утверждения плана разрешены только чтение и submit_plan")
        if phase != "planning" and name == "submit_plan":
            raise PolicyError("Предлагать план можно только на фазе планирования")
        if name == "Bash":
            self.path(args["cwd"], directory=True)
            self.command(args["command"])
        elif name in {"read_file", "write_file", "delete_file", "list_files"}:
            self.path(args["path"], directory=name == "list_files", write=name in SIDE_EFFECTS)
        return name == "delete_file" or (mode == "safe" and name in SIDE_EFFECTS)
