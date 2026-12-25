"""启动：python -m server（加 --no-open 就不自动打开浏览器）"""
from __future__ import annotations

import os
import socket
import sys
import threading
import webbrowser

import uvicorn

from .main import create_app
from .settings import load_settings

HOST = "127.0.0.1"   # 只监听本机，同一个 Wi-Fi 下的其他人访问不到


class Server(uvicorn.Server):
    """服务真正能访问之后，再打开浏览器。"""
    open_url = ""

    async def startup(self, sockets=None) -> None:
        await super().startup(sockets)
        if self.started and self.open_url:
            threading.Thread(target=webbrowser.open, args=(self.open_url,), daemon=True).start()


def port_free(port: int) -> bool:
    with socket.socket() as s:
        if os.name == "posix":   # 刚关掉的端口在 Linux、macOS 上要这样才能马上再用
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((HOST, port))
        except OSError:
            return False
    return True


def main() -> None:
    settings = load_settings()
    url = f"http://{HOST}:{settings.port}"
    if not port_free(settings.port):
        sys.exit(f"\n端口 {settings.port} 用不了，可能已经开着一个「面试官请就位」，先试试 {url}\n"
                 "如果是别的程序占着，在 .env 里把 GRILL_PORT 改成别的数，比如 8010，再启动。\n")
    print(f"\n面试官请就位：{url}\n数据保存在：{settings.db_path}\n按 Ctrl+C 停止\n", flush=True)
    if not settings.admin_password:
        print("提醒：还没有设置登录密码。在 .env 里填 ADMIN_PASSWORD，再重新启动。\n", flush=True)
    built = (settings.web_dir / "index.html").is_file()
    if not built:
        print("提醒：页面还没有打包。在 web 目录运行 npm install，然后 npm run build。\n", flush=True)

    server = Server(uvicorn.Config(create_app(settings), host=HOST, port=settings.port, log_level="warning",
                                   timeout_graceful_shutdown=2))   # 按 Ctrl+C 时不等还开着的页面
    if built and "--no-open" not in sys.argv:
        server.open_url = url
    try:
        server.run()
    except KeyboardInterrupt:
        pass                     # Ctrl+C 是正常关闭，不用打印一屏报错


if __name__ == "__main__":
    main()
