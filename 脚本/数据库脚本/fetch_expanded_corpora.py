from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


LIB = Path(__file__).resolve().parent
ROOT = LIB.parents[1]
DEST = ROOT / "work" / "corpora" / "snowtraces-poetry-source"
DEST.mkdir(parents=True, exist_ok=True)

REPO = "snowtraces/poetry-source"
BRANCH = "master"
HEADERS = {"User-Agent": "Chinese-poetry citation research/1.0"}
TARGET_DYNASTIES = {"汉", "三国", "晋", "南北朝", "隋", "宋", "元"}
TARGET_TYPES = {"诗", "词", "曲"}


def get_bytes(url: str, attempts: int = 4) -> bytes:
    request = urllib.request.Request(url, headers=HEADERS)
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return response.read()
        except Exception:
            if attempt + 1 == attempts:
                raise
            time.sleep(1.5 * (attempt + 1))
    raise AssertionError("unreachable")


def download_raw(path: str) -> tuple[str, int, str]:
    destination = DEST / Path(path).relative_to("source")
    if destination.exists() and destination.stat().st_size:
        return path, destination.stat().st_size, "cached"
    url = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/{urllib.parse.quote(path)}"
    payload = get_bytes(url)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(payload)
    return path, len(payload), "downloaded"


tree_url = f"https://api.github.com/repos/{REPO}/git/trees/{BRANCH}?recursive=1"
tree = json.loads(get_bytes(tree_url))
paths: list[str] = []
for item in tree["tree"]:
    path = item["path"]
    parts = path.split("/")
    if (
        item["type"] == "blob"
        and len(parts) == 4
        and parts[0] == "source"
        and parts[1] in TARGET_TYPES
        and parts[2] in TARGET_DYNASTIES
        and path.endswith(".base.json")
    ):
        # Only Yuan has a substantial qu corpus; the handful of records labelled
        # qu in other dynasties are excluded from this poetry/ci expansion.
        if parts[1] == "曲" and parts[2] != "元":
            continue
        paths.append(path)
paths.append("source/作者.json")
paths.sort()

results = []
with ThreadPoolExecutor(max_workers=8) as pool:
    futures = {pool.submit(download_raw, path): path for path in paths}
    for completed, future in enumerate(as_completed(futures), start=1):
        results.append(future.result())
        if completed % 25 == 0 or completed == len(futures):
            print(f"{completed}/{len(futures)} files ready", flush=True)

manifest = {
    "repository": f"https://github.com/{REPO}",
    "branch": BRANCH,
    "selected_dynasties": sorted(TARGET_DYNASTIES),
    "selected_types": sorted(TARGET_TYPES),
    "files": len(results),
    "bytes": sum(item[1] for item in results),
    "downloaded": sum(item[2] == "downloaded" for item in results),
    "cached": sum(item[2] == "cached" for item in results),
}
(DEST / "manifest.json").write_text(
    json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)
print(json.dumps(manifest, ensure_ascii=False))
