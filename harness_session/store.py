"""SQLite is the source of truth for membership, messages and acknowledgements."""

import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import Fault, PAGE_SIZE, cursor, project_name, tool_name
from .files import descriptors, inspect_bundle, message_key
from .tasks import TaskBoard, request_hash
from .workspace import workspace_ancestors


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Store:
    def __init__(self, database):
        self.path = Path(database).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT, sender TEXT NOT NULL, recipient TEXT NOT NULL,
                text TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS inbox ON messages(recipient, id);
            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, master TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS members (
                project INTEGER NOT NULL REFERENCES projects, name TEXT NOT NULL,
                acknowledged INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(project, name)
            );
            CREATE TABLE IF NOT EXISTS workspace_bindings (
                path TEXT PRIMARY KEY, project INTEGER NOT NULL REFERENCES projects
            );
            CREATE TABLE IF NOT EXISTS member_instances (
                project INTEGER NOT NULL, instance TEXT NOT NULL, member TEXT NOT NULL,
                PRIMARY KEY(project, instance), FOREIGN KEY(project, member) REFERENCES members(project, name)
            );
            CREATE TABLE IF NOT EXISTS project_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT, project INTEGER NOT NULL REFERENCES projects,
                key TEXT NOT NULL, sender TEXT NOT NULL, role TEXT NOT NULL, recipient TEXT,
                text TEXT NOT NULL, files TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(project, key)
            );
            CREATE INDEX IF NOT EXISTS project_history ON project_messages(project, id);
        """)
        self.tasks = TaskBoard(self)

    def legacy_send(self, data):
        sender = tool_name(data.get("sender"), "sender")
        recipient = tool_name(data.get("recipient"), "recipient")
        text = data.get("text")
        if not isinstance(text, str) or not text.strip():
            raise Fault(400, "text 需要是非空白字符串")
        with self.db:
            row = self.db.execute("INSERT INTO messages(sender, recipient, text, created_at) VALUES (?,?,?,?)",
                                  (sender, recipient, text, now()))
            return dict(self.db.execute("SELECT * FROM messages WHERE id=?", (row.lastrowid,)).fetchone())

    def legacy_read(self, recipient, after):
        rows = self.db.execute("SELECT * FROM messages WHERE recipient=? AND id>? ORDER BY id LIMIT ?",
                               (recipient, after, PAGE_SIZE))
        return [dict(row) for row in rows]

    def project(self, name):
        row = self.db.execute("SELECT * FROM projects WHERE name=?", (name,)).fetchone()
        if row is None:
            raise Fault(404, "项目尚未创建，请由 master 先执行 create")
        return row

    def member(self, project, name):
        row = self.db.execute("SELECT * FROM members WHERE project=? AND name=?", (project["id"], name)).fetchone()
        if row is None:
            raise Fault(403, f"{name} 尚未加入项目 {project['name']}")
        return row

    def root(self, project):
        return self.path.parent / (self.path.name + ".files") / str(project["id"])

    def info(self, project, actor):
        member = self.member(project, actor)
        names = self.db.execute("SELECT name FROM members WHERE project=? ORDER BY name", (project["id"],))
        master = project["master"]
        return {"project": project["name"], "master": master, "as": actor,
                "role": "master" if actor == master else "helper", "acknowledged": member["acknowledged"],
                "file_root": str(self.root(project)),
                "members": [{"name": name, "role": "master" if name == master else "helper"} for name, in names]}

    def _admit(self, name, actor, create):
        if create:
            self.db.execute("INSERT INTO projects(name, master) VALUES (?,?) ON CONFLICT(name) DO NOTHING",
                            (name, actor))
        project = self.project(name)
        if create and project["master"] != actor:
            raise Fault(409, f"项目已有 master：{project['master']}")
        self.db.execute("INSERT OR IGNORE INTO members(project, name) VALUES (?,?)", (project["id"], actor))
        return project

    def admit(self, name, actor, create):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            project = self._admit(name, actor, create)
        return self.info(project, actor)

    def _available_member(self, name, tool):
        rows = self.db.execute("""SELECT m.name FROM members AS m JOIN projects AS p ON p.id=m.project
                                  WHERE p.name=?""", (name,))
        used = {member for member, in rows}
        actor = tool
        index = 1
        while actor in used:
            index += 1
            suffix = f"-{index}"
            actor = tool[:64 - len(suffix)] + suffix
        return actor

    def workspace(self, action, data):
        if action not in ("create", "join", "resolve"):
            raise Fault(404, "未知的工作区操作")
        instance = data.get("instance")
        if not isinstance(instance, str) or not re.fullmatch("[0-9a-f]{64}", instance):
            raise Fault(400, "需要有效的工具实例标识")
        candidates, root = workspace_ancestors(data)
        requested = project_name(data["project"]) if "project" in data else None
        explicit = tool_name(data["as"]) if "as" in data else None
        with self.db:
            # Bind the directory, reserve the member name and register membership together.
            self.db.execute("BEGIN" if action == "resolve" else "BEGIN IMMEDIATE")
            binding = None
            for directory in candidates:
                binding = self.db.execute("""
                    SELECT p.name FROM workspace_bindings AS w JOIN projects AS p ON p.id=w.project
                    WHERE w.path=?
                """, (os.path.normcase(str(directory)),)).fetchone()
                if binding:
                    root = directory
                    break
            if not binding and action == "resolve":
                raise Fault(404, "当前工作区尚未绑定，请由负责人执行 here create，或使用 here join 加入已有项目")
            if binding and requested is not None and requested != binding["name"]:
                raise Fault(409, f"当前工作区已绑定项目 {binding['name']}")
            name = binding["name"] if binding else project_name(requested or root.name)
            saved = self.db.execute("""
                SELECT i.member FROM member_instances AS i JOIN projects AS p ON p.id=i.project
                WHERE p.name=? AND i.instance=?
            """, (name, instance)).fetchone()
            if action == "resolve":
                if not saved:
                    raise Fault(403, "此工具实例尚未加入，请先执行 here join")
                return dict(workspace=str(root), **self.info(self.project(name), saved["member"]))

            actor = explicit or (saved["member"] if saved else None)
            if actor is None:
                preferred = data.get("preferred")
                if preferred is None:
                    raise Fault(400, "首次接入请用 --as 指定本实例的成员名")
                actor = self._available_member(name, tool_name(preferred, "preferred"))
            project = self._admit(name, actor, create=action == "create")
            self.db.execute("INSERT OR IGNORE INTO workspace_bindings(path, project) VALUES (?,?)",
                            (os.path.normcase(str(root)), project["id"]))
            self.db.execute("""
                INSERT INTO member_instances(project, instance, member) VALUES (?,?,?)
                ON CONFLICT(project, instance) DO UPDATE SET member=excluded.member
            """, (project["id"], instance, actor))
            return dict(workspace=str(root), **self.info(project, actor))

    def handoff(self, name, actor, target):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            project = self.project(name)
            if project["master"] != actor:
                raise Fault(403, "只有当前 master 可以交接")
            self.member(project, target)
            self.db.execute("UPDATE projects SET master=? WHERE id=?", (target, project["id"]))
        return self.info(self.project(name), actor)

    def event(self, project, row):
        attachments = []
        for item in json.loads(row["files"]):
            disk_name = item.pop("slot")
            item.pop("as_text")
            attachments.append(dict(**item, path=str(self.root(project) / row["key"] / disk_name)))
        result = {"id": row["id"], "key": row["key"], "project": project["name"], "sender": row["sender"],
                  "role": row["role"], "to": row["recipient"], "text": row["text"],
                  "attachments": attachments, "created_at": row["created_at"]}
        task = self.tasks.event(row["id"])
        if task:
            result["task"] = task
        return result

    def publish(self, name, actor, data, online=()):
        key = message_key(data.get("key"))
        draft_id = message_key(data["draft"]) if "draft" in data else key
        target = data.get("to")
        if target is not None:
            tool_name(target, "to")
        text = data.get("text", "")
        files = descriptors(data.get("files", []))
        task = data.get("task")
        if not isinstance(text, str) or not (text.strip() or files or task):
            raise Fault(400, "消息需要正文或附件")
        fingerprint = request_hash(task, target, text, files) if task is not None else None
        moved = False
        try:
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                project = self.project(name)
                self.member(project, actor)
                if target is not None:
                    self.member(project, target)
                select = "SELECT * FROM project_messages WHERE project=? AND key=?"
                identity = (project["id"], key)
                existing = self.db.execute(select, identity).fetchone()
                if existing:
                    linked = self.db.execute("SELECT request_hash FROM task_events WHERE message_id=?",
                                             (existing["id"],)).fetchone()
                    if fingerprint is not None or (linked and linked["request_hash"]):
                        if not linked or linked["request_hash"] != fingerprint or actor != existing["sender"]:
                            raise Fault(409, "此 key 已用于其他任务操作")
                        return self.event(project, existing)
                    original_files = descriptors(json.loads(existing["files"]))
                    original = (existing["sender"], existing["recipient"], existing["text"], original_files)
                    if (actor, target, text, files) != original:
                        raise Fault(409, "此 key 已用于其他消息")
                    return self.event(project, existing)
                if task is not None:
                    task_id, state, target, title, text = self.tasks.plan(
                        project, actor, task, target, text, files, online)
                attachments = []
                if files:
                    root = self.root(project)
                    draft, archive = root / (".draft-" + draft_id), root / key
                    if archive.exists():
                        # Recovery if the process stopped between rename and SQLite commit.
                        attachments = inspect_bundle(archive, files)
                    else:
                        attachments = inspect_bundle(draft, files)
                        draft.rename(archive)
                        moved = True
                self.db.execute("""
                    INSERT INTO project_messages(project, key, sender, role, recipient, text, files, created_at)
                    VALUES (?,?,?,?,?,?,?,?)
                """, (*identity, actor, "master" if actor == project["master"] else "helper",
                      target, text, json.dumps(attachments), now()))
                row = self.db.execute(select, identity).fetchone()
                if task is not None:
                    self.tasks.record(row, task["action"], task_id, state, target, title, fingerprint)
        except BaseException:
            if moved:
                archive.rename(draft)
            raise
        return self.event(project, row)

    def attachment(self, project, actor, message_id, index):
        self.member(project, actor)
        row = self.db.execute("SELECT * FROM project_messages WHERE id=? AND project=?",
                              (message_id, project["id"])).fetchone()
        if not row:
            raise Fault(404, "消息不存在")
        if row["recipient"] and actor not in (row["sender"], row["recipient"]):
            task = self.tasks.event(message_id)
            if not task or not self.tasks.list(project, actor, task_id=task["id"]):
                raise Fault(403, "附件对当前成员不可见")
        items = self.event(project, row)["attachments"]
        if index >= len(items):
            raise Fault(404, "附件不存在")
        item = items[index]
        path = Path(item["path"])
        if not path.is_file() or path.resolve() != path or path.parent.parent != self.root(project):
            raise Fault(404, "附件已不可用")
        return item

    def history(self, project, actor, after):
        rows = self.db.execute("""
            SELECT * FROM project_messages WHERE project=? AND id>?
            AND (recipient IS NULL OR recipient=? OR sender=?) ORDER BY id LIMIT ?
        """, (project["id"], after, actor, actor, PAGE_SIZE))
        return [self.event(project, row) for row in rows]

    def acknowledge(self, project, actor, value):
        message_id = cursor(value)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            member = self.member(project, actor)
            if message_id > member["acknowledged"]:
                visible = self.db.execute("""
                    SELECT 1 FROM project_messages WHERE project=? AND id=?
                    AND (recipient IS NULL OR recipient=? OR sender=?)
                """, (project["id"], message_id, actor, actor)).fetchone()
                if not visible:
                    raise Fault(400, "只能确认当前成员可见的项目消息")
                self.db.execute("UPDATE members SET acknowledged=? WHERE project=? AND name=?",
                                (message_id, project["id"], actor))
        return {"acknowledged": max(message_id, member["acknowledged"])}
