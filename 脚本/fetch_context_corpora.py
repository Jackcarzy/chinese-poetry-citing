from __future__ import annotations

import json
import urllib.parse
import urllib.request
from pathlib import Path


ROOT = Path(r"C:\Users\zjuja\Documents\Codex\2026-08-15\new-chat")
DEST = ROOT / "work" / "corpora"
DEST.mkdir(parents=True, exist_ok=True)

HEADERS = {"User-Agent": "Codex Tang300 citation research"}


def get_bytes(url: str) -> bytes:
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=90) as response:
        return response.read()


def download_raw(repo: str, branch: str, path: str, destination: Path) -> None:
    url = f"https://raw.githubusercontent.com/{repo}/{branch}/{urllib.parse.quote(path)}"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(get_bytes(url))


tree_url = "https://api.github.com/repos/chinese-poetry/chinese-poetry/git/trees/master?recursive=1"
tree = json.loads(get_bytes(tree_url))
paths = [item["path"] for item in tree["tree"] if item["type"] == "blob"]

tang_paths = sorted(
    path for path in paths
    if path.startswith("全唐诗/poet.tang.") and path.endswith(".json")
)
ci_meta_paths = [
    path for path in paths
    if path in {"全唐诗/authors.tang.json", "宋词/author.song.json", "宋词/ci.song.0.json"}
]

for path in tang_paths + ci_meta_paths:
    destination = DEST / "chinese-poetry" / path
    if not destination.exists():
        download_raw("chinese-poetry/chinese-poetry", "master", path, destination)

songci_path = "宋詞三百首.txt"
songci_destination = DEST / "rime-aca" / songci_path
if not songci_destination.exists():
    download_raw("rime-aca/corpus", "master", songci_path, songci_destination)

print(json.dumps({
    "tang_files": len(tang_paths),
    "ci_metadata_files": len(ci_meta_paths),
    "songci300_bytes": songci_destination.stat().st_size,
}, ensure_ascii=False))
