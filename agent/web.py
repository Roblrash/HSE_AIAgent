from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from threading import Lock, Thread
from urllib.parse import parse_qs, urlsplit
import uuid
import webbrowser

from . import mcp
from .evaluation import ROOT, read_json
from .events import redact
from .model import ChatModel
from .policy import Policy


STATIC = Path(__file__).with_name("web_assets")
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css")}

def model_status(settings):
    try:
        return ChatModel(base=settings.get("base_url"), model=settings.get("name")).probe()
    except ValueError as exc:
        return {"online": False, "model": settings.get("name"), "help": str(exc)}

def serve(app, port, *, open_browser=False):
    if not 1 <= port <= 65535:
        raise ValueError("Порт должен быть между 1 и 65535")
    authority = f"127.0.0.1:{port}"
    origin = f"http://{authority}"
    jobs = {}
    lock = Lock()

    def launch(key, action):
        with lock:
            if jobs.get(key, {}).get("status") == "running":
                raise ValueError("Операция уже выполняется")
            jobs[key] = {"id": uuid.uuid4().hex, "status": "running", "progress": None, "error": None}

        def progress(message):
            with lock:
                jobs[key]["progress"] = message

        def worker():
            try:
                action(progress)
            except Exception as exc:
                with lock:
                    jobs[key].update(status="error", error=redact(str(exc)))
            else:
                with lock:
                    jobs[key]["status"] = "done"

        Thread(target=worker, daemon=True).start()

    def reports():
        roots = [("local", app.store.directory / "reports"), ("evidence", ROOT / "evidence")]
        entries = [(f"{kind}:{p.name}", p) for kind, parent in roots if parent.is_dir() for p in parent.iterdir()
                   if (p / "summary.json").is_file()]
        return dict(sorted(entries, key=lambda entry: (entry[1] / "summary.json").stat().st_mtime, reverse=True))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            return

        def send(self, status, body, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(body)

        def response(self, data, status=HTTPStatus.OK):
            self.send(status, json.dumps(redact(data), ensure_ascii=False).encode(), "application/json")

        def payload(self):
            if self.headers.get("Origin") != origin or self.headers.get_content_type() != "application/json":
                raise PermissionError("Запрос должен исходить из открытого локального приложения")
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError as exc:
                raise ValueError("Некорректный размер запроса") from exc
            if not 1 <= length <= 1024 * 1024:
                raise ValueError("Размер запроса должен быть до 1 МиБ")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Ожидается JSON-объект")
            return data

        def route(self, method):
            if self.headers.get("Host") != authority:
                self.response({"error": "Откройте приложение по адресу " + origin}, HTTPStatus.FORBIDDEN)
                return
            url = urlsplit(self.path)
            path = url.path
            query = {key: items[0] for key, items in parse_qs(url.query).items()}
            try:
                if method == "GET" and path == "/favicon.ico":
                    self.send(HTTPStatus.NO_CONTENT, b"", "image/x-icon")
                    return
                if method == "GET" and path in ASSETS:
                    name, mime = ASSETS[path]
                    self.send(HTTPStatus.OK, (STATIC / name).read_bytes(), mime)
                    return
                if method == "GET":
                    data = self.get(path, query)
                else:
                    data = self.post(path, self.payload())
                self.response(data)
            except PermissionError as exc:
                self.response({"error": str(exc)}, HTTPStatus.FORBIDDEN)
            except (KeyError, FileNotFoundError):
                self.response({"error": "Ресурс не найден"}, HTTPStatus.NOT_FOUND)
            except (ValueError, OSError, TypeError) as exc:
                self.response({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

        def get(self, path, query):
            if path == "/api/model":
                return model_status(app.settings().get("model", {})) | {"workspace": app.workspace.name}
            if path == "/api/sessions":
                return app.store.sessions()
            if path == "/api/session":
                data = app.inspect(query["id"])
                data["event_total"] = len(data["events"])
                data["events"] = data["events"][max(0, int(query.get("after", 0))):]
                return data
            if path == "/api/doctor":
                return app.doctor(query["id"])
            if path == "/api/settings":
                return app.inventory()
            if path == "/api/jobs":
                with lock:
                    return dict(jobs)
            if path == "/api/reports":
                return list(reports())
            if path == "/api/report":
                root = reports()[query["id"]]
                trial = query.get("trial")
                if trial:
                    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", trial):
                        raise ValueError("Некорректный trial")
                    return [json.loads(line) for line in (root / "trials" / trial / "events.jsonl").read_text(encoding="utf-8").splitlines()]
                return read_json(root / "summary.json")
            raise KeyError(path)

        def post(self, path, data):
            if path == "/api/model":
                if not all(isinstance(data.get(key), str) for key in ("name", "base_url")):
                    raise ValueError("Укажите имя модели и адрес API")
                return model_status(data)
            if path == "/api/prompt":
                session_id = data.get("session_id") or uuid.uuid4().hex
                runtime = app.create(data["task"], session_id, mode=data.get("mode"), plan=bool(data.get("plan")))
                launch(f"session:{session_id}", lambda _: runtime.drive())
                return {"session_id": session_id, "run_id": runtime.state["run_id"]}
            if path in {"/api/decision", "/api/resume"}:
                runtime = app.continue_run(data["run_id"])
                state = runtime.state
                if path == "/api/decision":
                    if type(data.get("approve")) is not bool:
                        raise ValueError("Укажите подтверждение или отказ")
                    reason = data.get("reason") or ("Подтверждено" if data["approve"] else "Отказано пользователем")
                    if state["status"] == "awaiting_plan":
                        runtime.decide_plan(data["approve"], reason)
                    else:
                        runtime.decide_action(data["call_id"], data["approve"], reason)
                elif state["status"] == "model_error":
                    runtime.resume_model_error()
                launch(f"session:{state['session_id']}", lambda _: runtime.drive())
                return {"run_id": state["run_id"]}
            if path == "/api/settings":
                return app.configure(data)
            if path == "/api/mcp":
                Policy(app.workspace, app.policy_file).check_extension("mcp", "safe", "execution")
                tools, errors = mcp.discover(app.settings()["mcp_servers"])
                return {"tools": tools, "errors": errors}
            if path == "/api/eval":
                launch("eval", app.evaluation)
                return {"job": "eval"}
            if path.startswith("/api/market/"):
                market = app.market()
                Policy(app.workspace, app.policy_file).check_extension("market", "auto", "execution")
                if path.endswith("/refresh"):
                    launch("market", lambda _: app.refresh())
                    return {"job": "market"}
                if path.endswith("/search"):
                    return market.search(data.get("query", ""))
                if path.endswith("/install"):
                    return market.install(data["name"])
                if path.endswith("/rollback"):
                    return market.rollback(data["name"])
            raise KeyError(path)

        def do_GET(self):
            self.route("GET")

        def do_POST(self):
            self.route("POST")

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"Локальный интерфейс: {origin}", flush=True)
        if open_browser:
            Thread(target=webbrowser.open, args=(origin,), daemon=True).start()
        if app.settings()["market"]["enabled"]:
            launch("market", lambda _: app.refresh())
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return 0
