# Multi-Harness

[简体中文](README.md) · **English**　|　[English guide](docs/guide.en.md) · [中文使用指南](docs/guide.zh-CN.md)

Give Codex, Gemini CLI and ordinary terminals a shared project board. A lead assigns work, helpers send back notes and screenshots, and the lead can request changes or accept each delivery with its full history in view.

**The collaboration service runs entirely on your machine.** Once installed, messaging, the dashboard, attachments and pixel animations work offline. No account, login, API key or cloud database is required. By default the server listens only on `127.0.0.1:8765`.

![The English dashboard shows four pixel characters above a board with tasks queued, in progress, under review and accepted.](docs/assets/dashboard-en.png)

*This screenshot uses sample tasks. See the [animated scene and board controls](docs/guide.en.md#use-the-pixel-board).*

## What you can do

| Goal | How it works |
| --- | --- |
| Coordinate tools in different directories | Join a named project and assign work to a registered helper or the next idle helper online |
| Resume after an interruption | Check task state and attachments, acknowledge processed messages by ID and replay the remaining history |
| Review several revisions | Comment, request changes and resubmit on one task. Pass `--expected` to review the version you inspected |
| See what people are working on | Click a pixel character to filter tasks, switch between board and list, or drag a card and confirm the action |
| Integrate your own client | Use the CLI, HTTP or a bidirectional WebSocket. CLI output is UTF-8 JSON or newline-delimited JSON |

Multi-Harness routes messages and records work. It does not launch models, execute assignments or merge changes automatically. Each external coding tool controls its own network and account settings.

## Try one task from start to finish

Use **Python 3.10 or later**. A [virtual environment](docs/guide.en.md#install-and-verify) is recommended. This exercise uses two terminals and works without any AI tools installed.

### 1. Install and start the server

Run these commands in terminal A. If you already have the source, start with the third line in the repository root.

```sh
git clone https://github.com/liuhaodongliu990-cmyk/Multi-Harness.git
cd Multi-Harness
python -m pip install .
multi-harness serve
```

The server prints its address and SQLite path. Leave it running and open the [local dashboard in English](http://127.0.0.1:8765/?lang=en). You can also create a project, add a helper and assign work directly from the empty dashboard.

### 2. Create a project and assign work

Use the same Python environment in terminal B. Here `codex` and `gemini` are just member names. The `session` commands leave your working directory unbound.

```sh
multi-harness session shop-demo create --as codex
multi-harness session shop-demo join --as gemini
multi-harness session shop-demo task create "Check the checkout timeout" --as codex --to gemini --description "Verify that the cart survives a timeout"
multi-harness session shop-demo task list --as gemini --mine
```

Look for a task in the `assigned` state and note its `id`. The dashboard will update, too. Direct assignments persist even if the helper is offline.

### 3. Claim, submit and review

Replace `42` with the task ID you just received. The first two commands simulate the helper. The third lets the lead inspect what was submitted.

```sh
multi-harness session shop-demo task claim 42 --as gemini
multi-harness session shop-demo task submit 42 "All three items stayed in the cart. Retrying placed one order." --as gemini
multi-harness session shop-demo task show 42 --as codex
```

Read the `events`, then replace `48` with the `latest_id` you reviewed. The task ID stays the same.

```sh
multi-harness session shop-demo task accept 42 "Looks good" --as codex --expected 48
```

The response now shows `task.state` as `accepted`. You can also choose each member in the dashboard and click the card to perform these steps. The [full walkthrough](docs/guide.en.md#complete-your-first-task) reads IDs automatically and includes a revision.

## Connect a real workspace

Run `multi-harness install-skill` once at the root of the project where you want to collaborate. It copies the [bundled skill](harness_session/skills/multi-harness/SKILL.md) to `.agents/skills/multi-harness/SKILL.md`. This step is optional for direct CLI use.

The lead creates the project in one tool or terminal.

```sh
multi-harness here create --project checkout --as codex
multi-harness here dashboard --open
```

In another tool instance, a helper joins that project and listens for updates.

```sh
multi-harness here start --project checkout --as gemini
```

After `ready` appears, the lead can run `multi-harness here task create "Check the export" --to gemini`. Online status indicates a connection. The helper still has to be running to do the work. See [workspaces and tool instances](docs/guide.en.md#workspaces-and-tool-instances) for naming, separate checkouts, status and shutdown.

## Local and LAN access

| Scope | Command |
| --- | --- |
| This machine only, the default | `multi-harness serve` |
| Another local port | `multi-harness serve --port 8876` |
| One interface, using an actual address on this host | `multi-harness serve --host 192.168.1.20` |
| All IPv4 interfaces on a trusted network | `multi-harness serve --host 0.0.0.0` |

> [!WARNING]
> **The service has no authentication or built-in TLS.** Anyone who can reach it can use existing member names, read messages and attachments, and change tasks. Use a trusted environment and keep the port off the public internet. Other devices can use the dashboard or API at the server's actual IP. Run the CLI on the server machine. See [listen addresses and access](docs/guide.en.md#listen-addresses-and-access).

## Data and development

- The default database is `~/.multi-harness/messages.sqlite3`. Attachments live in the adjacent `messages.sqlite3.files/` directory. Stop the server and back up both together. See [storage, backups and upgrades](docs/guide.en.md#storage-backups-and-upgrades).
- The Python runtime depends on `aiohttp` and `psutil`. The dashboard ships in the package as HTML, CSS, JavaScript and Canvas 2D. No Node build or external asset server is required.
- For development, run `python -m pip install -e .` in the repository root, then `python -m unittest discover -s tests -v`. [Protocol reference](docs/guide.en.md#http-and-websocket) · [Troubleshooting](docs/guide.en.md#troubleshooting)