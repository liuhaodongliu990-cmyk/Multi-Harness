"""Identify the current local workspace and the tool instance calling the CLI."""

import hashlib
import os
from contextlib import suppress
from pathlib import Path

import psutil

from . import Fault


def workspace_location():
    here = Path.cwd().resolve()
    home = Path.home().resolve()
    for directory in (here, *here.parents):
        skill = directory / ".agents/skills/multi-harness/SKILL.md"
        if (directory / ".git").exists() or (directory != home and skill.is_file()):
            return {"cwd": str(here), "root": str(directory)}
    return {"cwd": str(here)}


def workspace_ancestors(data):
    # Only the calling CLI inspects its filesystem. Server lookups use canonical path keys.
    value = data.get("cwd")
    if not isinstance(value, str) or not Path(value).is_absolute() or ".." in Path(value).parts:
        raise Fault(400, "工作目录需要是规范的绝对路径")
    here = Path(value)
    candidates = (here, *here.parents)
    if "root" not in data:
        return candidates, here
    value = data["root"]
    if not isinstance(value, str) or Path(value) not in candidates:
        raise Fault(400, "工作区根目录必须包含当前目录")
    root = Path(value)
    return candidates[:candidates.index(root) + 1], root


def process_tool(process, executable):
    if executable in ("codex", "gemini"):
        return executable
    if executable in ("node", "nodejs", "bun"):
        # Inspect the script entry point only. Prompt text is also a possible CLI argument.
        for arg in process.cmdline()[1:]:
            if arg.startswith("-"):
                continue
            entry = arg.replace("\\", "/").lower()
            binary = entry.rsplit("/", 1)[-1]
            if binary in ("gemini", "codex"):
                return binary
            if "/@google/gemini-cli/" in entry and entry.endswith((".js", ".mjs", ".cjs")):
                return "gemini"
            if "/@openai/codex/" in entry and entry.endswith((".js", ".mjs", ".cjs")):
                return "codex"
            break
    return None


def instance_identity():
    ids = {"codex": os.getenv("CODEX_THREAD_ID") or os.getenv("CODEX_SESSION_ID"),
           "gemini": os.getenv("GEMINI_SESSION_ID")}
    hints = {tool for tool, value in ids.items() if value}
    if os.getenv("GEMINI_CLI") == "1":
        hints.add("gemini")
    hint = next(iter(hints)) if len(hints) == 1 else None

    def identify(namespace, value, tool):
        digest = hashlib.sha256(f"{namespace}\0{value}".encode("utf-8")).hexdigest()
        return digest, tool

    explicit = os.getenv("MULTI_HARNESS_INSTANCE")
    if explicit:
        return identify("instance", explicit, hint)
    if hint and ids[hint]:
        return identify(hint, ids[hint], hint)

    # Child shells may be short-lived; prefer their actual coding-tool ancestor.
    shell = None
    for parent in psutil.Process().parents():
        with suppress(psutil.Error):
            exe = parent.name().lower().removesuffix(".exe")
            tool = process_tool(parent, exe)
            if tool:
                if ids[tool]:
                    return identify(tool, ids[tool], tool)
                return identify(tool, f"{parent.pid}/{parent.create_time()}", tool)
            if shell is None and exe in ("powershell", "pwsh", "cmd", "bash", "sh", "zsh", "fish", "dash", "nu"):
                shell = f"{parent.pid}/{parent.create_time()}"
    if shell and not hints:
        return identify("shell", shell, None)
    raise ValueError("无法确定工具实例，请为该实例固定 MULTI_HARNESS_INSTANCE，再运行 here")
