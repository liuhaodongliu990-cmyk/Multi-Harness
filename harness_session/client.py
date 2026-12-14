import asyncio
import hashlib
import json
import os
import sys
import tempfile
import threading
from contextlib import ExitStack, closing
from http.client import HTTPConnection
from importlib.resources import files as package_files
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import quote, urlencode

import psutil
from aiohttp import ClientSession, ClientTimeout, WSMsgType

from . import DEFAULT_PORT, HOST, MAX_BODY, Fault, cursor, json_bytes, object_data, tool_name, url_host
from .files import message_key, prepare
from .tasks import STATES


def output(value):
    sys.stdout.buffer.write(json_bytes(value) + b"\n")
    sys.stdout.buffer.flush()


def client_host():
    # The CLI stages attachments on the server's filesystem. Keep it on this machine.
    host = os.getenv("MULTI_HARNESS_CONNECT_HOST") or HOST
    if host == HOST or host.lower() == "localhost":
        return HOST
    address = ip_address(host)
    if address.is_loopback:
        return str(address)
    if not address.is_unspecified:
        for items in psutil.net_if_addrs().values():
            if any(a.address.split("%")[0] == str(address) for a in items):
                return str(address)
    raise ValueError("MULTI_HARNESS_CONNECT_HOST 需要本机的具体 IP 地址")


def request(port, method, path, data=None, wait=0):
    body = json_bytes(data) if data is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    timeout = None if wait is None else wait + 5
    with closing(HTTPConnection(client_host(), port, timeout=timeout)) as conn:
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        result = json.loads(response.read())
        if response.status >= 400:
            reason = result.get("error", response.reason) if isinstance(result, dict) else response.reason
            raise Fault(response.status, f"HTTP {response.status} · {reason}")
        return result


def endpoint(project, action, name, after=None):
    query = {"as": name}
    if after is not None:
        query["after"] = cursor(after)
    return f"/sessions/{quote(project, safe='')}/{action}?{urlencode(query)}"


def stdin_lines(loop, queue):
    # A pending console read must not lock Python's standard streams during shutdown.
    def read():
        try:
            with os.fdopen(os.dup(sys.stdin.fileno()), "rb") as stream:
                for line in stream:
                    loop.call_soon_threadsafe(queue.put_nowait, line)
        except (RuntimeError, OSError):
            return
    threading.Thread(target=read, daemon=True).start()


async def stdin_to_socket(ws, root, pending, closing_requested):
    loop = asyncio.get_running_loop()
    queue = asyncio.Queue()
    stdin_lines(loop, queue)
    while True:
        line = await queue.get()
        try:
            data = object_data(json.loads(line))
            action = data.get("type")
            if action == "close":
                closing_requested.set()
                await ws.close()
                return
            if action == "ack":
                await ws.send_json({"type": "ack", "id": cursor(data.get("id"))})
                continue
            if action != "send":
                raise ValueError("可用帧类型为 send、ack、close")
            key = message_key(data.get("key"))
            with ExitStack() as drafts:
                draft = prepare(root, data.get("text", ""), data.get("text_file"), data.get("files", []),
                                data.get("to"), key=key)
                staging = loop.run_in_executor(None, drafts.enter_context, draft)
                try:
                    payload = await asyncio.shield(staging)
                finally:
                    # Finish staging before cleanup if the peer disconnects during a copy.
                    if not staging.done():
                        await staging
                frame = json_bytes({"type": "send", **payload})
                if len(frame) > MAX_BODY:
                    raise ValueError("消息元数据超过 64 KiB")
                pending[key] = loop.create_future()
                try:
                    await ws.send_str(frame.decode("utf-8"))
                    await pending[key]
                finally:
                    pending.pop(key, None)
        except (OSError, ValueError, RecursionError) as error:
            output({"type": "error", "error": str(error)})


