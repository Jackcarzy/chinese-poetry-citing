from __future__ import annotations

import base64
import gzip
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


ROOT = Path(r"C:\Users\zjuja\Documents\Codex\2026-08-15\new-chat")
FRAGMENT = Path(
    r"C:\Users\zjuja\.codex\visualizations\2026\08\15\01a007c8-9e3d-7190-b948-06ee442af4d7\tang-citation-rings.html"
)
OUT = ROOT / "work" / "baidu_source_intros.json"
REPORT = ROOT / "outputs" / "百度百科典籍核验.csv"
API = "https://baike.baidu.com/api/openapi/BaikeLemmaCardApi"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; CodexCitationRing/1.0)"}
BAD_MATCH_MARKERS = ("汉语词语", "汉语词汇", "网络小说", "日本地方志", "日本元明天皇")
ALIASES = {
    "诗": "诗经",
    "易": "周易",
    "书": "尚书",
    "礼": "礼记",
    "庄": "庄子",
    "楚词": "楚辞",
    "东观汉记（含“纪”异名）": "东观汉记",
    "逍遥堂会宿": "逍遥堂会宿二首",
    "传奇": "裴铏传奇",
    "太真外传": "杨太真外传",
    "吊屈原文": "吊屈原赋",
}
FORCE_REFRESH = {"传奇", "太真外传", "吊屈原文"}


def fragment_sources() -> list[dict[str, str]]:
    page = FRAGMENT.read_text(encoding="utf-8")
    match = re.search(r"atob\('([^']+)'\)", page)
    if not match:
        raise RuntimeError("未找到可视化数据载荷")
    payload = json.loads(gzip.decompress(base64.b64decode(match.group(1))).decode("utf-8"))
    strings = payload["s"]
    rows = []
    for row in payload["n"]:
        kind = strings[row[1]]
        if kind not in {"book", "article"}:
            continue
        rows.append({"kind": kind, "title": strings[row[2]]})
    return sorted(rows, key=lambda item: (item["kind"], item["title"]))


def normalize_title(value: str) -> str:
    value = re.sub(r"[《》〈〉·\s（）()“”\"'：:，,。]", "", value or "")
    return value.replace("含纪异名", "")


def clean_text(value: str) -> str:
    value = re.sub(r"<(?:sup|a)\b[^>]*>.*?</(?:sup|a)>", "", value or "", flags=re.I | re.S)
    value = html.unescape(re.sub(r"<[^>]+>", "", value or ""))
    value = re.sub(r"\[[0-9—\-]+\]", "", value)
    value = re.sub(r"\s+", "", value)
    return value.strip()


def concise_intro(abstract: str, cards: list[dict]) -> str:
    abstract = clean_text(abstract)
    sentences = [part for part in re.split(r"(?<=[。！？])", abstract) if part]
    kept = ""
    for sentence in sentences[:2]:
        if kept and len(kept) + len(sentence) > 180:
            break
        kept += sentence
        if len(kept) >= 80:
            break
    if not kept:
        kept = abstract[:180]
    return kept[:180].rstrip("，；：") + ("……" if len(kept) > 180 else "")


def fetch(title: str) -> dict | None:
    query = ALIASES.get(title, title)
    url = API + "?" + urllib.parse.urlencode(
        {"scope": "103", "format": "json", "appid": "379020", "bk_key": query, "bk_length": "900"}
    )
    request = urllib.request.Request(url, headers=HEADERS)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=25) as response:
                data = json.load(response)
            break
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            if attempt == 2:
                return None
            time.sleep(1.5 * (attempt + 1))
    result_title = clean_text(str(data.get("title", "")))
    abstract = clean_text(str(data.get("abstract", "")))
    description = clean_text(str(data.get("desc", "")))
    if not result_title or not abstract:
        return None
    wanted = normalize_title(query)
    found = normalize_title(result_title)
    if wanted not in found and found not in wanted:
        return None
    if any(marker in description + abstract[:120] for marker in BAD_MATCH_MARKERS):
        return None
    lemma_id = data.get("newLemmaId") or data.get("id")
    source_url = f"https://baike.baidu.com/item/{urllib.parse.quote(result_title)}/{lemma_id}" if lemma_id else str(data.get("wapUrl") or data.get("url") or "")
    return {
        "intro": concise_intro(abstract, data.get("card") or []),
        "source": "百度百科",
        "source_title": result_title,
        "source_url": source_url,
        "baidu_description": description,
    }


def main() -> None:
    sources = fragment_sources()
    wanted_titles = {item["title"] for item in sources}
    existing = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    results: dict[str, dict] = {
        title: value for title, value in existing.items()
        if title in wanted_titles and title not in FORCE_REFRESH
        and not any(marker in (value.get("baidu_description", "") + value.get("intro", "")) for marker in BAD_MATCH_MARKERS)
    }
    report_rows = ["类型,图中题名,查询题名,核验结果,百科词条,链接"]
    for index, item in enumerate(sources, 1):
        title = item["title"]
        metadata = results.get(title) or fetch(title)
        if metadata:
            results[title] = metadata
            status = "已匹配"
            source_title = metadata["source_title"]
            source_url = metadata["source_url"]
        else:
            status = "未找到可靠同名词条"
            source_title = ""
            source_url = ""
        cells = [item["kind"], title, ALIASES.get(title, title), status, source_title, source_url]
        report_rows.append(",".join('"' + str(cell).replace('"', '""') + '"' for cell in cells))
        if index % 25 == 0:
            print(json.dumps({"processed": index, "matched": len(results)}, ensure_ascii=True))
        time.sleep(0.05)

    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    REPORT.write_text("\ufeff" + "\n".join(report_rows), encoding="utf-8")
    print(json.dumps({"sources": len(sources), "matched": len(results), "missing": len(sources) - len(results)}, ensure_ascii=True))


if __name__ == "__main__":
    main()
