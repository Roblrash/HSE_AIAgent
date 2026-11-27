from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import threading
import unittest
from unittest.mock import patch

from agent.executor import bash
from agent.model import ChatModel
from tests.model_fixture import response, tool_call
from agent.policy import PolicyError, reject_links
from agent.schema import validate, ValidationError


class ProtocolTest(unittest.TestCase):
    def test_chat_completions_payload_and_tool_result_id(self):
        captured = []
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                captured.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                payload = json.dumps({"choices": [{"message": response(tool_call("model-call", "read_file", path="order.py"))}]}).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            env = {"OPENAI_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1/",
                   "OPENAI_API_KEY": "test-not-secret", "OPENAI_MODEL": "test-model"}
            messages = [{"role": "user", "content": "Прочитай файл"},
                        response(tool_call("old-id", "list_files", path=".")),
                        {"role": "tool", "tool_call_id": "old-id", "content": '{"files":["order.py"]}'}]
            with patch.dict(os.environ, env):
                output = ChatModel().complete(messages, [])
            self.assertEqual(output["tool_calls"][0]["id"], "model-call")
            self.assertEqual(captured[0][0], "/v1/chat/completions")
            self.assertEqual(captured[0][1]["messages"][-1]["tool_call_id"], "old-id")
            self.assertEqual(captured[0][1]["tool_choice"], "auto")
        finally:
            server.shutdown()
            thread.join()
            server.server_close()

    def test_symlink_check_fails_closed_without_os_privileges(self):
        with patch.object(Path, "is_symlink", return_value=True):
            with self.assertRaises(PolicyError):
                reject_links(Path("workspace/file.py"))

    def test_schema_boolean_is_not_integer_and_unknown_keyword_is_rejected(self):
        with self.assertRaises(ValidationError):
            validate(True, {"type": "integer"})
        with self.assertRaises(ValidationError):
            validate("text", {"type": "string", "pattern": ".*"})
