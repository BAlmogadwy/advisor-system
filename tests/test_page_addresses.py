"""Every address that a page's script asks is one the site answers.

A script holds its addresses as text, so nothing fails when a route goes and the script
stays. "Add a teacher by name" on the split view asked two such addresses from June 2026 to
January 2027, and its own test answered in place of the server.
"""

from __future__ import annotations

import re
from pathlib import Path

from django.urls import Resolver404, resolve

SCRIPTS = Path(__file__).resolve().parents[1] / "static" / "js"
ADDRESS = re.compile(r"""(["'`])(/ops/[^"'`\s]*)\1""")
#: What a script puts in, such as ``${p.id}``. At the very end it is a query, ``${qs}``.
PUT_IN = re.compile(r"\$\{[^{}]*\}")
#: One value of each kind that the routes take.
VALUES = ("1", "00000000-0000-0000-0000-000000000000")


def _answered(address: str) -> bool:
    path = PUT_IN.sub("\0", address).split("?")[0].removesuffix("\0")
    for value in VALUES:
        try:
            resolve(path.replace("\0", value))
        except Resolver404:
            continue
        return True
    return False


def test_every_address_that_a_script_asks_has_a_route() -> None:
    asked = [
        (script.name, address)
        for script in sorted(SCRIPTS.glob("*.js"))
        for _quote, address in ADDRESS.findall(script.read_text(encoding="utf-8"))
    ]
    assert len(asked) > 150, "the scripts write their addresses in another way now"
    assert [one for one in asked if not _answered(one[1])] == []
