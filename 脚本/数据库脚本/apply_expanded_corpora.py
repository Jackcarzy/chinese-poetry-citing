from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path


LIB = Path(__file__).resolve().parent
ROOT = LIB.parents[1]
CORPUS = ROOT / "work" / "corpora" / "snowtraces-poetry-source"
DATA = LIB / "data"
DB_PATH = LIB / "tang300_citation_library.sqlite"
STATUS = "context_import_expanded"

sys.path.insert(0, str(ROOT / "work" / "vendor"))
from opencc import OpenCC  # type: ignore  # noqa: E402


converter = OpenCC("t2s")
DYNASTY_RANGES = {
    "汉": (-202, 220),
    "三国": (220, 280),
    "晋": (265, 420),
    "南北朝": (386, 589),
    "隋": (581, 618),
    "宋": (960, 1279),
    "元": (1271, 1368),
}
TYPE_LABEL = {"诗": "诗", "词": "词", "曲": "曲"}


def simplify(value: str | None) -> str:
    return converter.convert(value or "").strip()


def normalized(value: str | None) -> str:
    return re.sub(r"[^\w\u3400-\u9fff]", "", simplify(value)).lower()


def stable_id(prefix: str, *parts: object) -> str:
    digest = hashlib.sha256("\u241f".join(str(part) for part in parts).encode("utf-8")).hexdigest()[:20]
    return f"{prefix}:{digest}"


def parse_year(value: object) -> int | None:
    match = re.search(r"-?\d{1,4}", str(value or ""))
    return int(match.group()) if match else None


def author_interval(meta: dict | None, dynasty: str) -> tuple[int, int, str]:
    fallback = DYNASTY_RANGES[dynasty]
    if not meta:
        return fallback[0], fallback[1], "朝代范围代理"
    start = parse_year(meta.get("birthYear"))
    end = parse_year(meta.get("deathYear"))
    if start is None or end is None or start > end:
        return fallback[0], fallback[1], "朝代范围代理"
    # Guard against mislabelled records in the aggregate author file.
    if start < fallback[0] - 100 or end > fallback[1] + 100:
        return fallback[0], fallback[1], "朝代范围代理"
    return start, end, "作者生卒年代理"


def year_text(year: int) -> str:
    return f"公元前{abs(year)}年" if year < 0 else f"公元{year}年"


db = sqlite3.connect(DB_PATH)
db.row_factory = sqlite3.Row
db.execute("PRAGMA foreign_keys = ON")
db.execute("PRAGMA journal_mode = WAL")
db.execute("PRAGMA synchronous = NORMAL")

db.execute(
    """
    INSERT OR REPLACE INTO source_record
    (source_id,title,project,url,license,accessed_on,citation_text,notes)
    VALUES (?,?,?,?,?,?,?,?)
    """,
    (
        "src:snowtraces-poetry-source",
        "poetry-source 历朝诗词曲数据集",
        "snowtraces/poetry-source",
        "https://github.com/snowtraces/poetry-source",
        "代码为 MIT；数据来源与使用条件需逐项核查",
        "2026-08-15",
        "按朝代与体裁组织的公开 JSON 数据；本批导入汉至隋、宋、元诗词及元曲。",
        "正文作为检索背景语料；年代为作者生卒年或朝代范围代理。",
    ),
)

# Remove only this reproducible batch, leaving the earlier Tang/Songci300 batch intact.
old_evidence = [
    row[0]
    for row in db.execute(
        """
        SELECT e.evidence_id FROM intertext_edge e
        JOIN work w ON w.work_id=e.citing_work_id
        WHERE w.record_status=?
        """,
        (STATUS,),
    )
]
db.execute("DELETE FROM intertext_edge WHERE citing_work_id IN (SELECT work_id FROM work WHERE record_status=?)", (STATUS,))
if old_evidence:
    db.executemany("DELETE FROM evidence WHERE evidence_id=?", ((item,) for item in old_evidence))
db.execute("DELETE FROM work WHERE record_status=?", (STATUS,))

authors = json.loads((CORPUS / "作者.json").read_text(encoding="utf-8"))
authors_by_id = {item.get("id"): item for item in authors if item.get("id")}

existing_people: dict[tuple[str, str], str] = {}
for row in db.execute("SELECT person_id,canonical_name,dynasty FROM person"):
    existing_people[(normalized(row["canonical_name"]), row["dynasty"] or "")] = row["person_id"]

