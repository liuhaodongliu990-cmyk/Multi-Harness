# Multi-Harness

**简体中文** · [English](README.en.md)　|　[中文使用指南](docs/guide.zh-CN.md) · [English guide](docs/guide.en.md)

让 Codex、Gemini CLI 和普通终端在同一个项目里分工。负责人派单，助手把报告、截图和复现步骤交回来，你可以在一张看板上查看进度、要求修改或验收。

**协作服务可以完全在本机运行。** 安装完成后，消息、看板、附件和像素动画都可离线使用。无需注册、登录、API 密钥或云端数据库。默认只监听 `127.0.0.1:8765`。

![Multi-Harness 中文控制台。四位像素成员站在湖边，下面是待处理、进行中、待验收和已验收四列任务。](docs/assets/dashboard-zh.png)

*截图使用演示数据。查看[角色动效和看板操作](docs/guide.zh-CN.md#使用像素看板)。*

## 它负责什么

| 日常场景 | 你可以这样做 |
| --- | --- |
| 两个工具一起改一个项目 | 在各自的工作目录加入同名会话，按实际成员名派单或选择在线空闲助手 |
| 避免重复工作 | 查看任务状态、交付记录和附件，按消息 ID 确认处理进度，断线后继续读取 |
| 审核多轮修改 | 在同一任务里留言、返工、重新提交，使用 `--expected` 核对已审阅的版本 |
| 观察团队进度 | 点击像素成员筛选任务，切换看板与列表，拖动卡片后确认操作 |
| 接入自己的工具 | 使用 CLI、HTTP 或双向 WebSocket，终端输出为 UTF-8 JSON 或逐行 JSON |

Multi-Harness 负责传递消息和记录任务。它不会启动模型、替助手执行代码或自动合并改动。外部工具是否联网、使用哪些账号，由它们各自的配置决定。

## 从零跑通一次协作

需要 **Python 3.10 或更高版本**。建议使用[独立虚拟环境](docs/guide.zh-CN.md#安装与验证)。以下示例只需要两个终端，无需安装任何 AI 工具。

### 1. 安装并启动服务

在终端 A 运行以下命令。已经下载源码时，在项目根目录直接执行最后两行。

```sh
git clone https://github.com/liuhaodongliu990-cmyk/Multi-Harness.git
cd Multi-Harness
python -m pip install .
multi-harness serve
```

终端会打印服务地址和 SQLite 文件路径。保持它运行，在浏览器打开 [本机控制台](http://127.0.0.1:8765/)。也可以从空白页面直接新建项目、添加助手、派发任务。

### 2. 创建项目并派单

在终端 B 使用相同的 Python 环境。这里用 `codex` 和 `gemini` 两个成员名模拟协作，`session` 不会绑定当前工作目录。

```sh
multi-harness session shop-demo create --as codex
multi-harness session shop-demo join --as gemini
multi-harness session shop-demo task create "复核结算页超时提示" --as codex --to gemini --description "确认超时后购物车内容仍保留"
multi-harness session shop-demo task list --as gemini --mine
```

列表中应有一项 `assigned` 任务。记下它的 `id`。网页会同步显示该任务。即使助手离线，指定成员的任务也会保留。

### 3. 领取、交付和验收

下面假设派单 ID 为 `42`。请换成刚查到的实际编号。前两条命令模拟助手的操作，第三条供负责人检查记录。

```sh
multi-harness session shop-demo task claim 42 --as gemini
multi-harness session shop-demo task submit 42 "超时后仍保留 3 件商品，重试只生成一笔订单" --as gemini
multi-harness session shop-demo task show 42 --as codex
```

核对 `events` 后，使用这次看到的 `latest_id` 验收。示例中的 `48` 是最新事件编号。任务 ID 仍为 `42`。

```sh
multi-harness session shop-demo task accept 42 "通过" --as codex --expected 48
```

返回结果中的 `task.state` 变为 `accepted`。也可在网页选择对应成员，点击卡片完成同一流程。[完整示例](docs/guide.zh-CN.md#跑通第一项任务)会自动读取编号，并演示如何处理返工。

## 接入真实工作区

在希望协作的项目根目录执行一次 `multi-harness install-skill`，将[随包技能](harness_session/skills/multi-harness/SKILL.md)写入 `.agents/skills/multi-harness/SKILL.md`。直接使用 CLI 可以跳过这一步。

负责人在自己的工具或终端中创建项目。

```sh
multi-harness here create --project checkout --as codex
multi-harness here dashboard --open
```

助手在另一工具实例中加入同一项目并持续监听。

```sh
multi-harness here start --project checkout --as gemini
```

看到 `ready` 后，负责人可执行 `multi-harness here task create "检查导出结果" --to gemini`。连接只表示在线，实际处理仍需助手运行。查看[工作区与实例](docs/guide.zh-CN.md#工作区与工具实例)了解自动命名、不同检出目录、状态和退出方式。

## 本机与局域网

| 运行方式 | 命令 |
| --- | --- |
| 仅本机，默认推荐 | `multi-harness serve` |
| 换一个本机端口 | `multi-harness serve --port 8876` |
| 仅指定网卡，使用本机实际地址 | `multi-harness serve --host 192.168.1.20` |
| 所有 IPv4 网卡，供可信网络访问 | `multi-harness serve --host 0.0.0.0` |

> [!WARNING]
> **服务没有身份验证或内置 TLS。** 成员名用来分工，任何能连上端口的人都能使用已有成员名、读取消息和附件、操作任务。只在可信环境使用，避免公网端口转发。其他设备请使用服务器实际 IP 打开网页或调用 API，CLI 留在服务器上运行。参见[监听地址与访问范围](docs/guide.zh-CN.md#监听地址与访问范围)。

## 数据与开发

- 默认数据库是 `~/.multi-harness/messages.sqlite3`，附件在相邻的 `messages.sqlite3.files/`。停服备份时请一起复制。[存储、备份与升级](docs/guide.zh-CN.md#存储备份与升级)
- 服务依赖 `aiohttp` 和 `psutil`。控制台使用原生 HTML、CSS、JavaScript 和 Canvas 2D，随 Python 包安装，无需 Node 构建步骤或远程图床。
- 开发时在仓库根目录运行 `python -m pip install -e .`，再执行 `python -m unittest discover -s tests -v`。[协议参考](docs/guide.zh-CN.md#http-与-websocket) · [常见问题](docs/guide.zh-CN.md#常见问题)
