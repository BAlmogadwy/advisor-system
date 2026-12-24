"""Every package that a build installs has its version in ``requirements.txt``.

pip also installs what our packages need themselves.  Without a version of their own those
packages could be newer in the next build of the same commit than the ones that were tested.

Run it where only ``requirements.txt`` is installed.
"""

from __future__ import annotations

import re
import sys
from importlib.metadata import distributions
from pathlib import Path

REQUIREMENTS = Path(__file__).resolve().parents[1] / "requirements.txt"
# They come with Python itself.
WITH_PYTHON = {"pip", "setuptools", "wheel"}


def one_name(name: str) -> str:
    """``Python_Dateutil`` and ``python-dateutil`` are the same package."""
    return re.sub(r"[-_.]+", "-", name).lower()


def without_version(installed: dict[str, str], requirements: str) -> list[str]:
    pinned = {one_name(name) for name in re.findall(r"^([\w.-]+)==", requirements, re.MULTILINE)}
    return sorted(
        f"{name}=={version}"
        for name, version in installed.items()
        if one_name(name) not in pinned | WITH_PYTHON
    )


def main() -> int:
    installed = {found.metadata["Name"]: found.version for found in distributions()}
    missing = without_version(installed, REQUIREMENTS.read_text(encoding="utf-8"))
    if missing:
        print("Add these packages to requirements.txt, each with its version:")
        print("\n".join(missing))
        return 1
    print(f"All {len(installed)} installed packages have their version in requirements.txt.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
