import asyncio
import json
import logging
import socket
import sqlite3
import sys
from collections import Counter
from contextlib import closing, suppress
from ipaddress import ip_address

from aiohttp import WSMsgType, web

from . import HOST, MAX_BODY, Fault, cursor, object_data, project_name, tool_name, url_host
from . import console
from .store import Store


async def body(request):
    if request.content_type != "application/json":
        raise Fault(415, "请使用 application/json")
    if request.path == "/messages" and request.content_length is None:
        raise Fault(411, "缺少 Content-Length")
    if request.content_length is not None and request.content_length > MAX_BODY:
        raise Fault(413, "消息元数据超过 64 KiB，请把长正文作为文件发送")
    data = await request.read()
    if len(data) > MAX_BODY:
        raise Fault(413, "消息元数据超过 64 KiB")
    return object_data(json.loads(data.decode("utf-8")))


@web.middleware
async def local_api(request, handler):
    try:
        # A wildcard listener still has a concrete destination IP on each accepted connection.
        address, port = request.transport.get_extra_info("sockname")[:2]
        names = {url_host(address)}
        if ip_address(address).is_loopback:
            names.add("localhost")
        hosts = {f"{host}:{port}" for host in names}
        if port == 80:
            hosts.update(names)
        origin = request.headers.get("Origin")
        if request.host.lower() not in hosts or (origin and origin.lower() != "http://" + request.host.lower()):
            raise Fault(403, "请通过服务器实际 IP 和端口访问，并使用同源页面")
        return await handler(request)
    except Fault as error:
        status, message = error.status, str(error)
    except (ValueError, RecursionError) as error:
        status, message = 400, str(error)
    except web.HTTPException as error:
        status, message = error.status, error.reason
    except (OSError, sqlite3.Error):
        logging.exception("Local storage error")
        status, message = 500, "读写本地消息存储失败"
    return web.json_response({"error": message}, status=status)


def page(messages, after):
    return {"messages": messages, "next_after": messages[-1]["id"] if messages else after}


