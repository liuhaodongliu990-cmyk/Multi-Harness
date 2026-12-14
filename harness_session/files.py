"""Stage on the sender's filesystem. Only a ready draft may enter the archive."""

import io
import mimetypes
import re
import shutil
import stat
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from . import Fault, MAX_BODY, json_bytes, object_data


def slot(index, name):
    suffix = Path(name).suffix
    return str(index) + (suffix if re.fullmatch(r"\.[a-zA-Z0-9]{1,12}", suffix) else "")


def message_key(value):
    if value is None:
        return uuid4().hex
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{32}", value):
        raise Fault(400, "key 需要 32 位小写十六进制字符")
    return value


def descriptors(files):
    if not isinstance(files, list):
        raise Fault(400, "files 需要是数组")
    result = []
    for item in files:
        item = object_data(item)
        name = item.get("name")
        if (not isinstance(name, str) or not 0 < len(name) <= 255 or not name.isprintable()
                or name in (".", "..") or "/" in name or "\\" in name):
            raise Fault(400, "附件需要有效的文件名")
        as_text = item.get("as_text", False)
        if type(as_text) is not bool:
            raise Fault(400, "as_text 需要是布尔值")
        result.append({"name": name, "as_text": as_text})
    return result


@contextmanager
def prepare(root, text, text_file, paths, to, *, stdin=None, key=None, allow_empty=False):
    """Copy in chunks before publishing. The server takes ownership by rename."""
    if not isinstance(text, str) or not isinstance(paths, list):
        raise ValueError("text 需要是字符串，files 需要是路径数组")
    if any(not isinstance(p, str) or not p for p in paths):
        raise ValueError("每个附件需要一个本地文件路径")
    if text_file is not None and (not isinstance(text_file, str) or not text_file):
        raise ValueError("text_file 需要一个本地文件路径")
    key = message_key(key)
    sources = []
    if text_file is not None:
        if text_file == "-":
            if stdin is None:
                raise ValueError("长连接的标准输入承载 JSONL，请用本地文件路径传长文")
            sources.append(("message.txt", True, stdin))
        else:
            source = Path(text_file).expanduser()
            sources.append((source.name, True, source))
    if len(json_bytes(text)) > MAX_BODY // 2:
        sources.insert(0, ("message.txt", True, io.BytesIO(text.encode("utf-8"))))
        text = ""
    for path in paths:
        source = Path(path).expanduser()
        sources.append((source.name, False, source))
    files = descriptors([{"name": name, "as_text": as_text} for name, as_text, _ in sources])
    payload = {"key": key, "to": to, "text": text, "files": files}
    if not text.strip() and not files and not allow_empty:
        raise ValueError("请提供正文或附件")
    if not sources:
        yield payload
        return
    # Concurrent attempts with the same message key own independent drafts.
    payload["draft"] = uuid4().hex
    draft = Path(root) / (".draft-" + payload["draft"])
    draft.mkdir(parents=True, exist_ok=False)
    try:
        for index, (name, _, source) in enumerate(sources):
            target = draft / slot(index, name)
            if isinstance(source, Path):
                if not source.is_file():
                    raise ValueError(f"需要可读的普通文件：{source}")
                shutil.copyfile(source, target)
            else:
                with target.open("xb") as output:
                    shutil.copyfileobj(source, output, length=1024 * 1024)
        yield payload
    finally:
        if draft.exists():
            shutil.rmtree(draft)


def inspect_bundle(directory, files):
    try:
        if directory.resolve(strict=True) != directory or not directory.is_dir():
            raise Fault(400, "无效的草稿目录")
        slots = [slot(i, item["name"]) for i, item in enumerate(files)]
        if {p.name for p in directory.iterdir()} != set(slots):
            raise Fault(400, "草稿文件与消息清单不一致")
        attachments = []
        for item, disk_name in zip(files, slots):
            path = directory / disk_name
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or path.resolve() != path:
                raise Fault(400, "草稿只接受普通文件")
            mime = mimetypes.guess_type(item["name"])[0] or "application/octet-stream"
            if item["as_text"] and not mime.startswith("text/"):
                mime = "text/plain"
            family = mime.split("/")[0]
            attachments.append(dict(**item, mime=mime, size=info.st_size,
                                    kind=family if family in ("text", "image") else "file", slot=disk_name))
        return attachments
    except FileNotFoundError as error:
        raise Fault(400, "草稿文件尚未准备完毕") from error
