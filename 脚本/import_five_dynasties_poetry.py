from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path


ROOT = Path(r"C:\Users\zjuja\Documents\Codex\2026-08-15\new-chat")
DB_PATH = ROOT / "outputs" / "tang300-citation-library" / "tang300_citation_library.sqlite"
SOURCE_PATH = ROOT / "work" / "allusions.jsonl"
SOURCE_ID = "src:allusion-resource-five-dynasties-examples"
DYNASTY_RANGES = {
    "五代": (907, 960),
    "前蜀": (907, 925),
    "后蜀": (934, 965),
    "南唐": (937, 976),
    "闽": (909, 945),
    "吴越": (907, 978),
    "荆南": (924, 963),
    "南汉": (917, 971),
    "北汉": (951, 979),
    "后梁": (907, 923),
    "后唐": (923, 936),
    "后晋": (936, 947),
    "后汉": (947, 951),
    "后周": (951, 960),
}
DYNASTY_PATTERN = "|".join(sorted(DYNASTY_RANGES, key=len, reverse=True))
EXAMPLE_RE = re.compile(
    rf"<u>({DYNASTY_PATTERN})</u>\s*<u>([^<]{{2,10}})</u>\s*《([^》]{{1,80}})》\s*(诗|词|曲)(?:之[一二三四五六七八九十]+)?[：:]\s*[“\"]([^”\"]+)"
)


def stable_id(prefix: str, value: str) -> str:
    return f"{prefix}:{hashlib.sha1(value.encode('utf-8')).hexdigest()[:20]}"


def plain(value: str) -> str:
    value = re.sub(r"<[^>]+>", "", value or "")
    return re.sub(r"\s+", "", value).strip()


def iter_examples() -> list[dict[str, str]]:
    found: dict[tuple[str, str, str, str, str, str], dict[str, str]] = {}
    with SOURCE_PATH.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            record = json.loads(line)
            headword = plain(record.get("典源词", ""))
            for derivative in record.get("衍生列表", []):
                for same_source in derivative.get("同源列表", []):
                    matched_form = plain(same_source.get("典形词", ""))
                    for block in same_source.get("例句", []):
                        for match in EXAMPLE_RE.finditer(block):
                            dynasty, author, title, genre, quotation = match.groups()
                            item = {
                                "headword": headword,
                                "matched_form": matched_form,
                                "dynasty": plain(dynasty),
                                "author": plain(author),
                                "title": plain(title),
                                "genre": plain(genre),
                                "quotation": plain(quotation),
                                "line_number": str(line_number),
                            }
                            key = tuple(item[name] for name in ("headword", "matched_form", "dynasty", "author", "title", "quotation"))
                            found[key] = item
    return list(found.values())


