"""The `[[links]]` in a card's body: how one card names another, by its title.

A link is card content, written by whoever wrote the card (a recorded concept
came from a chat), so the pattern runs in linear time: target, heading and
alias exclude `[` and newlines, so a run of `[[` can't be re-scanned from every
position (it was quadratic: 100 000 of them froze the server on the draw).
"""

import re
from typing import Callable

# A wikilink: its target, then an optional heading (`#…`) and alias (`|…`).
WIKILINK_RE = re.compile(r"\[\[([^\[\]|#\n]+)(#[^\[\]|\n]*)?(?:\|([^\[\]\n]+))?\]\]")
CODE_BLOCK_RE = re.compile(r"```.*?```", flags=re.DOTALL)


def link_targets(text: str) -> list[str]:
    """The targets `text` links to outside code blocks, as written, in order."""
    return [m.group(1).strip() for m in WIKILINK_RE.finditer(CODE_BLOCK_RE.sub("", text))]


def rewrite(text: str, fn: Callable[[str, str, str | None], str | None]) -> str:
    """`text` with each link outside code blocks replaced by `fn(target,
    heading, alias)` — heading `""` or `#…`, alias None without one — or left
    as it is when that returns None."""
    def one(m):
        out = fn(m.group(1), m.group(2) or "", m.group(3))
        return m.group(0) if out is None else out
    parts = re.split(f"({CODE_BLOCK_RE.pattern})", text, flags=re.DOTALL)
    return "".join(p if i % 2 else WIKILINK_RE.sub(one, p) for i, p in enumerate(parts))


def links(body: str) -> set[str]:
    """The lowercased titles a card's body links to."""
    return {target.lower() for target in link_targets(body)}
