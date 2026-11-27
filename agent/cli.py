import argparse
import json
from pathlib import Path
import shutil
import sys

from .journal import render_diff
from .model import ChatModel, DemoModel
from .policy import Policy
from .runtime import InjectedCrash, Runtime
from .store import Store


REQUEST = "Исправь расчёт итоговой стоимости заказа, чтобы тесты проходили. Тесты не меняй. Сам найди нужные файлы, внеси исправление и запусти тесты."

STATE_LABELS = {
    "running": "выполняется", "model_inflight": "ожидание ответа модели",
    "model_error": "ошибка модели", "protocol_error": "ошибка протокола",
    "awaiting_plan": "ожидание утверждения плана", "awaiting_action": "ожидание подтверждения действия",
    "uncertain": "результат действия неопределён", "budget_exhausted": "бюджет исчерпан",
    "conflict": "конфликт файлов", "completed": "завершён", "failed": "завершён с ошибкой",
    "rollback_retry": "ожидание повторного отката", "rolled_back": "изменения отменены",
}
BUDGET_LABELS = {"model_requests": "запросы к модели", "tool_calls": "вызовы инструментов",
                 "side_effects": "действия с побочным эффектом", "result_bytes": "байты результатов"}
COMMAND_HELP = {
    "run": "Запустить агента с настоящей моделью", "demo": "Запустить демонстрацию без модели и сети",
    "resume": "Продолжить сохранённый запуск", "status": "Показать состояние запуска",
    "tasks": "Показать чеклист задач", "diff": "Показать изменения файлов", "rollback": "Откатить изменения запуска",
    "abort": "Остановить запуск", "plan-approve": "Утвердить план", "plan-reject": "Отклонить план",
    "approve": "Подтвердить действие", "deny": "Отклонить действие", "resolve": "Разрешить неопределённый результат после сбоя",
}


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._positionals.title = "Позиционные аргументы"
        self._optionals.title = "Параметры"
        for action in self._actions:
            if isinstance(action, argparse._HelpAction):
                action.help = "Показать справку и завершить работу"

    def format_usage(self):
        return super().format_usage().replace("usage: ", "Использование: ", 1)

    def format_help(self):
        return super().format_help().replace("usage: ", "Использование: ", 1)

    def error(self, message):
        for original, translated in (
            ("the following arguments are required:", "обязательные аргументы:"),
            ("unrecognized arguments:", "неизвестные аргументы:"), ("invalid choice:", "недопустимый выбор:"),
            ("choose from", "выберите из"), ("expected one argument", "ожидается один аргумент"),
            ("not allowed with argument", "нельзя использовать вместе с аргументом"), ("argument ", "аргумент "),
        ):
            message = message.replace(original, translated)
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: ошибка: {message}\n")


def show(runtime):
    state = runtime.state
    visible_status = "uncertain" if any(c["status"] == "started" for c in state["calls"].values()) else state["status"]
    phase = {"planning": "планирование", "execution": "исполнение"}.get(state["phase"], state["phase"])
    mode = {"safe": "с подтверждениями (safe)", "auto": "автоматический (auto)"}.get(state["mode"], state["mode"])
    print(f"Идентификатор запуска (run_id): {state['run_id']}\nСостояние: {STATE_LABELS.get(visible_status, visible_status)}\nФаза: {phase}\nРежим: {mode}")
    print("Бюджет: " + json.dumps({BUDGET_LABELS.get(k, k): v for k, v in state["used"].items()}, ensure_ascii=False))
    checklist = runtime.checklist() if not state.get("turn") or state["plan"] else ""
    if checklist:
        print(checklist)
    if state["error"]:
        print("Причина: " + state["error"])
    if state["status"] == "awaiting_plan":
        print(json.dumps(state["plan"], ensure_ascii=False, indent=2))
        print("Решение: plan-approve RUN_ID или plan-reject RUN_ID --reason ПРИЧИНА")
    if state["status"] == "awaiting_action":
        call = state["calls"][state["pending"][0]["id"]]
        print("Подтверждение: " + json.dumps({"id": call["id"], "name": call["name"], "args": call["args"]}, ensure_ascii=False))
        print(f"Решение: approve {state['run_id']} {call['id']} или deny {state['run_id']} {call['id']} --reason ПРИЧИНА")
    if state["status"] == "uncertain" or any(c["status"] == "started" for c in state["calls"].values()):
        call, changes = runtime.uncertain()
        print(f"Неопределённый вызов: {call['id']} ({call['name']})")
        print(render_diff(changes))
        print("Решение: resolve RUN_ID retry|fail|abort; при изменениях добавьте --attribute yes|no")
    if state["final"] and state["status"] == "completed":
        print(state["final"])


