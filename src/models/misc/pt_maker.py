from __future__ import annotations

import typing as T

if T.TYPE_CHECKING:
    from core import EliteQ

# Import from the PtMaker file to avoid duplication
from .PtMaker import PtMaker

__all__ = ("PtMaker",)

# This file is just a pointer to PtMaker.py to maintain compatibility with imports
# Both from .pt_maker import * and from .PtMaker import * will work correctly