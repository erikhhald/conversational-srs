"""Scheduling: FSRS, and the memory state it keeps for each card.

Every card is an FSRS card. Its scheduling state lives in `fsrs_state`, not on
`cards`: a card is what it says, and when to serve it is the scheduler's
business. The row is the FSRS memory state (`card_json`, the source of truth)
plus `due` and `state` denormalized beside it — `due` because every servable
query filters on it, `state` for counts.

The deck's FSRS *parameters* are not settings of this module: `desired_retention`
and the 21-float vector live in config's `fsrs` block and are read through
`db.get_scheduler_kwargs`, which drops a malformed value silently.
"""

import json
from dataclasses import dataclass
from datetime import datetime, timedelta

from fsrs import Card, Rating, Scheduler, State

from db import STAMP, day_bound, day_start, get_scheduler_kwargs, served_at, setting
from overrides import apply_overrides

MAX_DURATION_MS = 60 * 60 * 1000  # cap idle sessions at 1 hour

# How long a card just reviewed stays out of the draw, so an *Again* (whose
# relearning step lands on today) doesn't come straight back.
COOLDOWN = timedelta(minutes=10)

# A card is *new* until it has been studied: no `review_logs` row at all, the
# same test topic.py's `studied` makes. Not FSRS's `state == 0` — a
# `Card()` is born in Learning, so no card here ever has state 0 and a cap keyed
# on it would never close.
STUDIED = "c.id IN (SELECT card_id FROM review_logs)"

# The priority set, in the one order that makes it the same set every time it
# is recomputed: oldest due first, ties by row id. A membership cut, never the
# serving order.
PRIORITY_ORDER = "ORDER BY s.due ASC, c.id ASC"


def _review_duration_ms(card_id: int, now: datetime) -> int | None:
    """Estimate review duration as the time since topic.py served this card.

    None when it wasn't served within db.SERVED_WINDOW; clamped to a sane
    ceiling so an abandoned session doesn't poison the optimizer with a giant
    duration.
    """
    started = served_at(card_id)
    if started is None:
        return None
    ms = int((now - started).total_seconds() * 1000)
    if ms < 0:
        return None
    return min(ms, MAX_DURATION_MS)


# --- one card's row -----------------------------------------------------------

@dataclass
class FsrsState:
    card_id: int
    card_json: str
    due: str
    state: int

    @classmethod
    def load(cls, conn, card_id: int) -> "FsrsState | None":
        """This card's state, or None when it has none."""
        row = conn.execute(
            "SELECT card_json, due, state FROM fsrs_state WHERE card_id = ?", (card_id,)
        ).fetchone()
        return None if row is None else cls(card_id, row["card_json"], row["due"], row["state"])

    def save(self, conn) -> None:
        conn.execute(
            "INSERT INTO fsrs_state (card_id, card_json, due, state) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(card_id) DO UPDATE SET card_json = excluded.card_json,"
            " due = excluded.due, state = excluded.state",
            (self.card_id, self.card_json, self.due, self.state))

    @classmethod
    def born(cls, conn, card_id: int) -> "FsrsState":
        """A fresh memory state, due now: what a new card starts with."""
        card = Card()
        state = cls(card_id, card.to_json(), card.due.strftime(STAMP), int(card.state))
        state.save(conn)
        return state

    def review(self, rating, now: datetime, config: dict) -> dict:
        """Apply a grade: FSRS's review, then the calendar overrides. Mutates
        self; the caller saves.

        Every grade is FSRS's, *Again* included: a lapse goes onto the deck's
        first (re)learning step, as Anki does it, which `day_granularity` lands
        on today and COOLDOWN keeps from coming straight back. Returns the
        `review_logs` row (`log_json`) and what evidence.py reports.
        """
        fsrs_card = Card.from_json(self.card_json)
        scheduler = Scheduler(**get_scheduler_kwargs(config))
        fsrs_card, review_log = scheduler.review_card(
            fsrs_card, rating, review_datetime=now,
            review_duration=_review_duration_ms(self.card_id, now))

        # Overrides move only `due` — never card_json — so the memory state
        # stays exactly what FSRS computed and the optimizer's history is
        # unbiased. See scripts/overrides.py.
        fsrs_card.due, applied = apply_overrides(fsrs_card.due, now, rating, config)

        self.card_json = fsrs_card.to_json()
        self.due = fsrs_card.due.strftime(STAMP)
        self.state = int(fsrs_card.state)

        return {
            "log_json": review_log.to_json(),
            "next_due": self.due,
            "new_state": fsrs_card.state.name,
            **({"overrides": applied} if applied else {}),
        }

    def credit(self, weight: float, now: datetime, config: dict) -> dict | None:
        """Part of a successful review: stability moves `weight` of the way
        from where it is to where a *Good* now would take it, and the card
        counts as recalled now. Difficulty is left as it was — a recall nobody
        asked for says nothing about how hard the card is. Mutates self; the
        caller saves.

        FSRS already scales a review's gain by how much was forgotten (a recall
        at R near 1 adds almost nothing), so credit is honest about timing on
        its own; the weight is about the evidence, which is weaker than a
        question asked and answered. Only a card in Review state is credited: a
        card on a (re)learning step is due at a step, and a partial graduation
        is no state FSRS has. Returns None for those, with nothing changed.
        """
        fsrs_card = Card.from_json(self.card_json)
        if fsrs_card.state is not State.Review or fsrs_card.stability is None:
            return None
        scheduler = Scheduler(**get_scheduler_kwargs(config))
        full, _ = scheduler.review_card(Card.from_json(self.card_json), Rating.Good,
                                        review_datetime=now)
        before = fsrs_card.stability
        fsrs_card.stability = before + weight * (full.stability - before)
        fsrs_card.last_review = now
        due = now + timedelta(days=scheduler._next_interval(stability=fsrs_card.stability))
        fsrs_card.due, applied = apply_overrides(due, now, Rating.Good, config)

        self.card_json = fsrs_card.to_json()
        self.due = fsrs_card.due.strftime(STAMP)
        self.state = int(fsrs_card.state)
        return {
            "log_json": json.dumps({"credit": weight, "stability_before": before,
                                    "stability_after": fsrs_card.stability}),
            "next_due": self.due,
            **({"overrides": applied} if applied else {}),
        }

    def due_today(self, now: datetime) -> bool:
        """Bring the card's date in to today, if it is later; True when it
        moved. Only `due` changes — the memory state is untouched, the licence
        the overrides have. For a card the student was just heard getting wrong
        (scripts/evidence.py): it is asked about directly, today, rather than
        failed on a remark."""
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        if self.due[:10] <= today.strftime("%Y-%m-%d"):
            return False
        fsrs_card = Card.from_json(self.card_json)
        self.due = today.strftime(STAMP)
        # card_json's own `due` is the denormalized column's source; keep them
        # one value. Stability and difficulty stay what FSRS computed.
        fsrs_card.due = today
        self.card_json = fsrs_card.to_json()
        return True


