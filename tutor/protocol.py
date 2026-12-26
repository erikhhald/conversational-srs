"""The tutor protocol: one source of truth, embedded verbatim by every transport.

`protocol.md` holds the whole of the pedagogy. It is deliberately free of tool
names, script names and file paths, which is what lets any surface embed it
without editing a word. The surface it was built for is an MCP server (not
part of this archive) whose tutor is the client's own Claude: it receives
`wrap(MCP)` from `begin_review` and every set of cards as `cards_payload(...)`.

What differs between surfaces lives in a *briefing*: how a topic arrives, how
evidence is recorded, and the `CAPABILITIES` the protocol branches on. A briefing may state mechanics; it may never restate pedagogy. See
`tests/test_protocol.py` for why that is enforced rather than trusted.

`protocol.md` is read at import so a missing file fails at startup rather than on
the first topic.
"""

import os
from dataclasses import dataclass, fields

from . import config  # noqa: F401 — puts scripts/ on sys.path, which importers rely on

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "protocol.md")

with open(PATH, encoding="utf-8") as _f:
    TEXT = _f.read()

# What the tutor is told of each card in play: the list protocol.md documents,
# which tests/test_protocol.py holds equal to it. Every key is always present —
# to a model an absent field is indistinguishable from a false one, and that
# ambiguity once got a card reviewed by the wrong branch. A card's `card_id` is structure, not a fact: the briefing
# names it.
#
# `title` is the real title even for reverse and hide-title cards: without it
# the reverse branch has nothing to make the student produce. Concealing it is
# the protocol's job.
CARD_FACTS = ("title", "branch", "body", "role", "history", "relates")

# The branches a card is reviewed by: `cards.branch`, which the deck's schema
# holds to these (scripts/db.py) and protocol.md explains.
BRANCHES = ("reverse", "hide_title", "ordinary")


# What each capability says to the tutor, keyed on its declared value. Adding a
# capability means adding a bool field to Transport and an entry here — nothing
# else, since CAPABILITIES and every rendered line derive from the two.
_CAPABILITY_PROSE = {
    "renders_math": (
        "the student's display renders LaTeX/MathJax.",
        "the student's display does NOT render LaTeX/MathJax; raw source shows literally.",
    ),
}


@dataclass(frozen=True)
class Transport:
    """One surface a review can be carried out on.

    `mechanics` is the transport-specific half of the briefing: how a topic
    arrives, how evidence is recorded, what tools exist.
    Pedagogy belongs in protocol.md and nowhere else.
    """

    name: str
    renders_math: bool
    mechanics: str = ""


# Derived, so it cannot go stale against the dataclass it describes.
CAPABILITIES = tuple(f.name for f in fields(Transport) if f.type is bool)


_MCP_MECHANICS = """\
- `begin_review`, once at the start: this briefing and the first cards.
- Cards come as `cards`, from `begin_review`, and as `surfaced` in
  `record_evidence` results. Each card has its `card_id`, `title`, `branch`,
  `body`, `role`, `history` and `relates` (keyed by `card_id`). The anchor
  comes first. All of it is hidden material, `title` included.
- `record_evidence` as soon as cards are settled: one observation each, with
  `card_id`, `evidence`, the student's words as `quote`, `instant`, and your
  session notes as `weakpoint` (empty for none), `probe` and `note`. Leave out
  cards without evidence. Say nothing about the call.
- Its result: `in_play` (each `card_id`, `role`, and `stale`: whether it has
  waited while the conversation moved on); a card not in it can no longer be
  recorded. New material comes as `surfaced` whenever little is left in play,
  related to what the session has had while anything is, else a fresh start;
  a stale card's comes once more as `resent`. `ask_directly` lists the cards
  of a `misconception`: ask about each, and record the answer in a later call.
  `empty` means nothing is left to review: say so and stop.
- `in_play` sends everything in play again, if you have lost track.
- A result may carry `protocol`: this briefing again, replacing your copy.
- When the student asks to record something, `record_concepts` as its
  description says, then resume. `find_cards`, `recordings` and `stats` are
  management tools, for looking after the deck outside a review:
  never call them during one."""


# A claude.ai custom connector: the client's own Claude conducts the review,
# and claude.ai renders LaTeX.
MCP = Transport("mcp", renders_math=True, mechanics=_MCP_MECHANICS)


def _yn(value: bool) -> str:
    return "yes" if value else "no"


def capability_lines(transport: Transport) -> list[str]:
    """The declared-capability block, one line per capability."""
    return [
        f"- {cap}: {_yn(getattr(transport, cap))} — "
        f"{_CAPABILITY_PROSE[cap][0 if getattr(transport, cap) else 1]}"
        for cap in CAPABILITIES
    ]


def briefing(transport: Transport) -> str:
    """The <transport> block: mechanics plus the declared capabilities."""
    attrs = " ".join(f'{cap}="{_yn(getattr(transport, cap))}"' for cap in CAPABILITIES)
    lines = [f'<transport name="{transport.name}" {attrs}>']
    if transport.mechanics:
        lines += ["HOW THIS SESSION IS CARRIED OUT", transport.mechanics, ""]
    lines += ["DECLARED CAPABILITIES", *capability_lines(transport), "</transport>"]
    return "\n".join(lines)


def wrap(transport: Transport) -> str:
    """The invariant half of the tutor's instructions: protocol, then briefing."""
    return f"<protocol>\n{TEXT}\n</protocol>\n\n{briefing(transport)}"


# --- What the tutor receives of each card ---------------------------------

def cards_payload(rows: list[dict]) -> dict:
    """Cards as the tutor receives them, in the order they come (an anchor
    first): each its `card_id` and its CARD_FACTS.

    `rows` are scripts/topic.py's (`_rows`: a draw's, the stale ones sent
    again, or everything in play), every key always set. Nothing else of
    theirs (scheduling state above all) reaches the tutor."""
    return {"cards": [{"card_id": row["card_id"], **{k: row[k] for k in CARD_FACTS}}
                      for row in rows]}
