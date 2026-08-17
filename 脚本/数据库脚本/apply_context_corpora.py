from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path


LIB = Path(__file__).resolve().parent
ROOT = LIB.parents[1]
CORPORA = ROOT / "work" / "corpora"
DATA = LIB / "data"
DB_PATH = LIB / "tang300_citation_library.sqlite"

sys.path.insert(0, str(ROOT / "work" / "vendor"))
from opencc import OpenCC  # type: ignore  # noqa: E402


converter = OpenCC("t2s")


def simplify(value: str) -> str:
    return converter.convert(value).strip()


def normalized(value: str) -> str:
    return re.sub(r"[^\w\u3400-\u9fff]", "", simplify(value)).lower()


def stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("\u241f".join(parts).encode("utf-8")).hexdigest()[:20]
    return f"{prefix}:{digest}"


def lifespan(description: str, fallback: tuple[int, int]) -> tuple[int, int, str]:
    text = simplify(description)
    patterns = [
        r"[（(](\d{3,4})\s*[—–－-]\s*(\d{3,4})[）)]",
        r"生于\s*(\d{3,4}).{0,12}?卒于\s*(\d{3,4})",
        r"(\d{3,4})\s*[—–－-]\s*(\d{3,4})",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            start, end = map(int, match.groups())
            if 500 <= start <= end <= 1400:
                return start, end, "作者生卒年代理"
    return fallback[0], fallback[1], "朝代范围代理"


def parse_songci300(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8-sig")
    pattern = re.compile(
        r"词牌:(?P<title>[^\n]+)\n作者:(?P<author>[^\n]+)\n词文:(?P<text>.*?)(?=\n\n词牌:|\Z)",
        re.S,
    )
    records = []
    for sequence, match in enumerate(pattern.finditer(simplify(text)), start=1):
        body = match.group("text").strip().replace("○", "\n")
        author = match.group("author").strip()
        title = match.group("title").strip()
        records.append({
            "sequence": sequence,
            "title": title,
            "author": author,
            "text": body,
        })
    if not 280 <= len(records) <= 330:
        raise RuntimeError(f"宋词三百首解析为 {len(records)} 首，超出合理选本范围")
    return records


db = sqlite3.connect(DB_PATH)
db.row_factory = sqlite3.Row
db.execute("PRAGMA foreign_keys = ON")

source_rows = [
    (
        "src:chinese-poetry",
        "chinese-poetry 全唐诗",
        "chinese-poetry/chinese-poetry",
        "https://github.com/chinese-poetry/chinese-poetry",
        "MIT",
        "2026-08-15",
        "全唐诗 JSON；用于筛选《唐诗三百首》75位诗人的其他作品。",
        "上下文语料，不自动生成引用边。",
    ),
    (
        "src:rime-songci300",
        "rime-aca 宋词三百首",
        "rime-aca/corpus",
        "https://github.com/rime-aca/corpus/blob/master/%E5%AE%8B%E8%A9%9E%E4%B8%89%E7%99%BE%E9%A6%96.txt",
        "未声明",
        "2026-08-15",
        "宋词三百首全文；原整理说明指向扬州大学《宋词三百首》页面。",
        "繁体转简体后导入；上下文语料，不自动生成引用边。",
    ),
]
db.executemany(
    """
    INSERT OR REPLACE INTO source_record
    (source_id,title,project,url,license,accessed_on,citation_text,notes)
    VALUES (?,?,?,?,?,?,?,?)
    """,
    source_rows,
)

original_authors = {
    row["canonical_name"]: row["person_id"]
    for row in db.execute(
        """
        SELECT DISTINCT p.canonical_name, p.person_id
        FROM work w JOIN person p ON p.person_id=w.author_person_id
        WHERE w.work_type='poem' AND w.record_status!='context_import'
        """
    )
}
author_by_norm = {normalized(name): (name, person_id) for name, person_id in original_authors.items()}
existing_texts = {
    (normalized(row["author"] or ""), normalized(row["source_text"] or ""))
    for row in db.execute(
        """
        SELECT p.canonical_name author,w.source_text
        FROM work w LEFT JOIN person p ON p.person_id=w.author_person_id
        WHERE w.work_type='poem' AND w.record_status!='context_import'
        """
    )
}

tang_meta_path = CORPORA / "chinese-poetry" / "全唐诗" / "authors.tang.json"
tang_meta = json.loads(tang_meta_path.read_text(encoding="utf-8"))
tang_lifespans = {
    normalized(item["name"]): lifespan(item.get("desc", ""), (618, 907))
    for item in tang_meta
}

tang_records = []
seen_context = set()
for path in sorted((CORPORA / "chinese-poetry" / "全唐诗").glob("poet.tang.*.json")):
    for item in json.loads(path.read_text(encoding="utf-8")):
        author_key = normalized(item.get("author", ""))
        if author_key not in author_by_norm:
            continue
        canonical_author, person_id = author_by_norm[author_key]
        paragraphs = [simplify(part).strip() for part in item.get("paragraphs", []) if part.strip()]
        body = "\n".join(paragraphs)
        text_key = (author_key, normalized(body))
        if not body or text_key in existing_texts or text_key in seen_context:
            continue
        seen_context.add(text_key)
        start, end, method = tang_lifespans.get(author_key, (618, 907, "朝代范围代理"))
        tang_records.append({
            "work_id": f"qts:{item.get('id') or stable_id('x', canonical_author, item.get('title',''), body).split(':',1)[1]}",
            "title": simplify(item.get("title", "无题")),
            "author": canonical_author,
            "person_id": person_id,
            "paragraphs": paragraphs,
            "source_text": body,
            "source_external_id": item.get("id"),
            "year_start": start,
            "year_end": end,
            "plot_year": round((start + end) / 2),
            "dating_method": method,
        })

song_meta_path = CORPORA / "chinese-poetry" / "宋词" / "author.song.json"
song_meta = json.loads(song_meta_path.read_text(encoding="utf-8"))
song_lifespans = {
    normalized(item["name"]): lifespan(item.get("description", ""), (960, 1279))
    for item in song_meta
}
song_records = parse_songci300(CORPORA / "rime-aca" / "宋詞三百首.txt")
for record in song_records:
    author_key = normalized(record["author"])
    start, end, method = song_lifespans.get(author_key, (960, 1279, "朝代范围代理"))
    person_id = stable_id("person", "宋", record["author"])
    record.update({
        "work_id": stable_id("songci300", record["author"], record["title"], record["text"]),
        "person_id": person_id,
        "year_start": start,
        "year_end": end,
        "plot_year": round((start + end) / 2),
        "dating_method": method,
    })
    db.execute(
        "INSERT OR IGNORE INTO person(person_id,canonical_name,dynasty,notes) VALUES (?,?,?,?)",
        (person_id, record["author"], "宋", "《宋词三百首》背景语料作者"),
    )

db.execute("DELETE FROM date_assertion WHERE work_id IN (SELECT work_id FROM work WHERE record_status='context_import')")
db.execute("DELETE FROM work WHERE record_status='context_import'")


def insert_work(record: dict, dynasty: str, section: str, source_id: str, sequence: int | None) -> None:
    text = record["source_text"] if "source_text" in record else record["text"]
    db.execute(
        """
        INSERT INTO work
        (work_id,work_type,title,author_person_id,dynasty,anthology_section,anthology_sequence,
         source_text,normalized_text,source_id,source_external_id,text_sha256,record_status,notes)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            record["work_id"], "poem", record["title"], record["person_id"], dynasty,
            section, sequence, text, normalized(text), source_id, record.get("source_external_id"),
            hashlib.sha256(text.encode("utf-8")).hexdigest(), "context_import",
            "背景语料；尚未开展逐首用典研究。",
        ),
    )
    passages = record.get("paragraphs") or [part for part in text.splitlines() if part.strip()]
    for number, passage_text in enumerate(passages, start=1):
        db.execute(
            "INSERT INTO passage(passage_id,work_id,passage_number,passage_type,text,normalized_text) VALUES (?,?,?,?,?,?)",
            (f"{record['work_id']}:p{number}", record["work_id"], number, "line_group", passage_text, normalized(passage_text)),
        )
    date_id = stable_id("date", record["work_id"], record["dating_method"])
    db.execute(
        """
        INSERT INTO date_assertion
        (date_assertion_id,work_id,year_start,year_end,date_label,precision,certainty,dating_method,
         source_id,evidence_note,reviewer,reviewed_on)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            date_id, record["work_id"], record["year_start"], record["year_end"],
            f"约{record['year_start']}—{record['year_end']}年",
            "range", "possible", record["dating_method"], source_id,
            "仅作外圈位置代理，不等同于逐首创作年份。", "Codex 初筛", "2026-08-15",
        ),
    )


for record in tang_records:
    insert_work(record, "唐", "唐三百诗人其他作品", "src:chinese-poetry", None)
for record in song_records:
    insert_work(record, "宋", "宋词三百首", "src:rime-songci300", record["sequence"])

db.commit()

with (DATA / "tang300_authors_other_works.jsonl").open("w", encoding="utf-8") as handle:
    for record in tang_records:
        public = {key: value for key, value in record.items() if key != "person_id"}
        handle.write(json.dumps(public, ensure_ascii=False, separators=(",", ":")) + "\n")

with (DATA / "songci300.jsonl").open("w", encoding="utf-8") as handle:
    for record in song_records:
        public = {key: value for key, value in record.items() if key != "person_id"}
        handle.write(json.dumps(public, ensure_ascii=False, separators=(",", ":")) + "\n")

summary_rows = []
for corpus, records, fallback in [
    ("唐三百诗人其他作品", tang_records, (618, 907)),
    ("宋词三百首", song_records, (960, 1279)),
]:
    grouped = defaultdict(list)
    for record in records:
        grouped[record["author"]].append(record)
    for author, group in sorted(grouped.items()):
        start = min(record["year_start"] for record in group)
        end = max(record["year_end"] for record in group)
        summary_rows.append({
            "corpus": corpus,
            "author": author,
            "work_count": len(group),
            "year_start": start,
            "year_end": end,
            "plot_year": round((start + end) / 2),
            "dating_method": Counter(record["dating_method"] for record in group).most_common(1)[0][0],
            "sample_titles": "；".join(record["title"] for record in group[:4]),
        })

with (DATA / "context_author_groups.csv").open("w", encoding="utf-8-sig", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=list(summary_rows[0]))
    writer.writeheader()
    writer.writerows(summary_rows)

stats_path = LIB / "build_stats.json"
stats = json.loads(stats_path.read_text(encoding="utf-8"))
stats.update({
    "tang300_author_other_works": len(tang_records),
    "songci300_works": len(song_records),
    "context_author_groups": len(summary_rows),
    "works_total_after_context": db.execute("SELECT COUNT(*) FROM work").fetchone()[0],
    "date_assertions_after_context": db.execute("SELECT COUNT(*) FROM date_assertion").fetchone()[0],
})
stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

print(json.dumps({
    "tang_other": len(tang_records),
    "songci300": len(song_records),
    "author_groups": len(summary_rows),
}, ensure_ascii=False))
db.close()
