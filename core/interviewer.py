"""⭐ 独立功能：AI 模拟面试拷打（多轮对话）。

设计：
  - 面试官看到项目材料（含候选人原文）+ 求职目标 + 对话历史，保证追问连贯
  - 每轮候选人回答后，模型自己先评估再追问，输出【点评】【追问】【本轮评分】
  - 有 JD 时，每第 3 个问题转向"JD 核心要求、项目没涉及"的技能（约占三分之一），
    题型由代码排定而不是交给模型，比例才稳定；两类题的评分标准不同
  - 结束时按评分累积给一份总结，有 JD 时项目题与 JD 题分开算平均分
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .llm import LLM
from .prompts import (ASK_ONE, INTERVIEW_JUDGE_PROMPT, INTERVIEW_START_PROMPT, NEXT_RULES,
                      SCORING_RULES)
from .target import JobTarget

SCORE_RE = re.compile(r"【本轮评分】\s*(\d+(?:\.\d+)?)\s*/\s*10")
PART_RE = re.compile(r"【(点评|追问|本轮评分)】(.*?)(?=【(?:点评|追问|本轮评分)】|\Z)", re.S)
JD_EVERY = 3  # 有 JD 时，第 3、6、9…… 个问题问 JD 技能


@dataclass
class Reply:
    """面试官一轮说的话，拆开后界面可以把点评和分数放到回答旁边。"""
    question: str
    comment: str = ""
    score: float | None = None


def parse_reply(text: str) -> Reply:
    """第一轮只有问题、没有标记，整段都是问题。"""
    parts = {name: body.strip() for name, body in PART_RE.findall(text)}
    m = SCORE_RE.search(text)
    return Reply(question=parts.get("追问", "" if parts else text.strip()),
                 comment=parts.get("点评", ""), score=float(m.group(1)) if m else None)


@dataclass
class InterviewSession:
    material: str            # BriefResult.material_text()
    target: JobTarget
    llm: LLM
    # 对话历史：[(role, content)]  role: 'interviewer' | 'candidate'
    history: list[tuple[str, str]] = field(default_factory=list)
    scores: list[float] = field(default_factory=list)
    score_kinds: list[str] = field(default_factory=list)      # 与 scores 一一对应
    question_kinds: list[str] = field(default_factory=list)   # 每个问题的题型
    round: int = 0

    def kind_of_question(self, n: int) -> str:
        """第 n 个问题（从 1 数）的题型。"""
        if self.target.has_jd and n % JD_EVERY == 0:
            return "jd"
        return "project"

    def start(self) -> str:
        prompt = INTERVIEW_START_PROMPT.format(
            material=self.material,
            target=self.target.prompt_block(),
            ask_one=ASK_ONE,
        )
        q = self.llm.chat([{"role": "user", "content": prompt}], temperature=0.6, label="面试开场")
        self.round = 1
        self.question_kinds.append(self.kind_of_question(1))
        self.history.append(("interviewer", q))
        return q

    def _history_text(self) -> str:
        lines = []
        for role, content in self.history[-8:]:
            name = "面试官" if role == "interviewer" else "候选人"
            lines.append(f"{name}：{content}")
        return "\n".join(lines)

    def answer(self, text: str) -> str:
        """提交一轮回答，返回面试官的点评+追问。"""
        answer = (text or "").strip()
        if not answer:
            return self.current_question()
        prev_q = self.current_question()
        prev_kind = self.question_kinds[-1] if self.question_kinds else "project"
        next_kind = self.kind_of_question(len(self.question_kinds) + 1)
        self.history.append(("candidate", answer))

        prompt = INTERVIEW_JUDGE_PROMPT.format(
            material=self.material,
            target=self.target.prompt_block(),
            history=self._history_text(),
            answer=answer,
            scoring_rule=SCORING_RULES[prev_kind],
            next_rule=NEXT_RULES[next_kind],
            ask_one=ASK_ONE,
        )
        # 把上一问也带入，避免模型忘掉
        msg = f"你刚才问的问题是：{prev_q}\n\n{prompt}"
        out = self.llm.chat([{"role": "user", "content": msg}], temperature=0.6,
                            label=f"面试第 {self.round} 轮")
        score = parse_reply(out).score
        if score is not None:
            self.scores.append(score)
            self.score_kinds.append(prev_kind)
        self.round += 1
        self.question_kinds.append(next_kind)
        self.history.append(("interviewer", out))
        return out

    def current_question(self) -> str:
        for role, content in reversed(self.history):
            if role == "interviewer":
                return parse_reply(content).question or content.strip()
        return ""

    def _avg(self, kind: str | None = None) -> float | None:
        xs = [s for s, k in zip(self.scores, self.score_kinds) if kind is None or k == kind]
        return sum(xs) / len(xs) if xs else None

    def summary(self) -> str:
        avg = self._avg()
        lines = ["## 模拟面试小结", "",
                 f"- 求职目标：{self.target.label()}",
                 f"- 完成轮次：{max(self.round - 1, 0)}",
                 f"- 每轮评分：{', '.join(f'{s:g}' for s in self.scores) or '—'}",
                 f"- 平均分：{avg:.1f}/10" if avg is not None else "- 平均分：—"]
        if self.target.has_jd:
            for kind, name in (("project", "项目题"), ("jd", "JD 技能题")):
                a = self._avg(kind)
                lines.append(f"- {name}平均：{a:.1f}/10" if a is not None else f"- {name}平均：—")
        lines += ["", "### 逐轮复盘", ""]
        for i, (role, content) in enumerate(self.history):
            if role == "candidate":
                lines.append(f"**第 {i // 2 + 1} 轮回答**：{content[:400]}")
                if (i + 1) < len(self.history):
                    lines.append(f"> {self.history[i + 1][1][:600]}")
                lines.append("")
        return "\n".join(lines)
