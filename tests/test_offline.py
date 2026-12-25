"""离线自测：用 FakeLLM 跑通 整理材料 → 报告 → 模拟面试 整个流程，不需要 API key。"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import scanner
from core.brief import (UNNAMED, build_brief, direct_brief, guess_project_name,
                        materials_signature, read_materials)
from core.cards import CardParser, cards_to_markdown
from core.config import Settings, thinking_for
from core.interviewer import InterviewSession, parse_reply
from core.llm import LLM, explain_error, parse_json_object
from core.prompts import ASK_ONE, FACT_RULES, TODO_MARK, TODO_SKIP
from core.reports import build_prompts, bundle_to_markdown, generate_reports, stream_reports
from core.scanner import scan_project, safe_extract_zip
from core.target import JD_MAX_CHARS, JobTarget


CARD_LINES = """{"level": "必答", "topic": "Redis", "question": "延迟双删为什么要删两次？", "points": ["防止旧值回写"], "anchor": "cache_service"}
{"level": "加分", "topic": "Docker", "question": "镜像为什么要分层？", "points": ["复用缓存", "减小体积"], "anchor": "部署"}
"""


class FakeLLM:
    """按 prompt 里的关键词返回不同假输出，模拟真实调用。"""

    def __init__(self):
        self.calls = 0
        self.prompts = []

    def chat(self, messages, temperature=None, response_format=None, label=""):
        self.calls += 1
        p = messages[-1]["content"]
        self.prompts.append(p)
        if "【点评】" in p or "模拟面试" in p:
            return "【点评】回答说得对，但没有提具体实现。\n【追问】那这个锁超时了会怎样？\n【本轮评分】6/10"
        if "生成架构" in p or "项目架构梳理" in p:
            return "# 项目架构梳理：Campus Mart\n\n## 1. 全貌\n校园二手交易平台。\n\n## 2. 架构图\n```mermaid\nflowchart TD\n  API --> Service --> DB\n```\n\n## 3. 模块职责\n|模块|职责|\n|-|-|\n|api|路由|\n"
        if "难点与亮点" in p:
            return "# 难点与亮点\n## 一、难点\n### 难点 1：防超卖\n- **难在哪**：并发下单\n- **我怎么答**：我用分布式锁+乐观锁\n"
        if "技术栈八股卡片" in p:
            return CARD_LINES
        if "模拟面试拷打" in p:
            return "先说说你这个订单防超卖是怎么做的？"
        return json.dumps({"project_name": "Campus Mart"}, ensure_ascii=False)

    def chat_stream(self, messages, temperature=None, label=""):
        text = self.chat(messages, temperature)
        for i in range(0, len(text), 7):
            yield text[i:i + 7]

    def chat_json(self, messages, temperature=None, label="", required=()):
        self.calls += 1
        p = messages[-1]["content"]
        self.prompts.append(p)
        if "文件路径" in p:
            return {"purpose": "占位摘要", "key_symbols": ["f"], "tech": ["python"],
                    "exposed": "", "facts": ["锁超时 5 秒"], "notes": "可疑点"}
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
    assert br.project_name.startswith("Campus Mart"), br.project_name      # 取自 README 标题
    assert len(br.included_files) > 0
    assert br.has_code and br.ready
    assert "锁超时 5 秒" in br.material_text()    # 文件里的数字要传到报告
    print("   included:", len(br.included_files), "skipped:", len(br.skipped_files))

    target = JobTarget("后端开发")
    bundle = generate_reports(br, target, ["arch", "hard", "grill_q"], llm)
    assert len(bundle.contents) == 3, bundle.errors
    md = bundle_to_markdown(bundle, {"project_name": "Campus Mart", "target": target.label(), "time": "now"})
    assert "技术栈八股清单" in md and "延迟双删为什么要删两次？" in md
    assert [c.topic for c in bundle.cards] == ["Redis", "Docker"]
    print("   md len:", len(md))

    sess = InterviewSession(material=br.material_text(), target=target, llm=llm)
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
    # 岗位和 JD 不参与整理项目材料
    assert all("Kafka" not in p for p in llm.prompts)

    # 没有 JD：八股清单不出第二部分
    llm.prompts.clear()
    generate_reports(br, JobTarget("后端开发"), ["grill_q"], llm)
    assert "JD 要求" not in llm.prompts[-1]

    # 有 JD：JD 原文和第二部分都进 prompt，岗位留空时让模型从 JD 推断
    tgt = JobTarget("", JD)
    llm.prompts.clear()
    generate_reports(br, tgt, ["grill_q"], llm)
    assert "JD 要求" in llm.prompts[-1] and "从项目引过去怎么说" in llm.prompts[-1] and "Kafka" in llm.prompts[-1]
    assert "请从 JD 推断" in llm.prompts[-1]
    assert tgt.label() == "未填写岗位 · 已附 JD"
    assert len(JobTarget("", "x" * 5000).jd) == JD_MAX_CHARS

    # 模拟面试：有 JD 时第 3、6 题问 JD 技能，评分规则跟着上一题的题型走
    sess = InterviewSession(material=br.material_text(), target=tgt, llm=llm)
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
    sess2 = InterviewSession(material=br.material_text(), target=JobTarget("后端开发"), llm=llm)
    sess2.start()
    for _ in range(5):
        sess2.answer("我的回答")
    assert set(sess2.question_kinds) == {"project"}
    assert "JD 技能题平均" not in sess2.summary()
    print("   jd ok, kinds:", sess.question_kinds)


DESC = """千言 · AI 智能助手
项目介绍：基于 LangChain4j 的技术文档问答 Agent，知识库 746 条 Q&A。
- 混合检索：Hit@1 0.47→0.69，上下文精确率 0.83→0.92。
- 会话记忆：Redis + MemoryId，滑动窗口 20 条。"""


def test_text_only():
    """只有文字：原文直用，不压缩，数字不能丢；没有 JD 也要带防编造规则。"""
    llm, cfg = FakeLLM(), Settings()
    br = direct_brief([], DESC, "我是校招", cfg)
    assert br is not None and br.ready and not br.has_code
    assert llm.calls == 0 and br.project_name == "千言 · AI 智能助手"

    bundle = generate_reports(br, JobTarget("Agent 开发"), ["arch", "hard", "grill_q"], llm)
    assert not bundle.errors and llm.calls == 3
    for p in llm.prompts:
        for fact in ("746", "0.47→0.69", "0.83→0.92", "MemoryId", "20 条", "我是校招"):
            assert fact in p, fact
        assert FACT_RULES in p
        assert "关键文件" not in p            # 没有代码，就不该让模型填文件路径
        assert "对应 JD" not in p             # 没有 JD，就不该让模型标注对应关系
    # 三份报告互相看不到，【待你确认】只许一份标，不然同一件事会重复
    assert sum(TODO_MARK in p for p in llm.prompts) == 1 and sum(TODO_SKIP in p for p in llm.prompts) == 2

    sess = InterviewSession(material=br.material_text(), target=JobTarget(), llm=llm)
    sess.start()
    sess.answer("回答")
    assert all("0.47→0.69" in p and ASK_ONE in p for p in llm.prompts[-2:])

    # 文档和粘贴的文字合在一起；太长或没有内容时改走压缩
    two = direct_brief([("简历.md", "用了 Kafka".encode("gbk"))], DESC, "", cfg)
    assert "用了 Kafka" in two.source_text and "746" in two.source_text
    assert direct_brief([], "长" * (cfg.direct_text_chars + 1), "", cfg) is None
    assert direct_brief([], "  ", "", cfg) is None
    print("   text-only ok, model calls:", 3)


def test_code_keeps_description():
    """有代码时，用户写的描述也要原样传到报告里，并且不为它多调一次摘要。"""
    root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sample", "demo-app"))
    llm = FakeLLM()
    ticks = []
    br = build_brief(scan_project(root), llm, Settings(), pasted_text=DESC,
                     progress_cb=lambda msg, done, total: ticks.append((done, total)))
    assert llm.calls == 9                     # 9 个文件各一次，没有别的调用
    assert ticks == [(i, 9) for i in range(1, 10)]
    assert br.project_name == "千言 · AI 智能助手"      # 用户写的名字优先于 README
    assert "0.47→0.69" in br.material_text() and "order_service.py" in br.material_text()
    llm.prompts.clear()
    generate_reports(br, JobTarget(), ["arch"], llm)
    assert "关键文件" in llm.prompts[0]
    print("   code + description ok")


def test_map_failures():
    root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sample", "demo-app"))

    class Flaky(FakeLLM):
        bad = "文件路径：app/main.py"

        def chat_json(self, messages, temperature=None, label="", required=()):
            if self.bad in messages[-1]["content"]:
                raise TimeoutError("超时")
            return super().chat_json(messages)

    br = build_brief(scan_project(root), Flaky(), Settings())
    assert br.ready and "app/main.py" in br.skipped_files and len(br.included_files) == 8
    assert any("app/main.py" in n for n in br.notes)

    dead = Flaky()
    dead.bad = "文件路径"                      # 全部失败：把错误报出来，不能装作成功
    try:
        build_brief(scan_project(root), dead, Settings())
        raise AssertionError("全部失败时应该报错")
    except TimeoutError:
        pass

    tight = build_brief(scan_project(root), FakeLLM(), Settings(map_token_budget=1500))
    assert 0 < len(tight.included_files) < 9 and len(tight.included_files) + len(tight.skipped_files) == 9
    print("   failures ok, tight budget read:", len(tight.included_files))


def test_stream_reports():
    br = direct_brief([], DESC, "", Settings())
    every = ["arch", "hard", "grill_q"]

    # 三份必须同时在跑：互相等到齐了才放行，如果是排队执行就会超时报错
    class Together(FakeLLM):
        gate = threading.Barrier(3, timeout=5)

        def chat_stream(self, messages, temperature=None, label=""):
            self.gate.wait()
            yield from super().chat_stream(messages)

    live, done, cards = {}, {}, []
    for ev in stream_reports(br, JobTarget(), every, Together()):
        assert ev.kind != "error", ev.text
        if ev.kind == "delta":
            live[ev.report] = live.get(ev.report, "") + ev.text
        elif ev.kind == "card":
            cards.append(ev.card)
        else:
            done[ev.report] = ev.text
    assert set(done) == set(every) and set(live) == {"arch", "hard"}
    assert all(live[t].strip() == done[t] for t in live)
    assert len(cards) == 2 and done["grill_q"] == cards_to_markdown(cards)

    # 一份失败，另外两份照常
    class OneBad(FakeLLM):
        def chat_stream(self, messages, temperature=None, label=""):
            if label == "难点和亮点":
                raise RuntimeError("限流")
            yield from super().chat_stream(messages)

    b = generate_reports(br, JobTarget(), every, OneBad())
    assert set(b.contents) == {"arch", "grill_q"} and "限流" in b.errors["hard"]

    # 八股一张卡片都没拆出来：要报错，不能显示成一份空的
    class NoCards(FakeLLM):
        def chat_stream(self, messages, temperature=None, label=""):
            yield "抱歉，我没法出题。"

    assert "grill_q" in generate_reports(br, JobTarget(), ["grill_q"], NoCards()).errors

    # 用户中途离开：后台要停下来，不能一直花 token
    stopped = threading.Event()

    class Endless(FakeLLM):
        def chat_stream(self, messages, temperature=None, label=""):
            try:
                while True:
                    yield "字"
            finally:
                stopped.set()

    gen = stream_reports(br, JobTarget(), ["arch"], Endless())
    next(gen)
    gen.close()
    assert stopped.wait(5), "停止读取后，后台线程没有停"
    print("   streaming ok")


def test_cards():
    def parse(text, size):
        p, out = CardParser(), []
        for i in range(0, len(text), size):
            out += p.feed(text[i:i + size])
        return [c.topic for c in out], p.dropped

    one, two = CARD_LINES.strip().splitlines()
    bad = '{"level": "必答", "topic": "坏的", "question": "他说"好"吗？", "points": ["x"]}'
    cases = [
        (CARD_LINES, (["Redis", "Docker"], 0)),
        ("好的，卡片如下：\n```json\n[" + one + ",\n" + two + "]\n```", (["Redis", "Docker"], 0)),
        (json.dumps([json.loads(one), json.loads(two)], ensure_ascii=False, indent=2), (["Redis", "Docker"], 0)),
        (one + "\n" + bad + "\n" + two, (["Redis", "Docker"], 1)),            # 中间一张写坏，不影响后面
        (one + '\n{"topic": "没答案", "question": "？", "points": []}', (["Redis"], 1)),
        (one + '\n{"level": "高频", "topic": "没写完', (["Redis"], 0)),
        ("没有卡片", ([], 0)),
    ]
    for text, want in cases:
        for size in (1, 7, 10_000):                                          # 切成多碎都一样
            assert parse(text, size) == want, (text[:40], size, parse(text, size))

    p = CardParser()
    cards = p.feed(two + "\n" + one.replace("必答", "jd要求").replace("cache_service", "没用过 | 但是"))
    md = cards_to_markdown(cards)
    assert cards[1].level == "JD 要求" and "## JD 提到、项目未涉及" in md
    assert "没用过 \\| 但是" in md                                             # 竖线不能把表格撑破
    print("   cards ok")


def test_reply():
    r = parse_reply("【点评】说到了锁。\n【追问】锁超时了会怎样？\n【本轮评分】6.5/10（缺细节）")
    assert (r.comment, r.question, r.score) == ("说到了锁。", "锁超时了会怎样？", 6.5)
    r = parse_reply("【点评】还行。\n【追问】为什么？")                          # 漏了评分，问题也要拿得到
    assert (r.question, r.score) == ("为什么？", None)
    assert parse_reply("先说说防超卖怎么做的？").question == "先说说防超卖怎么做的？"
    assert parse_reply("【点评】还行。\n【本轮评分】5/10").question == ""
    print("   reply ok")


def test_json_format():
    need = ("project_name", "facts")
    good = '{"project_name": "A", "facts": []}'
    assert parse_json_object(good, need)["project_name"] == "A"
    assert parse_json_object("[" + good + "]", need)["project_name"] == "A"       # 被数组包了一层
    assert parse_json_object("```json\n" + good + "\n```", need)["project_name"] == "A"
    assert parse_json_object('[{"question": "出题了"}]', need) is None            # 答非所问
    assert parse_json_object("不是 JSON", need) is None

    class Scripted(LLM):
        """不联网，按顺序返回准备好的回答。"""
        def __init__(self, *replies):
            super().__init__("fake", "", "fake")
            self.replies, self.seen = list(replies), []

        def chat(self, messages, temperature=None, response_format=None, label=""):
            self.seen.append(messages)
            return self.replies.pop(0)

    ask = [{"role": "user", "content": "整理"}]
    llm = Scripted('[{"question": "出题了"}]', good)
    assert llm.chat_json(ask, required=need)["project_name"] == "A"
    assert "project_name" in llm.seen[1][-1]["content"] and len(ask) == 1         # 重答时说明缺什么
    assert "_raw" in Scripted("坏", "还是坏").chat_json(ask, required=need)

    # 摘要一直不合格：算作没读成，坏数据不往下传
    class BadMap(FakeLLM):
        def chat_json(self, messages, temperature=None, label="", required=()):
            return {"_raw": "坏数据"}

    scan = scan_project(os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sample", "demo-app")))
    try:
        build_brief(scan, BadMap(), Settings())
        raise AssertionError("一个文件都没读成时应该报错")
    except ValueError:
        pass
    empty = build_brief(scan_project(tempfile.mkdtemp()), FakeLLM(), Settings())
    assert not empty.ready                    # 空项目：不可用，页面会提示
    print("   json format ok")


def test_thinking():
    assert thinking_for("qwen4-max", None) is False      # 千问默认关掉，不然首字很慢
    assert thinking_for("qwen4-max", True) is True       # 明确设置了就听用户的
    assert thinking_for("gpt-4o-mini", None) is None     # 别的模型不传这个参数
    print("   thinking ok")


def test_guess_name():
    for text, want in [
        ("# 校园二手平台\n介绍……", "校园二手平台"),
        ("项目名称：千言\n技术栈：Java", "千言"),
        ("这是项目描述千言 · AI 智能助手\n项目介绍：……", "千言 · AI 智能助手"),
        ("我做了一个基于 FastAPI 的平台，支持下单和支付。", UNNAMED),
        ("", UNNAMED),
    ]:
        assert guess_project_name(text) == want, (text, guess_project_name(text))
    print("   names ok")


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


def test_zip_safety():
    """压缩包不可信：不能写到目标文件夹外面，也不能解出一大堆东西。"""
    base = tempfile.mkdtemp()
    outside, dest = os.path.join(base, "outside.txt"), os.path.join(base, "in", "side")
    zpath = os.path.join(base, "bad.zip")
    with zipfile.ZipFile(zpath, "w") as z:
        for name in ("../../outside.txt", "..\\..\\outside.txt", "/outside.txt", outside, "C:outside.txt", "a/../../../outside.txt"):
            z.writestr(zipfile.ZipInfo(name), "坏")
        z.writestr("node_modules/x/index.js", "1")
        z.writestr("src/app.py", "print(1)")
        z.writestr("src/app.py/挡路.txt", "和上面的文件同名，建不了文件夹")
        info = zipfile.ZipInfo("doc/x.md")
        z.writestr(info, "中文名")
    # Windows 自带的压缩：文件名是 GBK，而且不标明
    raw = open(zpath, "rb").read().replace(b"doc/x.md", "说明.md".encode("gbk") + b"x")
    open(zpath, "wb").write(raw)
    safe_extract_zip(zpath, dest)
    found = sorted(os.path.relpath(os.path.join(d, f), base).replace("\\", "/") for d, _, fs in os.walk(base) for f in fs)
    assert found == ["bad.zip", "in/side/src/app.py", "in/side/说明.mdx"], found
    scanner.MAX_UNZIP_BYTES, old = 3, scanner.MAX_UNZIP_BYTES
    try:
        safe_extract_zip(zpath, os.path.join(base, "big"))
        raise AssertionError("超过上限应该报错")
    except ValueError as e:
        assert "太大" in str(e)
    finally:
        scanner.MAX_UNZIP_BYTES = old
    print("   zip safety ok")


def test_read_materials():
    """整理材料的入口：重名的 README 都要读到，后来确认的答案要进 prompt。"""
    zpath = os.path.join(tempfile.mkdtemp(), "p.zip")
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("README.md", "# 压缩包里的说明\n" * 6)
        z.writestr("prod.env", "PASSWORD=不能读\n" * 9)
    llm = FakeLLM()
    seen = []
    br = read_materials(open(zpath, "rb").read(), [("README.md", "单独传的说明\n".encode() * 6)], "一段描述", "",
                        llm, Settings(), lambda msg, done, total: seen.append((done, total)))
    assert br.has_code and br.source_text == "一段描述" and seen[-1] == (2, 2), seen
    sent = "\n".join(llm.prompts)
    assert "压缩包里的说明" in sent and "单独传的说明" in sent and "不能读" not in sent + br.material_text()
    assert read_materials(None, [], "只有描述", "", llm, Settings()).source_text == "只有描述" and llm.calls == 2
    assert "后来确认" not in br.material_text()
    locked = bytearray(open(zpath, "rb").read())
    locked[6] |= 1; locked[locked.index(b"PK\1\2") + 8] |= 1          # 标成加了密码
    try:
        read_materials(bytes(locked), [], "", "", llm, Settings())
        raise AssertionError("加密的压缩包应该报错")
    except ValueError as e:
        assert "密码" in str(e)
    br.confirmed = [("锁多久超时", "5 秒")]
    assert "问：锁多久超时　答：5 秒" in br.material_text()
    hard = build_prompts(br, JobTarget(), ["arch", "hard"])
    assert "  - 锁多久超时\n" in hard["hard"] and "最多标 5 处" in hard["hard"] and "最多标" not in hard["arch"]

    def cancel(*_):
        raise KeyboardInterrupt
    try:
        read_materials(open(zpath, "rb").read(), [], "", "", llm, Settings(), cancel)
        raise AssertionError("中途停下应该立刻抛出来")
    except KeyboardInterrupt:
        pass
    print("   materials ok")


def test_explain_error():
    class Status(Exception):
        def __init__(self, code):
            super().__init__("raw")
            self.status_code = code

    class APITimeoutError(Exception):
        pass
    assert "OPENAI_API_KEY" in explain_error(Status(401)) and "OPENAI_MODEL" in explain_error(Status(404))
    assert "余额" in explain_error(Status(429)) and "故障" in explain_error(Status(503))
    assert "没有回应" in explain_error(APITimeoutError()) and explain_error(RuntimeError("原话")) == "原话"
    assert explain_error(RuntimeError()) == "RuntimeError"
    print("   errors ok")


if __name__ == "__main__":
    print("test_scan"); test_scan()
    print("test_pipeline"); test_pipeline()
    print("test_text_only"); test_text_only()
    print("test_code_keeps_description"); test_code_keeps_description()
    print("test_map_failures"); test_map_failures()
    print("test_stream_reports"); test_stream_reports()
    print("test_cards"); test_cards()
    print("test_reply"); test_reply()
    print("test_json_format"); test_json_format()
    print("test_thinking"); test_thinking()
    print("test_guess_name"); test_guess_name()
    print("test_jd_target"); test_jd_target()
    print("test_materials_signature"); test_materials_signature()
    print("test_zip"); test_zip()
    print("test_zip_safety"); test_zip_safety()
    print("test_read_materials"); test_read_materials()
    print("test_explain_error"); test_explain_error()
    print("ALL OK")
