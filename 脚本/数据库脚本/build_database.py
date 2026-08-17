#!/usr/bin/env python3
"""Build the first Tang 300 citation-library database.

All automatically detected allusions remain machine candidates. The script never
promotes an exact string match to a verified scholarly assertion.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import re
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

try:
    from opencc import OpenCC
except ImportError as exc:  # pragma: no cover - dependency error is user-facing
    raise SystemExit(
        "Missing dependency: pip install opencc-python-reimplemented"
    ) from exc


ACCESS_DATE = "2026-08-15"
HTML_TAG_RE = re.compile(r"<[^>]+>")
HAN_AND_ALNUM_RE = re.compile(r"[^\u3400-\u9fffA-Za-z0-9]+")
TRAILING_SENSE_RE = re.compile(r"\d+$")
BOOK_RE = re.compile(r"《([^》]+)》")
OPENCC = OpenCC("t2s")


def stable_id(prefix: str, *parts: object) -> str:
    raw = "\u241f".join(str(p) for p in parts)
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:18]
    return f"{prefix}:{digest}"


def strip_html(value: str | None) -> str:
    if not value:
        return ""
    return html.unescape(HTML_TAG_RE.sub("", value)).strip()


def normalized(value: str | None) -> str:
    simplified = OPENCC.convert(strip_html(value or ""))
    return HAN_AND_ALNUM_RE.sub("", simplified)


def source_work_from_content(source_content: str) -> tuple[str | None, str | None]:
    match = BOOK_RE.search(strip_html(source_content))
    if not match:
        return None, None
    citation = match.group(1).strip()
    parts = re.split(r"[·•]", citation, maxsplit=1)
    title = parts[0].strip() or citation
    location = parts[1].strip() if len(parts) == 2 else None
    return title, location


def load_poems(path: Path) -> list[dict]:
    root = json.loads(path.read_text(encoding="utf-8"))
    poems: list[dict] = []
    sequence = 0
    for section in root["content"]:
        for item in section["content"]:
            sequence += 1
            poems.append(
                {
                    "sequence": sequence,
                    "section": section["type"],
                    "title": item["chapter"],
                    "subtitle": item.get("subchapter"),
                    "author": item["author"],
                    "paragraphs": item["paragraphs"],
                }
            )
    return poems


def load_allusions(path: Path) -> list[dict]:
    rows: list[dict] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if line.strip():
                row = json.loads(line)
                row["_line_number"] = line_number
                rows.append(row)
    return rows


def insert_sources(conn: sqlite3.Connection) -> None:
    rows = [
        (
            "src:tang300-chinese-poetry",
            "《唐诗三百首》JSON（蒙学分类版）",
            "chinese-poetry/chinese-poetry",
            "https://github.com/chinese-poetry/chinese-poetry/blob/master/蒙学/tangshisanbaishou.json",
            "MIT",
            ACCESS_DATE,
            "chinese-poetry contributors, tangshisanbaishou.json",
            "本快照含七类、320个作品单元、75位署名作者；用作底库，尚未替代学术校勘本。",
        ),
        (
            "src:allusion-resource",
            "古汉语典故资源库 core_structure_09",
            "Ancient Chinese Allusion Resource Database",
            "https://github.com/KaijieMo-kj/Ancient-Chinese-Allusion-Resource-Database",
            "MIT",
            ACCESS_DATE,
            "莫凯洁、丘子靓、王予沛、胡韧奋：《古汉语典故资源库的构建及应用研究》，2024。",
            "典故词、典源、释义和例句；自动匹配结果必须人工复核。",
        ),
        (
            "src:manual-research",
            "人工系年与用典审核",
            "Tang 300 Citation Library",
            None,
            None,
            ACCESS_DATE,
            None,
            "供后续录入校注本、系年研究和页码证据。",
        ),
    ]
    conn.executemany(
        "INSERT INTO source_record VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows
    )


def insert_poems(conn: sqlite3.Connection, poems: list[dict]) -> dict[int, str]:
    poem_ids: dict[int, str] = {}
    for poem in poems:
        sequence = poem["sequence"]
        work_id = f"t300:{sequence:03d}"
        poem_ids[sequence] = work_id
        author = poem["author"].strip()
        person_id = stable_id("person", author)
        conn.execute(
            "INSERT OR IGNORE INTO person(person_id, canonical_name, dynasty) VALUES (?, ?, '唐')",
            (person_id, author),
        )
        title = poem["title"].strip()
        if poem["subtitle"]:
            title = f"{title} {poem['subtitle'].strip()}"
        source_text = "\n".join(poem["paragraphs"])
        text_hash = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
        conn.execute(
            """
            INSERT INTO work(
                work_id, work_type, title, author_person_id, dynasty,
                anthology_section, anthology_sequence, source_text,
                normalized_text, source_id, text_sha256, record_status
            ) VALUES (?, 'poem', ?, ?, '唐', ?, ?, ?, ?, ?, ?, 'imported')
            """,
            (
                work_id,
                title,
                person_id,
                poem["section"],
                sequence,
                source_text,
                normalized(source_text),
                "src:tang300-chinese-poetry",
                text_hash,
            ),
        )
        for passage_number, text in enumerate(poem["paragraphs"], 1):
            passage_id = f"{work_id}:p{passage_number:02d}"
            conn.execute(
                """
                INSERT INTO passage(
                    passage_id, work_id, passage_number, passage_type, text, normalized_text
                ) VALUES (?, ?, ?, 'line_group', ?, ?)
                """,
                (passage_id, work_id, passage_number, text, normalized(text)),
            )
        conn.execute(
            "INSERT INTO work_tag(work_id, tag, source_id) VALUES (?, '唐诗三百首', ?)",
            (work_id, "src:tang300-chinese-poetry"),
        )
        conn.execute(
            "INSERT INTO work_tag(work_id, tag, source_id) VALUES (?, ?, ?)",
            (work_id, poem["section"], "src:tang300-chinese-poetry"),
        )
    return poem_ids


def insert_allusions(
    conn: sqlite3.Connection, allusions: list[dict]
) -> dict[str, list[dict]]:
    form_index: dict[str, list[dict]] = defaultdict(list)
    created_source_works: dict[str, str] = {}

    for row in allusions:
        headword = strip_html(row.get("典源词"))
        source_content = strip_html(row.get("典源内容"))
        allusion_id = stable_id("allusion", headword, source_content)
        source_title, source_location = source_work_from_content(source_content)
        source_work_id = None
        if source_title:
            key = normalized(source_title)
            source_work_id = created_source_works.get(key)
            if not source_work_id:
                source_work_id = stable_id("source-work", key)
                created_source_works[key] = source_work_id
                conn.execute(
                    """
                    INSERT OR IGNORE INTO work(
                        work_id, work_type, title, dynasty, source_id, record_status, notes
                    ) VALUES (?, 'book', ?, NULL, 'src:allusion-resource',
                              'bibliographic_stub', '由典源内容自动抽取；作者、年代和版本待人工核定。')
                    """,
                    (source_work_id, source_title),
                )
        conn.execute(
            """
            INSERT INTO allusion(
                allusion_id, headword, source_content, source_work_id,
                source_location, source_id
            ) VALUES (?, ?, ?, ?, ?, 'src:allusion-resource')
            """,
            (allusion_id, headword, source_content, source_work_id, source_location),
        )

        seen_forms: set[tuple[str, str]] = set()
        for derived in row.get("衍生列表", []):
            definition = strip_html(derived.get("释义"))
            candidate_groups = list(derived.get("同源列表", []))
            derived_form = TRAILING_SENSE_RE.sub("", strip_html(derived.get("典形词")))
            if derived_form and not candidate_groups:
                candidate_groups = [{"典形词": derived_form, "例句": []}]
            for group in candidate_groups:
                form = TRAILING_SENSE_RE.sub("", strip_html(group.get("典形词")))
                if not form:
                    continue
                form_key = (form, definition)
                if form_key in seen_forms:
                    continue
                seen_forms.add(form_key)
                examples = [strip_html(x) for x in group.get("例句", [])]
                example_text = "\n".join(x for x in examples if x)
                form_id = stable_id("form", allusion_id, form, definition)
                conn.execute(
                    """
                    INSERT INTO allusion_form(
                        allusion_form_id, allusion_id, form, definition, example_text
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (form_id, allusion_id, form, definition, example_text or None),
                )
                norm_form = normalized(form)
                if len(norm_form) >= 2:
                    form_index[norm_form].append(
                        {
                            "allusion_id": allusion_id,
                            "form_id": form_id,
                            "form": form,
                            "examples": examples,
                            "source_work_id": source_work_id,
                            "source_location": source_location,
                        }
                    )
    return form_index


