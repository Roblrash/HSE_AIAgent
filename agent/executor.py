import hashlib
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading

from .journal import atomic_write
from .policy import PolicyError, UNITTEST_ARGUMENTS


def find_bash():
    configured = os.environ.get("AGENT_BASH")
    if configured:
        if not Path(configured).is_file():
            raise ValueError("AGENT_BASH должен указывать на существующий исполняемый файл Bash")
        return configured
    if os.name == "nt":
        git = shutil.which("git")
        candidates = [Path(git).parent.parent / "bin/bash.exe"] if git else []
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
        raise ValueError("Установите Git Bash и задайте AGENT_BASH либо запускайте весь агент внутри WSL")
    bash = shutil.which("bash")
    if not bash:
        raise ValueError("Исполняемый файл Bash не найден")
    return bash


def bash(command, cwd, timeout, cap):
    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME") if key in os.environ}
    env.update({"PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8", "LC_ALL": "C.UTF-8"})
    interpreter, *arguments = command.split(" ")
    if interpreter in {"python", "python3"} and tuple(arguments) in UNITTEST_ARGUMENTS:
        invocation = ['exec "$@"', "unittest", sys.executable, *arguments]
    else:
        invocation = [command]
    proc = subprocess.Popen([find_bash(), "--noprofile", "--norc", "-c", *invocation], cwd=cwd,
                            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            start_new_session=os.name != "nt")
    buffers = {"stdout": bytearray(), "stderr": bytearray()}
    shared = {"size": 0, "truncated": False}
    lock = threading.Lock()

    def drain(stream, name):
        while True:
            data = stream.read(4096)
            if not data:
                break
            with lock:
                remaining = max(0, cap - shared["size"])
                buffers[name].extend(data[:remaining])
                shared["size"] += min(len(data), remaining)
                shared["truncated"] |= len(data) > remaining
        stream.close()

    threads = [threading.Thread(target=drain, args=(getattr(proc, name), name), daemon=True) for name in buffers]
    for thread in threads:
        thread.start()
    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=5)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
        proc.kill()
        proc.wait(timeout=5)
    for thread in threads:
        thread.join(timeout=2)
    if any(thread.is_alive() for thread in threads):
        shared["truncated"] = True
    decoded = {}
    left = cap
    for name, buffer in buffers.items():
        data = bytes(buffer).decode("utf-8", "replace").encode("utf-8")
        shared["truncated"] |= len(data) > left
        decoded[name] = data[:left].decode("utf-8", "ignore")
        left -= len(decoded[name].encode("utf-8"))
    return {"ok": not timed_out, "stdout": decoded["stdout"],
            "stderr": decoded["stderr"],
            "exit_code": proc.returncode, "timed_out": timed_out, "truncated": shared["truncated"]}


class Executor:
    def __init__(self, policy):
        self.policy = policy

    def execute(self, name, args, remaining):
        p = self.policy
        if name == "Bash":
            return bash(args["command"], p.path(args["cwd"], directory=True), p.timeout,
                        min(p.output_limit, remaining))
        path = p.path(args["path"], directory=name == "list_files", write=name in {"write_file", "delete_file"})
        if name == "list_files":
            files = []
            size = 0
            truncated = False
            for directory, dirs, names in os.walk(path, followlinks=False):
                allowed_dirs = []
                for item in dirs:
                    try:
                        p.path((Path(directory) / item).relative_to(p.root).as_posix(), directory=True)
                        allowed_dirs.append(item)
                    except PolicyError:
                        continue
                dirs[:] = sorted(allowed_dirs)
                for item in sorted(names):
                    rel = (Path(directory) / item).relative_to(p.root).as_posix()
                    try:
                        p.path(rel)
                    except PolicyError:
                        continue
                    size += len(rel.encode("utf-8")) + 4
                    if size > remaining:
                        truncated = True
                        break
                    files.append(rel)
                if truncated:
                    break
            return {"ok": True, "files": files, "truncated": truncated}
        if name == "read_file":
            with path.open("rb") as handle:
                data = handle.read(remaining + 1)
            return {"ok": True, "content": data[:remaining].decode("utf-8"), "truncated": len(data) > remaining}
        if name == "write_file":
            data = args["content"].encode("utf-8")
            atomic_write(path, data)
            return {"ok": True, "path": args["path"], "sha256": hashlib.sha256(data).hexdigest()}
        if name == "delete_file":
            if not path.is_file():
                raise ValueError("Для delete_file нужен существующий обычный файл")
            path.unlink()
            return {"ok": True, "path": args["path"], "deleted": True}
        raise ValueError(f"Исполнитель не поддерживает инструмент {name}")