class Service:
    def __init__(self, store):
        self.store = store
        self.changed = asyncio.Event()
        self.sockets = {}

    def online(self, project):
        return {actor for ws, (project_id, actor) in self.sockets.items()
                if project_id == project["id"] and not ws.closed}

    def overview(self, info):
        project = self.store.project(info["project"])
        info["members"] = self.store.tasks.members(project, self.online(project))
        tasks = self.store.tasks.list(project, info["as"])
        info["task_counts"] = dict(Counter(t["state"] for t in tasks))
        info["open_tasks"] = [t for t in tasks if t["state"] != "accepted"][:20]
        return info

    def wake(self):
        self.changed.set()
        self.changed = asyncio.Event()

    async def legacy(self, request):
        if request.method == "POST":
            result = self.store.legacy_send(await body(request))
            self.wake()
            return web.json_response(result, status=201)
        recipient = tool_name(request.query.get("recipient"), "recipient")
        after = cursor(request.query.get("after", "0"))
        wait = cursor(request.query.get("wait", "0"), 60)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait
        while True:
            messages = self.store.legacy_read(recipient, after)
            remaining = deadline - loop.time()
            if messages or remaining <= 0:
                return web.json_response(page(messages, after), headers={"Cache-Control": "no-store"})
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self.changed.wait(), remaining)

    async def workspace(self, request):
        action = request.match_info["action"]
        result = self.store.workspace(action, await body(request))
        if action in ("create", "join"):
            self.wake()
        return web.json_response(self.overview(result))

    async def session(self, request):
        name = project_name(request.match_info["project"])
        actor = tool_name(request.query.get("as"))
        action = request.match_info["action"]
        if request.method == "POST":
            if action in ("messages", "tasks"):
                if request.content_type == "multipart/form-data":
                    result = await console.upload(request, self, name, actor, action == "tasks")
                else:
                    data = await body(request)
                    if action == "tasks":
                        object_data(data.get("task"))
                    result = self.store.publish(name, actor, data, self.online(self.store.project(name)))
                self.wake()
                return web.json_response(result, status=201)
            data = await body(request)
            if action in ("create", "join"):
                result = self.store.admit(name, actor, create=action == "create")
                self.wake()
            elif action == "handoff":
                result = self.store.handoff(name, actor, tool_name(data.get("to"), "to"))
                self.wake()
            elif action == "ack":
                result = self.store.acknowledge(self.store.project(name), actor, data.get("id"))
                self.wake()
            else:
                raise Fault(404, "未知的项目操作")
            return web.json_response(result)
        project = self.store.project(name)
        member = self.store.member(project, actor)
        if action == "members":
            return web.json_response(self.overview(self.store.info(project, actor)))
        if action == "tasks":
            if "id" in request.query:
                result = self.store.tasks.detail(project, actor, cursor(request.query["id"]))
            else:
                result = {"tasks": self.store.tasks.list(project, actor, state=request.query.get("state"),
                                                         mine=request.query.get("mine") == "1")}
            return web.json_response(result, headers={"Cache-Control": "no-store"})
        if action == "attachment":
            item = self.store.attachment(project, actor, cursor(request.query.get("message")),
                                         cursor(request.query.get("index")))
            return console.download(item)
        after = cursor(request.query.get("after", member["acknowledged"]))
        if action == "messages":
            return web.json_response(page(self.store.history(project, actor, after), after),
                                     headers={"Cache-Control": "no-store"})
        if action == "ws":
            return await self.websocket(request, project, actor, after)
        raise Fault(404, "未知的项目操作")

    async def push(self, ws, project, actor, after):
        master = project["master"]
        try:
            while not ws.closed:
                # Take the wake event before querying so replay and live delivery have no gap.
                changed = self.changed
                current = self.store.project(project["name"])["master"]
                if current != master:
                    master = current
                    await ws.send_json({"type": "master_changed", "master": master,
                                        "role": "master" if master == actor else "helper"})
                batch = self.store.history(project, actor, after)
                if not batch:
                    await changed.wait()
                for message in batch:
                    await ws.send_json({"type": "message", "message": message})
                    after = message["id"]
        except (ConnectionError, sqlite3.Error, OSError):
            await ws.close(code=1011, message=b"reconnect to resume")

    async def websocket(self, request, project, actor, after):
        ws = web.WebSocketResponse(heartbeat=30, max_msg_size=MAX_BODY, compress=False)
        await ws.prepare(request)
        self.sockets[ws] = (project["id"], actor)
        self.wake()
        feed = None
        try:
            info = self.store.info(project, actor)
            await ws.send_json({"type": "ready", **info, "after": after})
            feed = asyncio.create_task(self.push(ws, project, actor, after))
            async for frame in ws:
                if frame.type == WSMsgType.ERROR:
                    break
                response = {}
                try:
                    if frame.type != WSMsgType.TEXT:
                        raise Fault(400, "请发送 JSON 文本帧，附件通过本地草稿传递")
                    data = object_data(json.loads(frame.data))
                    if isinstance(data.get("key"), str):
                        response["key"] = data["key"]
                    if data.get("type") == "send":
                        message = self.store.publish(project["name"], actor, data, self.online(project))
                        response.update(type="sent", id=message["id"], key=message["key"])
                        self.wake()
                    elif data.get("type") == "ack":
                        response.update(type="acked", **self.store.acknowledge(project, actor, data.get("id")))
                        self.wake()
                    else:
                        raise Fault(400, "未知帧类型，可用 send 或 ack")
                except (ValueError, RecursionError) as error:
                    response.update(type="error", status=getattr(error, "status", 400), error=str(error))
                except (OSError, sqlite3.Error):
                    logging.exception("WebSocket storage error")
                    response.update(type="error", status=500, error="读写本地消息存储失败")
                await ws.send_json(response)
        finally:
            self.sockets.pop(ws, None)
            self.wake()
            if feed:
                feed.cancel()
                await asyncio.gather(feed, return_exceptions=True)
        return ws

    async def shutdown(self, app):
        await asyncio.gather(*(ws.close(code=1001) for ws in list(self.sockets)))


def serve(port, database, host=HOST):
    address = ip_address(HOST if host.lower() == "localhost" else host)
    family = socket.AF_INET6 if address.version == 6 else socket.AF_INET
    with socket.create_server((str(address), port), family=family) as sock:
        store = Store(database)
        with closing(store.db):
            service = Service(store)
            app = web.Application(middlewares=[local_api], client_max_size=MAX_BODY + 1)
            app[console.SERVICE] = service
            app.router.add_get("/", console.asset)
            app.router.add_get("/assets/{asset}", console.asset)
            app.router.add_get("/api/projects", console.projects)
            app.router.add_get("/api/updates", console.updates)
            app.router.add_post("/workspace/{action}", service.workspace)
            for method in ("GET", "POST"):
                app.router.add_route(method, "/messages", service.legacy)
                app.router.add_route(method, "/sessions/{project}/{action}", service.session)
            app.on_shutdown.append(service.shutdown)
            bound, port = sock.getsockname()[:2]
            warning = "" if address.is_loopback else "  警告：未启用身份验证，仅在可信网络通过实际 IP 访问。"
            print(f"Multi-Harness http://{url_host(bound)}:{port}  {store.path}{warning}", file=sys.stderr, flush=True)
            web.run_app(app, sock=sock, print=None, access_log=None, handler_cancellation=True)
