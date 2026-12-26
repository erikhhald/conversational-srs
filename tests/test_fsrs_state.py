"""FSRS, the deck's scheduler: scoring and the day's intake.

Run: python3 -m unittest tests.test_fsrs_state

Every card is an FSRS card, and its memory state is a row in `fsrs_state`
(scripts/fsrs_state.py). These tests check:

- a review — evidence that grades — does exactly what FSRS does, plus the
  calendar overrides;
- the day's intake admits `daily_new_limit` new cards in uid order.
"""

import tests  # installs the sandbox deck; must come first

import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from tutor import config  # noqa: F401  — puts scripts/ on sys.path

import db  # type: ignore
import evidence  # type: ignore
from db import get_connection  # type: ignore
from fsrs import Card, Rating, Scheduler, State  # type: ignore
from fsrs_state import FsrsState  # type: ignore
import topic  # type: ignore
from topic import _draw  # type: ignore

from tests import add_card, log_review

NOW = datetime(2026, 9, 26, 9, 0, tzinfo=timezone.utc)


class FsrsTestCase(tests.DeckTestCase):
    NOW = NOW


# The evidence that applies each grade (scripts/evidence.py).
GRADED = {"good": ("recalled", False), "easy": ("recalled", True),
          "hard": ("recalled_with_hint", False), "again": ("not_recalled", False)}


def score(card_id, grade, cfg=None, now=None):
    """Review `card_id` at `grade` the one way a review happens — as evidence —
    and return evidence.record's result for it."""
    kind, instant = GRADED[grade]
    obs = {"card_id": card_id, "evidence": kind, "instant": instant,
           "quote": "" if kind == "not_recalled" else "their words", "note": "notes"}
    with patch.object(evidence, "load_config", lambda: cfg or dict(tests.CFG)):
        out = evidence.record([obs], now)
    if "error" in out:
        return out
    return out["results"][0]


# --- scoring ------------------------------------------------------------------

class FirstEncounterTests(tests.DeckTestCase):
    """The one scheduling fact the tutor branches on, answered from the review
    log."""

    def drawn(self):
        conn = get_connection()
        try:
            deck, members, _ = _draw(conn, self.cfg, NOW)
        finally:
            conn.close()
        return {"first_encounter": not deck.rows[members[0][0]]["studied"]}

    def test_a_card_with_no_reviews_is_a_first_encounter(self):
        add_card(1, card_json="{}", due="2026-09-01T00:00:00Z", state=1)
        self.assertIs(self.drawn()["first_encounter"], True)

    def test_a_card_that_has_been_reviewed_is_not(self):
        """What `state == 0` could never tell us: py-fsrs mints a card in
        Learning, so the enum said "not new" from the very first sync."""
        add_card(1, card_json="{}", due="2026-09-01T00:00:00Z", state=1)
        log_review(1, NOW - timedelta(days=3))
        self.assertIs(self.drawn()["first_encounter"], False)


class FsrsScoringTests(tests.DeckTestCase):
    """Scoring an ordinary card still does everything it did when its memory
    state lived on `cards`. Every review in the deck takes this path."""

    def setUp(self):
        super().setUp()
        card = Card()
        card.due = NOW - timedelta(days=5)
        self.born = card.to_json()
        add_card(1, card_json=self.born, due="2026-09-21T00:00:00Z", state=int(card.state))

    def state(self):
        conn = get_connection()
        try:
            return FsrsState.load(conn, 1)
        finally:
            conn.close()

    def test_the_memory_state_advances_and_the_card_is_rescheduled(self):
        before = self.state()
        result = score(1, "good")
        after = self.state()
        self.assertEqual(result["applied"], "review")
        self.assertNotEqual(after.card_json, before.card_json)
        self.assertNotEqual(after.due, before.due)
        self.assertEqual(result["next_due"], after.due)
        self.assertIn("new_state", result)

    def test_the_log_row_is_a_real_review_not_a_sentinel(self):
        """The optimizer learns from these rows, so a review has to write an
        actual ReviewLog."""
        score(1, "good")
        rows = self.logs(1)
        self.assertEqual(len(rows), 1)
        logged = json.loads(rows[0]["log_json"])
        self.assertEqual(logged["rating"], 3)
        self.assertIn("review_datetime", logged)
        self.assertEqual(rows[0]["rating"], 3)

    def test_an_again_is_exactly_what_fsrs_does_and_nothing_more(self):
        """As in Anki: a lapse goes onto FSRS's first relearning step, and the
        override chain only lands that on its day. The memory state is FSRS's
        to the byte, and the result carries no flag of any kind."""
        # The deck's own steps (config.json: learning and relearning both [10]).
        cfg = dict(self.cfg, fsrs={"learning_steps": [10], "relearning_steps": [10]})
        lapsing = Card(state=State.Review, stability=12.0, difficulty=5.0,
                       due=NOW - timedelta(days=1),
                       last_review=NOW - timedelta(days=13))
        add_card(2, card_json=lapsing.to_json(), due=lapsing.due.strftime(db.STAMP),
                 state=int(lapsing.state))

        result = score(2, "again", cfg, NOW)

        expected, _ = Scheduler(**db.get_scheduler_kwargs(cfg)).review_card(
            Card.from_json(lapsing.to_json()), Rating.Again, review_datetime=NOW)
        conn = get_connection()
        try:
            got = Card.from_json(FsrsState.load(conn, 2).card_json)
        finally:
            conn.close()
        self.assertEqual(expected.state, State.Relearning)
        self.assertEqual(expected.due - NOW, timedelta(minutes=10))
        self.assertEqual(
            (got.state, got.step, got.stability, got.difficulty, got.last_review),
            (expected.state, expected.step, expected.stability,
             expected.difficulty, expected.last_review))
        # The one override that fires: the 10-minute step lands on today.
        self.assertEqual(got.due, expected.due.replace(hour=0, minute=0, second=0,
                                                       microsecond=0))
        self.assertEqual(result["overrides"], ["day_granularity"])
        self.assertEqual(result["new_state"], "Relearning")
        self.assertEqual(set(result), {"card_id", "evidence", "applied",
                                       "next_due", "new_state", "overrides"})

    def test_the_card_row_itself_carries_no_schedule_to_go_stale(self):
        score(1, "good")
        conn = get_connection()
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(cards)")}
        finally:
            conn.close()
        self.assertEqual(cols & {"card_json", "due", "state"}, set())

    def test_scoring_a_card_with_no_schedule_is_an_error_not_a_silent_loss(self):
        add_card(7, scheduled=False, title="orphan")
        result = score(7, "good")
        self.assertIn("no schedule", result.get("error", ""))
        conn = get_connection()
        try:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM review_logs WHERE card_id = 7"
                             ).fetchone()[0], 0)
            self.assertIsNone(FsrsState.load(conn, 7))
        finally:
            conn.close()


