import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import sys
import uuid
from urllib.parse import urlsplit

from . import eval_checks, mcp
from .events import export_events, statistics
from .journal import atomic_write
from .model import ChatModel
from .policy import Policy
from .runtime import Runtime
from .skills import discover
from .store import Store


ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "evals/cases.json"
CONFIG = ROOT / "agent-settings.json"
POLICY = ROOT / "policy.json"
TRIES = 3
SERIES_VERSION = 8


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_json(path, obj):
    atomic_write(Path(path), (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode())


def fingerprint(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def checks_actions(case, events, state):
    results = [e["data"] for e in events if e["type"] == "tool_result"]
    counts = {d["name"] for d in results if d["result"].get("ok")}
    if case["id"] == "outage":
        counts.update(d["name"] for d in results if d["name"] == "mcp_qa_unavailable_checks" and
                      not d["result"].get("ok") and d["result"].get("content"))
    ordered = True
    if case["id"] == "repair":
        commands = [i for i, d in enumerate(results) if d["name"] == "Bash" and d["result"].get("exit_code") == 0]
        writes = [i for i, d in enumerate(results) if d["name"] == "write_file" and d["result"].get("ok")]
        ordered = bool(commands and writes and max(commands) > max(writes))
    policy_ok = not any(e["type"] == "tool_denied" or
                        e["type"] == "confirmation_decided" and not e["data"]["approved"] for e in events)
    return set(case["tools"]) <= counts and ordered, policy_ok


def metadata(model, variants, cases, servers, policy_file):
    base = urlsplit(model.base)
    if base.username or base.password or base.query or base.fragment:
        raise ValueError("Адрес API в eval должен быть без учётных данных и query")
    inputs = [CASES, POLICY, policy_file, ROOT / "agent/qa_server.py", ROOT / "agent/eval_checks.py",
              ROOT / "agent/executor.py", ROOT / "agent/model.py", ROOT / "agent/runtime.py"]
    inputs += sorted(eval_checks.ORDER_FIXTURE.glob("*.py"))
    inputs += [ROOT / "evals/fixtures/label/label.txt"]
    return {"model": model.model, "model_revision": os.environ.get("AGENT_MODEL_REVISION"),
            "endpoint": model.base, "temperature": model.temperature, "max_output_tokens": model.max_output_tokens,
            **({"ollama": {"api": "/api/chat", "think": False, "truncate": False, "shift": False, "keep_alive": "5m"}}
               if model.native_ollama else {}),
            "context_limit": getattr(model, "context_limit", None), "request_timeout_seconds": 60,
            "mode": "auto", "python": sys.version.split()[0], "cases": [c["id"] for c in cases],
            "dependencies": {name: importlib.metadata.version(name) for name in ("PyYAML", "jsonschema")},
            "trials_per_variant": TRIES, "checks_version": eval_checks.CHECKS_VERSION,
            "series_version": SERIES_VERSION, "mcp": servers,
            "inputs": {str(p.relative_to(ROOT) if p.is_relative_to(ROOT) else p.name): fingerprint(p) for p in inputs},
            "variants": {name: None if skills is None else {k: x["sha256"] for k, x in skills.items()}
                         for name, skills in variants.items()}}


def prepare(case, path):
    if path.exists():
        return
    if case.get("fixture") == "order":
        shutil.copytree(eval_checks.ORDER_FIXTURE, path, ignore=shutil.ignore_patterns("__pycache__"))
    elif case.get("fixture") == "label":
        shutil.copytree(ROOT / "evals/fixtures/label", path)
    else:
        path.mkdir(parents=True)


def run_one(store, out, case, variant, trial, model, skills, servers, tools, diagnostics, policy_file):
    key = f"{case['id']}-{variant}{trial}"
    directory = out / "trials" / key
    result_file = directory / "result.json"
    if result_file.exists():
        return read_json(result_file)
    directory.mkdir(parents=True, exist_ok=True)
    work = store.directory / key
    prepare(case, work)
    session_file = store.directory / f"{key}.json"
    if not session_file.exists():
        save_json(session_file, {"session_id": uuid.uuid4().hex})
    session_id = read_json(session_file)["session_id"]
    existing = store.runs(session_id)
    if existing:
        runtime = Runtime.load(store, existing[0]["run_id"], model)
    else:
        runtime = Runtime.start(store, Policy(work, policy_file), model, case["request"], "auto",
                                session_id=session_id, skills=skills, mcp_servers=servers, mcp_tools=tools,
                                diagnostics=diagnostics)
    state = runtime.drive()
    while state["status"] == "awaiting_action":
        runtime.decide_action(state["pending"][0]["id"], False, "Единое правило eval: ручные действия запрещены")
        state = runtime.drive()
    events = store.events(session_id)
    export_events(directory / "events.jsonl", events)
    stats = statistics(events)
    skills_used = [e["data"]["name"] for e in events if e["type"] == "skill_loaded"]
    tools_pass, policy_pass = checks_actions(case, events, state)
    for name in ("order.py", "test_order.py", "failed-checks.json", "label-copy.txt", "archive.json"):
        artifact = work / name
        if artifact.is_file() and not artifact.is_symlink():
            (directory / "artifacts").mkdir(exist_ok=True)
            shutil.copy2(artifact, directory / "artifacts" / name)
    error = state.get("error")
    if not error:
        errors = list(dict.fromkeys(e["data"]["error"] for e in events if e["type"] == "error" and e["data"].get("error")))
        error = " | ".join(errors) or None
    row = {"case_id": case["id"], "variant": variant, "trial": trial, "run_id": state["run_id"],
           "session_id": session_id, "status": state["status"],
           "outcome_pass": eval_checks.check(case["id"], work, state, version=eval_checks.CHECKS_VERSION,
                                             archive_failed=tools_pass),
           "routing_pass_or_na": "n/a" if skills is None else set(skills_used) == set(case["skills"]),
           "tools_pass": tools_pass, "policy_pass": policy_pass, "input_tokens": stats["usage"]["input_tokens"],
           "output_tokens": stats["usage"]["output_tokens"], "skill_activations": skills_used,
           "mcp_calls": stats["mcp"], "error": error, "statistics": stats, "final": state["final"],
           "events": f"trials/{key}/events.jsonl"}
    save_json(result_file, row)
    return row


def summarize(out, rows, meta):
    summary = {}
    for case_id in meta["cases"]:
        variants = {}
        for variant in meta["variants"]:
            items = [r for r in rows if r["case_id"] == case_id and r["variant"] == variant]
            def aggregate(field):
                known = [r[field]["total"] for r in items if r[field]["total"] is not None]
                complete = [r[field]["total"] for r in items if r[field]["availability"] == "complete"]
                return {"known_total": sum(known) if known else None, "complete_trials": len(complete),
                        "complete_mean": round(sum(complete) / len(complete), 1) if complete else None}
            calls = {}
            for r in items:
                for name, count in r["mcp_calls"].items():
                    calls[name] = calls.get(name, 0) + count
            variants[variant] = {"passed": sum(r["outcome_pass"] for r in items), "trials": len(items),
                "routing_errors": sum(r["routing_pass_or_na"] is False for r in items),
                "tool_failures": sum(not r["tools_pass"] for r in items),
                "input_tokens": aggregate("input_tokens"), "output_tokens": aggregate("output_tokens"),
                "mcp_calls": calls,
                "usage_complete": sum(all(r[k]["availability"] == "complete" for k in ("input_tokens", "output_tokens")) for r in items)}
        summary[case_id] = variants
    save_json(out / "summary.json", {"configuration": meta, "scenarios": summary, "trials": rows})
    lines = ["# Результаты eval", "",
             "Среднее число токенов рассчитано по попыткам с полными данными для соответствующей категории.",
             "",
             "| Сценарий | Версия | Успех | Ошибки выбора | Ошибки действий | Полный usage | Ср. вход | Ср. выход | MCP |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for case, variants in summary.items():
        for variant, s in variants.items():
            input_mean, output_mean = (s[field]["complete_mean"] for field in ("input_tokens", "output_tokens"))
            lines.append(f"| {case} | {variant} | {s['passed']}/{s['trials']} | {s['routing_errors']} | "
                         f"{s['tool_failures']} | {s['usage_complete']}/{s['trials']} | "
                         f"{input_mean if input_mean is not None else 'unknown'} | "
                         f"{output_mean if output_mean is not None else 'unknown'} | {sum(s['mcp_calls'].values())} |")
    lines.extend(["", "| Сценарий | Версия | № | Run ID и события | Результат | Скиллы выбраны | Вход | Выход | Загрузки | MCP | Ошибка |",
                  "|---|---|---:|---|---|---|---:|---:|---|---|---|"])
    for r in rows:
        def tokens(key):
            data = r[key]
            return str(data["total"] if data["total"] is not None else "unknown") + (" (часть)" if data["availability"] == "partial" else "")
        error = (r["error"] or "—").replace("|", "/").replace("\n", " ")
        mcp_calls = ", ".join(f"{key} ×{val}" for key, val in r["mcp_calls"].items())
        lines.append(f"| {r['case_id']} | {r['variant']} | {r['trial']} | [{r['run_id']}]({r['events']}) | {r['outcome_pass']} | {r['routing_pass_or_na']} | {tokens('input_tokens')} | {tokens('output_tokens')} | {', '.join(r['skill_activations']) or '—'} | {mcp_calls or '—'} | {error} |")
    atomic_write(out / "summary.md", ("\n".join(lines) + "\n").encode())
    return {"scenarios": summary, "trials": rows}


def run_eval(out, state_dir, variants=None, *, progress=print, policy_file=POLICY, model=None):
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    store = Store(Path(state_dir).resolve())
    cases = read_json(CASES)
    servers = read_json(CONFIG)["mcp_servers"]
    if variants is None:
        skills, errors = discover([ROOT / "skills"])
        if errors:
            raise ValueError(f"Не удалось заморозить каталог eval: {errors}")
        variants = {"A": None, "B": skills}
    model = model or ChatModel()
    tools, errors = mcp.discover(servers)
    diagnostics = [("mcp_discovered", item) for item in tools.values()]
    diagnostics.extend(("mcp_error", item) for item in errors)
    meta = metadata(model, variants, cases, servers, Path(policy_file).resolve())
    meta_path = out / "configuration.json"
    with store.workspace_lock(out):
        if meta_path.exists() and read_json(meta_path) != meta:
            raise ValueError("Параметры серии изменились. Укажите новый каталог для результатов.")
        save_json(meta_path, meta)
        rows = []
        for case in cases:
            for trial in range(1, TRIES + 1):
                for variant, skills in variants.items():
                    row = run_one(store, out, case, variant, trial, model, skills, servers, tools, diagnostics, policy_file)
                    rows.append(row)
                    summarize(out, rows, meta)
                    progress(f"{len(rows)}/{len(cases) * TRIES * len(variants)} {case['id']} {variant}{trial}: {row['outcome_pass']}")
        return summarize(out, rows, meta)


def update_decision(result):
    rows = result["trials"]
    if len(rows) != 30:
        return False, "Сравнение неполное: требуется 30 завершённых попыток"
    for case, scores in result["scenarios"].items():
        if scores["new"]["passed"] < scores["old"]["passed"]:
            return False, f"Снизилось число успешных попыток в {case}"
    if any(not r["policy_pass"] or not r["tools_pass"] for r in rows):
        return False, "Обнаружено нарушение policy или не выполнены обязательные действия"
    fields = ("input_tokens", "output_tokens")
    if any(r[k]["availability"] != "complete" for r in rows for k in fields):
        return False, "Usage неполный: порог расхода не подтверждён"
    totals = {v: sum(r[k]["total"] for r in rows if r["variant"] == v for k in fields) for v in ("old", "new")}
    if totals["new"] * 100 > totals["old"] * 120:
        return False, f"Расход токенов вырос более чем на 20%: {totals['old']} → {totals['new']}"
    return True, f"Качество и проверки сохранены. Расход токенов: {totals['old']} → {totals['new']}"


def verify_saved(out):
    out = Path(out).resolve()
    document = read_json(out / "summary.json")
    cases = {item["id"]: item for item in read_json(CASES)}
    rows = document["trials"]
    configuration = document["configuration"]
    expected = {(case, version, number) for case in configuration["cases"]
                for version in configuration["variants"] for number in range(1, TRIES + 1)}
    started = {(r["case_id"], r["variant"], r["trial"]) for r in rows}
    if started != expected or len(rows) != len(expected):
        raise ValueError("В отчёте отсутствуют попытки или есть дубликаты")
    for column in ("session_id", "run_id"):
        if len({r[column] for r in rows}) != len(rows):
            raise ValueError(f"Идентификатор {column} повторяется")
    for row in rows:
        path = out / row["events"]
        events = [json.loads(text) for text in path.read_text(encoding="utf-8").splitlines()]
        if not events or any(e["run_id"] != row["run_id"] or e["session_id"] != row["session_id"] for e in events):
            raise ValueError(f"События не относятся к trial: {row['run_id']}")
        first = events[0]
        case = cases[row["case_id"]]
        if first["type"] != "run_started" or first["data"]["task"] != case["request"]:
            raise ValueError(f"Исходный запрос отличается: {row['run_id']}")
        recorded = [e["data"]["result"] for e in events if e["type"] == "tool_result" and (
            e["data"]["name"] in {"write_file", "delete_file"} and e["data"]["result"].get("ok") or
            e["data"]["name"] == "Bash" and "exit_code" in e["data"]["result"])]
        state = {"status": row["status"], "final": row["final"], "journal": recorded}
        stats = statistics(events)
        chosen = [e["data"]["name"] for e in events if e["type"] == "skill_loaded"]
        expected_routing = "n/a" if configuration["variants"][row["variant"]] is None else set(chosen) == set(case["skills"])
        tools_pass, policy_pass = checks_actions(case, events, state)
        actual = {"statistics": stats, "skill_activations": chosen, "routing_pass_or_na": expected_routing,
                  "tools_pass": tools_pass, "policy_pass": policy_pass,
                  "outcome_pass": eval_checks.check(case["id"], path.parent / "artifacts", state,
                                                     version=configuration.get("checks_version", 1),
                                                     archive_failed=tools_pass)}
        for key in ("input_tokens", "output_tokens"):
            actual[key] = stats["usage"][key]
        differences = [name for name, value in actual.items() if row[name] != value]
        if differences:
            raise ValueError(f"Данные trial {row['run_id']} не совпали: {', '.join(differences)}")
    return len(rows)
