"""A task is rooted at its dispatch message. State changes share the message transaction."""

import hashlib
import json
import re
from contextlib import suppress

from . import Fault, cursor, object_data


STATES = ("assigned", "claimed", "in_progress", "submitted", "changes_requested", "accepted")
TRANSITIONS = {
    "claim": (("assigned", "changes_requested"), "claimed", "已领取任务 #{}"),
    "begin": (("claimed",), "in_progress", "开始执行任务 #{}"),
    "submit": (("claimed", "in_progress"), "submitted", "任务 #{} 已交付"),
    "rework": (("submitted",), "changes_requested", "请求返工 #{}"),
    "accept": (("submitted",), "accepted", "已验收任务 #{}"),
}
REVIEW_ACTIONS = ("accept", "rework")


def request_hash(task, recipient, text, files):
    raw = json.dumps([task, recipient, text, files], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


class TaskBoard:
    def __init__(self, store):
        self.store = store
        self.db = store.db
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY REFERENCES project_messages(id),
                project INTEGER NOT NULL REFERENCES projects, title TEXT NOT NULL,
                assignee TEXT NOT NULL, state TEXT NOT NULL,
                latest_id INTEGER NOT NULL REFERENCES project_messages(id),
                submission_id INTEGER REFERENCES project_messages(id),
                reworks INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS project_tasks ON tasks(project, latest_id);
            CREATE TABLE IF NOT EXISTS task_events (
                message_id INTEGER PRIMARY KEY REFERENCES project_messages(id),
                task_id INTEGER NOT NULL REFERENCES tasks, action TEXT NOT NULL,
                state TEXT NOT NULL, request_hash TEXT
            );
            CREATE INDEX IF NOT EXISTS task_timeline ON task_events(task_id, message_id);
            CREATE INDEX IF NOT EXISTS task_history ON task_events(task_id);
            CREATE TABLE IF NOT EXISTS migrations (name TEXT PRIMARY KEY);
        """)
        with self.db:
            imported = self.db.execute("INSERT OR IGNORE INTO migrations VALUES ('legacy-task-receipts-v1')")
            if imported.rowcount:
                self.import_receipts()

    def import_receipts(self):
        # Only recognize directed replies to a matching master dispatch. Preserve
        # the original messages, acknowledgements and attachment paths verbatim.
        rows = self.db.execute("""
            SELECT * FROM project_messages WHERE role='helper' AND recipient IS NOT NULL
            AND (text LIKE '已领取任务%' OR text LIKE '任务 #%已交付%') ORDER BY id
        """)
        for row in rows:
            claim = re.fullmatch(r"已领取任务\s*#([1-9][0-9]{0,17})[。！!]?", row["text"].strip())
            submit = re.match(r"^任务\s*#([1-9][0-9]{0,17})\s*已交付", row["text"].strip())
            if not (claim or submit):
                continue
            task_id = int((claim or submit).group(1))
            root = self.db.execute("""
                SELECT * FROM project_messages WHERE project=? AND id=? AND id<?
                AND role='master' AND sender=? AND recipient=?
            """, (row["project"], task_id, row["id"], row["recipient"], row["sender"])).fetchone()
            if not root:
                continue
            exists = self.db.execute("SELECT state FROM tasks WHERE id=?", (task_id,)).fetchone()
            if claim and not exists:
                self.record(root, "create", task_id, "assigned", row["sender"], self.legacy_title(root))
                self.record(row, "claim", task_id, "claimed")
            elif submit and exists and exists["state"] == "claimed":
                self.record(row, "submit", task_id, "submitted")

    def legacy_title(self, message):
        text = message["text"].strip()
        first = text.splitlines()[0] if text else ""
        if first and len(first) <= 120:
            return first
        files = json.loads(message["files"])
        if files and files[0]["name"].lower().endswith(".md"):
            folder = self.store.root({"id": message["project"]}) / message["key"]
            path = folder / files[0]["slot"]
            with suppress(OSError):
                if path.resolve() == path and path.parent == folder and path.is_file():
                    with path.open("r", encoding="utf-8-sig", errors="replace") as f:
                        first_line = f.readline(180).strip()
                    if first_line.startswith("# ") and first_line[2:].strip():
                        return first_line[2:].strip()[:120]
        if first:
            return first[:119] + "…"
        return files[0]["name"][:120] if files else f"任务 #{message['id']}"

    def event(self, message_id):
        row = self.db.execute("""
            SELECT t.id, t.title, t.assignee, e.action, e.state
            FROM task_events e JOIN tasks t ON e.task_id=t.id WHERE e.message_id=?
        """, (message_id,)).fetchone()
        return dict(row) if row else None

    def members(self, project, online):
        rows = self.db.execute("""
            SELECT m.name, COUNT(CASE WHEN t.state IN ('assigned','claimed','in_progress','changes_requested')
                                      THEN 1 END) AS active_count, COALESCE(MAX(t.id),0) AS last_assignment
            FROM members m
            LEFT JOIN tasks t ON t.project=m.project AND t.assignee=m.name
            WHERE m.project=? GROUP BY m.name ORDER BY m.name
        """, (project["id"],))
        result = []
        for row in rows:
            name = row["name"]
            connected = name in online
            presence = ("busy" if row["active_count"] else "idle") if connected else "offline"
            result.append({"name": name, "role": "master" if name == project["master"] else "helper",
                           "online": connected,
                           "presence": presence, "active_count": row["active_count"],
                           "last_assignment": row["last_assignment"]})
        return result

    def list(self, project, actor, *, task_id=None, state=None, mine=False):
        query = """
            SELECT t.id, t.title, t.assignee, t.state, t.latest_id, t.submission_id, t.reworks,
                   d.sender AS creator, d.created_at, m.created_at AS updated_at,
                   CASE WHEN substr(d.text, 1, length(t.title)) = t.title
                        THEN substr(d.text, length(t.title) + 2, 180)
                        ELSE substr(d.text, 1, 180) END AS description,
                   (SELECT COUNT(*) FROM task_events e WHERE e.task_id=t.id) AS event_count,
                   EXISTS(SELECT 1 FROM task_events e JOIN project_messages m ON m.id=e.message_id
                          WHERE e.task_id=t.id AND m.files != '[]') AS has_attachments
            FROM tasks t JOIN project_messages d ON d.id=t.id
            JOIN project_messages m ON m.id=t.latest_id WHERE t.project=?
        """
        args = [project["id"]]
        if actor != project["master"]:
            query += " AND (t.assignee=? OR d.sender=?)"
            args.extend([actor, actor])
        if mine:
            query += " AND t.assignee=?"
            args.append(actor)
        if state is not None:
            if state not in STATES:
                raise Fault(400, "任务状态无效")
            query += " AND t.state=?"
            args.append(state)
        if task_id is not None:
            query += " AND t.id=?"
            args.append(cursor(task_id))
        return [dict(row) for row in self.db.execute(query + " ORDER BY t.latest_id DESC", args)]

    def detail(self, project, actor, task_id):
        tasks = self.list(project, actor, task_id=task_id)
        if not tasks:
            raise Fault(404, "找不到当前成员可见的任务")
        messages = self.db.execute("""
            SELECT m.*, r.acknowledged>=m.id AS receipt
            FROM task_events e JOIN project_messages m ON m.id=e.message_id
            LEFT JOIN members r ON r.project=m.project AND r.name=m.recipient
            WHERE e.task_id=? ORDER BY e.message_id
        """, (task_id,))
        events = []
        for message in messages:
            event = self.store.event(project, message)
            event["recipient_acknowledged"] = bool(message["receipt"])
            events.append(event)
        return {**tasks[0], "events": events}

    def plan(self, project, actor, task, target, text, files, online):
        """Validate the transition after taking the write lock, before staging the message."""
        task = object_data(task)
        action = task.get("action")
        if action == "create":
            if actor != project["master"]:
                raise Fault(403, "只有当前 master 可以派单")
            title = task.get("title")
            if not isinstance(title, str) or not 0 < len(title.strip()) <= 160 or not title.strip().isprintable():
                raise Fault(400, "请填写 1 到 160 个字符的单行任务标题")
            if task.get("auto") is True:
                if target is not None:
                    raise Fault(400, "请在自动分配与指定成员中选择一种")
                idle = [m for m in self.members(project, online)
                        if m["role"] == "helper" and m["presence"] == "idle"]
                if not idle:
                    raise Fault(409, "当前无在线空闲助手，可指定成员离线派单")
                target = min(idle, key=lambda m: (m["last_assignment"], m["name"]))["name"]
            if not target or target == actor:
                raise Fault(400, "请指定项目中的助手，或选择自动分配")
            self.store.member(project, target)
            title = title.strip()
            return None, "assigned", target, title, title + ("\n" + text if text else "")

        if not isinstance(action, str) or (action not in TRANSITIONS and action != "comment"):
            raise Fault(400, "未知的任务操作")
        task_id = cursor(task.get("id"))
        if not task_id or target is not None:
            raise Fault(400, "需要有效的任务 ID，收件人由任务自动决定")
        row = self.db.execute("SELECT * FROM tasks WHERE project=? AND id=?",
                              (project["id"], task_id)).fetchone()
        if not row and action == "claim":
            root = self.db.execute("""
                SELECT * FROM project_messages WHERE project=? AND id=? AND role='master'
                AND sender=? AND (recipient IS NULL OR recipient=?)
            """, (project["id"], task_id, project["master"], actor)).fetchone()
            if root and actor != project["master"] and not self.event(task_id):
                self.record(root, "create", task_id, "assigned", actor, self.legacy_title(root))
                row = self.db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not row:
            raise Fault(404, "任务不存在或原消息不允许领取")
        if actor not in (project["master"], row["assignee"]):
            raise Fault(403, "该任务只允许负责人和接单成员操作")
        if project["master"] == row["assignee"]:
            raise Fault(403, "接单成员不能同时负责验收，请先将 master 交接给其他成员")
        if "expected" in task and cursor(task["expected"]) != row["latest_id"]:
            raise Fault(409, "任务已更新，请查看最新记录后重试")
        if action == "comment":
            if not text.strip() and not files:
                raise Fault(400, "请填写留言或添加附件")
            target = row["assignee"] if actor == project["master"] else project["master"]
            return task_id, row["state"], target, row["title"], text
        previous, state, label = TRANSITIONS[action]
        reviewer = action in REVIEW_ACTIONS
        required = project["master"] if reviewer else row["assignee"]
        if actor != required:
            raise Fault(403, "该操作需要当前 master 权限" if reviewer else "仅接单成员可执行此操作")
        if row["state"] not in previous:
            raise Fault(409, f"当前任务状态 {row['state']} 不允许此操作")
        if action in ("submit", "rework") and not text.strip() and not files:
            raise Fault(400, "请填写交付说明、返工意见或添加附件")
        title = label.format(task_id)
        target = row["assignee"] if reviewer else project["master"]
        return task_id, state, target, row["title"], title + ("。" + text if text else "")

    def record(self, message, action, task_id, state, assignee=None, title=None, fingerprint=None):
        message_id = message["id"]
        if action == "create":
            task_id = message_id
            self.db.execute("""
                INSERT INTO tasks(id,project,title,assignee,state,latest_id) VALUES (?,?,?,?,?,?)
            """, (task_id, message["project"], title, assignee, state, message_id))
        else:
            self.db.execute("""
                UPDATE tasks SET state=?,latest_id=?,
                    submission_id=CASE WHEN ?='submit' THEN ? ELSE submission_id END,
                    reworks=reworks+? WHERE id=?
            """, (state, message_id, action, message_id, int(action == "rework"), task_id))
        self.db.execute("INSERT INTO task_events VALUES (?,?,?,?,?)",
                        (message_id, task_id, action, state, fingerprint))
