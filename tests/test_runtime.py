import base64
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

from agent.executor import bash, find_bash
from agent.journal import Conflict, snapshot
from tests.model_fixture import FIXED_ORDER, WorkflowModel, fixture_plan, response, tool_call
from agent.policy import Policy, PolicyError
from agent.runtime import InjectedCrash, Runtime
from agent.store import Store

PROJECT = Path(__file__).resolve().parent.parent
COMMAND = "python -B -m unittest -v"


class ScriptModel:
    def __init__(self, *messages):
        self.messages = list(messages)
        self.requests = []

    def complete(self, messages, tools):
        self.requests.append((copy.deepcopy(messages), copy.deepcopy(tools)))
        if not self.messages:
            raise ValueError("сценарий исчерпан")
        return self.messages.pop(0)


class RuntimeTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.root = self.base / "workspace"
        self.root.mkdir()
        for name in ("order.py", "test_order.py"):
            (self.root / name).write_bytes((PROJECT / "workspace" / name).read_bytes())
        (self.root / "private").mkdir()
        (self.root / "private" / "hidden.txt").write_text("hidden", encoding="utf-8")
        self.original = (self.root / "order.py").read_bytes()
        self.test_original = (self.root / "test_order.py").read_bytes()
        self.config = json.loads((PROJECT / "policy.json").read_text())
        self.config["commands"]["allow"] += ["pwd", "sleep 2", "printf " + "x" * 200]
        self.policy_file = self.base / "policy.json"
        self.store = Store(self.base / "state")
        self.save_policy()

    def tearDown(self):
        self.temp.cleanup()

    def save_policy(self):
        self.policy_file.write_text(json.dumps(self.config), encoding="utf-8")
        self.policy = Policy(self.root, self.policy_file)

    def run_agent(self, *messages, mode="auto", plan=False, fault=None, model=None):
        runtime = Runtime.start(self.store, self.policy, model or ScriptModel(*messages),
                                "Исправь расчёт, тесты не меняй", mode, plan, fault=fault)
        runtime.drive()
        return runtime

    def call(self, runtime, call_id):
        return runtime.state["calls"][call_id]

    def write(self, call_id="write", path="order.py", content=FIXED_ORDER):
        return tool_call(call_id, "write_file", path=path, content=content)

    def test_full_control_project_real_bash_plan_three_tasks_resume_and_rollback(self):
        runtime = self.run_agent(model=WorkflowModel(), plan=True)
        run_id = runtime.state["run_id"]
        self.assertEqual(runtime.state["status"], "awaiting_plan")
        self.assertEqual((self.root / "order.py").read_bytes(), self.original)
        self.assertEqual(runtime.state["used"]["side_effects"], 0)
        self.assertTrue(all(c["phase"] == "planning" and c["task_id"] is None for c in runtime.state["calls"].values()))
        used = copy.deepcopy(runtime.state["used"])
        runtime = Runtime.load(self.store, run_id, WorkflowModel())
        runtime.decide_plan(True)
        self.assertEqual(runtime.state["used"], used)
        runtime.drive()
        self.assertEqual(runtime.state["status"], "completed", runtime.state.get("error"))
        self.assertEqual(len(runtime.state["tasks"]), 3)
        self.assertTrue(all(t["status"] == "completed" and t["evidence"] for t in runtime.state["tasks"]))
        verified = self.call(runtime, "verify-bash")
        self.assertEqual(verified["name"], "Bash")
        self.assertEqual(verified["result"]["exit_code"], 0, verified["result"])
        self.assertIn("Ran 2 tests", verified["result"]["stderr"])
        self.assertEqual((self.root / "test_order.py").read_bytes(), self.test_original)
        self.assertIn("discount_percent <= 100", runtime.diff())
        before_resume = copy.deepcopy(runtime.state["used"])
        runtime = Runtime.load(self.store, run_id, WorkflowModel())
        runtime.drive()
        self.assertEqual(runtime.state["used"], before_resume)
        self.assertEqual(runtime.checklist().count("[x]"), 3)
        runtime.rollback()
        self.assertEqual((self.root / "order.py").read_bytes(), self.original)
        self.assertEqual((self.root / "test_order.py").read_bytes(), self.test_original)

    def test_multiple_calls_and_original_tool_call_ids(self):
        model = ScriptModel(response(tool_call("a", "list_files", path="."), tool_call("b", "read_file", path="order.py")))
        runtime = self.run_agent(model=model)
        results = [m for m in runtime.state["messages"] if m["role"] == "tool"]
        self.assertEqual([m["tool_call_id"] for m in results], ["a", "b"])
        self.assertIn("order.py", self.call(runtime, "a")["result"]["files"])
        self.assertNotIn("private/hidden.txt", self.call(runtime, "a")["result"]["files"])
        for definition in model.requests[0][1]:
            self.assertTrue(definition["function"]["name"])
            self.assertTrue(definition["function"]["description"])
            self.assertEqual(definition["function"]["parameters"]["type"], "object")

    def test_tool_error_does_not_prevent_next_tool(self):
        runtime = self.run_agent(response(tool_call("bad", "read_file", path="missing.py"),
                                          tool_call("good", "read_file", path="order.py")))
        self.assertFalse(self.call(runtime, "bad")["result"]["ok"])
        self.assertTrue(self.call(runtime, "good")["result"]["ok"])

    def test_unknown_tool_invalid_json_and_schema_rejected(self):
        runtime = self.run_agent(response(tool_call("unknown", "exec_anything", command="bad"),
                                          {"id": "json", "type": "function", "function": {"name": "write_file", "arguments": "{"}},
                                          tool_call("extra", "read_file", path="order.py", surprise=True),
                                          tool_call("type", "read_file", path=1)))
        for name in ("unknown", "json", "extra", "type"):
            self.assertFalse(self.call(runtime, name)["result"]["ok"])
        self.assertEqual((self.root / "order.py").read_bytes(), self.original)

    def test_command_allow_deny_and_forbidden_cwd(self):
        runtime = self.run_agent(response(tool_call("allowed", "Bash", command="pwd", cwd="."),
                                          tool_call("denied", "Bash", command="rm -rf .", cwd="."),
                                          tool_call("cwd", "Bash", command="pwd", cwd="private")))
        self.assertEqual(self.call(runtime, "allowed")["result"]["exit_code"], 0)
        for name in ("denied", "cwd"):
            self.assertFalse(self.call(runtime, name)["result"]["ok"])
        self.assertEqual(runtime.state["used"]["side_effects"], 1)

    def test_deny_wins_over_allow(self):
        self.config["commands"]["allow"].append("rm -rf .")
        self.config["directories"]["allow"].append("private")
        self.save_policy()
        with self.assertRaises(PolicyError):
            self.policy.command("rm -rf .")
        with self.assertRaises(PolicyError):
            self.policy.path("private/hidden.txt")

    def test_complex_shell_syntax_rejected_even_if_allowlisted(self):
        commands = ["pwd; pwd", "pwd | pwd", "pwd > result", "echo $(pwd)", "echo `pwd`",
                    "bash -c pwd", "python -c print", "python -B -m unittest ../test.py", "pwd\npwd", "PATH=x pwd"]
        self.config["commands"]["allow"] += commands
        self.save_policy()
        for command in commands:
            with self.subTest(command=command), self.assertRaises(PolicyError):
                self.policy.command(command)

    def test_exact_command_required(self):
        with self.assertRaises(PolicyError):
            self.policy.command("pwd ")
        with self.assertRaises(PolicyError):
            self.policy.command("echo hello")

    def test_file_denied_directory_parent_absolute_and_windows_paths(self):
        paths = ["private/hidden.txt", "../policy.json", "private/../order.py", str(self.policy_file),
                 "C:/windows/file", "C:relative", "order.py:stream", "private\\hidden.txt"]
        for path in paths:
            with self.subTest(path=path), self.assertRaises(PolicyError):
                self.policy.path(path)

    def test_symlink_escape_and_inside_symlink(self):
        link = self.root / "link"
        try:
            link.symlink_to(self.base, target_is_directory=True)
        except OSError:
            self.skipTest("ОС не разрешает создание симлинков без Developer Mode")
        with self.assertRaises(PolicyError):
            self.policy.path("link/policy.json")
        with self.assertRaises(PolicyError):
            self.policy.path("link")

    def test_non_allowlisted_directory_rejected(self):
        (self.root / "src").mkdir()
        self.config["directories"]["allow"] = ["src"]
        self.save_policy()
        with self.assertRaises(PolicyError):
            self.policy.path("order.py")

    def test_config_directory_cannot_escape_workspace(self):
        self.config["directories"]["allow"] = [str(self.base)]
        with self.assertRaises(PolicyError):
            self.save_policy()

    def test_policy_and_store_must_be_outside_workspace(self):
        inside = self.root / "policy.json"
        inside.write_text(json.dumps(self.config))
        with self.assertRaises(PolicyError):
            Policy(self.root, inside)
        with self.assertRaises(PolicyError):
            Runtime.start(Store(self.root / "state"), self.policy, ScriptModel(), "task")

    def test_test_file_is_immutable_for_tools(self):
        runtime = self.run_agent(response(self.write(path="test_order.py", content="bad"),
                                          tool_call("delete", "delete_file", path="test_order.py")))
        self.assertFalse(self.call(runtime, "write")["result"]["ok"])
        self.assertFalse(self.call(runtime, "delete")["result"]["ok"])
        self.assertEqual((self.root / "test_order.py").read_bytes(), self.test_original)

    def test_safe_write_approval_pause_then_resume(self):
        runtime = self.run_agent(response(self.write()), mode="safe")
        self.assertEqual(runtime.state["status"], "awaiting_action")
        self.assertEqual(runtime.state["used"]["side_effects"], 0)
        self.assertEqual((self.root / "order.py").read_bytes(), self.original)
        runtime = Runtime.load(self.store, runtime.state["run_id"], ScriptModel())
        counters = copy.deepcopy(runtime.state["used"])
        runtime.decide_action("write", True)
        runtime.drive()
        self.assertTrue(self.call(runtime, "write")["result"]["ok"])
        self.assertEqual(runtime.state["used"]["tool_calls"], counters["tool_calls"])
        self.assertEqual(runtime.state["used"]["side_effects"], 1)

    def test_safe_bash_requires_approval_but_read_does_not(self):
        runtime = self.run_agent(response(tool_call("read", "read_file", path="order.py"),
                                          tool_call("bash", "Bash", command="pwd", cwd=".")), mode="safe")
        self.assertTrue(self.call(runtime, "read")["result"]["ok"])
        self.assertEqual(self.call(runtime, "bash")["status"], "awaiting_approval")
        self.assertEqual(runtime.state["used"]["side_effects"], 0)

    def test_denial_returns_reason_and_model_can_adapt(self):
        runtime = self.run_agent(response(self.write()), mode="safe")
        runtime.decide_action("write", False, "не тот файл")
        runtime.model = ScriptModel(response(tool_call("read", "read_file", path="order.py")))
        runtime.drive()
        self.assertIn("не тот файл", self.call(runtime, "write")["result"]["error"])
        self.assertTrue(self.call(runtime, "read")["result"]["ok"])
        self.assertEqual((self.root / "order.py").read_bytes(), self.original)

    def test_delete_always_requires_approval_even_auto(self):
        (self.root / "scratch.txt").write_text("scratch")
        runtime = self.run_agent(response(tool_call("delete", "delete_file", path="scratch.txt")))
        self.assertEqual(runtime.state["status"], "awaiting_action")
        self.assertTrue((self.root / "scratch.txt").exists())
        runtime.decide_action("delete", True)
        runtime.drive()
        self.assertFalse((self.root / "scratch.txt").exists())

    def test_policy_rechecked_after_approval(self):
        runtime = self.run_agent(response(self.write()), mode="safe")
        runtime.decide_action("write", True)
        self.config["protected_files"].append("order.py")
        self.save_policy()
        with self.assertRaises(PolicyError):
            runtime.drive()
        self.assertEqual((self.root / "order.py").read_bytes(), self.original)

    def test_same_tool_call_id_does_not_repeat_effect(self):
        runtime = self.run_agent(response(self.write()), response(self.write()))
        self.assertEqual(len(runtime.state["journal"]), 1)
        self.assertEqual(runtime.state["used"]["side_effects"], 1)
        self.assertEqual(len(self.call(runtime, "write")["attempts"]), 1)

    def test_reused_id_with_changed_arguments_is_protocol_error(self):
        runtime = self.run_agent(response(self.write()), response(self.write(content="incorrect")))
        result = json.loads([m for m in runtime.state["messages"] if m["role"] == "tool"][-1]["content"])
        self.assertIn("Ошибка протокола", result["error"])
        self.assertEqual((self.root / "order.py").read_text(encoding="utf-8"), FIXED_ORDER)
        self.assertEqual(runtime.state["used"]["side_effects"], 1)

    def crash(self, point):
        def fault(where, call):
            if where == point:
                raise InjectedCrash(point)
        runtime = Runtime.start(self.store, self.policy, ScriptModel(response(self.write())), "task", "auto", fault=fault)
        with self.assertRaises(InjectedCrash):
            runtime.drive()
        return Runtime.load(self.store, runtime.state["run_id"], ScriptModel())

    def test_crash_after_execute_never_silently_repeats_and_requires_attribution(self):
        runtime = self.crash("after_execute")
        self.assertEqual((self.root / "order.py").read_text(encoding="utf-8"), FIXED_ORDER)
        self.assertEqual(self.call(runtime, "write")["status"], "started")
        runtime.drive()
        self.assertEqual(runtime.state["status"], "uncertain")
        with self.assertRaises(ValueError):
            runtime.rollback()
        with self.assertRaises(ValueError):
            runtime.resolve("fail")
        runtime.resolve("fail", attribute=True)
        self.assertIn("order.py", runtime.state["originals"])
        runtime.abort()
        runtime.rollback()
        self.assertEqual((self.root / "order.py").read_bytes(), self.original)

    def test_explicit_retry_is_new_attempt_and_does_not_refund_budget(self):
        runtime = self.crash("after_debit")
        self.assertEqual((self.root / "order.py").read_bytes(), self.original)
        used = copy.deepcopy(runtime.state["used"])
        runtime.resolve("retry")
        runtime.drive()
        self.assertEqual(len(self.call(runtime, "write")["attempts"]), 2)
        self.assertEqual(runtime.state["used"]["side_effects"], used["side_effects"] + 1)
        self.assertEqual(runtime.state["used"]["tool_calls"], used["tool_calls"])

    def test_unknown_bash_cannot_be_retried(self):
        def fault(point, call):
            raise InjectedCrash(point)
        runtime = Runtime.start(self.store, self.policy, ScriptModel(response(tool_call("bash", "Bash", command="pwd", cwd="."))), "task", "auto", fault=fault)
        with self.assertRaises(InjectedCrash):
            runtime.drive()
        runtime = Runtime.load(self.store, runtime.state["run_id"])
        with self.assertRaises(ValueError):
            runtime.resolve("retry")
        runtime.resolve("abort")
        self.assertEqual(runtime.state["status"], "failed")

    def test_uncertain_changes_can_be_declined_for_journal(self):
        runtime = self.crash("after_execute")
        runtime.resolve("fail", attribute=False)
        self.assertEqual(runtime.state["originals"], {})
        self.assertTrue(runtime.state["decisions"][-1]["changes"])

    def test_model_request_budget(self):
        self.config["budget"]["model_requests"] = 1
        self.save_policy()
        runtime = self.run_agent(response(tool_call("read", "read_file", path="order.py")))
        self.assertEqual(runtime.state["status"], "budget_exhausted")
        self.assertEqual(runtime.state["error"], "Исчерпан лимит model_requests")

    def test_tool_call_budget_batch_is_all_or_nothing(self):
        self.config["budget"]["tool_calls"] = 1
        self.save_policy()
        runtime = self.run_agent(response(tool_call("read", "read_file", path="order.py"), self.write()))
        self.assertEqual(runtime.state["status"], "budget_exhausted")
        self.assertEqual(runtime.state["calls"], {})
        self.assertEqual(runtime.state["used"]["tool_calls"], 0)
        self.assertEqual((self.root / "order.py").read_bytes(), self.original)

    def test_side_effect_budget_preflights_entire_batch(self):
        self.config["budget"]["side_effects"] = 1
        self.save_policy()
        runtime = self.run_agent(response(tool_call("read", "read_file", path="order.py"), self.write(),
                                          tool_call("bash", "Bash", command="pwd", cwd=".")))
        self.assertEqual(runtime.state["status"], "budget_exhausted")
        self.assertEqual(runtime.state["calls"], {})
        self.assertEqual((self.root / "order.py").read_bytes(), self.original)

    def test_side_effect_budget_exhaustion_between_batches(self):
        self.config["budget"]["side_effects"] = 1
        self.save_policy()
        runtime = self.run_agent(response(self.write()), response(tool_call("bash", "Bash", command="pwd", cwd=".")))
        self.assertEqual(runtime.state["status"], "budget_exhausted")
        self.assertEqual(runtime.state["used"]["side_effects"], 1)
        self.assertNotIn("bash", runtime.state["calls"])

    def test_result_budget_truncation_and_exhaustion(self):
        self.config["budget"]["result_bytes"] = 18
        self.save_policy()
        runtime = self.run_agent(response(tool_call("read", "read_file", path="order.py")),
                                 response(tool_call("again", "read_file", path="order.py")))
        self.assertEqual(self.call(runtime, "read")["result"], {"truncated": True})
        self.assertEqual(runtime.state["used"]["result_bytes"], 18)
        self.assertEqual(runtime.state["status"], "budget_exhausted")

    def test_result_budget_reserves_marker_for_every_call_in_batch(self):
        self.config["budget"]["result_bytes"] = 36
        self.save_policy()
        runtime = self.run_agent(response(tool_call("a", "read_file", path="order.py"),
                                          tool_call("b", "read_file", path="order.py")))
        self.assertEqual(self.call(runtime, "a")["status"], "done")
        self.assertEqual(self.call(runtime, "b")["status"], "done")
        self.assertEqual(runtime.state["used"]["result_bytes"], 36)

    def test_budget_survives_resume_approval_and_planning(self):
        runtime = self.run_agent(model=WorkflowModel(), plan=True)
        used = copy.deepcopy(runtime.state["used"])
        runtime = Runtime.load(self.store, runtime.state["run_id"], WorkflowModel())
        self.assertEqual(runtime.state["used"], used)
        runtime.decide_plan(True)
        self.assertEqual(runtime.state["used"], used)

    def test_budget_not_refunded_after_debit_crash_and_retry_can_be_blocked(self):
        self.config["budget"]["side_effects"] = 1
        self.save_policy()
        runtime = self.crash("after_debit")
        self.assertEqual(runtime.state["used"]["side_effects"], 1)
        runtime.resolve("retry")
        runtime.drive()
        self.assertEqual(runtime.state["status"], "budget_exhausted")
        self.assertEqual((self.root / "order.py").read_bytes(), self.original)

    def test_plan_blocks_all_side_effects_before_approval(self):
        runtime = self.run_agent(response(self.write(), tool_call("bash", "Bash", command="pwd", cwd="."),
                                          tool_call("delete", "delete_file", path="order.py"),
                                          tool_call("plan", "submit_plan", **fixture_plan())), plan=True)
        self.assertEqual(runtime.state["status"], "awaiting_plan")
        self.assertEqual(runtime.state["used"]["side_effects"], 0)
        for name in ("write", "bash", "delete"):
            self.assertFalse(self.call(runtime, name)["result"]["ok"])
        self.assertEqual((self.root / "order.py").read_bytes(), self.original)

    def test_plan_approval_does_not_approve_safe_write(self):
        runtime = self.run_agent(model=WorkflowModel(), mode="safe", plan=True)
        runtime.decide_plan(True)
        runtime.drive()
        self.assertEqual(runtime.state["status"], "awaiting_action")
        self.assertEqual((self.root / "order.py").read_bytes(), self.original)

    def test_reject_plan_allows_revised_plan(self):
        runtime = self.run_agent(response(tool_call("plan", "submit_plan", **fixture_plan())), plan=True)
        runtime.decide_plan(False, "нужна другая стратегия")
        runtime.model = ScriptModel(response(tool_call("revised", "submit_plan", **fixture_plan())))
        runtime.drive()
        self.assertEqual(runtime.state["status"], "awaiting_plan")
        self.assertEqual(runtime.state["used"]["side_effects"], 0)
        self.assertIn("нужна другая стратегия", str(runtime.state["messages"]))

    def test_plan_invalid_dependencies_rejected(self):
        plan = fixture_plan()
        plan["steps"][0]["dependencies"] = ["verify"]
        runtime = self.run_agent(response(tool_call("plan", "submit_plan", **plan)), plan=True)
        self.assertFalse(self.call(runtime, "plan")["result"]["ok"])
        self.assertIsNone(runtime.state["plan"])

    def test_task_cannot_complete_with_text_or_wrong_evidence(self):
        runtime = self.run_agent(response(content="Всё готово"),
                                 response(tool_call("done", "complete_task", task_id="work", evidence_call_id="made-up")))
        self.assertNotEqual(runtime.state["status"], "completed")
        self.assertFalse(self.call(runtime, "done")["result"]["ok"])
        self.assertEqual(runtime.state["tasks"][0]["status"], "pending")

    def test_dependency_blocks_completion_of_later_task(self):
        runtime = self.run_agent(response(tool_call("plan", "submit_plan", **fixture_plan())), plan=True)
        runtime.decide_plan(True)
        runtime.model = ScriptModel(response(tool_call("done", "complete_task", task_id="fix", evidence_call_id="plan")))
        runtime.drive()
        self.assertFalse(self.call(runtime, "done")["result"]["ok"])
        self.assertEqual(runtime.current_task()["id"], "inspect")

    def test_completed_task_is_not_restarted_after_resume(self):
        runtime = self.run_agent(model=WorkflowModel(), mode="safe", plan=True)
        runtime.decide_plan(True)
        runtime.drive()
        self.assertEqual(runtime.state["tasks"][0]["status"], "completed")
        before = copy.deepcopy(self.call(runtime, "inspect-read"))
        runtime = Runtime.load(self.store, runtime.state["run_id"], WorkflowModel())
        runtime.decide_action("fix-write", True)
        runtime.drive()
        self.assertEqual(self.call(runtime, "inspect-read"), before)
        self.assertEqual(runtime.current_task()["id"], "verify")
        self.assertEqual(runtime.state["status"], "awaiting_action")

    def test_stale_file_evidence_rejected(self):
        runtime = self.run_agent(response(tool_call("plan", "submit_plan", **fixture_plan())), plan=True)
        runtime.decide_plan(True)
        runtime.model = ScriptModel(response(tool_call("read", "read_file", path="order.py")))
        runtime.drive()
        (self.root / "order.py").write_text("external")
        runtime.resume_model_error()
        runtime.model = ScriptModel(response(tool_call("done", "complete_task", task_id="inspect", evidence_call_id="read")))
        runtime.drive()
        self.assertFalse(self.call(runtime, "done")["result"]["ok"])

    def test_external_change_stops_next_write(self):
        runtime = self.run_agent(response(self.write()), mode="safe")
        (self.root / "new.txt").write_text("external")
        runtime.decide_action("write", True)
        runtime.drive()
        self.assertEqual(runtime.state["status"], "conflict")
        self.assertEqual((self.root / "order.py").read_bytes(), self.original)
        self.assertEqual(runtime.state["used"]["side_effects"], 0)

    def test_rollback_detects_external_edit_before_touching_any_file(self):
        runtime = self.run_agent(response(self.write(), self.write("new", "new.txt", "created")))
        runtime.abort()
        (self.root / "order.py").write_text("external edit")
        with self.assertRaises(Conflict):
            runtime.rollback()
        self.assertEqual((self.root / "order.py").read_text(), "external edit")
        self.assertEqual((self.root / "new.txt").read_text(), "created")

    def test_journal_creation_modification_deletion_and_only_own_files_restored(self):
        (self.root / "delete.txt").write_text("original delete", encoding="utf-8")
        runtime = self.run_agent(response(self.write(), self.write("create", "new.txt", "created"),
                                          tool_call("delete", "delete_file", path="delete.txt")))
        runtime.decide_action("delete", True)
        runtime.drive()
        runtime.abort()
        (self.root / "external.txt").write_text("keep me")
        runtime = Runtime.load(self.store, runtime.state["run_id"])
        self.assertIsNone(runtime.state["originals"]["new.txt"])
        self.assertIsNone(runtime.state["finals"]["delete.txt"])
        self.assertIn("/dev/null", runtime.diff())
        runtime.rollback()
        self.assertEqual((self.root / "order.py").read_bytes(), self.original)
        self.assertFalse((self.root / "new.txt").exists())
        self.assertEqual((self.root / "delete.txt").read_text(), "original delete")
        self.assertEqual((self.root / "external.txt").read_text(), "keep me")

    def test_journal_preserves_original_across_multiple_writes(self):
        runtime = self.run_agent(response(self.write()), response(self.write("write2", content="second version")))
        self.assertEqual(base64.b64decode(runtime.state["originals"]["order.py"]["content"]), self.original)
        self.assertEqual(base64.b64decode(runtime.state["finals"]["order.py"]["content"]), b"second version")
        self.assertEqual(len(runtime.state["journal"]), 2)

    def test_bash_actual_file_changes_are_journaled(self):
        (self.root / "test_generated.py").write_text("from pathlib import Path\nPath('generated.txt').write_text('generated')\n", encoding="utf-8")
        runtime = self.run_agent(response(tool_call("bash", "Bash", command=COMMAND, cwd=".")))
        self.assertIn("generated.txt", runtime.state["originals"])
        self.assertIsNone(runtime.state["originals"]["generated.txt"])
        runtime.abort()
        runtime.rollback()
        self.assertFalse((self.root / "generated.txt").exists())

    def test_rollback_rechecks_paths_and_policy(self):
        runtime = self.run_agent(response(self.write()))
        runtime.abort()
        self.config["protected_files"].append("order.py")
        self.save_policy()
        with self.assertRaises(PolicyError):
            Runtime.load(self.store, runtime.state["run_id"])

    def test_rollback_crash_requires_resolution_then_explicit_retry(self):
        runtime = self.run_agent(response(self.write()))
        runtime.abort()
        def fault(point, call):
            if point == "after_execute":
                raise InjectedCrash(point)
        runtime.fault = fault
        with self.assertRaises(InjectedCrash):
            runtime.rollback()
        runtime = Runtime.load(self.store, runtime.state["run_id"])
        runtime.resolve("retry", attribute=False)
        runtime.rollback()
        self.assertEqual((self.root / "order.py").read_bytes(), self.original)
        self.assertEqual(runtime.state["status"], "rolled_back")

    def test_bash_timeout_and_combined_output_limit(self):
        result = bash("sleep 2", self.root, 0.1, 20)
        self.assertTrue(result["timed_out"])
        result = bash("printf " + "x" * 200, self.root, 5, 20)
        self.assertTrue(result["truncated"])
        self.assertLessEqual(len(result["stdout"].encode()) + len(result["stderr"].encode()), 20)


if __name__ == "__main__":
    unittest.main()
