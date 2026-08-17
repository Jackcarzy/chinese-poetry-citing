"""Add broad, explicitly provisional dates for newly connected source works.

These ranges are plotting proxies, not claims of exact composition.  They are
grouped by the commonly attributed author/dynasty and deliberately remain
broad where authorship or textual formation is disputed.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DB = ROOT / "tang300_citation_library.sqlite"

# label -> (start, end, titles)
GROUPS = {
    "先秦至秦汉形成（宽区间）": (-1000, 220, {"书", "书序", "易", "尚书", "周礼", "山海经", "春秋"}),
    "春秋战国": (-770, -221, {"国语", "孟子", "墨子", "荀子", "管子", "六韬", "晏子春秋", "晏氏春秋", "文子", "公孙龙子", "老子", "尉缭子"}),
    "约春秋末": (-515, -500, {"孙子"}),
    "约战国后期": (-350, -200, {"韩非子", "对楚王问", "登徒子好色赋", "风赋", "九辩"}),
    "约公元前239年": (-239, -239, {"吕氏春秋"}),
    "战国至魏晋（成书争议）": (-300, 300, {"列子", "孔子家语", "鸾鸟"}),
    "西汉": (-206, 9, {"列女传", "说苑", "尚书大传", "吊屈原文", "治安策"}),
    "西汉晚期至东汉初": (-30, 50, {"法言", "新论"}),
    "东汉": (25, 220, {"风俗通", "风俗通义", "论衡", "三辅决录", "吴越春秋", "〈天问〉序"}),
    "汉至六朝（旧题与成书争议）": (25, 589, {"西京杂记", "汉武故事", "洞冥记", "琴操", "汉武帝内传", "海内十洲记", "神异经", "枕中书"}),
    "汉赋（约西汉）": (-180, -100, {"长门赋序"}),
    "东汉至西晋": (150, 320, {"博物志"}),
    "三国": (196, 265, {"赠五官中郎将", "短歌行", "步出夏门行", "〈思旧赋〉序", "为郑冲劝晋王笺", "遗令", "与山巨源绝交书"}),
    "西晋": (266, 316, {"悼亡诗", "秋兴赋", "为顾彦先赠妇", "金谷集作诗", "古今注"}),
    "东晋": (317, 420, {"搜神记", "拾遗记", "后汉纪", "抱朴子", "兰亭集序", "饮酒", "归去来兮辞", "与子俨等疏", "语林", "华阳国志", "续晋阳秋", "邺中记"}),
    "东晋至南朝": (350, 500, {"搜神后记", "幽明录", "异苑", "瑞应图", "金刚般若波罗蜜经", "法华经", "参同契"}),
    "南朝": (420, 589, {"高僧传", "水经注", "玉台新咏", "陶渊明传", "北山移文", "河中之水歌", "荆楚岁时记", "枯树赋", "哀江南赋序", "续齐谐记", "夜愁示诸宾", "游仙诗", "诗品", "真诰"}),
    "约537年": (537, 537, {"南齐书"}),
    "约659年": (643, 659, {"南史"}),
    "隋唐之际": (581, 650, {"北堂书钞", "梁书"}),
    "唐代": (618, 907, {"独异记", "云仙杂记", "送元二使安西", "历代名画记", "本事诗", "大唐新语", "大业拾遗记", "李娃传", "不能忘情吟", "白孔六帖"}),
    "宋代": (960, 1279, {"新唐书", "乐府诗集", "释氏要览", "莲社高贤传", "太平广记", "太平寰宇记", "学林", "僧史"}),
    "明代": (1368, 1644, {"月令广义", "琅嬛记"}),
    "清代": (1644, 1911, {"汉唐地理书钞", "扬州府志"}),
}

SOURCE_ID = "src:context-source-date-proxy"
SOURCE_TITLE = "新增相连典源年代代理说明"
SOURCE_URL = "https://ctext.org/faq/indexing-rationale/zh"


def stable_id(work_id: str) -> str:
    return "date:context-source:" + hashlib.sha1(work_id.encode("utf-8")).hexdigest()[:18]


title_to_range = {}
for label, (start, end, titles) in GROUPS.items():
    for title in titles:
        if title in title_to_range:
            raise ValueError(f"重复题名：{title}")
        title_to_range[title] = (start, end, label)

db = sqlite3.connect(DB)
db.execute("PRAGMA foreign_keys=ON")
db.execute(
    """
    INSERT OR REPLACE INTO source_record
      (source_id,title,project,url,license,accessed_on,citation_text,notes)
    VALUES (?,?,?,?,?,?,?,?)
    """,
    (
        SOURCE_ID,
        SOURCE_TITLE,
        "Chinese Text Project 与通行著者/朝代归属的宽区间整理",
        SOURCE_URL,
        None,
        date.today().isoformat(),
        "中国哲学书电子化计划按文本形成时期组织先秦两汉文献；对争议文本不强设单年。",
        "仅作时间图布局代理。后续应逐书以权威校注、书志和专题研究替换。",
    ),
)

rows = db.execute(
    """
    SELECT DISTINCT w.work_id,w.title
    FROM work w
    JOIN intertext_edge e ON e.cited_work_id=w.work_id
    LEFT JOIN date_assertion d ON d.work_id=w.work_id
    WHERE e.confidence>0.9 AND d.work_id IS NULL
    ORDER BY w.title
    """
).fetchall()

missing = [title for _, title in rows if title not in title_to_range]
if missing:
    raise RuntimeError("尚未分配年代代理：" + "、".join(missing))

for work_id, title in rows:
    start, end, label = title_to_range[title]
    db.execute(
        """
        INSERT OR REPLACE INTO date_assertion
          (date_assertion_id,work_id,year_start,year_end,date_label,precision,
           certainty,dating_method,source_id,source_locator,evidence_note,
           reviewer,reviewed_on)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            stable_id(work_id), work_id, start, end, label, "range", "possible",
            "典源通行著者/朝代宽区间代理", SOURCE_ID, title,
            "仅用于时间图定位；成书层累、托名、篇章年代及版本问题尚待逐书复核。",
            "Codex 初步整理", date.today().isoformat(),
        ),
    )

db.commit()
stats_path = ROOT / "build_stats.json"
stats = json.loads(stats_path.read_text(encoding="utf-8")) if stats_path.exists() else {}
stats.update({
    "total_candidate_edges": db.execute("SELECT COUNT(*) FROM intertext_edge WHERE confidence>0.9").fetchone()[0],
    "date_assertions_after_context_source_dates": db.execute("SELECT COUNT(*) FROM date_assertion").fetchone()[0],
    "context_source_date_proxies": db.execute("SELECT COUNT(*) FROM date_assertion WHERE source_id=?", (SOURCE_ID,)).fetchone()[0],
})
stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print({"inserted": len(rows), "source": SOURCE_URL, "total_dates": stats["date_assertions_after_context_source_dates"]})
db.close()
