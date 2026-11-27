import hashlib
import json
from pathlib import Path
import re
import uuid

from .events import event
from .journal import atomic_write
from .policy import reject_links, within
from .skills import NAME, discover, parse_skill
from .store import Store


ROOT = Path(__file__).resolve().parent.parent
SEARCH = ("market_search", "Найти в маркете доступные для установки скиллы по имени или описанию.", "query")
INSTALL = ("market_install", "Установить найденный скилл по точному имени. Доступен со следующего запуска.", "name")
TOOL_DEFINITIONS = [
    {"type": "function", "function": {"name": name, "description": description, "parameters":
        {"type": "object", "properties": {arg: {"type": "string", "maxLength": 200}},
         "required": [arg], "additionalProperties": False}}} for name, description, arg in (SEARCH, INSTALL)
]


class Market:
    def __init__(self, state_dir, config, emit=None):
        self.store = Store(state_dir)
        self.root = self.store.directory / "market"
        self.state_file = self.root / "state.json"
        self.config = config
        self.run_id = uuid.uuid4().hex
        self.sink = emit

    def emit(self, kind, **data):
        if self.sink:
            self.sink(kind, **data)
        self.store.log(event("market", self.run_id, kind, **data))

    def state(self):
        if not self.state_file.exists():
            return {"seen": [], "installed": {}, "catalog": {}, "updates": [], "news": []}
        return json.loads(self.state_file.read_text(encoding="utf-8"))

    def save(self, state):
        atomic_write(self.state_file, (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode())

    def source_path(self):
        market = ROOT / "market"
        relative = Path(self.config["source"])
        if relative.is_absolute() or len(relative.parts) < 2 or relative.parts[0] != "market" or ".." in relative.parts:
            raise ValueError("Ожидается путь к локальному источнику market/<каталог>")
        path = ROOT / relative
        resolved = path.resolve()
        if not within(resolved, market) or resolved == market:
            raise ValueError("Каталог маркета должен находиться в папке market репозитория")
        current = path
        while current != market:
            reject_links(current)
            current = current.parent
        return path

    def registry(self):
        path = self.source_path()
        index = path / "catalog.json"
        reject_links(index)
        if index.stat().st_size > 131072:
            raise ValueError("Каталог превышает 128 КиБ")
        raw = json.loads(index.read_text(encoding="utf-8"))
        entries = {}
        for item in raw["skills"]:
            name = item["name"]
            if not NAME.fullmatch(name) or len(name) > 64 or name in entries:
                raise ValueError(f"Некорректное имя в каталоге: {name}")
            if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", item["version"]) or not re.fullmatch(r"[a-f0-9]{64}", item["sha256"]):
                raise ValueError(f"Нет корректной версии или хеша у {name}")
            if not isinstance(item["description"], str) or not 1 <= len(item["description"]) <= 1024:
                raise ValueError(f"Нет корректного описания у {name}")
            if item["path"] != f"packages/{name}/SKILL.md":
                raise ValueError(f"Недопустимый адрес пакета {name}")
            entries[name] = {**item, "source": raw["name"], "revision": raw["revision"],
                             "registry": self.config["source"]}
        return entries

    def package(self, item):
        name = item["name"]
        path = ROOT / item["registry"] / item["path"]
        for entry in (path, path.parent, path.parent.parent):
            reject_links(entry)
        if path.stat().st_size > 32768:
            raise ValueError("SKILL.md превышает 32 КиБ")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != item["sha256"]:
            raise ValueError(f"Пакет {name} не совпадает с SHA-256 из каталога")
        skill = parse_skill(name, data.decode("utf-8"))
        target = self.version_path(item) / name / "SKILL.md"
        if not target.exists() or target.read_bytes() != data:
            atomic_write(target, data)
        return skill

    def version_path(self, item):
        return self.root / "versions" / item["sha256"]

    def active(self, state=None):
        state = self.state() if state is None else state
        skills, errors = {}, []
        for name, record in state["installed"].items():
            item = record["active"]
            found, failed = discover([self.version_path(item)])
            skill = found.get(name)
            if skill and skill["sha256"] == item["sha256"]:
                skills[name] = skill
            else:
                errors.extend(failed or [{"name": name, "error": "Установленная копия недоступна или изменена"}])
        return skills, errors

    def search(self, query):
        state = self.state()
        words = re.findall(r"\w+", query.casefold())
        items = [item for name, item in state["catalog"].items() if name not in state["installed"]]
        if words:
            def score(item):
                haystack = (item["name"] + " " + item["description"]).casefold()
                return sum(word in haystack for word in words)
            items = [item for item in sorted(items, key=score, reverse=True) if score(item)]
        return items[:20]

    def install(self, name):
        with self.store.workspace_lock(self.root):
            state = self.state()
            if name in state["installed"]:
                return state["installed"][name]["active"]
            if name not in state["catalog"]:
                raise ValueError("Скилл отсутствует в проверенном каталоге")
            item = state["catalog"][name]
            try:
                self.package(item)
            except (OSError, ValueError) as exc:
                self.emit("market_install_error", name=name, new=item, error=str(exc))
                raise
            state["installed"][name] = {"active": item, "previous": None}
            self.save(state)
            self.emit("market_installed", name=name, old=None, new=item)
            return item

    def refresh(self, compare=None):
        with self.store.workspace_lock(self.root):
            state = self.state()
            if not self.config.get("enabled"):
                return state
            self.emit("market_check", source=self.config.get("source"), auto_update=self.config.get("auto_update", False))
            try:
                entries = self.registry()
            except (OSError, ValueError, KeyError, TypeError) as exc:
                self.emit("market_error", error=str(exc))
                return state
            news = sorted(set(entries) - set(state["seen"]) - {name for name in state["installed"]})
            state["seen"] = sorted(set(state["seen"]) | set(entries))
            state["catalog"] = entries
            if news:
                state["news"] = news
                self.emit("market_news", names=news)
            self.save(state)
            for name, record in state["installed"].items():
                old = record["active"]
                new = entries.get(name)
                if not new or old["source"] != new["source"] or old["sha256"] == new["sha256"]:
                    continue
                if tuple(map(int, new["version"].split("."))) <= tuple(map(int, old["version"].split("."))):
                    continue
                previous = next((r for r in state["updates"] if r["old"]["sha256"] == old["sha256"] and
                                 r["new"]["sha256"] == new["sha256"] and r["status"] in {"accepted", "rejected", "rolled_back"}), None)
                self.emit("market_update_available", name=name, old=old, new=new, already_checked=bool(previous))
                if previous or not self.config.get("auto_update") or compare is None:
                    continue
                candidate = {"name": name, "old": old, "new": new, "status": "candidate", "report": None, "reason": None}
                state["updates"] = [r for r in state["updates"] if r["status"] != "candidate" or r["name"] != name]
                state["updates"].append(candidate)
                self.save(state)
                self.emit("market_candidate", name=name, old=old, new=new)
                try:
                    new_skill = self.package(new)
                    old_skills, errors = self.active(state)
                    if errors:
                        raise ValueError(f"Не удалось загрузить старые версии: {errors}")
                    accepted, reason, report = compare(name, old_skills, new_skill)
                except (OSError, ValueError) as exc:
                    candidate.update(status="error", reason=str(exc))
                    self.emit("market_update_error", name=name, old=old, new=new, error=str(exc))
                else:
                    candidate.update(status="accepted" if accepted else "rejected", reason=reason, report=report)
                    if accepted:
                        record.update(active=new, previous=old)
                    self.emit("market_update_decided", **candidate)
                self.save(state)
            self.emit("market_check_finished", source=self.config["source"], installed=len(state["installed"]),
                      revisions=sorted({entry["revision"] for entry in entries.values()}), new=news)
            return state

    def rollback(self, name):
        with self.store.workspace_lock(self.root):
            state = self.state()
            record = state["installed"].get(name)
            if not record or not record["previous"]:
                raise ValueError("Для скилла нет принятого обновления, доступного для отката")
            old, new = record["active"], record["previous"]
            found, errors = discover([self.version_path(new)])
            if errors or name not in found or found[name]["sha256"] != new["sha256"]:
                raise ValueError("Сохранённая версия для отката повреждена")
            record.update(active=new, previous=None)
            candidates = [r for r in state["updates"] if r["name"] == name and r["new"] == old and r["old"] == new]
            if candidates:
                candidates[-1]["status"] = "rolled_back"
            self.save(state)
            self.emit("market_rollback", name=name, old=old, new=new)
            return new
