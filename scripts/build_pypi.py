#!/usr/bin/env python3
"""Build the PyPI sdist + wheel for kr-apt-school-mcp.

The repository keeps the data snapshot at ``data/`` (shared with the Docker /
Apify layouts). For a pip-installable wheel, the snapshot must live inside the
package (``kr_apt_mcp/data/``), which ``kr_apt_mcp/data.py::default_data_dir``
already checks. This helper stages a temporary build tree with the snapshot
copied into the package, runs ``python -m build``, and runs ``twine check`` on
the result.

Usage:
    python scripts/build_pypi.py            # build into ./dist and verify
    python scripts/build_pypi.py --clean    # remove ./dist first
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"


def stage(tree: Path) -> None:
    """Copy the files needed for the wheel/sdist into a build tree."""
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(ROOT / "kr_apt_mcp", tree / "kr_apt_mcp", ignore=ignore)
    shutil.copytree(ROOT / "data", tree / "kr_apt_mcp" / "data", ignore=ignore)
    for name in ("pyproject.toml", "README.md", "LICENSE", "openapi.yaml", "llms.txt",
                 "ATTRIBUTION.md"):
        src = ROOT / name
        if src.is_file():
            shutil.copy2(src, tree / name)
    (tree / "MANIFEST.in").write_text(
        "include README.md LICENSE openapi.yaml llms.txt ATTRIBUTION.md\n"
        "recursive-include kr_apt_mcp/data *.json *.json.gz\n",
        encoding="utf-8",
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Build kr-apt-school-mcp sdist/wheel")
    ap.add_argument("--clean", action="store_true", help="delete ./dist before building")
    ap.add_argument("--outdir", default=str(DIST), help="output directory (default ./dist)")
    ns = ap.parse_args()

    outdir = Path(ns.outdir).resolve()
    if ns.clean and outdir.exists():
        shutil.rmtree(outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="kr_apt_school_mcp_build_") as tmp:
        tree = Path(tmp)
        stage(tree)
        print(f"[staging] {tree}")
        subprocess.run([sys.executable, "-m", "build", "--outdir", str(outdir), str(tree)],
                       check=True)
    print(f"[built] {outdir}")
    artifacts = [str(p) for p in sorted(outdir.glob("*")) if p.suffix in (".whl", ".gz")]
    subprocess.run([sys.executable, "-m", "twine", "check", *artifacts], check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
