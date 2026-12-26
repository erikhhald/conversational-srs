"""Record what the tutor saw about each card, and schedule from it.

A review used to be one card, one rating. A conversation produces *evidence*:
about several cards at once, some asked about and some not, some recalled
unaided and some only after help. Each observation names one card and one
of the kinds in `EVIDENCE`, and becomes exactly one `review_logs` row:

- **a review** — asked about, and recalled or not. A full FSRS review at the
  grade the kind maps to. How much help the answer needed is the grade: a
  hint means the recall happened with part of the answer given, a fill-in
  prompt or being told means it didn't happen at all.
- **a credit** — not asked about, but explained unprompted and specifically.
  Part of a Good (`FsrsState.credit`, weighted by `evidence.volunteered_weight`).
  A student volunteers what they already know, so this evidence leans toward
  passes; after `evidence.max_volunteered_streak` credits in a row with no
  review between them, a further one moves nothing until the card has been
  asked about directly.
- **an observation** — something wrong said in passing (`misconception`). Never
  a lapse on its own: one *Again* takes a 300-day card to about five days,
  and a remark is too thin for that. The card is brought in to today and
  stays open, to be asked about directly — and that answer is the review.

What the student never said is no evidence at all, and gets no row.

A review or credit closes the card's serve (`db.forget_served`), so a card
explained earlier in a topic can't be "recalled" from that explanation later.
An observation leaves it open. `record` takes what it is given: that each card
is in play (`db.served_at`) is the caller's to check.

`log_json` holds FSRS's ReviewLog for a review, and a `{"credit": …}` or
`{"observation": …}` record otherwise: `optimize.py` fits only ReviewLogs, so
the optimizer learns from questions asked and answered, never from a credit it
would read as a full review.
"""

import argparse
import json
import sys
from datetime import datetime, timezone

from fsrs import Rating

from db import STAMP, forget_served, get_connection, load_config
from fsrs_state import FsrsState

# Each kind of evidence: how it is applied, and the grade a review applies.
EVIDENCE = {
    "recalled": ("review", Rating.Good),
    "recalled_after_prompting": ("review", Rating.Good),
    "recalled_with_hint": ("review", Rating.Hard),
    "not_recalled": ("review", Rating.Again),
    "volunteered": ("credit", None),
    "misconception": ("observation", None),
}

# The kinds that rest on something the student said, which their quote shows.
QUOTED = frozenset({"recalled", "recalled_after_prompting", "recalled_with_hint",
                    "volunteered", "misconception"})

# config.json's "evidence" block updates these key by key.
DEFAULTS = {"volunteered_weight": 0.5, "max_volunteered_streak": 2}


def settings(config: dict) -> dict:
    return {**DEFAULTS, **(config.get("evidence") or {})}


def _volunteered_streak(conn, card_id: int) -> int:
    """How many credits the card has had since its last full review."""
    streak = 0
    for weight, evidence in conn.execute(
            "SELECT weight, evidence FROM review_logs WHERE card_id = ? ORDER BY id DESC",
            (card_id,)):
        if evidence == "volunteered" and weight > 0:
            streak += 1
        elif weight >= 1:
            break
    return streak


def check(observation: dict) -> str | None:
    """Why an observation can't be recorded, or None when it can."""
    kind = observation.get("evidence")
    if kind not in EVIDENCE:
        return f"unknown evidence {kind!r}; use one of {', '.join(EVIDENCE)}"
    if kind in QUOTED and not (observation.get("quote") or "").strip():
        return f"{kind} rests on what the student said; quote it"
    if observation.get("instant") and kind != "recalled":
        return "instant applies only to recalled"
    return None


def record(observations: list[dict], now: datetime | None = None) -> dict:
    """Apply each observation to its card, in order, in one transaction.

    An observation is {card_id, evidence, quote, instant, note, weakpoint,
    probe}: `instant` makes a `recalled` an Easy, and the last three are the
    tutor's session notes for that card — what it saw, what to probe next
    time (none when nothing is outstanding), and the probe it set — folded
    into what its next review is told (scripts/history.py). Every row of one
    call carries one timestamp: a call is one step of the session, which is how
    scripts/topic.py ages what is in play.
    """
    for o in observations:
        problem = check(o)
        if problem:
            return {"error": f"card {o.get('card_id')}: {problem}"}
    ids = [o["card_id"] for o in observations]
    if len(set(ids)) != len(ids):
        return {"error": "each card once per call"}

    config = load_config()
    opts = settings(config)
    now = now or datetime.now(timezone.utc)
    conn = get_connection()
    try:
        results, closed = [], []
        for o in observations:
            card_id = o["card_id"]
            if conn.execute("SELECT 1 FROM cards WHERE id = ?", (card_id,)).fetchone() is None:
                conn.rollback()
                return {"error": f"Card {card_id} not found."}
            state = FsrsState.load(conn, card_id)
            if state is None:
                conn.rollback()
                return {"error": f"Card {card_id} has no schedule."}

            how, grade = EVIDENCE[o["evidence"]]
            rating, weight, applied = 0, 0.0, "observation"
            if how == "review":
                grade = Rating.Easy if o.get("instant") else grade
                done = state.review(grade, now, config)
                rating, weight, applied, log_json = int(grade), 1.0, "review", done["log_json"]
            elif how == "credit":
                weight = float(opts["volunteered_weight"])
                if _volunteered_streak(conn, card_id) >= int(opts["max_volunteered_streak"]):
                    done, why = None, "streak"
                else:
                    done, why = state.credit(weight, now, config), "not in review"
                if done is None:
                    weight, log_json = 0.0, json.dumps({"observation": "volunteered", "why": why})
                else:
                    applied, log_json = "credit", done["log_json"]
            else:
                state.due_today(now)
                log_json = json.dumps({"observation": o["evidence"]})
            state.save(conn)
            conn.execute(
                "INSERT INTO review_logs (card_id, log_json, rating, notes, reviewed_at,"
                " evidence, weight, quote, weakpoint, exercise)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (card_id, log_json, rating, (o.get("note") or None),
                 now.strftime(STAMP), o["evidence"], weight, (o.get("quote") or None),
                 (o.get("weakpoint") or "").strip() or None,
                 (o.get("probe") or "").strip() or None))
            result = {"card_id": card_id, "evidence": o["evidence"], "applied": applied}
            if applied != "observation":
                # Where it now stands, and which calendar overrides moved it
                # (scripts/overrides.py). For the CLI and the log: none of it
                # is for the tutor.
                result.update({k: done[k] for k in ("next_due", "new_state", "overrides")
                               if k in done})
            if how == "observation":
                result["ask_directly"] = True
            else:
                closed.append(card_id)
            results.append(result)
        conn.commit()
    finally:
        conn.close()
    for card_id in closed:
        forget_served(card_id)
    return {"status": "ok", "results": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Record evidence: a JSON list of observations on stdin.")
    parser.parse_args()
    out = record(json.load(sys.stdin))
    print(json.dumps(out))
    if "error" in out:
        sys.exit(1)
