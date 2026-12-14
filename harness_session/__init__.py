"""Local project sessions for Multi-Harness."""

import json
import re
from pathlib import Path

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
DEFAULT_DATABASE = Path.home() / ".multi-harness" / "messages.sqlite3"
MAX_BODY = 64 * 1024
PAGE_SIZE = 100
MAX_ID = 2**63 - 1


def url_host(host):
    return f"[{host}]" if ":" in host else host


class Fault(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def object_data(value):
    if not isinstance(value, dict):
        raise Fault(400, "需要 JSON 对象")
    return value


def tool_name(value, field="as"):
    if not isinstance(value, str) or not re.fullmatch(r"[\w.-]{1,64}", value):
        raise Fault(400, f"{field} 需要 1 到 64 个字符，可用文字、数字、下划线、点和连字符")
    return value


def project_name(value):
    if (not isinstance(value, str) or not 0 < len(value) <= 128 or not value.isprintable()
            or value.strip() != value or value in (".", "..") or "/" in value or "\\" in value):
        raise Fault(400, "项目名需要 1 至 128 个可打印字符，首尾留空、点路径和路径分隔符不可用")
    return value


def cursor(value, maximum=MAX_ID):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,19}", value):
        value = int(value)
    if type(value) is not int or not 0 <= value <= maximum:
        raise Fault(400, f"需要 0 到 {maximum} 之间的整数")
    return value
