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
    if runtime.checklist():
        print(runtime.checklist())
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


if __name__ == "__main__":
    raise SystemExit(main())
