import json
import sqlite3
import csv
import base64
import gzip
import re
from pathlib import Path


root = Path(r"C:\Users\zjuja\Documents\Codex\2026-08-15\new-chat")
lib = root / "outputs" / "tang300-citation-library"
db = sqlite3.connect(lib / "tang300_citation_library.sqlite")

checks = {
    "high_confidence_edges": db.execute("SELECT COUNT(*) FROM intertext_edge WHERE confidence > 0.9").fetchone()[0],
    "excluded_edges": db.execute("SELECT COUNT(*) FROM intertext_edge WHERE confidence <= 0.9").fetchone()[0],
    "tang_other": db.execute("SELECT COUNT(*) FROM work WHERE anthology_section='唐三百诗人其他作品'").fetchone()[0],
    "songci300": db.execute("SELECT COUNT(*) FROM work WHERE anthology_section='宋词三百首'").fetchone()[0],
    "context_edges": db.execute("""
        SELECT COUNT(*) FROM intertext_edge e
        JOIN work w ON w.work_id=e.citing_work_id
        WHERE w.record_status='context_import'
    """).fetchone()[0],
    "context_dates": db.execute("""
        SELECT COUNT(*) FROM date_assertion d
        JOIN work w ON w.work_id=d.work_id
        WHERE w.record_status='context_import'
    """).fetchone()[0],
    "foreign_key_errors": len(db.execute("PRAGMA foreign_key_check").fetchall()),
    "integrity": db.execute("PRAGMA integrity_check").fetchone()[0],
    "source_proxy_dates": db.execute("SELECT COUNT(*) FROM date_assertion WHERE source_id='src:context-source-date-proxy'").fetchone()[0],
    "expanded_works": db.execute("SELECT COUNT(*) FROM work WHERE record_status='context_import_expanded'").fetchone()[0],
    "expanded_edges": db.execute("""
        SELECT COUNT(*) FROM intertext_edge e JOIN work w ON w.work_id=e.citing_work_id
        WHERE w.record_status='context_import_expanded' AND e.confidence>0.9
    """).fetchone()[0],
    "expanded_dates": db.execute("""
        SELECT COUNT(*) FROM date_assertion d JOIN work w ON w.work_id=d.work_id
        WHERE w.record_status='context_import_expanded'
    """).fetchone()[0],
    "expanded_source_dates": db.execute("SELECT COUNT(*) FROM date_assertion WHERE source_id='src:expanded-source-date-proxy'").fetchone()[0],
    "works_total": db.execute("SELECT COUNT(*) FROM work").fetchone()[0],
    "undated_cited_works": db.execute("""
        SELECT COUNT(DISTINCT e.cited_work_id) FROM intertext_edge e
        LEFT JOIN date_assertion d ON d.work_id=e.cited_work_id
        WHERE e.confidence>0.9 AND e.cited_work_id IS NOT NULL AND d.work_id IS NULL
    """).fetchone()[0],
    "five_dynasties_works": db.execute("SELECT COUNT(*) FROM work WHERE record_status='context_import_five_dynasties'").fetchone()[0],
    "five_dynasties_edges": db.execute("""
        SELECT COUNT(*) FROM intertext_edge e JOIN work w ON w.work_id=e.citing_work_id
        WHERE w.record_status='context_import_five_dynasties' AND e.confidence>0.9
    """).fetchone()[0],
    "five_dynasties_dates": db.execute("""
        SELECT COUNT(*) FROM date_assertion d JOIN work w ON w.work_id=d.work_id
        WHERE w.record_status='context_import_five_dynasties'
    """).fetchone()[0],
}

expected_checks = {
    "high_confidence_edges": 5431,
    "excluded_edges": 0,
    "tang_other": 22716,
    "songci300": 309,
    "context_edges": 2538,
    "context_dates": 23025,
    "foreign_key_errors": 0,
    "integrity": "ok",
    "source_proxy_dates": 122,
    "expanded_works": 236804,
    "expanded_edges": 2624,
    "expanded_dates": 236804,
    "expanded_source_dates": 80,
    "works_total": 260628,
    "undated_cited_works": 0,
    "five_dynasties_works": 191,
    "five_dynasties_edges": 209,
}
assert checks["five_dynasties_dates"] >= 191
assert {key: value for key, value in checks.items() if key != "five_dynasties_dates"} == expected_checks

for filename, expected in [
    ("tang300_authors_other_works.jsonl", 22716),
    ("songci300.jsonl", 309),
]:
    path = lib / "data" / filename
    rows = 0
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            json.loads(line)
            rows += 1
    assert rows == expected, (filename, rows)

