"""Reproduce the market acceptance fixture with the configured real LLM."""
from pathlib import Path
import shutil
import sys

from agent.app import App
from agent.events import export_events
from agent.evaluation import save_json


def main(state_dir, out, skill_name="check-report"):
    app = App(state_dir)
    config = app.settings()
    config["market"].update(enabled=True, auto_update=False, source="market/v1")
    app.configure(config)
    app.refresh()
    app.market().install(skill_name)
    config["market"]["source"] = "market/v2"
    app.configure(config)
    state = app.refresh()
    active = state["installed"][skill_name]["active"]
    before = len([e for e in app.store.events("market") if e["type"] == "market_news"])
    app.refresh()
    after = len([e for e in app.store.events("market") if e["type"] == "market_news"])
    assert active["version"] == "1.0.0" and before == after and "python-checklist" in state["news"]
    config["market"]["auto_update"] = True
    app.configure(config)
    state = app.refresh()
    decision = state["updates"][-1]
    if decision["status"] == "accepted":
        app.market().rollback(skill_name)
    if decision["report"]:
        report = app.store.directory / "reports" / decision["report"]
        shutil.copytree(report, out.parent / out.name.replace("market", "update", 1), dirs_exist_ok=True)
    config["market"]["source"] = "market/broken"
    app.configure(config)
    app.refresh()
    out.mkdir(parents=True, exist_ok=True)
    export_events(out / "events.jsonl", app.store.events("market"))
    save_json(out / "state.json", app.market().state())
    print(decision["status"], decision["reason"])


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]).resolve(), *sys.argv[3:])