def build_parser():
    parser = Parser(description="Учебный консольный агент с восстановлением и правилами безопасности")
    parser.add_argument("--state-dir", default=".runs", help="Хранилище SQLite вне workspace")
    sub = parser.add_subparsers(dest="command", required=True, title="Команды")
    for command, label in (("chat", "Диалог с агентом"), ("web", "Локальный веб-интерфейс"),
                           ("eval", "A/B eval"), ("verify-eval", "Перепроверить записанные попытки"),
                           ("doctor", "Анализ сессии"), ("stats", "Статистика сессии"),
                           ("market", "Каталог, установка и откат скиллов")):
        p = sub.add_parser(command, help=label)
        if command in {"chat", "web", "market"}:
            p.add_argument("--workspace", default="workspace")
            p.add_argument("--policy", default="policy.json")
        if command in {"doctor", "stats"}:
            p.add_argument("session_id")
        if command == "chat":
            p.add_argument("--session")
            p.add_argument("--mode", choices=["safe", "auto"])
            p.add_argument("--plan", action="store_true")
        if command == "web":
            p.add_argument("--port", type=int, default=8765)
        if command == "eval":
            p.add_argument("--out", default="eval-results/ab")
        if command == "verify-eval":
            p.add_argument("report_dir")
        if command == "market":
            p.add_argument("action", choices=["check", "search", "install", "status", "rollback"])
            p.add_argument("value", nargs="?", default="")
    for command in ("run", "demo"):
        p = sub.add_parser(command, help=COMMAND_HELP[command], description=COMMAND_HELP[command])
        p.add_argument("--workspace", default="workspace" if command == "run" else ".demo/workspace", help="Каталог изменяемого проекта")
        p.add_argument("--policy", default="policy.json", help="Файл правил вне рабочей директории")
        p.add_argument("--mode", choices=["safe", "auto"], default="safe", help="safe: подтверждать действия; auto: исполнять разрешённые действия сразу")
        p.add_argument("--plan", action="store_true", help="Сначала составить и утвердить план")
        p.add_argument("--task", default=REQUEST, help="Задание агенту")
        p.add_argument("--crash-at", choices=["after_debit", "after_execute"], help="Имитировать сбой после списания бюджета или исполнения действия")
    for command in ("resume", "status", "tasks", "diff", "rollback", "abort", "plan-approve", "plan-reject", "approve", "deny", "resolve"):
        p = sub.add_parser(command, help=COMMAND_HELP[command], description=COMMAND_HELP[command])
        p.add_argument("run_id", help="Идентификатор сохранённого запуска")
        if command in {"approve", "deny"}:
            p.add_argument("call_id", help="Идентификатор вызова, ожидающего подтверждения")
        if command in {"deny", "plan-reject"}:
            p.add_argument("--reason", default="пользователь отказал", help="Причина отказа")
        if command == "resolve":
            p.add_argument("choice", choices=["retry", "fail", "abort"], help="retry: повторить; fail: считать неуспешным; abort: завершить запуск")
            p.add_argument("--attribute", choices=["yes", "no"], help="Отнести ли обнаруженные изменения к этому запуску")
        if command == "resume":
            p.add_argument("--crash-at", choices=["after_debit", "after_execute"], help="Имитировать сбой для проверки восстановления")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    runtime = None
    try:
        if args.command in {"chat", "web", "eval", "verify-eval", "doctor", "stats", "market"}:
            return extended(args)
        store = Store(args.state_dir)
        def fault(point, call):
            if getattr(args, "crash_at", None) == point:
                raise InjectedCrash(f"управляемый сбой {point}: {call['id']}")
        if args.command in {"run", "demo"}:
            if args.command == "demo":
                target = Path(args.workspace).resolve()
                if target.exists():
                    raise ValueError("каталог demo уже существует; задайте новый --workspace для новой демонстрации")
                source = Path(__file__).resolve().parent.parent / "workspace"
                shutil.copytree(source, target)
                model = DemoModel()
            else:
                model = ChatModel()
            runtime = Runtime.start(store, Policy(args.workspace, args.policy), model, args.task,
                                    args.mode, args.plan, fault=fault)
            runtime.state["backend"] = "demo" if args.command == "demo" else "chat"
            runtime.save()
            print("Создан запуск: " + runtime.state["run_id"], flush=True)
            runtime.drive()
        else:
            runtime = Runtime.load(store, args.run_id, fault=fault)
            command = args.command
            if command == "resume":
                runtime.model = DemoModel() if runtime.state.get("backend") == "demo" else ChatModel()
                if runtime.state["status"] == "model_error":
                    runtime.resume_model_error()
                runtime.drive()
            elif command in {"approve", "deny"}:
                runtime.decide_action(args.call_id, command == "approve", getattr(args, "reason", "разрешено пользователем"))
            elif command in {"plan-approve", "plan-reject"}:
                runtime.decide_plan(command == "plan-approve", getattr(args, "reason", "план утверждён"))
            elif command == "resolve":
                runtime.resolve(args.choice, attribute=None if args.attribute is None else args.attribute == "yes")
            elif command == "rollback":
                runtime.rollback()
            elif command == "abort":
                runtime.abort()
            elif command == "diff":
                print(runtime.diff())
                return 0
            elif command == "tasks":
                print(runtime.checklist() or "План ещё не утверждён")
                return 0
        show(runtime)
        return 1 if runtime.state["status"] in {"failed", "budget_exhausted", "protocol_error", "conflict", "model_error"} else 0
    except InjectedCrash as exc:
        print(str(exc), file=sys.stderr)
        print("Состояние сохранено; используйте status, resolve и resume.", file=sys.stderr)
        return 75
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


