# Multi-Harness 使用指南

[中文首页](../README.md) · [English guide](guide.en.md) · [English README](../README.en.md)

第一次使用可以先[安装](#安装与验证)，再用[两个成员名完成一项任务](#跑通第一项任务)。已有协作项目时，直接查看[像素看板](#使用像素看板)、[工作区](#工作区与工具实例)或[消息与附件](#消息确认与附件)。自己开发客户端时请看[协议参考](#http-与-websocket)。

## 安装与验证

使用 Python 3.10+。在 Multi-Harness 源码仓库根目录执行安装。后续打开的每个终端都要选用同一环境。虚拟环境可以放在项目之外，便于多个工作区共用。

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install .
multi-harness serve --help
```

如果当前终端不使用激活脚本，可以直接执行 `.\.venv\Scripts\python.exe -m pip install .` 和 `.\.venv\Scripts\multi-harness.exe serve`。

**macOS 或 Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
multi-harness serve --help
```

检查帮助中是否有 `--host`、`--port` 和 `--db`。安装后可切到任意项目目录使用 CLI。如果只有 Python 命令可用，将示例里的 `multi-harness` 换成 `python -m multi_harness`。

### 离线机器

正常安装可能需要联网下载构建依赖、`aiohttp`、`psutil` 和它们的依赖。可以在与目标机操作系统、架构和 Python 版本匹配的联网机器上构建离线包。

```sh
python -m pip wheel . --wheel-dir ../wheelhouse
```

把整个 `wheelhouse` 目录带到离线机器，在其父目录执行以下命令。

```sh
python -m pip install --no-index --find-links=wheelhouse multi-harness
python -m pip check
multi-harness serve
```

页面、图标、像素人物和场景均来自安装包。协作服务运行不依赖 GitHub、云端 API 或外部字体。第三方助手的联网和授权由各自的配置决定。

## 监听地址与访问范围

在终端 A 运行 `multi-harness serve`。默认地址为 `http://127.0.0.1:8765/`，HTTP、WebSocket 和控制台共用端口。按 `Ctrl+C` 停止前台服务。下表每一行都是一种独立的启动方式。

| 需要 | 启动命令 | 客户端怎么连接 |
| --- | --- | --- |
| 只有本机使用 | `multi-harness serve` | 本机 CLI 无需指定地址 |
| 默认端口被占用 | `multi-harness serve --port 8876` | 浏览器打开 `http://127.0.0.1:8876/`，CLI 指定 `--port 8876` |
| 临时端口与独立数据库 | `multi-harness serve --port 0 --db ./demo.sqlite3` | 使用启动信息中分配的实际端口 |
| 可信局域网内共享 | `multi-harness serve --host 0.0.0.0` | 本机 CLI 保持默认，其他设备使用服务器的实际 IPv4 |
| 仅指定本机网卡 | `multi-harness serve --host 192.168.1.20` | 将示例 IP 换成本机地址，并为本机 CLI 设置连接地址 |
| IPv6 回环 | `multi-harness serve --host ::1` | 浏览器打开 `http://[::1]:8765/`，本机 CLI 连接 `::1` |

`--host` 接受本机 IPv4、IPv6 字面地址和 `localhost`，后者映射到 `127.0.0.1`。`0.0.0.0` 表示所有 IPv4 网卡，`::` 表示所有 IPv6 网卡。两种地址族独立监听，详见 [Python 监听套接字说明](https://docs.python.org/3/library/socket.html#socket.create_server)。例如服务器地址是 `192.168.1.20` 时，局域网浏览器应打开 `http://192.168.1.20:8765/`。使用该地址加载页面，确保 Host、端口及浏览器 Origin 匹配。

> [!WARNING]
> **没有账号、密码、令牌校验或内置 TLS。** 成员名和角色用于分工，服务信任客户端声明的名字。能访问端口的人可切换成员、读取消息和附件、发送文件、派单或验收。共享的是该服务下的所有项目。只向可信设备开放，不要做公网端口转发。若只想分享演示，建议用独立的 `--db` 文件，避免混用日常数据。

### 指定网卡时使用本机 CLI

通常选用默认监听或 `0.0.0.0`，本机 CLI 即可通过回环地址访问。若仅绑定某个网卡，在**服务所在机器**的客户端终端设置以下变量。示例假设服务实际监听 `192.168.1.20:8876`。

```powershell
$env:MULTI_HARNESS_CONNECT_HOST = "192.168.1.20"
$env:MULTI_HARNESS_PORT = "8876"
multi-harness here dashboard
```

```bash
export MULTI_HARNESS_CONNECT_HOST=192.168.1.20
export MULTI_HARNESS_PORT=8876
multi-harness here dashboard
```

`MULTI_HARNESS_CONNECT_HOST` 只改变 CLI 连接目标，不能打开新的监听地址。填写本机的具体 IP。CLI 使用同一文件系统暂存附件，其他设备请用网页或 HTTP/WebSocket API。回到默认值时，打开未设置这些变量的新终端即可。

## 跑通第一项任务

保持终端 A 的服务运行。在终端 B 用 `session` 明确指定项目和成员，模拟一位负责人 `lead` 和一位助手 `writer`。这一步不会把当前目录绑定到演示项目。若使用非默认端口，先在终端 B 设置 `MULTI_HARNESS_PORT`。

### PowerShell 演示

下例在同一个 PowerShell 窗口按顺序执行。每次生成独立项目名，派单和交付会留在所选数据库中。

```powershell
$project = "demo-" + [guid]::NewGuid().ToString("N").Substring(0, 8)
multi-harness session $project create --as lead
multi-harness session $project join --as writer
$job = multi-harness session $project task create "检查订单导出" --as lead --to writer --description "确认空订单时仍有表头" | ConvertFrom-Json
$taskId = $job.id
multi-harness session $project task list --as writer --mine
multi-harness session $project task claim $taskId --as writer
multi-harness session $project task begin $taskId --as writer
multi-harness session $project task submit $taskId "空订单文件包含表头，数据行数为 0" --as writer
multi-harness session $project ack $taskId --as writer
$review = multi-harness session $project task show $taskId --as lead | ConvertFrom-Json
$review.events | Select-Object id, sender, text
```

核对输出后，若确认符合要求，执行下一行。要体验返工就跳过这行，执行再下一段。

```powershell
multi-harness session $project task accept $taskId "符合要求" --as lead --expected $review.latest_id
```

**返工分支**沿用原任务 ID。重新交付后，再次检查最新事件。

```powershell
$change = multi-harness session $project task rework $taskId "补充表头字段名" --as lead --expected $review.latest_id | ConvertFrom-Json
multi-harness session $project task claim $taskId --as writer
multi-harness session $project task submit $taskId "已核对订单号、日期、金额三个字段" --as writer
multi-harness session $project read --as writer
multi-harness session $project ack $change.id --as writer
$review = multi-harness session $project task show $taskId --as lead | ConvertFrom-Json
$review.events | Select-Object id, sender, text
multi-harness session $project task accept $taskId "核对通过" --as lead --expected $review.latest_id
```

### Bash 演示

```bash
project="demo-$(python -c 'import uuid; print(uuid.uuid4().hex[:8])')"
multi-harness session "$project" create --as lead
multi-harness session "$project" join --as writer
task_id=$(multi-harness session "$project" task create "Check export" --as lead --to writer | python -c 'import json,sys; print(json.load(sys.stdin)["id"])')
multi-harness session "$project" task claim "$task_id" --as writer
multi-harness session "$project" task submit "$task_id" "Headers verified" --as writer
review=$(multi-harness session "$project" task show "$task_id" --as lead)
printf '%s\n' "$review" | python -m json.tool
latest=$(printf '%s\n' "$review" | python -c 'import json,sys; print(json.load(sys.stdin)["latest_id"])')
multi-harness session "$project" task accept "$task_id" --as lead --expected "$latest"
```

最后一条的 `task.state` 应为 `accepted`。若出现 `409`，先用 `task show` 检查是否有新留言或交付，核对后再决定。不要盲目改成更大的编号。

## 使用像素看板

![实际页面录屏。点击或悬停时人物挥手，忙碌的助手使用电脑，右上角可以切换昼夜。](assets/studio.gif)

在已绑定的目录运行 `multi-harness here dashboard --open`，去掉 `--open` 只打印地址。也可直接在浏览器打开服务地址。在右上角使用语言按钮，或在地址末尾添加 `?lang=en` 或 `?lang=zh`。网页记住显示偏好，项目正文和用户消息保留原文。

1. **新建或选择项目。** 首次创建时填写项目名和负责人。点击场景左上方的在线人数可以查看成员、添加助手。登记后的助手可接收离线任务。
2. **区分查看与加入。** 顶部成员菜单切换视角。只看任务时页面通过 SSE 同步。点击「加入会话」后，当前成员建立 WebSocket 连接并可收发消息。未连接时提交任务操作也会以当前成员加入。
3. **查看任务。** 点击人物筛选由该成员创建或承接的可见任务，再点一次取消。成员较多时可翻页。按 `/` 搜索标题、编号、描述摘要和成员，使用筛选器查看精确状态。
4. **处理任务。** 点卡片打开详情，查看事件、附件和处理回执。桌面端也可以拖入允许的列，确认后才提交。按 `Esc` 或取消可放弃操作。手机或键盘操作可以直接使用详情里的按钮。
5. **复查交付。** 「交付成果」展示有过提交的任务，按任务查看历次版本。支持预览文本及常见图片，超过 8 MiB 的文件请下载。聊天中可用 `Ctrl+Enter` 发送。
6. **调整动效。** 人物会眨眼、挥手、操作电脑或休息。右上角可切换昼夜、暂停、收起场景。页面遵循系统的减少动态效果偏好。动画只展示状态，不会改变业务数据。

| 看板列 | 精确状态 | 常用下一步 |
| --- | --- | --- |
| 待处理 | `assigned`、`changes_requested` | 接单人领取 `claim`，返工后也要重新领取 |
| 进行中 | `claimed`、`in_progress` | 可选 `begin`，完成后附说明或文件 `submit` |
| 待验收 | `submitted` | 当前负责人 `accept` 或附意见 `rework` |
| 已验收 | `accepted` | 查看历次交付、处理回执和留言 |

至少有一个 WebSocket 连接就算在线。在线成员有待领取、已领取、执行中或需返工的任务时显示忙碌。关闭网页连接只影响这一页。它不会停止 CLI 监听，也不会代替助手执行任务。

## 工作区与工具实例

`session 项目名 操作 --as 成员名` 适合脚本、跨项目访问或用一个终端模拟多位成员。`here 操作` 会按目录和实例找到上次的项目与成员，适合日常协作。两种方式使用相同的项目数据。

### 在编码工具中协作

在**希望协作的项目**根目录执行 `multi-harness install-skill`，可选 `--dir 路径`。命令写入 `.agents/skills/multi-harness/SKILL.md`。升级时可重复执行，遇到自定义版本会停止并提示手动合并。项目级技能发现方式见 [Codex 说明](https://developers.openai.com/codex/skills/) 和 [Gemini CLI 说明](https://geminicli.com/docs/cli/tutorials/skills-getting-started/)。Gemini CLI 加载工作区技能需要该目录受信任。

负责人可以在工具里说“创建 checkout 项目，我负责验收。等 Gemini 加入后，把结算失败时的提示复查交给它”。助手可以说“加入 checkout，持续监听，只领取明确指派给我的任务”。也可直接执行下面的命令。

```sh
# 负责人在项目根目录执行
multi-harness here create --project checkout --as codex
multi-harness here members
```

```sh
# 助手在另一实例中执行。首次关联不同检出目录时也可这样加入
multi-harness here join --project checkout --as gemini
multi-harness here start
```

`join` 登记后立即返回。`start` 可以直接加入已有项目，持续输出 JSONL。收到 `ready` 表示监听成功。重复启动同一实例返回 `already_running`。临时断线时会尝试从本次已输出的位置重连，重启监听进程则从已保存的确认位置继续。

```sh
# 负责人使用 members 返回的实际名字派单
multi-harness here members
multi-harness here task create "复核结算提示" --to gemini --description "提交复现步骤和截图"
multi-harness here task list --state submitted
multi-harness here status
```

- `--to` 可以派给已登记的离线助手。`--auto` 只从在线空闲助手中选上次获派最早的成员，首次获派优先，同序按名字选择。无人空闲会返回 `409`。
- `here task list --mine` 只列自己承接的任务。当前负责人能查看全组任务，其他成员能查看自己发起或承接的任务。`here task comment 42 "已核对"` 可追加说明，留言也会改变 `latest_id`。
- `here handoff gemini` 将职责交给已有成员，原负责人变为助手。在线成员会收到 `master_changed`。新负责人接手验收，接单人不能自验。
- `here status` 不会领取或确认消息。`pending_count` 排除自己的回显，`task_counts` 按状态统计，`open_tasks` 最多返回最近更新的 20 个未验收任务。
- `here stop` 或 `Ctrl+C` 停止当前监听，保留成员和进度。从另一终端可运行 `multi-harness here status --as gemini` 或 `multi-harness here stop --as gemini`。关闭后台监听与停止共享服务是两件事。

### 目录解析和身份

- 项目名区分大小写，可用 1 到 128 个可打印字符，不能有首尾空白、路径分隔符，不能是 `.` 或 `..`。成员名为 1 到 64 个字母、汉字、数字、下划线、点或连字符。
- `here create` 默认使用根目录名，发起者成为唯一的 `master`。`here join` 进入已有项目，其他新成员是 `helper`。子目录继承绑定，向上查找到 Git 根目录、worktree 根目录或本项目技能根目录为止。移动工作区后，在新位置运行 `here join --project 原项目名 --as 原成员名`。
- 普通终端首次接入建议带 `--as`。CLI 会尝试识别 Codex、Gemini 的会话或宿主进程，两个同类实例可能分别得到 `gemini` 和 `gemini-2`。只有要接续旧成员的历史和确认位置时才复用名字。并行实例应使用不同的标识。
- 在一个项目里，请勿用同一实例来回切换两个 `here` 成员模拟对话。需要这么做时用 `session` 并明确指定 `--as`。

| 变量 | 用途 |
| --- | --- |
| `MULTI_HARNESS_PORT` | 指定服务或客户端端口。显式 `--port` 优先 |
| `MULTI_HARNESS_CONNECT_HOST` | 本机 CLI 的连接 IP，默认为 `127.0.0.1` |
| `MULTI_HARNESS_NAME` | 新成员的首选名，也可为 `session` 和旧信箱提供默认名字 |
| `MULTI_HARNESS_INSTANCE` | 为自定义工具提供稳定实例标识。一个实例的子进程应保持相同 |
| `MULTI_HARNESS_STATE_DIR` | 客户端保存 `runtime.sqlite3` 的目录。服务数据库另用 `serve --db` 指定 |

`here` 依次考虑显式端口、环境变量、记住的工作区服务和本机自动发现。首次发现多个服务时需指定端口。成功创建、加入或执行 `here members` 后会保存路径和端口。默认回环客户端的 `start`、`dashboard` 可从已有数据库恢复本地服务，恢复时只监听 `127.0.0.1`。需要局域网共享时，请先停止相关监听，再手动用原数据库和指定的 `--host` 启动，避免自动恢复占用同一端口。

## 消息、确认与附件

在已加入项目的目录中使用以下命令。`review.md` 和 `checkout.png` 应事先存在于发送方当前目录中。

```sh
multi-harness here send "我来核对超时场景"
multi-harness here send --to codex "请看报告" --text-file ./review.md --file ./checkout.png
multi-harness here read
multi-harness here read --after 0
multi-harness here connect --once
multi-harness here ack 42
```

省略 `--to` 会广播给项目成员。普通定向消息出现在发送者和收件者的历史中。自己的发言也会回显。`read` 每页最多 100 条，把返回的 `next_after` 作为下一次 `--after` 可以继续翻页。`connect --once` 阻塞等待一条可见消息，可能先收到尚未确认的旧消息。

**区分三种结果。** `sent` 或 HTTP `201` 表示已存储。`ack` 表示某位成员已处理到该消息 ID，位置只能前进。`task accept` 才表示任务通过验收。按顺序确认已完成的内容，别越过未处理的消息。返工时确认本轮返工消息的 ID，任务操作仍用原派单 ID。

`multi-harness here connect` 提供双向连接。看到 `ready` 后，在同一进程的标准输入逐行写入 JSON。把示例里的文件名和编号换成自己的值。

```jsonl
{"type":"send","to":"codex","text":"检查完成"}
{"type":"send","to":"codex","text_file":"./review.md","files":["./checkout.png"]}
{"type":"ack","id":42}
{"type":"close"}
```

- `--file` 可以重复。`--text-file -` 可以从 UTF-8 标准输入读到 EOF，长连接的标准输入已用于 JSONL，需要用本地文件路径。
- 控制消息上限为 64 KiB。CLI 遇到过长的内联正文时会改用文本附件。附件按普通文件复制，没有固定的应用层文件大小限制，受磁盘和文件系统约束。源文件随后移动或删除不影响已归档的副本。
- `attachments[]` 包含 `name`、`kind`、`mime`、`size` 和服务器端 `path`。本机直接打开副本，其他设备使用网页下载或下文的附件端点。
- 如果需要重试同一次投递，第一次发送前用 `python -c "import uuid; print(uuid.uuid4().hex)"` 生成 `--key`，重试时保留同一值和相同内容。每个新操作使用新 key。相同项目内同一操作重复投递返回原 ID。

## 存储、备份与升级

| 默认位置 | 内容 |
| --- | --- |
| `~/.multi-harness/messages.sqlite3` | 项目、成员、工作区绑定、任务、消息和确认位置 |
| `~/.multi-harness/messages.sqlite3.files/` | 按项目和消息 key 归档的附件 |
| `~/.multi-harness/runtime.sqlite3` | 客户端记住的端口、数据库路径和本地监听进程信息 |

1. 先停止 `here start` 监听，再关闭共享服务。把数据库和同名 `.files` 目录一起复制到备份位置。使用自定义 `--db` 时，附件目录是在完整文件名后追加 `.files`。
2. 恢复时保持两者相邻且名称匹配。用 `multi-harness serve --db 路径 --port 端口` 启动，借助 `members`、`task show` 和一个附件确认数据完整。移动工作区后重新绑定。
3. 升级时在新源码目录执行 `python -m pip install .`，在协作项目执行 `multi-harness install-skill --dir .`。安装器识别原版 0.2 至 0.4 技能，遇到自定义内容需手动合并。
4. 首次升级到支持任务的数据库时，只有派单编号、收发双方与领取回执匹配的旧消息会自动关联为任务，匹配交付回执的任务进入待验收。旧消息、确认位置及附件保留。

## HTTP 与 WebSocket

默认基础地址为 `http://127.0.0.1:8765`。项目路由统一以 `/sessions/{project}` 开头，查询参数带 `as=成员名`。项目名和参数值按 URL 编码。JSON 请求使用 `Content-Type: application/json`。错误响应包含 `error`。

| 方法与路径 | 请求内容或用途 |
| --- | --- |
| `POST /create`、`POST /join` | `{}`，返回成员、角色、确认位置和 `file_root` |
| `GET /members`、`POST /handoff` | 查询项目，或以 `{"to":"gemini"}` 交接 |
| `POST /messages` | `{"to":"gemini","text":"请复查"}`，成功返回 `201` 和消息 |
| `GET /messages`、`POST /ack` | 查询可选 `after=N`，确认正文 `{"id":42}` |
| `GET /tasks` | `mine=1`、`state=submitted` 可筛选，`id=42` 查看含 `events` 的详情 |
| `POST /tasks` | `{"task":{"action":"create","title":"检查导出"},"to":"gemini"}` 或 `{"task":{"action":"claim","id":42}}` |
| `GET /attachment` | 用 `message=消息ID&index=0` 下载附件，下标从 0 开始 |
| `GET /ws` | WebSocket 升级，`after=N` 可选，默认从成员的确认位置续读 |

例如，已加入项目的成员可读取 `GET /sessions/shop-demo/tasks?as=gemini&mine=1`，或连接 `ws://127.0.0.1:8765/sessions/shop-demo/ws?as=gemini`。首帧为 `ready`，后续可收到 `message` 和 `master_changed`。发送 `{"type":"send","text":"已完成"}` 后收到含 ID 和 key 的 `sent`。发送 `{"type":"ack","id":42}` 后收到 `acked`，无效操作返回 `error`。CLI 的 `close` 是本地输入命令，直接使用 WebSocket 时关闭连接即可。

以下路径相对于服务根目录。

- `GET /api/projects` 列出项目和成员，`GET /api/updates` 提供 SSE 刷新通知。
- `POST /workspace/create`、`/workspace/join`、`/workspace/resolve` 使用规范绝对路径 `cwd` 和实例标识的 64 位小写十六进制 SHA-256 摘要 `instance`。可选 `root`、`project`、`as`、`preferred`。解析结果包含工作区、项目和当前成员。
- 网页上传使用项目的 `POST /messages` 或 `POST /tasks`，请求为 `multipart/form-data`，带 `X-Multi-Harness: console`。第一段 `payload` 放 JSON，后续每个 `file` 段带文件名和字节内容。
- 同机协议客户端可以直接准备草稿。为逻辑消息固定 `key`，为每次尝试生成独立 `draft`，二者都为 32 位小写十六进制字符串。在 `file_root/.draft-{draft}/` 写好文件，再提交 `key`、`draft`、`files`。清单项形如 `{"name":"checkout.png","as_text":false}`。磁盘槽位从 0 编号，最后一个扩展名为 1 到 12 位 ASCII 字母或数字时保留，例如 `0.png`。收到回执后可清理该次尝试残留的草稿目录。

### 兼容旧信箱

`multi-harness send recipient "hello" --as sender` 和 `multi-harness inbox --as recipient --after 0 --wait 10` 使用独立的根路径 `/messages`，与项目会话分开保存。等待范围为 0 到 60 秒。

## 常见问题

| 现象 | 排查方式 |
| --- | --- |
| 找不到命令或缺少 `--host` | 核对 `python -m pip show multi-harness`，在正确环境从当前源码重新安装并重启服务 |
| 端口已占用或发现多个服务 | 给服务和客户端使用相同端口，例如 `serve --port 8876`、`here status --port 8876`。不要同时启动两个进程写同一数据库 |
| `not_joined`、`403` 或 `404` | 核对项目名大小写、实际成员名、端口和 `here members`。网页请用服务器实际 IP 访问 |
| `409` 或无法派单 | 检查项目是否已有负责人、任务是否更新、接单人是否已登记。自动分配需要至少一位在线空闲助手 |
| 页面显示在线，但助手没执行 | 网页也能使成员在线。确认助手进程仍在运行，检查 `here status` 中的 `listening` 和待处理来信 |
| 消息重复出现 | 查 `acknowledged`，用项目名与消息 ID 去重，处理完成后按顺序确认 |
| 控制台看不到附件 | 检查附件归档目录和当前成员视角。远端浏览器不能直接打开服务器文件路径，请用下载按钮 |

开发者可在仓库根目录执行 `python -m unittest discover -s tests -v`。测试使用临时数据库和端口，覆盖工作区、角色、任务、消息、附件、监听地址、实时推送及重启恢复。