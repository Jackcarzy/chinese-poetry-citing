import json
import pathlib
import re
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
DB = ROOT / "outputs" / "tang300-citation-library" / "tang300_citation_library.sqlite"
sys.path.insert(0, str(ROOT / "work" / "vendor"))
from opencc import OpenCC

converter = OpenCC("t2s")


def years(text: str):
    if not text:
        return None
    text = text.replace("－", "—").replace("–", "—").replace("至", "—")
    match = re.search(r"（\s*(前)?(\d{2,4})年[^—）]{0,12}—\s*(?:约)?(前)?(\d{2,4})年", text)
    if not match:
        return None
    start = -int(match.group(2)) if match.group(1) else int(match.group(2))
    end = -int(match.group(4)) if match.group(3) else int(match.group(4))
    return start, end


bios = json.loads((ROOT / "work" / "author_bios_wikipedia.json").read_text(encoding="utf-8"))
bio_years = {name: years(item.get("intro", "")) for name, item in bios.items()}

db = sqlite3.connect(DB)
db.row_factory = sqlite3.Row
rows = db.execute("""
SELECT p.canonical_name author, w.title, w.dynasty, d.year_start, d.year_end,
       d.dating_method, COUNT(DISTINCT e.edge_id) edge_count
FROM work w
JOIN intertext_edge e ON e.citing_work_id = w.work_id AND e.confidence > 0.9
LEFT JOIN person p ON p.person_id = w.author_person_id
LEFT JOIN date_assertion d ON d.work_id = w.work_id
GROUP BY w.work_id
ORDER BY (d.year_end - d.year_start) DESC, p.canonical_name, w.title
""").fetchall()

print(f"visible citing works: {len(rows)}")
print("author\tworks>100y\tlifespan\texample range\texample")
grouped = {}
for row in rows:
    span = (row["year_end"] or 0) - (row["year_start"] or 0)
    if span <= 100:
        continue
    grouped.setdefault(row["author"] or "", []).append(row)
for author, items in sorted(grouped.items(), key=lambda item: (-len(item[1]), item[0])):
    sample = items[0]
    simple_author = converter.convert(author)
    print(
        f"{author}\t{len(items)}\t{bio_years.get(simple_author)}\t"
        f"{sample['year_start']}..{sample['year_end']} {sample['dating_method']}\t{sample['title']}"
    )
