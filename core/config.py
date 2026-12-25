"""环境与参数配置。所有可调参数集中在这里，方便后续改。"""
from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass
class Settings:
    # --- 模型 ---
    api_key: str = os.getenv("OPENAI_API_KEY", "")
    base_url: str = os.getenv("OPENAI_BASE_URL", "") or ""
    model: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    # 逐文件摘要（map）专用模型：调用次数多、任务简单，适合便宜快的模型。留空则与 OPENAI_MODEL 相同
    map_model: str = os.getenv("MAP_MODEL", "") or os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    # --- 预算控制（单位：估算 token）---
    map_token_budget: int = int(os.getenv("MAP_TOKEN_BUDGET", "90000"))   # 逐文件摘要总预算
    brief_token_budget: int = int(os.getenv("BRIEF_TOKEN_BUDGET", "3500")) # 项目档案目标长度
    max_files: int = int(os.getenv("MAX_FILES", "30"))                     # 最多精读多少个文件
    max_chunks_per_file: int = int(os.getenv("MAX_CHUNKS_PER_FILE", "3"))  # 单文件最多切几块
    chunk_chars: int = int(os.getenv("CHUNK_CHARS", "3000"))               # 每块字符数
    chunk_overlap: int = int(os.getenv("CHUNK_OVERLAP", "200"))

    # --- UI ---
    tree_max_lines: int = int(os.getenv("TREE_MAX_LINES", "120"))


def default_settings() -> Settings:
    return Settings()
