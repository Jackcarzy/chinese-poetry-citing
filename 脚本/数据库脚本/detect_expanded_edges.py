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
ROOT = LIB.parents[1]
DB_PATH = LIB / "tang300_citation_library.sqlite"
STATUS = "context_import_expanded"

sys.path.insert(0, str(ROOT / "work" / "vendor"))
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
db.execute("PRAGMA journal_mode = WAL")
db.execute("PRAGMA synchronous = NORMAL")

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
db.execute("DELETE FROM passage WHERE work_id IN (SELECT work_id FROM work WHERE record_status=?)", (STATUS,))

form_rows = db.execute(
    """
    SELECT af.allusion_id,af.form,af.example_text,a.source_work_id,a.source_location
    FROM allusion_form af JOIN allusion a ON a.allusion_id=af.allusion_id
    WHERE af.example_text IS NOT NULL AND trim(af.example_text)!=''
    """
).fetchall()

form_allusions: dict[str, set[str]] = defaultdict(set)
prepared = []
for row in form_rows:
    norm_form = normalized(row["form"])
    if not norm_form:
        continue
    form_allusions[norm_form].add(row["allusion_id"])
    prepared.append((row, norm_form))

gram_index: dict[str, list[dict]] = defaultdict(list)
for row, norm_form in prepared:
    if len(form_allusions[norm_form]) != 1:
        continue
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
        for gram in {norm_example[i:i + 6] for i in range(len(norm_example) - 5)}:
            gram_index[gram].append(entry)

works = db.execute(
    "SELECT work_id,source_text FROM work WHERE record_status=? ORDER BY work_id",
    (STATUS,),
).fetchall()

inserted = 0
connected: set[str] = set()
db.commit()
db.execute("BEGIN")
for work_index, work in enumerate(works, start=1):
    for line_number, line in enumerate((work["source_text"] or "").splitlines(), start=1):
        line = line.strip()
        line_norm = normalized(line)
        if len(line_norm) < 6:
            continue
        candidates = gram_index.get(line_norm[:6], ())
        best_by_allusion: dict[str, dict] = {}
        for entry in candidates:
            if line_norm not in entry["norm_example"]:
                continue
            if entry["norm_form"] not in line_norm:
                continue
            current = best_by_allusion.get(entry["allusion_id"])
            if current is None or len(entry["norm_form"]) > len(current["norm_form"]):
                best_by_allusion[entry["allusion_id"]] = entry
        if not best_by_allusion:
            continue

        passage_id = f"{work['work_id']}:p{line_number}"
        db.execute(
            """
            INSERT INTO passage(passage_id,work_id,passage_number,passage_type,text,normalized_text)
            VALUES (?,?,?,?,?,?)
            """,
            (passage_id, work["work_id"], line_number, "matched_line_group", line, line_norm),
        )
        for entry in best_by_allusion.values():
            method = "dictionary_example_alignment"
            evidence_id = stable_id("evidence", passage_id, entry["allusion_id"], entry["form"], method)
            edge_id = stable_id("edge", passage_id, entry["allusion_id"], entry["form"], method)
            db.execute(
                """
                INSERT INTO evidence(evidence_id,evidence_type,quotation,source_id,note)
                VALUES (?, 'dictionary_example', ?, 'src:allusion-resource', '例句与整段文本对齐。')
                """,
                (evidence_id, entry["example"]),
            )
            db.execute(
                """
                INSERT INTO intertext_edge(
                    edge_id,citing_work_id,citing_passage_id,cited_work_id,allusion_id,
                    relation_type,matched_form,source_location,confidence,review_status,
                    detection_method,evidence_id
                ) VALUES (?,?,?,?,?,'allusion',?,?,0.95,'machine_candidate',?,?)
                """,
                (
                    edge_id, work["work_id"], passage_id, entry["source_work_id"],
                    entry["allusion_id"], entry["form"], entry["source_location"], method, evidence_id,
                ),
            )
            inserted += 1
            connected.add(work["work_id"])
    if work_index % 50000 == 0:
        print(f"scanned {work_index}/{len(works)} works; {inserted} edges", flush=True)
db.commit()

rows = db.execute(
    """
    SELECT w.anthology_section,w.work_id,w.title,p.canonical_name author,
           ps.text citing_text,sw.title cited_work,e.source_location,e.matched_form,
           e.confidence,a.source_content
    FROM intertext_edge e JOIN work w ON w.work_id=e.citing_work_id
    LEFT JOIN person p ON p.person_id=w.author_person_id
    LEFT JOIN passage ps ON ps.passage_id=e.citing_passage_id
    LEFT JOIN work sw ON sw.work_id=e.cited_work_id
    LEFT JOIN allusion a ON a.allusion_id=e.allusion_id
    WHERE w.record_status=? AND e.confidence>0.9
    ORDER BY w.anthology_section,w.title,e.edge_id
    """,
    (STATUS,),
).fetchall()

columns = rows[0].keys() if rows else [
    "anthology_section", "work_id", "title", "author", "citing_text", "cited_work",
    "source_location", "matched_form", "confidence", "source_content",
]
with (LIB / "expanded_allusion_edges.csv").open("w", encoding="utf-8-sig", newline="") as handle:
    writer = csv.writer(handle)
    writer.writerow(columns)
    writer.writerows([row[column] for column in columns] for row in rows)

stats_path = LIB / "build_stats.json"
stats = json.loads(stats_path.read_text(encoding="utf-8"))
stats.update({
    "expanded_candidate_edges": len(rows),
    "expanded_connected_works": len(connected),
    "high_confidence_edges_total_after_expansion": db.execute(
        "SELECT COUNT(*) FROM intertext_edge WHERE confidence>0.9"
    ).fetchone()[0],
})
stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

print(json.dumps({
    "works_scanned": len(works),
    "inserted_edges": inserted,
    "connected_works": len(connected),
}, ensure_ascii=False))
db.close()
