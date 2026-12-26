"""Offline tests for the topic draw (scripts/topic.py).

Run: python3 -m unittest tests.test_topic

Four things are worth holding still. Scheduling is discrete: a card is due on
a day, never at a moment. The anchor is drawn in two tiers — the day's oldest
due cards first, everything else only once those are spent — and uniformly
*within* a tier when the session has nothing to walk from. Which cards are
priority is looked back on from the day's review history, never stored, so a
fresh process finds the same shrinking set. And a topic is its anchor's
neighbourhood: what it links to and what links to it, a reverse card alone.
"""

import tests  # installs the sandbox deck; must come first

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

# The `import tests` above pointed TUTOR_DATA at a throwaway deck before
# anything could import scripts/db.py, which freezes DATA_DIR at import time.
from tutor import config as _config  # noqa: F401  (side effect: scripts/ onto sys.path)

import fsrs_state  # type: ignore
import overrides  # type: ignore
import topic  # type: ignore
from db import get_connection  # type: ignore
from fsrs import Rating  # type: ignore

from tests import add_card, log_review

# The one earlier review each card below starts with, weeks before any test's day.
REVIEWED = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)


class DayGranularityTests(unittest.TestCase):
    """Scheduling is discrete: a card is due on a day, never at a moment."""

    def place(self, due, now=None):
        now = now or datetime(2026, 8, 26, 9, 30, tzinfo=timezone.utc)
        p = overrides.Placement(due=due, now=now, rating=Rating.Good)
        return overrides.day_granularity(p, {})

    def test_the_clock_is_stripped_off_a_future_due_date(self):
        moved = self.place(datetime(2026, 9, 2, 14, 32, 7, tzinfo=timezone.utc))
        self.assertEqual(moved, datetime(2026, 9, 2, 0, 0, tzinfo=timezone.utc))

    def test_a_date_already_on_a_day_boundary_is_left_alone(self):
        # Returning None rather than the same value keeps the override off
        # evidence.py's reported overrides when it did nothing.
        self.assertIsNone(self.place(datetime(2026, 9, 2, 0, 0, tzinfo=timezone.utc)))

    def test_a_sub_day_step_collapses_into_today(self):
        now = datetime(2026, 8, 26, 9, 30, tzinfo=timezone.utc)
        moved = self.place(now + timedelta(minutes=10), now)
        self.assertEqual(moved, datetime(2026, 8, 26, 0, 0, tzinfo=timezone.utc))
        # i.e. due now — the draw's 10-minute cooldown, not the due time, is
        # what stops it coming straight back.
        self.assertLess(moved, now)

    def test_it_runs_last_so_the_day_counting_overrides_settle_first(self):
        names = [name for name, _ in overrides.OVERRIDES]
        self.assertEqual(names[-1], "day_granularity")
        self.assertIn("hard_min_interval", names[:-1])


