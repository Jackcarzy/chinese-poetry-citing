#!/usr/bin/env python3
"""Import researched date estimates without rebuilding the base graph."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sqlite3
from pathlib import Path


SOURCE_ID = "src:dating-research-2026-08-15"


def stable_id(work_id: str) -> str:
    digest = hashlib.sha256(work_id.encode("utf-8")).hexdigest()[:18]
    return f"date:research:{digest}"


def read_estimates(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    required = {
        "entity_kind", "work_id", "year_start", "year_end", "plot_year",
        "precision", "certainty", "date_label", "dating_method",
        "evidence_note", "source_url",
    }
    missing = required - set(rows[0]) if rows else required
    if missing:
        raise ValueError(f"date estimate columns missing: {sorted(missing)}")
    return rows


def update_dating_queue(db: sqlite3.Connection, output_path: Path) -> None:
    fields = [
        "work_id", "anthology_sequence", "anthology_section", "title", "author",
        "year_start", "year_end", "date_label", "precision", "certainty",
        "dating_method", "source_locator", "evidence_note",
    ]
    rows = db.execute(
        """
        SELECT w.work_id, w.anthology_sequence, w.anthology_section,
               w.title, p.canonical_name AS author,
               da.year_start, da.year_end, da.date_label,
               COALESCE(da.precision, 'unknown') AS precision,
               COALESCE(da.certainty, 'unknown') AS certainty,
               da.dating_method, da.source_locator, da.evidence_note
        FROM work w
        LEFT JOIN person p ON p.person_id = w.author_person_id
        LEFT JOIN date_assertion da
          ON da.work_id = w.work_id
         AND da.date_assertion_id LIKE 'date:research:%'
        WHERE w.work_type = 'poem'
        ORDER BY w.anthology_sequence
        """
    ).fetchall()
    with output_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(fields)
        writer.writerows(rows)


def update_stats(path: Path, date_count: int) -> None:
    stats = json.loads(path.read_text(encoding="utf-8"))
    stats["date_assertions"] = date_count
    path.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def export_temporal_anomalies(db: sqlite3.Connection, output_path: Path) -> None:
    fields = [
        "edge_id", "poem_id", "poem_title", "poem_year_start", "poem_year_end",
        "source_work_id", "source_title", "source_year_start", "source_year_end",
        "matched_form", "confidence", "review_status", "reason",
    ]
    rows = db.execute(
        """
        SELECT e.edge_id, pw.work_id, pw.title, pda.year_start, pda.year_end,
               sw.work_id, sw.title, sda.year_start, sda.year_end,
               e.matched_form, e.confidence, e.review_status,
               '现传典源书的最早估计成书年晚于诗歌最晚估计创作年'
        FROM intertext_edge e
        JOIN work pw ON pw.work_id = e.citing_work_id
        JOIN work sw ON sw.work_id = e.cited_work_id
        JOIN date_assertion pda ON pda.work_id = pw.work_id
          AND pda.date_assertion_id LIKE 'date:research:%'
        JOIN date_assertion sda ON sda.work_id = sw.work_id
          AND sda.date_assertion_id LIKE 'date:research:%'
        WHERE e.confidence > 0.9
          AND sda.year_start > pda.year_end
        ORDER BY pda.year_end, sw.title
        """
    ).fetchall()
    with output_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(fields)
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, default=Path("tang300_citation_library.sqlite"))
    parser.add_argument("--dates", type=Path, default=Path("data/date_estimates.csv"))
    args = parser.parse_args()

    rows = read_estimates(args.dates)
    db = sqlite3.connect(args.database)
    db.execute("PRAGMA foreign_keys = ON")
    known = {row[0] for row in db.execute("SELECT work_id FROM work")}
    unknown = sorted({row["work_id"] for row in rows} - known)
    if unknown:
        raise ValueError(f"unknown work ids: {unknown}")

    with db:
        db.execute(
            """
            INSERT INTO source_record (
                source_id, title, project, url, accessed_on, citation_text, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_id) DO UPDATE SET
                title=excluded.title, project=excluded.project, url=excluded.url,
                accessed_on=excluded.accessed_on,
                citation_text=excluded.citation_text, notes=excluded.notes
            """,
            (
                SOURCE_ID,
                "《唐诗三百首》引用库公开资料系年汇编",
                "唐诗三百首引用库",
                "https://zhuanlan.zhihu.com/p/450879752",
                "2026-08-15",
                "逐条来源见 date_assertion.source_locator 与 data/date_estimates.csv",
                "知乎年表与中华诗词网作为辅助导航；具体年份尽量使用逐行来源复核。",
            ),
        )
        db.execute("DELETE FROM date_assertion WHERE date_assertion_id LIKE 'date:research:%'")
        for row in rows:
            note = row["evidence_note"]
            note += f"；可视化代表年份={row['plot_year']}（仅用于定位）"
            db.execute(
                """
                INSERT INTO date_assertion (
                    date_assertion_id, work_id, year_start, year_end, date_label,
                    precision, certainty, dating_method, source_id,
                    source_locator, evidence_note, reviewer, reviewed_on
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    stable_id(row["work_id"]), row["work_id"],
                    int(row["year_start"]), int(row["year_end"]), row["date_label"],
                    row["precision"], row["certainty"], row["dating_method"],
                    SOURCE_ID, row["source_url"], note,
                    "Codex preliminary research", "2026-08-15",
                ),
            )

    update_dating_queue(db, args.database.parent / "dating_research_queue.csv")
    export_temporal_anomalies(db, args.database.parent / "temporal_anomalies.csv")
    count = db.execute("SELECT COUNT(*) FROM date_assertion").fetchone()[0]
    db.close()
    update_stats(args.database.parent / "build_stats.json", count)
    print(json.dumps({"imported": len(rows), "date_assertions": count}, ensure_ascii=False))


if __name__ == "__main__":
    main()
