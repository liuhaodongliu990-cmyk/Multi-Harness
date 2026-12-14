"""Workspace routing and the lifetime of a local, foreground message listener."""

import asyncio
import os
import sqlite3
import subprocess
import sys
import time
from contextlib import closing, suppress
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlencode

import psutil
from aiohttp import ClientError, WSServerHandshakeError

from . import DEFAULT_DATABASE, DEFAULT_PORT, HOST, MAX_ID, PAGE_SIZE, Fault, project_name, tool_name, url_host
from .client import client_host, connect, endpoint, output, request, run_session
from .workspace import instance_identity, workspace_ancestors, workspace_location


def open_runtime():
    # Local controls survive CLI invocations and stay available while serve is offline.
    folder = Path(os.getenv("MULTI_HARNESS_STATE_DIR") or DEFAULT_DATABASE.parent)
    folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(folder / "runtime.sqlite3")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS routes (
            workspace TEXT PRIMARY KEY, project TEXT NOT NULL, port INTEGER NOT NULL, db_path TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS listeners (
            workspace TEXT NOT NULL, instance TEXT NOT NULL, member TEXT NOT NULL,
            project TEXT NOT NULL, port INTEGER NOT NULL, pid INTEGER NOT NULL, born REAL NOT NULL,
            state TEXT NOT NULL, PRIMARY KEY(workspace, instance), UNIQUE(port, project, member)
        );
    """)
    return db


def route_for(db, location):
    ancestors, root = workspace_ancestors(location)
    for folder in ancestors:
        path = os.path.normcase(str(folder))
        row = db.execute("SELECT * FROM routes WHERE workspace=?", (path,)).fetchone()
        if row:
            return path, row
    return os.path.normcase(str(root)), None


def remember(db, info, port):
    # 0.3 and later use <database>.files/<project id> as the stable attachment root.
    archive = Path(info["file_root"]).parent
    if archive.suffix != ".files" or not archive.is_absolute():
        raise ValueError("Multi-Harness 服务返回的附件目录无效")
    workspace = os.path.normcase(info["workspace"])
    db.execute("""INSERT INTO routes VALUES (?,?,?,?)
                  ON CONFLICT(workspace) DO UPDATE SET project=excluded.project,
                  port=excluded.port, db_path=excluded.db_path""",
               (workspace, info["project"], port, str(archive.with_suffix(""))))
    return workspace


def local_servers():
    """Find local CLI servers, including older installations and serve --port 0."""
    for proc in psutil.process_iter(["name"]):
        if not (proc.info["name"] or "").lower().startswith(("python", "multi-harness")):
            continue
        with suppress(psutil.Error, OSError):
            argv = proc.cmdline()
            if "serve" not in argv[1:]:
                continue
            index = argv.index("serve")
            entry = Path(argv[index - 1]).name.lower()
            if entry not in ("multi_harness", "multi_harness.py", "multi-harness", "multi-harness.exe"):
                continue
            options = argv[index + 1:]
            database = DEFAULT_DATABASE
            if "--db" in options and options[-1] != "--db":
                database = Path(options[options.index("--db") + 1])
            for arg in options:
                if arg.startswith("--db="):
                    database = Path(arg.split("=", 1)[1])
            database = database.expanduser()
            if not database.is_absolute():
                database = Path(proc.cwd()) / database
            connections = getattr(proc, "net_connections", None) or proc.connections
            for sock in connections(kind="tcp"):
                if sock.status == psutil.CONN_LISTEN:
                    yield sock.laddr.ip, sock.laddr.port, database.resolve()


def reachable_addresses():
    host = client_host()
    return (host, "::" if ":" in host else "0.0.0.0")


def choose_port(port, route):
    if port is not None:
        return port
    addresses = reachable_addresses()
    servers = {p: db for addr, p, db in local_servers() if addr in addresses}
    if route:
        previous = route["port"]
        database = Path(route["db_path"])
        if servers.get(previous) == database:
            return previous
        matches = [p for p, path in servers.items() if path == database]
        if len(matches) == 1:
            return matches[0]
        if previous in servers or matches:
            raise ValueError("工作区上次使用的服务已变化，请用 --port 确认目标")
        return previous
    if len(servers) > 1:
        raise ValueError(f"发现多个 Multi-Harness 服务 {sorted(servers)}，请用 --port 指定首次接入的端口")
    return next(iter(servers), DEFAULT_PORT)


def online(port):
    # A read beyond the largest possible ID identifies even a 0.3 server without
    # disclosing the workspace to unrelated services using the default port.
    host = url_host(client_host())
    try:
        page = request(port, "GET", f"/messages?recipient=multi-harness-probe&after={MAX_ID}")
    except ConnectionRefusedError:
        return False
    except (ValueError, HTTPException) as exc:
        raise ValueError(f"{host}:{port} 未通过 Multi-Harness 服务检查，请核对端口") from exc
    if page != {"messages": [], "next_after": MAX_ID}:
        raise ValueError(f"{host}:{port} 已被其他服务占用，请核对端口")
    return True


def restore(port, database):
    if client_host() != HOST:
        raise ConnectionError("自定义地址的服务需手动启动，请检查 serve --host 和端口")
    if not database.is_file():
        raise ValueError("找不到原会话数据库，请由负责人先启动 serve 并执行 here create")
    for address, active_port, path in local_servers():
        if path == database:
            if active_port == port and address in reachable_addresses():
                return
            raise ValueError(f"该会话库已在 {url_host(address)}:{active_port} 运行，请核对连接地址和 --port")
    script = Path(__file__).resolve().parents[1] / "multi_harness.py"
    proc = subprocess.Popen(
        [sys.executable, "-B", str(script), "serve", "--port", str(port), "--db", str(database)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=os.name != "nt", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        if online(port):
            return
        if proc.poll() is not None:
            break
        time.sleep(0.1)
    raise ConnectionError(f"未能在 {HOST}:{port} 恢复 Multi-Harness 服务，请检查数据库与端口")


def listeners(db, workspace):
    rows = db.execute("SELECT * FROM listeners").fetchall()
    active = []
    for row in rows:
        try:
            proc = psutil.Process(row["pid"])
            if proc.create_time() == row["born"] and proc.status() != psutil.STATUS_ZOMBIE:
                if row["workspace"] == workspace:
                    active.append(row)
                continue
        except psutil.NoSuchProcess:
            pass
        db.execute("DELETE FROM listeners WHERE pid=? AND born=?", (row["pid"], row["born"]))
    return active


def select_listener(rows, instance, member, port):
    for row in rows:
        if port is not None and row["port"] != port:
            continue
        if member is not None:
            if row["member"] == member:
                return row
        elif row["instance"] == instance:
            return row
    return None


def stop(db, workspace, instance, member, port):
    with db:
        rows = listeners(db, workspace)
        row = select_listener(rows, instance, member, port)
        if not row:
            return {"state": "stopped", "stopped": False, "listening": False,
                    "listeners": [r["member"] for r in rows]}
        owner = (row["pid"], row["born"])
        db.execute("UPDATE listeners SET state='stopping' WHERE pid=? AND born=?", owner)
    deadline = time.monotonic() + 6
    while db.execute("SELECT 1 FROM listeners WHERE pid=? AND born=?", owner).fetchone():
        if time.monotonic() >= deadline:
            raise TimeoutError("已请求停止，监听进程尚未确认退出，请用 here status 查看")
        time.sleep(0.1)
    return {"state": "stopped", "stopped": True, "listening": False, "port": row["port"],
            "workspace": workspace, "project": row["project"], "as": row["member"]}


def status(db, workspace, route, data, port, member):
    with db:
        rows = listeners(db, workspace)
    current = select_listener(rows, data["instance"], member, port)
    state = current["state"] if current else "stopped"
    report = {"workspace": workspace, "port": port, "project": route["project"] if route else None,
              "as": current["member"] if current else member, "state": state, "listening": False,
              "listeners": [r["member"] for r in rows if r["port"] == port and r["state"] == "listening"]}
    if not online(port):
        report.update(service="offline", listeners=[])
        if state == "listening":
            report["state"] = "reconnecting"
        return report
    report["service"] = "online"
    try:
        if not member or not route:
            info = request(port, "POST", "/workspace/resolve", data)
        if member:
            project = route["project"] if route else info["project"]
            info = request(port, "GET", endpoint(project, "members", member))
    except Fault as exc:
        if exc.status not in (403, 404):
            raise
        report.update(state="not_joined", detail=str(exc))
        return report
    report.update(info)
    report["listening"] = state == "listening"
    after = info["acknowledged"]
    incoming = 0
    while True:
        page = request(port, "GET", endpoint(info["project"], "messages", info["as"], after))
        if not page["messages"]:
            break
        incoming += sum(m["sender"] != info["as"] for m in page["messages"])
        after = page["next_after"]
        if len(page["messages"]) < PAGE_SIZE:
            break
    report.update(pending_count=incoming, last_message_id=after)
    return report


async def monitor(db, info, port, pinned):
    owner = (os.getpid(), psutil.Process().create_time())
    after = info["acknowledged"]
    database = Path(info["file_root"]).parent.with_suffix("")
    delay = 1

    def state(value):
        with db:
            db.execute("UPDATE listeners SET state=?,port=? WHERE pid=? AND born=? AND state!='stopping'",
                       (value, port, *owner))
            if value == "listening":
                remember(db, info, port)

    def receive(event):
        nonlocal after, delay
        if event["type"] == "ready":
            if event["file_root"] != info["file_root"]:
                raise ValueError("重连时服务的项目存储目录发生变化，已停止监听")
            state("listening")
            delay = 1
            event.update(port=port, workspace=info["workspace"], state="listening", listening=True)
        if event["type"] == "message":
            after = event["message"]["id"]
        output(event)

    async def stream():
        nonlocal delay, port
        reconnecting = False
        while True:
            try:
                if reconnecting:
                    if not pinned:
                        route = {"port": port, "db_path": database}
                        port = await asyncio.to_thread(choose_port, None, route)
                    if not await asyncio.to_thread(online, port):
                        await asyncio.to_thread(restore, port, database)
                path = endpoint(info["project"], "ws", info["as"], after)
                await connect(port, path, False, listener=receive)
            except (ClientError, OSError) as exc:
                if isinstance(exc, WSServerHandshakeError) and exc.status in (400, 403, 404):
                    raise
                reconnecting = True
                state("reconnecting")
                if delay == 1:
                    output({"type": "reconnecting", "port": port, "after": after, "error": str(exc)})
                await asyncio.sleep(delay)
                delay = min(10, delay * 2)

    task = asyncio.create_task(stream())
    try:
        while not task.done():
            row = db.execute("SELECT state FROM listeners WHERE pid=? AND born=?", owner).fetchone()
            if not row or row["state"] == "stopping":
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
                output({"type": "stopped", "project": info["project"], "as": info["as"]})
                return
            await asyncio.wait({task}, timeout=0.3)
        await task
    finally:
        task.cancel()
        with db:
            db.execute("DELETE FROM listeners WHERE pid=? AND born=?", owner)


def register(db, workspace, args, data, tool):
    """Serialize local starts so parallel invocations cannot replace a live identity."""
    if args.name is not None:
        data["as"] = args.name
    if args.project is not None:
        data["project"] = project_name(args.project)
    data["preferred"] = os.getenv("MULTI_HARNESS_NAME") or tool
    with db:
        db.execute("BEGIN IMMEDIATE")
        rows = listeners(db, workspace)
        active = select_listener(rows, data["instance"], None, None)
        if active:
            if (args.name and args.name != active["member"]) or args.port != active["port"] or (
                    args.project and args.project != active["project"]):
                raise ValueError("本实例已在监听其他身份、项目或端口，请先执行 here stop")
            if args.action == "start":
                output({"type": "already_running", "project": active["project"], "as": active["member"],
                        "port": active["port"], "state": active["state"]})
                return None
        if not active and args.name and select_listener(rows, data["instance"], args.name, args.port):
            raise ValueError("该成员正在另一个实例中监听")
        action = "create" if args.action == "create" else "join"
        info = request(args.port, "POST", f"/workspace/{action}", data)
        workspace = remember(db, info, args.port)
        if args.action == "start":
            db.execute("INSERT INTO listeners VALUES (?,?,?,?,?,?,?,?)",
                       (workspace, data["instance"], info["as"], info["project"], args.port,
                        os.getpid(), psutil.Process().create_time(), "connecting"))
        return info


def run_workspace(args):
    instance, tool = instance_identity()
    data = {**workspace_location(), "instance": instance}
    action = args.action
    pinned = args.port is not None
    name = getattr(args, "name", None)
    if name is not None:
        tool_name(name)
    with closing(open_runtime()) as db:
        workspace, route = route_for(db, data)
        if action == "stop":
            output(stop(db, workspace, instance, name, args.port))
            return
        args.port = choose_port(args.port, route)
        if action == "status":
            output(status(db, workspace, route, data, args.port, name))
            return
        if action in ("start", "dashboard") and not online(args.port):
            database = Path(route["db_path"]) if route and args.port == route["port"] else DEFAULT_DATABASE
            restore(args.port, database)
        if action == "dashboard":
            url = f"http://{url_host(client_host())}:{args.port}/"
            try:
                info = request(args.port, "POST", "/workspace/resolve", data)
                url += "?" + urlencode({"project": info["project"], "as": info["as"]})
            except Fault as exc:
                if exc.status not in (403, 404):
                    raise
                if route:
                    url += "?" + urlencode({"project": route["project"]})
            if args.open:
                import webbrowser
                webbrowser.open(url)
            output({"url": url})
            return
        if action in ("create", "join", "start"):
            info = register(db, workspace, args, data, tool)
            if info is None:
                return
            if action == "start":
                asyncio.run(monitor(db, info, args.port, pinned))
            else:
                output(info)
            return
        info = request(args.port, "POST", "/workspace/resolve", data)
        if action == "members":
            with db:
                remember(db, info, args.port)
            output(info)
            return
    args.project, args.name = info["project"], info["as"]
    run_session(args, info)