class DrawUniformityTests(tests.DeckTestCase):
    """Every due card is one ticket: n due, 1/n a pull — *within a tier*, and
    with nothing reviewed this session to walk from. The priority tier is
    turned off here so the pool is all twelve; which pool a pull is made from
    is `PriorityTests`' business."""

    NOW = datetime(2026, 8, 26, 9, 0, tzinfo=timezone.utc)

    def setUp(self):
        super().setUp()
        self.cfg = dict(self.cfg, priority_oldest=0)
        for i in range(12):
            # Ten cards on one day, two on an older one. The `fsrs_state` row is
            # the card's schedule — `cards` carries none.
            # Each has been reviewed before: a card with no history is new, and
            # only the day's intake of those is servable.
            day = "2026-08-20" if i < 2 else "2026-08-25"
            add_card(i + 1, card_json="{}", due=f"{day}T00:00:00Z", state=2,
                     reviewed=REVIEWED)

    def picks(self, n):
        conn = get_connection()
        try:
            # topic._draw, not a copy of it: a pick the test spells out itself
            # would keep passing after the real one regressed.
            out = []
            for _ in range(n):
                drawn = topic._draw(conn, self.cfg, self.NOW)
                out.append(None if drawn is None else drawn[1][0][0])
            return out
        finally:
            conn.close()

    def test_how_overdue_a_card_is_does_not_order_the_draw(self):
        """The two cards from 2026-08-20 are five days older than the rest and
        get no preference for it inside the pool: they are 2 tickets in 12, not
        a queue in front. (Age decides which pool — see PriorityTests — never
        the order within one.) Expect ~100 of 600; the bound is wide enough
        never to flake and tight enough that oldest-day-first (which would give
        600) fails."""
        old_first = sum(pick in (1, 2) for pick in self.picks(600))
        self.assertTrue(30 < old_first < 200,
                        f"the draw is not uniform: {old_first}/600 were the old day")

    def test_the_pick_is_random_not_row_order(self):
        seen = set(self.picks(60))
        # Row order would return card 1 every time; twelve equal candidates make
        # seeing fewer than four distinct ones vanishingly unlikely.
        self.assertGreaterEqual(len(seen), 4, f"looks deterministic: {seen}")

    def test_cards_scored_before_day_granularity_are_still_shuffled(self):
        """Rows written before the override still carry a clock. Nothing sorts
        on `due` any more, so that clock imposes no order — this is what would
        break first if a due-based sort key ever came back."""
        conn = get_connection()
        for i in range(1, 13):  # every card a distinct clock time
            conn.execute("UPDATE fsrs_state SET due = ? WHERE card_id = ?",
                         (f"2026-08-25T{i:02d}:17:00Z", i))
        conn.commit()
        conn.close()
        seen = set(self.picks(60))
        self.assertGreaterEqual(len(seen), 4,
                                f"legacy clocks still impose an order: {seen}")

    def test_a_card_due_later_today_is_due_now(self):
        """There is no "later today" in a discrete-day schedule."""
        conn = get_connection()
        conn.execute("DELETE FROM review_logs WHERE card_id != 3")
        conn.execute("DELETE FROM cards WHERE id != 3")
        # 23:59 tonight, hours after the 09:00 the pick below runs at.
        conn.execute("UPDATE fsrs_state SET due = '2026-08-26T23:59:00Z' WHERE card_id = 3")
        conn.commit()
        conn.close()
        self.assertEqual(self.picks(1), [3])

    def test_a_card_due_tomorrow_is_not(self):
        conn = get_connection()
        conn.execute("DELETE FROM review_logs WHERE card_id != 3")
        conn.execute("DELETE FROM cards WHERE id != 3")
        conn.execute("UPDATE fsrs_state SET due = '2026-08-27T00:00:00Z' WHERE card_id = 3")
        conn.commit()
        conn.close()
        self.assertEqual(self.picks(1), [None])

    def test_available_agrees_with_what_the_draw_would_serve(self):
        conn = get_connection()
        try:
            clause, params = fsrs_state.servable(conn, self.cfg, self.NOW)
            rows = conn.execute(f"SELECT COUNT(*) {clause}", params).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(rows, 12)
        with patch.object(topic, "load_config", lambda: self.cfg):
            self.assertEqual(topic.available(), 12)