def main() -> None:
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute(
        """INSERT OR IGNORE INTO source_record
        (source_id,title,project,url,license,accessed_on,citation_text,notes)
        VALUES (?,?,?,?,?,?,?,?)""",
        (
            SOURCE_ID,
            "古典文学典故辞典例句（五代十国诗词）",
            "allusions.jsonl",
            "",
            "research dataset",
            "2026-08-15",
            "work/allusions.jsonl",
            "仅导入明确标有五代十国政权、作者、作品题名和诗词曲体裁的相连例句。",
        ),
    )

    allusions: dict[str, sqlite3.Row] = {}
    for row in db.execute(
        """SELECT a.allusion_id,a.headword,a.source_work_id
        FROM allusion a
        JOIN date_assertion d ON d.work_id=a.source_work_id
        WHERE a.source_work_id IS NOT NULL AND d.year_start IS NOT NULL AND d.year_end IS NOT NULL
        ORDER BY a.allusion_id"""
    ):
        allusions.setdefault(row["headword"], row)

    inserted = {"works": 0, "passages": 0, "edges": 0, "dates": 0, "skipped_source": 0}
    for item in iter_examples():
        allusion = allusions.get(item["headword"])
        if not allusion:
            inserted["skipped_source"] += 1
            continue

        person = db.execute("SELECT person_id FROM person WHERE canonical_name=? ORDER BY person_id LIMIT 1", (item["author"],)).fetchone()
        if person:
            person_id = person["person_id"]
        else:
            person_id = stable_id("person-five-dynasties", item["author"])
            before = db.total_changes
            db.execute(
                "INSERT OR IGNORE INTO person(person_id,canonical_name,dynasty,notes) VALUES (?,?,?,?)",
                (person_id, item["author"], "五代十国", f"例句标注为{item['dynasty']}作者。"),
            )
            inserted["works"] += 0 if db.total_changes == before else 0

        existing_work = db.execute(
            "SELECT work_id FROM work WHERE title=? AND author_person_id=? ORDER BY work_id LIMIT 1",
            (item["title"], person_id),
        ).fetchone()
        if existing_work:
            work_id = existing_work["work_id"]
        else:
            work_id = stable_id("work-five-dynasties", f"{item['author']}|{item['title']}")
            before = db.total_changes
            db.execute(
                """INSERT OR IGNORE INTO work
                (work_id,work_type,title,author_person_id,dynasty,anthology_section,anthology_sequence,
                 source_text,normalized_text,source_id,source_external_id,text_sha256,record_status,notes)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    work_id,
                    "poem",
                    item["title"],
                    person_id,
                    "五代十国",
                    "五代十国引用例诗",
                    None,
                    item["quotation"],
                    item["quotation"],
                    SOURCE_ID,
                    f"line:{item['line_number']}",
                    hashlib.sha256(item["quotation"].encode("utf-8")).hexdigest(),
                    "context_import_five_dynasties",
                    f"原例句朝代标注：{item['dynasty']}；只因与典故条目存在明确关系而纳入。",
                ),
            )
            if db.total_changes > before:
                inserted["works"] += 1

        if not db.execute("SELECT 1 FROM work WHERE work_id=?", (work_id,)).fetchone():
            raise RuntimeError(f"work insert failed: {json.dumps(item, ensure_ascii=False)}; work_id={work_id}")

        passage = db.execute(
            "SELECT passage_id FROM passage WHERE work_id=? AND normalized_text=? ORDER BY passage_id LIMIT 1",
            (work_id, item["quotation"]),
        ).fetchone()
        if passage:
            passage_id = passage["passage_id"]
        else:
            passage_id = stable_id("passage-five-dynasties", f"{work_id}|{item['quotation']}")
            passage_number = db.execute("SELECT COALESCE(MAX(passage_number),0)+1 FROM passage WHERE work_id=?", (work_id,)).fetchone()[0]
            before = db.total_changes
            db.execute(
                "INSERT OR IGNORE INTO passage(passage_id,work_id,passage_number,passage_type,text,normalized_text) VALUES (?,?,?,?,?,?)",
                (passage_id, work_id, passage_number, "quoted_line", item["quotation"], item["quotation"]),
            )
            if db.total_changes > before:
                inserted["passages"] += 1

        date = db.execute("SELECT 1 FROM date_assertion WHERE work_id=? LIMIT 1", (work_id,)).fetchone()
        if not date:
            year_start, year_end = DYNASTY_RANGES[item["dynasty"]]
            date_id = stable_id("date-five-dynasties", work_id)
            before = db.total_changes
            db.execute(
                """INSERT OR IGNORE INTO date_assertion
                (date_assertion_id,work_id,year_start,year_end,date_label,precision,certainty,dating_method,
                 source_id,source_locator,evidence_note,reviewer,reviewed_on)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    date_id,
                    work_id,
                    year_start,
                    year_end,
                    f"约{item['dynasty']}（{year_start}—{year_end}）",
                    "range",
                    "probable",
                    "例句朝代标签的宽区间布局代理",
                    SOURCE_ID,
                    f"allusions.jsonl:{item['line_number']}",
                    "只确定至五代十国政权区间，未据此声称逐首系年。",
                    "Codex contextual import",
                    "2026-08-15",
                ),
            )
            if db.total_changes > before:
                inserted["dates"] += 1

        edge_id = stable_id(
            "edge-five-dynasties",
            f"{work_id}|{passage_id}|{allusion['allusion_id']}|{item['matched_form']}",
        )
        before = db.total_changes
        db.execute(
            """INSERT OR IGNORE INTO intertext_edge
            (edge_id,citing_work_id,citing_passage_id,cited_work_id,allusion_id,relation_type,matched_form,
             source_location,confidence,review_status,detection_method,evidence_id,reviewer_note)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                edge_id,
                work_id,
                passage_id,
                allusion["source_work_id"],
                allusion["allusion_id"],
                "allusion",
                item["matched_form"],
                f"{item['dynasty']}·{item['author']}《{item['title']}》",
                0.95,
                "prelim_reviewed",
                "annotated-allusion-example-five-dynasties",
                None,
                "辞典例句明确标注作者、作品、体裁与典形词；confidence=0.95。",
            ),
        )
        if db.total_changes > before:
            inserted["edges"] += 1

    db.commit()
    totals = {
        "works": db.execute("SELECT count(*) FROM work").fetchone()[0],
        "high_confidence_edges": db.execute("SELECT count(*) FROM intertext_edge WHERE confidence>0.9").fetchone()[0],
        "five_dynasties_connected_works": db.execute(
            """SELECT count(DISTINCT w.work_id) FROM work w JOIN intertext_edge e ON e.citing_work_id=w.work_id
            WHERE w.record_status='context_import_five_dynasties' AND e.confidence>0.9"""
        ).fetchone()[0],
    }
    db.close()
    print(json.dumps({"inserted": inserted, "totals": totals}, ensure_ascii=True))


if __name__ == "__main__":
    main()
