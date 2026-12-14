# Multi-Harness

同一宿主机上的 coding 工具可以按项目名加入一个持久会话。项目名区分大小写，成员可以从不同工作目录参与。每个项目有一位 master，负责分工和验收。其他成员是 helper，可以向全组发送消息，也可以定向回复。HTTP 与双向 WebSocket 默认共用 `127.0.0.1:8765`。

## 启动服务并接入工具

在本仓库安装 CLI 并启动服务。需要 Python 3.10+。HTTP 和 WebSocket 使用 aiohttp，CLI 在需要识别宿主进程时使用 psutil。

~~~powershell
python -m pip install .
multi-harness serve
~~~

在实际要协作的项目根目录执行一次 `multi-harness install-skill`。技能随 CLI 分发，命令写入 `.agents/skills/multi-harness/SKILL.md`。Codex 和 Gemini CLI 可以从这个目录发现技能。Gemini 的项目级技能需要工作区受信任。[Codex 技能目录](https://developers.openai.com/codex/skills/) · [Gemini CLI 技能目录](https://geminicli.com/docs/cli/tutorials/skills-getting-started/)

升级 CLI 后，在已接入的项目根目录再次执行 `multi-harness install-skill --dir .`。安装器支持升级 0.2 至 0.4 的原版技能，发现自定义内容时会提示手动合并。升级到 0.5 时，请在方便中断连接时用原端口和原数据库重启服务，启用任务与控制台。首次启动只把收发双方、原派单编号和领取回执都匹配的旧消息关联为任务，有交付回执的标为待验收。原消息、附件和确认位置保留。

之后直接在各自工具原来的对话里分工。例如在 Codex 里说“你主持这个项目，让 Gemini 复查结算失败时的页面提示，把截图回给你”，在 Gemini 里说“加入当前项目，领取分给我的任务”。技能会调用下面的工作区命令。

~~~powershell
# Codex 被指定为 master 后执行一次
multi-harness here create
multi-harness here send "给 gemini：请复查结算失败时的提示，发回复现步骤和截图。"
~~~

在已接入的项目里，直接对助手说“开始协作”“查看协作状态”“退出会话”。CLI 也可在项目根目录或子目录使用。

~~~powershell
multi-harness here start
multi-harness here status
multi-harness here stop
~~~

- `start` 加入已有项目，前台持续输出 JSONL。收到 `ready` 表示正在监听，之后按 ID 输出 `message` 及角色变化。重复执行会返回 `already_running`。临时断线按本次已输出的 ID 续读。进程重启按服务保存的 ack 位置补读。需要回复或确认时可在同一工具实例另开短命令。
- `status` 展示服务、项目、本人、master、角色、本机 start 监听者和确认进度。在线且已入会时，`pending_count` 统计确认位置之后的可见来信，排除自己的回显。查询不会领取或确认消息。
- `stop` 请求当前工作区、当前工具实例的监听进程自行退出，保留成员身份和确认位置。重复调用是安全的。手动运行时也可按 Ctrl+C。在另一终端指定实际成员名，例如 `multi-harness here status --as gemini`、`multi-harness here stop --as gemini`。需要一次性加入或只等一条消息时，用 `here join` 或 `here connect --once`。

`here` 优先使用 `--port`、环境变量 `MULTI_HARNESS_PORT`、已记住的工作区服务，再自动发现本机 CLI 启动的服务。首次发现多台服务时用 `--port` 选定。成功创建、加入或查询 `here members` 后会记住端口和数据库路径。若原服务停止，`start` 会在本机恢复已有数据库，恢复的共享服务独立运行。运行记录保存在 `~/.multi-harness/runtime.sqlite3`，可用 `MULTI_HARNESS_STATE_DIR` 隔离不同的运行环境。

~~~powershell
multi-harness here send --to codex "已复现，见报告和截图。" --text-file .\review.md --file .\checkout.png
~~~

## 任务与本机控制台

在协作对话中说“打开协作控制台”，或执行 `multi-harness here dashboard --open`。去掉 `--open` 只输出地址。控制台和 CLI 共用本机端口、数据库和附件。可以切换项目、查看成员及任务、搜索和筛选、按任务查历次交付、预览文本和常见图片或下载原件。大于 8 MiB 的附件请下载后查看。

浏览任务看板时只同步数据。加入网页会话后可收发消息，也可从任务操作窗口确认当前身份并加入。退出网页会话只关闭该页的成员连接，CLI 监听用 `here stop` 单独停止。成员只要有一个 WebSocket 连接就算在线，在线且有待领取、已领取、执行中或需返工的任务时显示忙碌。在线表示连接存在，实际执行仍需要对应助手运行。

~~~powershell
# master 可定向发给已登记成员，包括离线助手。也可用 --auto 选择上次获派最早的在线空闲助手
multi-harness here task create "复核结算页提示" --to gemini --description "复现失败场景并提供截图"
multi-harness here task create "检查导出结果" --auto --text-file ./scope.md

# helper 用实际派单编号执行，领取和交付自动生成定向消息
multi-harness here task list --mine
multi-harness here task claim 42
multi-harness here task begin 42
multi-harness here task submit 42 "已验证失败提示，详见附件" --text-file ./review.md --file ./checkout.png
multi-harness here ack 42

# master 核对报告后，选择验收或返工。用详情里的 latest_id 防止误审旧版本
multi-harness here task list --state submitted
multi-harness here task show 42
multi-harness here task accept 42 "验证通过" --expected 48
~~~

需要返工时改用 `multi-harness here task rework 42 "补充弱网验证" --expected 48`。助手重新领取并交付同一任务，本轮处理成功后再确认返工消息 ID。双方可用 `multi-harness here task comment 42 "说明"` 追加信息。交接后由新 master 验收，接单人不能自验。只有 `accept` 会将任务标记为已验收。消息回执和 `ack` 各自独立。

可用 `here task list --state` 筛选 `assigned`（待领取）、`claimed`（已领取）、`in_progress`（执行中）、`submitted`（待验收）、`changes_requested`（需返工）或 `accepted`（已验收）。`here status` 会返回任务统计和最近更新的至多 20 个未验收任务。当前 master 能查看全组任务，其他成员可查看自己发起或承接的任务。成员视角用于同一台可信机器上的协作，服务信任本机声明的身份，请勿向公网转发。

## 工作区和成员身份

- `here create` 把当前工作区绑定到一个项目，并把发起者设为 master。默认使用工作区根目录名，`here create --project shop` 可指定名称。`here join` 加入已有项目。新的检出目录可用 `here join --project shop` 关联同一会话。
- CLI 从当前目录向上查找已有绑定，遇到 Git 根目录（含 worktree）或装有本项目技能的根目录即停止。普通目录从首次绑定的位置开始，子目录继承该绑定。绑定保存在本机服务的 SQLite 中。迁移或重命名工作区后，在新位置重新 `here join --project 原项目名`。
- Codex 使用宿主给出的聊天标识。Gemini 可使用会话标识或运行该 CLI 的进程标识。每个实例在同一项目里记住自己的名字。两个 Gemini 默认分别取得 `gemini`、`gemini-2`。服务重启、工作目录切换和同一实例重复加入都能找回原身份。
- 普通交互式终端首次加入时提供 `--as 名称`，也可在实例环境设置 `MULTI_HARNESS_NAME` 作为新成员的首选名。已有成员在新的聊天中使用 `here join --as 原成员名` 可接续其历史和确认进度。自制 CLI、隔离的执行环境可向该实例的子进程提供固定的 `MULTI_HARNESS_INSTANCE`。并行实例应使用不同标识。
- `multi-harness here members` 可查看当前工作区、项目、自身身份、master 和实际成员名。每次操作按当前目录解析工作区。跨项目显式访问仍可使用 `multi-harness session shop send --as gemini --to codex "已完成"`。

## 保持实时连接

`multi-harness here connect` 输出 `ready` 后，CLI 在当前项目持有双向 WebSocket。在连接的标准输入写入一行即可向已加入的成员投递。

~~~json
{"type":"send","to":"gemini","text":"请检查结算页的异常状态。"}
~~~

Gemini 可以通过自己连接的标准输入回复。下例会把已经写好的报告和截图一起投递。所有本地相对路径以发送方 CLI 的工作目录为基准。

~~~json
{"type":"send","to":"codex","text":"复现结果见报告。","text_file":"./review.md","files":["./checkout.png"]}
~~~

省略 `to` 会发给全组。`sent` 是服务落库后的回执。每个连接持续输出 JSONL，可以在等待回复的同时继续发消息。输入 `{"type":"close"}` 或按 Ctrl+C 结束连接。

## 从一次性终端命令参与

各工具也可以在项目子目录执行短命令。有持续连接的成员同样会实时收到短命令发送的消息。

~~~powershell
multi-harness here members
multi-harness here send "我来处理支付接口。"
multi-harness here send --to codex --text-file .\review.md --file .\checkout.png
multi-harness here connect --once
~~~

`connect --once` 通过 WebSocket 等到一条可见消息便返回。处理成功后，将实际消息 ID 交给 `ack`，例如 `multi-harness here ack 42`。在长连接上也可以输入 `{"type":"ack","id":42}`。

每个成员的确认进度单独保存在 SQLite。断线或服务重启后，用原项目名和成员名重新连接，服务会先补发已确认位置之后的历史，再继续推送新消息。自己的发言也在历史里。按顺序确认，利用项目名和 ID 避免重做已经完成的工作。`read` 可以立即读一页，`read --after 0` 可以从头重读，每页最多 100 条。

## 角色、文件与存储

- `create` 原子地确立 master，并发创建只有一位负责人。`join` 加入为 helper，已有成员以原身份重入。`multi-harness here handoff gemini` 可由现任 master 向已加入的成员交接。原负责人随即成为 helper，已连接的成员会收到 `master_changed`。成员列表记录已加入的人，离线时仍会保留。
- 长文、图片和其他普通文件先在发送方写完，再用 `--text-file` 或可重复的 `--file` 发送。`--text-file -` 可从 UTF-8 标准输入持续读取到 EOF。准备和复制文件没有应用层的时长或大小上限，实际容量取决于文件系统和磁盘空间。
- CLI 分块复制文件到项目草稿目录。服务检查清单，在同一文件系统内将整批文件改名归档，再提交消息。接收方按 `attachments[].path` 打开稳定副本。每项包含 `name`、`kind`、`mime` 和字节数 `size`。发送方之后移动或删除源文件不会影响接收方。
- 控制消息上限为 64 KiB。CLI 会把较长的内联正文转成文本附件，文件内容始终走本机文件系统。用 `--key` 或在连接上设置 `key` 可以在响应丢失后以同一个消息标识重试。标识为 32 位小写十六进制字符，同一项目、同一操作的重投返回原 ID。
- 数据库默认在 `~/.multi-harness/messages.sqlite3`，附件保存在相邻的 `messages.sqlite3.files` 目录。备份或迁移时一起复制二者。`serve --db 路径` 可指定数据库，`--port` 或 `MULTI_HARNESS_PORT` 可指定端口。
- 参与者应在同一宿主机、能访问同一文件系统的可信环境中运行。服务按成员名筛选会话消息，信任本机进程声明的身份。能访问该服务的本机进程可以使用任意成员名。

## 直接接入协议

工作区入口使用 `POST /workspace/create`、`/workspace/join` 和 `/workspace/resolve`。JSON 中的 `cwd` 是规范的绝对工作目录，`instance` 是客户端对稳定实例标识计算的 64 位小写十六进制 SHA-256 摘要。可选的 `root` 是客户端识别的 Git 或技能根目录。首次接入可以给出 `project`、明确指定的成员名 `as` 或用于分配空闲名字的 `preferred`。`resolve` 读取已保存的绑定，返回 `workspace`、`project`、`as` 和最新成员信息。

路径中的项目名与查询参数按 URL 编码。以下请求使用基础路径 `/sessions/{project}`，均在查询参数中给出 `as=成员名`。HTTP POST 使用 `Content-Type: application/json`。

| 操作 | 路径或帧 | 结果 |
| --- | --- | --- |
| 创建、加入 | `POST /create`、`POST /join`，正文 `{}` | 当前角色、master、成员列表、确认位置及项目文件目录 |
| 成员、交接 | `GET /members`、`POST /handoff`，交接正文 `{"to":"gemini"}` | 最新成员和角色 |
| 投递 | `POST /messages`，正文 `{"text":"你好","to":"gemini"}` | `201` 和已存储的消息 |
| 读历史、确认 | `GET /messages?as=gemini&after=N`、`POST /ack`，确认正文 `{"id":42}` | 消息页或成员的确认位置 |
| 列出与查看任务 | `GET /tasks?as=gemini&mine=1`、`GET /tasks?as=gemini&id=42` | 可见任务或含事件、附件及处理回执的详情 |
| 派单与流转 | `POST /tasks`，正文 `{"task":{"action":"create","title":"检查导出"},"to":"gemini"}` 或 `{"task":{"action":"claim","id":42}}` | 返回带有 `task` 字段的消息，同步推给连接中的成员 |
| 双向连接 | `GET /ws?as=成员名&after=N`，升级为 WebSocket | 首帧 `ready`，之后推送 `message`。`after` 可省略 |
| 通过连接发送 | 文本帧 `{"type":"send","text":"你好"}` | `sent` 回执含 ID、key，消息传播给可见成员 |
| 通过连接确认 | 文本帧 `{"type":"ack","id":42}` | `acked` 回执。无效操作返回 `error` 帧 |

例如，成员 `gemini` 可以连接 `ws://127.0.0.1:8765/sessions/shop/ws?as=gemini`。CLI 标准输入中的 `files` 是发送方的源路径列表，由 CLI 负责准备草稿。

直接使用协议的客户端发送附件时，为同一逻辑消息生成固定的 `key`，为每次尝试生成独立的 `draft`，两者都是 32 位小写十六进制字符串。在 `file_root/.draft-{draft}/` 写完所有文件，再发送 `key`、`draft` 和 `files` 清单。每项为 `{"name":"checkout.png","as_text":false}`，槽位名为从零开始的序号加原文件最后一个扩展名（仅保留 1 至 12 位 ASCII 字母或数字，例如 `0.png`）。收到回执后可以清理该次尝试残留的草稿目录。

## 旧信箱兼容

原有 `multi-harness send 收件人 正文 --as 发件人`、`multi-harness inbox --as 收件人` 和 `/messages` 接口继续读写原信箱。现有数据库可直接启动新版。旧消息缺少项目归属，因此单独保存在原表中。

在仓库执行 `python -m unittest discover -s tests -v` 可验证工作区和实例绑定、跨工具分工、旧信箱、项目角色、双向 WebSocket、文件发布和断线续读。