class PriorityTests(tests.DeckTestCase):
    """The day's oldest due cards come first, and which ones those are is
    looked back on rather than remembered: any process that asks during the
    day recomputes the same set, shrunk by whatever has been reviewed since
    00:00Z, from the review history alone. Nothing resets it but the day."""

    NOW = datetime(2026, 8, 26, 9, 0, tzinfo=timezone.utc)

    def setUp(self):
        super().setUp()
        # Twenty cards due on twenty consecutive days, card 1 the oldest. Each
        # has been reviewed before: a backlog card is one that has been studied,
        # and a card with no history is *new*, which `daily_new_limit` meters
        # — ten of those reviewed today would close the pool to the other ten.
        for i in range(20):
            due = datetime(2026, 8, 1, tzinfo=timezone.utc) + timedelta(days=i)
            add_card(i + 1, card_json="{}", due=due.strftime("%Y-%m-%dT00:00:00Z"),
                     state=2, reviewed=REVIEWED)

    def reviewed(self, *ids, ago=timedelta(hours=1)):
        """Log a review of each card earlier today — an hour ago by default,
        which is past the draw's 10-minute cooldown."""
        for i in ids:
            log_review(i, self.NOW - ago)

    def priority(self, cfg=None):
        conn = get_connection()
        try:
            return topic.priority_ids(conn, cfg or self.cfg, self.NOW)
        finally:
            conn.close()

    def tiers(self, cfg=None):
        conn = get_connection()
        try:
            return topic.tiers(conn, cfg or self.cfg, self.NOW)
        finally:
            conn.close()

    def draw(self):
        conn = get_connection()
        try:
            return topic._draw(conn, self.cfg, self.NOW)[1][0][0]
        finally:
            conn.close()

    def test_the_ten_oldest_due_cards_are_the_priority_set(self):
        self.assertEqual(self.priority(), list(range(1, 11)))
        self.assertEqual(self.tiers(), {"priority": 10, "rest": 10})

    def test_the_pick_stays_inside_the_set_while_it_has_anything_in_it(self):
        for _ in range(60):
            self.assertLessEqual(self.draw(), 10)

    def test_and_is_random_within_it(self):
        seen = {self.draw() for _ in range(60)}
        self.assertGreaterEqual(len(seen), 4, f"looks deterministic: {seen}")

    def test_reviewing_a_card_spends_a_slot_rather_than_pulling_the_next_oldest_in(self):
        """Three of the ten done: seven left, and they are the *same* seven —
        cards 11–13 do not move up to refill the set."""
        self.reviewed(1, 2, 3)
        self.assertEqual(self.priority(), list(range(4, 11)))
        self.assertEqual(self.tiers(), {"priority": 7, "rest": 13})

    def test_a_fresh_process_finds_the_same_set(self):
        """Nothing is written down: two connections, one answer."""
        self.reviewed(5, 9)
        first, second = self.priority(), self.priority()
        self.assertEqual(first, second)
        self.assertEqual(first, [1, 2, 3, 4, 6, 7, 8, 10])

    def test_a_card_reviewed_today_and_due_again_today_goes_back_to_the_rest(self):
        """An *Again* brings a card back the same day. It had its turn: it is
        still servable, from the rest, and its slot stays spent."""
        self.reviewed(1)
        self.assertEqual(self.priority(), list(range(2, 11)))
        self.assertEqual(self.tiers(), {"priority": 9, "rest": 11})

    def test_a_card_on_cooldown_is_in_neither_tier(self):
        self.reviewed(4, ago=timedelta(minutes=5))
        self.assertEqual(self.priority(), [1, 2, 3, 5, 6, 7, 8, 9, 10])
        self.assertEqual(self.tiers(), {"priority": 9, "rest": 10})

    def test_once_the_slots_are_spent_the_draw_opens_to_everything(self):
        self.reviewed(*range(1, 11))
        self.assertEqual(self.priority(), [])
        self.assertEqual(self.tiers(), {"priority": 0, "rest": 20})
        seen = {self.draw() for _ in range(100)}
        self.assertTrue(any(i > 10 for i in seen), f"still confined: {seen}")

    def test_the_count_is_configurable_and_zero_turns_the_tier_off(self):
        three = dict(self.cfg, priority_oldest=3)
        self.assertEqual(self.priority(three), [1, 2, 3])
        off = dict(self.cfg, priority_oldest=0)
        self.assertEqual(self.priority(off), [])
        self.assertEqual(self.tiers(off), {"priority": 0, "rest": 20})


class PriorityOrderTests(tests.DeckTestCase):
    """The priority set is the oldest by *due date*. PriorityTests' cards are
    due in id order, so there the two can't be told apart; here they run the
    other way."""

    NOW = datetime(2026, 10, 3, 9, 0, tzinfo=timezone.utc)

    def test_the_set_is_the_oldest_due_whatever_the_ids(self):
        for i in range(1, 9):
            # Card 8 is the oldest, card 1 the youngest of these.
            self.card(i, due=self.NOW - timedelta(days=10 + i), reviewed=30)
        self.card(9, due=self.NOW - timedelta(days=1), reviewed=30)
        cfg = dict(self.cfg, priority_oldest=5)
        conn = get_connection()
        try:
            ids = topic.priority_ids(conn, cfg, self.NOW)
            tiers = topic.tiers(conn, cfg, self.NOW)
        finally:
            conn.close()
        self.assertEqual(ids, [8, 7, 6, 5, 4])
        self.assertEqual(tiers, {"priority": 5, "rest": 4})


