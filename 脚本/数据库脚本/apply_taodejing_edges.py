"""Normalize the Dao De Jing source node and add manually verified textual links."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from pathlib import Path


LIB = Path(__file__).resolve().parent
DB = LIB / "tang300_citation_library.sqlite"
SOURCE_WORK_ID = "source-work:bb1c37b712ccbeac6e"
ACCESS_DATE = "2026-08-16"


def stable_id(prefix: str, *parts: object) -> str:
    raw = "\u241f".join(str(part) for part in parts)
    return f"{prefix}:{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:18]}"


def normalize(text: str) -> str:
    return re.sub(r"[^\u3400-\u9fffA-Za-z0-9]+", "", text)


LINKS = [
    {
        "work_id": "qts:4a48014c-71be-4011-b765-2051ece90629",
        "phrase": "金玉满堂非己物",
        "citing_text": "金玉满堂非己物，子孙委蜕是他人。",
        "headword": "金玉满堂",
        "source_location": "第九章",
        "source_text": "金玉满堂，莫之能守；富贵而骄，自遗其咎。",
        "relation_type": "transformation",
    },
    {
        "work_id": "qts:883fcd05-a7b4-40f8-8cbe-5d93d4fad76c",
        "phrase": "谷神如不死",
        "citing_text": "谷神如不死，养拙更何乡。",
        "headword": "谷神不死",
        "source_location": "第六章",
        "source_text": "谷神不死，是谓玄牝。",
        "relation_type": "transformation",
    },
    {
        "work_id": "qts:4a9f5cbb-1d9e-4d3b-a205-50d81461f6ab",
        "phrase": "金玉满堂应不守",
        "citing_text": "天虽长，地虽久，金玉满堂应不守。",
        "headword": "金玉满堂",
        "source_location": "第九章",
        "source_text": "金玉满堂，莫之能守；富贵而骄，自遗其咎。",
        "relation_type": "transformation",
    },
    {
        "work_id": "qts:4a9f5cbb-1d9e-4d3b-a205-50d81461f6ab",
        "phrase": "功成名遂身自退",
        "citing_text": "范子何曾爱五湖，功成名遂身自退。",
        "headword": "功遂身退",
        "source_location": "第九章",
        "source_text": "功遂身退，天之道。",
        "relation_type": "transformation",
    },
    {
        "work_id": "qts:5d35a08f-2e94-4820-b998-df34d276838e",
        "phrase": "上善若水任方圆",
        "citing_text": "上善若水任方圆，忆昨好之今弃捐。",
        "headword": "上善若水",
        "source_location": "第八章",
        "source_text": "上善若水。水善利万物而不争。",
        "relation_type": "transformation",
    },
]


def main() -> None:
    db = sqlite3.connect(DB)
    db.execute("PRAGMA foreign_keys=ON")
    db.execute(
        """
        INSERT INTO person(person_id,canonical_name,dynasty,notes)
        VALUES ('person:laozi','老子','春秋战国','《道德经》传统归属作者。')
        ON CONFLICT(person_id) DO UPDATE SET
          canonical_name=excluded.canonical_name,dynasty=excluded.dynasty,notes=excluded.notes
        """
    )
    db.execute(
        """
        UPDATE work SET title='道德经',author_person_id='person:laozi',dynasty='春秋战国',
          notes='又名《老子》；传统归于老子，具体成书年代存在学术争议。'
        WHERE work_id=?
        """,
        (SOURCE_WORK_ID,),
    )
    db.execute(
        """
        INSERT INTO source_record(source_id,title,project,url,accessed_on,citation_text,notes)
        VALUES ('src:ctext-daodejing','道德经','中国哲学书电子化计划',
          'https://ctext.org/dao-de-jing/zhs',?,
          '中国哲学书电子化计划：《道德经》','用于核对原典章句。')
        ON CONFLICT(source_id) DO UPDATE SET url=excluded.url,accessed_on=excluded.accessed_on,
          citation_text=excluded.citation_text,notes=excluded.notes
        """,
        (ACCESS_DATE,),
    )
    db.execute(
        """
        INSERT INTO source_record(source_id,title,project,url,accessed_on,citation_text,notes)
        VALUES ('src:wikipedia-daodejing','老子（书）','维基百科',
          'https://zh.wikipedia.org/wiki/%E8%80%81%E5%AD%90_(%E6%9B%B8)',?,
          '维基百科：老子（书）','用于典籍名称、传统作者与年代说明。')
        ON CONFLICT(source_id) DO UPDATE SET url=excluded.url,accessed_on=excluded.accessed_on,
          citation_text=excluded.citation_text,notes=excluded.notes
        """,
        (ACCESS_DATE,),
    )
    db.execute("DELETE FROM date_assertion WHERE work_id=?", (SOURCE_WORK_ID,))
    db.execute(
        """
        INSERT INTO date_assertion(
          date_assertion_id,work_id,year_start,year_end,date_label,precision,certainty,
          dating_method,source_id,source_locator,evidence_note,reviewer,reviewed_on
        ) VALUES (?,?,?,?,?,'range','disputed',?,?,?,?,?,?)
        """,
        (
            "date:taodejing-traditional", SOURCE_WORK_ID, -509, -502,
            "约公元前509—前505年或前502年", "传统成书说",
            "src:wikipedia-daodejing", "成书年代", "采用页面列出的传统年代作布局点；学界对成书年代另有争议。",
            "Codex 人工核验", ACCESS_DATE,
        ),
    )

    for item in LINKS:
        row = db.execute(
            """
            SELECT passage_id,text FROM passage
            WHERE work_id=? AND normalized_text LIKE ? ORDER BY passage_number LIMIT 1
            """,
            (item["work_id"], f"%{normalize(item['phrase'])}%"),
        ).fetchone()
        if not row:
            raise RuntimeError(f"Cannot locate citing passage: {item['work_id']} / {item['phrase']}")
        allusion_id = stable_id("allusion", "道德经", item["source_location"], item["headword"])
        evidence_id = stable_id("evidence", item["work_id"], item["phrase"], "道德经")
        edge_id = stable_id("edge", item["work_id"], item["phrase"], "道德经")
        db.execute(
            """
            INSERT INTO allusion(allusion_id,headword,source_content,source_work_id,source_location,source_id)
            VALUES (?,?,?,?,?,'src:ctext-daodejing')
            ON CONFLICT(allusion_id) DO UPDATE SET headword=excluded.headword,
              source_content=excluded.source_content,source_work_id=excluded.source_work_id,
              source_location=excluded.source_location,source_id=excluded.source_id
            """,
            (allusion_id, item["headword"], item["source_text"], SOURCE_WORK_ID, item["source_location"]),
        )
        db.execute(
            """
            INSERT INTO evidence(evidence_id,evidence_type,quotation,source_id,source_locator,note)
            VALUES (?,?,?,?,?,?)
            ON CONFLICT(evidence_id) DO UPDATE SET quotation=excluded.quotation,
              source_id=excluded.source_id,source_locator=excluded.source_locator,note=excluded.note
            """,
            (
                evidence_id, "manual_textual_alignment",
                f"引用句：{item['citing_text']}\n被引原文：{item['source_text']}",
                "src:ctext-daodejing", item["source_location"],
                "关键词与句式直接对应；人工核对后以高置信度收录。",
            ),
        )
        db.execute(
            """
            INSERT INTO intertext_edge(
              edge_id,citing_work_id,citing_passage_id,cited_work_id,allusion_id,relation_type,
              matched_form,source_location,confidence,review_status,detection_method,evidence_id,reviewer_note
            ) VALUES (?,?,?,?,?,?,?,?,0.99,'verified','manual_textual_verification',?,?)
            ON CONFLICT(edge_id) DO UPDATE SET confidence=excluded.confidence,
              review_status=excluded.review_status,evidence_id=excluded.evidence_id,
              reviewer_note=excluded.reviewer_note
            """,
            (
                edge_id, item["work_id"], row[0], SOURCE_WORK_ID, allusion_id,
                item["relation_type"], item["headword"], item["source_location"], evidence_id,
                "《道德经》原句与诗句构成直接引用或明显化用。",
            ),
        )

    db.commit()
    print(f"normalized 道德经 and applied {len(LINKS)} verified links")


if __name__ == "__main__":
    main()