async def connect(port, path, once, *, listener=None):
    timeout = ClientTimeout(total=None, sock_connect=5)
    host = url_host(client_host())
    async with ClientSession(timeout=timeout) as client:
        async with client.ws_connect(f"ws://{host}:{port}{path}", heartbeat=30, compress=0) as ws:
            ready = await ws.receive_json()
            pending = {}
            closing_requested = asyncio.Event()
            outgoing = None
            if listener is not None:
                listener(ready)
            elif not once:
                output(ready)
                outgoing = asyncio.create_task(stdin_to_socket(ws, ready["file_root"], pending, closing_requested))
            try:
                async for frame in ws:
                    if frame.type == WSMsgType.ERROR:
                        raise ConnectionError(f"WebSocket 连接中断：{ws.exception()}")
                    if frame.type != WSMsgType.TEXT:
                        continue
                    event = object_data(json.loads(frame.data))
                    if listener is not None:
                        listener(event)
                    elif not once or event["type"] == "message":
                        output(event)
                    receipt = pending.get(event.get("key"))
                    if receipt is not None and not receipt.done() and event["type"] in ("sent", "error"):
                        receipt.set_result(None)
                    if once and event["type"] == "message":
                        return
                if closing_requested.is_set():
                    await outgoing
                elif listener is not None or once or ws.close_code not in (1000, 1001):
                    raise ConnectionError("WebSocket 已断开，可重新 connect 续读")
            finally:
                if outgoing:
                    outgoing.cancel()
                    await asyncio.gather(outgoing, return_exceptions=True)


def add_options(command, *, discover=False):
    default = None if discover else DEFAULT_PORT
    help_text = "服务端口，也可设置 MULTI_HARNESS_PORT。"
    help_text += "省略时优先使用工作区记录并自动发现本机服务" if discover else "默认 8765"
    command.add_argument("--port", type=int, default=os.getenv("MULTI_HARNESS_PORT", default), help=help_text)


def add_identity(command, *, use_env=True):
    command.add_argument("--as", dest="name", default=os.getenv("MULTI_HARNESS_NAME") if use_env else None,
                         help="成员名，也可设置 MULTI_HARNESS_NAME")


def add_attachments(command):
    command.add_argument("--text-file", help="正文文件，- 表示从标准输入一直读到 EOF")
    command.add_argument("--file", action="append", default=[], help="本地附件，可重复使用")
    command.add_argument("--key", help="重试同一次投递时复用的 32 位十六进制消息标识")


def add_tasks(actions, bound):
    commands = actions.add_parser("task", help="派单、领取、执行、交付、返工和验收").add_subparsers(
        dest="operation", required=True)
    for name, description in [
        ("list", "查看任务列表"), ("show", "查看任务、历次交付和验收记录"),
        ("create", "指定助手或分配给在线空闲助手"), ("claim", "领取派单或返工"),
        ("begin", "开始执行"), ("submit", "交付成果"), ("rework", "要求修改"),
        ("accept", "验收完成"), ("comment", "在任务内留言"),
    ]:
        command = commands.add_parser(name, help=description)
        add_options(command, discover=bound)
        if not bound:
            add_identity(command)
        if name == "list":
            command.add_argument("--state", choices=STATES, help="按状态筛选")
            command.add_argument("--mine", action="store_true", help="只看分给我的任务")
            continue
        if name == "create":
            command.add_argument("title", help="任务标题")
            selection = command.add_mutually_exclusive_group(required=True)
            selection.add_argument("--to", help="接单成员名")
            selection.add_argument("--auto", action="store_true", help="选择在线空闲的助手")
            command.add_argument("--description", dest="text", default="", help="任务范围和验收条件")
        else:
            command.add_argument("id", type=int, help="派单消息 ID")
            if name == "show":
                continue
            command.add_argument("text", nargs="?", default="", help="补充说明")
            command.add_argument("--expected", type=int, help="仅当最新消息 ID 与此值相同时操作")
        add_attachments(command)


def add_actions(parent, *, bound):
    actions = parent.add_subparsers(dest="action", required=True)
    if bound:
        dashboard = actions.add_parser("dashboard", help="显示本项目的本机控制台地址")
        add_options(dashboard, discover=True)
        dashboard.add_argument("--open", action="store_true", help="在浏览器打开控制台")
        start = actions.add_parser("start", help="加入当前项目并持续监听，断线自动重连")
        add_options(start, discover=True)
        add_identity(start, use_env=False)
        start.add_argument("--project", help="首次关联已有项目时指定项目名")
        for name, help_text in [("status", "查看服务、成员、监听与待处理消息"), ("stop", "停止当前项目的监听")]:
            action = actions.add_parser(name, help=help_text)
            add_options(action, discover=True)
            action.add_argument("--as", dest="name", help="从其他终端指定本工作区中的成员名")
    add_tasks(actions, bound)
    for name, help_text in [
        ("create", "创建项目并担任 master"), ("join", "以成员身份加入项目"),
        ("members", "查看负责人和成员"), ("handoff", "向已有成员交接 master"),
        ("send", "发送文字或文件"), ("read", "读取一页历史"), ("ack", "保存已处理进度"),
        ("connect", "通过双向 WebSocket 接入会话"),
    ]:
        action = actions.add_parser(name, help=help_text)
        add_options(action, discover=bound)
        if not bound or name in ("create", "join"):
            add_identity(action, use_env=not bound)
        if bound and name in ("create", "join"):
            action.add_argument("--project", help="首次绑定时指定项目，默认为工作区根目录的名字")
        if name == "handoff":
            action.add_argument("target", help="接任 master 的成员")
        if name == "ack":
            action.add_argument("id", type=int, help="已处理至此 ID")
        if name == "send":
            action.add_argument("text", nargs="?", default="", help="可选正文或附件说明")
            action.add_argument("--to", help="指定收件成员，省略时发送给整个项目")
            add_attachments(action)
        if name in ("read", "connect"):
            action.add_argument("--after", type=int, help="从此 ID 之后读取，默认从已确认的位置继续")
        if name == "connect":
            action.add_argument("--once", action="store_true", help="等到一条消息后退出")