def display_json(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def terminal_event(item):
    kind, data = item["type"], item["data"]
    if kind == "tool_call":
        print(f"[tool] {data['name']} {json.dumps(data['arguments'], ensure_ascii=False)[:180]}", flush=True)
    elif kind == "tool_result":
        print(f"[tool] {data['name']}: {'OK' if data['result'].get('ok') else data['result'].get('error', 'ошибка')}", flush=True)
    elif kind == "skill_loaded":
        print(f"[skill] {data['name']}", flush=True)
    elif kind == "mcp_call":
        print(f"[MCP] {data['server']}/{data['tool']}", flush=True)
    elif kind in {"mcp_error", "skill_error", "error"}:
        print(f"[error] {data.get('name', data.get('server', ''))} {data.get('error', '')}", flush=True)


def chat(app, args):
    if app.settings()["market"]["enabled"]:
        state = app.refresh()
        if state["news"]:
            print("[market] Доступны: " + ", ".join(state["news"]))
    session = args.session
    if session:
        for run in app.inspect(session)["runs"]:
            print(f"Вы · {run['task']}\nАгент · {run['final'] or run['status']}")
    print("Команды /stats, /doctor, /resume, /exit.")
    while True:
        try:
            message = input("\nВы › ").strip()
            if message in {"/exit", "/quit"}:
                return 0
            if not message:
                continue
            if message in {"/stats", "/doctor"}:
                events = app.store.events(session)
                from .events import doctor, statistics
                display_json(doctor(events) if message == "/doctor" else statistics(events))
                continue
            if message == "/resume":
                runs = app.store.runs(session)
                if not runs:
                    print("В сессии пока нет запусков")
                    continue
                runtime = app.continue_run(runs[-1]["run_id"])
                if runtime.state["status"] == "model_error":
                    runtime.resume_model_error()
            else:
                runtime = app.create(message, session, mode=args.mode, plan=args.plan)
                session = runtime.state["session_id"]
                print(f"Сессия {session} · запуск {runtime.state['run_id']}")
                for item in app.store.events(session):
                    if item["run_id"] == runtime.state["run_id"]:
                        terminal_event(item)
                        if item["type"] == "skills_discovered":
                            print(f"[skills] Найдено {len(item['data']['catalog'])}")
            runtime.event_sink = terminal_event
            runtime.drive()
            while runtime.state["status"] in {"awaiting_action", "awaiting_plan"}:
                show(runtime)
                decision = input("Разрешить? [y/n/пусто: отложить] ").strip().lower()
                if not decision:
                    break
                approve = decision in {"y", "yes", "д", "да"}
                reason = "Подтверждено" if approve else input("Причина отказа › ").strip() or "Отказ пользователя"
                if runtime.state["status"] == "awaiting_action":
                    runtime.decide_action(runtime.state["pending"][0]["id"], approve, reason)
                else:
                    runtime.decide_plan(approve, reason)
                runtime.drive()
            if runtime.state["status"] not in {"awaiting_action", "awaiting_plan"}:
                show(runtime)
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        except (ValueError, OSError) as exc:
            print(str(exc), file=sys.stderr)


def extended(args):
    from .app import App
    from .events import statistics
    if args.command == "verify-eval":
        from .evaluation import verify_saved
        print(f"Перепроверено попыток: {verify_saved(args.report_dir)}")
        return 0
    if args.command == "eval":
        import hashlib
        from .evaluation import run_eval
        out = Path(args.out).resolve()
        out_id = hashlib.sha256(str(out).encode("utf-8")).hexdigest()[:20]
        state_dir = Path(args.state_dir) / "eval-state" / out_id
        run_eval(out, state_dir)
        print(f"Сводка {out / 'summary.md'}")
        return 0
    app = App(args.state_dir, getattr(args, "workspace", "workspace"), getattr(args, "policy", "policy.json"))
    if args.command == "chat":
        return chat(app, args)
    if args.command == "web":
        from .web import serve
        return serve(app, args.port)
    if args.command == "doctor":
        display_json(app.doctor(args.session_id))
    elif args.command == "stats":
        display_json(statistics(app.store.events(args.session_id)))
    else:
        market = app.market()
        Policy(app.workspace, app.policy_file).check_extension("market", "auto", "execution")
        if args.action == "check":
            display_json(app.refresh())
        elif args.action == "status":
            display_json(market.state())
        elif args.action == "search":
            display_json(market.search(args.value))
        elif args.action == "install":
            display_json(market.install(args.value))
        else:
            display_json(market.rollback(args.value))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
