import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from agent import eval_checks, mcp
from agent.app import App, ROOT
from agent.executor import Executor, find_bash
from agent.events import doctor, event, statistics
from agent.evaluation import prepare, update_decision
from agent.market import Market
from agent.model import ChatModel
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

    def test_eval_clarification_without_question_mark(self):
        state = {"status": "completed", "journal": [],
                 "final": "Пожалуйста, уточните, что включить в отчёт и в каком формате его сохранить."}
        self.assertFalse(eval_checks.check("ambiguity", self.workspace, state, version=1))
        self.assertTrue(eval_checks.check("ambiguity", self.workspace, state, version=2))
        state["final"] = "Папка пуста. Проверьте, что данные существуют."
        self.assertFalse(eval_checks.check("ambiguity", self.workspace, state, version=2))

    def test_usage_survives_an_empty_ollama_reply(self):
        model = ChatModel(base="http://127.0.0.1:11434/v1", model="hse-qwen:8b")
        payload = {"message": {"role": "assistant", "content": ""}, "prompt_eval_count": 137, "eval_count": 1}
        runtime = Runtime.start(self.store, self.policy, model, "Проверка", "auto", session_id="empty-reply")
        with patch.object(model, "post", return_value=payload):
            state = runtime.drive()
        self.assertEqual(state["status"], "model_error")
        usage = statistics(self.store.events("empty-reply"))["usage"]
        self.assertEqual(usage["input_tokens"]["total"], 137)
        self.assertEqual(usage["output_tokens"]["total"], 1)

    def test_eval_outage_requires_a_server_response(self):
        state = {"status": "completed", "journal": [],
                 "final": "Ошибка возникла из-за недопустимого аргумента path. Попробуем убрать его."}
        self.assertTrue(eval_checks.check("outage", self.workspace, state, version=1))
        self.assertFalse(eval_checks.check("outage", self.workspace, state, version=2))
        state["final"] = "Архив недоступен, файл не создан."
        self.assertTrue(eval_checks.check("outage", self.workspace, state, version=2, archive_failed=True))

    def test_repair_fixture_and_bash_use_the_running_python(self):
        work = self.base / "repair"
        prepare({"fixture": "order"}, work)
        self.assertEqual({p.name for p in work.iterdir()}, {"order.py", "test_order.py"})
        (work / "order.py").write_text(
            "def calculate_total(prices, discount_percent):\n"
            "    if not 0 <= discount_percent <= 100:\n"
            "        raise ValueError()\n"
            "    return sum(prices) * (1 - discount_percent / 100)\n", encoding="utf-8")
        policy = Policy(work, ROOT / "policy.json")
        bash_path = find_bash()
        with patch.dict("os.environ", {"PATH": "", "AGENT_BASH": bash_path}):
            for alias in ("python", "python3"):
                command = {"command": f"{alias} -B -m unittest -v", "cwd": "."}
                policy.check("Bash", command, "auto", "execution")
                result = Executor(policy).execute("Bash", command, 12000)
                self.assertEqual(result["exit_code"], 0, result)

    def test_repeated_bash_denials_stop_before_the_request_budget(self):
        rejected = "python3 -B -m unittest -v test_order.py"
        model = ScriptModel(*(response(tool_call(str(i), "Bash", command=rejected, cwd=".")) for i in range(5)))
        runtime = Runtime.start(self.store, self.policy, model, "Запусти тесты", "auto", session_id="repeated-denial")
        state = runtime.drive()
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["used"]["model_requests"], 3)
        self.assertEqual(state["used"]["side_effects"], 0)
        events = self.store.events("repeated-denial")
        stopped = [item["data"] for item in events if item["type"] == "error" and
                   item["data"].get("kind_detail") == "repeated_policy_denial"]
        self.assertEqual(stopped[0]["count"], 3)
        tools = model.requests[0][1]
        bash = next(tool["function"] for tool in tools if tool["function"]["name"] == "Bash")
        choices = bash["parameters"]["properties"]["command"]["enum"]
        self.assertEqual(choices, ["python -B -m unittest -v", "python3 -B -m unittest -v"])

    def test_model_can_change_strategy_after_a_bash_denial(self):
        rejected = response(tool_call("bad", "Bash", command="python3 -B -m unittest -v test_order.py", cwd="."))
        inspect = response(tool_call("read", "read_file", path="notes.txt"))
        model = ScriptModel(rejected, inspect, response(content="Команду не удалось запустить."))
        runtime = Runtime.start(self.store, self.policy, model, "Запусти тесты", "auto", session_id="change-strategy")
        self.assertEqual(runtime.drive()["status"], "completed")
        self.assertTrue(runtime.state["calls"]["read"]["result"]["ok"])

    def test_followup_keeps_previous_tool_results_and_full_transcript(self):
        app = App(self.store.directory, self.workspace)
        settings = app.settings()
        settings["skills_enabled"] = False
        app.configure(settings)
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
        self.assertEqual([tool["function"]["name"] for tool in model.requests[0][1]], ["load_skill", "skip_skill"])
        self.assertIn("write_file", [tool["function"]["name"] for tool in model.requests[1][1]])
        self.assertNotIn(skills["check-report"]["text"], json.dumps(model.requests[0], ensure_ascii=False))
        self.assertTrue(any(m["role"] == "tool" and "Сверь статусы" in m["content"] for m in model.requests[1][0]))
        self.assertEqual(statistics(self.store.events("skill-session"))["skills"], {"check-report": 1})

    def test_skip_skill_selection_continues_the_request(self):
        skills, _ = discover([ROOT / "skills"])
        model = ScriptModel(response(tool_call("skip", "skip_skill")),
                            response(tool_call("read", "read_file", path="notes.txt")), response(content="Факт"))
        runtime = Runtime.start(self.store, self.policy, model, "Прочитай notes.txt", "auto",
                                session_id="skip-skill", skills=skills)
        self.assertEqual(runtime.drive()["final"], "Факт")
        self.assertIn("read_file", [tool["function"]["name"] for tool in model.requests[1][1]])
        events = self.store.events("skip-skill")
        self.assertTrue(any(e["type"] == "skill_selection" and e["data"]["decision"] == "skip" for e in events))
        self.assertFalse(any(e["type"] == "skill_loaded" for e in events))

    def test_followup_routing_keeps_dialogue_without_inheriting_tool_calls(self):
        app = App(self.base / "app", self.workspace)
        reading = response(tool_call("old-read", "read_file", path="notes.txt"))
        first = app.create("Прочитай запись", model=ScriptModel(response(tool_call("skip", "skip_skill")),
                                                             reading, response(content="Факт")))
        first.drive()
        premature = response(tool_call("early-delete", "delete_file", path="notes.txt"))
        model = ScriptModel(premature, response(content="Уточнение"))
        second = app.create("Что там было?", first.state["session_id"], model=model)
        self.assertEqual(second.drive()["final"], "Уточнение")
        routing, execution = (request[0] for request in model.requests)
        self.assertEqual([m["role"] for m in routing], ["system", "user", "assistant", "user"])
        self.assertTrue(any(m["role"] == "tool" and "Факт" in m["content"] for m in execution))
        events = [e for e in app.store.events(first.state["session_id"]) if e["run_id"] == second.state["run_id"]]
        self.assertTrue(any(e["type"] == "skill_selection" and e["data"]["decision"] == "invalid" for e in events))
        self.assertFalse(any(e["type"] == "tool_call" for e in events))
        self.assertTrue((self.workspace / "notes.txt").is_file())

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

    def test_agent_can_search_market_then_install_for_next_run(self):
        app = App(self.base / "app", self.workspace)
        cfg = app.settings()
        cfg["market"].update(source="market/v2", enabled=True, auto_update=False)
        app.configure(cfg)
        app.refresh()
        install = tool_call("install", "market_install")
        install["function"]["arguments"] = '{"name":"python-checklist"}'
        model = ScriptModel(response(tool_call("search", "market_search", query="python-checklist")),
                            response(install), response(content="Установлено"))
        first = app.create("Найди скилл для чеклиста", mode="safe", model=model)
        self.assertEqual(first.drive()["status"], "awaiting_action")
        self.assertEqual(first.state["pending"][0]["id"], "install")
        first.decide_action("install", True, "Подтверждено")
        self.assertEqual(first.drive()["final"], "Установлено")
        self.assertNotIn("python-checklist", first.state["skills"])
        second = app.create("Составь чеклист", first.state["session_id"], model=ScriptModel())
        self.assertIn("python-checklist", second.state["skills"])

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