# --- the servable set ---------------------------------------------------------

def servable(conn, config: dict, now: datetime) -> tuple[str, tuple]:
    """The clause (`FROM … WHERE …`, over `fsrs_state s` and `cards c`) for
    every card servable right now, and its parameters.

    Servable: it is active, its day has arrived, it is past the COOLDOWN,
    and it has been studied or is in the day's intake of new cards
    (`intake_ids`). Callers append `AND …` to the clause.
    """
    intake = intake_ids(conn, config, now)
    admitted = f" OR c.id IN ({','.join(str(int(i)) for i in intake)})" if intake else ""
    clause = f"""
          FROM fsrs_state s
          JOIN cards c ON c.id = s.card_id
          LEFT JOIN (
              SELECT card_id, MAX(reviewed_at) AS last_review
              FROM review_logs
              GROUP BY card_id
          ) r ON c.id = r.card_id
          WHERE c.active = 1
            AND s.due < ?
            AND (r.last_review IS NULL OR r.last_review <= ?)
            AND ({STUDIED}{admitted})"""
    return clause, (day_bound(now), (now - COOLDOWN).strftime(STAMP))


def reviewed_today(conn, now: datetime) -> int:
    """Distinct cards reviewed since 00:00Z — what `topic.priority_slots`
    spends the day's priority tier against."""
    return conn.execute(
        "SELECT COUNT(DISTINCT card_id) FROM review_logs WHERE reviewed_at >= ?",
        (day_start(now),),
    ).fetchone()[0]


# --- intake -------------------------------------------------------------------
#
# How many new cards a day lets in is `daily_new_limit`. The set it admits is
# looked back on, not stored — the same licence `topic.priority_ids` takes
# with the priority set, for the same reason: every process that asks during
# the day has to see the same cards.

def introduced_today(conn, now: datetime) -> int:
    """How many cards got their first review today."""
    today = day_start(now)
    return conn.execute(
        """SELECT COUNT(DISTINCT card_id) FROM review_logs
           WHERE reviewed_at >= ?
             AND card_id NOT IN (SELECT card_id FROM review_logs WHERE reviewed_at < ?)""",
        (today, today),
    ).fetchone()[0]


def intake_ids(conn, config: dict, now: datetime) -> list[int]:
    """The never-studied cards the day still admits: the allowance's unspent
    slots, filled with due new cards in **uid order**.

    Fixed order, so every process agrees on the set and it shrinks as it is
    worked through rather than refilling — a card reviewed leaves it by gaining
    history, and the ones behind it do not move up until tomorrow's slots. And
    a shuffle all the same, since a uid is random: in id or title order a
    batch of cards written together would come in together, and the day's
    intake would be the first ten of it. A card without a uid comes after every
    card with one, in id order, so the set is total either way.
    """
    slots = int(setting(config, "daily_new_limit")) - introduced_today(conn, now)
    if slots <= 0:
        return []
    return [r[0] for r in conn.execute(
        f"""SELECT c.id FROM fsrs_state s JOIN cards c ON c.id = s.card_id
            WHERE c.active = 1 AND s.due < ? AND NOT {STUDIED}
            ORDER BY c.uid IS NULL, c.uid, c.id
            LIMIT ?""",
        (day_bound(now), slots))]
