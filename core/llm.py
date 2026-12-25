"""LLM 调用封装：统一入口 + 粗略 token 估算。

只用 openai SDK 的 chat.completions 接口，方便切 base_url 到任意兼容模型。
"""
from __future__ import annotations

import json
from typing import Any

from openai import OpenAI


def est_tokens(text: str) -> int:
    """粗略估算 token：中文按 1 字≈1 token，英文按 4 字符≈1 token。"""
    if not text:
        return 0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - cjk
    return int(cjk * 1.0 + other / 4.0) + 1


class LLM:
    def __init__(self, api_key: str, base_url: str, model: str, temperature: float = 0.3):
        if not api_key:
            raise ValueError("缺少 OPENAI_API_KEY，请在 .env 中配置。")
        self.client = OpenAI(api_key=api_key, base_url=base_url or None)
        self.model = model
        self.temperature = temperature
        self.calls = 0
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0}

    def chat(self, messages: list[dict[str, str]], temperature: float | None = None,
             response_format: dict | None = None) -> str:
        self.calls += 1
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature if temperature is None else temperature,
        }
        if response_format is not None:
            kwargs["response_format"] = response_format
        resp = self.client.chat.completions.create(**kwargs)
        u = getattr(resp, "usage", None)
        if u is not None:
            self.usage["prompt_tokens"] += getattr(u, "prompt_tokens", 0) or 0
            self.usage["completion_tokens"] += getattr(u, "completion_tokens", 0) or 0
        return (resp.choices[0].message.content or "").strip()

    def chat_json(self, messages: list[dict[str, str]], temperature: float | None = None) -> dict:
        """要求模型输出 JSON；解析失败时做一次容错清洗。"""
        raw = self.chat(messages, temperature=temperature,
                        response_format={"type": "json_object"})
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            start, end = raw.find("{"), raw.rfind("}")
            if start != -1 and end > start:
                try:
                    return json.loads(raw[start:end + 1])
                except json.JSONDecodeError:
                    pass
        return {"_raw": raw}