def candidate_confidence(form_length: int, aligned_example: bool, ambiguity: int) -> float:
    if aligned_example:
        base = 0.95
    elif form_length >= 5:
        base = 0.78
    elif form_length == 4:
        base = 0.70
    elif form_length == 3:
        base = 0.52
    else:
        base = 0.32
    if ambiguity > 1:
        base -= min(0.20, (ambiguity - 1) * 0.05)
    return round(max(0.10, base), 2)


def detect_candidates(
    conn: sqlite3.Connection,
    form_index: dict[str, list[dict]],
    min_confidence: float,
) -> int:
    passages = conn.execute(
        "SELECT passage_id, work_id, text, normalized_text FROM passage"
    ).fetchall()

    # Suppress highly frequent two-character forms; they are poor influence evidence.
    corpus_frequency: dict[str, int] = {}
    for norm_form in form_index:
        if len(norm_form) == 2:
            corpus_frequency[norm_form] = sum(
                1 for passage in passages if norm_form in passage[3]
            )

    inserted = 0
    for passage_id, work_id, passage_text, passage_norm in passages:
        best_by_allusion: dict[str, tuple[str, dict, bool]] = {}
        for norm_form, entries in form_index.items():
            if norm_form not in passage_norm:
                continue
            if len(norm_form) == 2 and corpus_frequency.get(norm_form, 0) > 15:
                continue
            ambiguity = len({entry["allusion_id"] for entry in entries})
            for entry in entries:
                aligned = any(
                    len(passage_norm) >= 6 and passage_norm in normalized(example)
                    for example in entry["examples"]
                )
                current = best_by_allusion.get(entry["allusion_id"])
                if current is None or (aligned, len(norm_form)) > (
                    current[2],
                    len(current[0]),
                ):
                    entry = dict(entry)
                    entry["ambiguity"] = ambiguity
                    best_by_allusion[entry["allusion_id"]] = (norm_form, entry, aligned)

        for norm_form, entry, aligned in best_by_allusion.values():
            confidence = candidate_confidence(
                len(norm_form), aligned, entry["ambiguity"]
            )
            if confidence <= min_confidence:
                continue
            method = (
                "dictionary_example_alignment" if aligned else "exact_allusion_form_match"
            )
            evidence_id = stable_id(
                "evidence", passage_id, entry["allusion_id"], entry["form"], method
            )
            matching_examples = [
                example
                for example in entry["examples"]
                if len(passage_norm) >= 6 and passage_norm in normalized(example)
            ]
            conn.execute(
                """
                INSERT INTO evidence(
                    evidence_id, evidence_type, quotation, source_id, note
                ) VALUES (?, ?, ?, 'src:allusion-resource', ?)
                """,
                (
                    evidence_id,
                    "dictionary_example" if aligned else "string_match",
                    "\n".join(matching_examples) or passage_text,
                    "例句与整段文本对齐。" if aligned else "典形词与诗句精确匹配；尚不能证明实际影响。",
                ),
            )
            edge_id = stable_id(
                "edge", passage_id, entry["allusion_id"], entry["form"], method
            )
            conn.execute(
                """
                INSERT INTO intertext_edge(
                    edge_id, citing_work_id, citing_passage_id, cited_work_id,
                    allusion_id, relation_type, matched_form, source_location,
                    confidence, review_status, detection_method, evidence_id
                ) VALUES (?, ?, ?, ?, ?, 'allusion', ?, ?, ?,
                          'machine_candidate', ?, ?)
                """,
                (
                    edge_id,
                    work_id,
                    passage_id,
                    entry["source_work_id"],
                    entry["allusion_id"],
                    entry["form"],
                    entry["source_location"],
                    confidence,
                    method,
                    evidence_id,
                ),
            )
            inserted += 1
    return inserted


