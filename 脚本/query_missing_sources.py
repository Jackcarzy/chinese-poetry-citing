import json
import sqlite3
from pathlib import Path

db = sqlite3.connect(Path(__file__).parents[1] / "outputs" / "tang300-citation-library" / "tang300_citation_library.sqlite")
db.row_factory = sqlite3.Row
rows = db.execute("""
SELECT w.work_id,w.title,group_concat(DISTINCT a.source_location) locations,
       substr(group_concat(DISTINCT a.source_content),1,500) samples
FROM work w
JOIN intertext_edge e ON e.cited_work_id=w.work_id AND e.confidence>0.9
LEFT JOIN allusion a ON a.allusion_id=e.allusion_id
LEFT JOIN date_assertion d ON d.work_id=w.work_id
WHERE d.work_id IS NULL
GROUP BY w.work_id,w.title ORDER BY w.title
""").fetchall()
fallback = db.execute("""
SELECT w.title FROM date_assertion d JOIN work w ON w.work_id=d.work_id
WHERE d.source_id='src:expanded-source-date-proxy' AND d.dating_method='唐代宽区间保守代理'
""").fetchall()
print(json.dumps([
    {"work_id": row["work_id"], "title": row["title"], "sample": (row["samples"] or "")[:28]}
    for row in rows
], ensure_ascii=True))
print(json.dumps({"fallback_titles": [row[0] for row in fallback]}, ensure_ascii=True))
