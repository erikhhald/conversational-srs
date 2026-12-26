"""What a card's review is told of its past: one line, not the log.

Each piece of evidence leaves the tutor's session notes on its `review_logs`
row — `notes` (what it saw), `weakpoint` (what to probe next time; none when
nothing is outstanding) and `exercise` (the probe it set). A card's next review
gets `digest`: about a hundred tokens however long its history is, since a
review brings cards in all session long and every one of them is context
the chat keeps. It is `NONE` for a card never reviewed, and otherwise, in
this order, only the parts that have something:

- the last few pieces of evidence, newest first, each its kind and how many
  days ago: enough to see how it has been going;
- the weak point — the latest row's only. A weak point therefore reaches one
  review: if it is still weak there, the tutor flags it again; if not, it is
  gone. Nothing has to be retired by hand;
- the last few probes set, so the next takes another way in;
- the latest session note, cut short.
"""

from datetime import datetime

TRACE = 5
PROBES = 3
NOTE_CHARS = 400
PROBE_CHARS = 200

NONE = "never reviewed"

_ROWS = """SELECT reviewed_at, evidence, rating, notes, weakpoint, exercise
           FROM review_logs WHERE card_id = ? ORDER BY reviewed_at DESC, id DESC"""


def _kind(row) -> str:
    kind = row["evidence"] or "reviewed"
    if kind == "recalled" and row["rating"] == 4:
        kind = "recalled instantly"
    return kind


def _days(stamp: str, now: datetime) -> int:
    try:
        at = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return 0
    return max(0, (now - at).days)


def _flat(text: str) -> str:
    return " ".join(text.split())


def cut(text: str, limit: int) -> str:
    """`text` on one line, cut to at most `limit` characters with "…"."""
    text = _flat(text)
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _sentence(text: str) -> str:
    """`text` ending as a sentence does, so the parts of a line stay apart."""
    return text if text.endswith((".", "!", "?", "…")) else text + "."


def digest(conn, card_id: int, now: datetime) -> str:
    """`card_id`'s past, in one line: `NONE` when it has none."""
    rows = conn.execute(_ROWS, (card_id,)).fetchall()
    if not rows:
        return NONE
    parts = [", ".join(f"{_kind(r)} {_days(r['reviewed_at'], now)}d ago"
                       for r in rows[:TRACE]) + "."]
    if rows[0]["weakpoint"]:
        parts.append(_sentence("Weak point: " + _flat(rows[0]["weakpoint"])))
    probes = [cut(r["exercise"], PROBE_CHARS) for r in rows if r["exercise"]][:PROBES]
    if probes:
        parts.append("Probes: " + "; ".join(f'"{p}"' for p in probes) + ".")
    note = next((r["notes"] for r in rows if r["notes"]), "")
    if note:
        parts.append(_sentence("Note: " + cut(note, NOTE_CHARS)))
    return " ".join(parts)