def write_csv(path: Path, columns: list[str], rows: list[sqlite3.Row]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([row[column] for column in columns])


def export_outputs(conn: sqlite3.Connection, output_dir: Path) -> dict[str, int]:
    conn.row_factory = sqlite3.Row

    catalog_columns = [
        "work_id",
        "anthology_sequence",
        "anthology_section",
        "title",
        "author",
        "source_text",
        "date_assertion_count",
        "candidate_edge_count",
    ]
    catalog = conn.execute(
        "SELECT * FROM v_poem_catalog ORDER BY anthology_sequence"
    ).fetchall()
    write_csv(output_dir / "poem_catalog.csv", catalog_columns, catalog)

    queue_columns = [
        "work_id",
        "anthology_sequence",
        "anthology_section",
        "title",
        "author",
        "year_start",
        "year_end",
        "date_label",
        "precision",
        "certainty",
        "dating_method",
        "source_locator",
        "evidence_note",
    ]
    queue_rows = []
    for row in catalog:
        queue_rows.append(
            {
                "work_id": row["work_id"],
                "anthology_sequence": row["anthology_sequence"],
                "anthology_section": row["anthology_section"],
                "title": row["title"],
                "author": row["author"],
                "year_start": "",
                "year_end": "",
                "date_label": "",
                "precision": "unknown",
                "certainty": "unknown",
                "dating_method": "",
                "source_locator": "",
                "evidence_note": "",
            }
        )
    with (output_dir / "dating_research_queue.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=queue_columns)
        writer.writeheader()
        writer.writerows(queue_rows)

    review_columns = [
        "edge_id",
        "anthology_sequence",
        "author",
        "poem_title",
        "citing_text",
        "matched_form",
        "allusion_headword",
        "proposed_source_work",
        "source_location",
        "source_content",
        "confidence",
        "detection_method",
        "review_status",
    ]
    review_rows = conn.execute("SELECT * FROM v_edge_review_queue").fetchall()
    write_csv(output_dir / "allusion_review_queue.csv", review_columns, review_rows)

    node_columns = ["node_id", "node_type", "label", "title", "author"]
    node_rows = conn.execute(
        """
        SELECT w.work_id AS node_id, w.work_type AS node_type,
               CASE WHEN p.canonical_name IS NULL THEN w.title
                    ELSE p.canonical_name || '《' || w.title || '》' END AS label,
               w.title, p.canonical_name AS author
        FROM work w LEFT JOIN person p ON p.person_id = w.author_person_id
        WHERE w.work_type = 'poem'
           OR EXISTS (
                SELECT 1 FROM intertext_edge ie WHERE ie.cited_work_id = w.work_id
           )
        ORDER BY w.work_type, w.anthology_sequence, w.title
        """
    ).fetchall()
    write_csv(output_dir / "graph_nodes.csv", node_columns, node_rows)

    edge_columns = [
        "edge_id",
        "source_node_id",
        "target_node_id",
        "relation_type",
        "matched_form",
        "allusion_headword",
        "confidence",
        "review_status",
    ]
    edge_rows = conn.execute(
        """
        SELECT ie.edge_id, ie.citing_work_id AS source_node_id,
               ie.cited_work_id AS target_node_id, ie.relation_type,
               ie.matched_form, a.headword AS allusion_headword,
               ie.confidence, ie.review_status
        FROM intertext_edge ie
        LEFT JOIN allusion a ON a.allusion_id = ie.allusion_id
        WHERE ie.cited_work_id IS NOT NULL
        ORDER BY ie.confidence DESC, ie.edge_id
        """
    ).fetchall()
    write_csv(output_dir / "graph_edges.csv", edge_columns, edge_rows)

    stats = {
        "poems": conn.execute(
            "SELECT COUNT(*) FROM work WHERE work_type='poem'"
        ).fetchone()[0],
        "authors": conn.execute("SELECT COUNT(*) FROM person").fetchone()[0],
        "passages": conn.execute("SELECT COUNT(*) FROM passage").fetchone()[0],
        "allusions": conn.execute("SELECT COUNT(*) FROM allusion").fetchone()[0],
        "allusion_forms": conn.execute(
            "SELECT COUNT(*) FROM allusion_form"
        ).fetchone()[0],
        "candidate_edges": conn.execute(
            "SELECT COUNT(*) FROM intertext_edge"
        ).fetchone()[0],
        "example_aligned_edges": conn.execute(
            "SELECT COUNT(*) FROM intertext_edge WHERE detection_method='dictionary_example_alignment'"
        ).fetchone()[0],
        "poems_with_candidates": conn.execute(
            "SELECT COUNT(DISTINCT citing_work_id) FROM intertext_edge"
        ).fetchone()[0],
        "verified_edges": conn.execute(
            "SELECT COUNT(*) FROM intertext_edge WHERE review_status='verified'"
        ).fetchone()[0],
        "date_assertions": conn.execute(
            "SELECT COUNT(*) FROM date_assertion"
        ).fetchone()[0],
        "graph_nodes": len(node_rows),
        "graph_edges": len(edge_rows),
    }
    (output_dir / "build_stats.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return stats


def write_quality_report(
    output_dir: Path, stats: dict[str, int], min_confidence: float
) -> None:
    report = f"""# 第一版数据质量报告

## 已完成

- 作品：{stats['poems']} 首（本数据版本的作品单元数）
- 作者：{stats['authors']} 位
- 诗句段落：{stats['passages']} 条
- 已导入典故：{stats['allusions']} 个
- 典形词：{stats['allusion_forms']} 个
- 机器候选边：{stats['candidate_edges']} 条，覆盖 {stats['poems_with_candidates']} 首诗
- 其中词典例句与整段诗句对齐：{stats['example_aligned_edges']} 条
- 已人工确认的边：{stats['verified_edges']} 条
- 已录入系年断言：{stats['date_assertions']} 条

## 解释

本版只保留 `confidence > {min_confidence}` 的记录。数据库已经建立作品节点、
典源书节点和候选连线，但所有自动连线仍标记为
`machine_candidate`。精确词形相同只能生成审核线索，不能单独证明唐代诗人实际
引用了该典源。`dictionary_example_alignment` 的优先级较高，但仍需回到校注本
核定。

系年表目前故意为空。下一阶段需逐首依据专业系年成果录入，并允许一首诗保存
多条互相竞争的年代判断。典源书节点目前是由典源说明自动抽取的书名占位记录，
其作者、成书年代、篇章层级和版本尚待核定。

## 下一轮审核优先级

1. 先审 `allusion_review_queue.csv` 中 `dictionary_example_alignment` 的记录。
2. 每确认一条边，都应补入校注本名称、页码、引文和审核人。
3. 系年应优先处理有明确历史事件、赠答对象或作者行迹锚点的作品。
"""
    (output_dir / "DATA_QUALITY.md").write_text(report, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--poems", type=Path, required=True)
    parser.add_argument("--allusions", type=Path, required=True)
    parser.add_argument("--schema", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--min-confidence",
        type=float,
        default=0.9,
        help="Only retain candidate edges with confidence strictly above this value.",
    )
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    db_path = args.output_dir / "tang300_citation_library.sqlite"
    if db_path.exists():
        db_path.unlink()

    poems = load_poems(args.poems)
    allusions = load_allusions(args.allusions)
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(args.schema.read_text(encoding="utf-8"))
        insert_sources(conn)
        insert_poems(conn, poems)
        form_index = insert_allusions(conn, allusions)
        detect_candidates(conn, form_index, args.min_confidence)
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
        stats = export_outputs(conn, args.output_dir)
    finally:
        conn.close()

    write_quality_report(args.output_dir, stats, args.min_confidence)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
