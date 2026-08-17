"""Retarget Li Bai's “白首太玄经” to Yang Xiong's Taixuan.

The imported annotation previously represented the biographical evidence in
Hanshu as the cited work.  The phrase itself explicitly names Taixuan, so the
graph should point to that work while retaining Hanshu in the provenance note.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path


LIB = Path(__file__).resolve().parent
DB = LIB / "tang300_citation_library.sqlite"
ACCESS_DATE = "2026-08-16"
CITING_WORK_ID = "qts:016daf19-f22d-4933-9582-3d91c4f9aeab"
CITING_PASSAGE_ID = f"{CITING_WORK_ID}:p12"
SOURCE_WORK_ID = "source-work:taixuan-yangxiong"
EDGE_ID = "edge:8cde105c76ce03e7e5"


def stable_id(prefix: str, *parts: object) -> str:
    raw = "\u241f".join(str(part) for part in parts)
    return f"{prefix}:{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:18]}"


def main() -> None:
    db = sqlite3.connect(DB)
    db.execute("PRAGMA foreign_keys=ON")

    db.execute(
        """
        INSERT INTO source_record(source_id,title,project,url,accessed_on,citation_text,notes)
        VALUES ('src:ctext-taixuan','太玄经','中国哲学书电子化计划',
          'https://ctext.org/taixuanjing/zhs',?,
          '中国哲学书电子化计划：《太玄经》','用于核对书名、作者与传世文本。')
        ON CONFLICT(source_id) DO UPDATE SET url=excluded.url,accessed_on=excluded.accessed_on,
          citation_text=excluded.citation_text,notes=excluded.notes
        """,
        (ACCESS_DATE,),
    )
    db.execute(
        """
        INSERT INTO source_record(source_id,title,project,url,accessed_on,citation_text,notes)
        VALUES ('src:wikipedia-taixuan','太玄','维基百科',
          'https://zh.wikipedia.org/wiki/%E5%A4%AA%E7%8E%84',?,
          '维基百科：《太玄》','用于核对异名、内容简介及李白诗句所指。')
        ON CONFLICT(source_id) DO UPDATE SET url=excluded.url,accessed_on=excluded.accessed_on,
          citation_text=excluded.citation_text,notes=excluded.notes
        """,
        (ACCESS_DATE,),
    )
    db.execute(
        """
        INSERT INTO source_record(source_id,title,project,url,accessed_on,citation_text,notes)
        VALUES ('src:scholar-taixuan-dating','扬雄《太玄》的写作目的','华南师范大学学报（社会科学版）',
          'https://journal-s.scnu.edu.cn/cn/article/pdf/preview/6d289903-ef57-4a6e-9d35-5d118ea357de',?,
          '杨雄《太玄》的写作目的，《华南师范大学学报（社会科学版）》2023年第3期',
          '用于约公元前9年起草、公元9年前后成书的时间估计。')
        ON CONFLICT(source_id) DO UPDATE SET url=excluded.url,accessed_on=excluded.accessed_on,
          citation_text=excluded.citation_text,notes=excluded.notes
        """,
        (ACCESS_DATE,),
    )
    db.execute(
        """
        INSERT INTO source_record(source_id,title,project,url,accessed_on,citation_text,notes)
        VALUES ('src:baidu-xiake-744','侠客行','百度百科TA说',
          'https://wapbaike.baidu.com/tashuo/browse/content?id=08b8cb85126fc563d33764da',?,
          '百度百科TA说：李白《侠客行》','用于作品约作于天宝三载（744年）的时间线索。')
        ON CONFLICT(source_id) DO UPDATE SET url=excluded.url,accessed_on=excluded.accessed_on,
          citation_text=excluded.citation_text,notes=excluded.notes
        """,
        (ACCESS_DATE,),
    )

    db.execute(
        """
        INSERT INTO person(person_id,canonical_name,dynasty,notes)
        VALUES ('person:yangxiong','扬雄','汉','字子云，西汉末哲学家、文学家、语言学家，前53年生，公元18年卒。')
        ON CONFLICT(person_id) DO UPDATE SET
          canonical_name=excluded.canonical_name,dynasty=excluded.dynasty,notes=excluded.notes
        """
    )
    db.execute(
        """
        INSERT INTO work(
          work_id,work_type,title,author_person_id,dynasty,source_id,source_external_id,
          record_status,notes
        ) VALUES (?,?,?,?,?,?,?,?,?)
        ON CONFLICT(work_id) DO UPDATE SET
          work_type=excluded.work_type,title=excluded.title,author_person_id=excluded.author_person_id,
          dynasty=excluded.dynasty,source_id=excluded.source_id,
          source_external_id=excluded.source_external_id,record_status=excluded.record_status,
          notes=excluded.notes
        """,
        (
            SOURCE_WORK_ID,
            "book",
            "太玄",
            "person:yangxiong",
            "汉",
            "src:ctext-taixuan",
            "ctp:taixuanjing",
            "manual_research",
            "又称《太玄经》《扬子太玄经》或《玄经》；西汉扬雄著。",
        ),
    )
    db.execute("DELETE FROM date_assertion WHERE work_id=?", (SOURCE_WORK_ID,))
    db.execute(
        """
        INSERT INTO date_assertion(
          date_assertion_id,work_id,year_start,year_end,date_label,precision,certainty,
          dating_method,source_id,source_locator,evidence_note,reviewer,reviewed_on
        ) VALUES (?,?,?,?,?,'range','probable',?,?,?,?,?,?)
        """,
        (
            "date:taixuan-researched",
            SOURCE_WORK_ID,
            -9,
            9,
            "约公元前9年至公元9年",
            "作品研究系年",
            "src:scholar-taixuan-dating",
            "写作年代讨论",
            "研究资料称扬雄约五十岁开始写作，至王莽始建国元年（公元9年）成书。",
            "Codex 人工核验",
            ACCESS_DATE,
        ),
    )

    # Normalize the connected duplicate to the customary short title and add
    # the researched composition date for the work shown in the graph.
    db.execute("UPDATE work SET title='侠客行' WHERE work_id=?", (CITING_WORK_ID,))
    db.execute("DELETE FROM date_assertion WHERE work_id=?", (CITING_WORK_ID,))
    db.execute(
        """
        INSERT INTO date_assertion(
          date_assertion_id,work_id,year_start,year_end,date_label,precision,certainty,
          dating_method,source_id,source_locator,evidence_note,reviewer,reviewed_on
        ) VALUES (?,?,744,744,'天宝三载（744年）','year','probable',?,?,?,?,?,?)
        """,
        (
            "date:xiake-li-bai-744",
            CITING_WORK_ID,
            "作品年谱与百科资料系年",
            "src:baidu-xiake-744",
            "创作背景",
            "通行资料认为此诗约作于唐玄宗天宝三载（744年）李白游齐州时。",
            "Codex 人工核验",
            ACCESS_DATE,
        ),
    )

    allusion_id = stable_id("allusion", "太玄", "书名", "白首太玄经")
    evidence_id = stable_id("evidence", CITING_WORK_ID, "白首太玄经", "太玄")
    db.execute(
        """
        INSERT INTO allusion(allusion_id,headword,source_content,source_work_id,source_location,source_id)
        VALUES (?,?,?,?,?,'src:wikipedia-taixuan')
        ON CONFLICT(allusion_id) DO UPDATE SET headword=excluded.headword,
          source_content=excluded.source_content,source_work_id=excluded.source_work_id,
          source_location=excluded.source_location,source_id=excluded.source_id
        """,
        (
            allusion_id,
            "白首太玄经",
            "西汉扬雄所撰，用以阐述其哲学体系与宇宙论。",
            SOURCE_WORK_ID,
            "书名",
        ),
    )
    db.execute(
        """
        INSERT INTO evidence(evidence_id,evidence_type,quotation,source_id,source_locator,note)
        VALUES (?,?,?,?,?,?)
        ON CONFLICT(evidence_id) DO UPDATE SET quotation=excluded.quotation,
          source_id=excluded.source_id,source_locator=excluded.source_locator,note=excluded.note
        """,
        (
            evidence_id,
            "manual_annotation_verification",
            "引用句：谁能书阁下，白首太玄经。\n被引作品：《太玄》（扬雄）",
            "src:wikipedia-taixuan",
            "李白《侠客行》条目说明",
            "诗句直接点出《太玄经》书名；《汉书·扬雄传》作为扬雄著书故事的旁证保留。",
        ),
    )
    db.execute(
        """
        INSERT INTO intertext_edge(
          edge_id,citing_work_id,citing_passage_id,cited_work_id,allusion_id,relation_type,
          matched_form,source_location,confidence,review_status,detection_method,evidence_id,reviewer_note
        ) VALUES (?,?,?,?,?,'allusion','白首太玄经','书名',0.99,'verified',
          'manual_annotation_verification',?,?)
        ON CONFLICT(edge_id) DO UPDATE SET
          citing_work_id=excluded.citing_work_id,citing_passage_id=excluded.citing_passage_id,
          cited_work_id=excluded.cited_work_id,allusion_id=excluded.allusion_id,
          relation_type=excluded.relation_type,matched_form=excluded.matched_form,
          source_location=excluded.source_location,confidence=excluded.confidence,
          review_status=excluded.review_status,detection_method=excluded.detection_method,
          evidence_id=excluded.evidence_id,reviewer_note=excluded.reviewer_note
        """,
        (
            EDGE_ID,
            CITING_WORK_ID,
            CITING_PASSAGE_ID,
            SOURCE_WORK_ID,
            allusion_id,
            evidence_id,
            "诗句直接点出《太玄经》；被引对象由《汉书》校正为扬雄《太玄》。",
        ),
    )

    db.commit()
    print("retargeted 李白《侠客行》‘白首太玄经’ to 扬雄《太玄》")


if __name__ == "__main__":
    main()
