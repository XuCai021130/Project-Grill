"""报告生成：架构梳理 / 难点亮点 / 技术栈八股。三者共用同一份 ProjectBrief。"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from .llm import LLM
from .prompts import (ARCH_REPORT_PROMPT, GRILL_JD_SECTION, GRILL_QUESTIONS_PROMPT,
                      HARD_REPORT_PROMPT)
from .target import JobTarget

REPORT_TYPES = {
    "arch": "项目架构梳理图",
    "hard": "难点和亮点",
    "grill_q": "项目与技术栈相关八股问题清单",
}
REPORT_ORDER = ["arch", "hard", "grill_q"]


@dataclass
class ReportBundle:
    selected: list[str]
    contents: dict[str, str] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)


def _brief_text(brief: dict) -> str:
    return json.dumps(brief, ensure_ascii=False, indent=1)


def generate_reports(brief: dict, target: JobTarget, types: list[str], llm: LLM,
                     progress_cb=None) -> ReportBundle:
    bundle = ReportBundle(selected=[t for t in REPORT_ORDER if t in types])
    btxt = _brief_text(brief)
    tgt = target.prompt_block()
    jd_section = GRILL_JD_SECTION if target.has_jd else ""
    pro_mapping = {
        "arch": (ARCH_REPORT_PROMPT, {"target": tgt, "brief": btxt}),
        "hard": (HARD_REPORT_PROMPT, {"target": tgt, "brief": btxt}),
        "grill_q": (GRILL_QUESTIONS_PROMPT, {"target": tgt, "brief": btxt,
                                             "jd_section": jd_section}),
    }
    for t in bundle.selected:
        tmpl, slots = pro_mapping[t]
        if progress_cb:
            progress_cb(f"正在生成：{REPORT_TYPES[t]}")
        try:
            prompt = tmpl.format(**slots)
            bundle.contents[t] = llm.chat([{"role": "user", "content": prompt}], temperature=0.4)
        except Exception as e:  # 单个报告失败不打断其它
            bundle.errors[t] = f"{type(e).__name__}: {e}"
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
