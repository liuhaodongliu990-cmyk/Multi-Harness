"""本机 coding 工具的项目会话、WebSocket 与命令行客户端。"""

import argparse
import sqlite3
import sys
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlencode

from aiohttp import ClientError

from harness_session import DEFAULT_DATABASE, HOST, url_host
from harness_session.client import (
    add_identity, add_options, add_sessions, client_host, install_skill, output, request, run_session,
)
from harness_session.here import run_workspace
from harness_session.server import serve


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="multi-harness", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    server = commands.add_parser("serve", help="启动本机 HTTP 和 WebSocket 服务")
    server.add_argument("--host", default=HOST,
                        help="监听 IP，默认 127.0.0.1。0.0.0.0 监听所有 IPv4 接口，无身份验证，仅限可信网络")
    server.add_argument("--db", type=Path, default=DEFAULT_DATABASE,
                        help="SQLite 文件，默认为 ~/.multi-harness/messages.sqlite3")
    add_options(server)
    add_sessions(commands)
    send = commands.add_parser("send", help="发送至旧版独立信箱")
    send.add_argument("recipient")
    send.add_argument("text", help="消息正文，使用 - 读取 UTF-8 标准输入")
    inbox = commands.add_parser("inbox", help="读取旧版独立信箱")
    inbox.add_argument("--after", type=int, default=0)
    inbox.add_argument("--wait", type=int, default=0)
    for command in (send, inbox):
        add_options(command)
        add_identity(command)
    args = parser.parse_args()
    try:
        if args.command == "install-skill":
            output(install_skill(args.dir))
            return 0
        min_port = 0 if args.command == "serve" else 1
        if args.port is not None and not min_port <= args.port <= 65535:
            parser.error(f"--port 需要在 {min_port} 到 65535 之间")
        if args.command == "serve":
            serve(args.port, args.db, args.host)
            return 0
        if args.command == "here":
            run_workspace(args)
            return 0
        if not args.name:
            parser.error("请用 --as 或 MULTI_HARNESS_NAME 设置工具的名字")
        if args.command == "session":
            run_session(args)
        elif args.command == "send":
            text = sys.stdin.buffer.read().decode("utf-8") if args.text == "-" else args.text
            output(request(args.port, "POST", "/messages",
                           {"sender": args.name, "recipient": args.recipient, "text": text}))
        else:
            if not 0 <= args.wait <= 60:
                parser.error("--wait 需要在 0 到 60 之间")
            query = urlencode({"recipient": args.name, "after": args.after, "wait": args.wait})
            output(request(args.port, "GET", f"/messages?{query}", wait=args.wait))
    except KeyboardInterrupt:
        return 0 if args.command == "serve" else 130
    except ConnectionRefusedError:
        parser.exit(1, f"无法连接 {url_host(client_host())}:{args.port}，请确认 serve 已在这个端口启动。\n")
    except (OSError, ValueError, ClientError, HTTPException, sqlite3.Error) as error:
        parser.exit(1, f"multi-harness: {error}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
