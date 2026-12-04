"""Docs link integrity for README and shipped engineering docs."""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOCS = [REPO / "README.md", REPO / "docs" / "en" / "QUICKSTART.md"]


def _missing_links(text: str, base_dir: Path) -> list[str]:
    missing = []
    for match in re.finditer(r"\[[^\]]+\]\(([^)]+)\)", text):
        target = match.group(1).split("#")[0].strip()
        if not target or target.startswith(("http", "mailto:")):
            continue
        if not (base_dir / target).resolve().exists() and not (REPO / target).resolve().exists():
            missing.append(target)
    return missing


def test_relative_links_exist():
    problems = {}
    for doc in DOCS:
        if doc.is_file():
            missing = _missing_links(doc.read_text(encoding="utf-8"), doc.parent)
            if missing:
                problems[str(doc.relative_to(REPO))] = missing
    assert problems == {}
