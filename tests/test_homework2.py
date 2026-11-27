import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from agent import mcp
from agent.app import App, ROOT
from agent.events import doctor, event, statistics
from agent.evaluation import update_decision
from agent.market import Market
from tests.model_fixture import response, tool_call
from agent.policy import Policy
from agent.runtime import Runtime
from agent.skills import discover
from agent.store import Store
from tests.test_runtime import ScriptModel


class HomeworkTwoTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.workspace = self.base / "work"
        self.workspace.mkdir()
        (self.workspace / "notes.txt").write_text("Факт", encoding="utf-8")
        self.store = Store(self.base / "store")
        self.policy = Policy(self.workspace, ROOT / "policy.json")

    def test_followup_keeps_previous_tool_results_and_full_transcript(self):
        app = App(self.store.directory, self.workspace)
        model = ScriptModel(response(tool_call("r", "read_file", path="notes.txt")), response(content="Первый ответ"))
        first = app.create("Прочитай запись", model=model)
        first.drive()
        model = ScriptModel(response(content="Уточнение"))
        second = app.create("Что ты там прочитал?", first.state["session_id"], model=model)
        second.drive()
        messages, _ = model.requests[0]
        self.assertEqual([m["content"] for m in messages if m["role"] == "user"],
                         ["Прочитай запись", "Что ты там прочитал?"])
        self.assertTrue(any(m["role"] == "tool" and "Факт" in m["content"] for m in messages))
        stats = app.inspect(first.state["session_id"])["statistics"]
        self.assertEqual(len(stats["runs"]), 2)
        self.assertEqual(stats["usage"]["input_tokens"]["availability"], "unknown")

    def test_skill_discovery_bad_yaml_and_progressive_loading(self):
        folder = self.base / "broken-skill"
        folder.mkdir()
        (folder / "SKILL.md").write_text("---\nname: [\n---\nfail", encoding="utf-8")
        skills, errors = discover([ROOT / "skills", self.base])
        self.assertTrue(any(e["name"] == "broken-skill" for e in errors))
        activation = tool_call("skill", "load_skill")
        activation["function"]["arguments"] = '{"name":"check-report"}'
        model = ScriptModel(response(activation), response(content="Готово"))
        runtime = Runtime.start(self.store, self.policy, model, "Собери отчёт QA", "auto",
                                session_id="skill-session", skills=skills)
        runtime.drive()
        self.assertIn("check-report", model.requests[0][0][0]["content"])
        self.assertNotIn(skills["check-report"]["text"], json.dumps(model.requests[0], ensure_ascii=False))
        self.assertTrue(any(m["role"] == "tool" and "Сверь статусы" in m["content"] for m in model.requests[1][0]))
        self.assertEqual(statistics(self.store.events("skill-session"))["skills"], {"check-report": 1})

    def test_real_mcp_discovery_policy_and_timeout(self):
        qa = {"qa": {"command": ["{python}", "-m", "agent.qa_server"], "allow": ["list_checks"], "timeout": 1}}
        tools, errors = mcp.discover(qa)
        self.assertEqual(errors, [])
        self.assertEqual(list(tools), ["mcp_qa_list_checks"])
        model = ScriptModel(response(tool_call("denied", "mcp_qa_unavailable_checks"),
                                     tool_call("read", "mcp_qa_list_checks")), response(content="Ответ"))
        run = Runtime.start(self.store, self.policy, model, "QA", "auto", session_id="mcp-session",
                            mcp_servers=qa, mcp_tools=tools)
        run.drive()
        events = self.store.events("mcp-session")
        self.assertTrue(any(e["type"] == "tool_denied" for e in events))
        self.assertEqual(statistics(events)["mcp"], {"qa/list_checks": 1})
        self.assertIn("QA-11", run.state["calls"]["read"]["result"]["content"][0]["text"])
        qa["qa"]["command"].append("--slow")
        qa["qa"]["timeout"] = 0.15
        result = mcp.call(qa, tools["mcp_qa_list_checks"], {})
        self.assertFalse(result["ok"])
        self.assertIn("Таймаут", result["error"])

    def test_doctor_problem_and_similar_normal_case(self):
        def read(path, value):
            return event("s", "r", "tool_result", name="read_file", arguments={"path": path}, result={"ok": True, "content": value})
        invalid = lambda: event("s", "r", "tool_result", name="Bash", arguments={}, result={"ok": False, "error": "Policy"})
        reads = [read("a", "same"), read("a", "same"), invalid(), invalid()]
        self.assertEqual({x["kind"] for x in doctor(reads)["findings"]}, {"repeated_error", "unchanged_read"})
        write = event("s", "r", "tool_result", name="write_file", arguments={}, result={"ok": True})
        self.assertFalse(doctor([read("a", "same"), write, read("a", "same"), invalid()])["findings"])
        request1, request2 = [event("s", "r", "model_request") for _ in range(2)]
        report = event("s", "r", "usage", request=request1["id"], input_tokens=42, output_tokens=8, cached_input_tokens=11)
        counts = statistics([request1, request2, report])["usage"]
        self.assertEqual(counts["input_tokens"], {"total": 42, "reported": 1, "availability": "partial"})

    def test_market_skips_disabled_detects_news_and_rejects_bad_package(self):
        cfg = {"enabled": True, "source": "market/v1", "auto_update": False}
        market = Market(self.store.directory, cfg)
        market.refresh()
        old = market.install("check-report")
        cfg["source"] = "market/v2"
        never = lambda *args: self.fail("Выключенное автообновление запустило eval")
        state = market.refresh(never)
        self.assertIn("python-checklist", state["news"])
        self.assertEqual(state["installed"]["check-report"]["active"], old)
        market.refresh(never)
        self.assertEqual(sum(e["type"] == "market_news" for e in self.store.events("market")), 2)
        cfg.update(source="market/broken", auto_update=True)
        state = market.refresh(never)
        self.assertEqual(state["updates"][-1]["status"], "error")
        self.assertEqual(state["installed"]["check-report"]["active"], old)

    def test_market_accept_reject_and_rollback(self):
        cfg = {"enabled": True, "source": "market/v1", "auto_update": True}
        market = Market(self.store.directory, cfg)
        market.refresh()
        original = market.install("check-report")
        cfg["source"] = "market/v2"
        state = market.refresh(lambda *args: (True, "Порог выполнен", "report-a"))
        self.assertEqual(state["updates"][-1]["status"], "accepted")
        self.assertEqual(state["installed"]["check-report"]["active"]["version"], "2.0.0")
        self.assertEqual(market.rollback("check-report"), original)
        state = market.refresh(lambda *args: self.fail("Повторное применение после отката"))
        self.assertEqual(state["updates"][-1]["status"], "rolled_back")
        new_market = Market(self.base / "reject", {"enabled": True, "source": "market/v1", "auto_update": True})
        new_market.refresh()
        new_market.install("check-report")
        new_market.config["source"] = "market/v2"
        result = new_market.refresh(lambda *args: (False, "Регрессия", "report-b"))
        self.assertEqual(result["updates"][-1]["status"], "rejected")
        self.assertEqual(result["installed"]["check-report"]["active"]["version"], "1.0.0")

    def test_eval_decision_requires_full_usage(self):
        good = {"total": 10, "availability": "complete"}
        rows = [{"variant": version, "policy_pass": True, "tools_pass": True, "input_tokens": good, "output_tokens": good}
                for version in ("old", "new") for _ in range(15)]
        summary = {"trials": rows, "scenarios": {"case": {"old": {"passed": 3}, "new": {"passed": 3}}}}
        self.assertTrue(update_decision(summary)[0])
        rows[0]["input_tokens"] = {"total": 10, "availability": "partial"}
        self.assertFalse(update_decision(summary)[0])
