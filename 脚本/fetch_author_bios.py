from __future__ import annotations

import base64
import gzip
import json
import re
import time
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path


ROOT = Path(r"C:\Users\zjuja\Documents\Codex\2026-08-15\new-chat")
VISUAL = Path(
    r"C:\Users\zjuja\.codex\visualizations\2026\08\15\01a007c8-9e3d-7190-b948-06ee442af4d7\tang-citation-rings.html"
)
OUT = ROOT / "work" / "author_bios_wikipedia.json"
API = "https://zh.wikipedia.org/w/api.php"
GENERIC = {"", "佚名", "无名氏", "作者待考", "不详", "失名", "旧题佚名"}


def load_authors() -> list[str]:
    text = VISUAL.read_text(encoding="utf-8")
    encoded = re.search(r"atob\('([^']+)'\)", text).group(1)
    payload = json.loads(gzip.decompress(base64.b64decode(encoded)))
    strings = payload["s"]
    counts = Counter(strings[row[3]].strip() for row in payload["n"])
    return sorted(name for name in counts if name not in GENERIC and not name.endswith("待考"))


def batches(items: list[str], size: int = 40):
    for index in range(0, len(items), size):
        yield items[index : index + size]


def first_sentence(text: str) -> str:
    text = re.sub(r"\s+", "", text or "").strip()
    text = re.sub(r"^《?[^》]{1,18}》?（[^）]{0,40}）是", lambda m: m.group(0), text)
    if not text:
        return ""
    match = re.search(r"[。！？]", text)
    if match:
        text = text[: match.end()]
    return text[:150].rstrip("，；：") + ("。" if text and text[-1] not in "。！？" else "")


def fetch_batch(names: list[str]) -> dict:
    params = {
        "action": "query",
        "format": "json",
        "formatversion": "2",
        "prop": "extracts|info|pageprops",
        "inprop": "url",
        "exintro": "1",
        "explaintext": "1",
        "redirects": "1",
        "titles": "|".join(names),
    }
    request = urllib.request.Request(
        API + "?" + urllib.parse.urlencode(params),
        headers={"User-Agent": "ChinesePoetryCitationRing/1.0 (research visualization)"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def main() -> None:
    names = load_authors()
    existing = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    missing = [name for name in names if name not in existing]
    for group in batches(missing):
        result = fetch_batch(group)
        normalized = {item["from"]: item["to"] for item in result.get("query", {}).get("normalized", [])}
        redirects = {item["from"]: item["to"] for item in result.get("query", {}).get("redirects", [])}
        pages = {page.get("title"): page for page in result.get("query", {}).get("pages", [])}
        for name in group:
            title = redirects.get(normalized.get(name, name), normalized.get(name, name))
            page = pages.get(title, {})
            is_disambiguation = "disambiguation" in (page.get("pageprops") or {})
            intro = "" if is_disambiguation or page.get("missing") else first_sentence(page.get("extract", ""))
            existing[name] = {
                "intro": intro,
                "source": "维基百科" if intro else "",
                "url": page.get("fullurl", "") if intro else "",
                "pageTitle": page.get("title", "") if intro else "",
            }
        OUT.write_text(json.dumps(existing, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        time.sleep(0.15)
    matched = sum(bool(item.get("intro")) for item in existing.values())
    print(json.dumps({"authors": len(names), "matched": matched, "missing": len(names) - matched}, ensure_ascii=False))


if __name__ == "__main__":
    main()