existing_texts = {
    (normalized(row["author"]), normalized(row["source_text"]))
    for row in db.execute(
        """
        SELECT p.canonical_name author,w.source_text
        FROM work w LEFT JOIN person p ON p.person_id=w.author_person_id
        WHERE w.work_type='poem' AND w.record_status!=?
        """,
        (STATUS,),
    )
}
seen_texts: set[tuple[str, str]] = set()
summary = Counter()
dating = Counter()
duplicates = 0
skipped_empty = 0
sequence_by_section = Counter()

files = sorted(
    path for path in CORPUS.glob("*/*/*.base.json")
    if path.parts[-3] in TYPE_LABEL and path.parts[-2] in DYNASTY_RANGES
)

db.commit()
db.execute("BEGIN")
for path in files:
    genre = path.parts[-3]
    dynasty = path.parts[-2]
    if genre == "曲" and dynasty != "元":
        continue
    section = f"{dynasty}{TYPE_LABEL[genre]}"
    for item in json.loads(path.read_text(encoding="utf-8")):
        author = simplify(item.get("authorName")) or "佚名"
        title = simplify(item.get("title")) or "无题"
        paragraphs = []
        for part in item.get("content") or []:
            clean_part = simplify(part)
            if clean_part:
                paragraphs.append(clean_part)
        source_text = "\n".join(paragraphs)
        if not source_text:
            skipped_empty += 1
            continue
        key = (normalized(author), normalized(source_text))
        if key in existing_texts or key in seen_texts:
            duplicates += 1
            continue
        seen_texts.add(key)

        person_key = (normalized(author), dynasty)
        person_id = existing_people.get(person_key)
        if person_id is None:
            person_id = stable_id("person", "snowtraces", dynasty, author)
            db.execute(
                "INSERT OR IGNORE INTO person(person_id,canonical_name,dynasty,notes) VALUES (?,?,?,?)",
                (person_id, author, dynasty, "snowtraces/poetry-source 背景语料作者"),
            )
            existing_people[person_key] = person_id

        external_id = item.get("id") or stable_id("external", dynasty, genre, author, title, source_text)
        work_id = stable_id("snowwork", dynasty, genre, external_id)
        sequence_by_section[section] += 1
        start, end, method = author_interval(authors_by_id.get(item.get("authorId")), dynasty)
        db.execute(
            """
            INSERT INTO work
            (work_id,work_type,title,author_person_id,dynasty,anthology_section,anthology_sequence,
             source_text,normalized_text,source_id,source_external_id,text_sha256,record_status,notes)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                work_id, "poem", title, person_id, dynasty, section, sequence_by_section[section],
                source_text, normalized(source_text), "src:snowtraces-poetry-source", external_id,
                hashlib.sha256(source_text.encode("utf-8")).hexdigest(), STATUS,
                "扩展背景语料；未逐首系年，只有可能年代区间。",
            ),
        )
        date_id = stable_id("date", work_id, method, start, end)
        db.execute(
            """
            INSERT INTO date_assertion
            (date_assertion_id,work_id,year_start,year_end,date_label,precision,certainty,dating_method,
             source_id,evidence_note,reviewer,reviewed_on)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                date_id, work_id, start, end, f"{year_text(start)}—{year_text(end)}",
                "range", "possible", method, "src:snowtraces-poetry-source",
                "作者生卒年或朝代范围仅作创作时间上限代理，不是逐首考证结论。",
                "Codex 初筛", "2026-08-15",
            ),
        )
        summary[section] += 1
        dating[method] += 1
db.commit()

rows = [
    {"anthology_section": section, "work_count": count}
    for section, count in sorted(summary.items())
]
with (DATA / "expanded_corpora_counts.csv").open("w", encoding="utf-8-sig", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=["anthology_section", "work_count"])
    writer.writeheader()
    writer.writerows(rows)

stats_path = LIB / "build_stats.json"
stats = json.loads(stats_path.read_text(encoding="utf-8"))
stats.update({
    "expanded_corpora_works": sum(summary.values()),
    "expanded_corpora_by_section": dict(sorted(summary.items())),
    "expanded_dating_methods": dict(dating),
    "expanded_duplicates_skipped": duplicates,
    "expanded_empty_skipped": skipped_empty,
    "works_total_after_expansion": db.execute("SELECT COUNT(*) FROM work").fetchone()[0],
    "date_assertions_after_expansion": db.execute("SELECT COUNT(*) FROM date_assertion").fetchone()[0],
})
stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

print(json.dumps({
    "inserted": sum(summary.values()),
    "by_section": dict(sorted(summary.items())),
    "dating_methods": dict(dating),
    "duplicates_skipped": duplicates,
    "empty_skipped": skipped_empty,
}, ensure_ascii=False))
db.close()
