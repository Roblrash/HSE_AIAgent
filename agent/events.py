from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import os
import uuid


def redact(value):
    secret = os.environ.get("OPENAI_API_KEY")
    if isinstance(value, str):
        return value.replace(secret, "[скрыто]") if secret and secret != "ollama" else value
    if isinstance(value, dict):
        return {k: "[скрыто]" if k.lower() in {"api_key", "authorization", "password", "access_token"}
                else redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def event(session_id, run_id, kind, **data):
    return {"id": uuid.uuid4().hex, "time": datetime.now(timezone.utc).isoformat(),
            "session_id": session_id, "run_id": run_id, "type": kind, "data": redact(data)}


def usage(events):
    requests = [e for e in events if e["type"] == "model_request"]
    received = {e["data"]["request"]: e["data"] for e in events if e["type"] == "usage"}
    totals = {"requests": len(requests)}
    for field in ("input_tokens", "output_tokens", "cached_input_tokens"):
        values = [received.get(e["id"], {}).get(field) for e in requests]
        known = [v for v in values if type(v) is int and v >= 0]
        totals[field] = {"total": sum(known) if known else None, "reported": len(known),
                         "availability": "unknown" if not known else "partial" if len(known) < len(values) else "complete"}
    return totals


def statistics(events):
    skills = Counter(e["data"]["name"] for e in events if e["type"] == "skill_loaded")
    tools = Counter(e["data"]["name"] for e in events if e["type"] == "tool_call")
    mcp = Counter(f"{e['data']['server']}/{e['data']['tool']}" for e in events if e["type"] == "mcp_call")
    runs = defaultdict(list)
    for e in events:
        runs[e["run_id"]].append(e)
    return {"usage": usage(events), "doctor_model_requests": 0,
            "skills": dict(skills), "tools": dict(tools), "mcp": dict(mcp),
            "unique_skills": len(skills), "unique_tools": len(tools),
            "runs": {key: usage(items) for key, items in runs.items()}}


def export_events(path, events):
    path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events), encoding="utf-8")


def doctor(events):
    findings = []
    groups = defaultdict(list)
    for e in events:
        groups[e["run_id"]].append(e)
    for run_id, entries in groups.items():
        errors = defaultdict(list)
        reads = defaultdict(list)
        generation = 0
        for e in entries:
            d = e["data"]
            if e["type"] == "tool_result":
                result = d["result"]
                if not result.get("ok"):
                    errors[d["name"], result.get("error")].append(e["id"])
                if d["name"] == "read_file" and result.get("ok") and not result.get("truncated"):
                    reads[generation, d.get("arguments", {}).get("path"), result.get("content")].append(e["id"])
                if d["name"] in {"write_file", "delete_file", "Bash"}:
                    generation += 1
        for (name, error), ids in errors.items():
            if len(ids) >= 2:
                findings.append({"kind": "repeated_error", "run_id": run_id, "event_ids": ids, "count": len(ids),
                                 "interpretation": f"{name} несколько раз вернул одну и ту же ошибку: {error}",
                                 "proposal": "После первого отказа проверить policy или выбрать другой доступный источник."})
        for (_, path, _), ids in reads.items():
            if len(ids) >= 2:
                findings.append({"kind": "unchanged_read", "run_id": run_id, "event_ids": ids, "count": len(ids),
                                 "interpretation": f"Чтение {path} возвращало одинаковый текст без записей между чтениями.",
                                 "proposal": "Попробовать использовать первый результат. Повторная проверка может быть оправданна."})
    return {"statistics": statistics(events), "findings": findings,
            "limitations": ["Без usage от API расход неизвестен или виден частично.",
                            "По журналу нельзя определить число токенов, которые удалось бы сэкономить."] +
                           (["В сессии нет событий для анализа."] if not events else [])}