class TopicTests(tests.DeckTestCase):
    """Who is in a topic, and in which role. Cards are inserted as cards, so
    their links are the real ones."""

    NOW = datetime(2026, 10, 3, 9, 0, tzinfo=timezone.utc)

    def setUp(self):
        super().setUp()
        self.cfg = dict(self.cfg, priority_oldest=0)

    def ids(self):
        conn = get_connection()
        try:
            return {r["title"]: r["id"] for r in conn.execute(
                "SELECT id, title FROM cards WHERE active = 1")}
        finally:
            conn.close()

    def schedule(self, card_id, due_in_days, state=2, studied=True):
        """Put `card_id` in `state`, due `due_in_days` from NOW (negative: due)."""
        due = (self.NOW + timedelta(days=due_in_days)).strftime("%Y-%m-%dT00:00:00Z")
        conn = get_connection()
        conn.execute("UPDATE fsrs_state SET due = ?, state = ? WHERE card_id = ?",
                     (due, state, card_id))
        conn.commit()
        conn.close()
        if studied:
            log_review(card_id, self.NOW - timedelta(days=30))

    def draw(self, cfg=None):
        conn = get_connection()
        try:
            drawn = topic._draw(conn, cfg or self.cfg, self.NOW)
            return None if drawn is None else drawn[1]
        finally:
            conn.close()

    def test_a_card_is_reviewed_with_the_cards_it_links_and_that_link_it(self):
        self.insert("Self-attention", "Weights from the [[Dot product]] of query and key.")
        self.insert("Cross-attention", "[[Self-attention]] with keys from elsewhere.")
        self.insert("Dot product", "Sum of products of entries.")
        self.insert("Unrelated", "Something else entirely.")
        ids = self.ids()
        anchor, cross = ids["Self-attention"], ids["Cross-attention"]
        dot, other = ids["Dot product"], ids["Unrelated"]
        self.schedule(anchor, -1)
        self.schedule(cross, -1)
        self.schedule(dot, +30)        # studied, in Review, not due: a bonus
        self.schedule(other, -1)       # due, but no neighbour of anything
        cfg = dict(self.cfg, priority_oldest=1)  # the oldest due card: the anchor
        conn = get_connection()
        conn.execute("UPDATE fsrs_state SET due = '2026-09-01T00:00:00Z' WHERE card_id = ?",
                     (anchor,))
        conn.commit()
        conn.close()
        self.assertEqual(self.draw(cfg), [(anchor, "target"), (cross, "target"), (dot, "bonus")])

    def test_a_card_not_yet_studied_and_not_due_is_no_member(self):
        self.insert("Lead", "Statement.")
        self.insert("Why the lead holds", "Because of the [[Lead]].")
        ids = self.ids()
        self.schedule(ids["Lead"], -1)
        self.schedule(ids["Why the lead holds"], +5, studied=False)
        self.assertEqual(self.draw(), [(ids["Lead"], "target")])

    def test_a_reverse_card_is_a_topic_of_its_own_and_in_no_other(self):
        self.insert("mulct", "To fine, or to swindle.", branch="reverse")
        self.insert("Fines in Roman law", "A [[mulct]] was a fine set by a magistrate.")
        ids = self.ids()
        reverse, linked = ids["mulct"], ids["Fines in Roman law"]
        self.schedule(reverse, -1)
        self.schedule(linked, -1)
        seen = set()
        for _ in range(40):
            members = self.draw()
            seen.add(members[0][0])
            self.assertEqual(len(members), 1, "a reverse card never shares a draw")
        self.assertEqual(seen, {reverse, linked})

    def test_a_topic_is_at_most_topic_size(self):
        self.insert("Big", "Lead.")
        for i in range(8):
            self.insert(f"Part {i}", f"Text {i}, about [[Big]].")
        for cid in self.ids().values():
            self.schedule(cid, -1)
        members = self.draw(dict(self.cfg, topic_size=3))
        self.assertEqual(len(members), 3)
        self.assertTrue(all(role == "target" for _, role in members))

    def test_the_walk_goes_to_a_neighbour_of_what_was_just_reviewed(self):
        self.insert("Self-attention", "Weights from the [[Dot product]].")
        self.insert("Dot product", "Sum of products.")
        for i in range(6):
            self.insert(f"Island {i}", f"Alone {i}.")
        ids = self.ids()
        for cid in ids.values():
            self.schedule(cid, -1)
        # Self-attention was reviewed twenty minutes ago (past the cooldown):
        # the linked card is nearest, every island ties at nothing.
        log_review(ids["Self-attention"], self.NOW - timedelta(minutes=20))
        for _ in range(20):
            self.assertEqual(self.draw()[0][0], ids["Dot product"])

    def test_a_lapsed_card_is_not_its_own_nearest(self):
        self.insert("Lapsed", "Forgotten.")
        for i in range(4):
            self.insert(f"Island {i}", f"Alone {i}.")
        ids = self.ids()
        for cid in ids.values():
            self.schedule(cid, -1)
        lapsed = ids["Lapsed"]
        log_review(lapsed, self.NOW - timedelta(minutes=20))  # due again today
        seen = {self.draw()[0][0] for _ in range(60)}
        self.assertGreater(len(seen), 3, "the lapsed card outranks every other")


if __name__ == "__main__":
    unittest.main()
