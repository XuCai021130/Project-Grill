"""环境与参数配置。所有可调参数集中在这里，方便后续改。"""
from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _opt_bool(name: str) -> bool | None:
    v = os.getenv(name, "").strip().lower()
    if not v:
        return None
    return v in {"1", "true", "yes", "on"}


def thinking_for(model: str, setting: bool | None) -> bool | None:
    """要不要让模型先思考再回答。返回 None 表示不传这个参数。

    千问新模型默认开思考，实测首字要等 27 秒（关掉约 2 秒），所以没有特别设置时关掉。
    其它平台多半不认识这个参数，传了可能报错，没有设置就不传。
    """
    if setting is None and model.lower().startswith("qwen"):
        return False
    return setting


@dataclass
class Settings:
    # --- 模型 ---
    api_key: str = os.getenv("OPENAI_API_KEY", "")
    base_url: str = os.getenv("OPENAI_BASE_URL", "") or ""
    model: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    # 逐文件摘要（map）专用模型：调用次数多、任务简单，适合便宜快的模型。留空则与 OPENAI_MODEL 相同
    map_model: str = os.getenv("MAP_MODEL", "") or os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    # 思考模式：true / false；留空 = 千问关闭，其它模型不传这个参数（见 thinking_for）
    enable_thinking: bool | None = _opt_bool("ENABLE_THINKING")

    # --- 预算控制（单位：估算 token）---
    map_token_budget: int = int(os.getenv("MAP_TOKEN_BUDGET", "90000"))   # 逐文件摘要总预算
    max_files: int = int(os.getenv("MAX_FILES", "30"))                     # 最多精读多少个文件
    max_chunks_per_file: int = int(os.getenv("MAX_CHUNKS_PER_FILE", "3"))  # 单文件最多切几块
    chunk_chars: int = int(os.getenv("CHUNK_CHARS", "3000"))               # 每块字符数
    chunk_overlap: int = int(os.getenv("CHUNK_OVERLAP", "200"))

    # 用户写的文字不超过这个字数就原文直用，不压缩（压缩会丢指标，还多等两次调用）
    direct_text_chars: int = int(os.getenv("DIRECT_TEXT_CHARS", "12000"))
    map_concurrency: int = int(os.getenv("MAP_CONCURRENCY", "4"))          # 同时读几个文件

    # --- UI ---
    tree_max_lines: int = int(os.getenv("TREE_MAX_LINES", "120"))


def default_settings() -> Settings:
    return Settings()
