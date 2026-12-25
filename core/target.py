"""求职目标：目标岗位（自由填写）+ 岗位 JD（粘贴原文）。

只用于报告和模拟面试，不参与整理项目材料：换一份 JD 不必重新压缩代码库。
通用的防编造规则在 prompts.FACT_RULES，没有 JD 时也生效；这里只放和 JD 有关的部分。
"""
from __future__ import annotations

from dataclasses import dataclass

JD_MAX_CHARS = 3000

JD_RULES = """阅读 JD 的规则：
- 核心要求：JD 里用"要求 / 必须 / 熟悉 / 精通 / 掌握"等措辞的技能。
- 加分项：用"优先 / 加分 / 了解 / 有……经验者优先"等措辞的技能。
- 严禁为了贴合 JD 编造经历：候选人没写过的技术，一律视为"项目未涉及"。可以讲原理、讲怎么从项目里相近的实现引过去，但绝不能写成或暗示候选人在项目里用过。"""


@dataclass
class JobTarget:
    role: str = ""
    jd: str = ""

    def __post_init__(self):
        self.role = (self.role or "").strip()
        self.jd = (self.jd or "").strip()[:JD_MAX_CHARS]

    @property
    def has_jd(self) -> bool:
        return bool(self.jd)

    def label(self) -> str:
        """界面和报告头部显示用，如：Java 后端实习 · 已附 JD"""
        parts = [self.role or "未填写岗位"]
        if self.has_jd:
            parts.append("已附 JD")
        return " · ".join(parts)

    def prompt_block(self) -> str:
        """放进 prompt 的【求职目标】段落。"""
        if not self.role and not self.jd:
            return "未指定目标岗位，也没有 JD。按项目本身用到的技术栈出题，不偏向特定岗位。"
        lines = [f"目标岗位：{self.role or '未填写（请从 JD 推断）'}"]
        if self.jd:
            lines += ["", "岗位 JD 原文（用户粘贴）：", '"""', self.jd, '"""', "", JD_RULES]
        return "\n".join(lines)
