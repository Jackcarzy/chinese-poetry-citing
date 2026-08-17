from __future__ import annotations

import csv
import hashlib
import html
import json
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

LIB = Path(__file__).resolve().parent
DB_PATH = LIB / "tang300_citation_library.sqlite"
sys.path.insert(0, str(LIB.parents[1] / "work" / "vendor"))
from opencc import OpenCC  # type: ignore  # noqa: E402

OPENCC = OpenCC("t2s")
HTML_TAG_RE = re.compile(r"<[^>]+>")
HAN_AND_ALNUM_RE = re.compile(r"[^\u3400-\u9fffA-Za-z0-9]+")


def normalized(value: str | None) -> str:
    clean = html.unescape(HTML_TAG_RE.sub("", value or ""))
    return HAN_AND_ALNUM_RE.sub("", OPENCC.convert(clean))


def stable_id(prefix: str, *parts: object) -> str:
    raw = "\u241f".join(str(part) for part in parts)
    return f"{prefix}:{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:18]}"


db = sqlite3.connect(DB_PATH)
db.row_factory = sqlite3.Row
db.execute("PRAGMA foreign_keys = ON")

old_evidence = [
    row[0] for row in db.execute("""
        SELECT e.evidence_id FROM intertext_edge e
        JOIN work w ON w.work_id=e.citing_work_id
        WHERE w.record_status='context_import'
    """)
]
db.execute("""
    DELETE FROM intertext_edge
    WHERE citing_work_id IN (SELECT work_id FROM work WHERE record_status='context_import')
""")
if old_evidence:
    db.executemany("DELETE FROM evidence WHERE evidence_id=?", ((item,) for item in old_evidence))

form_rows = db.execute("""
    SELECT af.allusion_id,af.form,af.example_text,
           a.source_work_id,a.source_location
    FROM allusion_form af JOIN allusion a ON a.allusion_id=af.allusion_id
    WHERE af.example_text IS NOT NULL AND trim(af.example_text)!=''
""").fetchall()

form_allusions: dict[str, set[str]] = defaultdict(set)
prepared = []
for row in form_rows:
    norm_form = normalized(row["form"])
    if not norm_form:
        continue
    form_allusions[norm_form].add(row["allusion_id"])
    prepared.append((row, norm_form))

# A six-character inverted index replaces the quadratic scan over 23k forms.
gram_index: dict[str, list[dict]] = defaultdict(list)
for row, norm_form in prepared:
    if len(form_allusions[norm_form]) != 1:
        continue  # ambiguity penalty would lower confidence to <= 0.9
    for example in row["example_text"].splitlines():
        norm_example = normalized(example)
        if len(norm_example) < 6:
            continue
        entry = {
            "allusion_id": row["allusion_id"],
            "form": row["form"],
            "norm_form": norm_form,
            "example": example,
            "norm_example": norm_example,
            "source_work_id": row["source_work_id"],
            "source_location": row["source_location"],
        }
        for gram in {norm_example[i:i+6] for i in range(len(norm_example) - 5)}:
            gram_index[gram].append(entry)

passages = db.execute("""
    SELECT ps.passage_id,ps.work_id,ps.text,ps.normalized_text
    FROM passage ps JOIN work w ON w.work_id=ps.work_id
    WHERE w.record_status='context_import'
""").fetchall()

inserted = 0
for passage in passages:
    passage_norm = normalized(passage["normalized_text"] or passage["text"])
    if len(passage_norm) < 6:
        continue
    candidates = gram_index.get(passage_norm[:6], ())
    best_by_allusion: dict[str, dict] = {}
    for entry in candidates:
        if passage_norm not in entry["norm_example"]:
            continue
        if entry["norm_form"] not in passage_norm:
            continue
        current = best_by_allusion.get(entry["allusion_id"])
        if current is None or len(entry["norm_form"]) > len(current["norm_form"]):
            best_by_allusion[entry["allusion_id"]] = entry

    for entry in best_by_allusion.values():
        method = "dictionary_example_alignment"
        evidence_id = stable_id("evidence", passage["passage_id"], entry["allusion_id"], entry["form"], method)
        edge_id = stable_id("edge", passage["passage_id"], entry["allusion_id"], entry["form"], method)
        db.execute("""
            INSERT INTO evidence(evidence_id,evidence_type,quotation,source_id,note)
            VALUES (?, 'dictionary_example', ?, 'src:allusion-resource', '例句与整段文本对齐。')
        """, (evidence_id, entry["example"]))
        db.execute("""
            INSERT INTO intertext_edge(
                edge_id,citing_work_id,citing_passage_id,cited_work_id,allusion_id,
                relation_type,matched_form,source_location,confidence,review_status,
                detection_method,evidence_id
            ) VALUES (?,?,?,?,?,'allusion',?,?,0.95,'machine_candidate',?,?)
        """, (
            edge_id, passage["work_id"], passage["passage_id"], entry["source_work_id"],
            entry["allusion_id"], entry["form"], entry["source_location"], method, evidence_id,
        ))
        inserted += 1

db.commit()

rows = db.execute("""
    SELECT w.anthology_section,w.work_id,w.title,p.canonical_name author,
           ps.text citing_text,sw.title cited_work,e.source_location,e.matched_form,
           e.confidence,a.source_content
    FROM intertext_edge e JOIN work w ON w.work_id=e.citing_work_id
    LEFT JOIN person p ON p.person_id=w.author_person_id
    LEFT JOIN passage ps ON ps.passage_id=e.citing_passage_id
    LEFT JOIN work sw ON sw.work_id=e.cited_work_id
    LEFT JOIN allusion a ON a.allusion_id=e.allusion_id
    WHERE w.record_status='context_import' AND e.confidence>0.9
    ORDER BY w.anthology_section,w.title,e.edge_id
""").fetchall()

columns = rows[0].keys() if rows else [
    "anthology_section", "work_id", "title", "author", "citing_text", "cited_work",
    "source_location", "matched_form", "confidence", "source_content",
]
with (LIB / "context_allusion_edges.csv").open("w", encoding="utf-8-sig", newline="") as handle:
    writer = csv.writer(handle)
    writer.writerow(columns)
    writer.writerows([row[column] for column in columns] for row in rows)

stats_path = LIB / "build_stats.json"
stats = json.loads(stats_path.read_text(encoding="utf-8"))
stats.update({
    "context_candidate_edges": len(rows),
    "connected_tang_other_works": db.execute("""
        SELECT COUNT(DISTINCT w.work_id) FROM work w JOIN intertext_edge e ON e.citing_work_id=w.work_id
        WHERE w.anthology_section='唐三百诗人其他作品' AND e.confidence>0.9
    """).fetchone()[0],
    "connected_songci300_works": db.execute("""
        SELECT COUNT(DISTINCT w.work_id) FROM work w JOIN intertext_edge e ON e.citing_work_id=w.work_id
        WHERE w.anthology_section='宋词三百首' AND e.confidence>0.9
    """).fetchone()[0],
})
stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

print(json.dumps({
    "inserted": inserted,
    "connected_tang_other": stats["connected_tang_other_works"],
    "connected_songci300": stats["connected_songci300_works"],
}, ensure_ascii=False))
db.close()
