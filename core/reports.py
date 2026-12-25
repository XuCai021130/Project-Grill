"""报告生成：架构梳理 / 难点亮点 / 八股卡片。三者共用同一份项目材料，同时生成。"""
from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Iterator

from .brief import BriefResult
from .cards import Card, CardParser, cards_to_markdown, sort_cards
from .llm import LLM, explain_error
from .prompts import (ARCH_REPORT_PROMPT, FACT_RULES, FLOW_FILES_CODE, GRILL_JD_LEVELS,
                      GRILL_JD_SECTION, GRILL_QUESTIONS_PROMPT, HARD_JD_RULE,
                      HARD_REPORT_PROMPT, MODULE_TABLE_CODE, MODULE_TABLE_TEXT, TODO_ANSWERED,
                      TODO_MARK, TODO_SKIP)
from .target import JobTarget

log = logging.getLogger(__name__)

REPORT_TYPES = {
    "arch": "项目架构梳理图",
    "hard": "难点和亮点",
    "grill_q": "项目与技术栈相关八股问题清单",
}
REPORT_ORDER = ["arch", "hard", "grill_q"]


@dataclass
class ReportEvent:
    """流式生成时的一个事件。界面用什么框架都能消费。"""
    report: str        # 哪份报告：arch / hard / grill_q
    kind: str          # delta 新增一段文字 / card 新增一张八股卡片 / done 写完了 / error 失败
    text: str = ""     # delta：新增文字；done：全文；error：错误信息
    seconds: float = 0.0
    card: Card | None = None    # 只有 card 事件才有。八股不发 delta，只发 card


@dataclass
class ReportBundle:
    selected: list[str]
    contents: dict[str, str] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    cards: list[Card] = field(default_factory=list)

    def apply(self, ev: ReportEvent) -> None:
        if ev.kind == "card":
            self.cards = sort_cards([*self.cards, ev.card])
        elif ev.kind == "done":
            self.contents[ev.report] = ev.text
        elif ev.kind == "error":
            self.errors[ev.report] = ev.text


def build_prompts(material: BriefResult, target: JobTarget, types: list[str]) -> dict[str, str]:
    common = {"fact_rules": FACT_RULES, "target": target.prompt_block(),
              "material": material.material_text()}
    code = material.has_code
    todo_mark = TODO_MARK
    if material.confirmed:
        todo_mark += TODO_ANSWERED.format(
            questions="\n".join(f"  - {q}" for q, _ in material.confirmed),
            limit=max(1, 6 - len(material.confirmed)))
    prompts = {
        "arch": lambda: ARCH_REPORT_PROMPT.format(
            **common, todo_rules=TODO_SKIP,
            module_table=MODULE_TABLE_CODE if code else MODULE_TABLE_TEXT,
            flow_files=FLOW_FILES_CODE if code else ""),
        "hard": lambda: HARD_REPORT_PROMPT.format(
            **common, todo_rules=todo_mark, jd_rule=HARD_JD_RULE if target.has_jd else ""),
        "grill_q": lambda: GRILL_QUESTIONS_PROMPT.format(
            **common, todo_rules=TODO_SKIP,
            jd_levels=GRILL_JD_LEVELS if target.has_jd else "",
            jd_section=GRILL_JD_SECTION if target.has_jd else ""),
    }
    return {t: prompts[t]() for t in REPORT_ORDER if t in types}


def stream_reports(material: BriefResult, target: JobTarget, types: list[str],
                   llm: LLM) -> Iterator[ReportEvent]:
    """同时生成多份报告，谁有新内容就先产出谁的。单份失败不影响其它。

    调用方中途停止迭代（比如用户离开页面）时，后台线程会尽快停下，不再继续花 token。
    """
    prompts = build_prompts(material, target, types)
    events: queue.Queue[ReportEvent] = queue.Queue()
    cancelled = threading.Event()

    def work(t: str, prompt: str) -> None:
        start = time.perf_counter()
        parts: list[str] = []
        cards: list[Card] = []
        parser = CardParser()
        try:
            stream = llm.chat_stream([{"role": "user", "content": prompt}], temperature=0.4,
                                     label=REPORT_TYPES[t])
            try:
                for piece in stream:
                    if cancelled.is_set():
                        return
                    if t == "grill_q":
                        for card in parser.feed(piece):
                            cards.append(card)
                            events.put(ReportEvent(t, "card", card=card))
                    else:
                        parts.append(piece)
                        events.put(ReportEvent(t, "delta", piece))
            finally:
                stream.close()
            if parser.dropped:
                log.warning("八股卡片有 %d 张格式不对，已跳过", parser.dropped)
            text = cards_to_markdown(cards) if cards else "".join(parts).strip()
            if not text:
                raise RuntimeError("模型没有返回内容，请重试")
            events.put(ReportEvent(t, "done", text, time.perf_counter() - start))
        except Exception as e:
            events.put(ReportEvent(t, "error", explain_error(e), time.perf_counter() - start))

    for t, prompt in prompts.items():
        threading.Thread(target=work, args=(t, prompt), daemon=True).start()
    try:
        remaining = len(prompts)
        while remaining:
            ev = events.get()
            if ev.kind in ("done", "error"):
                remaining -= 1
            yield ev
    finally:
        cancelled.set()


def generate_reports(material: BriefResult, target: JobTarget, types: list[str],
                     llm: LLM) -> ReportBundle:
    """不需要逐字显示时用这个，等全部写完再返回。"""
    bundle = ReportBundle(selected=[t for t in REPORT_ORDER if t in types])
    for ev in stream_reports(material, target, types, llm):
        bundle.apply(ev)
    return bundle


def bundle_to_markdown(bundle: ReportBundle, meta: dict) -> str:
    """合成一份可下载的 .md：三个模块按顺序拼接。"""
    parts = [f"# 项目拷打报告：{meta.get('project_name', '未命名项目')}",
             "",
             f"> 求职目标：{meta.get('target', '') or '未指定'}",
             f"> 生成时间：{meta.get('time', '')}",
             f"> 纳入了 {meta.get('n_included', 0)} 个文件/材料，跳过 {meta.get('n_skipped', 0)} 个",
             ""]
    for t in REPORT_ORDER:
        if t not in bundle.contents:
            continue
        parts += [bundle.contents[t].strip(), "", "---", ""]
    return "\n".join(parts)
