"""LLM 调用封装：统一入口 + 流式输出 + 耗时记录 + 粗略 token 估算。

只用 openai SDK 的 chat.completions 接口，方便切 base_url 到任意兼容模型。
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass
from typing import Any, Iterator

from .config import Settings, thinking_for

log = logging.getLogger(__name__)

# 连续这么多秒收不到任何数据就算超时（流式输出时，只要还在出字就不会触发）。
# SDK 默认要等 10 分钟，服务端卡住时用户只能干等。超时后 SDK 会自动重试一次。
TIMEOUT_S, CONNECT_TIMEOUT_S = 45.0, 10.0


def est_tokens(text: str) -> int:
    """粗略估算 token：中文按 1 字≈1 token，英文按 4 字符≈1 token。"""
    if not text:
        return 0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - cjk
    return int(cjk * 1.0 + other / 4.0) + 1


def parse_json_object(raw: str, required: tuple[str, ...] = ()) -> dict | None:
    """从模型输出里取出合格的 JSON 对象；取不到返回 None。"""
    candidates = [raw]
    start, end = raw.find("{"), raw.rfind("}")
    if start != -1 and end > start:
        candidates.append(raw[start:end + 1])      # 去掉前后多余的话或代码围栏
    for text in candidates:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict) and all(k in item for k in required):
                return item
    return None


def explain_error(e: Exception) -> str:
    """把调用模型时的报错翻成用户看得懂、知道该怎么办的话。原始错误记在日志里。"""
    log.warning("调用模型出错：%s: %s", type(e).__name__, e)
    names = {c.__name__ for c in type(e).__mro__}
    status = getattr(e, "status_code", None)
    if status in (401, 403):
        return "模型平台不认这个 key。检查 .env 里的 OPENAI_API_KEY 和 OPENAI_BASE_URL 是不是同一家的。"
    if status == 404:
        return "模型平台上没有这个模型。检查 .env 里的 OPENAI_MODEL 和 MAP_MODEL。"
    if status == 429:
        return "模型平台说请求太多，或者额度用完了。等一会儿再试，还不行就去平台看看余额。"
    if status and status >= 500:
        return "模型平台出了故障，等一会儿再试。"
    if "APITimeoutError" in names or "ReadTimeout" in names:
        return "模型太久没有回应，再试一次。"
    if "APIConnectionError" in names or "TransportError" in names:
        return "连不上模型平台，检查网络和 .env 里的 OPENAI_BASE_URL。"
    return f"{e}"[:300] or type(e).__name__


@dataclass
class CallRecord:
    """一次模型调用的账：慢在哪一步，看这个。"""
    label: str
    model: str
    seconds: float
    first_token_s: float | None = None   # 只有流式调用才有
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0            # 思考模式消耗的 token，用户看不见但要等


class LLM:
    def __init__(self, api_key: str, base_url: str, model: str, temperature: float = 0.3,
                 enable_thinking: bool | None = None):
        if not api_key:
            raise ValueError("缺少 OPENAI_API_KEY，请在 .env 中配置。")
        from openai import OpenAI, Timeout   # 加载它要两三秒，用到模型时再加载，启动能快一半
        self.client = OpenAI(api_key=api_key, base_url=base_url or None,
                             timeout=Timeout(TIMEOUT_S, connect=CONNECT_TIMEOUT_S), max_retries=1)
        self.model = model
        self.temperature = temperature
        # None = 不传这个参数。它是千问等模型特有的，别的平台可能会因为不认识而报错
        self.enable_thinking = enable_thinking
        self.records: list[CallRecord] = []
        self._lock = threading.Lock()    # 多个线程会同时记账

    @property
    def calls(self) -> int:
        return len(self.records)

    def _kwargs(self, messages: list[dict[str, str]], temperature: float | None) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature if temperature is None else temperature,
        }
        if self.enable_thinking is not None:
            kwargs["extra_body"] = {"enable_thinking": self.enable_thinking}
        return kwargs

    def _record(self, label: str, start: float, usage: Any, first: float | None = None) -> None:
        details = getattr(usage, "completion_tokens_details", None)
        rec = CallRecord(
            label=label or "未命名", model=self.model, seconds=time.perf_counter() - start,
            first_token_s=first,
            prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
            reasoning_tokens=getattr(details, "reasoning_tokens", 0) or 0,
        )
        with self._lock:
            self.records.append(rec)

    def chat(self, messages: list[dict[str, str]], temperature: float | None = None,
             response_format: dict | None = None, label: str = "") -> str:
        kwargs = self._kwargs(messages, temperature)
        if response_format is not None:
            kwargs["response_format"] = response_format
        start = time.perf_counter()
        resp = self.client.chat.completions.create(**kwargs)
        self._record(label, start, getattr(resp, "usage", None))
        return (resp.choices[0].message.content or "").strip()

    def chat_stream(self, messages: list[dict[str, str]], temperature: float | None = None,
                    label: str = "") -> Iterator[str]:
        """流式输出，逐段产出正文。思考过程不产出，只计入耗时和 token。"""
        kwargs = self._kwargs(messages, temperature)
        kwargs.update(stream=True, stream_options={"include_usage": True})
        start = time.perf_counter()
        first: float | None = None
        usage = None
        stream = self.client.chat.completions.create(**kwargs)
        try:
            for chunk in stream:
                usage = getattr(chunk, "usage", None) or usage
                if not chunk.choices:
                    continue
                text = chunk.choices[0].delta.content
                if text:
                    if first is None:
                        first = time.perf_counter() - start
                    yield text
        finally:
            stream.close()
            self._record(label, start, usage, first)

    def chat_json(self, messages: list[dict[str, str]], temperature: float | None = None,
                  label: str = "", required: tuple[str, ...] = ()) -> dict:
        """要求模型输出 JSON 对象，且必须包含 required 里的字段。

        开了 JSON 模式也只保证语法正确，不保证内容合要求：实测模型会把对象包进数组，
        甚至答成别的东西。不合格就让它重答一次，仍不合格返回 {"_raw": 原文}，由调用方处理。
        """
        raw = ""
        for _ in range(2):
            raw = self.chat(messages, temperature=temperature,
                            response_format={"type": "json_object"}, label=label)
            data = parse_json_object(raw, required)
            if data is not None:
                return data
            fix = "格式不对。请重新输出一个 JSON 对象，最外层是花括号，不要用数组包起来"
            if required:
                fix += "，必须包含这些字段：" + "、".join(required)
            messages = messages + [{"role": "assistant", "content": raw or "（空）"},
                                   {"role": "user", "content": fix + "。只输出 JSON。"}]
        return {"_raw": raw}


def make_llms(cfg: Settings) -> tuple[LLM, LLM]:
    """返回（写报告和面试用的模型，逐文件摘要用的模型）。没有单独设 MAP_MODEL 时是同一个。"""
    def make(model: str) -> LLM:
        return LLM(cfg.api_key, cfg.base_url, model,
                   enable_thinking=thinking_for(model, cfg.enable_thinking))

    main = make(cfg.model)
    return main, (main if cfg.map_model == cfg.model else make(cfg.map_model))