class IntakeTests(FsrsTestCase):
    """New cards come in at `daily_new_limit` a day, and the day's intake is
    the same set for everyone who asks."""

    def reviewed_today(self, *ids):
        for i in ids:
            log_review(i, NOW - timedelta(hours=1))

    def test_only_the_days_allowance_of_new_cards_is_servable_from_the_start(self):
        """Not "every new card until the allowance is spent": a deck with six
        hundred fresh cards would put all six hundred in the pool."""
        cfg = dict(self.cfg, daily_new_limit=2)
        for i in range(1, 7):
            self.card(i)
        self.card(7, reviewed=5)
        self.assertEqual(self.servable(cfg), [1, 2, 7])

    def test_a_spent_allowance_admits_nothing_more_today(self):
        cfg = dict(self.cfg, daily_new_limit=3)
        for i, uid in zip((1, 2, 3, 4), "abcd"):
            self.card(i, uid=uid)
        self.assertEqual(self.servable(cfg), [1, 2, 3])
        self.reviewed_today(1, 2, 3)
        # Three introduced: the allowance is spent, and card 4 waits for
        # tomorrow.
        self.assertEqual(self.intake(cfg), [])
        self.assertEqual(self.servable(cfg), [1, 2, 3])

    def test_the_set_shrinks_as_it_is_worked_through_rather_than_refilling(self):
        cfg = dict(self.cfg, daily_new_limit=2)
        for i in (1, 2, 3, 4):
            self.card(i, uid=f"u{i}")
        self.assertEqual(self.intake(cfg), [1, 2])
        self.reviewed_today(1)
        # One slot spent on card 1, which is studied now; card 2 is still the
        # other admitted card, and card 3 does not move up.
        self.assertEqual(self.intake(cfg), [2])
        self.assertEqual(self.servable(cfg), [1, 2])

    def test_the_intake_is_in_uid_order_not_id_order(self):
        """A uid is random, so uid order is a stable shuffle; id order is the
        folder read alphabetically."""
        cfg = dict(self.cfg, daily_new_limit=2)
        self.card(1, uid="zz")
        self.card(2, uid="mm")
        self.card(3, uid="aa")
        self.card(4)  # no uid: after every card that has one
        self.assertEqual(self.intake(cfg), [3, 2])

    def test_a_new_card_not_yet_due_is_not_admitted(self):
        cfg = dict(self.cfg, daily_new_limit=5)
        self.card(1, due=NOW + timedelta(days=1))
        self.card(2)
        self.assertEqual(self.intake(cfg), [2])

    def test_zero_admits_nothing(self):
        cfg = dict(self.cfg, daily_new_limit=0)
        self.card(1)
        self.card(2, reviewed=5)
        self.assertEqual(self.servable(cfg), [2])

    def test_the_tier_counts_see_the_same_intake(self):
        cfg = dict(self.cfg, daily_new_limit=2, priority_oldest=0)
        for i in (1, 2, 3, 4, 5):
            self.card(i)
        conn = get_connection()
        try:
            self.assertEqual(topic.tiers(conn, cfg, NOW), {"priority": 0, "rest": 2})
        finally:
            conn.close()


# --- the backlog --------------------------------------------------------------

if __name__ == "__main__":
    unittest.main()