visual = Path(r"C:\Users\zjuja\.codex\visualizations\2026\08\15\01a007c8-9e3d-7190-b948-06ee442af4d7\tang-citation-rings.html")
assert visual.stat().st_size < 1_000_000
text = visual.read_text(encoding="utf-8")
for marker in ["中国古诗词·引用环", "公元前500年", "公元元年", "公元500年", "公元1000年", "周朝：公元前1046年—公元前256年", "魏晋南北朝：公元220年—公元589年", "元朝：公元1271年—公元1368年", "Math.min(1500,year)", "ringEnd=angleFor(1368)", "引${index+1}", "被引${index+1}", "data-dynasty", "搜索典籍、诗词或作者", "source_poem", "DecompressionStream('gzip')", "data-direction':'history'", "资料参考：", "chronologicalEdges", "dynastyColorTable", "outerTimeWindows", "function nodeSegment(node)", "function renderGraph()", "function showAuthor(name,push=true)", "function goBack()", "function goForward()", "data-detail-back", "data-detail-forward", "前进 →", "<h3>${esc(name)} · ${esc(dynasty)}</h3>", "被引次数：", "引用他人作品次数：", "被引用的作品", "引用他人的作品", "const citedTargets=new Map()", "byId.get(edge.target)?.author!==name", "引用次数：${incoming.length}", "参考文献与数据来源", "古汉语典故资源库的构建及应用研究", "chinese-poetry/chinese-poetry", "rime-aca/corpus：《宋词三百首》", "snowtraces/poetry-source", "中华诗词网", "数据快照访问日期：2026年8月15日", "author-work", "data-search-author", "colorMode=isInner(selectedNode)?'citing':'cited'", "data-color-basis", "i+=240", ".edge-line{fill:none;stroke:var(--border)", ".node-batch{stroke:none", "#tang-citation-rings .node-batch.inner{fill:var(--viz-series-1)"]:
    assert marker in text, marker
for excluded in ["公元1500年", "明朝：公元1368年—公元1644年", "清朝：公元1644年—公元1912年", "12点", "3点", "6点", "9点", "唐三百", "中国古代诗词典籍 时间环", "作品：《", "作者：", "edge-line anomaly", "edge-hit", "selectEdge", "时间顺时针推进", "仅显示已有引用连线的作品", "内圈 · 典籍", "外圈 · 诗词", "el.textContent='年代圈'", "中华民国：", "中华人民共和国：", "{name:'三国'", "{name:'晋'", "{name:'南北朝'", "{name:'明'", "{name:'清'", "只显示 confidence &gt; 0.9 的关系", "约成书或编定于", "现有百科资料未能提供足够可靠", "作者或编者", "其具体撰写、整理角色", "点击后按年代着色"]:
    assert excluded not in text, excluded
assert "典籍/文章</button>" in text
assert "引用线</button>" in text
assert "function showTooltip(event,node){tooltip.innerHTML=`<strong>${nodeTitle(node)}</strong>`" in text
assert "dynastyCounts" not in text

payload_match = re.search(r"atob\('([^']+)'\)", text)
assert payload_match
payload = json.loads(gzip.decompress(base64.b64decode(payload_match.group(1))).decode("utf-8"))
strings = payload["s"]
node_years = {strings[row[0]]: row[6] for row in payload["n"]}
assert all(node_years[strings[row[2]]] < node_years[strings[row[1]]] for row in payload["e"])
assert len(payload.get("a", [])) >= 590
assert sum(bool(strings[row[1]]) for row in payload["a"]) >= 500
assert any(strings[row[3]] == "杜牧" and "七言律诗" in strings[row[9]] for row in payload["n"])
payload_authors = {strings[row[3]] for row in payload["n"]}
taodejing = [row for row in payload["n"] if strings[row[2]] == "道德经"]
assert len(taodejing) == 1
assert strings[taodejing[0][3]] == "老子"
assert strings[taodejing[0][8]] == "春秋战国"
assert taodejing[0][4:7] == [-509, -502, -505]
assert "又名《老子》" in strings[taodejing[0][9]]
assert sum(strings[row[2]] == strings[taodejing[0][0]] for row in payload["e"]) >= 6
taixuan = [row for row in payload["n"] if strings[row[2]] == "太玄"]
assert len(taixuan) == 1
assert strings[taixuan[0][3]] == "扬雄"
assert strings[taixuan[0][8]] == "汉"
assert taixuan[0][4:7] == [-9, 9, 0]
assert "太玄经" in strings[taixuan[0][12]]
taixuan_edges = [row for row in payload["e"] if strings[row[2]] == strings[taixuan[0][0]]]
assert any("白首太玄经" in strings[row[5]] for row in taixuan_edges)
assert not any(strings[row[2]] == "汉书" and "白首太玄经" in strings[row[5]] for row in payload["e"])
assert all(row[6] <= 1368 for row in payload["n"] if strings[row[1]] in {"poem", "source_poem"})
assert not any(strings[row[8]] in {"明", "清"} for row in payload["n"] if strings[row[1]] in {"poem", "source_poem"})
assert "孔子" in payload_authors
assert "孔子弟子及再传弟子" not in payload_authors
answer_hou = [row for row in payload["n"] if strings[row[2]] == "答侯少府"]
assert len(answer_hou) == 1
assert strings[answer_hou[0][3]] == "高适"
assert answer_hou[0][4:6] == [751, 751]
assert strings[answer_hou[0][7]] == "天宝十载（751年）春"
assert "五言古诗" in strings[answer_hou[0][9]]

anomaly_file = root / "outputs" / "时间异常引用线_待审核.csv"
if not anomaly_file.exists():
    anomaly_file = root / "outputs" / "时间异常引用线_待审核_更新.csv"
with anomaly_file.open(encoding="utf-8-sig", newline="") as handle:
    anomaly_rows = list(csv.DictReader(handle))
assert anomaly_rows
assert all(row["审核说明"] == "被引作品估计年份比引用作品晚25年或以上；暂不显示" for row in anomaly_rows)
assert all(int(row["被引作品估计年份"]) - int(row["引用作品估计年份"]) >= 25 for row in anomaly_rows)

print(json.dumps({**checks, "visual_bytes": visual.stat().st_size, "hidden_anomalies": len(anomaly_rows)}, ensure_ascii=False))
