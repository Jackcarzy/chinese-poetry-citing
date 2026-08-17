from __future__ import annotations

import html
import json
import re
import sqlite3
import time
import urllib.parse
import urllib.request
from pathlib import Path


ROOT = Path(r"C:\Users\zjuja\Documents\Codex\2026-08-15\new-chat")
DB_PATH = ROOT / "outputs" / "tang300-citation-library" / "tang300_citation_library.sqlite"
OUT_JSON = ROOT / "work" / "five_dynasties_author_lifespans.json"
OUT_CSV = ROOT / "outputs" / "五代十国作者生卒年核验.csv"
API = "https://baike.baidu.com/api/openapi/BaikeLemmaCardApi"
SOURCE_ID = "src:baidu-author-lifespans-five-dynasties"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; CodexCitationRing/1.0)"}
POLITY_RANGES = {
    "五代": (907, 960), "前蜀": (907, 925), "后蜀": (934, 965), "南唐": (937, 976),
    "闽": (909, 945), "吴越": (907, 978), "荆南": (924, 963), "南汉": (917, 971),
    "北汉": (951, 979), "后梁": (907, 923), "后唐": (923, 936), "后晋": (936, 947),
    "后汉": (947, 951), "后周": (951, 960),
}


def clean(value: str) -> str:
    value = re.sub(r"<(?:sup|a)\b[^>]*>.*?</(?:sup|a)>", "", value or "", flags=re.I | re.S)
    value = html.unescape(re.sub(r"<[^>]+>", "", value))
    return re.sub(r"\s+", "", value)


def first_year(value: str) -> int | None:
    match = re.search(r"(?<!\d)([78-9]\d{2}|10\d{2})(?!\d)", clean(value))
    return int(match.group(1)) if match else None


def fetch_lifespan(author: str) -> dict:
    url = API + "?" + urllib.parse.urlencode(
        {"scope": "103", "format": "json", "appid": "379020", "bk_key": author, "bk_length": "650"}
    )
    request = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            data = json.load(response)
    except Exception as error:
        return {"author": author, "matched": False, "reason": type(error).__name__}
    title = clean(str(data.get("title", "")))
    abstract = clean(str(data.get("abstract", "")))
    description = clean(str(data.get("desc", "")))
    if title != author or not abstract:
        return {"author": author, "matched": False, "reason": "词条题名不一致"}
    if not any(token in description + abstract[:180] for token in ("唐", "五代", "南唐", "前蜀", "后蜀", "诗", "词", "文人", "君主")):
        return {"author": author, "matched": False, "reason": "词条身份不符"}

    cards = {}
    for card in data.get("card") or []:
        name = clean(str(card.get("name", "")))
        values = card.get("value") or []
        if isinstance(values, str):
            values = [values]
        cards[name] = "、".join(clean(str(item)) for item in values)
    birth = first_year(cards.get("出生日期", "") or cards.get("出生时间", ""))
    death = first_year(cards.get("逝世日期", "") or cards.get("去世日期", "") or cards.get("逝世时间", ""))
    if birth is None or death is None:
        opening = abstract[:100]
        pair = re.search(r"(?:约)?([78-9]\d{2}|10\d{2})年?(?:[^\d]{0,5})[—－~～至-](?:约)?([78-9]\d{2}|10\d{2})年", opening)
        if pair and "生卒年不详" not in opening:
            birth = birth or int(pair.group(1))
            death = death or int(pair.group(2))
    if birth is not None and death is not None and (death < birth or death - birth > 120):
        birth = death = None
    lemma_id = data.get("newLemmaId") or data.get("id")
    source_url = f"https://baike.baidu.com/item/{urllib.parse.quote(title)}/{lemma_id}" if lemma_id else ""
    return {
        "author": author,
        "matched": birth is not None or death is not None,
        "birth": birth,
        "death": death,
        "description": description,
        "source_url": source_url,
        "source_title": title,
    }


def main() -> None:
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    authors = [
        row[0]
        for row in db.execute(
            """SELECT DISTINCT p.canonical_name FROM work w JOIN person p ON p.person_id=w.author_person_id
            WHERE w.record_status='context_import_five_dynasties' ORDER BY p.canonical_name"""
        )
    ]
    results = {}
    for author in authors:
        results[author] = fetch_lifespan(author)
        time.sleep(0.08)
    OUT_JSON.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    db.execute(
        """INSERT OR REPLACE INTO source_record
        (source_id,title,project,url,license,accessed_on,citation_text,notes)
        VALUES (?,?,?,?,?,?,?,?)""",
        (
            SOURCE_ID, "五代十国作者生卒年（百度百科逐人核验）", "百度百科",
            "https://baike.baidu.com/", "网页词条，仅记录摘要性年代", "2026-08-15",
            "各作者百度百科词条", "生卒年用于缩小作品布局区间，不视为逐首创作系年。",
        ),
    )
    updated = 0
    work_rows = db.execute(
        """SELECT w.work_id,w.notes,p.canonical_name,d.date_assertion_id,d.year_start,d.year_end
        FROM work w JOIN person p ON p.person_id=w.author_person_id
        JOIN date_assertion d ON d.work_id=w.work_id
        WHERE w.record_status='context_import_five_dynasties'"""
    ).fetchall()
    for row in work_rows:
        polity_match = re.search(r"原例句朝代标注：([^；]+)", row["notes"] or "")
        polity = polity_match.group(1) if polity_match else "五代"
        polity_start, polity_end = POLITY_RANGES.get(polity, (907, 979))
        life = results.get(row["canonical_name"], {})
        birth, death = life.get("birth"), life.get("death")
        year_start = max(polity_start, birth) if birth else polity_start
        year_end = min(polity_end, death) if death else polity_end
        if year_start > year_end or (birth is None and death is None):
            continue
        label_parts = []
        if birth and death:
            label_parts.append(f"作者约{birth}—{death}年")
        elif birth:
            label_parts.append(f"作者约生于{birth}年")
        else:
            label_parts.append(f"作者约卒于{death}年")
        label = f"约{polity}；{label_parts[0]}，布局取{year_start}—{year_end}年"
        db.execute(
            """UPDATE date_assertion SET year_start=?,year_end=?,date_label=?,dating_method=?,source_id=?,
            source_locator=?,evidence_note=?,reviewer=?,reviewed_on=? WHERE date_assertion_id=?""",
            (
                year_start, year_end, label, "例句朝代区间与作者生卒年取交集", SOURCE_ID,
                life.get("source_url", ""), "作者生卒年只缩小布局范围，不代表作品创作于生年或卒年。",
                "Codex + 百度百科", "2026-08-15", row["date_assertion_id"],
            ),
        )
        updated += 1
    db.commit()

    report = ["作者,生年,卒年,核验结果,百度百科说明,链接"]
    for author in authors:
        item = results[author]
        cells = [author, item.get("birth", ""), item.get("death", ""), "已用于收窄" if item.get("matched") else item.get("reason", "未取得可靠生卒年"), item.get("description", ""), item.get("source_url", "")]
        report.append(",".join('"' + str(cell).replace('"', '""') + '"' for cell in cells))
    OUT_CSV.write_text("\ufeff" + "\n".join(report), encoding="utf-8")
    print(json.dumps({"authors": len(authors), "matched": sum(bool(v.get('matched')) for v in results.values()), "updated_works": updated}, ensure_ascii=True))
    db.close()


if __name__ == "__main__":
    main()
