import copy
import hashlib
from pathlib import Path
from urllib.parse import urlsplit
import uuid

from . import mcp
from .evaluation import CONFIG, POLICY, ROOT, SERIES_VERSION, read_json, run_eval, save_json, update_decision
from .events import doctor, statistics
from .market import Market
from .model import ChatModel
from .policy import Policy
from .runtime import Runtime
from .skills import catalogue, discover
from .store import Store


ACTIVE = {"running", "model_inflight", "awaiting_action", "awaiting_plan", "uncertain"}


class App:
    def __init__(self, state_dir, workspace=ROOT / "workspace", policy=POLICY):
        self.store = Store(state_dir)
        self.workspace = Path(workspace).resolve()
        self.policy_file = Path(policy).resolve()
        self.setting_file = self.store.directory / "settings.json"

    def settings(self):
        return read_json(self.setting_file if self.setting_file.exists() else CONFIG)

    def configure(self, settings):
        if type(settings.get("skills_enabled")) is not bool or not isinstance(settings.get("disabled_skills"), list):
            raise ValueError("Нужны настройки включения скиллов")
        if not all(isinstance(name, str) for name in settings["disabled_skills"]):
            raise ValueError("Имена отключённых скиллов должны быть строками")
        server_fields = {"enabled", "command", "allow", "timeout"}
        servers = settings.get("mcp_servers", {})
        mcp.validate_config(servers)
        if any(c.keys() - server_fields for c in servers.values()):
            raise ValueError("MCP поддерживает только enabled, command, allow и timeout. Настройки не принимают секреты.")
        market = settings.get("market", {})
        if not isinstance(market, dict) or market.keys() - {"enabled", "auto_update", "source"}:
            raise ValueError("Неверные настройки маркета")
        if not all(type(market.get(key)) is bool for key in ("enabled", "auto_update")) or not isinstance(market.get("source"), str):
            raise ValueError("Нужны два переключателя и путь к каталогу маркета")
        Market(self.store.directory, market).source_path()
        model = settings.get("model", {})
        if not isinstance(model, dict) or model.keys() - {"base_url", "name"} or not all(isinstance(v, str) for v in model.values()):
            raise ValueError("В настройках модели допустимы только имя и адрес API")
        if model.get("base_url"):
            parsed = urlsplit(model["base_url"])
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise ValueError("Адрес API должен быть HTTP(S) без параметров и учётных данных")
        mode = settings.get("mode", "safe")
        if mode not in {"safe", "auto"}:
            raise ValueError("Режим должен быть safe или auto")
        clean = {"skills_enabled": settings["skills_enabled"], "disabled_skills": settings["disabled_skills"],
                 "mcp_servers": servers, "market": market, "model": model, "mode": mode}
        save_json(self.setting_file, clean)
        return clean

    def model(self, settings=None):
        config = (settings or self.settings()).get("model", {})
        return ChatModel(base=config.get("base_url"), model=config.get("name"))

    def market(self, settings=None):
        return Market(self.store.directory, (settings or self.settings())["market"])

    def skills(self, settings=None):
        settings = settings or self.settings()
        skills, errors = discover([ROOT / "skills"])
        installed, failed = self.market(settings).active()
        skills.update(installed)
        return {name: value for name, value in skills.items() if name not in settings["disabled_skills"]}, errors + failed

    def refresh(self):
        settings = self.settings()
        Policy(self.workspace, self.policy_file).check_extension("market", "auto", "execution")
        return self.market(settings).refresh(self.compare)

    def compare(self, name, installed, candidate):
        skills, errors = discover([ROOT / "skills"])
        if errors:
            raise ValueError(f"Ошибка скиллов в наборе eval: {errors}")
        old = skills | installed
        new = old | {name: candidate}
        pair = old[name]["sha256"] + new[name]["sha256"]
        key = "update-" + hashlib.sha256(pair.encode()).hexdigest()[:16]
        out = self.store.directory / "reports" / key
        result = run_eval(out, self.store.directory / "eval-state" / key, {"old": old, "new": new},
                          progress=lambda _: None, model=self.model())
        accepted, reason = update_decision(result)
        decision = {"name": name, "accepted": accepted, "reason": reason,
                    "old_sha256": old[name]["sha256"], "new_sha256": new[name]["sha256"], "report": key}
        save_json(out / "decision.json", decision)
        return accepted, reason, key

    def evaluation(self, progress=lambda _: None):
        model = self.model()
        key = "ab-" + model.model.rsplit(":", 1)[1] if model.native_ollama else "ab"
        key += f"-v{SERIES_VERSION}"
        return run_eval(self.store.directory / "reports" / key, self.store.directory / "eval-state" / key,
                        progress=progress, model=model)

    def create(self, task, session_id=None, *, mode=None, plan=False, model=None):
        if not isinstance(task, str) or not task.strip():
            raise ValueError("Введите запрос")
        session_id = session_id or uuid.uuid4().hex
        if not isinstance(session_id, str) or len(session_id) != 32 or not all(c in "0123456789abcdef" for c in session_id):
            raise ValueError("Некорректный session_id")
        session_lock = self.store.directory / "session-locks" / session_id
        with self.store.workspace_lock(session_lock):
            history = []
            for run in self.store.runs(session_id):
                if run["workspace"] != str(self.workspace):
                    raise ValueError("Сессия принадлежит другой рабочей папке")
                if run["status"] in ACTIVE:
                    raise ValueError("Сначала завершите или остановите активный запуск этой сессии")
                messages = copy.deepcopy(run["messages"][1 + run.get("history_length", 0):])
                if run.get("pending"):
                    # An incomplete tool-call group cannot be sent via Chat Completions.
                    first = next(i for i in range(len(messages) - 1, -1, -1) if messages[i].get("tool_calls"))
                    messages = messages[:first] + [
                        {"role": "assistant", "content": "Предыдущий запуск остановился до завершения действия."}]
                history.extend(messages)
            settings = self.settings()
            policy = Policy(self.workspace, self.policy_file)
            extensions = policy.config.get("extensions", {})
            skills, diagnostics = None, []
            if settings["skills_enabled"] and extensions.get("skills") is True:
                skills, errors = self.skills(settings)
                diagnostics.extend(("skill_error", item) for item in errors)
            servers = settings["mcp_servers"] if extensions.get("mcp") is True else {}
            tools, errors = mcp.discover(servers)
            diagnostics.extend(("mcp_discovered", {"name": name, **item}) for name, item in tools.items())
            diagnostics.extend(("mcp_error", item) for item in errors)
            market = settings["market"] if settings["market"]["enabled"] and extensions.get("market") is True else None
            return Runtime.start(self.store, policy, model or self.model(settings), task, mode or settings.get("mode", "safe"),
                                 plan, session_id=session_id, history=history, skills=skills, mcp_servers=servers,
                                 mcp_tools=tools, market=market, diagnostics=diagnostics)

    def continue_run(self, run_id, *, model=None):
        return Runtime.load(self.store, run_id, model or self.model())

    def inspect(self, session_id):
        events = self.store.events(session_id)
        runs = []
        for state in self.store.runs(session_id):
            run = {k: state.get(k) for k in ("run_id", "task", "status", "final", "error")}
            if run["status"] == "awaiting_action":
                pending = state["pending"][0]
                run["confirmation"] = {"id": pending["id"], "name": pending["name"],
                                       "arguments": state["calls"][pending["id"]]["args"]}
            elif run["status"] == "awaiting_plan":
                run["plan"] = state["plan"]
            runs.append(run)
        return {"runs": runs, "events": events, "statistics": statistics(events)}

    def doctor(self, session_id):
        return doctor(self.store.events(session_id))

    def inventory(self):
        settings = self.settings()
        skills, errors = discover([ROOT / "skills"])
        installed, bad = self.market(settings).active()
        skills.update(installed)
        return {"skills": catalogue(skills), "skill_errors": errors + bad, "settings": settings,
                "market": self.market(settings).state(), "market_events": self.store.events("market")[-80:]}
