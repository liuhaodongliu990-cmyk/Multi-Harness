---
name: multi-harness
description: 在 Multi-Harness 项目里让 Codex、Gemini 等工具协作。用户说“开始协作”“加入会话并持续监控”“查看协作状态”“退出会话”“打开协作控制台”时使用本技能。在已明确的协作上下文中也响应“持续监控”“查看进度”“退出”“结束协作”、自动或定向派单、查看任务、交付、返工与验收。
---

# 项目协作

在用户指定的工作区运行命令。临时切到其他目录时，继续用原项目目录作为工作目录。CLI 会沿用本机工作区绑定、端口和工具实例身份。终端找不到 `multi-harness` 时用 `python -m multi_harness`。旧版缺少下列命令时，先从本机已知的 Multi-Harness 源码升级 CLI 和项目技能。

## 日常口令

- **开始协作、加入会话、重新加入并待命、持续监控** → `multi-harness here start`。这一步会加入已有项目并持续监听。用户明确只想登记身份时用 `here join`，只看一页新消息用 `here read`。用户指定由自己主持新项目时先执行 `here create`，可附 `--project 项目名`。helper 遇到项目未创建时请负责人创建。
- **查看协作状态、查看进度** → 另开一次短命令 `multi-harness here status`。简报项目、本人及角色、master、服务和监听状态、待处理来信数、最后确认 ID。用 `members` 中的 `presence`、`active_count` 和返回的 `task_counts`、`open_tasks` 概括任务。成员在线可能来自网页或其他终端，本实例监听以 `listening` 为准。查询后继续原有监听。
- **查看我的任务、哪些待验收、任务 #42 进展** → 分别用 `multi-harness here task list --mine`、`multi-harness here task list --state submitted`、`multi-harness here task show 42`。需要完整列表时用 `here task list`。从详情的 `events` 核对历次报告、附件和处理回执。查询不执行领取、验收或 ack。
- **打开协作控制台** → `multi-harness here dashboard --open`。只需要地址时去掉 `--open`，把返回的本机链接给用户。浏览看板不入会。网页的加入和退出只控制该页面的连接。
- **退出会话、停止监控、结束协作** → 在同一项目执行 `multi-harness here stop`，等它确认停止，再收回原监听句柄，结束本次等待。重复退出是安全的。停止范围是本实例的监听。多成员时只有用户明确指定操作对象才用 `--as 成员名` 从别的终端查询或停止。

## 保持监听

`here start` 是持续输出 JSONL 的前台命令。保留可续读的进程句柄，以短等待取得 `ready`，核对返回的 `workspace`、`project`、`as`、`role`、`master`、`port` 和 `acknowledged`。向用户简报一次入会状态后持续读取输出，允许用户随时插入查询或退出。等待期间保持安静，有新任务、交付、验收或需要决定时再通知。

- `already_running` 表示已启动，继续用原监听。若本实例的读取句柄确已丢失而用户仍要求监听，先用 `here status` 核对身份，再停止该实例并重新 start。从服务保存的确认位置补读，按项目与消息 ID 去重。
- `reconnecting` 时由 CLI 重连，收到新的 `ready` 后继续处理。收到 `master_changed` 按最新角色行事。用户授权交接时以实际成员名运行 `here handoff 接任成员`，用 `here status` 确认结果。
- 只有明确要接续旧成员名时才给 start 加 `--as 名称`。并行的同名工具由服务分配后缀。首次发现多个服务时从项目上下文确认端口，用 `--port 端口` 指定。
- 处理工作期间也可用 `here read --after 最近已读ID` 补读。若还有待处理的早期消息，读取新回复时保留原任务的确认位置。

## 任务流转

master 先用 `here members` 核对实际成员名。用户指定助手时定向派单，允许自动分配时用 `--auto`。自动模式只选在线空闲助手。无人空闲时说明情况，保留用户指定的分派范围。给出任务范围和验收条件，长文与附件用 `--text-file`、`--file`。

~~~powershell
multi-harness here task create "复核登录流程" --to codex --description "检查失败提示，交付复现步骤和截图"
multi-harness here task create "复核设置页" --auto --text-file ./scope.md
~~~

helper 按 ID 顺序处理定向消息和明确分给自己的广播。记录 `message.id`、`sender` 和 `message.task.id`。任务 ID 等于最初派单消息 ID，返工消息有自己的消息 ID。多个可能接收者时先向派单者核对。根据 `attachments` 的 `kind`、`mime` 和 `path` 阅读附件，遵守用户授权和项目约定。

收到 `create` 或 `rework` 时先查详情。状态为 `assigned` 或 `changes_requested` 才领取。已经领取或执行中则从现有进度继续，已交付或已验收的任务不能因历史重放而重做。旧版 master 用普通消息明确派单时，可用派单消息 ID 直接领取。以下以任务 #42 为例，按实际需要执行。

~~~powershell
multi-harness here task show 42
multi-harness here task claim 42
multi-harness here task begin 42
multi-harness here task comment 42 "需要确认弱网超时的预期提示"
multi-harness here task submit 42 "已完成复核。验证详情见报告。" --text-file ./review.md --file ./result.png
multi-harness here ack 42
~~~

每次任务操作都会生成会话消息，领取和交付自动发给当前 master，无需再发同一回执。需要决定时用 `comment` 提出具体问题，等回复期间保留原消息待处理。交付写清完成内容、位置、验证结果及待判断事项。看到成功回执后再 ack **本轮派单或返工消息 ID**。ack 会推进至指定 ID，自己的回显或其他广播也不能越过未完成任务。回执丢失时先查详情，若原操作带有 `--key` 就复用该值重试。向用户报告任务和交付消息 ID，持续监控模式下交付后继续待命。

master 收到 `submit` 后，按授权审核交付和原验收条件。确认通过时用 `here task accept 42 "验收通过" --expected 48`，需修改时用 `here task rework 42 "请补充超时验证" --expected 48`。把 48 换成已审阅详情的 `latest_id`，冲突时重新查看。返工沿用任务 #42。已投递、消息已确认、任务已验收是三个独立结果。普通沟通仍可用 `here send --to 实际成员名 "正文"`。

需要逐条阻塞读取时可用 `here connect --once`。需要由同一进程的标准输入发送 JSONL 时，用 `here connect` 的 `send`、`ack`、`close` 帧。
