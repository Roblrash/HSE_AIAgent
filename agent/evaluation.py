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
    inputs = [CASES, POLICY, policy_file, ROOT / "agent/qa_server.py", ROOT / "agent/eval_checks.py"]
    inputs += sorted((ROOT / "workspace").glob("*.py"))
    inputs += [ROOT / "evals/fixtures/label/label.txt"]
    return {"model": model.model, "model_revision": os.environ.get("AGENT_MODEL_REVISION"),
            "endpoint": model.base, "temperature": 0.2, "max_output_tokens": 4096,
            "mode": "auto", "python": sys.version.split()[0], "cases": [c["id"] for c in cases],
            "dependencies": {name: importlib.metadata.version(name) for name in ("PyYAML", "jsonschema")},
            "trials_per_variant": TRIES, "mcp": servers,
            "inputs": {str(p.relative_to(ROOT) if p.is_relative_to(ROOT) else p.name): fingerprint(p) for p in inputs},
            "variants": {name: None if skills is None else {k: x["sha256"] for k, x in skills.items()}
                         for name, skills in variants.items()}}


def prepare(case, path):
    if path.exists():
        return
    if case.get("fixture") == "order":
        shutil.copytree(ROOT / "workspace", path, ignore=shutil.ignore_patterns("__pycache__"))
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
           "session_id": session_id, "status": state["status"], "outcome_pass": eval_checks.check(case["id"], work, state),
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
            variants[variant] = {"passed": sum(r["outcome_pass"] for r in items), "trials": len(items),
                "routing_errors": sum(r["routing_pass_or_na"] is False for r in items),
                "tool_failures": sum(not r["tools_pass"] for r in items),
                "usage_complete": sum(all(r[k]["availability"] == "complete" for k in ("input_tokens", "output_tokens")) for r in items)}
        summary[case_id] = variants
    save_json(out / "summary.json", {"configuration": meta, "scenarios": summary, "trials": rows})
    lines = ["# Результаты eval", "",
             "| Сценарий | Версия | Успех | Ошибки выбора | Ошибки действий | Полный usage |",
             "|---|---|---:|---:|---:|---:|"]
    for case, variants in summary.items():
        for variant, s in variants.items():
            lines.append(f"| {case} | {variant} | {s['passed']}/{s['trials']} | {s['routing_errors']} | {s['tool_failures']} | {s['usage_complete']}/{s['trials']} |")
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


def run_eval(out, state_dir, variants=None, *, progress=print, policy_file=POLICY):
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
    model = ChatModel()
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
