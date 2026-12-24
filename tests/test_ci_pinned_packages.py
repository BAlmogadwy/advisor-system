"""Two builds of the same commit install the same packages."""

from __future__ import annotations

from scripts import ci_pinned_packages as pins

REQUIREMENTS = """\
# numpy==1.0 only in a comment
Django==5.2.20
python_dateutil==2.9.0.post0
"""


def test_a_package_without_a_version_of_its_own_is_named() -> None:
    installed = {"Django": "5.2.20", "python-dateutil": "2.9.0.post0", "numpy": "2.4.6"}

    assert pins.without_version(installed, REQUIREMENTS) == ["numpy==2.4.6"]


def test_what_comes_with_python_needs_no_version() -> None:
    assert pins.without_version({"pip": "24.0", "setuptools": "79.0.1"}, REQUIREMENTS) == []


def test_the_check_is_red_while_one_is_missing(monkeypatch, tmp_path, capsys) -> None:
    class Installed:
        metadata = {"Name": "numpy"}
        version = "2.4.6"

    monkeypatch.setattr(pins, "distributions", lambda: [Installed])
    monkeypatch.setattr(pins, "REQUIREMENTS", tmp_path / "requirements.txt")
    pins.REQUIREMENTS.write_text(REQUIREMENTS, encoding="utf-8")
    assert pins.main() == 1
    assert "numpy==2.4.6" in capsys.readouterr().out

    pins.REQUIREMENTS.write_text(REQUIREMENTS + "numpy==2.4.6\n", encoding="utf-8")
    assert pins.main() == 0
