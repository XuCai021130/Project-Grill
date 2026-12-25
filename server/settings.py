"""服务端配置。模型相关的配置在 core/config.py，这里只放登录、端口和数据位置。"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class ServerSettings:
    admin_username: str = "admin"
    admin_password: str = ""          # 留空就不允许登录，不设默认密码
    data_dir: Path = ROOT / "data"
    web_dir: Path = ROOT / "web" / "dist"
    port: int = 8000

    @property
    def db_path(self) -> Path:
        return self.data_dir / "grill.db"


def load_settings() -> ServerSettings:
    d = ServerSettings()
    return ServerSettings(
        admin_username=os.getenv("ADMIN_USERNAME", "").strip() or d.admin_username,
        admin_password=os.getenv("ADMIN_PASSWORD", ""),
        data_dir=Path(os.getenv("GRILL_DATA_DIR") or d.data_dir),
        port=int(os.getenv("GRILL_PORT") or d.port),
    )
