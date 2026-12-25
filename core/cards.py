"""八股卡片：模型一张一张地输出 JSON，这里边收边拆，写完一张就能显示一张。

不让模型直接写表格：卡片要分开存、单独记「会了 / 没把握」，从表格里再拆一遍容易错位。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

LEVELS = ["必答", "高频", "加分", "JD 要求", "JD 加分"]     # 目录分组和排序都按这个顺序
JD_LEVELS = {"JD 要求", "JD 加分"}


@dataclass
class Card:
    level: str           # LEVELS 之一
    topic: str           # 知识点
    question: str
    points: list[str]    # 答题要点
    anchor: str = ""     # 在你的项目里；JD 卡片则是从项目引过去怎么说


def to_card(data: object) -> Card | None:
    """字段不全就不要：没有问题或没有答案的卡片没法用。"""
    if not isinstance(data, dict):
        return None

    def text(key: str) -> str:
        v = data.get(key)
        return " ".join(v.split()) if isinstance(v, str) else ""

    raw = data.get("points")
    raw = [raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []
    points = [" ".join(p.split()) for p in raw if isinstance(p, str) and p.strip()]
    level = re.sub(r"\s+", "", text("level")).upper()
    level = {re.sub(r"\s+", "", lv).upper(): lv for lv in LEVELS}.get(level, "高频")
    question = text("question")
    if not question or not points:
        return None
    return Card(level, text("topic") or question[:12], question, points, text("anchor"))


class CardParser:
    """喂进模型的流式输出，吐出已经写完整的卡片。

    只认最外层的 {...}，所以模型多写了代码围栏、数组括号、逗号或开场白都不影响。
    某一张写坏了就跳过它，从下一张接着读。
    """

    _next = re.compile(r"\n\s*\{")

    def __init__(self) -> None:
        self._buf = ""
        self._decoder = json.JSONDecoder()
        self.dropped = 0

    def feed(self, text: str) -> list[Card]:
        self._buf += text
        cards: list[Card] = []
        while True:
            start = self._buf.find("{")
            if start == -1:
                self._buf = ""
                return cards
            try:
                data, end = self._decoder.raw_decode(self._buf, start)
            except json.JSONDecodeError:
                nxt = self._next.search(self._buf, start + 1)
                if nxt is None:                 # 还没写完，等下一段
                    self._buf = self._buf[start:]
                    return cards
                self.dropped += 1               # 后面已经另起一张，说明这张写坏了
                self._buf = self._buf[nxt.start() + 1:]
                continue
            self._buf = self._buf[end:]
            card = to_card(data)
            if card is None:
                self.dropped += 1
            else:
                cards.append(card)


def sort_cards(cards: list[Card]) -> list[Card]:
    return sorted(cards, key=lambda c: LEVELS.index(c.level))


def cards_to_markdown(cards: list[Card]) -> str:
    """下载的 .md 和旧页面用表格显示。"""

    def cell(s: str) -> str:
        return s.replace("|", "\\|")

    def table(rows: list[Card], anchor_title: str) -> list[str]:
        out = [f"| # | 级别 | 知识点 | 问题 | {anchor_title} | 答题要点 |",
               "|---|------|--------|------|----------|----------|"]
        for i, c in enumerate(rows, 1):
            points = "；".join(p.rstrip("；;。") for p in c.points)
            out.append(f"| {i} | {c.level} | {cell(c.topic)} | {cell(c.question)} | "
                       f"{cell(c.anchor)} | {cell(points)} |")
        return out

    cards = sort_cards(cards)
    own = [c for c in cards if c.level not in JD_LEVELS]
    jd = [c for c in cards if c.level in JD_LEVELS]
    lines = ["# 技术栈八股清单", ""]
    if own:
        lines += ["## 项目相关", "", *table(own, "项目锚点"), ""]
    if jd:
        lines += ["## JD 提到、项目未涉及", "", *table(jd, "从项目引过去怎么说"), ""]
    return "\n".join(lines).strip()
