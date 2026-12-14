"""Bundled console assets, change notifications, and attachment transfer."""

import asyncio
import json
import shutil
from importlib.resources import files
from urllib.parse import quote, unquote
from uuid import uuid4

from aiohttp import web

from . import MAX_BODY, Fault, object_data
from .files import descriptors, slot

SERVICE = web.AppKey("multi-harness", object)


async def asset(request):
    name = request.match_info.get("asset", "index.html")
    types = {"index.html": "text/html", "app.css": "text/css", "app.js": "text/javascript",
             "studio.js": "text/javascript"}
    if name not in types:
        raise Fault(404, "资源不存在")
    raw = files("harness_session").joinpath("web", name).read_bytes()
    # CSP host sources cannot contain a bracketed IPv6 literal. Keep 'self' for that case.
    websocket = "" if request.host.startswith("[") else f" ws://{request.host}"
    return web.Response(body=raw, content_type=types[name], charset="utf-8", headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": f"default-src 'self'; connect-src 'self'{websocket}; "
                                   "img-src 'self' blob:; object-src 'none'; "
                                   "base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
    })


async def projects(request):
    service = request.app[SERVICE]
    store = service.store
    items = []
    for project in store.db.execute("SELECT * FROM projects ORDER BY name COLLATE NOCASE"):
        members = store.tasks.members(project, service.online(project))
        items.append({"name": project["name"], "master": project["master"], "members": members})
    return web.json_response({"projects": items}, headers={"Cache-Control": "no-store"})


async def updates(request):
    service = request.app[SERVICE]
    response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-store"})
    await response.prepare(request)
    signal = b"data: refresh\n\n"
    while True:
        changed = service.changed
        await response.write(signal)
        try:
            await asyncio.wait_for(changed.wait(), timeout=20)
            signal = b"data: refresh\n\n"
        except asyncio.TimeoutError:
            signal = b": keepalive\n\n"


async def upload(request, service, name, actor, task_required):
    if request.headers.get("X-Multi-Harness") != "console":
        raise Fault(403, "上传需从本机控制台发起")
    store = service.store
    project = store.project(name)
    store.member(project, actor)
    reader = await request.multipart()
    metadata = await reader.next()
    if not metadata or metadata.name != "payload":
        raise Fault(400, "缺少消息元数据")
    raw = bytearray()
    while chunk := await metadata.read_chunk():
        raw.extend(chunk)
        if len(raw) > MAX_BODY:
            raise Fault(413, "消息过长，请改为附件")
    data = object_data(json.loads(raw.decode("utf-8")))
    if task_required:
        object_data(data.get("task"))
    data["files"] = []
    data["draft"] = uuid4().hex
    draft = store.root(project) / (".draft-" + data["draft"])
    draft.mkdir(parents=True)
    try:
        async for part in reader:
            if part.name != "file" or not part.filename:
                raise Fault(400, "附件缺少文件名")
            descriptor = descriptors([{"name": unquote(part.filename)}])[0]
            path = draft / slot(len(data["files"]), descriptor["name"])
            data["files"].append(descriptor)
            with path.open("xb") as stream:
                while chunk := await part.read_chunk(256 * 1024):
                    stream.write(chunk)
        return store.publish(name, actor, data, service.online(project))
    finally:
        if draft.exists():
            shutil.rmtree(draft)


def download(item):
    disposition = "attachment; filename*=UTF-8''" + quote(item["name"], safe="")
    return web.FileResponse(item["path"], headers={
        "Content-Disposition": disposition, "Content-Type": "application/octet-stream",
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
    })
