"""ADR-074: the fixed sentence that lists the items a check rejected.

Each item is built by a fault locator from positions, schema enum values and fixed
phrases only; this module only joins them and caps the list.
"""

from collections.abc import Sequence

MAX_ITEMS = 12


def describe(items: Sequence[str], rule: str) -> str:
    """ " Items at fault: a; b; and N more." + rule, or '' when nothing is named."""
    if not items:
        return ""
    shown = list(items[:MAX_ITEMS])
    more = len(items) - len(shown)
    tail = f"; and {more} more" if more else ""
    return " Items at fault: " + "; ".join(shown) + tail + "." + rule
