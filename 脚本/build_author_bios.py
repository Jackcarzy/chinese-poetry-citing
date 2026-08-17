from __future__ import annotations

import json
import re
import sys
from pathlib import Path


ROOT = Path(r"C:\Users\zjuja\Documents\Codex\2026-08-15\new-chat")
CORPORA = ROOT / "work" / "corpora"
OUT = ROOT / "work" / "author_bios.json"

sys.path.insert(0, str(ROOT / "work" / "vendor"))
from opencc import OpenCC  # type: ignore  # noqa: E402


converter = OpenCC("t2s")


def sentence(value: str, name: str) -> str:
    value = converter.convert(value or "")
    value = re.sub(r"\s+", "", value).strip("-— ")
    value = re.sub(rf"^{re.escape(name)}[：:]", "", value)
    if not value:
        return ""
    stop = re.search(r"[。！？]", value)
    if stop:
        value = value[: stop.end()]
    if len(value) > 145:
        value = value[:145].rstrip("，；：") + "。"
    elif value[-1] not in "。！？":
        value += "。"
    return value


def load(path: Path) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    records: dict[str, dict] = {}
    sources = [
        (CORPORA / "snowtraces-poetry-source" / "作者.json", "百科资料"),
        (CORPORA / "chinese-poetry" / "宋词" / "author.song.json", "宋词作者资料"),
        (CORPORA / "chinese-poetry" / "全唐诗" / "authors.tang.json", "《全唐诗》作者小传"),
    ]
    for path, source in sources:
        for item in load(path):
            name = converter.convert((item.get("name") or "").strip())
            raw = item.get("desc") or item.get("short_description") or item.get("description") or ""
            intro = sentence(raw, name)
            if name and intro and name not in records:
                records[name] = {"intro": intro, "source": source, "url": ""}

    wiki_path = ROOT / "work" / "author_bios_wikipedia.json"
    if wiki_path.exists():
        for name, item in json.loads(wiki_path.read_text(encoding="utf-8")).items():
            if item.get("intro"):
                records[converter.convert(name)] = {
                    "intro": converter.convert(item["intro"]),
                    "source": item.get("source") or "维基百科",
                    "url": item.get("url") or "",
                }

    OUT.write_text(json.dumps(records, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps({"author_bios": len(records)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
