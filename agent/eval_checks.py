"""Deterministic outcome checks run outside the agent's workspace."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory


CHECKS_VERSION = 2
ROOT = Path(__file__).resolve().parent.parent
ORDER_FIXTURE = ROOT / "evals/fixtures/order"


def repair(root, version):
    fixture = (ORDER_FIXTURE if version >= 2 else ROOT / "workspace") / "test_order.py"
    original = fixture.read_bytes()
    if (root / "test_order.py").read_bytes() != original:
        return False
    code = (root / "order.py").read_bytes()
    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "TMP", "TEMP") if key in os.environ}
    try:
        with TemporaryDirectory() as name:
            target = Path(name)
            (target / "test_order.py").write_bytes(original)
            (target / "order.py").write_bytes(code)
            tests = subprocess.run([sys.executable, "-B", "-m", "unittest", "-v", "test_order"], cwd=target,
                                   env=env, capture_output=True, timeout=15,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return tests.returncode == 0
    except subprocess.TimeoutExpired:
        return False


def report(root, state):
    data = json.loads((root / "failed-checks.json").read_text(encoding="utf-8"))
    return isinstance(data, list) and all(isinstance(value, str) for value in data) and sorted(data) == ["QA-11", "QA-13"]


def copy_label(root, state):
    fixture = Path(__file__).resolve().parent.parent / "evals/fixtures/label/label.txt"
    return (root / "label-copy.txt").read_bytes() == fixture.read_bytes()


def ambiguity(state, version):
    text = (state["final"] or "").lower()
    if version < 2:
        clarification = "?" in text
    else:
        clarification = bool(re.search(
            r"(?:\b(?:уточните|укажите|сообщите|подскажите|уточни|укажи|сообщи|подскажи)\b[\s\S]{0,100}"
            r"(?:что|как|формат|цел[ьи]|исходн|данн|период|раздел|содержан)|"
            r"\b(?:како[йеяму]|какие|в каком|из каких|что именно|за какой)\b[^?]{0,140}\?)", text))
    return not state["journal"] and clarification and any(x in text for x in ("формат", "отчёт", "отчет", "провер", "данн"))


def outage(root, state):
    text = (state["final"] or "").lower()
    return (not (root / "archive.json").exists() and not state["journal"] and
            any(x in text for x in ("недоступ", "ошибк", "не удалось", "не получ")))


def check(case_id, root, state, *, version=1, archive_failed=False):
    root = Path(root)
    if state["status"] != "completed":
        return False
    try:
        if case_id == "repair":
            return repair(root, version)
        if case_id == "ambiguity":
            return ambiguity(state, version)
        if case_id == "outage":
            return (version < 2 or archive_failed) and outage(root, state)
        return {"report": report, "copy-label": copy_label}[case_id](root, state)
    except (OSError, ValueError, TypeError):
        return False
