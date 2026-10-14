import base64
import difflib
import hashlib
import os
from pathlib import Path
import stat
import tempfile

from .policy import PolicyError, reject_links


class Conflict(ValueError):
    pass


def blob(data, mode=0o644):
    return {"sha256": hashlib.sha256(data).hexdigest(),
            "content": base64.b64encode(data).decode("ascii"), "mode": mode}


def snapshot(root):
    tree = {}
    total = 0
    for directory, dirs, files in os.walk(root, followlinks=False):
        for name in dirs + files:
            reject_links(Path(directory) / name)
        for name in sorted(files):
            path = Path(directory) / name
            if not path.is_file():
                raise PolicyError("В рабочей директории поддерживаются только обычные файлы")
            size = path.stat().st_size
            total += size
            if size > 2 * 1024 * 1024 or total > 20 * 1024 * 1024:
                raise PolicyError("Снимок превышает учебный лимит размера: 2 МиБ на файл, 20 МиБ на дерево")
            tree[path.relative_to(root).as_posix()] = blob(path.read_bytes(), stat.S_IMODE(path.stat().st_mode))
    return tree


def differences(before, after):
    return {path: {"before": before.get(path), "after": after.get(path)}
            for path in sorted(before.keys() | after.keys()) if before.get(path) != after.get(path)}


def ensure_tree(state, current):
    changes = differences(state["tree"], current)
    if changes:
        raise Conflict("Постороннее изменение рабочей директории: " + ", ".join(changes))


def record(state, before, after, call_id):
    changes = differences(before, after)
    state["journal"].append({"call_id": call_id, "changes": changes})
    for path, change in changes.items():
        if path not in state["originals"]:
            state["originals"][path] = change["before"]
        state["finals"][path] = change["after"]
    state["tree"] = after
    return changes


def render_diff(changes):
    output = []
    for path, change in changes.items():
        old, new = change["before"], change["after"]
        output.append(f"diff --git a/{path} b/{path}\n")
        if old is None:
            output.append("Создан файл\n")
        elif new is None:
            output.append("Удалён файл\n")
        def decode(item):
            return base64.b64decode(item["content"]).decode("utf-8", errors="replace").splitlines(keepends=True) if item else []
        lines = difflib.unified_diff(decode(old), decode(new),
                      fromfile="a/" + path if old else "/dev/null",
                      tofile="b/" + path if new else "/dev/null")
        for line in lines:
            output.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
        if old and new and old["mode"] != new["mode"]:
            output.append(f"{path}: права {old['mode']:o} -> {new['mode']:o}\n")
    return "".join(output) or "Изменений нет.\n"


def atomic_write(path, data, mode=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".agent-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            os.chmod(temp, mode)
        elif path.exists():
            os.chmod(temp, stat.S_IMODE(path.stat().st_mode))
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
