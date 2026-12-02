import hashlib
from pathlib import Path
import re

import yaml

from .policy import reject_links


NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
LOAD_SKILL = {"type": "function", "function": {"name": "load_skill",
    "description": "Загружает полный SKILL.md по имени из каталога при подходящей задаче.",
    "parameters": {"type": "object", "properties": {"name": {"type": "string"}},
                   "required": ["name"], "additionalProperties": False}}}
SKIP_SKILL = {"type": "function", "function": {"name": "skip_skill",
    "description": "Продолжить без скилла, когда ни один не подходит или данных для выбора не хватает.",
    "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}}


def parse_skill(name, text):
    lines = text.splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise ValueError("Нужен YAML frontmatter между двумя строками ---")
    end = lines.index("---", 1)
    try:
        meta = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError as exc:
        raise ValueError("Некорректный YAML frontmatter") from exc
    if not isinstance(meta, dict) or meta.get("name") != name or len(name) > 64 or not NAME.fullmatch(name):
        raise ValueError("Имя skill должно совпадать с именем папки и содержать до 64 символов a-z, 0-9, дефисы")
    description = meta.get("description")
    if not isinstance(description, str) or not 1 <= len(description.strip()) <= 1024 or not any(lines[end + 1:]):
        raise ValueError("Нужны описание (1–1024 символа) и инструкции в теле SKILL.md")
    return {"name": name, "description": description.strip(), "text": text,
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}


def discover(roots, disabled=()):
    found, errors = {}, []
    for root in map(Path, roots):
        if not root.is_dir():
            continue
        for folder in sorted(root.iterdir()):
            if folder.name in disabled or not folder.is_dir():
                continue
            path = folder / "SKILL.md"
            try:
                reject_links(folder)
                reject_links(path)
                if path.stat().st_size > 32768:
                    raise ValueError("SKILL.md превышает 32 КиБ")
                found[folder.name] = parse_skill(folder.name, path.read_bytes().decode("utf-8"))
            except (OSError, ValueError) as exc:
                errors.append({"name": folder.name, "error": str(exc)})
    return found, errors


def catalogue(skills):
    return [{k: skill[k] for k in ("name", "description")} for skill in skills.values()]
