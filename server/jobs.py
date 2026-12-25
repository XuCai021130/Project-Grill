"""生成报告的后台任务。

任务在服务端自己跑，不依赖页面：刷新、关掉页面都不会断，回来接着看。
页面隔一小会儿来问「比我手上的多了什么」（Job.news），所以断线重连也只要从头问一遍。
"""
from __future__ import annotations

import logging
import threading
from contextlib import closing
from dataclasses import asdict, dataclass, field
from typing import Callable

from core.brief import BriefResult, read_materials
from core.config import Settings
from core.llm import LLM, explain_error
from core.reports import REPORT_ORDER, stream_reports
from core.target import JobTarget

from . import db

log = logging.getLogger(__name__)


class Stopped(Exception):
    """用户点了停下，或者项目被删掉了。"""


@dataclass
class Part:
    status: str = "waiting"      # waiting / writing / done / error
    text: str = ""               # 架构梳理、难点亮点：Markdown
    cards: list[dict] = field(default_factory=list)     # 八股
    error: str = ""


class Job:
    def __init__(self, kinds: list[str]):
        self.parts = {k: Part() for k in REPORT_ORDER if k in kinds}
        self.reading: dict | None = None      # 正在读代码：{"done": 3, "total": 9}
        self.error = ""                       # 整个任务失败的原因；单份失败记在 Part 里
        self.ended = False
        self.stop = threading.Event()

    def check(self) -> None:
        if self.stop.is_set():
            raise Stopped

    def news(self, seen: dict) -> dict:
        """seen 记着对方已经有的，返回多出来的部分并更新 seen。没有新内容时返回空的。"""
        ended = self.ended        # 先看结束没有，再收内容，才不会漏掉最后一段
        out: dict = {}
        if self.reading != seen.get("reading"):
            out["reading"] = seen["reading"] = self.reading
        parts = {}
        for kind, p in self.parts.items():
            had = seen.setdefault(kind, {"text": 0, "cards": 0, "status": ""})
            status, text, cards = p.status, p.text[had["text"]:], p.cards[had["cards"]:]
            if text or cards or status != had["status"]:
                parts[kind] = {"status": status, "text": text, "cards": cards, "error": p.error}
                had.update(text=had["text"] + len(text), cards=had["cards"] + len(cards), status=status)
        if parts:
            out["parts"] = parts
        if ended:
            out["ended"] = True
        return out


class Jobs:
    """每个项目同时最多一个任务。"""

    def __init__(self, database: db.Database, make_llms: Callable[[], tuple[LLM, LLM]], cfg: Settings):
        self.db, self.make_llms, self.cfg = database, make_llms, cfg
        self._jobs: dict[int, Job] = {}
        self._lock = threading.Lock()

    def get(self, project_id: int) -> Job | None:
        """正在跑的，或者最近一次跑完的（页面要看它有没有失败）。"""
        return self._jobs.get(project_id)

    def running(self, project_id: int) -> Job | None:
        job = self._jobs.get(project_id)
        return job if job and not job.ended else None

    def start(self, project_id: int, kinds: list[str]) -> bool:
        """已经在跑就不重复开，返回 False。没配好 key 会直接抛 ValueError。"""
        with self._lock:
            if self.running(project_id):
                return False
            llms = self.make_llms()
            job = self._jobs[project_id] = Job(kinds)
        threading.Thread(target=self._run, args=(project_id, job, *llms), daemon=True).start()
        return True

    def stop(self, project_id: int) -> None:
        if job := self.running(project_id):
            job.stop.set()

    def forget(self, project_id: int) -> None:
        """项目删掉了。SQLite 可能把编号给下一个新项目用，旧任务不能留着。"""
        self.stop(project_id)
        self._jobs.pop(project_id, None)

    # ---------------- 下面都在后台线程里 ----------------
    def _run(self, project_id: int, job: Job, llm: LLM, map_llm: LLM) -> None:
        try:
            self._write(project_id, job, llm, map_llm)
        except Stopped:
            pass
        except Exception as e:
            log.exception("生成报告失败")
            job.error = str(e) if isinstance(e, ValueError) else explain_error(e)
        finally:
            job.reading = None
            job.ended = True

    def _write(self, project_id: int, job: Job, llm: LLM, map_llm: LLM) -> None:
        with self.db.connect() as c:
            source = db.report_source(c, project_id)
        if source is None:
            raise Stopped
        material = self._material(project_id, source, job, map_llm)
        job.check()
        material.confirmed = source.confirmed
        target = JobTarget(source.role, source.jd)
        with closing(stream_reports(material, target, list(job.parts), llm)) as events:
            for ev in events:
                job.check()
                part = job.parts[ev.report]
                if ev.kind == "delta":
                    part.text += ev.text
                elif ev.kind == "card":
                    part.cards.append(asdict(ev.card))
                elif ev.kind == "error":
                    part.error = ev.text
                else:
                    self._save(project_id, ev.report, ev.text, part.cards, source)
                part.status = {"done": "done", "error": "error"}.get(ev.kind, "writing")

    def _material(self, project_id: int, source: db.ReportSource, job: Job, map_llm: LLM) -> BriefResult:
        """代码只读一次：材料没变就用上次整理好的，换岗位、换 JD、补答案都不用重读。"""
        with self.db.connect() as c:
            if saved := db.get_brief(c, project_id, source.material_sig):
                return BriefResult(**saved)
            files = db.file_data(c, project_id)

        def progress(_msg: str, done: int, total: int) -> None:
            job.check()
            job.reading = {"done": done, "total": total}

        zips = [f["data"] for f in files if f["kind"] == "zip"]
        if zips:
            job.reading = {"done": 0, "total": 0}       # 正在解压和扫描，还不知道有几个文件
        docs = [(f["name"], f["data"]) for f in files if f["kind"] == "doc"]
        material = read_materials(zips[0] if zips else None, docs, source.description, source.note,
                                  map_llm, self.cfg, progress)
        job.reading = None
        if not material.ready:
            raise ValueError("没有读到能用的内容。检查一下压缩包里有没有源码或文档。")
        with self.db.connect() as c:
            if not material.notes and db.project_exists(c, project_id):   # 有文件没读成，下次就重读
                db.save_brief(c, project_id, source.material_sig, asdict(material))
        return material

    def _save(self, project_id: int, kind: str, text: str, cards: list[dict], source: db.ReportSource) -> None:
        with self.db.connect() as c:
            if not db.project_exists(c, project_id):
                raise Stopped
            db.save_report(c, project_id, kind, text, cards, source)
