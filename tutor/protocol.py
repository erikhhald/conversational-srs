"""The tutor protocol: one source of truth, embedded verbatim.

`protocol.md` holds the whole of the pedagogy. It is deliberately free of tool
names, script names and file paths, so it can be embedded without editing a
word. The tutor is an MCP client's own Claude (the server is not part of this
archive): it receives `wrap()` when a review begins, and every set of cards as
`cards_payload(...)`.

How the review is carried out lives in the *briefing*: how cards arrive, how
evidence is recorded, and the `CAPABILITIES` the protocol branches on. A
briefing may state mechanics; it may never restate pedagogy. See
`tests/test_protocol.py` for why that is enforced rather than trusted.

`protocol.md` is read at import so a missing file fails at startup rather than
on the first review.
"""

import os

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
- When the student asks to record something, `record_concepts` as its
  description says, then resume."""


# The capabilities protocol.md branches on, each declared in the briefing.
CAPABILITIES = ("renders_math",)

# The briefing for a claude.ai custom connector: the client's own Claude
# conducts the review, and claude.ai renders LaTeX.
BRIEFING = f"""<transport name="mcp" renders_math="yes">
HOW THIS SESSION IS CARRIED OUT
{_MCP_MECHANICS}

DECLARED CAPABILITIES
- renders_math: yes — the student's display renders LaTeX/MathJax.
</transport>"""


def wrap() -> str:
    """The tutor's instructions: the protocol, then the briefing."""
    return f"<protocol>\n{TEXT}\n</protocol>\n\n{BRIEFING}"


# --- What the tutor receives of each card ---------------------------------

def cards_payload(rows: list[dict]) -> dict:
    """Cards as the tutor receives them, in the order they come (an anchor
    first): each its `card_id` and its CARD_FACTS.

    `rows` are scripts/topic.py's (`_rows`: a draw's, the stale ones sent
    again, or everything in play), every key always set. Nothing else of
    theirs (scheduling state above all) reaches the tutor."""
    return {"cards": [{"card_id": row["card_id"], **{k: row[k] for k in CARD_FACTS}}
                      for row in rows]}
