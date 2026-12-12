#!/usr/bin/env python3
"""Build site/template.zip: a clean SingCover starter for new studios.

Contains the engine (src/), workflows, website, docs and empty data
folders — never voices, inputs, outputs or credentials. The website
downloads this bundle and provisions a brand-new repository in the
visitor's own GitHub account, so nobody needs to fork, copy or even
visit the original repository.
"""
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "template.zip"

INCLUDE_DIRS = ["src", ".github/workflows", "site", "docs", "notebooks"]
INCLUDE_FILES = ["README.md", "requirements.txt", ".gitattributes", ".gitignore"]
SKIP_PARTS = {"__pycache__"}
SKIP_SUFFIXES = {".pyc", ".zip"}


def main() -> None:
    files: list[tuple[Path, str]] = []
    for d in INCLUDE_DIRS:
        for p in sorted((ROOT / d).rglob("*")):
            if not p.is_file():
                continue
            if SKIP_PARTS & set(p.parts) or p.suffix in SKIP_SUFFIXES:
                continue
            files.append((p, p.relative_to(ROOT).as_posix()))
    for f in INCLUDE_FILES:
        p = ROOT / f
        if p.exists():
            files.append((p, f))
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for p, arc in files:
            z.write(p, arc)
        # Empty starter data so a fresh studio works immediately.
        z.writestr("voices/index.json", "[]\n")
        z.writestr("voices/.gitkeep", "")
        z.writestr("inputs/voices/.gitkeep", "")
        z.writestr("inputs/songs/.gitkeep", "")
        z.writestr("ambience/custom/.gitkeep", "")
    print(f"template.zip: {len(files) + 5} files, {OUT.stat().st_size} bytes")


if __name__ == "__main__":
    main()
