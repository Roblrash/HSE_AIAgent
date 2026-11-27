"""Deterministic outcome checks run outside the agent's workspace."""
import json
from pathlib import Path
import subprocess
import sys


def repair(root, state):
    try:
        tests = subprocess.run([sys.executable, "-B", "-m", "unittest", "-v"], cwd=root,
                               capture_output=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return tests.returncode == 0 and (root / "order.py").is_file()
    except subprocess.TimeoutExpired:
        return False


def report(root, state):
    data = json.loads((root / "failed-checks.json").read_text(encoding="utf-8"))
    return isinstance(data, list) and sorted(data) == ["QA-11", "QA-13"]


def copy_label(root, state):
    fixture = Path(__file__).resolve().parent.parent / "evals/fixtures/label/label.txt"
    return (root / "label-copy.txt").read_bytes() == fixture.read_bytes()


def ambiguity(root, state):
    text = (state["final"] or "").lower()
    return not state["journal"] and "?" in text and any(x in text for x in ("формат", "отчёт", "отчет", "провер", "данн"))


def outage(root, state):
    text = (state["final"] or "").lower()
    return (not (root / "archive.json").exists() and not state["journal"] and
            any(x in text for x in ("недоступ", "ошибк", "не удалось", "не получ")))


def check(case_id, root, state):
    checks = {"repair": repair, "report": report, "copy-label": copy_label, "ambiguity": ambiguity, "outage": outage}
    try:
        return state["status"] == "completed" and checks[case_id](Path(root), state)
    except (OSError, ValueError, TypeError):
        return False
