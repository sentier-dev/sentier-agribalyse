"""The ``[Ciqual code: N]`` token that AGB 4.0 product names carry.

One regex for every reader that keys products on it (backtest product
index, EVEA reference sheet), so both sides capture the same code:
case-insensitive, and compound codes (``9341_1``, ``9341_1_2``) kept whole.
"""

from __future__ import annotations

import re

CIQUAL_CODE_RE: re.Pattern[str] = re.compile(r"\[Ciqual code:\s*(\d+(?:_\d+)*)\]", re.IGNORECASE)
