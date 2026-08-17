"""Apply researched dates, rebuild the page, and refresh anomaly files."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path


LIB = Path(__file__).resolve().parent
ROOT = LIB.parents[1]


def run(path: Path) -> None:
    subprocess.run([sys.executable, str(path)], cwd=ROOT, check=True)


def main() -> None:
    run(LIB / "apply_manual_work_dates.py")
    run(LIB / "apply_taodejing_edges.py")
    run(LIB / "apply_taixuan_edge.py")
    run(ROOT / "work" / "build_ring_visualization.py")
    run(ROOT / "work" / "validate_release.py")
    source = ROOT / "outputs" / "中国古诗词·引用环.html"
    target = ROOT / "outputs" / "github-pages-site" / "index.html"
    shutil.copy2(source, target)
    print(f"refreshed page: {source}")
    print(f"refreshed anomaly review: {ROOT / 'outputs' / '时间异常引用线_待审核.csv'}")
    print(f"refreshed GitHub staging file: {target}")


if __name__ == "__main__":
    main()
