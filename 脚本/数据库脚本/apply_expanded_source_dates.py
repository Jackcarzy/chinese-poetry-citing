"""Add provisional dates for source works first connected by the expanded corpora."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path


LIB = Path(__file__).resolve().parent
DB = LIB / "tang300_citation_library.sqlite"
SOURCE_ID = "src:expanded-source-date-proxy"

RANGES = {
    "先秦": (-500, -221), "春秋战国": (-770, -221), "战国": (-475, -221),
    "秦": (-221, -207), "汉": (-202, 220), "三国": (220, 280),
    "晋": (265, 420), "南北朝": (386, 589), "隋": (581, 618),
    "唐": (618, 907), "五代十国": (907, 979), "宋": (960, 1279),
    "元": (1271, 1368), "明": (1368, 1644), "清": (1644, 1912),
}
PREFIXES = [
    (r"^(?:旧题)?唐", "唐"), (r"^五代|^后蜀", "五代十国"),
    (r"^宋", "宋"), (r"^元", "元"), (r"^明", "明"), (r"^清", "清"),
    (r"^南朝|^北朝", "南北朝"), (r"^隋", "隋"), (r"^晋", "晋"),
    (r"^三国", "三国"), (r"^汉", "汉"), (r"^秦", "秦"),
    (r"^战国", "战国"), (r"^先秦", "先秦"),
]
MANUAL = {
    "书言故事": "宋", "北史": "唐", "宋史": "元", "宋高僧传": "宋",
    "小学绀珠": "宋", "小说": "南北朝", "尹文子": "战国", "太真外传": "宋",
    "新五代史": "宋", "旧唐书": "五代十国", "景德传灯录": "宋",
    "竹书纪年": "战国", "维摩经": "晋", "路史": "宋", "八月十五看潮五绝": "宋",
}


def stable_id(work_id: str) -> str:
    return "date:expanded-source:" + hashlib.sha1(work_id.encode("utf-8")).hexdigest()[:18]


db = sqlite3.connect(DB)
db.row_factory = sqlite3.Row
db.execute("PRAGMA foreign_keys=ON")
db.execute(
    """
    INSERT OR REPLACE INTO source_record
    (source_id,title,project,url,license,accessed_on,citation_text,notes)
    VALUES (?,?,?,?,?,?,?,?)
    """,
    (
        SOURCE_ID, "扩展语料新增典源年代代理", "典故例句题署与朝代归属初筛", None, None,
        "2026-08-15", "由典故资源例句开头的朝代题署、同题作品朝代或通行成书时代推定。",
        "仅用于时间图定位；所有结果均标记为 possible。",
    ),
)
db.execute("DELETE FROM date_assertion WHERE source_id=?", (SOURCE_ID,))

rows = db.execute(
    """
    SELECT w.work_id,w.title,group_concat(DISTINCT a.source_content) samples
    FROM work w JOIN intertext_edge e ON e.cited_work_id=w.work_id AND e.confidence>0.9
    LEFT JOIN allusion a ON a.allusion_id=e.allusion_id
    LEFT JOIN date_assertion d ON d.work_id=w.work_id
    WHERE d.work_id IS NULL
    GROUP BY w.work_id,w.title ORDER BY w.title
    """
).fetchall()

methods = {}
for row in rows:
    title = row["title"]
    sample = (row["samples"] or "").strip()
    dynasty = MANUAL.get(title)
    method = "通行成书时代人工映射" if dynasty else ""
    if not dynasty:
        same_title = db.execute(
            """
            SELECT dynasty,COUNT(*) n FROM work
            WHERE title=? AND dynasty IS NOT NULL AND trim(dynasty)!=''
            GROUP BY dynasty ORDER BY n DESC LIMIT 1
            """,
            (title,),
        ).fetchone()
        if same_title and same_title["dynasty"] in RANGES:
            dynasty = same_title["dynasty"]
            method = "同题作品朝代代理"
    if not dynasty:
        for pattern, candidate in PREFIXES:
            if re.search(pattern, sample):
                dynasty = candidate
                method = "典故例句题署朝代代理"
                break
    if not dynasty:
        dynasty = "唐"
        method = "唐代宽区间保守代理"
    start, end = RANGES[dynasty]
    db.execute(
        """
        INSERT INTO date_assertion
        (date_assertion_id,work_id,year_start,year_end,date_label,precision,certainty,
         dating_method,source_id,source_locator,evidence_note,reviewer,reviewed_on)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            stable_id(row["work_id"]), row["work_id"], start, end, f"约{dynasty}", "range",
            "possible", method, SOURCE_ID, title,
            "宽区间年代猜测，仅作可视化定位；应以书志、年谱或校注本替换。",
            "Codex 初筛", "2026-08-15",
        ),
    )
    methods[method] = methods.get(method, 0) + 1

db.commit()
stats_path = LIB / "build_stats.json"
stats = json.loads(stats_path.read_text(encoding="utf-8"))
stats.update({
    "expanded_source_date_proxies": len(rows),
    "expanded_source_date_methods": methods,
    "date_assertions_after_expanded_source_dates": db.execute("SELECT COUNT(*) FROM date_assertion").fetchone()[0],
})
stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({"inserted": len(rows), "methods": methods}, ensure_ascii=False))
db.close()
