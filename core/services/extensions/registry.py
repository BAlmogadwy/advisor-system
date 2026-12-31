"""The one list of extensions. A new one is one line here."""

from __future__ import annotations

from core.services.extensions.base import Extension
from core.services.training.extension import TRAINING

EXTENSIONS: dict[str, Extension] = {one.key: one for one in (TRAINING,)}
