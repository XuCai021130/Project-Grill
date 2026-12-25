"""离线自测：用 FakeLLM 跑通 扫描 → 档案 → 报告 → 拷打 全链路，不需要 API key。"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.brief import build_brief, materials_signature
from core.config import Settings
from core.interviewer import InterviewSession
from core.reports import generate_reports, bundle_to_markdown
from core.scanner import scan_project, safe_extract_zip
from core.target import JD_MAX_CHARS, JobTarget


class FakeLLM:
    """按 prompt 里的关键词返回不同假输出，模拟真实调用。"""

    def __init__(self):
        self.calls = 0
        self.prompts = []

    def chat(self, messages, temperature=None, response_format=None):
        self.calls += 1
        p = messages[-1]["content"]
        self.prompts.append(p)
        if "【点评】" in p or "模拟面试" in p:
            return "【点评】回答说得对，但没有提具体实现。\n【追问】那这个锁超时了会怎样？\n【本轮评分】6/10（缺少细节）"
        if "生成架构" in p or "项目架构梳理" in p:
            return "# 项目架构梳理：Campus Mart\n\n## 1. 全貌\n校园二手交易平台。\n\n## 2. 架构图\n```mermaid\nflowchart TD\n  API --> Service --> DB\n```\n\n## 3. 模块职责\n|模块|职责|\n|-|-|\n|api|路由|\n"
        if "难点与亮点" in p:
            return "# 难点与亮点\n## 一、难点\n### 难点 1：防超卖\n- **难在哪**：并发下单\n- **我怎么答**：我用分布式锁+乐观锁\n"
        if "技术栈八股清单" in p or "| # | 知识点 |" in p:
            return "# 技术栈八股清单\n\n| # | 知识点 | 问题 | 项目锚点 | 答题要点 |\n|---|--------|------|----------|----------|\n| 1 | Redis | 双删延迟为什么 | cache_service | 防半旧值 |\n"
        if "模拟面试拷打" in p:
            return "先说说你这个订单防超卖是怎么做的？"
        return json.dumps({"project_name": "Campus Mart"}, ensure_ascii=False)

    def chat_json(self, messages, temperature=None):
        self.calls += 1
        p = messages[-1]["content"]
        self.prompts.append(p)
        if "文件路径" in p:
            return {"purpose": "占位摘要", "key_symbols": ["f"], "tech": ["python"],
                    "exposed": "", "notes": "可疑点"}
        if "项目档案" in p:
            return {
                "project_name": "Campus Mart",
                "one_liner": "校园二手交易平台",
                "tech_stack": ["FastAPI", "PostgreSQL", "Redis", "Celery", "Vue3"],
                "modules": [{"name": "api", "role": "路由", "key_files": ["app/api/order.py"],
                             "depends_on": ["service"]},
                            {"name": "service", "role": "业务", "key_files": ["app/service/order_service.py"],
                             "depends_on": ["model"]}],
                "flows": [{"name": "下单支付", "steps": ["加锁", "扣库存", "支付回调"], "files": ["app/service/order_service.py"]}],
                "architecture_notes": "三层架构",
                "mermaid": "flowchart TD\n  API --> Service --> DB",
                "hard_points": [{"point": "防超卖", "why_hard": "并发", "where": "order_service.py",
                                 "evidence": "Redis 锁 + version 乐观锁"}],
                "highlights": [{"point": "延迟双删", "why": "缓存一致"}],
                "likely_questions": [{"topic": "Redis 分布式锁", "question": "锁超时怎么办",
                                      "anchor": "order_service.create_order",
                                      "answer_outline": ["超时=锁失效", "看门狗", "续期"]}],
            }
        return {}


def test_scan():
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sample", "demo-app")
    scan = scan_project(os.path.abspath(root), max_files=30)
    assert scan.total_files >= 8, scan.total_files
    assert "README.md" in [f.path for f in scan.files]
    top = [f.path for f in sorted([f for f in scan.files if not f.skipped], key=lambda x: -x.score)[:5]]
    print("   top files:", top)
    assert top[0].lower().endswith("readme.md"), top
    print("   tree lines:", len(scan.tree_text.splitlines()))


def test_pipeline():
    root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sample", "demo-app"))
    scan = scan_project(root, max_files=30)
    cfg = Settings()
    llm = FakeLLM()
    br = build_brief(scan, llm, cfg, user_note="重点讲订单")
    assert br.brief["project_name"] == "Campus Mart"
    assert len(br.included_files) > 0
    print("   included:", len(br.included_files), "skipped:", len(br.skipped_files))

    target = JobTarget("后端开发")
    bundle = generate_reports(br.brief, target, ["arch", "hard", "grill_q"], llm)
    assert len(bundle.contents) == 3, bundle.errors
    md = bundle_to_markdown(bundle, {"project_name": "Campus Mart", "target": target.label(), "time": "now"})
    assert "技术栈八股清单" in md
    print("   md len:", len(md))

    sess = InterviewSession(brief=br.brief, target=target, llm=llm)
    q = sess.start()
    assert q
    out = sess.answer("我用 Redis 分布式锁加乐观锁")
    assert "【点评】" in out
    assert sess.scores == [6.0]
    print("   interview ok, scores:", sess.scores, "summary len:", len(sess.summary()))


JD = """岗位职责：负责交易系统后端开发。
任职要求：熟悉 Java、Spring Boot；熟悉 Kafka 等消息队列；掌握 MySQL 调优。
加分项：有 K8s 使用经验者优先。"""


def test_jd_target():
    root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sample", "demo-app"))
    scan = scan_project(root, max_files=30)
    llm = FakeLLM()
    br = build_brief(scan, llm, Settings(), user_note="")
    # 岗位和 JD 不进项目档案
    assert all("Kafka" not in p for p in llm.prompts)

    # 没有 JD：八股清单不出第二部分
    llm.prompts.clear()
    generate_reports(br.brief, JobTarget("后端开发"), ["grill_q"], llm)
    assert "JD 核心要求、项目未涉及" not in llm.prompts[-1]

    # 有 JD：JD 原文和第二部分都进 prompt，岗位留空时让模型从 JD 推断
    tgt = JobTarget("", JD)
    llm.prompts.clear()
    generate_reports(br.brief, tgt, ["grill_q"], llm)
    assert "JD 核心要求、项目未涉及" in llm.prompts[-1] and "Kafka" in llm.prompts[-1]
    assert "请从 JD 推断" in llm.prompts[-1]
    assert tgt.label() == "未填写岗位 · 已附 JD"
    assert len(JobTarget("", "x" * 5000).jd) == JD_MAX_CHARS

    # 模拟面试：有 JD 时第 3、6 题问 JD 技能，评分规则跟着上一题的题型走
    sess = InterviewSession(brief=br.brief, target=tgt, llm=llm)
    sess.start()
    for _ in range(5):
        sess.answer("我的回答")
    assert sess.question_kinds == ["project", "project", "jd", "project", "project", "jd"], sess.question_kinds
    assert sess.score_kinds == ["project", "project", "jd", "project", "project"]
    judge_prompts = [p for p in llm.prompts if "评分标准" in p]
    assert "这一问转向 JD" in judge_prompts[1]          # 第 2 题答完，下一题是 JD 题
    assert "没用过不扣分" in judge_prompts[2]           # 第 3 题是 JD 题，按 JD 标准评分
    summ = sess.summary()
    assert "JD 技能题平均" in summ and "项目题平均" in summ

    # 没有 JD：全是项目题，小结不分题型
    sess2 = InterviewSession(brief=br.brief, target=JobTarget("后端开发"), llm=llm)
    sess2.start()
    for _ in range(5):
        sess2.answer("我的回答")
    assert set(sess2.question_kinds) == {"project"}
    assert "JD 技能题平均" not in sess2.summary()
    print("   jd ok, kinds:", sess.question_kinds)


def test_materials_signature():
    a = materials_signature(b"zip", [("a.md", b"1"), ("b.md", b"2")], "粘贴", "备注")
    # 文档顺序不同、首尾空白不同，指纹不变
    assert a == materials_signature(b"zip", [("b.md", b"2"), ("a.md", b"1")], " 粘贴 ", "备注")
    # 任何材料或补充说明变化，指纹都变
    assert a != materials_signature(b"zip2", [("a.md", b"1"), ("b.md", b"2")], "粘贴", "备注")
    assert a != materials_signature(b"zip", [("a.md", b"1")], "粘贴", "备注")
    assert a != materials_signature(b"zip", [("a.md", b"1"), ("b.md", b"2")], "粘贴", "新备注")
    print("   signature ok")


def test_zip():
    base = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sample"))
    src = os.path.join(base, "demo-app")
    zpath = os.path.join(tempfile.mkdtemp(), "demo.zip")
    shutil.make_archive(zpath[:-4], "zip", src)
    dest = tempfile.mkdtemp()
    safe_extract_zip(zpath, dest)
    assert any("README.md" in f for _, _, fs in os.walk(dest) for f in fs)
    scan = scan_project(dest)
    assert scan.total_files >= 8
    print("   zip ok, files:", scan.total_files)


if __name__ == "__main__":
    print("test_scan"); test_scan()
    print("test_pipeline"); test_pipeline()
    print("test_jd_target"); test_jd_target()
    print("test_materials_signature"); test_materials_signature()
    print("test_zip"); test_zip()
    print("ALL OK, fake calls:", FakeLLM().calls)