def add_sessions(commands):
    here = commands.add_parser("here", help="在当前工作区以本实例记住的成员身份协作")
    add_actions(here, bound=True)
    session = commands.add_parser("session", help="显式指定项目和成员身份")
    session.add_argument("project", help="所有参与者使用同一个项目名")
    add_actions(session, bound=False)
    install = commands.add_parser("install-skill", help="给工作目录安装 Multi-Harness 技能")
    install.add_argument("--dir", type=Path, default=Path.cwd(), help="目标项目的根目录")


def install_skill(directory):
    source = package_files("harness_session").joinpath("skills", "multi-harness", "SKILL.md").read_bytes()
    target = directory.resolve() / ".agents" / "skills" / "multi-harness" / "SKILL.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("xb") as stream:
            stream.write(source)
    except FileExistsError:
        current = target.read_bytes().replace(b"\r\n", b"\n")
        if current != source.replace(b"\r\n", b"\n"):
            # Older packages lack installation manifests. Only replace known stock copies.
            if hashlib.sha256(current).hexdigest() not in {
                "f4f29b64da479c6203266a6a68cc6f68b28579d7cda282f8a7d0f1519e19d5be",
                "f85e8db61d439747324ca8b30d4a9535e396748bff1bf0092bdfd5846ad3a017",
                "a47ed872fee87abaa13283eae185ca24c8dc1e5bf8bc8cf9f5403d926797d479",
            }:
                raise ValueError(f"已有不同版本的技能，请先对照并保留自定义修改：{target}")
            with tempfile.TemporaryDirectory(dir=target.parent) as staging:
                replacement = Path(staging) / "SKILL.md"
                replacement.write_bytes(source)
                replacement.replace(target)
    return {"path": str(target)}


def run_session(args, info=None):
    tool_name(args.name)
    route = {"send": "messages", "read": "messages", "connect": "ws", "task": "tasks"}.get(args.action, args.action)
    path = endpoint(args.project, route, args.name, getattr(args, "after", None))
    if args.action == "connect":
        asyncio.run(connect(args.port, path, args.once))
        return
    if args.action == "task" and args.operation in ("list", "show"):
        filters = {}
        if args.operation == "show":
            filters["id"] = cursor(args.id)
        else:
            if args.state:
                filters["state"] = args.state
            if args.mine:
                filters["mine"] = 1
        result = request(args.port, "GET", path + "&" + urlencode(filters))
    elif args.action in ("send", "task"):
        if info is None:
            info = request(args.port, "GET", endpoint(args.project, "members", args.name))
        with prepare(info["file_root"], args.text, args.text_file, args.file, getattr(args, "to", None),
                     stdin=sys.stdin.buffer, key=args.key, allow_empty=args.action == "task") as data:
            if args.action == "task":
                data["task"] = {"action": args.operation}
                if args.operation == "create":
                    data["task"].update(title=args.title, auto=args.auto)
                else:
                    data["task"]["id"] = cursor(args.id)
                    if args.expected is not None:
                        data["task"]["expected"] = cursor(args.expected)
            result = request(args.port, "POST", path, data, wait=None)
    elif args.action in ("members", "read"):
        result = request(args.port, "GET", path)
    else:
        data = {}
        if args.action == "handoff":
            data["to"] = args.target
        elif args.action == "ack":
            data["id"] = args.id
        result = request(args.port, "POST", path, data)
    output(result)
