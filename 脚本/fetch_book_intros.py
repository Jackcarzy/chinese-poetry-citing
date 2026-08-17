from __future__ import annotations

import base64
import gzip
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


ROOT = Path(r"C:\Users\zjuja\Documents\Codex\2026-08-15\new-chat")
FRAGMENT = Path(r"C:\Users\zjuja\.codex\visualizations\2026\08\15\01a007c8-9e3d-7190-b948-06ee442af4d7\tang-citation-rings.html")
OUT = ROOT / "work" / "encyclopedia_book_intros.json"
API = "https://zh.wikipedia.org/w/api.php"
HEADERS = {"User-Agent": "CodexAncientChineseCitationRing/1.0 (research visualization)"}


def fragment_books() -> list[str]:
    html = FRAGMENT.read_text(encoding="utf-8")
    match = re.search(r"atob\('([^']+)'\)", html)
    if not match:
        raise RuntimeError("未找到可视化数据载荷")
    data = json.loads(gzip.decompress(base64.b64decode(match.group(1))).decode("utf-8"))
    strings = data["s"]
    return sorted({strings[row[2]] for row in data["n"] if strings[row[1]] == "book"})


def clean_extract(text: str, limit: int = 240) -> str:
    text = re.sub(r"\s+", "", text or "")
    text = re.sub(r"\[[0-9]+\]", "", text)
    sentences = [part for part in re.split(r"(?<=[。！？])", text) if part]
    kept = ""
    for sentence in sentences:
        if kept and len(kept) + len(sentence) > limit:
            break
        kept += sentence
        if len(sentences) > 1 and len(kept) >= 90:
            break
    if not kept:
        kept = text[:limit]
    return kept[:limit].rstrip("，；：") + ("……" if len(kept) > limit else "")


def request_json(params: dict[str, str]) -> dict:
    url = API + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers=HEADERS)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code != 429 or attempt == 3:
                raise
            time.sleep(8 * (attempt + 1))
    raise RuntimeError("百科请求失败")


def fetch_batch(titles: list[str]) -> dict[str, dict]:
    query_by_title = {title: {"诗": "诗经", "易": "周易"}.get(title, title) for title in titles}
    params = {
        "action": "query", "format": "json", "formatversion": "2",
        "prop": "extracts|info", "inprop": "url", "exintro": "1",
        "explaintext": "1", "redirects": "1", "titles": "|".join(query_by_title.values()),
    }
    payload = request_json(params)
    query = payload.get("query", {})
    normalized = {row["from"]: row["to"] for row in query.get("normalized", [])}
    converted = {row["from"]: row["to"] for row in query.get("converted", [])}
    redirects = {row["from"]: row["to"] for row in query.get("redirects", [])}
    page_by_title = {page.get("title", ""): page for page in query.get("pages", [])}
    found: dict[str, dict] = {}
    for title, query_title in query_by_title.items():
        page_title = normalized.get(query_title, query_title)
        page_title = converted.get(page_title, page_title)
        page_title = redirects.get(page_title, page_title)
        page = page_by_title.get(page_title, {})
        extract = page.get("extract", "")
        if page.get("missing") is not True and extract and "可以指" not in extract[:80]:
            found[title] = {
                "intro": clean_extract(extract),
                "source": "维基百科",
                "source_title": page.get("title", query_title),
                "source_url": page.get("fullurl", ""),
            }
    return found


def main() -> None:
    titles = fragment_books()
    results: dict[str, dict] = {}
    for index in range(0, len(titles), 40):
        results.update(fetch_batch(titles[index:index + 40]))
        time.sleep(1)

    # 对《诗经》使用用户指定的简洁表述，并将“305篇正文＋6篇笙诗”说明清楚。
    shijing_intro = {
        "intro": "《诗经》是中国古代诗歌的开端，也是现存最早的诗歌总集，收录西周初年至春秋中叶（约前11世纪至前6世纪）的诗歌305篇，另有6篇有目无辞，合计311篇。作品作者多已无法考证；尹吉甫采集、孔子编订属于传统说法，现代研究对其编纂过程仍有讨论。",
        "source": "百度百科、维基百科",
        "source_title": "诗经",
        "source_url": "https://zh.wikipedia.org/wiki/%E8%AF%97%E7%BB%8F",
    }
    results["诗"] = shijing_intro
    results["诗经"] = shijing_intro
    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"books": len(titles), "matched": len(results), "missing": len(titles) - len(results)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
