"""A style or script file has one ``?v=`` number, whichever page loads it.

The number is raised by hand when the file changes.  A page that keeps the old number lets a
browser go on with the file it has kept.
"""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent.parent / "core" / "templates"
ASSET = re.compile(r"""{%\s*static\s+['"]([^'"]+)['"]\s*%}\?v=([\w.-]+)""")


def test_every_file_has_one_number_on_all_pages() -> None:
    numbers: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for template in sorted(TEMPLATES.rglob("*.html")):
        for asset, number in ASSET.findall(template.read_text(encoding="utf-8")):
            numbers[asset][number].append(template.name)

    assert len(numbers) > 20, "the pages load their files in another way now"
    different = {asset: dict(pages) for asset, pages in numbers.items() if len(pages) > 1}
    assert different == {}
