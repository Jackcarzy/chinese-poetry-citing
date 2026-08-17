from __future__ import annotations

import csv
import hashlib
import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "tang300_citation_library.sqlite"
CSV_PATHS = [
    ROOT / "data" / "manual_work_dates.csv",
    ROOT / "data" / "cnkgraph_work_dates.csv",
]
PROXY_METHODS = {"朝代范围代理", "作者生卒年代理"}


def assertion_id(work_id: str) -> str:
    digest = hashlib.sha1(f"manual-date|{work_id}".encode()).hexdigest()[:18]
    return f"date:manual:{digest}"


def main() -> None:
    rows = []
    for csv_path in CSV_PATHS:
        if not csv_path.exists():
            continue
        with csv_path.open(encoding="utf-8-sig", newline="") as handle:
            rows.extend(csv.DictReader(handle))
    # A hand-reviewed row wins if the same work is also found by a batch source.
    rows_by_work = {row["work_id"]: row for row in reversed(rows)}
    rows = list(rows_by_work.values())

    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA foreign_keys = ON")
    known = {row[0] for row in db.execute("SELECT work_id FROM work")}
    unknown = sorted({row["work_id"] for row in rows} - known)
    if unknown:
        raise ValueError(f"unknown work ids: {unknown}")

    with db:
        for row in rows:
            db.execute(
                """
                INSERT INTO source_record (
                    source_id,title,project,url,accessed_on,citation_text,notes
                ) VALUES (?,?,?,?,?,?,?)
                ON CONFLICT(source_id) DO UPDATE SET
                    title=excluded.title, project=excluded.project, url=excluded.url,
                    accessed_on=excluded.accessed_on, citation_text=excluded.citation_text,
                    notes=excluded.notes
                """,
                (
                    row["source_id"], row["source_title"], row["source_project"],
                    row["source_url"], row["accessed_on"], row["evidence_note"],
                    "逐首创作年代人工复核来源。",
                ),
            )
            placeholders = ",".join("?" for _ in PROXY_METHODS)
            db.execute(
                f"DELETE FROM date_assertion WHERE work_id=? AND dating_method IN ({placeholders})",
                (row["work_id"], *sorted(PROXY_METHODS)),
            )
            db.execute(
                """
                INSERT INTO date_assertion (
                    date_assertion_id,work_id,year_start,year_end,date_label,
                    precision,certainty,dating_method,source_id,source_locator,
                    evidence_note,reviewer,reviewed_on
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(date_assertion_id) DO UPDATE SET
                    year_start=excluded.year_start, year_end=excluded.year_end,
                    date_label=excluded.date_label, precision=excluded.precision,
                    certainty=excluded.certainty, dating_method=excluded.dating_method,
                    source_id=excluded.source_id, source_locator=excluded.source_locator,
                    evidence_note=excluded.evidence_note, reviewer=excluded.reviewer,
                    reviewed_on=excluded.reviewed_on
                """,
                (
                    assertion_id(row["work_id"]), row["work_id"],
                    int(row["year_start"]), int(row["year_end"]), row["date_label"],
                    row["precision"], row["certainty"], row["dating_method"],
                    row["source_id"], row["source_locator"], row["evidence_note"],
                    row["reviewer"], row["reviewed_on"],
                ),
            )

    db.close()
    print(f"applied {len(rows)} source-backed work date(s)")


if __name__ == "__main__":
    main()
