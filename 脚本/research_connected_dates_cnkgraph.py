"""Research dates for every high-confidence connected poem via CNKGraph.

Only an exact simplified-Chinese title + author match with an explicit Arabic
calendar year is accepted automatically.  Everything else remains in the
review queue.  Responses are cached so an interrupted run can be resumed.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sqlite3
import ssl
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "outputs" / "tang300-citation-library"
DB_PATH = LIB / "tang300_citation_library.sqlite"
OUT_PATH = LIB / "data" / "cnkgraph_work_dates.csv"
QUEUE_PATH = LIB / "connected_work_date_review.csv"
CACHE_PATH = ROOT / "work" / "cnkgraph_date_cache.jsonl"
API_URL = "https://cnkgraph.com/api/Writing/Find"
SSL_CONTEXT = ssl._create_unverified_context()
PRINT_LOCK = threading.Lock()


class RateLimitError(RuntimeError):
    """The public service asked the batch client to pause."""

FIELDNAMES = [
    "work_id", "title", "author", "year_start", "year_end", "date_label",
    "precision", "certainty", "dating_method", "source_id", "source_title",
    "source_project", "source_url", "accessed_on", "source_locator",
    "evidence_note", "reviewer", "reviewed_on",
]


def clean(value: str | None) -> str:
    return re.sub(r"[\s·•・．。！？!?，,、；;：:（）()《》〈〉\[\]【】‘’“”\"']+", "", value or "")


def extract_years(label: str | None) -> list[int]:
    if not label:
        return []
    years: list[int] = []
    for before, number in re.findall(r"(公元前|前)?\s*(\d{1,4})(?!\d)", label):
        value = int(number)
        if value == 0:
            continue
        years.append(-value if before else value)
    # Regnal labels can contain small Arabic numbers as part of a reign year.
    # Prefer plausible absolute years when at least one is present.
    absolute = [year for year in years if abs(year) >= 100]
    return absolute or years


def load_cache() -> dict[str, dict]:
    cache: dict[str, dict] = {}
    if not CACHE_PATH.exists():
        return cache
    with CACHE_PATH.open(encoding="utf-8") as handle:
        for line in handle:
            try:
                row = json.loads(line)
                key = row.get("cache_key") or row["title"]
                cache[key] = row
                # Older cache rows were title-only searches.  Reuse them for
                # every author actually returned by that response.
                if "cache_key" not in row:
                    for item in row.get("items", []):
                        if item.get("author"):
                            cache[f"{row['title']}\t{item['author']}"] = row
            except (json.JSONDecodeError, KeyError):
                continue
    return cache


def request_page(title: str, author: str, dynasty: str, page_no: int) -> dict:
    body = json.dumps({
        "key": title,
        "exactlyMatch": True,
        "clauseIndex": "title",
        "author": author,
        "pageNo": page_no,
    }, ensure_ascii=False).encode("utf-8")
    dynasty_map = {
        "先秦": "先秦", "周": "先秦", "春秋": "先秦", "战国": "先秦",
        "秦": "秦朝", "汉": "汉朝", "西汉": "汉朝", "东汉": "汉朝",
        "三国": "魏晋", "魏晋": "魏晋", "晋": "魏晋", "南北朝": "南北朝",
        "隋": "隋朝", "唐": "唐朝", "宋": "宋朝", "元": "元朝",
        "明": "明朝", "清": "清朝",
    }
    payload = json.loads(body.decode("utf-8"))
    if dynasty in dynasty_map:
        payload["dynasty"] = dynasty_map[dynasty]
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        API_URL,
        data=body,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Accept-Language": "zh-hans",
            "User-Agent": "Chinese-Poetry-Citation-Ring/1.0 (non-commercial research)",
        },
        method="POST",
    )
    last_error: Exception | None = None
    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, context=SSL_CONTEXT, timeout=45) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                raise RateLimitError("CNKGraph returned HTTP 429; batch paused") from exc
            last_error = exc
            time.sleep(min(12, 1.5 * (2 ** attempt)))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = exc
            time.sleep(min(12, 1.5 * (2 ** attempt)))
    raise RuntimeError(f"CNKGraph request failed for {title!r}: {last_error}")


def fetch_title(title: str, author: str, dynasty: str) -> dict:
    first = request_page(title, author, dynasty, 0)
    items = list(first.get("Writings") or [])
    total = int(first.get("WritingCount") or len(items))
    page_size = max(1, int(first.get("PageSize") or 20))
    # Exact-title searches are normally one page.  Fetch remaining pages for
    # common titles so the requested author is not silently missed.
    for page_no in range(1, min(50, (total + page_size - 1) // page_size)):
        page = request_page(title, author, dynasty, page_no)
        items.extend(page.get("Writings") or [])
    compact = []
    for item in items:
        title_obj = item.get("Title") or {}
        compact.append({
            "id": item.get("Id"),
            "title": title_obj.get("Content") if isinstance(title_obj, dict) else title_obj,
            "author": item.get("Author"),
            "dynasty": item.get("Dynasty"),
            "date": item.get("AuthorDate"),
        })
    return {
        "cache_key": f"{title}\t{author}", "title": title, "author_query": author,
        "dynasty_query": dynasty, "writing_count": total, "items": compact,
    }


def connected_works(db: sqlite3.Connection) -> list[sqlite3.Row]:
    db.row_factory = sqlite3.Row
    return db.execute("""
        WITH endpoints AS (
            SELECT citing_work_id work_id FROM intertext_edge WHERE confidence > 0.9
            UNION
            SELECT cited_work_id FROM intertext_edge WHERE confidence > 0.9
        ), degrees AS (
            SELECT work_id,
                   SUM(outgoing) outgoing_edges,
                   SUM(incoming) incoming_edges
            FROM (
                SELECT citing_work_id work_id,COUNT(*) outgoing,0 incoming
                FROM intertext_edge WHERE confidence > 0.9 GROUP BY citing_work_id
                UNION ALL
                SELECT cited_work_id,0,COUNT(*)
                FROM intertext_edge WHERE confidence > 0.9 GROUP BY cited_work_id
            ) GROUP BY work_id
        )
        SELECT w.work_id,w.work_type,w.title,COALESCE(p.canonical_name,'') author,
               COALESCE(w.dynasty,'') dynasty,d.outgoing_edges,d.incoming_edges
        FROM work w JOIN endpoints e ON e.work_id=w.work_id
        JOIN degrees d ON d.work_id=w.work_id
        LEFT JOIN person p ON p.person_id=w.author_person_id
        ORDER BY (d.outgoing_edges+d.incoming_edges) DESC,w.title,w.work_id
    """).fetchall()


def current_assertions(db: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    db.row_factory = sqlite3.Row
    rows = db.execute("""
        SELECT d.*,CASE
          WHEN d.dating_method IN ('作品年谱与百科资料系年','CNKGraph诗文库题名作者精确匹配') THEN 0
          WHEN d.dating_method IN ('朝代范围代理','作者生卒年代理') THEN 2
          ELSE 1 END rank
        FROM date_assertion d
        WHERE d.year_start IS NOT NULL AND d.year_end IS NOT NULL
        ORDER BY rank,(d.year_end-d.year_start),d.rowid DESC
    """).fetchall()
    result: dict[str, sqlite3.Row] = {}
    for row in rows:
        result.setdefault(row["work_id"], row)
    return result


def accepted_row(work: sqlite3.Row, item: dict, today: str) -> dict[str, str] | None:
    if clean(item.get("title")) != clean(work["title"]):
        return None
    if clean(item.get("author")) != clean(work["author"]):
        return None
    years = extract_years(item.get("date"))
    if not years:
        return None
    year_start, year_end = min(years), max(years)
    # A long span is not a useful individual-work date and may represent
    # biographical rather than composition information.
    if year_end - year_start > 50:
        return None
    writing_id = item.get("id")
    label = str(item.get("date") or f"约{year_start}年")
    precision = "year" if year_start == year_end else "range"
    certainty = "probable" if year_start == year_end else "possible"
    return {
        "work_id": work["work_id"], "title": work["title"], "author": work["author"],
        "year_start": str(year_start), "year_end": str(year_end), "date_label": label,
        "precision": precision, "certainty": certainty,
        "dating_method": "CNKGraph诗文库题名作者精确匹配",
        "source_id": f"src:cnkgraph-writing:{writing_id}",
        "source_title": f"CNKGraph诗文库：{work['title']}", "source_project": "知识图谱网（CNKGraph）",
        "source_url": f"https://cnkgraph.com/Writing/{writing_id}",
        "accessed_on": today, "source_locator": "作品记录中的创作日期（AuthorDate）",
        "evidence_note": f"CNKGraph诗文库标注为“{label}”；题名与作者均与本库精确匹配。",
        "reviewer": "CNKGraph API精确匹配", "reviewed_on": today,
    }


def write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--limit", type=int, default=0, help="research only N uncached titles (testing)")
    parser.add_argument("--offline", action="store_true", help="only rebuild outputs from the existing cache")
    parser.add_argument("--retry-errors", action="store_true", help="retry cached network failures")
    parser.add_argument("--accessed-on", default=time.strftime("%Y-%m-%d"))
    args = parser.parse_args()

    db = sqlite3.connect(DB_PATH)
    works = connected_works(db)
    assertions = current_assertions(db)
    poem_works = [work for work in works if work["work_type"] == "poem" and work["author"]]
    by_title: dict[str, list[sqlite3.Row]] = {}
    for work in poem_works:
        by_title.setdefault(work["title"], []).append(work)

    cache = load_cache()
    queries = [(title, work["author"], work["dynasty"]) for title, title_works in by_title.items() for work in title_works]
    # Multiple database records can share the same title and author.
    queries = list(dict.fromkeys(queries))
    missing = []
    for query in queries:
        cached = cache.get(f"{query[0]}\t{query[1]}")
        if cached is None or (args.retry_errors and cached.get("error")):
            missing.append(query)
    if args.limit:
        missing = missing[:args.limit]
    if args.offline:
        missing = []
    print(f"scope={len(works)} endpoints; poems={len(poem_works)}; unique_queries={len(queries)}; cached={len(cache)}; fetch={len(missing)}", flush=True)

    rate_limited = False
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {pool.submit(fetch_title, *query): query for query in missing}
        completed = 0
        for future in as_completed(futures):
            title, author, dynasty = futures[future]
            try:
                result = future.result()
            except RateLimitError:
                rate_limited = True
                print("CNKGraph rate limit reached; pausing without marking remaining titles as checked", flush=True)
                for pending in futures:
                    pending.cancel()
                break
            except Exception as exc:
                result = {"cache_key": f"{title}\t{author}", "title": title, "author_query": author, "dynasty_query": dynasty, "error": str(exc), "items": []}
            cache[result["cache_key"]] = result
            with PRINT_LOCK:
                with CACHE_PATH.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n")
                completed += 1
                if completed % 100 == 0 or completed == len(missing):
                    print(f"fetched {completed}/{len(missing)} titles", flush=True)

    accepted: dict[str, dict[str, str]] = {}
    ambiguous: set[str] = set()
    for title, title_works in by_title.items():
        for work in title_works:
            cache_key = f"{title}\t{work['author']}"
            items = cache.get(cache_key, cache.get(title, {})).get("items", [])
            candidates = [row for item in items if (row := accepted_row(work, item, args.accessed_on))]
            unique = {(row["year_start"], row["year_end"], row["source_url"]): row for row in candidates}
            if len(unique) == 1:
                accepted[work["work_id"]] = next(iter(unique.values()))
            elif len(unique) > 1:
                ambiguous.add(work["work_id"])

    write_csv(OUT_PATH, FIELDNAMES, list(accepted.values()))

    queue_fields = [
        "work_id", "作品类型", "作品名", "作者", "朝代", "出线数", "入线数", "连线总数",
        "当前起年", "当前止年", "当前年代标签", "当前系年方法", "查阅状态",
        "候选起年", "候选止年", "候选年代标签", "候选来源",
    ]
    queue_rows = []
    for work in works:
        current = assertions.get(work["work_id"])
        candidate = accepted.get(work["work_id"])
        if candidate:
            status = "CNKGraph题名作者精确匹配，已采纳"
        elif work["work_id"] in ambiguous:
            status = "同名同作者多条年代冲突，待人工复核"
        elif work["work_type"] != "poem":
            status = "典籍/文章，待查成书或写作年代"
        elif cache.get(f"{work['title']}\t{work['author']}", {}).get("error"):
            status = "API请求失败，待重试"
        elif f"{work['title']}\t{work['author']}" not in cache:
            status = "尚未请求，待续查"
        else:
            status = "诗文库无可采明确年份，待查年谱/校注/百科"
        queue_rows.append({
            "work_id": work["work_id"], "作品类型": work["work_type"], "作品名": work["title"],
            "作者": work["author"], "朝代": work["dynasty"], "出线数": work["outgoing_edges"],
            "入线数": work["incoming_edges"], "连线总数": work["outgoing_edges"] + work["incoming_edges"],
            "当前起年": current["year_start"] if current else "", "当前止年": current["year_end"] if current else "",
            "当前年代标签": current["date_label"] if current else "", "当前系年方法": current["dating_method"] if current else "",
            "查阅状态": status, "候选起年": candidate["year_start"] if candidate else "",
            "候选止年": candidate["year_end"] if candidate else "", "候选年代标签": candidate["date_label"] if candidate else "",
            "候选来源": candidate["source_url"] if candidate else "",
        })
    write_csv(QUEUE_PATH, queue_fields, queue_rows)
    db.close()
    query_cache_rows = [cache.get(f"{query[0]}\t{query[1]}") for query in queries]
    successful_cache = sum(1 for row in query_cache_rows if row and not row.get("error"))
    failed_cache = sum(1 for row in query_cache_rows if row and row.get("error"))
    print(json.dumps({
        "scope": len(works), "poems_queried": len(poem_works), "accepted": len(accepted),
        "ambiguous": len(ambiguous), "cached_success": successful_cache,
        "cached_failures": failed_cache, "rate_limited": rate_limited,
        "queue": str(QUEUE_PATH), "dates": str(OUT_PATH),
    }, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
